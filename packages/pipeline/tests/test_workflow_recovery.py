from datetime import UTC, datetime, timedelta
import json

import pytest

from pipeline import session_hook, workflow_engine as engine
from pipeline.workflow_controller import STORE_FILENAME, provider_binding
from pipeline.workflow_recovery import recovery_plan
from pipeline.workflow_spec import WorkflowContractError
from pipeline.workflow_store import WorkflowStore, canonical_json
from test_workflow_access import _fixture
from test_workflow_engine import ORG, RUN, assign, fixture, new_run, reject, submit


def test_recovery_cli_requires_operator_and_canonical_org_repository(tmp_path, monkeypatch, capsys):
    config_path = _fixture(tmp_path, monkeypatch)
    path = tmp_path / "data" / STORE_FILENAME

    def invoke(run_id="one", before=()):
        code = session_hook.main([*before, "workflow", "recovery", "--org", "default", "--run", run_id])
        return code, json.loads(capsys.readouterr().out)

    with monkeypatch.context() as unauthenticated:
        unauthenticated.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        code, response = invoke()
        assert code == 1 and response["error"].startswith("REFUSE_OPERATOR")
    code, response = invoke()
    assert code == 1 and response["error"].startswith("REFUSE_RUN")
    assert not path.exists()

    assert session_hook.main([
        "workflow", "start", "--org", "default", "--run", "one", "--task", "Private task marker",
    ]) == 0
    capsys.readouterr()
    store = WorkflowStore(path)
    for org, repository, run_id in (
        ("another-org", str(tmp_path), "other-org"),
        ("default", str(tmp_path / "another-repository"), "other-repo"),
    ):
        spec = fixture("workflow")
        spec["organization_id"] = org
        engine.create_run(
            store, organization_id=org, repository_id=repository, root_session_id=run_id,
            spec=spec, baseline_digest="sha256:" + "0" * 64,
        )

    before = path.read_bytes()
    code, response = invoke()
    assert code == 0
    assert response == {"ok": True, "recovery": {
        "run_id": "one", "organization_id": "default", "workflow_id": "managed",
        "version": 1, "revision": 1, "status": "ready", "active_step_id": "first",
        "rework_worker_id": None, "blocked_reasons": [],
        "next_actions": [{"action": "dispatch", "worker_id": "role-first"}],
    }}
    for run_id in ("other-org", "other-repo", "missing"):
        code, response = invoke(run_id)
        assert code == 1 and response["error"].startswith("REFUSE_RUN")
    code, response = invoke(before=("--data-dir", str(tmp_path / "foreign-data")))
    assert code == 1 and response["error"].startswith("REFUSE_REQUEST")
    assert path.read_bytes() == before
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["organizations"][0]["enabled"] = False
    config_path.write_text(json.dumps(config), encoding="utf-8")
    code, response = invoke()
    assert code == 1 and response["error"].startswith("REFUSE_ROLLOUT")


def _plan(store):
    return recovery_plan(store, run_id=RUN, organization_id=ORG)


@pytest.mark.parametrize(("table", "field"), [
    ("runs", "run_id"), ("outbox", "organization_id"), ("outbox", "effect_id"),
])
def test_recovery_refuses_mismatched_snapshot_scope(tmp_path, table, field):
    store = new_run(tmp_path)
    assign(store, "implement")
    run = store.get_run(RUN)
    effect, = store.list_outbox(RUN)
    with store.transaction() as db:
        if table == "runs":
            run[field] = "mismatched"
            db.execute("UPDATE runs SET state = ? WHERE run_id = ?", (canonical_json(run), RUN))
        else:
            effect_id = effect["effect_id"]
            effect[field] = "mismatched"
            db.execute("UPDATE outbox SET record = ? WHERE effect_id = ?", (canonical_json(effect), effect_id))
    with pytest.raises(WorkflowContractError, match="REFUSE_RUN") as exc:
        _plan(store)
    assert str(store.path) not in str(exc.value)


def test_pause_expired_cli_requires_operator_and_current_version(tmp_path, monkeypatch, capsys):
    _fixture(tmp_path, monkeypatch)
    assert session_hook.main([
        "workflow", "start", "--org", "default", "--run", "expiring", "--task", "Expiry fixture",
    ]) == 0
    capsys.readouterr()
    store = WorkflowStore(tmp_path / "data" / STORE_FILENAME)
    with monkeypatch.context() as expired_clock:
        expired_clock.setattr(engine, "_now", lambda: datetime.now(UTC) - timedelta(hours=1))
        assignment = engine.create_assignment(
            store, run_id="expiring", expected_version=1, step_id="first", agent_id="role-first",
            provider=provider_binding("default", "mock"), input_artifact_ids=[],
        )

    def invoke(version):
        code = session_hook.main([
            "workflow", "pause-expired", "--org", "default", "--run", "expiring",
            "--request-json", json.dumps({"expected_version": version}),
        ])
        return code, json.loads(capsys.readouterr().out)

    version = assignment["run_version"]
    with monkeypatch.context() as unauthenticated:
        unauthenticated.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        code, response = invoke(version)
        assert code == 1 and response["error"].startswith("REFUSE_OPERATOR")
    code, response = invoke(version - 1)
    assert code == 1 and response["error"].startswith("REFUSE_STALE")
    code, response = invoke(version)
    assert code == 0 and response["status"] == "paused"
    assert store.get_run("expiring")["pause_reason"] == "REFUSE_TIMEOUT"


