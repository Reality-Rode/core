from io import StringIO
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from pipeline import feedback_controls, role_feedback, session_hook, usage
from pipeline.team_directories import TeamRoute
from pipeline.workflow_access import WorkflowAccess


ROOT = Path(__file__).resolve().parents[3]
REQUEST = {"role": "Reviewer", "rule": "Include a minimal reproduction.", "request_id": "req"}
SUBMIT = ["feedback", "--session", "chat", "--request-json", "-"]


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    org = feedback_controls._fixture(tmp_path)
    monkeypatch.setattr(session_hook, "find_core_root", lambda: tmp_path)
    monkeypatch.setattr(session_hook, "_directory_route", lambda *_: None)
    monkeypatch.setattr(session_hook.git_enforcement, "snapshot", lambda *_: None)
    monkeypatch.setattr(usage, "current", lambda: None)

    def run(*args, payload=REQUEST, org_id=org.name, expected=0):
        monkeypatch.setattr("sys.stdin", StringIO(json.dumps(payload)))
        status = session_hook.main([*args, "--org", org_id])
        result = json.loads(capsys.readouterr().out)
        assert status == expected, result
        return result

    return org, run


def test_conversation_fixture_calls_and_recording():
    rows = feedback_controls.controls(ROOT)
    assert len(rows) >= 10
    assert all(row["passed"] for row in rows), rows


def test_default_project_repo_keeps_feedback_in_admitted_org(cli, tmp_path):
    org, run = cli
    shutil.copytree(org / "knowledge", tmp_path / "knowledge")
    project = tmp_path / "project"
    (project / "packages" / "pipeline" / "src" / "pipeline").mkdir(parents=True)
    repo = ["--repo", str(project)]
    out = run("admit", "--session", "chat", *repo, "--workflow", "feedback-control",
              "--task", "Coordinate", org_id="default")
    assert "Reusable role feedback" in out["pack_text"]
    assert "active session admitted in this scope" in run(*SUBMIT, org_id="default", expected=1)["error"]
    result = run(*SUBMIT, *repo, org_id="default")
    assert result["role_id"] == "role-reviewer"
    assert result["review_url"] == (f"http://127.0.0.1:5173/o/default/studio?tab=proposals"
                                    f"&proposal={result['id']}")
    assert (tmp_path / "knowledge" / "proposals" / result["id"]).is_dir()
    assert not (project / "knowledge").exists()


def test_feedback_refuses_override_wrong_org_finished_and_alias(cli):
    org, run = cli
    run("admit", "--session", "chat", "--task", "Coordinate")
    assert "overrides" in run("--data-dir", str(org / "data"), *SUBMIT, expected=1)["error"]
    assert "missing session" in run(*SUBMIT, org_id="default", expected=1)["error"]
    result = run("feedback", "--session", " chat", "--request-json", "-", expected=1)
    assert "invalid feedback session ID" in result["error"]
    result = run("feedback", "--session", "chat", "--request-json", json.dumps(REQUEST), expected=1)
    assert "stdin" in result["error"]
    path = org / "data" / "role-sessions" / "chat.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["completed"] = True
    path.write_text(json.dumps(state), encoding="utf-8")
    assert "Reusable role feedback" not in run("show", "--session", "chat")["pack_text"]
    assert "active session" in run(*SUBMIT, expected=1)["error"]
    assert not list((org / "knowledge" / "proposals").glob("feedback-*"))


def test_duplicate_json_fields_are_rejected(cli, capsys, monkeypatch):
    org, run = cli
    run("admit", "--session", "chat", "--task", "Coordinate")
    raw = json.dumps(REQUEST)[:-1] + ', "title": "First", "title": "Second"}'
    monkeypatch.setattr("sys.stdin", StringIO(raw))
    assert session_hook.main([*SUBMIT, "--org", org.name]) == 1
    result = json.loads(capsys.readouterr().out)
    assert "unique fields" in result["error"]
    assert not (org / "knowledge" / "proposals").exists()


