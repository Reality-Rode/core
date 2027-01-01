from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
from threading import Barrier

import pytest
import yaml

from pipeline import workflow_engine as engine
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_engine import (
    cancel_run,
    claim_outbox,
    create_assignment,
    create_message_assignment,
    create_run,
    reconcile_outbox,
    reject_submission,
    resume_run,
    revoke_run,
    send_message,
    submit_result,
)
from pipeline.workflow_spec import WorkflowConflictError, WorkflowContractError, parse_workflow_spec
from pipeline.workflow_store import WorkflowStore


ORG = "org-fixture"
RUN = "runtime-test"
PROVIDER = {
    "provider_id": "fixture-offline",
    "organization_id": ORG,
    "requested_model": "fixture",
    "transport_kind": "mock",
    "auth_mode": "offline",
}


def fixture(name):
    path = Path(__file__).parent / "fixtures" / "workflow_v2" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def new_run(tmp_path, spec=None):
    store = WorkflowStore(tmp_path / "org-fixture" / "runs.sqlite3")
    state = create_run(
        store, organization_id=ORG, repository_id="fixture-repo", root_session_id=RUN,
        spec=spec or fixture("workflow"), baseline_digest="sha256:" + "0" * 64,
    )
    assert state["version"] == 1 and state["status"] == "ready"
    return store


def assign(store, step, *, agent="fixture-agent", artifacts=()):
    return create_assignment(
        store, run_id=RUN, expected_version=store.get_run(RUN)["version"],
        step_id=step, agent_id=agent, provider=PROVIDER, input_artifact_ids=artifacts,
    )


def result(assignment, label, char="b", *, supersedes=None, finding=None):
    return {
        "result_id": label,
        "assignment_id": assignment["assignment_id"],
        "output_contract_version": assignment["output_contract"],
        "artifacts": [{"artifact_id": f"art-{label}", "sha256": char * 64, "immutable": True}],
        "checks": [
            {
                "check_id": check_id, "exit_code": 0, "observed_result": "pass",
                "evidence_digest": "sha256:" + "d" * 64,
            }
            for check_id in assignment["required_checks"]
        ],
        "supersedes_submission_id": supersedes,
        "finding_dispositions": {finding: "fixed"} if finding else {},
    }


def submit(store, assignment, label, char="b", **kwargs):
    return submit_result(store, assignment_id=assignment["assignment_id"],
                         result=result(assignment, label, char, **kwargs))


def rejection(assignment, label, affected, finding="F-1", *, observed="fixture mismatch"):
    return {
        "event_id": label,
        "finding_ids": [finding],
        "affected_artifact_id": affected,
        "failed_check": "unit",
        "category": "test_failure",
        "revision": assignment["revision"],
        "expected": "fixture passes",
        "observed": observed,
        "sanitized_evidence": {"exit_code": 1, "summary": observed},
        "acceptance_conditions": ["rerun unit checks successfully"],
    }


def reject(store, assignment, target, label, **kwargs):
    packet = rejection(assignment, label, target, **kwargs)
    return reject_submission(store, reviewer_assignment_id=assignment["assignment_id"],
                             submission_id=target, rejection=packet)


def complete_hook(store):
    hooks = [record for record in store.list_outbox(RUN) if record["kind"] == "hook"]
    assert len(hooks) == 1
    effect_id = hooks[0]["effect_id"]
    assert store.get_run(RUN)["status"] == "completion_pending"
    claim_outbox(store, effect_id=effect_id)
    with pytest.raises(WorkflowConflictError, match="REFUSE_STALE"):
        claim_outbox(store, effect_id=effect_id)
    reconcile_outbox(store, effect_id=effect_id, outcome="succeeded")
    reconcile_outbox(store, effect_id=effect_id, outcome="succeeded")
    assert store.get_run(RUN)["status"] == "complete"
    assert sum(event["type"] == "hook_reconciled" for event in store.list_events(RUN)) == 1


