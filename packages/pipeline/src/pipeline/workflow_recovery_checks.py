"""Run offline recovery controls against a disposable managed workflow."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from . import workflow_engine as engine
from .workflow_spec import WorkflowContractError
from .workflow_store import Record, WorkflowStore


_ORG = "recovery-control"
_RUN = "offline-recovery"
_PROVIDER = {
    "provider_id": "local-control",
    "organization_id": _ORG,
    "requested_model": "fixture",
    "transport_kind": "mock",
    "auth_mode": "offline",
}


class _ControlFailure(Exception):
    """A fixed diagnostic for an observed control failure."""


def _expect(condition: bool, fault: str) -> None:
    if not condition:
        raise _ControlFailure(fault)


def _refused(code: str, action, **kwargs) -> bool:
    try:
        action(**kwargs)
    except WorkflowContractError as exc:
        return str(exc).startswith(f"{code}:")
    return False


def _step(step_id: str, *workers: str) -> Record:
    step = {
        "step_id": step_id,
        "role_id": step_id,
        "required_policy_ids": [],
        "exclusive_paths": [],
        "output_contract": "result-v1",
        "required_checks": ["unit"],
        "attempt_limit": 2,
    }
    if workers:
        step["exclusive_paths"] = [f"src/{step_id}/"]
        step["workers"] = [
            {"id": worker, "assigned_paths": [f"src/{step_id}/{worker}/"]} for worker in workers
        ]
    return step


def _start(directory: Path, *steps: Record) -> WorkflowStore:
    store = WorkflowStore(directory / "workflow.sqlite3")
    engine.create_run(
        store, organization_id=_ORG, repository_id="synthetic-repository", root_session_id=_RUN,
        baseline_digest="sha256:" + "0" * 64,
        spec={
            "schema_version": 2,
            "workflow_id": "offline-recovery.v2",
            "organization_id": _ORG,
            "name": "Offline recovery",
            "steps": list(steps),
            "budgets": {
                "max_corrective_retries_per_edge": 1,
                "max_rejection_events": 1,
                "max_transport_retries": 1,
            },
            "completion": {"hook_id": "fake-completion", "require_all_steps_accepted": True},
        },
    )
    return store


def _state(store: WorkflowStore) -> Record:
    return store.get_run(_RUN, organization_id=_ORG)


def _assign(store: WorkflowStore, step: str, worker: str, *artifacts: str) -> Record:
    return engine.create_assignment(
        store, run_id=_RUN, expected_version=_state(store)["version"],
        step_id=step, agent_id=worker, provider=_PROVIDER, input_artifact_ids=artifacts,
    )


def _result(assignment: Record, label: str, *, supersedes: str | None = None) -> Record:
    return {
        "result_id": label,
        "assignment_id": assignment["assignment_id"],
        "output_contract_version": assignment["output_contract"],
        "artifacts": [{"artifact_id": f"art-{label}", "sha256": "a" * 64, "immutable": True}],
        "checks": [
            {"check_id": "unit", "exit_code": 0, "observed_result": "pass",
             "evidence_digest": "sha256:" + "b" * 64},
        ],
        "supersedes_submission_id": supersedes,
        "finding_dispositions": {"control-finding": "fixed"} if supersedes else {},
    }


def _submit(store: WorkflowStore, assignment: Record, label: str, **kwargs) -> Record:
    return engine.submit_result(
        store, assignment_id=assignment["assignment_id"], result=_result(assignment, label, **kwargs),
    )


def _effect(store: WorkflowStore, *, kind: str = "dispatch", status: str = "pending") -> Record:
    effects = [
        effect for effect in store.list_outbox(_RUN)
        if effect["kind"] == kind and effect["status"] == status
    ]
    _expect(len(effects) == 1, "Expected one outbox effect in the requested state.")
    return effects[0]


def _plan(store: WorkflowStore) -> Record:
    from .workflow_recovery import recovery_plan

    return recovery_plan(store, run_id=_RUN, organization_id=_ORG)


def _expect_action(store: WorkflowStore, action: str, effect: Record) -> None:
    actions = _plan(store)["next_actions"]
    _expect(
        [(entry["action"], entry.get("effect_id"), entry.get("operation_id"), entry.get("status"))
         for entry in actions] == [(action, effect["effect_id"], effect["operation_id"], effect["status"])],
        "Recovery reported the wrong action or operation for the persisted effect.",
    )


def _deliver(log: Path, effect: Record) -> None:
    # The fake target records every delivery, so duplication cannot be hidden by deduplication.
    with log.open("a", encoding="utf-8") as stream:
        stream.write(effect["operation_id"] + "\n")


def _deliveries(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


class DeliveryConflict(Exception):
    """The receiver already committed other work under this operation ID."""


class SyntheticReceiver:
    """A local receiver that commits its effect and receipt in one SQLite transaction."""

    def __init__(self, path: Path):
        self.path = path
        with closing(self._open()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS receipts (operation_id TEXT PRIMARY KEY, payload_digest TEXT NOT NULL)")
            # Effects have no unique key, so a repeated effect stays visible.
            db.execute("CREATE TABLE IF NOT EXISTS effects (operation_id TEXT NOT NULL)")

    def _open(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=15, isolation_level=None)

    def deliver(
        self, identity: Record, *, before_commit: Callable[[], None] = lambda: None,
        after_commit: Callable[[], None] = lambda: None,
    ) -> Record:
        """Apply a delivery once. The callbacks let a control interrupt either side of the commit."""
        operation, payload = identity["operation_id"], identity["payload_digest"]
        # Closing the connection without a commit rolls the transaction back.
        with closing(self._open()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload_digest FROM receipts WHERE operation_id = ?", (operation,)).fetchone()
            if row is None:
                db.execute("INSERT INTO receipts VALUES (?, ?)", (operation, payload))
                db.execute("INSERT INTO effects VALUES (?)", (operation,))
            elif row[0] != payload:
                raise DeliveryConflict("The operation ID already belongs to another payload.")
            before_commit()
            db.execute("COMMIT")
        after_commit()
        return {"operation_id": operation, "payload_digest": payload}

    def lookup(self, operation_id: str) -> Record | None:
        with closing(self._open()) as db:
            # Wait for a delivery in progress. Reading past it would report a false non-delivery.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload_digest FROM receipts WHERE operation_id = ?", (operation_id,),
            ).fetchone()
        return {"operation_id": operation_id, "payload_digest": row[0]} if row else None

    def effect_count(self, operation_id: str | None = None) -> int:
        with closing(self._open()) as db:
            return db.execute(
                "SELECT COUNT(*) FROM effects WHERE ? IS NULL OR operation_id = ?", (operation_id, operation_id),
            ).fetchone()[0]


def _identity(store: WorkflowStore, effect: Record) -> Record:
    from .workflow_recovery import delivery_identity

    return delivery_identity(store, effect_id=effect["effect_id"])


def _check(identity: Record, lookup: Callable[[str], Record | None]) -> tuple[str, str]:
    from .workflow_recovery import check_delivery

    result = check_delivery(identity, lookup)
    return result["delivery_status"], result["outcome"]


def _pending_restart(directory: Path) -> None:
    store = _start(directory, _step("work"))
    _assign(store, "work", "worker")
    pending = _effect(store)

    store = WorkflowStore(store.path)
    _expect(_effect(store) == pending, "The pending dispatch changed after reopening SQLite.")
    _expect_action(store, "retry-dispatch", pending)
    claimed = engine.claim_outbox(store, effect_id=pending["effect_id"])
    _expect(
        claimed["status"] == "claimed" and claimed["operation_id"] == pending["operation_id"],
        "The pending dispatch was not claimed under the original operation ID.",
    )


def _undelivered_retry(directory: Path) -> None:
    store = _start(directory, _step("work"))
    assignment = _assign(store, "work", "worker")
    original = _effect(store)
    effect_id = original["effect_id"]
    claimed = engine.claim_outbox(store, effect_id=effect_id)

    store = WorkflowStore(store.path)
    _expect(_effect(store, status="claimed") == claimed, "The claim did not survive reopening SQLite.")
    _expect_action(store, "reconcile", claimed)
    _expect(
        _refused("REFUSE_STALE", engine.claim_outbox, store=store, effect_id=effect_id),
        "A claimed dispatch could be repeated without reconciliation.",
    )
    target = directory / "target.log"
    _expect(_deliveries(target) == [], "The target already recorded a delivery.")
    command = {
        "effect_id": effect_id, "outcome": "not_delivered", "run_id": _RUN,
        "expected_version": _state(store)["version"],
        "decision": {"event_id": "transport-checked", "actor_id": "control-operator",
                     "reason": "The fake target has no delivery receipt."},
    }
    engine.reconcile_outbox(store, **command)
    retry = _effect(store)

    store = WorkflowStore(store.path)
    engine.reconcile_outbox(store, **command)
    _expect(
        _effect(store) == retry and _state(store)["transport_retries"] == 1
        and len(store.list_outbox(_RUN)) == 2
        and sum(event["event_id"] == "transport-checked" for event in store.list_events(_RUN)) == 1,
        "Replaying non-delivery created a second retry or recorded a duplicate event.",
    )
    _expect(
        retry["replaces_effect_id"] == effect_id and retry["effect_id"] != effect_id
        and retry["operation_id"] == original["operation_id"]
        and retry["payload"] == {"assignment_id": assignment["assignment_id"]},
        "The retry changed the logical operation or its assignment.",
    )
    _expect_action(store, "retry-dispatch", retry)
    claimed = engine.claim_outbox(store, effect_id=retry["effect_id"])
    _deliver(target, claimed)
    engine.reconcile_outbox(store, effect_id=retry["effect_id"], outcome="succeeded")
    _expect(
        _deliveries(target) == [original["operation_id"]],
        "Retry did not produce exactly one delivery under the original operation ID.",
    )


def _committed_restart(directory: Path) -> None:
    store = _start(directory, _step("work"))
    assignment = _assign(store, "work", "worker")
    submission = _submit(store, assignment, "finished-work")
    pending = _effect(store, kind="hook")
    _expect_action(store, "complete", pending)
    effect_id = pending["effect_id"]
    claimed = engine.claim_outbox(store, effect_id=effect_id)
    target = directory / "target.log"
    _deliver(target, claimed)

    store = WorkflowStore(store.path)
    _expect(_submit(store, assignment, "finished-work") == submission, "A result replay changed its receipt.")
    _expect_action(store, "reconcile", claimed)
    _expect(
        _refused("REFUSE_STALE", engine.claim_outbox, store=store, effect_id=effect_id),
        "An effect committed at the target could be claimed again before verification.",
    )
    _expect(
        _deliveries(target) == [pending["operation_id"]],
        "The target receipt did not match the claimed operation.",
    )
    command = {
        "effect_id": effect_id, "outcome": "succeeded", "run_id": _RUN,
        "expected_version": _state(store)["version"],
        "decision": {"event_id": "verified-commit", "actor_id": "control-operator",
                     "reason": "The fake target recorded the operation."},
    }
    receipt = engine.reconcile_outbox(store, **command)

    store = WorkflowStore(store.path)
    _expect(
        engine.reconcile_outbox(store, **command) == receipt and _state(store)["status"] == "complete"
        and _plan(store)["next_actions"] == [{"action": "none"}]
        and _refused("REFUSE_STALE", engine.claim_outbox, store=store, effect_id=effect_id),
        "A verified completion could be repeated or did not remain complete after reopening.",
    )
    _expect(
        _deliveries(target) == [pending["operation_id"]]
        and len([effect for effect in store.list_outbox(_RUN) if effect["kind"] == "hook"]) == 1
        and sum(event["event_id"] == "finished-work" for event in store.list_events(_RUN)) == 1
        and sum(event["event_id"] == "verified-commit" for event in store.list_events(_RUN)) == 1,
        "Duplicate result or verification created extra events or deliveries.",
    )


def _rework_restart(directory: Path) -> None:
    store = _start(directory, _step("work", "owner", "peer"), _step("verify", "tester", "observer"))
    owner = _assign(store, "work", "owner")
    peer = _assign(store, "work", "peer")
    _submit(store, owner, "owner-v1")
    _submit(store, peer, "peer-v1")
    tester = _assign(store, "verify", "tester", "art-owner-v1", "art-peer-v1")
    observer = _assign(store, "verify", "observer", "art-owner-v1", "art-peer-v1")
    observer_effect = next(
        effect for effect in store.list_outbox(_RUN)
        if effect["payload"].get("assignment_id") == observer["assignment_id"]
    )
    reject = {
        "reviewer_assignment_id": tester["assignment_id"], "submission_id": "owner-v1",
        "rejection": {
            "event_id": "request-repair", "finding_ids": ["control-finding"],
            "affected_artifact_id": "art-owner-v1", "revision": tester["revision"],
            "failed_check": "unit", "category": "test_failure", "expected": "check passes",
            "observed": "check failed", "sanitized_evidence": {"exit_code": 1},
            "acceptance_conditions": ["Pass the unit check."],
        },
    }
    receipt = engine.reject_submission(store, **reject)

    store = WorkflowStore(store.path)
    state = _state(store)
    _expect(
        engine.reject_submission(store, **reject) == receipt
        and state["rejection_events"] == 1 and state["active_step_id"] == "work"
        and state["findings"]["control-finding"]["target_agents"] == {"work": "owner"}
        and state["pending_submissions"]["peer"]["submission_id"] == "peer-v1",
        "Reopening a rejection changed its target, replay count, or retained peer work.",
    )
    plan = _plan(store)
    _expect(
        plan["rework_worker_id"] == "owner"
        and [(action["action"], action.get("worker_id")) for action in plan["next_actions"]]
        == [("dispatch", "owner")]
        and _effect(store, status="cancelled")["effect_id"] == observer_effect["effect_id"]
        and _refused("REFUSE_STALE", _assign, store=store, step="work", worker="peer")
        and _refused(
            "REFUSE_STALE", engine.claim_outbox, store=store, effect_id=observer_effect["effect_id"],
        )
        and _refused("REFUSE_STALE", _submit, store=store, assignment=observer, label="late-verify"),
        "Recovery selected the wrong owner or accepted a stale downstream effect or result.",
    )
    retry = _assign(store, "work", "owner")
    _expect(
        retry["attempt"] == 2 and retry["session_id"] != owner["session_id"]
        and [entry["finding_id"] for entry in retry["rejection_findings"]] == ["control-finding"],
        "The corrective assignment lost its exact finding or reused the old session.",
    )
    _submit(store, retry, "owner-v2", supersedes="owner-v1")
    replacement = _assign(store, "verify", "tester", "art-owner-v2", "art-peer-v1")
    _expect(
        set(replacement["predecessor_submission_ids"]) == {"owner-v2", "peer-v1"}
        and replacement["revision"] == retry["revision"],
        "Downstream verification did not bind the repair and retained peer submission.",
    )
    fresh_observer = _assign(store, "verify", "observer", "art-owner-v2", "art-peer-v1")
    _submit(store, replacement, "tester-v2")
    _submit(store, fresh_observer, "observer-v2")
    _expect(
        _state(store)["findings"]["control-finding"]["status"] == "resolved"
        and _state(store)["status"] == "completion_pending",
        "The corrected downstream verification did not resolve the finding.",
    )


class _Interrupted(Exception):
    """Stands in for a process that stops during delivery."""


def _interrupt() -> None:
    raise _Interrupted


def _claimed_completion(directory: Path) -> tuple[WorkflowStore, Record]:
    store = _start(directory, _step("work"))
    _submit(store, _assign(store, "work", "worker"), "finished-work")
    return store, engine.claim_outbox(store, effect_id=_effect(store, kind="hook")["effect_id"])


def _crash_before_commit(directory: Path) -> None:
    store, effect = _claimed_completion(directory)
    identity = _identity(store, effect)
    receiver = SyntheticReceiver(directory / "receiver.sqlite3")
    try:
        receiver.deliver(identity, before_commit=_interrupt)
    except _Interrupted:
        pass

    store, receiver = WorkflowStore(store.path), SyntheticReceiver(receiver.path)
    _expect(_identity(store, effect) == identity, "The delivery identity changed after a restart.")
    _expect(receiver.effect_count() == 0, "An interrupted receiver kept an uncommitted effect.")
    status, outcome = _check(identity, receiver.lookup)
    _expect(status == "not_delivered", "The receiver did not prove non-delivery.")
    engine.reconcile_outbox(store, effect_id=effect["effect_id"], outcome=outcome)
    retry = engine.claim_outbox(store, effect_id=_effect(store, kind="hook")["effect_id"])
    _expect(
        retry["effect_id"] != effect["effect_id"] and _identity(store, retry) == identity,
        "The retry did not keep the original delivery identity.",
    )
    receiver.deliver(_identity(store, retry))
    engine.reconcile_outbox(store, effect_id=retry["effect_id"], outcome=_check(identity, receiver.lookup)[1])
    _expect(
        receiver.effect_count() == 1 and _state(store)["status"] == "complete",
        "The retry did not leave exactly one effect.",
    )


def _crash_after_commit(directory: Path) -> None:
    store, effect = _claimed_completion(directory)
    identity = _identity(store, effect)
    receiver = SyntheticReceiver(directory / "receiver.sqlite3")
    try:
        receiver.deliver(identity, after_commit=_interrupt)
    except _Interrupted:
        pass

    store, receiver = WorkflowStore(store.path), SyntheticReceiver(receiver.path)
    _expect(_plan(store)["next_actions"][0]["delivery_status"] == "unknown", "A lost acknowledgment was hidden.")
    # The sender may repeat the request before anyone reads the receipt.
    _expect(
        receiver.deliver(_identity(store, effect)) == identity and receiver.effect_count() == 1,
        "Repeating a committed delivery created another effect.",
    )
    status, outcome = _check(identity, receiver.lookup)
    _expect(status == "delivered", "The restored receipt did not confirm the delivery.")
    engine.reconcile_outbox(store, effect_id=effect["effect_id"], outcome=outcome)
    _expect(_state(store)["status"] == "complete", "A confirmed delivery did not complete the run.")


def _conflicting_delivery(directory: Path) -> None:
    store, effect = _claimed_completion(directory)
    identity = _identity(store, effect)
    receiver = SyntheticReceiver(directory / "receiver.sqlite3")
    receiver.deliver(identity)
    changed = {**identity, "payload_digest": "sha256:" + "0" * 64}
    try:
        receiver.deliver(changed)
    except DeliveryConflict:
        refused = True
    else:
        refused = False
    _expect(
        refused and receiver.effect_count() == 1 and receiver.lookup(identity["operation_id"]) == identity,
        "Changed work reused or replaced the original effect.",
    )
    _expect(
        _check(changed, receiver.lookup) == ("conflict", "uncertain"),
        "A receipt for other work was accepted as proof of delivery.",
    )


def _unknown_delivery(directory: Path) -> None:
    store, effect = _claimed_completion(directory)

    def unavailable(_: str) -> None:
        raise TimeoutError

    status, outcome = _check(_identity(store, effect), unavailable)
    _expect((status, outcome) == ("unknown", "uncertain"), "A silent receiver was treated as an answer.")
    engine.reconcile_outbox(store, effect_id=effect["effect_id"], outcome=outcome)

    store = WorkflowStore(store.path)
    action = _plan(store)["next_actions"][0]
    _expect(
        action["action"] == "reconcile" and action["status"] == "uncertain"
        and action["delivery_status"] == "unknown" and _state(store)["status"] == "completion_pending"
        and _refused("REFUSE_STALE", engine.claim_outbox, store=store, effect_id=effect["effect_id"]),
        "An unknown delivery could be repeated or was reported as finished.",
    )


def controls() -> list[Record]:
    """Run each control independently and return dashboard-safe evaluation rows."""
    probes = {
        "workflow-recovery-pending-restart": _pending_restart,
        "workflow-recovery-undelivered-retry": _undelivered_retry,
        "workflow-recovery-committed-restart": _committed_restart,
        "workflow-recovery-rework-restart": _rework_restart,
        "workflow-recovery-crash-before-commit": _crash_before_commit,
        "workflow-recovery-crash-after-commit": _crash_after_commit,
        "workflow-recovery-conflicting-delivery": _conflicting_delivery,
        "workflow-recovery-unknown-delivery": _unknown_delivery,
    }
    rows = []
    for task_id, probe in probes.items():
        faults = []
        try:
            with TemporaryDirectory(prefix="workflow-recovery-control-") as directory:
                probe(Path(directory))
        except _ControlFailure as exc:
            faults.append(str(exc))
        except Exception:
            faults.append("The offline recovery control could not complete.")
        rows.append({
            "task_id": task_id, "agent_id": "workflow-recovery", "passed": not faults,
            "score": float(not faults), "faults": faults, "timestamp": None,
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    rows = controls()
    print(json.dumps(rows, indent=2))
    return 0 if all(row["passed"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
