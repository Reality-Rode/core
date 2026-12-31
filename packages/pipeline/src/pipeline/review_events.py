"""Organization-local, versioned receipts for legacy review assignments and decisions."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from .org_resolver import confined_path, validate_slug
from .records_location import refuse_superseded
from .redaction import redact_text
from .session_records import read_session_record

GATE_ROLES = {
    "test": {"role-tester", "role-qa-tester"},
    "review": {"role-reviewer"},
    "security-review": {"role-security-reviewer"},
}
_TEST_WORDS = {"qa", "tester", "playtester"}
_NONPRODUCTION = {"drill", "synthetic", "control", "experiment"}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    org TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (org, id)
);
CREATE TABLE IF NOT EXISTS events (
    org TEXT NOT NULL, id TEXT NOT NULL, request TEXT NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (org, id),
    FOREIGN KEY (org, request) REFERENCES requests (org, id)
);
CREATE INDEX IF NOT EXISTS review_event_request ON events (org, request);
"""


def gate_for_role(role_id: Any) -> str | None:
    """Built-in gate roles, then an organization's own testers and reviewers by name."""
    if not isinstance(role_id, str):
        return None
    for gate, roles in GATE_ROLES.items():
        if role_id in roles:
            return gate
    words = role_id.removeprefix("role-").split("-")
    if words[-1] == "reviewer":
        return "security-review" if "security" in words else "review"
    return "test" if _TEST_WORDS.intersection(words) else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _path(data_dir: Path, org_id: str) -> Path:
    validate_slug(org_id)
    return confined_path(data_dir, "production/review-ledger.sqlite3")


@contextmanager
def _writer(data_dir: Path, org_id: str):
    # Resolve the ledger only after the directory exists. Concurrent first
    # writers can otherwise race Windows resolution of the missing parent.
    validate_slug(org_id)
    refuse_superseded(data_dir)
    confined_path(data_dir, "production").mkdir(parents=True, exist_ok=True, mode=0o700)
    path = _path(data_dir, org_id)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(_SCHEMA)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection


def _rows(connection: sqlite3.Connection, org_id: str) -> list[dict]:
    return [
        json.loads(body)
        for body, in connection.execute(
            "SELECT body FROM requests WHERE org = ? ORDER BY rowid", (org_id,)
        )
    ]


def _events(connection: sqlite3.Connection, org_id: str, request_id: str) -> list[dict]:
    return [
        json.loads(body)
        for body, in connection.execute(
            "SELECT body FROM events WHERE org = ? AND request = ? ORDER BY rowid",
            (org_id, request_id),
        )
    ]