def test_linear_rejection_tracks_exact_predecessor_and_survives_process_restart(tmp_path):
    store = new_run(tmp_path)
    implement = assign(store, "implement")
    submit(store, implement, "i1")
    test = assign(store, "test", artifacts=["art-i1"])
    submit(store, test, "t1")
    review = assign(store, "review", artifacts=["art-t1"])
    with pytest.raises(WorkflowContractError, match="REFUSE_NOT_PREDECESSOR"):
        reject(store, review, "i1", "incorrect-target")
    receipt = reject(store, review, "t1", "r1-reject")
    assert receipt["target_step_id"] == "test"
    assert receipt == reject(store, review, "t1", "r1-reject")

    command = (
        "import sys; from pipeline.workflow_store import WorkflowStore; "
        "run = WorkflowStore(sys.argv[1]).get_run('runtime-test'); "
        "assert run['active_step_id'] == 'test' and run['findings']['F-1']['status'] == 'open'"
    )
    subprocess.run([sys.executable, "-B", "-c", command, str(store.path)], check=True)
    store = WorkflowStore(store.path)
    test_retry = assign(store, "test", artifacts=["art-i1"])
    assert test_retry["attempt"] == 2 and test_retry["session_id"] != test["session_id"]
    assert test_retry["rejection_findings"][0]["finding_id"] == "F-1"
    assert test_retry["predecessor_submission_ids"] == ["i1"]
    with pytest.raises(WorkflowConflictError, match="REFUSE_STALE"):
        submit(store, review, "r1-late")
    with pytest.raises(WorkflowContractError, match="REFUSE_RESULT"):
        submit(store, test_retry, "t2-without-repairs")
    submit(store, test_retry, "t2", "c", supersedes="t1", finding="F-1")
    review_retry = assign(store, "review", artifacts=["art-t2"])
    assert review_retry["attempt"] == 2 and review_retry["session_id"] != review["session_id"]
    assert review_retry["input_artifact_digests"] == ["sha256:" + "c" * 64]
    submit(store, review_retry, "r2")
    complete_hook(store)
    state = store.get_run(RUN)
    assert state["accepted"]["implement"]["fixture-agent"]["submission_id"] == "i1"
    assert state["findings"]["F-1"]["status"] == "resolved"


def test_nested_rejection_preserves_finding_and_runs_every_gate(tmp_path):
    store = new_run(tmp_path)
    implement = assign(store, "implement")
    submit(store, implement, "i1")
    first_test = assign(store, "test", artifacts=["art-i1"])
    submit(store, first_test, "t1")
    review = assign(store, "review", artifacts=["art-t1"])
    reject(store, review, "t1", "review-reject")

    test_retry = assign(store, "test", artifacts=["art-i1"])
    mapped = reject(store, test_retry, "i1", "test-propagate", observed="reproduced code defect")
    assert mapped["target_step_id"] == "implement"
    implement_retry = assign(store, "implement")
    assert implement_retry["session_id"] != implement["session_id"]
    submit(store, implement_retry, "i2", "c", supersedes="i1", finding="F-1")
    final_test = assign(store, "test", artifacts=["art-i2"])
    assert final_test["attempt"] == 3
    submit(store, final_test, "t3", "d", supersedes="t1", finding="F-1")
    state = store.get_run(RUN)
    assert state["findings"]["F-1"]["status"] == "open"
    assert len(state["findings"]["F-1"]["history"]) == 2
    final_review = assign(store, "review", artifacts=["art-t3"])
    submit(store, final_review, "r2")
    complete_hook(store)


def test_concurrent_accept_and_reject_commit_one_verdict(tmp_path):
    store = new_run(tmp_path)
    implement = assign(store, "implement")
    submit(store, implement, "i1")
    test = assign(store, "test", artifacts=["art-i1"])
    start = Barrier(2)

    def verdict(accept):
        independent_store = WorkflowStore(store.path)
        start.wait(timeout=5)
        try:
            if accept:
                return submit(independent_store, test, "test-accept")
            return reject(independent_store, test, "i1", "test-reject")
        except WorkflowConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(verdict, [True, False]))
    assert sum(outcome is not None for outcome in outcomes) == 1
    events = WorkflowStore(store.path).list_events(RUN)
    assert sum(event["event_id"] in {"test-accept", "test-reject"} for event in events) == 1


