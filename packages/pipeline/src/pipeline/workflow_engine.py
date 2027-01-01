"""Authoritative transitions for v2 runs. Entry points are called by a trusted broker."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import NoReturn
from uuid import uuid4

from .git_enforcement import broker_relative_path
from .managed_providers import LIVE_TRANSPORTS, check_live_binding
from .org_resolver import validate_slug
from .redaction import redact_obj, redact_text
from .workflow_guard import _usage, validate_result_envelope
from .workflow_spec import (
    WorkflowConflictError,
    WorkflowContractError,
    parse_workflow_spec,
    validate_workflow_spec,
)
from .workflow_store import (
    Record,
    WorkflowStore,
    canonical_json,
    digest,
    snapshot_digest,
    enqueue,
    read_assignment,
    read_effect,
    read_event,
    read_outbox,
    read_run,
    write_assignment,
    write_effect,
    write_event,
    write_run,
)

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
_ACTIVE = {"ready", "running"}
_ATTEMPT_SECONDS = 900
_FEATURE_GATES = {
    "test": ("test-report-v1", "trusted-test"),
    "review": ("review-v1", "trusted-review"),
    "security-review": ("security-review-v1", "trusted-security"),
}
_TRUSTED_CHECKS = {check for _, check in _FEATURE_GATES.values()}


def _now() -> datetime:
    return datetime.now(UTC)


def _key() -> str:
    return uuid4().hex


def _fail(code: str, detail: str) -> NoReturn:
    raise WorkflowContractError(f"{code}: {detail}")


def _stale(detail: str) -> NoReturn:
    raise WorkflowConflictError(f"REFUSE_STALE: {detail}")


def _require_text(value: object, code: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        _fail(code, field)
    return value


def _timestamp(value: object, code: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(_require_text(value, code, "timestamp"))
        if parsed.utcoffset() == timedelta(0):
            return parsed
    except ValueError:
        pass
    _fail(code, "expected an RFC 3339 UTC timestamp")


def _record(raw: object, code: str) -> Record:
    if not isinstance(raw, Mapping):
        _fail(code, "expected an object")
    record = dict(raw)
    try:
        canonical_json(record).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        _fail(code, "expected JSON data")
    return record


def _run(db: sqlite3.Connection, run_id: str) -> Record:
    run = read_run(db, run_id)
    if run is None:
        _fail("REFUSE_RUN", "unknown run")
    return run


def _assignment(db: sqlite3.Connection, assignment_id: str) -> tuple[Record, Record]:
    assignment = read_assignment(db, assignment_id)
    if assignment is None:
        _stale("unknown assignment")
    return assignment, _run(db, assignment["run_id"])


def _version(run: Record, expected_version: int) -> None:
    if type(expected_version) is not int or run["version"] != expected_version:
        _stale("run version changed")


def _steps(run: Record) -> list[Record]:
    return run["spec"]["steps"]


def _step(run: Record, step_id: str) -> Record:
    for step in _steps(run):
        if step["step_id"] == step_id:
            return step
    _fail("REFUSE_STEP", "unknown step")


def _predecessors(run: Record, step_id: str) -> list[Record]:
    for index, step in enumerate(_steps(run)):
        if step["step_id"] == step_id:
            if index == 0:
                return []
            return list(run["accepted"].get(_steps(run)[index - 1]["step_id"], {}).values())
    _fail("REFUSE_STEP", "unknown step")


def _replay(db: sqlite3.Connection, event_id: str, command: Record) -> Record | None:
    saved = read_event(db, event_id)
    if saved is None:
        return None
    if saved[0] != digest(command):
        _stale("event ID already belongs to a different command")
    return saved[1]


def _event(
    db: sqlite3.Connection,
    run: Record,
    event_id: str,
    event_type: str,
    command: Record,
    *,
    actor: str | None = None,
    data: Record | None = None,
    private_data: Record | None = None,
    increment: bool = True,
    run_receipt: bool = False,
) -> Record:
    expected_version = run["version"]
    if increment:
        run["version"] += 1
    event = {
        "event_id": event_id,
        "run_id": run["run_id"],
        "expected_version": expected_version,
        "resulting_version": run["version"],
        "actor_assignment_id": actor,
        "revision": run["revision"],
        "type": event_type,
        "timestamp": _now().isoformat(),
        "payload_digest": digest(command),
        "data": data or {},
    }
    if private_data:
        event["private_data"] = redact_obj(private_data)
    receipt = {
        "event_id": event_id,
        "run_id": run["run_id"],
        "version": run["version"],
        "resulting_version": run["version"],
        "revision": run["revision"],
        "status": run["status"],
        "state": run["status"],
        "active_step_id": run["active_step_id"],
        **(data or {}),
    }
    write_run(db, run)
    if run_receipt:
        receipt = run
    write_event(db, event, digest(command), receipt)
    return receipt


def validate_execution_constraints(spec: Record, *, plan_only: bool = False) -> None:
    """Apply definition-only run checks without creating a run or accessing its store."""
    validate_feature_gates(spec, plan_only=plan_only)
    for step in spec["steps"]:
        _validate_worker_paths(step)
    for edge in spec["communication"].get("edges", []):
        elapsed = edge.get("max_elapsed_seconds", 600)
        if type(elapsed) is not int or not 0 < elapsed < timedelta.max.total_seconds():
            _fail("REFUSE_CHANNEL", "message time limit must be a positive number of seconds")


def create_run(
    store: WorkflowStore, *, organization_id: str, repository_id: str, root_session_id: str,
    spec: Mapping[str, object], baseline_digest: str,
    broker_metadata: tuple[str, str] | None = None,
    plan_only: bool = False,
    team_id: str | None = None,
) -> Record:
    for field, value in (
        ("organization_id", organization_id), ("repository_id", repository_id),
        ("root_session_id", root_session_id),
    ):
        _require_text(value, "REFUSE_RUN", field)
    if not isinstance(baseline_digest, str) or not _DIGEST.fullmatch(baseline_digest):
        _fail("REFUSE_RUN", "invalid repository baseline")
    if team_id is not None:
        try:
            validate_slug(team_id)
        except ValueError:
            _fail("REFUSE_TEAM", "invalid team identifier")
        if len(team_id) > 128 or redact_text(team_id) != team_id:
            _fail("REFUSE_TEAM", "invalid team identifier")
    spec = parse_workflow_spec(_record(spec, "REFUSE_RUN"), organization_id=organization_id)
    if spec["schema_version"] != 2 or spec.get("active") is not True:
        _fail("REFUSE_RUN", "a managed run requires an active v2 workflow")
    if spec.get("repository_id") not in (None, repository_id):
        _fail("REFUSE_RUN", "workflow repository does not match the run")
    # The trusted broker validates these references against the organization catalog.
    validate_workflow_spec(
        spec,
        active_role_ids={step["role_id"] for step in spec["steps"]},
        known_policy_ids={policy for step in spec["steps"] for policy in step["required_policy_ids"]},
    )
    validate_execution_constraints(spec, plan_only=plan_only)
    spec["communication"].setdefault("edges", [])
    run = {
        "run_id": root_session_id,
        "root_session_id": root_session_id,
        "plan_only": plan_only,
        "organization_id": organization_id,
        "team_id": team_id,
        "repository_id": repository_id,
        "workflow_id": spec["workflow_id"],
        "baseline_digest": baseline_digest,
        "snapshot_digest": snapshot_digest(spec, baseline_digest, team_id),
        "spec": spec,
        "version": 0,
        "revision": 1,
        "status": "ready",
        "active_step_id": spec["steps"][0]["step_id"],
        "attempts": {},
        "assignment_ids": {},
        "message_assignment_ids": {},
        "accepted": {},
        "pending_submissions": {},
        "submissions": {},
        "artifact_digests": {},
        "findings": {},
        "repairs": {},
        "superseded": {},
        "retry_counts": {},
        "rejection_events": 0,
        "transport_retries": 0,
        "messages": [],
        "pause_reason": None,
        "revoked": False,
    }
    command = {
        "type": "create", "run_id": root_session_id, "organization_id": organization_id,
        "repository_id": repository_id, "snapshot_digest": run["snapshot_digest"],
    }
    with store.transaction() as db:
        current = read_run(db, root_session_id)
        if current is not None:
            if any(current[field] != command[field] for field in (
                "organization_id", "repository_id", "snapshot_digest",
            )):
                _stale("run identifier already in use")
        else:
            db.execute(
                "INSERT INTO runs VALUES (?, ?, ?)",
                (root_session_id, organization_id, canonical_json(run)),
            )
        if broker_metadata is not None:
            db.execute(
                "INSERT OR IGNORE INTO broker_runs VALUES (?, ?, ?)",
                (root_session_id, *broker_metadata),
            )
        if current is not None:
            return current
        return _event(db, run, _key(), "run_created", command, run_receipt=True)


def _provider(run: Record, binding: Mapping[str, object]) -> Record:
    binding = _record(binding, "REFUSE_PROVIDER")
    if binding.get("organization_id") != run["organization_id"]:
        _fail("REFUSE_PROVIDER", "provider organization does not match the run")
    provider_id = _require_text(binding.get("provider_id"), "REFUSE_PROVIDER", "missing provider ID")
    transport = binding.get("transport_kind")
    model = _require_text(binding.get("requested_model"), "REFUSE_PROVIDER", "missing model")
    auth = binding.get("auth_mode")
    fields = {
        "provider_id", "transport_kind", "requested_model", "auth_mode", "organization_id",
        "executable_id", "approved_arguments", "capabilities",
    }
    if set(binding) - fields:
        _fail("REFUSE_PROVIDER", "unexpected provider fields")
    details = {}
    if transport in LIVE_TRANSPORTS:
        details = check_live_binding(binding)
    elif transport != "mock" or auth != "offline":
        _fail("REFUSE_PROVIDER", "unsupported provider binding")
    return {
        "provider_id": provider_id, "transport_kind": transport, "requested_model": model,
        "auth_mode": auth, "organization_id": run["organization_id"],
        **details,
    }


def _validate_worker_paths(step: Record) -> None:
    def scope_key(value: str) -> str:
        try:
            path = broker_relative_path(value, allow_directory=True)
        except ValueError as exc:
            raise WorkflowContractError(f"REFUSE_POLICY: {exc}") from exc
        return path.casefold() if os.name == "nt" else path

    allowed = [scope_key(path) for path in step["exclusive_paths"]]
    for worker in step.get("workers", []):
        for claimed in worker["assigned_paths"]:
            path = scope_key(claimed)
            if not any(path == scope or (scope.endswith("/") and path.startswith(scope)) for scope in allowed):
                _fail("REFUSE_POLICY", "worker claim falls outside the step's exclusive paths")


def _paths(step: Record, agent_id: str) -> list[str]:
    workers = step.get("workers")
    if not workers:
        return step["exclusive_paths"]
    for worker in workers:
        if agent_id == worker["id"]:
            return worker["assigned_paths"]
    _fail("REFUSE_ASSIGNMENT", "agent is not assigned to the step")


def operation_id(db: sqlite3.Connection, effect: Record) -> str:
    """Resolve a delivery attempt to the root of its verified replacement chain."""
    scope_fields = ("organization_id", "run_id", "kind", "revision", "payload")
    scope = tuple(effect.get(field) for field in scope_fields)
    for field in ("organization_id", "run_id"):
        _require_text(effect.get(field), "REFUSE_OUTBOX", field)
    kind = effect.get("kind")
    payload = effect.get("payload")
    if kind not in ("dispatch", "hook") or type(effect.get("revision")) is not int or not isinstance(payload, dict):
        _fail("REFUSE_OUTBOX", "invalid effect scope")
    payload_field = "assignment_id" if kind == "dispatch" else "hook_id"
    _require_text(payload.get(payload_field), "REFUSE_OUTBOX", payload_field)
    if "turn_kind" in payload or "question_id" in payload:
        if kind != "dispatch" or payload.get("turn_kind") not in ("peer_answer", "worker_continue"):
            _fail("REFUSE_OUTBOX", "invalid message turn")
        _require_text(payload.get("question_id"), "REFUSE_OUTBOX", "question_id")

    seen = set()
    stored_ids = set()
    while True:
        effect_id = _require_text(effect.get("effect_id"), "REFUSE_OUTBOX", "effect_id")
        if effect_id in seen:
            _fail("REFUSE_OUTBOX", "cyclic effect replacement chain")
        seen.add(effect_id)
        if "operation_id" in effect:
            stored_ids.add(_require_text(effect["operation_id"], "REFUSE_OUTBOX", "operation_id"))
        if "replaces_effect_id" not in effect:
            if stored_ids - {effect_id}:
                _fail("REFUSE_OUTBOX", "operation ID does not match the root effect")
            return effect_id
        replaces = _require_text(effect["replaces_effect_id"], "REFUSE_OUTBOX", "replaces_effect_id")
        previous = read_effect(db, replaces)
        if (
            previous is None or previous.get("effect_id") != replaces or previous.get("status") != "not_delivered"
            or type(previous.get("revision")) is not int
            or tuple(previous.get(field) for field in scope_fields) != scope
        ):
            _fail("REFUSE_OUTBOX", "invalid effect replacement chain")
        effect = previous


def _effect(
    db: sqlite3.Connection, run: Record, kind: str, payload: Record, *, replaces: str | None = None,
) -> Record:
    effect = {
        "effect_id": _key(),
        "run_id": run["run_id"],
        "organization_id": run["organization_id"],
        "revision": run["revision"],
        "kind": kind,
        "status": "pending",
        "payload": payload,
    }
    if replaces is not None:
        effect["replaces_effect_id"] = replaces
    effect["operation_id"] = operation_id(db, effect)
    enqueue(db, effect)
    return effect


def _assignment_record(
    run: Record, step: Record, agent_id: str, provider: Record, attempt: int, *,
    predecessor: list[Record], paths: list[str], actions: list[str],
) -> Record:
    return {
        "assignment_id": _key(),
        "organization_id": run["organization_id"],
        **({"team_id": run["team_id"]} if "team_id" in run else {}),
        "run_id": run["run_id"],
        "run_version": run["version"] + 1,
        "revision": run["revision"],
        "step_id": step["step_id"],
        "role_id": step["role_id"],
        "attempt": attempt,
        "session_id": _key(),
        "agent_id": agent_id,
        "allowed_actions": actions,
        "exclusive_paths": paths,
        "required_policy_ids": step["required_policy_ids"],
        "policy_digest": digest({
            "snapshot": run["snapshot_digest"],
            "policies": step["required_policy_ids"],
        }),
        "input_artifact_ids": [
            artifact["artifact_id"] for submission in predecessor for artifact in submission["artifacts"]
        ],
        "input_artifact_digests": [
            artifact["digest"] for submission in predecessor for artifact in submission["artifacts"]
        ],
        "predecessor_submission_ids": [entry["submission_id"] for entry in predecessor],
        "output_contract": step["output_contract"],
        "required_checks": step["required_checks"],
        "deadline": (_now() + timedelta(seconds=_ATTEMPT_SECONDS)).isoformat(),
        "provider": provider,
        "remaining_budget": {
            "attempts": step["attempt_limit"] - attempt,
            "seconds": _ATTEMPT_SECONDS,
        },
    }


def create_assignment(
    store: WorkflowStore, *, run_id: str, expected_version: int, step_id: str,
    agent_id: str, provider: Mapping[str, object], input_artifact_ids: Sequence[str],
    provider_preference: Record | None = None,
) -> Record:
    agent_id = _require_text(agent_id, "REFUSE_ASSIGNMENT", "agent_id")
    with store.transaction() as db:
        run = _run(db, run_id)
        _version(run, expected_version)
        if run["status"] not in _ACTIVE or run["active_step_id"] != step_id or run["revoked"]:
            _stale("step is not currently assignable")
        if any(
            entry["status"] == "uncertain" and entry["revision"] != run["revision"]
            for entry in read_outbox(db, run_id)
        ):
            _fail("REFUSE_OUTBOX", "resolve outstanding transport effects before corrective dispatch")
        step = _step(run, step_id)
        feature_gate(run, step)
        paths = _paths(step, agent_id)
        assignments = run["assignment_ids"]
        corrective_agents = run["superseded"].get(step_id, {})
        if corrective_agents and not step.get("workers") and agent_id not in corrective_agents:
            _fail("REFUSE_ASSIGNMENT", "corrective dispatch must use its authorized agent")
        if agent_id in assignments or agent_id in run["pending_submissions"] or (
            assignments and not step.get("workers")
        ):
            _stale("worker already assigned")
        if run["status"] == "ready":
            attempt = run["attempts"].get(step_id, 0) + 1
            run["attempts"][step_id] = attempt
        else:
            attempt = run["attempts"][step_id]
        if attempt > step["attempt_limit"]:
            _fail("REFUSE_BUDGET", "step attempts exhausted")

        predecessor = _predecessors(run, step_id)
        actions = ["read", "submit", "reject"]
        if paths:
            actions.insert(1, "propose_patch")
        if run["spec"]["communication"]["edges"]:
            actions.append("message")
        assignment = _assignment_record(
            run, step, agent_id, _provider(run, provider), attempt,
            predecessor=predecessor, paths=paths, actions=actions,
        )
        if (
            not isinstance(input_artifact_ids, Sequence)
            or isinstance(input_artifact_ids, (str, bytes))
            or any(not isinstance(artifact, str) for artifact in input_artifact_ids)
            or set(input_artifact_ids) != set(assignment["input_artifact_ids"])
        ):
            _fail("REFUSE_ASSIGNMENT", "input artifacts do not match trusted predecessors")
        superseded = run["superseded"].get(step_id, {}).get(agent_id)
        assignment["rejected_submissions"] = [run["submissions"][superseded]] if superseded else []
        assignment["rejection_findings"] = [
            run["findings"][finding_id] for finding_id in run["repairs"].get(step_id, [])
            if run["findings"][finding_id]["target_agents"][step_id] == agent_id
        ]
        write_assignment(db, assignment)
        assignments[agent_id] = assignment["assignment_id"]
        run["status"] = "running"
        effect = _effect(db, run, "dispatch", {"assignment_id": assignment["assignment_id"]})
        _event(db, run, _key(), "assigned", {"type": "assign", "assignment": assignment},
               data={"assignment_id": assignment["assignment_id"], "effect_id": effect["effect_id"],
                     **({"provider_preference": provider_preference} if provider_preference else {})})
        return assignment


def _current(run: Record, assignment: Record, action: str) -> None:
    assignment_id = assignment["assignment_id"]
    work_assignment = assignment_id in run["assignment_ids"].values()
    message_assignment = assignment_id in run["message_assignment_ids"].values()
    if (
        run["status"] != "running" or run["revoked"] or assignment["revision"] != run["revision"]
        or _timestamp(assignment["deadline"], "REFUSE_ASSIGNMENT") <= _now()
        or (work_assignment and run["active_step_id"] != assignment["step_id"])
        or (not work_assignment and not (action == "message" and message_assignment))
    ):
        _stale("assignment is not current")
    if action not in assignment["allowed_actions"]:
        _fail("REFUSE_ASSIGNMENT", "assignment does not authorize this command")



def _checked_digest(value: object, code: str) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        _fail(code, "invalid digest")
    return value


def feature_gate(run: Record, step: Record) -> tuple[str, str] | None:
    """Return a review gate's output contract and independent check.

    Other workflows declare a gate by requiring a trusted check on a step.
    """
    if run["workflow_id"] != "feature-delivery-v2":
        checks = _TRUSTED_CHECKS.intersection(step["required_checks"])
        if not checks:
            return None
        if len(checks) > 1:
            _fail("REFUSE_RESULT", f"{step['step_id']} must require a single independent check")
        return step["output_contract"], checks.pop()
    if step["step_id"] not in _FEATURE_GATES:
        return None
    contract, check = _FEATURE_GATES[step["step_id"]]
    contract_version = step["output_contract"]
    if contract_version != contract or check not in step["required_checks"]:
        _fail("REFUSE_RESULT", f"{step['step_id']} requires {contract} and independent check {check}")
    return contract, check


def validate_feature_gates(spec: Record, *, plan_only: bool = False) -> None:
    if spec["workflow_id"] != "feature-delivery-v2":
        for index, step in enumerate(spec["steps"]):
            gate = feature_gate(spec, step)
            if gate and (not index or gate[0] == "patch-v1"):
                _fail("REFUSE_RESULT", f"{step['step_id']} must review work accepted from an earlier step")
        return
    if plan_only:
        if (
            [step["step_id"] for step in spec["steps"]] != ["plan"]
            or spec["completion"]["hook_id"] != "none"
        ):
            _fail("REFUSE_RESULT", "plan-only feature delivery requires a single plan and no hook")
        return
    steps = [step["step_id"] for step in spec["steps"]]
    if steps != ["plan", "coordinate", "implement", *_FEATURE_GATES]:
        _fail("REFUSE_RESULT", "feature delivery requires its ordered planning, implementation and gate stages")
    for step in spec["steps"]:
        feature_gate({"workflow_id": spec["workflow_id"]}, step)


def validate_feature_verdict(assignment: Record, verdict: object) -> Record:
    verdict = _record(verdict, "REFUSE_RESULT")
    if (
        set(verdict) != {"kind", "verdict", "revision", "input_artifact_digests"}
        or verdict["kind"] != assignment["output_contract"]
        or verdict["verdict"] != "pass"
        or type(verdict["revision"]) is not int
        or verdict["revision"] != assignment["revision"]
        or not assignment["input_artifact_digests"]
        or verdict["input_artifact_digests"] != assignment["input_artifact_digests"]
    ):
        _fail("REFUSE_RESULT", "gate requires a positive typed verdict for the exact revision and input digests")
    return verdict


def validate_review_findings(raw: object, *, code: str, caused_return: bool) -> list[Record]:
    """Validate annotations independently of the workflow's check and routing evidence."""
    if not isinstance(raw, list) or len(raw) > 32:
        _fail(code, "expected at most 32 review findings")
    findings = []
    ids = set()
    for entry in raw:
        finding = _record(entry, code)
        if set(finding) != {
            "finding_id", "criterion_id", "severity", "caused_return", "category", "expected", "observed",
        } or finding["caused_return"] is not caused_return or finding["severity"] not in (
            "critical", "high", "medium", "low", "unknown",
        ):
            _fail(code, "invalid review finding")
        for field in ("finding_id", "category", "expected", "observed"):
            _require_text(finding[field], code, field)
        if finding["criterion_id"] is not None:
            _require_text(finding["criterion_id"], code, "criterion_id")
        if finding["finding_id"] in ids:
            _fail(code, "duplicate review finding ID")
        ids.add(finding["finding_id"])
        findings.append(finding)
    return findings


