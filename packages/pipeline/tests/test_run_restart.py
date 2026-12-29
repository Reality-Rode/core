import hashlib
import json
import os

import pytest

from pipeline import run_restart, workflow_access, workflow_patch
from pipeline import workflow_engine as engine
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_store import canonical_json, digest
from test_workflow_access import _fixture
from test_workflow_engine import fixture


_TASK = "Private restart task fixture"


@pytest.fixture
def managed(tmp_path, monkeypatch, capsys):
    root = tmp_path / "checkout"
    _fixture(root, monkeypatch)
    monkeypatch.setattr(run_restart, "find_code_root", lambda: root)
    monkeypatch.setattr(workflow_access, "_authority_root", lambda: tmp_path / "authority")
    controller = workflow_access.WorkflowAccess(resolve_org(root, "default")).controller()

    def invoke(run_id="source", *options):
        code = run_restart.main(["--org", "default", "--run-id", run_id, *options])
        captured = capsys.readouterr()
        assert not captured.err
        assert _TASK not in captured.out
        return code, json.loads(captured.out)

    return root, controller, invoke


def _cancel(controller, run_id="source"):
    engine.cancel_run(
        controller.store, run_id=run_id, expected_version=controller.inspect(run_id)["version"],
        reason="Cancelled fixture",
    )
    return controller.inspect(run_id)


def _broker_task(controller, run_id):
    with controller.store.transaction(write=False) as db:
        return db.execute("SELECT task FROM broker_runs WHERE run_id = ?", (run_id,)).fetchone()[0]


def test_legacy_reference_allows_safe_recovery_and_cancellation(managed):
    from pipeline.run_management import manage_runs
    root, controller, invoke = managed
    org = resolve_org(root)
    controller.start("QA run", _TASK)
    item, = manage_runs(org, {"action": "list"})["runs"]
    ref = item["reference"]
    assert item["can_cancel"] and ref.startswith("rrref-")
    assert invoke(ref, "--inspect")[1]["recovery"]["run_id"] == ref
    manage_runs(org, {"action": "cancel", "run_id": ref, "expected_version": item["version"]})
    assert controller.inspect("QA run")["status"] == "cancelled"
    assert invoke(ref)[0] == 0


def test_redacted_plan_intent_cannot_expand_to_delivery(managed):
    root, controller, invoke = managed
    doc = root / "knowledge/workflows/managed.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace('"hook_id": "none"', '"hook_id": "publish"'),
                   encoding="utf-8")
    controller.start("source", "Plan only " + _TASK)
    _cancel(controller)
    with controller.store.transaction() as db:
        db.execute("UPDATE broker_runs SET task=? WHERE run_id='source'", (_TASK,))
    assert "planning-only" in invoke()[1]["error"]


def test_restart_uses_current_workflow_and_original_task_and_team(managed, monkeypatch):
    root, controller, invoke = managed
    monkeypatch.setattr(workflow_access.WorkflowAccess, "resolve_team", lambda self, workflow, team: team or "delivery")
    source = workflow_access.WorkflowAccess(resolve_org(root)).controller()
    source.start("source", _TASK, team_id="delivery")
    original = _cancel(source)
    role = root / "knowledge" / "role-first.md"
    role.write_text(role.read_text(encoding="utf-8") + "Current role guidance.\n", encoding="utf-8")

    code, result = invoke()
    assert code == 0
    replacement = result["run_id"]
    assert result == {"ok": True, "run_id": replacement, "status": "ready", "active_step_id": "first"}
    assert replacement != original["run_id"]
    fresh = controller.inspect(replacement)
    assert fresh["status"] == "ready"
    assert fresh["workflow_id"] == original["workflow_id"]
    assert fresh["team_id"] == original["team_id"] == "delivery"
    assert fresh["snapshot_digest"] != original["snapshot_digest"]
    assert not fresh["assignment_ids"] and not fresh["accepted"]
    assert _broker_task(controller, replacement) == _TASK
    assert controller.inspect("source") == original

    assert invoke() == (0, result)
    assert len(controller.store.list_events(replacement)) == 1


def test_restart_requires_confirmation_of_new_unique_team(managed, monkeypatch):
    _, controller, invoke = managed
    controller.start("source", _TASK)
    original = _cancel(controller)
    assert original["team_id"] is None

    monkeypatch.setattr(workflow_access.WorkflowAccess, "resolve_team", lambda self, workflow, team: "delivery")

    code, output = invoke()
    assert code == 1 and "--team" in output["error"]
    assert invoke("source", "--team", "another-team")[0] == 1
    code, output = invoke("source", "--team", "delivery")
    assert code == 0
    assert controller.inspect(output["run_id"])["team_id"] == "delivery"
    assert controller.inspect("source") == original


def test_restart_refuses_a_hardlinked_store(managed):
    root, controller, invoke = managed
    controller.start("source", _TASK)
    _cancel(controller)
    os.link(controller.store.path, root / "store-alias.sqlite3")
    code, output = invoke()
    assert code == 1 and output["error"].startswith("REFUSE_RUN")


