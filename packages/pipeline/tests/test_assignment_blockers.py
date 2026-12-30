import json
import subprocess

import pytest

from pipeline import authoring, run_management, session_hook
from pipeline.org_context import resolve_org
from pipeline.session_management import manage_sessions
from pipeline.team_maps import installed_teams
from pipeline.team_setup import add_team_workflow, create_team
from pipeline.workflow_access import WorkflowAccess
from test_workflow_access import _fixture


def _write_definition(org, kind, key, *, relpath=None, **fields):
    metadata = {
        "id": key, "type": kind, "source": "internal", "owner": "fixtures",
        "confidence": 0.9, "effective_from": "2026-01-01", "tags": [],
        **fields,
    }
    text = f"---\n{json.dumps(metadata)}\n---\nDisposable fixture.\n"
    path = org.knowledge_dir / (relpath or authoring.default_target_relpath(kind, key))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def assignment(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    org = resolve_org(tmp_path)
    _write_definition(org, "role", "role-first", relpath="role-first.md",
                      allowed_tags=[], required_ids=[], forbidden=[])
    _write_definition(org, "role", "role-unused", allowed_tags=[], required_ids=[], forbidden=[])
    _write_definition(org, "workflow", "unused", steps=["role-unused"])
    _write_definition(org, "workflow", "other", steps=["role-first"])
    for team in ("alpha", "beta"):
        create_team(tmp_path, "default", {"id": team, "name": team, "role_ids": [], "workflow_ids": []})
    controller = WorkflowAccess(org).controller()
    controller.start("other-run", "Deliver the fixture", "managed")
    admitted = session_hook.admit_session(
        "other-session", "Review the fixture", workflow_id="other", knowledge_dir=org.knowledge_dir,
        data_dir=org.data_dir, repo=tmp_path, auto_role=True,
    )
    assert admitted["ok"], admitted
    return org, controller


def _stage(org, kind, key, target, draft):
    return authoring.stage_proposal(
        kind=kind, target_id=key, knowledge_dir=org.knowledge_dir, artifact_markdown=draft, org=org,
        target_relpath=target.relative_to(org.knowledge_dir).as_posix(),
        evals_dir=org.org_root / "evals" / "roles",
    )["proposal"]["id"]


def _promote(org, proposal_id):
    return authoring.promote_proposal(
        org.knowledge_dir, proposal_id, org=org, evals_dir=org.org_root / "evals" / "roles",
    )


def _blockers(org, proposal_id):
    return run_management.manage_runs(org, {"action": "list", "proposal_id": proposal_id})


@pytest.mark.parametrize(("kind", "key"), [("workflow", "unused"), ("role", "role-unused")])
def test_unrelated_work_permits_staged_assignment(assignment, kind, key):
    org, controller = assignment
    target = org.knowledge_dir / authoring.default_target_relpath(kind, key)
    draft = target.read_text(encoding="utf-8") + "\nReviewed assignment.\n"
    proposal_id = _stage(org, kind, key, target, draft)
    future = _write_definition(org, "workflow", "future", effective_from="2099-01-01", schema_version=9)
    before_run = controller.inspect("other-run")
    session_path = org.data_dir / "role-sessions" / "other-session.json"
    before_session = session_path.read_bytes()
    assert _blockers(org, proposal_id) == {"ok": True, "runs": [], "sessions": []}
    assert _promote(org, proposal_id)["proposal"]["status"] == "promoted"
    assert future.is_file()
    result = add_team_workflow(org.code_root, org.org_id, {"team_id": "alpha", "workflow_id": "unused"})
    assert result["team"]["role_ids"] == ["role-unused"]
    reloaded = resolve_org(org.code_root)
    teams, _ = installed_teams(reloaded.org_root, reloaded.manifest)
    assert {team.id: team.workflow_ids for team in teams} == {"alpha": ["unused"], "beta": []}
    assert {team.id: team.role_ids for team in teams} == {"alpha": ["role-unused"], "beta": []}
    assert target.read_text(encoding="utf-8") == draft
    assert controller.inspect("other-run") == before_run
    assert session_path.read_bytes() == before_session


@pytest.mark.parametrize(("kind", "key", "relpath"), [
    ("workflow", "other", "workflows/other.md"),
    ("role", "role-first", "role-first.md"),
])
def test_current_direct_session_blocks_only_its_definition_until_closed(assignment, kind, key, relpath):
    org, controller = assignment
    target = org.knowledge_dir / relpath
    original = target.read_text(encoding="utf-8")
    draft = original + "\nChanged active definition.\n"
    proposal_id = _stage(org, kind, key, target, draft)
    blockers = _blockers(org, proposal_id)
    session, = blockers["sessions"]
    assert session["session_id"] == "other-session"
    assert session["block_reason"]
    assert session["team_id"] is None and session["can_cancel"]
    assert "task" not in session
    session_path = org.data_dir / "role-sessions" / "other-session.json"
    original_session = json.loads(session_path.read_bytes())

    with pytest.raises(run_management.RunRequestError, match="affected sessions"):
        _promote(org, proposal_id)
    assert target.read_text(encoding="utf-8") == original
    assert manage_sessions(org, {
        "action": "cancel_session", "reference": session["reference"], "expected_revision": session["revision"],
        "team_id": session["team_id"], "confirmed": True,
    }) == {"ok": True}
    ended = json.loads(session_path.read_bytes())
    assert ended["cancelled"] is True and ended["completed"] is True and ended["cancelled_at"]
    for field in ("session_id", "turn", "task", "workflow_id", "role_id"):
        assert ended[field] == original_session[field]

    if kind == "role":
        managed, = _blockers(org, proposal_id)["runs"]
        assert managed["run_id"] == "other-run" and managed["block_reason"]
        with pytest.raises(run_management.RunRequestError, match="affected managed runs"):
            _promote(org, proposal_id)
        assert run_management.manage_runs(org, {
            "action": "cancel", "run_id": managed["run_id"], "expected_version": managed["version"],
        }) == {"ok": True}
    assert _blockers(org, proposal_id) == {"ok": True, "runs": [], "sessions": []}
    assert _promote(org, proposal_id)["proposal"]["status"] == "promoted"
    assert target.read_text(encoding="utf-8") == draft
    assert controller.inspect("other-run")["status"] == ("cancelled" if kind == "role" else "ready")


def test_unchanged_workflow_does_not_block_assignment_with_open_session(assignment):
    org, _ = assignment
    target = org.knowledge_dir / "workflows/other.md"
    proposal_id = _stage(org, "workflow", "other", target, target.read_text(encoding="utf-8"))
    assert _blockers(org, proposal_id) == {"ok": True, "runs": [], "sessions": []}
    assert _promote(org, proposal_id)["proposal"]["status"] == "promoted"
    assert add_team_workflow(org.code_root, org.org_id, {"team_id": "alpha", "workflow_id": "other"})["ok"]


def test_adding_workflow_membership_preserves_existing_managed_team_pin(assignment):
    org, controller = assignment
    assert add_team_workflow(org.code_root, org.org_id, {"team_id": "alpha", "workflow_id": "managed"})["ok"]
    controller.start("team-run", "Deliver team fixture", "managed", team_id="alpha")
    before = controller.inspect("team-run")
    without_team = controller.inspect("other-run")

    assert add_team_workflow(org.code_root, org.org_id, {"team_id": "beta", "workflow_id": "managed"})["ok"]
    access = WorkflowAccess(resolve_org(org.code_root))
    assert access.resolve_team("managed", "alpha") == before["team_id"] == "alpha"
    assert access.resolve_team("managed") is None
    assert access.controller().inspect("team-run") == before
    assert access.controller().inspect("other-run") == without_team


def test_direct_blockers_ignore_completed_and_other_organization_sessions(assignment):
    org, _ = assignment
    path = org.data_dir / "role-sessions" / "other-session.json"
    state = json.loads(path.read_bytes())
    path.write_text(json.dumps({**state, "completed": True}), encoding="utf-8")
    cross_org = path.with_name("foreign-session.json")
    cross_org.write_text(json.dumps({**state, "session_id": "foreign-session", "org_id": "foreign"}),
                         encoding="utf-8")
    previous = cross_org.read_bytes()

    target = org.knowledge_dir / "workflows/other.md"
    proposal_id = _stage(org, "workflow", "other", target, target.read_text(encoding="utf-8") + "Edit.\n")
    assert _blockers(org, proposal_id) == {"ok": True, "runs": [], "sessions": []}
    assert _promote(org, proposal_id)["proposal"]["status"] == "promoted"
    assert cross_org.read_bytes() == previous


def test_invalid_current_workflow_is_lookup_failure_for_role_impact(assignment):
    org, controller = assignment
    target = org.knowledge_dir / "roles/role-unused.md"
    proposal_id = _stage(org, "role", "role-unused", target, target.read_text(encoding="utf-8") + "Edit.\n")
    _write_definition(org, "workflow", "malformed", schema_version=9)
    assert _blockers(org, proposal_id) == {"ok": True, "runs": [], "sessions": []}

    live_workflow = org.knowledge_dir / "workflows/managed.md"
    live_workflow.write_text(live_workflow.read_text(encoding="utf-8").replace('"schema_version": 2', '"schema_version": 9'),
                             encoding="utf-8")
    match = "Could not verify the current workflow dependencies"
    with pytest.raises(run_management.RunRequestError, match=match):
        _blockers(org, proposal_id)
    with pytest.raises(run_management.RunRequestError, match=match):
        _promote(org, proposal_id)
    assert controller.inspect("other-run")["status"] == "ready"