def _validate_submission(command: Record, run: Record, assignment: Record) -> Record:
    result = validate_result_envelope(
        command, assignment=assignment, output_contract=assignment["output_contract"],
    )
    passed = {
        check["check_id"] for check in result["checks"] if check["observed_result"] == "pass"
    }
    if set(assignment["required_checks"]) - passed:
        _fail("REFUSE_RESULT", "required check did not pass")
    gate = feature_gate(run, _step(run, assignment["step_id"]))
    if gate:
        if len(result["artifacts"]) != 1:
            _fail("REFUSE_RESULT", "gate requires exactly one verdict artifact")
        result["gate_verdict"] = validate_feature_verdict(assignment, command.get("gate_verdict"))
    if "review_observations" in command:
        if not gate:
            _fail("REFUSE_RESULT", "review observations require a review gate")
        result["review_observations"] = validate_review_findings(
            command["review_observations"], code="REFUSE_RESULT", caused_return=False,
        )
    for artifact in result["artifacts"]:
        artifact_id, artifact_digest = artifact["artifact_id"], artifact["digest"]
        if run["artifact_digests"].get(artifact_id, artifact_digest) != artifact_digest:
            _fail("REFUSE_RESULT", "artifact ID already binds another digest")
    step_id, agent_id = assignment["step_id"], assignment["agent_id"]
    repair_ids = {
        finding_id for finding_id in run["repairs"].get(step_id, [])
        if run["findings"][finding_id]["target_agents"].get(step_id) == agent_id
    }
    if set(result["finding_dispositions"]) != repair_ids:
        _fail("REFUSE_RESULT", "finding dispositions must match the assignment's open repairs")
    superseded = run["superseded"].get(step_id, {}).get(agent_id)
    if result.get("supersedes_submission_id") != superseded:
        _fail("REFUSE_RESULT", "corrective submission must reference the exact superseded submission")
    return result


