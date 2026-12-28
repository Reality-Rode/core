"""Persistent operation identity across managed delivery attempts."""

from datetime import datetime, timedelta

import pytest

from pipeline import workflow_engine as engine
from pipeline.workflow_controller import WorkflowController, provider_binding
from pipeline.workflow_spec import WorkflowConflictError, WorkflowContractError
from pipeline.workflow_store import read_effect, write_effect
from test_workflow_controller import managed, submit


def _restart(controller, paths):
    return WorkflowController(
        organization_id=controller.organization_id, repository=controller.repository, **paths,
        checks=controller.checks, hooks=controller.hooks,
    )


def _dispatch(controller, run_id):
    return controller.dispatch(
        run_id, expected_version=controller.inspect(run_id)["version"],
        provider=provider_binding("default", "mock"),
    )


def _decision(controller, run_id, effect, label):
    return {
        "expected_version": controller.inspect(run_id)["version"], "effect_id": effect["effect_id"],
        "outcome": "not_delivered", "reason": "Verified no delivery at the synthetic target", "event_id": label,
    }


def _completion_pending(controller, run_id):
    controller.start(run_id, "Implement managed work", "managed")
    for _ in range(2):
        submit(controller, _dispatch(controller, run_id)["assignment"], "verified")
    return next(effect for effect in controller.store.list_outbox(run_id) if effect["kind"] == "hook")


def test_dispatch_operation_survives_reopen_and_multiple_proven_retries(managed):
    controller, paths, _ = managed
    controller.start("dispatch", "Implement managed work", "managed")
    dispatch = _dispatch(controller, "dispatch")
    first, = controller.store.list_outbox("dispatch")
    assert dispatch["operation_id"] == first["operation_id"] == first["effect_id"]
    engine.reconcile_outbox(controller.store, effect_id=first["effect_id"], outcome="uncertain")

    controller = _restart(controller, paths)
    with pytest.raises(WorkflowContractError, match="no authorized pending dispatch"):
        controller.retry_dispatch("dispatch", expected_version=2, effect_id=first["effect_id"])
    effect = first
    for number in range(2):
        decision = _decision(controller, "dispatch", effect, f"dispatch-audit-{number}")
        receipt = controller.reconcile("dispatch", **decision)
        controller = _restart(controller, paths)
        assert controller.reconcile("dispatch", **decision) == receipt
        entries = controller.store.list_outbox("dispatch")
        assert len(entries) == number + 2
        retry = entries[-1]
        assert retry["status"] == "pending"
        assert retry["operation_id"] == receipt["operation_id"] == first["effect_id"]
        assert retry["effect_id"] != retry["operation_id"]
        assert retry["replaces_effect_id"] == effect["effect_id"]
        assert retry["payload"] == first["payload"]

        with pytest.raises(WorkflowConflictError, match="run version changed"):
            controller.retry_dispatch("dispatch", expected_version=decision["expected_version"], effect_id=retry["effect_id"])
        current_version = controller.inspect("dispatch")["version"]
        retried = controller.retry_dispatch("dispatch", expected_version=current_version, effect_id=retry["effect_id"])
        assert retried["assignment"] == dispatch["assignment"]
        assert retried["operation_id"] == dispatch["operation_id"]
        with pytest.raises(WorkflowConflictError, match="not pending"):
            engine.claim_outbox(controller.store, effect_id=retry["effect_id"])
        with pytest.raises(WorkflowConflictError, match="not awaiting reconciliation"):
            engine.reconcile_outbox(controller.store, effect_id=effect["effect_id"], outcome="succeeded")
        effect = retry

    submit(controller, dispatch["assignment"], "verified")
    assert _dispatch(controller, "dispatch")["operation_id"] != first["operation_id"]


