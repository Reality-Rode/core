import json
from shutil import copytree

import pytest

from pipeline import session_hook
from pipeline.authoring import studio_workflow
from pipeline.export_ui import export_ui
from pipeline.org_context import resolve_org
from pipeline.workflow_access import WorkflowAccess
from pipeline.workflow_store import read_run, write_run
from test_workflow_access import _fixture, enable_rollout


TASK = "Implement the fixture"


def _team(team_id, *, workflow="managed"):
    return {"id": team_id, "name": team_id.title(), "role_ids": ["role-first"], "workflow_ids": [workflow]}


def _set_teams(org, *teams):
    org.data_dir.mkdir(parents=True, exist_ok=True)
    (org.data_dir / "teams.yaml").write_text(json.dumps({"teams": teams}), encoding="utf-8")


def _studio(org, command, **payload):
    return studio_workflow(org, command, payload, codex_connection=None, model=None)


def test_start_pins_team_from_cli_and_studio_through_assignment(tmp_path, monkeypatch, capsys):
    _fixture(tmp_path, monkeypatch)
    org = resolve_org(tmp_path)
    _set_teams(org, _team("design"), _team("delivery"), _team("unrelated", workflow="other-flow"))

    def cli(operation, *args):
        session_hook.main(["workflow", operation, "--org", "default", "--run", "cli-run", *args])
        return json.loads(capsys.readouterr().out)

    run = cli("start", "--task", TASK, "--workflow", "managed", "--team", "design")["run"]
    assert run["team_id"] == "design"
    assert cli("start", "--task", TASK, "--workflow", "managed", "--team", "design")["run"] == run
    assert cli("start", "--task", TASK, "--workflow", "managed", "--team", "delivery")["error"].startswith(
        "REFUSE_STALE",
    )
    assert cli("preview", "--task", TASK, "--team", "unrelated")["error"].startswith("REFUSE_TEAM")
    assert _studio(org, "workflow/preview", task=TASK, team_id="delivery")["preview"]["team_id"] == "delivery"
    assert _studio(org, "workflow/start", task=TASK, team_id="delivery")["run"]["team_id"] == "delivery"
    assert _studio(org, "workflow/start", task=TASK)["run"]["team_id"] is None

    # Profile/rollout remains valid if display teams are reorganized.
    _set_teams(org, _team("delivery"))
    assert cli("inspect")["run"]["team_id"] == "design"
    dispatch = cli("dispatch", "--provider", "mock", "--request-json", '{"expected_version":1}')
    assert dispatch["assignment"]["team_id"] == "design"
    assert _studio(org, "workflow/start", task=TASK)["run"]["team_id"] == "delivery"


def test_team_selection_is_scoped_to_organization(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    studio = tmp_path / "orgs" / "studio"
    copytree(tmp_path / "knowledge", studio / "knowledge")
    (studio / "org.yaml").write_text(json.dumps({
        "id": "studio", "name": "Studio", "default_workflow": "managed",
        "active_roles": ["role-first"], "teams": [_team("studio-team")],
    }), encoding="utf-8")
    enable_rollout(tmp_path, monkeypatch, "default", "studio")
    org = resolve_org(tmp_path, "studio")
    _set_teams(resolve_org(tmp_path), _team("default-team"))

    with pytest.raises(ValueError, match="REFUSE_TEAM"):
        _studio(org, "workflow/start", task=TASK, team_id="default-team")

    run = _studio(org, "workflow/start", task=TASK)["run"]
    assert run["organization_id"] == "studio"
    assert run["team_id"] == "studio-team"
    with pytest.raises(ValueError, match="REFUSE_TEAM"):
        _studio(resolve_org(tmp_path), "workflow/start", task=TASK, team_id="studio-team")


def test_export_attributes_only_legacy_runs_with_a_unique_membership(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    org = resolve_org(tmp_path)
    _set_teams(org, _team("delivery"), _team("design"))
    controller = WorkflowAccess(org).controller()
    controller.start("ambiguous", TASK)
    controller.start("legacy", TASK)
    controller.start("assigned", TASK, team_id="design")
    with controller.store.transaction() as db:
        legacy = read_run(db, "legacy")
        del legacy["team_id"]
        write_run(db, legacy)

    out = tmp_path / "export"

    def managed_runs():
        export_ui(out, org=org)
        payload = json.loads((out / "workflow.json").read_text(encoding="utf-8"))
        return {run["run_id"]: run for run in payload["managed_runs"]}

    assert managed_runs()["legacy"]["team_id"] is None
    _set_teams(org, _team("delivery"))
    runs = managed_runs()
    assert {run_id: run["team_id"] for run_id, run in runs.items()} == {
        "ambiguous": None, "assigned": "design", "legacy": "delivery",
    }
    assert all(run["organization_id"] == "default" for run in runs.values())
    assert "team_id" not in controller.inspect("legacy")
    assert controller.inspect("ambiguous")["team_id"] is None


def test_deduplicated_session_cannot_inherit_another_teams_turns(tmp_path):
    from pipeline.dashboard_export import load_sessions

    dirs = [tmp_path / "a", tmp_path / "b"]
    for directory in dirs:
        sessions = directory / "role-sessions"
        sessions.mkdir(parents=True)
        (sessions / "shared.json").write_text(json.dumps({
            "session_id": "shared", "team_id": directory.name, "workflow_id": "managed",
        }), encoding="utf-8")
    [session] = load_sessions(dirs, [], ["role-first"])
    assert session["ambiguous_scope"] is True
    assert session["turns"] == []