def _finish_dispatch(db: sqlite3.Connection, run: Record, assignment_id: str, event_id: str) -> None:
    for effect in read_outbox(db, run["run_id"]):
        if (
            effect["kind"] == "dispatch" and effect["payload"]["assignment_id"] == assignment_id
            and ("turn_kind" not in effect["payload"] or effect["effect_id"] == event_id)
            and effect["status"] in {"pending", "claimed", "uncertain"}
        ):
            effect["status"] = "succeeded"
            write_effect(db, effect)


def _advance(db: sqlite3.Connection, run: Record, step: Record) -> None:
    step_id = step["step_id"]
    run["accepted"][step_id] = run["pending_submissions"]
    run["pending_submissions"] = {}
    run["assignment_ids"] = {}
    run["message_assignment_ids"] = {}
    run["repairs"].pop(step_id, None)
    run["superseded"].pop(step_id, None)

    for finding in run["findings"].values():
        if finding["status"] != "open":
            continue
        if step_id in finding["verification_steps"]:
            finding["verification_steps"].remove(step_id)
        if not finding["verification_steps"]:
            finding["status"] = "resolved"
            finding["resolved_revision"] = run["revision"]

    steps = _steps(run)
    index = next(index for index, entry in enumerate(steps) if entry["step_id"] == step_id)
    if index + 1 < len(steps):
        next_step = steps[index + 1]["step_id"]
        run["active_step_id"] = next_step
        run["status"] = "ready"
        return

    run["active_step_id"] = None
    if any(finding["status"] == "open" for finding in run["findings"].values()):
        run["status"] = "paused"
        run["pause_reason"] = "REFUSE_FINDINGS_OPEN"
        return
    hook_id = run["spec"]["completion"].get("hook_id")
    if not hook_id or hook_id == "none":
        run["status"] = "complete"
        return
    run["status"] = "completion_pending"
    _effect(db, run, "hook", {"hook_id": hook_id})