@pytest.mark.parametrize("order", [("alice", "bob"), ("bob", "alice")])
def test_parallel_workers_join_once_and_only_rejected_dependency_reopens(tmp_path, order):
    spec = fixture("workflow")
    spec["steps"][0]["workers"] = [
        {"id": "alice", "assigned_paths": ["src/a/"]},
        {"id": "bob", "assigned_paths": ["src/b/"]},
    ]
    store = new_run(tmp_path, spec)
    workers = {worker: assign(store, "implement", agent=worker) for worker in ("alice", "bob")}
    assert workers["alice"]["exclusive_paths"] == ["src/a/"]
    assert workers["bob"]["exclusive_paths"] == ["src/b/"]
    submit(store, workers[order[0]], order[0])
    assert store.get_run(RUN)["active_step_id"] == "implement"
    submit(store, workers[order[1]], order[1])
    test = assign(store, "test", artifacts=["art-alice", "art-bob"])
    reject(store, test, "alice", "reject-only-alice")
    with pytest.raises(WorkflowConflictError, match="already assigned"):
        assign(store, "implement", agent="bob")
    alice_retry = assign(store, "implement", agent="alice")
    assert alice_retry["attempt"] == 2
    submit(store, alice_retry, "al2", "c", supersedes="alice", finding="F-1")
    retry = assign(store, "test", artifacts=["art-al2", "art-bob"])
    assert set(retry["predecessor_submission_ids"]) == {"al2", "bob"}


def test_refuses_unknown_check_artifact_rebinding_and_cross_org_binding(tmp_path):
    store = new_run(tmp_path)
    with pytest.raises(WorkflowContractError, match="REFUSE_PROVIDER"):
        create_assignment(
            store, run_id=RUN, expected_version=1, step_id="implement", agent_id="fixture-agent",
            provider={**PROVIDER, "organization_id": "elsewhere"}, input_artifact_ids=[],
        )
    assert store.get_run(RUN, organization_id="elsewhere") is None
    implement = assign(store, "implement")
    invalid = result(implement, "unknown-evidence")
    invalid["checks"][0].update({"exit_code": None, "observed_result": "unknown"})
    with pytest.raises(WorkflowContractError, match="missing or unknown required check"):
        submit_result(store, assignment_id=implement["assignment_id"], result=invalid)
    submit(store, implement, "i1")
    with pytest.raises(WorkflowContractError, match="input artifacts"):
        assign(store, "test", artifacts=["malicious"])
    test = assign(store, "test", artifacts=["art-i1"])
    invalid = result(test, "invalid-rebinding", "c")
    invalid["artifacts"][0]["artifact_id"] = "art-i1"
    with pytest.raises(WorkflowContractError, match="already binds another digest"):
        submit_result(store, assignment_id=test["assignment_id"], result=invalid)


def test_budget_pause_and_cancel_refuse_late_result(tmp_path):
    spec = fixture("workflow")
    spec["budgets"]["max_corrective_retries_per_edge"] = 0
    store = new_run(tmp_path, spec)
    implement = assign(store, "implement")
    submit(store, implement, "i1")
    test = assign(store, "test", artifacts=["art-i1"])
    receipt = reject(store, test, "i1", "no-budget")
    assert receipt["status"] == "paused" and receipt["refusal"] == "REFUSE_BUDGET"
    with pytest.raises(WorkflowContractError, match="REFUSE_RESUME"):
        resume_run(store, run_id=RUN, expected_version=receipt["version"],
                   decision={"event_id": "resume-0", "actor_id": "lead", "reason": "retry"})
    cancel_run(store, run_id=RUN, expected_version=receipt["version"], reason="dismissed")
    with pytest.raises(WorkflowConflictError, match="REFUSE_STALE"):
        submit(store, test, "late")