def test_uncertain_operator_decision_replays_after_later_resolution(managed):
    controller, paths, _ = managed
    controller.start("audit", "Implement managed work", "managed")
    _dispatch(controller, "audit")
    effect, = controller.store.list_outbox("audit")
    engine.reconcile_outbox(controller.store, effect_id=effect["effect_id"], outcome="uncertain")
    decision = _decision(controller, "audit", effect, "still-unconfirmed")
    decision.update(outcome="uncertain", reason="Waiting for the receiver to confirm delivery")
    receipt = controller.reconcile("audit", **decision)
    assert receipt["status"] == "uncertain"
    with pytest.raises(WorkflowConflictError, match="different command"):
        controller.reconcile("audit", **{**decision, "outcome": "succeeded"})
    resolved = _decision(controller, "audit", effect, "confirmed")
    controller.reconcile("audit", **resolved)
    controller = _restart(controller, paths)
    assert controller.reconcile("audit", **decision) == receipt
    assert sorted(row["status"] for row in controller.store.list_outbox("audit")) == ["not_delivered", "pending"]


def test_legacy_replacement_chain_recovers_root_key(managed):
    controller, paths, _ = managed
    controller.start("legacy", "Implement managed work", "managed")
    _dispatch(controller, "legacy")
    first, = controller.store.list_outbox("legacy")
    controller.reconcile("legacy", **_decision(controller, "legacy", first, "legacy-audit"))
    effects = controller.store.list_outbox("legacy")
    with controller.store.transaction() as db:
        for effect in effects:
            del effect["operation_id"]
            write_effect(db, effect)

    controller = _restart(controller, paths)
    legacy_root, legacy_retry = controller.store.list_outbox("legacy")
    with controller.store.transaction(write=False) as db:
        assert engine.operation_id(db, legacy_root) == engine.operation_id(db, legacy_retry) == first["effect_id"]
    version = controller.inspect("legacy")["version"]
    dispatch = controller.retry_dispatch("legacy", expected_version=version, effect_id=legacy_retry["effect_id"])
    assert dispatch["operation_id"] == first["effect_id"]
    controller.reconcile("legacy", **_decision(controller, "legacy", legacy_retry, "legacy-second-audit"))
    assert controller.store.list_outbox("legacy")[-1]["operation_id"] == first["effect_id"]


@pytest.mark.parametrize("corruption", [
    {"run_id": "foreign-run"}, {"organization_id": "foreign-org"}, {"revision": 8},
    {"kind": "hook"}, {"payload": {"assignment_id": "foreign-assignment"}}, {"operation_id": "foreign-operation"},
    {"replaces_effect_id": "unknown-effect"}, {"replaces_effect_id": None}, {"status": "uncertain"},
])
def test_reconciliation_refuses_a_malformed_replacement_chain(managed, corruption):
    controller, _, _ = managed
    controller.start("malformed", "Implement managed work", "managed")
    _dispatch(controller, "malformed")
    first, = controller.store.list_outbox("malformed")
    controller.reconcile("malformed", **_decision(controller, "malformed", first, "first-audit"))
    retry = controller.store.list_outbox("malformed")[-1]
    engine.claim_outbox(controller.store, effect_id=retry["effect_id"])
    with controller.store.transaction() as db:
        write_effect(db, {**read_effect(db, first["effect_id"]), **corruption})

    with pytest.raises(WorkflowContractError, match="REFUSE_OUTBOX"):
        controller.reconcile("malformed", **_decision(controller, "malformed", retry, "second-audit"))
    effects = controller.store.list_outbox("malformed")
    assert len(effects) == 2 and effects[-1]["status"] == "claimed"
    assert controller.inspect("malformed")["transport_retries"] == 1


def test_cyclic_legacy_chain_and_foreign_root_cannot_be_claimed(managed):
    controller, _, _ = managed
    controller.start("cycle", "Implement managed work", "managed")
    _dispatch(controller, "cycle")
    first, = controller.store.list_outbox("cycle")
    controller.reconcile("cycle", **_decision(controller, "cycle", first, "cycle-audit"))
    first, retry = controller.store.list_outbox("cycle")
    del first["operation_id"], retry["operation_id"]
    with controller.store.transaction() as db:
        write_effect(db, {**first, "replaces_effect_id": first["effect_id"]})
        write_effect(db, retry)
    with pytest.raises(WorkflowContractError, match="cyclic effect replacement chain"):
        engine.claim_outbox(controller.store, effect_id=retry["effect_id"])

    with controller.store.transaction() as db:
        write_effect(db, {**first, "organization_id": "foreign-org", "status": "pending"})
    with pytest.raises(WorkflowContractError, match="does not belong to the run organization"):
        engine.claim_outbox(controller.store, effect_id=first["effect_id"])