def test_stale_role_pack_requires_readmission(cli):
    org, run = cli
    run("admit", "--session", "chat", "--task", "Coordinate")
    role = org / "knowledge" / "roles" / "role-coordinator.md"
    with role.open("a", encoding="utf-8") as stream:
        stream.write("\nA later synthetic clarification.\n")
    assert "outdated" in run(*SUBMIT, expected=1)["error"]
    run("admit", "--session", "chat", "--task", "Coordinate")
    assert run(*SUBMIT, payload={**REQUEST, "role": "self"})["role_id"] == "role-coordinator"


def test_directory_route_binding(cli, tmp_path, monkeypatch):
    org, run = cli
    project = tmp_path / "project"
    project.mkdir()
    route = TeamRoute(org.name, "team", ("feedback-control",), tuple(feedback_controls._ROLES), (), project)
    monkeypatch.setattr(session_hook, "_directory_route", lambda *_: route)
    monkeypatch.setattr(WorkflowAccess, "shared_policies", lambda _: {})
    captured = []

    def capture(org, state, request, **kwargs):
        captured.append((org.org_id, state["role_id"], request, kwargs))
        return {"ok": True}

    monkeypatch.setattr(role_feedback, "capture_feedback", capture)
    run("admit", "--session", "chat", "--task", "Coordinate")
    run(*SUBMIT)
    assert captured == [(org.name, "role-coordinator", REQUEST, {"route": route})]
    relocated = tmp_path / "other-folder"
    relocated.mkdir()
    route = TeamRoute(org.name, route.team_id, route.workflow_ids, route.role_ids, route.policy_ids, relocated)
    assert "active session" in run(*SUBMIT, expected=1)["error"]
    assert len(captured) == 1


def test_managed_requires_operator_and_passes_verified_step_and_roster(cli, monkeypatch):
    org, run = cli
    command = ["workflow", "feedback", "--run", "managed", "--request-json", "-"]

    def deny(_):
        raise ValueError("REFUSE_OPERATOR: operator credential required")

    monkeypatch.setattr(WorkflowAccess, "require_operator", deny)
    assert run(*command, expected=1)["error"].startswith("REFUSE_OPERATOR:")
    calls = []
    steps = [
        {"role_id": "role-coordinator", "step_id": "coordination"},
        {"role_id": "role-reviewer", "step_id": "review"},
    ]
    saved_run = {
        "root_session_id": "managed", "run_id": "managed", "workflow_id": "example.v2",
        "active_step_id": "coordination", "status": "running", "revoked": False,
        "team_id": "team", "spec": {"steps": steps},
    }

    def verify(run, *, revoke_on_drift):
        calls.append(("verify", run, revoke_on_drift))

    def capture(scope, state, request, **options):
        calls.append(("capture", scope.org_id, state, request, options))
        return {"ok": True}

    controller = SimpleNamespace(
        inspect=lambda _: saved_run, _policy_snapshot=verify, _step=session_hook.WorkflowController._step,
    )
    monkeypatch.setattr(WorkflowAccess, "require_operator", lambda _: calls.append("operator"))
    monkeypatch.setattr(WorkflowAccess, "authorization", lambda _: calls.append("authorize"))
    monkeypatch.setattr(WorkflowAccess, "controller", lambda *args, **kwargs: controller)
    monkeypatch.setattr(role_feedback, "capture_feedback", capture)
    run(*command)
    assert calls == [
        "operator", "authorize", ("verify", saved_run, False),
        ("capture", org.name, {
            "session_id": "managed", "role_id": "role-coordinator", "org_id": org.name,
            "workflow_id": "example.v2", "workflow_run_id": "managed", "team_id": "team",
            "step": 0, "step_id": "coordination", "completed": False,
        }, REQUEST, {"managed": True, "managed_roles": {"role-coordinator", "role-reviewer"}}),
    ]
    saved_run["status"] = "completed"
    assert "active managed step" in run(*command, expected=1)["error"]
    assert len(calls) == 6