def test_restart_blocks_live_revoked_or_complete_runs(managed):
    _, controller, invoke = managed
    controller.start("ready", _TASK)
    assert invoke("ready")[1]["error"].startswith("REFUSE_RESTART")
    engine.revoke_run(controller.store, run_id="ready", expected_version=1, reason="Revoked fixture")
    code, response = invoke("ready")
    assert code == 1 and "Cancel the revoked run" in response["error"]

    controller.start("complete", _TASK)
    dispatch = controller.dispatch("complete", expected_version=1, provider=provider_binding("default", "mock"))
    assignment = dispatch["assignment"]
    controller.record(
        "complete", assignment_id=assignment["assignment_id"], session_id=assignment["session_id"],
        artifacts={"report": "Complete fixture"}, result={
            "assignment_id": assignment["assignment_id"], "result_id": "reported",
            "output_contract_version": "report",
            "artifacts": [{"artifact_id": "report", "immutable": True,
                           "digest": "sha256:" + hashlib.sha256(b"Complete fixture").hexdigest()}],
        },
    )
    assert controller.inspect("complete")["status"] == "complete"
    assert invoke("complete")[1]["error"].startswith("REFUSE_RESTART")


def test_restart_requires_effect_reconciliation(managed):
    _, controller, invoke = managed
    controller.start("source", _TASK)
    controller.dispatch("source", expected_version=1, provider=provider_binding("default", "mock"))
    _cancel(controller)
    effect, = controller.store.list_outbox("source")
    assert effect["status"] == "uncertain"
    assert invoke()[1]["error"].startswith("REFUSE_OUTBOX")

    engine.reconcile_outbox(controller.store, effect_id=effect["effect_id"], outcome="not_delivered")
    assert invoke()[0] == 0


def test_restart_rejects_unscoped_and_unsafe_ids(managed, monkeypatch):
    root, controller, invoke = managed
    controller.start("source", _TASK)
    _cancel(controller)
    with monkeypatch.context() as unauthenticated:
        unauthenticated.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        assert invoke()[1]["error"].startswith("REFUSE_OPERATOR")

    for org_id, repo, run_id in (
        ("another-org", str(root), "foreign-org"),
        ("default", str(root / "another-repo"), "foreign-repo"),
    ):
        spec = fixture("workflow")
        spec["organization_id"] = org_id
        run = engine.create_run(
            controller.store, organization_id=org_id, repository_id=repo, root_session_id=run_id,
            spec=spec, baseline_digest="sha256:" + "0" * 64,
        )
        engine.cancel_run(
            controller.store, run_id=run_id, expected_version=run["version"], reason="Cancelled fixture"
        )
    for run_id in ("foreign-org", "foreign-repo", "missing", "../../private", "drive:private", "x\nprivate"):
        code, output = invoke(run_id)
        assert code == 1 and output["error"].startswith("REFUSE_RUN")
        assert run_id not in output["error"]


def test_restart_verifies_patch_metadata_and_recaptures_baseline(managed, monkeypatch):
    root, controller, invoke = managed
    doc = root / "knowledge" / "workflows" / "managed.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace('"report"', '"patch-v1"'), encoding="utf-8")
    heads = iter(["1" * 40, "2" * 40])
    monkeypatch.setattr(workflow_patch, "capture_patch_baseline", lambda *args, **kwargs: next(heads))
    controller.start("source", _TASK)
    _cancel(controller)
    saved = _broker_task(controller, "source")
    assert json.loads(saved[1:])["patch_baseline_head"] == "1" * 40

    with controller.store.transaction() as db:
        db.execute(
            "UPDATE broker_runs SET task = ? WHERE run_id = ?",
            ("\x00" + canonical_json({"task": _TASK, "patch_baseline_head": "a" * 40}), "source"),
        )
    assert invoke()[1]["error"].startswith("REFUSE_PATCH")
    with controller.store.transaction() as db:
        db.execute("UPDATE broker_runs SET task = ? WHERE run_id = ?", (saved, "source"))

    code, result = invoke()
    assert code == 0
    new_task = _broker_task(controller, result["run_id"])
    assert json.loads(new_task[1:]) == {"patch_baseline_head": "2" * 40, "task": _TASK}


def test_restart_does_not_reuse_a_run_with_another_snapshot(managed):
    _, controller, invoke = managed
    controller.start("source", _TASK)
    _cancel(controller)
    collision_id = "restart-" + digest(["default", controller.repository_id, "source"]).split(":")[1]
    existing = controller.start(collision_id, "Another task fixture")
    code, result = invoke()
    assert code == 1 and result["error"].startswith("REFUSE_STALE")
    assert controller.inspect(collision_id) == existing


def test_full_single_step_can_restart_after_workflow_gains_hook(managed):
    root, controller, invoke = managed
    source = controller.start("source", _TASK)
    assert source["plan_only"] is False
    _cancel(controller)
    doc = root / "knowledge/workflows/managed.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace('"hook_id": "none"', '"hook_id": "publish"'),
                   encoding="utf-8")
    code, result = invoke()
    assert code == 0
    assert controller.inspect(result["run_id"])["spec"]["completion"]["hook_id"] == "publish"


def test_legacy_single_step_refuses_ambiguous_expansion(managed):
    root, controller, invoke = managed
    controller.start("source", _TASK)
    _cancel(controller)
    with controller.store.transaction() as db:
        db.execute("UPDATE runs SET state=json_remove(state,'$.plan_only') WHERE run_id='source'")
    doc = root / "knowledge/workflows/managed.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace('"hook_id": "none"', '"hook_id": "publish"'),
                   encoding="utf-8")
    assert "planning-only" in invoke()[1]["error"]
    from pipeline.run_management import manage_runs
    row, = manage_runs(resolve_org(root), {"action": "list"})["runs"]
    assert not row["can_restart"] and "planning-only" in row["reason"]