def test_pending_and_interrupted_delivery_have_different_actions(tmp_path):
    store = new_run(tmp_path)
    assignment = assign(store, "implement", agent="assigned-worker")
    original, = store.list_outbox(RUN)
    before = store.path.read_bytes()
    pending = _plan(store)
    assert pending["next_actions"] == [{
        "action": "retry-dispatch", "effect_id": original["effect_id"],
        "operation_id": original["operation_id"], "kind": "dispatch",
        "status": "pending", "revision": 1,
    }]
    assert store.path.read_bytes() == before

    engine.claim_outbox(store, effect_id=original["effect_id"])
    claimed = _plan(store)
    action, = claimed["next_actions"]
    assert action["action"] == "reconcile" and action["status"] == "claimed"
    assert action["effect_id"] == original["effect_id"]
    assert action["operation_id"] == original["operation_id"]
    assert "only with proof" in action["instruction"]
    assert assignment["session_id"] not in json.dumps(claimed)

    engine.reconcile_outbox(store, effect_id=original["effect_id"], outcome="succeeded")
    assert _plan(store)["next_actions"] == [{"action": "wait-for-workers", "worker_ids": ["assigned-worker"]}]


def test_prior_revision_reconciliation_precedes_exact_corrective_worker(tmp_path):
    spec = fixture("workflow")
    spec["steps"][0]["workers"] = [
        {"id": "author-a", "assigned_paths": ["src/a/"]}, {"id": "author-b", "assigned_paths": ["src/b/"]},
    ]
    spec["steps"][1]["workers"] = [
        {"id": "tester-a", "assigned_paths": []}, {"id": "tester-b", "assigned_paths": []},
    ]
    store = new_run(tmp_path, spec)
    for worker in ("author-a", "author-b"):
        submit(store, assign(store, "implement", agent=worker), worker)
    artifacts = ("art-author-a", "art-author-b")
    reviewer = assign(store, "test", agent="tester-a", artifacts=artifacts)
    assign(store, "test", agent="tester-b", artifacts=artifacts)
    interrupted = store.list_outbox(RUN)[-1]
    engine.claim_outbox(store, effect_id=interrupted["effect_id"])
    reject(store, reviewer, "author-b", "reject", observed="Private findings marker")

    plan = _plan(store)
    assert (plan["status"], plan["active_step_id"], plan["revision"]) == ("ready", "implement", 2)
    assert plan["rework_worker_id"] == "author-b"
    action, = plan["next_actions"]
    assert (action["action"], action["status"], action["revision"]) == ("reconcile", "uncertain", 1)
    assert action["operation_id"] == interrupted["operation_id"]
    assert "Private findings marker" not in json.dumps(plan)

    engine.reconcile_outbox(store, effect_id=interrupted["effect_id"], outcome="succeeded")
    assert _plan(store)["next_actions"] == [{"action": "dispatch", "worker_id": "author-b"}]


@pytest.mark.parametrize("attempt_limit", [1, 3])
def test_expired_and_paused_assignments_show_attempt_exhaustion(tmp_path, monkeypatch, attempt_limit):
    spec = fixture("workflow")
    spec["steps"][0]["attempt_limit"] = attempt_limit
    store = new_run(tmp_path, spec)
    with monkeypatch.context() as expired_clock:
        expired_clock.setattr(engine, "_now", lambda: datetime.now(UTC) - timedelta(hours=1))
        assign(store, "implement", agent="expired-worker")
    plan = _plan(store)
    assert plan["blocked_reasons"] == ["REFUSE_TIMEOUT"]
    assert plan["next_actions"] == [{"action": "pause-expired", "worker_ids": ["expired-worker"]}]
    engine.pause_expired(store, run_id=RUN, expected_version=plan["version"])
    paused = _plan(store)
    assert paused["status"] == "paused"
    if attempt_limit == 1:
        assert paused["blocked_reasons"] == ["REFUSE_TIMEOUT", "REFUSE_BUDGET"]
        assert paused["next_actions"] == [{"action": "resolve-blocker"}]
    else:
        assert paused["blocked_reasons"] == ["REFUSE_TIMEOUT"]
        assert paused["next_actions"] == [{"action": "resume"}]

    engine.revoke_run(store, run_id=RUN, expected_version=paused["version"], reason="Private policy marker")
    revoked = _plan(store)
    assert "REFUSE_POLICY" in revoked["blocked_reasons"]
    if attempt_limit > 1:
        assert revoked["next_actions"] == [{"action": "resolve-policy"}]
    assert "Private policy marker" not in json.dumps(revoked)


@pytest.mark.parametrize(("outcome", "status"), [("succeeded", "complete"), ("failed", "hook_failed")])
def test_completion_hook_recovery_and_terminal_outcomes(tmp_path, outcome, status):
    store = new_run(tmp_path)
    submit(store, assign(store, "implement"), "implemented")
    submit(store, assign(store, "test", artifacts=["art-implemented"]), "tested")
    submit(store, assign(store, "review", artifacts=["art-tested"]), "reviewed")
    plan = _plan(store)
    assert plan["status"] == "completion_pending"
    action, = plan["next_actions"]
    assert action["action"] == "complete" and action["kind"] == "hook"
    engine.claim_outbox(store, effect_id=action["effect_id"])
    assert _plan(store)["next_actions"][0]["action"] == "reconcile"
    engine.reconcile_outbox(store, effect_id=action["effect_id"], outcome=outcome)
    terminal = _plan(store)
    assert terminal["status"] == status
    assert terminal["next_actions"] == [{"action": "none"}]