def submit_result(
    store: WorkflowStore, *, assignment_id: str, result: Mapping[str, object],
) -> Record:
    result = _record(result, "REFUSE_RESULT")
    event_id = _require_text(result.get("result_id"), "REFUSE_RESULT", "result_id")
    if result.get("assignment_id") != assignment_id:
        _fail("REFUSE_RESULT", "assignment does not match result")
    command = {"type": "result", "assignment_id": assignment_id, "result": result}
    with store.transaction() as db:
        replay = _replay(db, event_id, command)
        if replay is not None:
            return replay
        assignment, run = _assignment(db, assignment_id)
        _current(run, assignment, "submit")
        result = _validate_submission(result, run, assignment)
        step_id, agent_id = assignment["step_id"], assignment["agent_id"]
        step = _step(run, step_id)
        artifacts = result["artifacts"]
        submission_id = _require_text(result.get("submission_id", event_id), "REFUSE_RESULT", "submission_id")
        if submission_id in run["submissions"]:
            _stale("submission ID already in use")

        submission = {
            "submission_id": submission_id,
            "assignment_id": assignment_id,
            "step_id": step_id,
            "agent_id": agent_id,
            "attempt": assignment["attempt"],
            "revision": run["revision"],
            "predecessor_submission_ids": assignment["predecessor_submission_ids"],
            "supersedes_submission_id": result.get("supersedes_submission_id"),
            "artifacts": artifacts,
            "checks": result["checks"],
            "finding_dispositions": result["finding_dispositions"],
            "usage": result["usage"],
        }
        if "gate_verdict" in result:
            submission["gate_verdict"] = result["gate_verdict"]
        run["submissions"][submission_id] = submission
        run["artifact_digests"].update({entry["artifact_id"]: entry["digest"] for entry in artifacts})
        run["pending_submissions"][agent_id] = submission
        del run["assignment_ids"][agent_id]
        _finish_dispatch(db, run, assignment_id, event_id)
        workers = {worker["id"] for worker in step.get("workers", [])} or {agent_id}
        joined = workers == run["pending_submissions"].keys()
        if joined:
            _advance(db, run, step)
        return _event(
            db, run, event_id, "step_accepted" if joined else "worker_submitted", command,
            actor=assignment_id, data={"submission_id": submission_id, "step_id": step_id},
            private_data={"review_observations": result["review_observations"]}
            if "review_observations" in result else None,
        )


