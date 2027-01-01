"""Read durable workflow state and report the next safe operator action."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from . import workflow_engine
from .workflow_spec import WorkflowContractError
from .workflow_store import Record, WorkflowStore, digest, read_assignment, read_effect, read_run


_PAUSE_REASONS = {
    "REFUSE_BUDGET", "REFUSE_FINDINGS_OPEN", "REFUSE_HOOK", "REFUSE_NO_PREDECESSOR",
    "REFUSE_NO_PROGRESS", "REFUSE_POLICY", "REFUSE_TIMEOUT", "REFUSE_TRANSPORT",
}
_UNAVAILABLE = "REFUSE_RUN: managed run is unavailable in this organization and repository"


def _in_scope(record: Record | None, run_id: str, organization_id: str) -> bool:
    return (
        isinstance(record, dict) and record.get("run_id") == run_id
        and record.get("organization_id") == organization_id
    )


def _delivery_identity(db: sqlite3.Connection, run: Record, effect: Record) -> Record:
    """Bind the logical operation to its assignment or accepted submissions.

    Every retry of one operation gives the same identity. The digest leaves out role
    instructions and project files, which the controller reads and checks again when it sends.
    """
    if effect["kind"] == "dispatch":
        content = read_assignment(db, effect["payload"]["assignment_id"])
        if not _in_scope(content, run["run_id"], run["organization_id"]):
            raise WorkflowContractError(_UNAVAILABLE)
    else:
        content = run["accepted"]
    return {
        "operation_id": workflow_engine.operation_id(db, effect),
        "payload_digest": digest({
            **{key: effect[key] for key in ("organization_id", "run_id", "kind", "revision", "payload")},
            "content": content,
        }),
    }


def delivery_identity(store: WorkflowStore, *, effect_id: str) -> Record:
    """Read the identity that a receiver must commit together with its effect."""
    with store.transaction(write=False) as db:
        effect = read_effect(db, effect_id)
        if effect is None or effect.get("effect_id") != effect_id:
            raise WorkflowContractError("REFUSE_OUTBOX: unknown outbox effect")
        run = read_run(db, effect["run_id"])
        if run is None or not _in_scope(effect, run["run_id"], run["organization_id"]):
            raise WorkflowContractError(_UNAVAILABLE)
        return _delivery_identity(db, run, effect)


def check_delivery(identity: Record, lookup: Callable[[str], Mapping[str, object] | None]) -> Record:
    """Compare a receiver's durable receipt with the expected identity, without changing the run.

    Stop the sender first. The lookup returns the receipt for an operation ID, or None only
    when the receiver can prove that it has no receipt and no delivery in progress. Any error
    or unusable answer leaves the status unknown.
    """
    status, outcome = "unknown", "uncertain"
    try:
        receipt = lookup(identity["operation_id"])
    except Exception:
        pass
    else:
        if receipt is None:
            status, outcome = "not_delivered", "not_delivered"
        elif isinstance(receipt, Mapping) and receipt.get("operation_id") == identity["operation_id"]:
            received = receipt.get("payload_digest")
            if received == identity["payload_digest"]:
                status, outcome = "delivered", "succeeded"
            elif isinstance(received, str) and received:
                status = "conflict"
    return {**identity, "delivery_status": status, "outcome": outcome}


def _effect_action(db: sqlite3.Connection, effect: Record, action: str) -> Record:
    return {
        "action": action,
        **({"turn_kind": effect["payload"]["turn_kind"]} if "turn_kind" in effect["payload"] else {}),
        **{key: effect[key] for key in ("effect_id", "kind", "status", "revision")},
        "operation_id": workflow_engine.operation_id(db, effect),
    }


def _next_actions(
    db: sqlite3.Connection, run: Record, step: Record | None, effects: list[Record],
    rework_worker_id: str | None,
) -> tuple[list[str], list[Record]]:
    status = run["status"]
    pause_reason = run["pause_reason"]
    reasons = [pause_reason] if pause_reason in _PAUSE_REASONS else []
    assignments = {
        worker: read_assignment(db, assignment_id)
        for worker, assignment_id in run["assignment_ids"].items()
    }
    if any(not _in_scope(assignment, run["run_id"], run["organization_id"])
           for assignment in assignments.values()):
        raise WorkflowContractError(_UNAVAILABLE)
    now = datetime.now(UTC)
    expired = sorted(
        worker for worker, assignment in assignments.items()
        if datetime.fromisoformat(assignment["deadline"]) <= now
    )
    budget_exhausted = step is not None and status in {"ready", "paused"} and (
        run["attempts"].get(step["step_id"], 0) >= step["attempt_limit"]
    )
    for blocked, reason in (
        (expired, "REFUSE_TIMEOUT"),
        (budget_exhausted, "REFUSE_BUDGET"),
        (run["revoked"], "REFUSE_POLICY"),
    ):
        if blocked and reason not in reasons:
            reasons.append(reason)

    unresolved = [effect for effect in effects if effect["status"] in {"claimed", "uncertain"}]
    if unresolved:
        return ["REFUSE_OUTBOX", *reasons], [
            {
                **_effect_action(db, effect, "reconcile"),
                "payload_digest": _delivery_identity(db, run, effect)["payload_digest"],
                "delivery_status": "unknown",
                "instruction": (
                    "If delivery is still in progress, wait. After interruption, verify the outcome "
                    "with the transport or receiver. Report not_delivered only with proof. "
                    "If the receiver cannot confirm, keep the outcome uncertain."
                ),
            }
            for effect in unresolved
        ]

    if status in {"complete", "cancelled", "hook_failed"}:
        return reasons, [{"action": "none"}]
    if "REFUSE_BUDGET" in reasons:
        return reasons, [{"action": "resolve-blocker"}]
    if run["revoked"]:
        return reasons, [{"action": "resolve-policy"}]
    if status == "paused":
        return reasons, [{"action": "resume" if step is not None else "resolve-blocker"}]
    if expired:
        return reasons, [{"action": "pause-expired", "worker_ids": expired}]

    pending = [
        effect for effect in effects
        if effect["status"] == "pending" and effect["revision"] == run["revision"]
    ]
    if status == "completion_pending":
        hooks = [effect for effect in pending if effect["kind"] == "hook"]
        if len(hooks) != 1:
            return ["REFUSE_HOOK"], [{"action": "resolve-blocker"}]
        return reasons, [
            {**_effect_action(db, hooks[0], "complete"), "instruction": "Use a trusted hook handler."}
        ]
    if status in {"ready", "running"} and step is not None:
        actions = []
        for effect in pending:
            if effect["kind"] != "dispatch":
                continue
            payload = effect["payload"]
            if "turn_kind" in payload:
                try:
                    workflow_engine._current_message_turn(db, run, payload)
                except WorkflowContractError:
                    continue
            elif payload["assignment_id"] not in run["assignment_ids"].values():
                continue
            actions.append(_effect_action(db, effect, "retry-dispatch"))
        if actions:
            return reasons, actions
        workers = [worker["id"] for worker in step.get("workers", [])]
        if not workers and not assignments:
            workers = [rework_worker_id or step["role_id"]]
        actions = [
            {"action": "dispatch", "worker_id": worker} for worker in workers
            if worker not in assignments and worker not in run["pending_submissions"]
        ]
        if assignments:
            actions.append({"action": "wait-for-workers", "worker_ids": sorted(assignments)})
        if actions:
            return reasons, actions
    return ["REFUSE_RUN"], [{"action": "resolve-blocker"}]


def recovery_plan(
    store: WorkflowStore | Path, *, run_id: str, organization_id: str,
    repository_id: str | None = None,
) -> Record:
    """Take a consistent read-only snapshot. A canonical path also works before any store exists."""
    path = store if isinstance(store, Path) else store.path
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            row = db.execute(
                "SELECT state FROM runs WHERE run_id = ? AND organization_id = ?",
                (run_id, organization_id),
            ).fetchone()
            if row is None:
                raise WorkflowContractError(_UNAVAILABLE)
            run = json.loads(row[0])
            if not _in_scope(run, run_id, organization_id) or (
                repository_id is not None and run.get("repository_id") != repository_id
            ):
                raise WorkflowContractError(_UNAVAILABLE)
            effects = []
            for effect_id, record in db.execute(
                "SELECT effect_id, record FROM outbox WHERE run_id = ? ORDER BY rowid", (run_id,)
            ):
                effect = json.loads(record)
                if not _in_scope(effect, run_id, organization_id) or effect.get("effect_id") != effect_id:
                    raise WorkflowContractError(_UNAVAILABLE)
                effects.append(effect)
            active_step_id = run["active_step_id"]
            step = next((item for item in run["spec"]["steps"] if item["step_id"] == active_step_id), None)
            rework_workers = run["superseded"].get(active_step_id, {})
            rework_worker_id = next(iter(rework_workers)) if len(rework_workers) == 1 else None
            reasons, actions = _next_actions(db, run, step, effects, rework_worker_id)
    except (sqlite3.Error, json.JSONDecodeError):
        raise WorkflowContractError(_UNAVAILABLE) from None

    return {
        **{key: run[key] for key in ("run_id", "organization_id", "workflow_id", "active_step_id",
                                    "version", "revision", "status")},
        "rework_worker_id": rework_worker_id,
        "blocked_reasons": reasons,
        "next_actions": actions,
    }