def test_hook_receives_stable_operation_key_after_proven_non_delivery(managed):
    controller, paths, _ = managed
    first = _completion_pending(controller, "hook-retry")
    engine.claim_outbox(controller.store, effect_id=first["effect_id"])
    controller = _restart(controller, paths)
    with pytest.raises(WorkflowContractError, match="needs reconciliation"):
        controller.complete("hook-retry")
    decision = _decision(controller, "hook-retry", first, "hook-audit")
    assert controller.reconcile("hook-retry", **decision)["operation_id"] == first["effect_id"]

    received = []

    def hook(run):
        received.append((run["run_id"], run["operation_id"]))
        run["operation_id"] = "handler-local-change"

    controller.hooks = {"fixture": hook}
    complete = controller.complete("hook-retry")
    assert complete["status"] == "complete" and "operation_id" not in complete
    assert controller.complete("hook-retry") == complete
    assert received == [("hook-retry", first["effect_id"])]
    retry = controller.store.list_outbox("hook-retry")[-1]
    assert retry["operation_id"] == first["effect_id"] != retry["effect_id"]
    assert retry["status"] == "succeeded"


def test_hook_with_uncertain_outcome_and_revocation_cannot_be_retried(managed):
    controller, paths, _ = managed
    first = _completion_pending(controller, "ambiguous-hook")
    received = []

    def hook(run):
        received.append(run["operation_id"])
        raise RuntimeError("Interrupted after the target received the operation")

    controller.hooks = {"fixture": hook}
    with pytest.raises(WorkflowContractError, match="could not be verified"):
        controller.complete("ambiguous-hook")
    controller = _restart(controller, paths)
    with pytest.raises(WorkflowContractError, match="needs reconciliation"):
        controller.complete("ambiguous-hook")
    engine.revoke_run(
        controller.store, run_id="ambiguous-hook", expected_version=controller.inspect("ambiguous-hook")["version"],
        reason="Synthetic revocation",
    )
    receipt = controller.reconcile(
        "ambiguous-hook", **_decision(controller, "ambiguous-hook", first, "revoked-audit"),
    )
    assert receipt["operation_id"] == first["effect_id"]
    assert controller.store.list_outbox("ambiguous-hook")[-1] == receipt
    assert controller.inspect("ambiguous-hook")["transport_retries"] == 0
    with pytest.raises(WorkflowContractError, match="not awaiting completion"):
        controller.complete("ambiguous-hook")
    assert received == [first["effect_id"]]


def test_dispatch_does_not_return_a_claim_reconciled_during_authorization(managed):
    controller, _, _ = managed
    controller.start("changed-claim", "Implement managed work", "managed")

    def resolve_claim(_):
        first, = controller.store.list_outbox("changed-claim")
        controller.reconcile("changed-claim", **_decision(controller, "changed-claim", first, "changed-audit"))

    controller.authorize_delivery = resolve_claim
    with pytest.raises(WorkflowConflictError, match="claim changed before delivery"):
        _dispatch(controller, "changed-claim")
    first, retry = controller.store.list_outbox("changed-claim")
    assert first["status"] == "not_delivered"
    assert retry["status"] == "pending" and retry["operation_id"] == first["effect_id"]


def test_pause_expired_refuses_stale_version_and_fences_delivery(managed, monkeypatch):
    controller, _, _ = managed
    controller.start("expired", "Implement managed work", "managed")
    assignment = _dispatch(controller, "expired")["assignment"]
    with pytest.raises(WorkflowConflictError, match="no current assignment has expired"):
        controller.pause_expired("expired", expected_version=2)
    monkeypatch.setattr(engine, "_now", lambda: datetime.fromisoformat(assignment["deadline"]) + timedelta(seconds=1))
    with pytest.raises(WorkflowConflictError, match="run version changed"):
        controller.pause_expired("expired", expected_version=1)
    receipt = controller.pause_expired("expired", expected_version=2)
    assert receipt["status"] == "paused" and receipt["pause_reason"] == "REFUSE_TIMEOUT"
    first, = controller.store.list_outbox("expired")
    assert first["status"] == "uncertain"
    controller.reconcile("expired", **_decision(controller, "expired", first, "expired-audit"))
    assert len(controller.store.list_outbox("expired")) == 1