def _invalidate_dispatches(db: sqlite3.Connection, run: Record) -> None:
    for effect in read_outbox(db, run["run_id"]):
        if effect["status"] == "pending":
            effect["status"] = "cancelled"
            write_effect(db, effect)
        elif effect["status"] == "claimed":
            effect["status"] = "uncertain"
            write_effect(db, effect)


def _rejection_packet(rejection: Record, run: Record) -> list[str]:
    if set(rejection) - {
        "event_id", "finding_ids", "category", "affected_artifact_id", "revision",
        "failed_check", "expected", "observed", "sanitized_evidence", "acceptance_conditions",
        "finding_ratings", "review_observations",
    }:
        _fail("REFUSE_PACKET", "unexpected fields in rejection packet")
    for key in ("category", "affected_artifact_id", "failed_check", "expected", "observed"):
        _require_text(rejection.get(key), "REFUSE_PACKET", key)
    if type(rejection.get("revision")) is not int or rejection["revision"] != run["revision"]:
        _stale("rejection revision is stale")
    findings = rejection.get("finding_ids")
    conditions = rejection.get("acceptance_conditions")
    if not isinstance(findings, list) or not findings or not isinstance(conditions, list) or not conditions:
        _fail("REFUSE_PACKET", "findings and acceptance conditions are required")
    for finding_id in findings:
        _require_text(finding_id, "REFUSE_PACKET", "finding_id")
    for condition in conditions:
        _require_text(condition, "REFUSE_PACKET", "acceptance_condition")
    evidence = _record(rejection.get("sanitized_evidence"), "REFUSE_PACKET")
    if (
        len(set(findings)) != len(findings) or not evidence
        or len(canonical_json(evidence).encode()) > 8192
        or not (type(evidence.get("exit_code")) is int or _DIGEST.fullmatch(str(evidence.get("evidence_digest", ""))))
    ):
        _fail("REFUSE_PACKET", "missing or invalid independent evidence")
    if "finding_ratings" in rejection:
        ratings = validate_review_findings(rejection["finding_ratings"], code="REFUSE_PACKET", caused_return=True)
        if {rating["finding_id"] for rating in ratings} != set(findings):
            _fail("REFUSE_PACKET", "ratings must match the rejection's finding IDs")
    if "review_observations" in rejection:
        observations = validate_review_findings(
            rejection["review_observations"], code="REFUSE_PACKET", caused_return=False,
        )
        if any(observation["finding_id"] in findings for observation in observations):
            _fail("REFUSE_PACKET", "advisory and blocking finding IDs must be distinct")
    return findings


def _attach_findings(
    run: Record, rejection: Record, findings: list[str], target: Record, reviewer_step: str,
) -> bool:
    target_step, agent_id = target["step_id"], target["agent_id"]
    target_digests = sorted(artifact["digest"] for artifact in target["artifacts"])
    evidence_hash = digest({
        "artifacts": target_digests,
        **{field: rejection[field] for field in ("failed_check", "expected", "observed", "sanitized_evidence")},
    })
    repair_packet = {
        key: value for key, value in rejection.items() if key not in {"finding_ratings", "review_observations"}
    }
    repeated = False
    for finding_id in findings:
        finding = run["findings"].get(finding_id)
        if finding is None:
            finding = {
                "finding_id": finding_id, "status": "open", "history": [],
                "verification_steps": [], "target_agents": {},
            }
            run["findings"][finding_id] = finding
        elif finding["status"] != "open":
            _fail("REFUSE_PACKET", "resolved finding IDs cannot be reassigned")
        elif not any(
            entry["reviewer_step_id"] == reviewer_step or entry["target_step_id"] == reviewer_step
            for entry in finding["history"]
        ):
            _fail("REFUSE_PACKET", "finding does not belong to this rejection chain")
        repeated |= any(
            entry["evidence_digest"] == evidence_hash and entry["target_step_id"] == target_step
            for entry in finding["history"]
        )
        finding["history"].append({
            "packet": repair_packet,
            "submission_id": target["submission_id"],
            "evidence_digest": evidence_hash,
            "reviewer_step_id": reviewer_step,
            "target_step_id": target_step,
        })
        finding["target_agents"][target_step] = agent_id
        if reviewer_step not in finding["verification_steps"]:
            finding["verification_steps"].append(reviewer_step)
        repairs = run["repairs"].setdefault(target_step, [])
        if finding_id not in repairs:
            repairs.append(finding_id)
    return repeated


def _rewind(
    run: Record, target: Record,
) -> None:
    target_step, target_agent = target["step_id"], target["agent_id"]
    step_ids = [step["step_id"] for step in _steps(run)]
    target_submissions = run["accepted"][target_step]
    run["pending_submissions"] = {
        worker: submission for worker, submission in target_submissions.items() if worker != target_agent
    }
    for step_id in step_ids[step_ids.index(target_step):]:
        run["accepted"].pop(step_id, None)
    run["superseded"].setdefault(target_step, {})[target_agent] = target["submission_id"]
    run["assignment_ids"] = {}
    run["message_assignment_ids"] = {}
    run["active_step_id"] = target_step
    run["revision"] += 1