def test_revocation_and_uncertain_dispatch_need_audited_reconciliation(tmp_path):
    store = new_run(tmp_path)
    original = assign(store, "implement")
    dispatch = store.list_outbox(RUN)[0]
    effect_id = dispatch["effect_id"]
    claim_outbox(store, effect_id=effect_id)
    store = WorkflowStore(store.path)
    with pytest.raises(WorkflowConflictError, match="REFUSE_STALE"):
        claim_outbox(store, effect_id=effect_id)
    revoked = revoke_run(store, run_id=RUN, expected_version=original["run_version"], reason="revoked")
    assert store.list_outbox(RUN)[0]["status"] == "uncertain"
    with pytest.raises(WorkflowConflictError, match="REFUSE_STALE"):
        submit(store, original, "revoked-late")
    decision = {"event_id": "resume", "actor_id": "lead", "reason": "resolved", "policy_resolved": True}
    with pytest.raises(WorkflowContractError, match="REFUSE_RESUME"):
        resume_run(store, run_id=RUN, expected_version=revoked["version"], decision=decision)
    reconcile_outbox(store, effect_id=effect_id, outcome="not_delivered")
    receipt = resume_run(store, run_id=RUN, expected_version=revoked["version"], decision=decision)
    assert receipt["status"] == "ready"
    attempt = assign(store, "implement")
    assert attempt["session_id"] != original["session_id"] and attempt["attempt"] == 2


def test_studio_all_pairs_can_exchange_feedback_without_advancing_delivery(tmp_path):
    workflow = (Path(__file__).resolve().parents[3] / "templates/game-dev-studio"
                / "previews/game-delivery-collaborative.md")
    raw = yaml.safe_load(workflow.read_text(encoding="utf-8").split("---", 2)[1])
    spec = parse_workflow_spec(raw, organization_id=ORG)
    store = new_run(tmp_path, spec)
    assignments = {"producer": assign(store, "producer", agent="producer")}
    for step in spec["steps"][1:]:
        peer = step["step_id"]
        assignments[peer] = create_message_assignment(
            store, run_id=RUN, expected_version=store.get_run(RUN)["version"],
            step_id=peer, agent_id=peer, provider=PROVIDER,
        )
        assert assignments[peer]["allowed_actions"] == ["message"]

    before = store.get_run(RUN)
    now = datetime.now(UTC)
    for sender, assignment in assignments.items():
        for target in assignments:
            if sender == target:
                continue
            key = f"{sender}-to-{target}"
            message = {
                "message_id": key, "sender_assignment_id": assignment["assignment_id"],
                "recipient_step_id": target, "correlation_id": key, "kind": "feedback",
                "revision": before["revision"], "body": "The readiness signal is visible in replay.",
                "created_at": now.isoformat(), "expires_at": (now + timedelta(minutes=5)).isoformat(),
            }
            send_message(store, sender_assignment_id=assignment["assignment_id"],
                         recipient_step_id=target, message=message)

    after = store.get_run(RUN)
    assert len(after["messages"]) == 42
    assert after["active_step_id"] == "producer"
    assert after["assignment_ids"] == before["assignment_ids"]
    assert after["version"] == before["version"]


def exchange(tmp_path, provider=PROVIDER, retries=2):
    spec = fixture("workflow")
    spec["budgets"]["max_transport_retries"] = retries
    spec["communication"]["edges"] = [
        {"from_step_id": "implement", "to_step_id": "test", "kinds": ["question"],
         "max_rounds": 2, "max_body_bytes": 2048},
        {"from_step_id": "test", "to_step_id": "implement", "kinds": ["answer"],
         "max_rounds": 2, "max_body_bytes": 2048},
    ]
    store = new_run(tmp_path, spec)
    implement = create_assignment(
        store, run_id=RUN, expected_version=1, step_id="implement", agent_id="fixture-agent",
        provider=provider, input_artifact_ids=[],
    )
    peer = create_message_assignment(
        store, run_id=RUN, expected_version=implement["run_version"], step_id="test",
        agent_id="peer", provider=provider,
    )
    before = store.get_run(RUN)
    now = datetime.now(UTC)
    question = {
        "message_id": "question", "sender_assignment_id": implement["assignment_id"],
        "recipient_step_id": "test", "correlation_id": "corr-1", "kind": "question",
        "revision": before["revision"], "body": "Which check is required?",
        "created_at": now.isoformat(), "expires_at": (now + timedelta(minutes=5)).isoformat(),
    }
    answer = {
        **question, "message_id": "answer", "sender_assignment_id": peer["assignment_id"],
        "recipient_step_id": "implement", "kind": "answer", "body": "Unit.",
    }
    return store, peer, question, answer