def _text(value: Any, field: str, limit: int = 1000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Invalid {field}")
    return redact_text(value.strip())


def _id(value: Any, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}", value):
        raise ValueError(f"Invalid {field}")
    return value


def _optional_id(value: Any, field: str) -> str | None:
    return None if value is None else _id(value, field)


def _digest(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise ValueError("Submission digest must be a lowercase SHA-256 hex string")
    return value


def _keys(payload: Any, accepted: set[str]) -> None:
    if not isinstance(payload, dict) or payload.keys() - accepted:
        raise ValueError("Unexpected review payload fields")


def _scope(state: dict) -> tuple:
    return (
        state.get("org_id", "default"),
        state.get("team_id") or "default",
        state.get("workflow_run_id"),
        state.get("workflow_id"),
    )


def _assignment(state: dict) -> dict:
    pack = state.get("pack_text")
    return {
        "session_id": _id(state.get("session_id"), "session_id"),
        "role_id": _id(state.get("role_id"), "role_id"),
        "provider": state.get("provider"),
        "model_hint": state.get("model_hint"),
        "role_policy_revisions": state.get("team_pack_hashes", {}),
        "instruction_digest": hashlib.sha256(pack.encode("utf-8")).hexdigest() if pack else None,
    }


def _criteria(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        raise ValueError("criteria must be an ordered array")
    criteria = []
    for row in raw:
        _keys(row, {"criterion_id", "importance", "expected"})
        importance = row.get("importance")
        if importance not in ("critical", "required", "optional"):
            raise ValueError("Invalid criterion importance")
        criteria.append({
            "criterion_id": _id(row.get("criterion_id"), "criterion_id"),
            "importance": importance,
            "expected": _text(row.get("expected"), "criterion expected"),
        })
    if len({row["criterion_id"] for row in criteria}) != len(criteria):
        raise ValueError("Duplicate criterion IDs")
    return criteria


def open_request(data_dir: Path, owner: dict, reviewer: dict, payload: dict, *, automatic: bool = False) -> dict:
    """Bind an exact submission to two admitted legacy sessions in the same scope."""
    _keys(payload, {
        "request_id", "work_item_id", "gate", "submission_id", "submission_digest",
        "parent_submission_id", "brief_revision", "criteria", "environment", "input_ref",
    })
    org_id, team_id, workflow_run_id, workflow_id = _scope(owner)
    if not workflow_run_id or _scope(reviewer) != _scope(owner):
        raise ValueError("Author and reviewer must share organization, team and workflow run")
    if owner.get("session_id") == reviewer.get("session_id"):
        raise ValueError("Author and reviewer must be separate sessions")
    gate = payload.get("gate")
    if automatic:
        if "request_id" in payload:
            raise ValueError("Review handoff assigns its own request ID")
        if "gate" not in payload:
            gate = gate_for_role(reviewer.get("role_id"))
    if not isinstance(gate, str) or gate_for_role(reviewer.get("role_id")) != gate:
        raise ValueError("Reviewer role does not match the requested gate")
    if any(s.get("completed") or s.get("cancelled") for s in (owner, reviewer)):
        raise ValueError("Review assignment requires active sessions")
    environment = payload.get("environment", "production")
    if environment not in ("production", *_NONPRODUCTION):
        raise ValueError("Invalid review environment")
    experiment_ids = {state.get("experiment_id") for state in (owner, reviewer)} - {None}
    if experiment_ids:
        environment = "experiment"
    request = {
        "version": 1,
        "org_id": org_id,
        "team_id": team_id,
        "workflow_run_id": _id(workflow_run_id, "workflow_run_id"),
        "workflow_id": _id(workflow_id, "workflow_id"),
        "work_item_id": _id(payload.get("work_item_id"), "work_item_id"),
        "submission_id": _id(payload.get("submission_id"), "submission_id"),
        "submission_digest": _digest(payload.get("submission_digest")),
        "parent_submission_id": _optional_id(payload.get("parent_submission_id"), "parent_submission_id"),
        "gate": gate,
        "brief_revision": _id(payload.get("brief_revision"), "brief_revision"),
        "criteria": _criteria(payload.get("criteria", [])),
        "input_ref": _optional_id(payload.get("input_ref"), "input_ref"),
        "environment": environment,
        "source": "legacy",
        "author": _assignment(owner),
        "reviewer": _assignment(reviewer),
    }
    if automatic:
        identity = {k: request[k] for k in (
            "org_id", "team_id", "workflow_run_id", "work_item_id", "gate", "environment", "submission_id",
        )}
        request["request_id"] = "legacy:" + hashlib.sha256(_json(identity).encode()).hexdigest()
    else:
        request["request_id"] = _id(payload.get("request_id"), "request_id")
    with _writer(data_dir, org_id) as connection:
        rows = _rows(connection, org_id)
        same_gate = [
            row for row in rows
            if all(row[k] == request[k] for k in (
                "team_id", "workflow_run_id", "work_item_id", "gate", "environment",
            ))
        ]
        for row in rows:
            same_id = row["request_id"] == request["request_id"]
            if not same_id and not (row["submission_id"] == request["submission_id"] and row in same_gate):
                continue
            # A manual registration may have won the race. Reuse it only if
            # the entire assignment, including both role snapshots, matches.
            if automatic and not same_id:
                request["request_id"] = row["request_id"]
            if {k: row[k] for k in request} != request:
                if same_id:
                    raise ValueError("Conflicting review request ID")
                raise ValueError("Submission already has a request at this gate")
            if automatic:
                status, _ = _project(_events(connection, org_id, row["request_id"]))
                return {**row, "status": status}
            return row
        parent = request["parent_submission_id"]
        if parent != (same_gate[-1]["submission_id"] if same_gate else None):
            raise ValueError("Parent must be the previous submission for this item and gate")
        if automatic and same_gate:
            status, verdict = _project(_events(connection, org_id, same_gate[-1]["request_id"]))
            if status != "canceled" and (not verdict or verdict["decision"] != "return"):
                raise ValueError("A correction requires a returned or canceled parent")
        request["round"] = len(same_gate) + 1
        request["requested_at"] = _now()
        connection.execute(
            "INSERT INTO requests (org, id, body) VALUES (?, ?, ?)",
            (org_id, request["request_id"], _json(request)),
        )
    return {**request, "status": "open"} if automatic else request


def _findings(raw: Any, request: dict, decision: str) -> list[dict]:
    if not isinstance(raw, list):
        raise ValueError("findings must be an array")
    criteria = {row["criterion_id"]: row for row in request["criteria"]}
    findings = []
    for row in raw:
        _keys(row, {
            "finding_id", "criterion_id", "optional_item", "severity", "source_severity",
            "caused_return", "category", "expected", "observed", "evidence_ref",
            "artifact_ref", "origin", "disputed", "failure_mechanism", "fixture_version",
        })
        severity = row.get("severity")
        if severity not in ("high", "medium", "low", "unknown"):
            raise ValueError("Invalid finding severity")
        cause, disputed = row.get("caused_return"), row.get("disputed", False)
        if type(cause) is not bool or type(disputed) is not bool or (cause and decision != "return"):
            raise ValueError("Invalid finding causality or dispute")
        criterion_id = _optional_id(row.get("criterion_id"), "criterion_id")
        criterion = criteria.get(criterion_id)
        if criterion_id and criterion is None:
            raise ValueError("Finding criterion was not assigned to this submission")
        optional_item = row.get("optional_item")
        if (criterion_id is None) != (optional_item is not None):
            raise ValueError("Finding requires a criterion or an explicit optional item")
        source_severity = row.get("source_severity")
        if source_severity is not None:
            source_severity = _text(source_severity, "source_severity", 80)
        if disputed:
            severity, source_severity = "unknown", source_severity or severity
        elif (criterion and criterion["importance"] == "critical") or source_severity == "critical":
            severity, source_severity = "high", source_severity or severity
        expected = row.get("expected", criterion["expected"] if criterion else None)
        findings.append({
            "finding_id": _id(row.get("finding_id"), "finding_id"),
            "criterion_id": criterion_id,
            "optional_item": _text(optional_item, "optional_item") if optional_item is not None else None,
            "severity": severity,
            "source_severity": source_severity,
            "caused_return": cause,
            "category": _id(row.get("category"), "category"),
            "expected": _text(expected, "expected"),
            "observed": _text(row.get("observed"), "observed"),
            "evidence_ref": _optional_id(row.get("evidence_ref"), "evidence_ref"),
            "artifact_ref": _optional_id(row.get("artifact_ref"), "artifact_ref"),
            "origin": _optional_id(row.get("origin"), "origin"),
            **{
                field: _id(row[field], field)
                for field in ("failure_mechanism", "fixture_version") if row.get(field) is not None
            },
            "disputed": disputed,
        })
    if len({row["finding_id"] for row in findings}) != len(findings):
        raise ValueError("Duplicate finding IDs")
    return findings


def _effect(event: dict) -> dict:
    return {k: event[k] for k in ("decision", "original_verdict", "findings", "repair_destination", "evidence_ref")}


def _compatible(prior: dict, event: dict) -> bool:
    if _effect(prior) == _effect(event):
        return True
    if prior["decision"] == event["decision"] == "return" and ("rework" in (prior["source"], event["source"])):
        destinations = {prior["repair_destination"], event["repair_destination"]} - {None}
        return len(destinations) <= 1
    return False


def _request(connection: sqlite3.Connection, org_id: str, request_id: str) -> dict:
    row = connection.execute(
        "SELECT body FROM requests WHERE org = ? AND id = ?", (org_id, request_id),
    ).fetchone()
    if row is None:
        raise ValueError("Unknown review request")
    return json.loads(row[0])


def _disposition(events: list[dict]) -> dict | None:
    return next((event for event in reversed(events) if event["source"] == "triage"), None)


def _project(events: list[dict]) -> tuple[str, dict | None]:
    disposition = _disposition(events)
    if disposition:
        if disposition["status"] == "canceled":
            return "canceled", None
        selected = next(event for event in events if event["event_id"] == disposition["selected_event_id"])
    elif any(event["status"] == "conflict" for event in events):
        return "conflict", None
    elif not events:
        return "open", None
    else:
        selected = next((event for event in events if event["source"] == "record"), events[0])
    if selected["decision"] == "return":
        for event in events:
            if event["source"] == "rework" and _compatible(selected, event):
                selected = {**selected, "repair_destination": event["repair_destination"]}
                break
    return "decided", selected


def append_decision(
    data_dir: Path, state: dict, payload: dict, *,
    rework_target: str | None = None, commit_transition: Callable[[], None] | None = None,
    record_turn: Callable[[], None] | None = None,
) -> dict:
    """Record a validated receipt. The optional transition runs before the SQLite commit."""
    _keys(payload, {
        "request_id", "event_id", "submission_digest", "decision", "original_verdict",
        "repair_destination", "evidence_ref", "findings",
    })
    org_id, team_id, workflow_run_id, workflow_id = _scope(state)
    request_id = _id(payload.get("request_id"), "request_id")
    event_id = _id(payload.get("event_id"), "event_id")
    digest = _digest(payload.get("submission_digest"))
    decision = payload.get("decision")
    if decision not in ("accept", "return") or (rework_target is not None and decision != "return"):
        raise ValueError("Invalid review decision")
    with _writer(data_dir, org_id) as connection:
        request = _request(connection, org_id, request_id)
        if (
            (team_id, workflow_run_id, workflow_id) != tuple(request[k] for k in ("team_id", "workflow_run_id", "workflow_id"))
            or state.get("session_id") != request["reviewer"]["session_id"]
            or state.get("role_id") != request["reviewer"]["role_id"] or state.get("completed")
            or (state.get("experiment_id") and request["environment"] != "experiment")
        ):
            raise ValueError("Decision is outside the assigned reviewer scope")
        if digest != request["submission_digest"]:
            raise ValueError("Decision submission digest does not match the review request")
        repair = _optional_id(payload.get("repair_destination"), "repair_destination")
        if decision == "accept" and repair is not None:
            raise ValueError("Acceptance cannot include a repair destination")
        if repair and rework_target is not None and repair != rework_target:
            raise ValueError("Decision repair destination does not match the rework target")
        event = {
            "version": 1, "request_id": request_id, "event_id": event_id,
            "actor": state["session_id"], "submission_digest": digest, "decision": decision,
            "source": "rework" if rework_target is not None else "record",
            "original_verdict": _text(payload.get("original_verdict", decision), "original_verdict", 200),
            "repair_destination": rework_target or repair,
            "evidence_ref": _optional_id(payload.get("evidence_ref"), "evidence_ref"),
            "findings": _findings(payload.get("findings", []), request, decision),
        }
        if rework_target is not None and (event["findings"] or event["evidence_ref"]):
            raise ValueError("Use record for structured findings and evidence")
        existing = connection.execute(
            "SELECT body FROM events WHERE org = ? AND id = ?", (org_id, event_id),
        ).fetchone()
        if existing:
            saved = json.loads(existing[0])
            if all(saved.get(k) == value for k, value in event.items()):
                if record_turn is not None and saved["status"] == "decided":
                    record_turn()
                return {"status": saved["status"], "duplicate": True}
            # An ID is an idempotency key for one exact receipt, including its request.
            raise ValueError("Conflicting review event ID")
        prior = _events(connection, org_id, request_id)
        if _disposition(prior):
            status, selected = _project(prior)
            if status == "canceled" or rework_target is None or selected is None or not _compatible(selected, event):
                raise ValueError("Review request already has a coordinator disposition")
            prior = [{**selected, "status": "decided"}]
        conflict = any(
            old.get("status") == "conflict" or not _compatible(old, event)
            for old in prior
        )
        if conflict and rework_target is not None:
            raise ValueError("Review request already has a conflicting decision")
        event["status"] = "conflict" if conflict else "decided"
        event["decided_at"] = _now()
        connection.execute(
            "INSERT INTO events (org, id, request, body) VALUES (?, ?, ?, ?)",
            (org_id, event_id, request_id, _json(event)),
        )
        if commit_transition is not None:
            commit_transition()
        if record_turn is not None and not conflict:
            record_turn()
    return {"status": event["status"], "duplicate": False}


def resolve_request(data_dir: Path, coordinator: dict, payload: dict) -> dict:
    """Append a coordinator's cancellation or conflict resolution with provenance."""
    _keys(payload, {"request_id", "event_id", "reason", "selected_event_id"})
    org_id, team_id, workflow_run_id, workflow_id = _scope(coordinator)
    if coordinator.get("role_id") != "role-coordinator" or coordinator.get("completed"):
        raise ValueError("Review disposition requires an active coordinator")
    request_id = _id(payload.get("request_id"), "request_id")
    event_id = _id(payload.get("event_id"), "event_id")
    selected = _optional_id(payload.get("selected_event_id"), "selected_event_id")
    disposition = {
        "version": 1, "source": "triage", "status": "resolved" if selected else "canceled",
        "request_id": request_id, "event_id": event_id, "actor": coordinator["session_id"],
        "reason": _text(payload.get("reason"), "disposition reason"),
        "selected_event_id": selected,
    }
    with _writer(data_dir, org_id) as connection:
        request = _request(connection, org_id, request_id)
        if (
            (team_id, workflow_run_id, workflow_id) != tuple(request[k] for k in ("team_id", "workflow_run_id", "workflow_id"))
            or (coordinator.get("experiment_id") and request["environment"] != "experiment")
        ):
            raise ValueError("Disposition is outside the coordinator scope")
        existing = connection.execute(
            "SELECT body FROM events WHERE org = ? AND id = ?", (org_id, event_id),
        ).fetchone()
        if existing:
            saved = json.loads(existing[0])
            if all(saved.get(k) == value for k, value in disposition.items()):
                return {"request_id": request_id, "status": disposition["status"], "duplicate": True}
            raise ValueError("Conflicting review event ID")
        events = _events(connection, org_id, request_id)
        status, _ = _project(events)
        if selected:
            if status != "conflict" or selected not in {event["event_id"] for event in events}:
                raise ValueError("Select a decision receipt from a conflicting request")
        elif status != "open":
            raise ValueError("Only an open review request can be canceled")
        disposition["decided_at"] = _now()
        connection.execute(
            "INSERT INTO events (org, id, request, body) VALUES (?, ?, ?, ?)",
            (org_id, event_id, request_id, _json(disposition)),
        )
    return {"request_id": request_id, "status": disposition["status"], "duplicate": False}


def load_reviews(data_dir: Path, org_id: str) -> list[dict]:
    """Project this organization's production requests and final decisions for metrics."""
    path = _path(data_dir, org_id)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        connection.execute("BEGIN")
        reviews = []
        for row in _rows(connection, org_id):
            if row["environment"] != "production":
                continue
            events = _events(connection, org_id, row["request_id"])
            status, primary = _project(events)
            reviews.append({
                **{k: row[k] for k in (
                    "request_id", "workflow_run_id", "team_id", "work_item_id", "gate",
                    "round", "requested_at", "source", "environment", "submission_id",
                    "submission_digest", "parent_submission_id", "workflow_id",
                )},
                "author_session": row["author"]["session_id"],
                "author_role": row["author"]["role_id"],
                "reviewer_session": row["reviewer"]["session_id"],
                "status": status,
                "decision": primary["decision"] if primary else None,
                "findings": primary["findings"] if primary else [],
                "repair_destination": primary["repair_destination"] if primary else None,
                **({"conflicting_receipts": [
                    {k: event[k] for k in ("event_id", "decision")} for event in events
                ]} if status == "conflict" else {}),
            })
    return reviews


def triage(data_dir: Path, org_id: str, *, team_id: str | None = None) -> dict:
    """Read unclassified production decisions and legacy returns locally."""
    reviews = load_reviews(data_dir, org_id)
    linked = {row["reviewer_session"] for row in reviews}
    queue = {
        "ok": True,
        "org_id": org_id,
        "requests": [
            row for row in reviews
            if (team_id is None or row["team_id"] == team_id)
            and (
                row["status"] in ("open", "conflict", "invalid")
                or row["decision"] == "return" and (
                    not any(finding["caused_return"] for finding in row["findings"])
                    or any(
                        finding["severity"] == "unknown" for finding in row["findings"]
                        if finding["caused_return"]
                    )
                )
            )
        ],
        "legacy_unlinked": [],
        "unlinked_reviews": [],
        "unreadable": 0,
    }
    for path in sorted((data_dir / "role-sessions").glob("*.json")):
        try:
            state = read_session_record(path)
        except (OSError, ValueError):
            queue["unreadable"] += 1
            continue
        if (
            not isinstance(state, dict) or state.get("org_id", "default") != org_id
            or (team_id is not None and state.get("team_id") != team_id)
            or state.get("experiment_id")
        ):
            continue
        if (
            state.get("studio_mode") == "ticket" and gate_for_role(state.get("role_id"))
            and state.get("last_outcome") in ("passed", "failed") and not state.get("review_assignment")
            and state.get("session_id") not in linked
        ):
            queue["unlinked_reviews"].append({
                "session_id": state.get("session_id"), "role_id": state["role_id"],
                "outcome": state["last_outcome"], "recorded_at": state.get("updated_at"),
            })
        for row in state.get("rework_history") or []:
            if isinstance(row, dict) and not row.get("review_request_id"):
                queue["legacy_unlinked"].append({
                    "session_id": state.get("session_id"),
                    "from_role": row.get("from_role"),
                    "repair_destination": row.get("to_role"),
                    "returned_at": row.get("ts"),
                    "severity": "unknown",
                })
    return queue