def reject_submission(
    store: WorkflowStore, *, reviewer_assignment_id: str, submission_id: str,
    rejection: Mapping[str, object],
) -> Record:
    rejection = _record(rejection, "REFUSE_PACKET")
    event_id = _require_text(rejection.get("event_id"), "REFUSE_PACKET", "event_id")
    _require_text(submission_id, "REFUSE_PACKET", "submission_id")
    command = {
        "type": "reject", "assignment_id": reviewer_assignment_id, "submission_id": submission_id,
        "rejection": rejection,
    }
    with store.transaction() as db:
        replay = _replay(db, event_id, command)
        if replay is not None:
            return replay
        assignment, run = _assignment(db, reviewer_assignment_id)
        _current(run, assignment, "reject")
        findings = _rejection_packet(rejection, run)
        predecessor_ids = assignment["predecessor_submission_ids"]
        if not predecessor_ids:
            run["status"] = "paused"
            run["pause_reason"] = "REFUSE_NO_PREDECESSOR"
            _finish_dispatch(db, run, reviewer_assignment_id, event_id)
            _invalidate_dispatches(db, run)
            return _event(db, run, event_id, "paused", command, actor=reviewer_assignment_id,
                          data={"refusal": run["pause_reason"]})
        if submission_id not in predecessor_ids:
            _fail("REFUSE_NOT_PREDECESSOR", "submission is not an input to this assignment")
        target = run["submissions"][submission_id]
        artifact_ids = {entry["artifact_id"] for entry in target["artifacts"]}
        if rejection["affected_artifact_id"] not in artifact_ids | {submission_id}:
            _fail("REFUSE_PACKET", "affected artifact does not belong to the rejected submission")

        reviewer_step = assignment["step_id"]
        target_step = target["step_id"]
        repeated = _attach_findings(run, rejection, findings, target, reviewer_step)
        edge = canonical_json([reviewer_step, target_step])
        retries = run["retry_counts"].get(edge, 0)
        budgets = run["spec"]["budgets"]
        exhausted = (
            retries >= budgets["max_corrective_retries_per_edge"]
            or run["rejection_events"] >= budgets["max_rejection_events"]
            or run["attempts"][target_step] >= _step(run, target_step)["attempt_limit"]
        )
        if not exhausted:
            run["retry_counts"][edge] = retries + 1
            run["rejection_events"] += 1
        _rewind(run, target)
        _finish_dispatch(db, run, reviewer_assignment_id, event_id)
        _invalidate_dispatches(db, run)
        run["pause_reason"] = "REFUSE_BUDGET" if exhausted else "REFUSE_NO_PROGRESS" if repeated else None
        run["status"] = "paused" if run["pause_reason"] else "ready"
        return _event(
            db, run, event_id, "rejected", command, actor=reviewer_assignment_id,
            data={"submission_id": submission_id, "target_step_id": target_step,
                  "finding_ids": findings, "refusal": run["pause_reason"]},
            private_data={key: rejection[key] for key in ("finding_ratings", "review_observations") if key in rejection},
        )



def _edge(run: Record, from_step: str, to_step: str, kind: str) -> Record:
    for edge in run["spec"]["communication"]["edges"]:
        if edge["from_step_id"] == from_step and edge["to_step_id"] == to_step and kind in edge["kinds"]:
            return edge
    _fail("REFUSE_CHANNEL", "channel does not allow this message")


def _live_participants(db: sqlite3.Connection, run: Record, step_id: str, now: datetime) -> set[str]:
    if step_id == run["active_step_id"]:
        candidates = run["assignment_ids"].values()
    else:
        peer = run["message_assignment_ids"].get(step_id)
        candidates = [peer] if peer else []
    return {
        candidate for candidate in candidates
        if _timestamp(read_assignment(db, candidate)["deadline"], "REFUSE_CHANNEL") > now
    }


def create_message_assignment(
    store: WorkflowStore, *, run_id: str, expected_version: int, step_id: str,
    agent_id: str, provider: Mapping[str, object], provider_preference: Record | None = None,
) -> Record:
    """Activate a declared peer for messaging without granting workflow ownership."""
    agent_id = _require_text(agent_id, "REFUSE_ASSIGNMENT", "agent_id")
    with store.transaction() as db:
        run = _run(db, run_id)
        _version(run, expected_version)
        active = run["active_step_id"]
        peers = run["message_assignment_ids"]
        binding = _provider(run, provider)
        live = binding["transport_kind"] in LIVE_TRANSPORTS
        allowed_states = _ACTIVE if live else {"running"}
        if run["status"] not in allowed_states or run["revoked"] or step_id in peers or step_id == active:
            _fail("REFUSE_CHANNEL", "peer is not currently assignable")
        edges = run["spec"]["communication"]["edges"]
        if live:
            _edge(run, active, step_id, "question")
            _edge(run, step_id, active, "answer")
        elif not any({edge["from_step_id"], edge["to_step_id"]} == {active, step_id} for edge in edges):
            _fail("REFUSE_CHANNEL", "peer has no declared channel to the active step")
        step = _step(run, step_id)
        _paths(step, agent_id)
        assignment = _assignment_record(
            run, step, agent_id, binding, 0, predecessor=[],
            paths=[], actions=["message"],
        )
        assignment["required_checks"] = []
        write_assignment(db, assignment)
        peers[step_id] = assignment["assignment_id"]
        _event(db, run, _key(), "message_peer_assigned", {"type": "peer", "assignment": assignment},
               data={"assignment_id": assignment["assignment_id"],
                     **({"provider_preference": provider_preference} if provider_preference else {})})
        return assignment


def _current_messages(run: Record) -> list[Record]:
    active = run["active_step_id"]
    return [
        entry for entry in run["messages"]
        if entry["revision"] == run["revision"] and entry["active_step_id"] == active
        and entry["active_attempt"] == run["attempts"].get(active)
    ]


def _question_exchange(run: Record, question_id: str) -> tuple[Record, list[Record]]:
    messages = _current_messages(run)
    question = next((m for m in messages if m["message_id"] == question_id
                     and m["kind"] == "question"), None)
    if not question:
        _stale("question is missing from the current attempt")
    return question, [m for m in messages if m["correlation_id"] == question["correlation_id"] and m != question]


def _current_message_turn(db: sqlite3.Connection, run: Record, payload: Record) -> Record:
    """Resolve the participants from the recorded exchange, never from caller credentials."""
    question, replies = _question_exchange(run, payload["question_id"])
    worker_step = run["active_step_id"]
    peer_step = question["recipient_step_id"]
    worker_id = question["sender_assignment_id"]
    if worker_id not in run["assignment_ids"].values():
        _stale("asking worker is no longer assigned")

    def participant(assignment_id: str, step: str, action: str) -> Record:
        assignment = read_assignment(db, assignment_id)
        if not assignment or assignment["step_id"] != step or any(
            assignment.get(key) != run.get(key) for key in ("run_id", "organization_id", "team_id")
        ):
            _stale("question participant outside run scope")
        _current(run, assignment, action)
        return assignment

    if payload["turn_kind"] == "peer_answer":
        peer_id = run["message_assignment_ids"].get(peer_step)
        if not peer_id or _timestamp(question["expires_at"], "REFUSE_CHANNEL") <= _now():
            _stale("peer is missing or question expired")
        participant(worker_id, worker_step, "message")
        target = participant(peer_id, peer_step, "message")
        _edge(run, worker_step, peer_step, "question")
        reverse = _edge(run, peer_step, worker_step, "answer")
        if replies or sum(m["sender_step_id"] == peer_step and m["recipient_step_id"] == worker_step
                          for m in _current_messages(run)) >= reverse["max_rounds"]:
            _fail("REFUSE_CHANNEL", "question already answered or round budget exhausted")
    elif payload["turn_kind"] == "worker_continue":
        # Delivery already verified the peer and the question's time window.
        if len(replies) != 1 or replies[0]["kind"] != "answer" or (
            replies[0]["sender_step_id"] != peer_step or replies[0]["recipient_step_id"] != worker_step
        ):
            _fail("REFUSE_CHANNEL", "continuation requires a matching answer")
        target = participant(worker_id, worker_step, "submit")
    else:
        _fail("REFUSE_OUTBOX", "invalid message turn")
    if target["provider"]["transport_kind"] not in LIVE_TRANSPORTS:
        _fail("REFUSE_PROVIDER", "message turn requires a live target")
    if payload.get("assignment_id", target["assignment_id"]) != target["assignment_id"]:
        _stale("message turn assignment changed")
    return target