def test_collaboration_requires_live_reverse_edge_and_does_not_change_gate(tmp_path):
    store, peer, question, answer = exchange(tmp_path)
    before = store.get_run(RUN)
    with pytest.raises(WorkflowContractError, match="live reverse question"):
        send_message(store, sender_assignment_id=peer["assignment_id"], recipient_step_id="implement",
                     message=answer)
    for message in (question, answer):
        send_message(store, sender_assignment_id=message["sender_assignment_id"],
                     recipient_step_id=message["recipient_step_id"], message=message)
    with pytest.raises(WorkflowConflictError, match="REFUSE_STALE"):
        submit(store, peer, "peer-verdict")
    after = store.get_run(RUN)
    assert len(after["messages"]) == 2
    for field in ("version", "status", "active_step_id", "assignment_ids", "accepted"):
        assert before[field] == after[field]


def live_question(tmp_path, retries=2):
    store, peer, question, answer = exchange(tmp_path, provider_binding(ORG, "codex-local", "fixture"), retries)
    original, = store.list_outbox(RUN)
    assert original["payload"] == {"assignment_id": question["sender_assignment_id"]}
    claim_outbox(store, effect_id=original["effect_id"])
    assert "usage" not in reconcile_outbox(store, effect_id=original["effect_id"], outcome="succeeded")
    send_message(store, sender_assignment_id=question["sender_assignment_id"],
                 recipient_step_id="test", message=question)
    return store, peer, answer


def queue_turn(store, kind="peer_answer"):
    return engine.queue_message_turn(store, run_id=RUN, expected_version=store.get_run(RUN)["version"],
                                     question_id="question", turn_kind=kind)


def non_delivery(store, effect):
    return reconcile_outbox(
        store, effect_id=effect["effect_id"], run_id=RUN, expected_version=store.get_run(RUN)["version"],
        outcome="not_delivered", decision={"actor_id": "operator", "event_id": "audit", "reason": "verified"},
    )


def test_message_turn_concurrent_queue_claim_and_single_continuation(tmp_path):
    store, peer, answer = live_question(tmp_path)
    barrier = Barrier(2)

    def race(operation):
        def attempt(_):
            barrier.wait()
            try:
                return operation()
            except WorkflowConflictError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            winner, = filter(None, pool.map(attempt, range(2)))
        return winner

    pending = race(lambda: queue_turn(store))
    claimed = race(lambda: claim_outbox(store, effect_id=pending["effect_id"]))
    assert claimed["operation_id"] == pending["effect_id"]
    assert claimed["payload"]["assignment_id"] == peer["assignment_id"]
    assert store.get_assignment(peer["assignment_id"])["allowed_actions"] == ["message"]
    with pytest.raises(WorkflowContractError, match="matching answer"):
        queue_turn(store, "worker_continue")
    with pytest.raises(WorkflowConflictError):
        submit(store, peer, "verdict")
    send_message(store, sender_assignment_id=peer["assignment_id"], recipient_step_id="implement", message=answer)
    usage = {"status": "available", "input_tokens": 31, "output_tokens": 9}
    with pytest.raises(WorkflowContractError, match="input_tokens"):
        reconcile_outbox(store, effect_id=claimed["effect_id"], outcome="succeeded",
                         usage={**usage, "input_tokens": -1})
    reconcile_outbox(store, effect_id=claimed["effect_id"], outcome="succeeded", usage=usage)
    assert store.list_outbox(RUN)[-1]["usage"] == usage
    with pytest.raises(WorkflowContractError, match="already answered"):
        queue_turn(store)
    continuation = queue_turn(store, "worker_continue")
    assert continuation["payload"]["assignment_id"] == store.get_run(RUN)["assignment_ids"]["fixture-agent"]
    assert claim_outbox(store, effect_id=continuation["effect_id"])["status"] == "claimed"
    with pytest.raises(WorkflowConflictError):
        queue_turn(store, "worker_continue")
    worker = store.get_assignment(continuation["payload"]["assignment_id"])
    submit(store, worker, continuation["effect_id"])
    assert store.list_outbox(RUN)[-1]["status"] == "succeeded"
    assert reconcile_outbox(store, effect_id=continuation["effect_id"], outcome="succeeded", usage=usage)["usage"] == usage


