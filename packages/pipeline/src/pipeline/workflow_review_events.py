"""Read private feature-delivery review records from one managed SQLite snapshot."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from . import workflow_engine as engine
from .redaction import redact_obj
from .workflow_controller import STORE_FILENAME
from .workflow_store import Record


def _object(raw: str) -> Record:
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise ValueError("expected a managed store object")
    return record


def _live(assignment: Record) -> bool:
    provider = assignment["provider"]
    return (
        provider["organization_id"] == assignment["organization_id"]
        and provider["provider_id"] == "codex-local"
        and provider["transport_kind"] == "app_server_stdio"
        and provider["auth_mode"] == "managed_oauth"
    )


def _live_inputs(assignment: Record, submissions: dict[str, Record], assignments: dict[str, Record]) -> bool:
    """Exclude managed mock work and gates whose submitted inputs depend on it."""
    pending = list(assignment["predecessor_submission_ids"])
    seen = set()
    while pending:
        submission_id = pending.pop()
        if submission_id in seen:
            continue
        seen.add(submission_id)
        submission = submissions[submission_id]
        author = assignments[submission["assignment_id"]]
        if not _live(author):
            return False
        pending.extend(author["predecessor_submission_ids"])
    return True


def _annotations(private_data: object, key: str, *, caused_return: bool) -> list[Record]:
    if not isinstance(private_data, dict):
        return []
    try:
        findings = engine.validate_review_findings(
            private_data.get(key, []), code="REFUSE_PACKET", caused_return=caused_return,
        )
    except ValueError:
        return []
    for finding in findings:
        if finding["severity"] == "critical":
            finding["source_severity"] = "critical"
            finding["severity"] = "high"
    return findings


def _accepted(assignment: Record, submission: Record, check_id: str) -> bool:
    engine.validate_feature_verdict(assignment, submission["gate_verdict"])
    return (
        submission["assignment_id"] == assignment["assignment_id"]
        and submission["step_id"] == assignment["step_id"]
        and submission["revision"] == assignment["revision"]
        and submission["predecessor_submission_ids"] == assignment["predecessor_submission_ids"]
        and any(check["check_id"] == check_id and check["observed_result"] == "pass" for check in submission["checks"])
    )


def _return_findings(run: Record, event: Record, assignment: Record, check_id: str) -> list[Record]:
    data = event["data"]
    findings = []
    for finding_id in data["finding_ids"]:
        packet = next((
            entry["packet"]
            for entry in run["findings"][finding_id]["history"]
            if entry["packet"]["event_id"] == event["event_id"]
            and entry["reviewer_step_id"] == assignment["step_id"]
            and entry["submission_id"] == data["submission_id"]
            and entry["target_step_id"] == data["target_step_id"]
        ), None)
        if packet is None or packet["failed_check"] != check_id or packet["revision"] != assignment["revision"]:
            raise ValueError("rejection has no matching finding history")
        findings.append({
            "finding_id": finding_id, "criterion_id": None, "severity": "unknown", "caused_return": True,
            **{key: packet[key] for key in ("category", "expected", "observed")},
        })
    private_data = event.get("private_data") or {}
    rated = _annotations(private_data, "finding_ratings", caused_return=True)
    if {finding["finding_id"] for finding in rated} == set(data["finding_ids"]):
        by_id = {entry["finding_id"]: entry for entry in rated}
        for finding in findings:
            rating = by_id[finding["finding_id"]]
            # Classification is supplemental. Keep the gate's original evidence.
            finding.update({key: rating[key] for key in ("severity", "criterion_id", "source_severity")
                            if key in rating})
    return findings + _annotations(private_data, "review_observations", caused_return=False)


def _decision(run: Record, event: Record, assignment: Record, check_id: str) -> Record:
    data = event["data"]
    submission = run["submissions"][data["submission_id"]]
    if event["type"] == "step_accepted":
        if data["step_id"] != assignment["step_id"] or not _accepted(assignment, submission, check_id):
            raise ValueError("invalid gate acceptance")
        return {
            "decision": "accept", "findings": _annotations(
                event.get("private_data") or {}, "review_observations", caused_return=False,
            ),
        }
    if (
        data["submission_id"] not in assignment["predecessor_submission_ids"]
        or data["target_step_id"] != submission["step_id"]
        or not data["finding_ids"]
    ):
        raise ValueError("rejection does not target a bound predecessor")
    return {
        "decision": "return", "findings": _return_findings(run, event, assignment, check_id),
        "returned_submission_id": data["submission_id"], "repair_step_id": data["target_step_id"],
        "retry_refusal": data.get("refusal"),
    }


def _project(run: Record, assignments: dict[str, Record], events: list[Record]) -> list[Record]:
    gates = {
        step["step_id"]: engine.feature_gate(run, step)
        for step in run["spec"]["steps"]
    }
    requests = {}
    actor_requests = {}
    missing_dispatch = set()
    members = defaultdict(set)
    previous = {}
    issued = {e["data"]["assignment_id"]: e for e in events if e["type"] == "assigned"}
    # Assignment snapshots and dispatch events commit together. If a receipt
    # is lost, retain its round without guessing an assignment time or verdict.
    for assignment in sorted(assignments.values(), key=lambda a: a["run_version"]):
        gate = assignment["step_id"]
        if not gates.get(gate) or "submit" not in assignment["allowed_actions"]:
            continue
        assignment_id = assignment["assignment_id"]
        parents = assignment["predecessor_submission_ids"]
        key = (gate, assignment["revision"], tuple(sorted(parents)))
        members[key].add(assignment_id)
        if not _live(assignment) or not _live_inputs(assignment, run["submissions"], assignments):
            continue
        contract, check_id = gates[gate]
        event = issued.get(assignment_id)
        if event:
            engine._timestamp(event["timestamp"], "REFUSE_ASSIGNMENT")
        if key not in requests:
            prior = previous.get(gate, {})
            valid = (
                bool(parents) and assignment["output_contract"] == contract
                and check_id in assignment["required_checks"]
            )
            requests[key] = previous[gate] = {
                "request_id": f"managed:{assignment_id}", "parent_request_id": prior.get("request_id"),
                "source": "managed", "revision": assignment["revision"],
                "workflow_run_id": run["run_id"], "team_id": run.get("team_id"), "work_item_id": run["run_id"],
                "gate": gate, "round": prior.get("round", 0) + 1, "requested_at": event["timestamp"] if event else None,
                "status": "open" if valid else "invalid", "decision": None, "findings": [],
                "predecessor_submission_ids": parents, "input_artifact_digests": assignment["input_artifact_digests"],
            }
        if not event:
            # A missing worker receipt cannot authorize its verdict, or
            # erase another worker's independently verified decision.
            requests[key]["missing_dispatch"] = True
            missing_dispatch.add(assignment_id)
            continue
        actor_requests[assignment_id] = (requests[key], assignment, check_id)
    for event in events:
        actor = actor_requests.get(event["actor_assignment_id"])
        if actor is None or event["type"] not in {"step_accepted", "rejected"}:
            continue
        request, assignment, check_id = actor
        if event["resulting_version"] <= assignment["run_version"]:
            continue
        if request["status"] != "open":
            if request["status"] == "decided":
                for field in ("returned_submission_id", "repair_step_id", "retry_refusal"):
                    request.pop(field, None)
                request.update(status="conflict", decision=None, findings=[])
            continue
        try:
            request.update(_decision(run, event, assignment, check_id), status="decided")
        except (KeyError, ValueError, TypeError):
            request["status"] = "invalid"
    # A saved submission or rejection history can outlive a lost verdict event.
    # Keep that assignment in coverage without inferring a verdict from run state.
    if not any(request["status"] == "open" for request in requests.values()):
        return list(requests.values())
    # Only joined steps appear in accepted or feed a downstream assignment.
    # The latter retains proof of a join even after a subsequent rewind.
    joined = {s["submission_id"] for step in run["accepted"].values() for s in step.values()}
    joined.update(parent for a in assignments.values() for parent in a["predecessor_submission_ids"])
    joiners = {run["submissions"][sid]["assignment_id"] for sid in joined}
    submitted = {s["assignment_id"] for s in run["submissions"].values()}
    partial = {e["actor_assignment_id"] for e in events if e["type"] == "worker_submitted"}
    decided = {e["actor_assignment_id"] for e in events if e["type"] in {"step_accepted", "rejected"}}
    returned = set()
    for finding in run["findings"].values():
        for entry in finding.get("history", []):
            try:
                returned.add((entry["reviewer_step_id"], entry["packet"]["revision"], entry["submission_id"]))
            except (KeyError, TypeError):
                continue
    for key, request in requests.items():
        if request["status"] != "open":
            continue
        gate, revision, parents = key
        # Partial contributors cannot have decided the gate. Never attribute
        # a lost event to live work if an excluded peer could have decided it.
        workers = members[key]
        if any((gate, revision, parent) in returned for parent in parents):
            candidates = workers - submitted
        else:
            candidates = (workers & joiners) - partial
        if workers & decided & missing_dispatch:
            request["status"] = "missing"
        elif not workers & decided and candidates and candidates <= actor_requests.keys():
            request["status"] = "missing"
        elif run["status"] == "cancelled" or revision < run["revision"]:
            request["status"] = "canceled"
        elif request.get("missing_dispatch"):
            request["status"] = "missing"
    return list(requests.values())


def load_managed_reviews(data_dir: Path, org_id: str) -> list[Record]:
    """Return internal review rows scoped to this organization and checkout."""
    path = Path(data_dir) / STORE_FILENAME
    reviews = []
    try:
        if not path.is_file() or not path.resolve().is_relative_to(path.parent.resolve()):
            return []
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            for run_id, raw in db.execute(
                "SELECT run_id, state FROM runs WHERE organization_id = ? ORDER BY run_id", (org_id,),
            ):
                try:
                    run = _object(raw)
                    if (
                        run["run_id"] != run_id or run["organization_id"] != org_id
                        or run["workflow_id"] != "feature-delivery-v2"
                    ):
                        continue
                    assignments = {}
                    for assignment_id, snapshot in db.execute(
                        "SELECT assignment_id, snapshot FROM assignments WHERE run_id = ?", (run_id,),
                    ):
                        assignment = _object(snapshot)
                        if (
                            assignment["assignment_id"] != assignment_id or assignment["run_id"] != run_id
                            or assignment["organization_id"] != org_id
                        ):
                            raise ValueError("assignment scope does not match the managed run")
                        assignments[assignment_id] = assignment
                    events = []
                    for event_id, record in db.execute(
                        "SELECT event_id, record FROM events WHERE run_id = ? ORDER BY rowid", (run_id,),
                    ):
                        event = _object(record)
                        if event["event_id"] != event_id or event["run_id"] != run_id:
                            raise ValueError("event scope does not match the managed run")
                        events.append(event)
                    reviews.extend(_project(run, assignments, events))
                except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
                    continue
    except (OSError, sqlite3.Error):
        return []
    return redact_obj(reviews)