def queue_message_turn(
    store: WorkflowStore, *, run_id: str, expected_version: int, question_id: str, turn_kind: str,
) -> Record:
    """Serialize root creation with competing requests. Only reconciliation creates replacements."""
    with store.transaction() as db:
        run = _run(db, run_id)
        _version(run, expected_version)
        payload = {"turn_kind": turn_kind, "question_id": question_id}
        target = _current_message_turn(db, run, payload)
        for effect in read_outbox(db, run_id):
            if all(effect["payload"].get(key) == value for key, value in payload.items()):
                _stale("message turn already queued")
        payload["assignment_id"] = target["assignment_id"]
        return _effect(db, run, "dispatch", payload)


def send_message(
    store: WorkflowStore, *, sender_assignment_id: str, recipient_step_id: str,
    message: Mapping[str, object],
) -> Record:
    message = _record(message, "REFUSE_CHANNEL")
    event_id = _require_text(message.get("message_id"), "REFUSE_CHANNEL", "message_id")
    if message.get("sender_assignment_id") != sender_assignment_id or message.get("recipient_step_id") != recipient_step_id:
        _fail("REFUSE_CHANNEL", "sender or recipient does not match message")
    if set(message) - {
        "message_id", "sender_assignment_id", "recipient_step_id", "correlation_id", "revision",
        "kind", "body", "created_at", "expires_at",
    }:
        _fail("REFUSE_CHANNEL", "unexpected message fields")
    command = {"type": "message", "message": message}
    with store.transaction() as db:
        replay = _replay(db, event_id, command)
        if replay is not None:
            return replay
        assignment, run = _assignment(db, sender_assignment_id)
        _current(run, assignment, "message")
        kind = message.get("kind")
        sender_step = assignment["step_id"]
        edge = _edge(run, sender_step, recipient_step_id, kind)
        now = _now()
        live_recipients = _live_participants(db, run, recipient_step_id, now)
        if not live_recipients:
            _fail("REFUSE_CHANNEL", "recipient has no current participant")
        if type(message.get("revision")) is not int or message["revision"] != run["revision"]:
            _stale("message revision is stale")
        created_at = _timestamp(message.get("created_at"), "REFUSE_CHANNEL")
        expires_at = _timestamp(message.get("expires_at"), "REFUSE_CHANNEL")
        if not created_at <= now < expires_at or expires_at - created_at > timedelta(
            seconds=edge.get("max_elapsed_seconds", 600)
        ):
            _fail("REFUSE_CHANNEL", "message is outside its allowed time window")
        body = message.get("body")
        if not isinstance(body, str) or not body.strip() or len(body.encode()) > edge["max_body_bytes"]:
            _fail("REFUSE_CHANNEL", "message exceeds channel body limits")
        correlation = _require_text(message.get("correlation_id"), "REFUSE_CHANNEL", "correlation_id")
        active_attempt = run["attempts"][run["active_step_id"]]
        current_messages = _current_messages(run)
        correlated = [entry for entry in current_messages if entry["correlation_id"] == correlation]
        if kind == "answer":
            if len(correlated) != 1 or not (
                correlated[0]["kind"] == "question"
                and correlated[0]["sender_step_id"] == recipient_step_id
                and correlated[0]["sender_assignment_id"] in live_recipients
                and correlated[0]["recipient_step_id"] == sender_step
                and _timestamp(correlated[0]["expires_at"], "REFUSE_CHANNEL") > now
            ):
                _fail("REFUSE_CHANNEL", "answer requires a live reverse question")
        elif correlated:
            _fail("REFUSE_CHANNEL", "correlation ID already in use")
        direction_count = sum(
            entry["sender_step_id"] == sender_step and entry["recipient_step_id"] == recipient_step_id
            for entry in current_messages
        )
        if direction_count >= edge["max_rounds"]:
            _fail("REFUSE_CHANNEL", "message round budget exhausted")
        run["messages"].append({
            **message, "sender_step_id": sender_step, "active_step_id": run["active_step_id"],
            "active_attempt": active_attempt,
        })
        return _event(
            db, run, event_id, "message", command, actor=sender_assignment_id, increment=False,
            data={"message_id": event_id, "correlation_id": correlation, "recipient_step_id": recipient_step_id},
        )


def _pause(db: sqlite3.Connection, run: Record, reason: str) -> None:
    run["status"] = "paused"
    run["pause_reason"] = reason
    run["assignment_ids"] = {}
    run["message_assignment_ids"] = {}
    _invalidate_dispatches(db, run)


def revoke_run(store: WorkflowStore, *, run_id: str, expected_version: int, reason: str) -> Record:
    reason = _require_text(reason, "REFUSE_POLICY", "revocation reason")
    with store.transaction() as db:
        run = _run(db, run_id)
        _version(run, expected_version)
        if run["status"] in {"complete", "cancelled"}:
            _stale("run is terminal")
        run["revoked"] = True
        _pause(db, run, "REFUSE_POLICY")
        return _event(db, run, _key(), "revoked", {"reason": reason}, data={"reason": reason})


def cancel_run(store: WorkflowStore, *, run_id: str, expected_version: int, reason: str) -> Record:
    reason = _require_text(reason, "REFUSE_RUN", "cancellation reason")
    with store.transaction() as db:
        run = _run(db, run_id)
        _version(run, expected_version)
        if run["status"] in {"complete", "cancelled"}:
            _stale("run is terminal")
        _pause(db, run, "cancelled")
        run["status"] = "cancelled"
        return _event(db, run, _key(), "cancelled", {"reason": reason}, data={"reason": reason})


def pause_expired(store: WorkflowStore, *, run_id: str, expected_version: int) -> Record:
    with store.transaction() as db:
        run = _run(db, run_id)
        _version(run, expected_version)
        if run["status"] != "running" or not any(
            _timestamp(read_assignment(db, assignment)["deadline"], "REFUSE_ASSIGNMENT") <= _now()
            for assignment in run["assignment_ids"].values()
        ):
            _stale("no current assignment has expired")
        _pause(db, run, "REFUSE_TIMEOUT")
        return _event(db, run, _key(), "timed_out", {"type": "timeout"}, data={"pause_reason": run["pause_reason"]})


def resume_run(
    store: WorkflowStore, *, run_id: str, expected_version: int, decision: Mapping[str, object],
) -> Record:
    decision = _record(decision, "REFUSE_RESUME")
    event_id = _require_text(decision.get("event_id"), "REFUSE_RESUME", "event_id")
    _require_text(decision.get("actor_id"), "REFUSE_RESUME", "actor_id")
    _require_text(decision.get("reason"), "REFUSE_RESUME", "reason")
    command = {"type": "resume", "run_id": run_id, "expected_version": expected_version, "decision": decision}
    with store.transaction() as db:
        replay = _replay(db, event_id, command)
        if replay is not None:
            return replay
        run = _run(db, run_id)
        _version(run, expected_version)
        if (
            run["status"] != "paused" or run["pause_reason"] == "REFUSE_BUDGET"
            or run["active_step_id"] is None
            or any(effect["status"] in {"claimed", "uncertain"} for effect in read_outbox(db, run_id))
        ):
            _fail("REFUSE_RESUME", "run has an unresolved budget, hook or dispatch dependency")
        if run["revoked"] and decision.get("policy_resolved") is not True:
            _fail("REFUSE_RESUME", "revoked policy needs an audited resolution")
        step = _step(run, run["active_step_id"])
        if run["attempts"].get(step["step_id"], 0) >= step["attempt_limit"]:
            _fail("REFUSE_RESUME", "no attempt available")
        run["revoked"] = False
        run["assignment_ids"] = {}
        run["message_assignment_ids"] = {}
        run["status"] = "ready"
        run["pause_reason"] = None
        return _event(db, run, event_id, "resumed", command, data={
            "actor_id": decision["actor_id"], "reason": decision["reason"],
        }, run_receipt=True)