def test_worker_continues_after_question_and_peer_expire(tmp_path, monkeypatch):
    store, peer, answer = live_question(tmp_path)
    expiry = datetime.fromisoformat(answer["expires_at"])
    with store.transaction() as db:
        db.execute("UPDATE assignments SET snapshot = json_set(snapshot, '$.deadline', ?) WHERE assignment_id = ?",
                   (expiry.isoformat(), peer["assignment_id"]))
    monkeypatch.setattr(engine, "_now", lambda: expiry - timedelta(seconds=1))
    send_message(store, sender_assignment_id=peer["assignment_id"], recipient_step_id="implement", message=answer)
    monkeypatch.setattr(engine, "_now", lambda: expiry + timedelta(seconds=1))
    pending = queue_turn(store, "worker_continue")
    assert claim_outbox(store, effect_id=pending["effect_id"])["status"] == "claimed"


def test_worker_continuation_refuses_expired_asking_assignment(tmp_path, monkeypatch):
    store, peer, answer = live_question(tmp_path)
    send_message(store, sender_assignment_id=peer["assignment_id"], recipient_step_id="implement", message=answer)
    pending = queue_turn(store, "worker_continue")
    worker = store.get_assignment(pending["payload"]["assignment_id"])
    monkeypatch.setattr(engine, "_now", lambda: datetime.fromisoformat(worker["deadline"]) + timedelta(seconds=1))
    with pytest.raises(WorkflowConflictError, match="assignment is not current"):
        claim_outbox(store, effect_id=pending["effect_id"])


@pytest.mark.parametrize("reason", ["expired", "revoked", "cancelled"])
def test_message_claim_rechecks_authority(tmp_path, monkeypatch, reason):
    store, _, _ = live_question(tmp_path)
    pending = queue_turn(store)
    if reason == "expired":
        later = engine._now() + timedelta(minutes=6)
        monkeypatch.setattr(engine, "_now", lambda: later)
    else:
        stop = revoke_run if reason == "revoked" else cancel_run
        stop(store, run_id=RUN, expected_version=store.get_run(RUN)["version"], reason=reason)
    with pytest.raises(WorkflowConflictError):
        claim_outbox(store, effect_id=pending["effect_id"])
    with pytest.raises(WorkflowConflictError):
        queue_turn(store)


def test_message_retry_budget_exhausted(tmp_path):
    store, _, _ = live_question(tmp_path, retries=0)
    claim = claim_outbox(store, effect_id=queue_turn(store)["effect_id"])
    non_delivery(store, claim)
    assert store.get_run(RUN)["pause_reason"] == "REFUSE_BUDGET"
    assert len(store.list_outbox(RUN)) == 2



def test_repeating_same_failed_evidence_without_progress_pauses(tmp_path):
    store = new_run(tmp_path)
    implement = assign(store, "implement")
    submit(store, implement, "i1")
    test = assign(store, "test", artifacts=["art-i1"])
    reject(store, test, "i1", "test-reject-1")
    implement_retry = assign(store, "implement")
    submit(store, implement_retry, "i2", supersedes="i1", finding="F-1")
    test_retry = assign(store, "test", artifacts=["art-i2"])
    receipt = reject(store, test_retry, "i2", "test-reject-2")
    assert receipt["status"] == "paused" and receipt["refusal"] == "REFUSE_NO_PROGRESS"


def test_distinct_hook_failure_and_idempotent_uncertain_reconciliation(tmp_path):
    spec = fixture("workflow")
    spec["steps"] = spec["steps"][:1]
    store = new_run(tmp_path, spec)
    implement = assign(store, "implement")
    submit(store, implement, "i1")
    hook = next(entry for entry in store.list_outbox(RUN) if entry["kind"] == "hook")
    claim_outbox(store, effect_id=hook["effect_id"])
    reconcile_outbox(store, effect_id=hook["effect_id"], outcome="uncertain")
    store = WorkflowStore(store.path)
    with pytest.raises(WorkflowConflictError, match="REFUSE_STALE"):
        claim_outbox(store, effect_id=hook["effect_id"])
    assert store.get_run(RUN)["status"] == "completion_pending"
    reconcile_outbox(store, effect_id=hook["effect_id"], outcome="failed")
    state = store.get_run(RUN)
    assert state["status"] == "hook_failed"
    assert set(state["accepted"]) == {"implement"}
    assert len([entry for entry in store.list_outbox(RUN) if entry["kind"] == "hook"]) == 1