def claim_outbox(
    store: WorkflowStore, *, effect_id: str, expected_version: int | None = None,
) -> Record:
    """Claim an effect once. A process restart leaves the claim for reconciliation."""
    with store.transaction() as db:
        effect = read_effect(db, effect_id)
        if effect is None or effect.get("effect_id") != effect_id or effect.get("status") != "pending":
            _stale("outbox effect is not pending")
        run = _run(db, _require_text(effect.get("run_id"), "REFUSE_OUTBOX", "run_id"))
        if run["organization_id"] != effect.get("organization_id"):
            _fail("REFUSE_OUTBOX", "effect does not belong to the run organization")
        if expected_version is not None:
            _version(run, expected_version)
        if run["revoked"] or run["revision"] != effect.get("revision"):
            _stale("outbox effect is no longer authorized")
        effect["operation_id"] = operation_id(db, effect)
        if "turn_kind" in effect["payload"]:
            _current_message_turn(db, run, effect["payload"])
            effect["usage"] = _usage(None)
        elif effect["kind"] == "dispatch":
            assignment = read_assignment(db, effect["payload"]["assignment_id"])
            if assignment is None:
                _fail("REFUSE_OUTBOX", "dispatch assignment is missing")
            _current(run, assignment, "submit")
        elif run["status"] != "completion_pending":
            _stale("completion effect is no longer authorized")
        effect["status"] = "claimed"
        write_effect(db, effect)
        return effect


def reconcile_outbox(
    store: WorkflowStore, *, effect_id: str, outcome: str,
    run_id: str | None = None, expected_version: int | None = None,
    decision: Mapping[str, object] | None = None, usage: Mapping[str, object] | None = None,
) -> Record:
    """Record a trusted transport observation. Only proven non-delivery allows retry."""
    if outcome not in {"succeeded", "failed", "uncertain", "not_delivered"}:
        _fail("REFUSE_OUTBOX", "unsupported outcome")
    command = {"type": "outbox_reconciliation", "effect_id": effect_id, "outcome": outcome}
    if decision is not None:
        decision = _record(decision, "REFUSE_OUTBOX")
        event_id = _require_text(decision.get("event_id"), "REFUSE_OUTBOX", "event_id")
        _require_text(decision.get("actor_id"), "REFUSE_OUTBOX", "actor_id")
        _require_text(decision.get("reason"), "REFUSE_OUTBOX", "reason")
        command.update({"run_id": run_id, "expected_version": expected_version, "decision": decision})
    else:
        event_id = _key()
    with store.transaction() as db:
        effect = read_effect(db, effect_id)
        if (
            effect is None or effect.get("effect_id") != effect_id
            or (run_id is not None and effect.get("run_id") != run_id)
        ):
            _fail("REFUSE_OUTBOX", "unknown outbox effect")
        run = _run(db, _require_text(effect.get("run_id"), "REFUSE_OUTBOX", "run_id"))
        if run["organization_id"] != effect.get("organization_id"):
            _fail("REFUSE_OUTBOX", "effect does not belong to the run organization")
        if decision is not None:
            replay = _replay(db, event_id, command)
            if replay is not None:
                return replay["effect"]
            _version(run, expected_version)
        turn = "turn_kind" in effect["payload"]
        if turn and outcome == "not_delivered" and decision is None:
            _fail("REFUSE_OUTBOX", "message retry requires an audited decision")
        if usage is not None:
            if decision is not None or effect["kind"] != "dispatch":
                _fail("REFUSE_OUTBOX", "usage requires a trusted dispatch observation")
            normalized = _usage(usage)
            if effect.get("usage", {}).get("status") == "available" and effect["usage"] != normalized:
                _stale("dispatch usage already recorded")
            effect["usage"] = normalized
        # A fresh operator decision needs an audit receipt even if delivery stays uncertain.
        if decision is None and effect.get("status") == outcome:
            if usage is not None:
                write_effect(db, effect)
            return effect
        if effect.get("status") not in ("claimed", "uncertain"):
            _stale("outbox effect is not awaiting reconciliation")
        effect["operation_id"] = operation_id(db, effect)
        current = run["revision"] == effect["revision"] and not run["revoked"]
        effect["status"] = outcome
        write_effect(db, effect)
        retry = None
        changed_run = False
        retry_budget = run["transport_retries"] < run["spec"]["budgets"]["max_transport_retries"]
        if effect["kind"] == "hook":
            if current and run["status"] == "completion_pending":
                if outcome == "succeeded":
                    run["status"] = "complete"
                elif outcome == "not_delivered" and retry_budget:
                    run["transport_retries"] += 1
                    retry = _effect(db, run, "hook", effect["payload"], replaces=effect_id)
                elif outcome in {"failed", "not_delivered"}:
                    run["status"] = "hook_failed"
                    run["pause_reason"] = "REFUSE_HOOK"
                changed_run = outcome != "uncertain"
        elif current and run["status"] == "running" and outcome in {"failed", "not_delivered"}:
            assignment = read_assignment(db, effect["payload"]["assignment_id"])
            if assignment is None:
                _fail("REFUSE_OUTBOX", "dispatch assignment is missing")
            eligible = run["assignment_ids"].get(assignment["agent_id"]) == assignment["assignment_id"]
            if turn:
                try:
                    _current_message_turn(db, run, effect["payload"])
                    eligible = True
                except WorkflowContractError:
                    # Audit late observations without reviving an expired or superseded exchange.
                    eligible = False
            if eligible:
                if outcome == "not_delivered" and retry_budget and (
                    _timestamp(assignment["deadline"], "REFUSE_ASSIGNMENT") > _now()
                ):
                    run["transport_retries"] += 1
                    retry = _effect(db, run, "dispatch", effect["payload"], replaces=effect_id)
                else:
                    reason = "REFUSE_TRANSPORT"
                    if outcome == "not_delivered":
                        reason = "REFUSE_TIMEOUT" if retry_budget else "REFUSE_BUDGET"
                    _pause(db, run, reason)
                changed_run = True
        details = {"effect_id": effect_id, "outcome": outcome, "effect": effect}
        if retry is not None:
            details["retry_effect_id"] = retry["effect_id"]
        if decision is not None:
            details.update({"actor_id": decision["actor_id"], "reason": decision["reason"]})
        if changed_run or decision is not None:
            _event(db, run, event_id, f"{effect['kind']}_reconciled", command, data=details)
        return effect
