"""Organization Manager admission and command boundaries against disposable projects."""
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pipeline import authoring, dashboard_export, manager_session, orgs, session_hook, team_directories, workflow_access
from pipeline.export_ui import export_ui
from pipeline.org_context import resolve_org
from pipeline.organization_manager import approve_manager_proposal
from pipeline.watchdog_profiles import panel


@pytest.fixture
def studio(tmp_path, monkeypatch):
    root = tmp_path / "engine"
    root.mkdir()
    source = Path(__file__).resolve().parents[3]
    shutil.copytree(source / "templates", root / "templates")
    shutil.copytree(source / "shared", root / "shared")
    profile = tmp_path / "home" / ".reality-rode"
    profile.parent.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    monkeypatch.setattr(session_hook, "find_core_root", lambda: root)
    monkeypatch.delenv("RR_ORG", raising=False)
    monkeypatch.setattr(Path, "home", lambda: profile.parent)

    project = tmp_path / "test-game"
    for checkout in (root, project):
        subprocess.run(["git", "init", "-q", str(checkout)], check=True)
        subprocess.run(
            ["git", "-C", str(checkout), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "Synthetic fixture"],
            check=True,
        )
    orgs.create(root, "game", "Synthetic game", target_repo=str(project),
                template=orgs.GAME_STUDIO_TEMPLATE, local_only=True)
    assigned = project / "design"
    assigned.mkdir()
    assign(root, assigned)
    monkeypatch.chdir(assigned)
    return root, project, assigned


def assign(root, *paths):
    team_directories.save_directories(root, "game", {
        "team_id": "game-dev-studio", "directories": [str(path) for path in paths],
        "version": team_directories.list_directories(root, "game")["version"],
    })


def invoke(capsys, *arguments, expected=0):
    code = session_hook.main(list(arguments))
    result = json.loads(capsys.readouterr().out)
    assert code == expected, result
    return result


@pytest.mark.parametrize("task", [
    "Create new roles and policies for our game dev studio",
    "Organization Manager, edit our team workflow",
    "Organization Manager, create a combat designer role and a QA policy for our team.",
    "Please organization-manager: could you draft a regional playtest workflow?",
])
def test_admission_and_record_preserve_game_workflow(studio, capsys, task):
    root, project, assigned = studio
    suggestion = invoke(capsys, "suggest-role", "--task", task)
    assert suggestion["suggested_role"] == manager_session.ROLE_ID
    assert suggestion["workflow_id"] == manager_session.WORKFLOW_ID
    result = invoke(capsys, "admit", "--session", "manager", "--task", task, "--auto-role")
    assert (result["org_id"], result["team_id"], result["workflow_id"], result["role_id"]) == (
        "game", "game-dev-studio", manager_session.WORKFLOW_ID, manager_session.ROLE_ID,
    )
    assert {"policy-secrets", "policy-destructive-ops"} <= set(result["required_ids"])
    assert "org-edit preview" in result["pack_text"] and "org-edit stage" in result["pack_text"]
    row = invoke(capsys, "record", "--session", "manager", "--actions", "read_file",
                 "--shell-ran", "--outcome", "passed")
    assert row["passed"] and row["compliant"] and row["git_check"]["active"]
    state = json.loads((root / "orgs/game/data/role-sessions/manager.json").read_text(encoding="utf-8"))
    assert state["manager_project"] == str(project) and state["manager_directory"] == str(assigned)
    delivery = invoke(capsys, "admit", "--session", "game-work", "--task", "Implement camera controls", "--auto-role")
    assert delivery["workflow_id"] == session_hook.STUDIO_WORKFLOW_ID
    knowledge = root / "orgs/game/knowledge"
    assert session_hook.load_workflow_steps(knowledge, "game-delivery") == session_hook.STUDIO_STEPS
    sessions = dashboard_export.load_sessions(
        [root / "orgs/game/data"], [row], session_hook.STUDIO_STEPS,
        knowledge_dir=knowledge, org_id="game",
    )
    exported = {session["session_id"]: session for session in sessions}
    assert [step["role_id"] for step in exported["manager"]["steps"]] == [manager_session.ROLE_ID]
    assert [step["role_id"] for step in exported["game-work"]["steps"]] == session_hook.STUDIO_STEPS


@pytest.mark.parametrize("task", [
    "Implement game policy selection in the combat code",
    "Explain how our studio workflow works",
    "Please do not create roles and policies for our studio",
    "Check whether 'create roles and policies for our studio' routes correctly",
    "Organization Manager, implement UI changes",
    "Organization Manager, edit the role hierarchy in the game engine",
])
def test_ordinary_work_is_never_manager_intent(task):
    assert not manager_session.requests_management(task)


@pytest.mark.parametrize("organization", ["default", "game"])
def test_unassigned_manager_in_an_empty_folder(studio, tmp_path, capsys, monkeypatch, organization):
    root, project, _ = studio
    knowledge = root / "knowledge"
    knowledge.mkdir()
    for policy in (root / "shared/policies").glob("*/1.0.0.md"):
        shutil.copyfile(policy, knowledge / f"{policy.parent.name}.md")
    folder = tmp_path / "planning"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.setenv("RR_ORG", organization)
    task = ("--task", "Start as the Organizational Manager role", "--auto-role")
    args = ("--session", "planning", "--repo", str(folder))
    assert not invoke(capsys, "admit", *args, *task, "--assigned-paths", "src", expected=1)["ok"]
    assert not invoke(capsys, "--data-dir", str(folder / "other-data"), "admit", *args, *task, expected=1)["ok"]
    result = invoke(capsys, "admit", *args, *task)
    assert result["org_id"] == organization and result["role_id"] == manager_session.ROLE_ID
    assert "org-edit" not in result["pack_text"] and not result.get("team_id")
    assert invoke(capsys, "show", *args)["role_id"] == manager_session.ROLE_ID
    assert not invoke(capsys, "org-edit", "list", "--session", "planning", expected=1)["ok"]
    result = invoke(capsys, "record", *args, "--actions", "edit-code", "--outcome", "passed")
    assert not result["compliant"] and not result["git_check"]["active"]
    if organization == "game":
        assert not invoke(capsys, "admit", *args, "--task", "Implement camera controls",
                          "--auto-role", expected=1)["ok"]
        ordinary = invoke(capsys, "admit", "--session", "other", "--repo", str(folder),
                          "--task", "Implement camera controls", "--auto-role", expected=1)
        assert ordinary["error"] == session_hook._NOT_THE_PROJECT
    monkeypatch.chdir(project)
    assert not invoke(capsys, "show", "--session", "planning", "--repo", str(project), expected=1)["ok"]


def test_unassigned_manager_cannot_acquire_a_team(studio, capsys, monkeypatch):
    root, project, assigned = studio
    monkeypatch.chdir(project)
    monkeypatch.setenv("RR_ORG", "game")
    args = ("--session", "chat", "--repo", str(project))
    task = ("--task", "Start as the Organizational Manager role", "--auto-role")
    dry = invoke(capsys, "admit", *args, *task, "--check-only")
    assert dry["role_id"] == manager_session.ROLE_ID and not dry["may_edit"]
    assert not (root / "orgs/game/data/role-sessions/chat.json").exists()
    reply = invoke(capsys, "admit", *args, *task)
    assert not reply.get("team_id") and reply["forbidden"] == manager_session.FORBIDDEN
    assert {"policy-secrets", "policy-destructive-ops"} <= set(reply["required_ids"])
    assert invoke(capsys, "show", *args)["role_id"] == manager_session.ROLE_ID
    for operation in manager_session.OPERATIONS:
        assert "assigned" in invoke(capsys, "org-edit", operation, "--session", "chat", expected=1)["error"]
    row = invoke(capsys, "record", *args, "--actions", "read_file", "--outcome", "passed")
    assert row["passed"] and row["compliant"]
    assert not invoke(capsys, "admit", *args, *task, "--workflow-run-id", "other", expected=1)["ok"]
    assert not invoke(capsys, "record", *args, "--actions", "read_file", "--no-git-check", expected=1)["ok"]
    monkeypatch.chdir(assigned)
    assert not invoke(capsys, "org-edit", "list", "--session", "chat", expected=1)["ok"]
    monkeypatch.chdir(project)
    assign(root, project)
    assert not invoke(capsys, "org-edit", "list", "--session", "chat", expected=1)["ok"]


def test_authoring_requires_current_manager_and_matching_directory(studio, capsys, monkeypatch):
    root, project, assigned = studio
    calls = []

    def request(org, route, session_id, operation, payload):
        calls.append((org.org_id, route.directory, session_id, operation, payload))
        return {"proposal": {"id": "example"}}

    monkeypatch.setitem(sys.modules, "pipeline.organization_manager", SimpleNamespace(manager_request=request))
    invoke(capsys, "admit", "--session", "delivery", "--task", "Plan the game delivery")
    resumed = invoke(capsys, "admit", "--session", "delivery", "--auto-role",
                     "--task", "Create roles and policies for our studio")
    assert resumed["workflow_id"] == "game-delivery"
    assert not invoke(capsys, "org-edit", "list", "--session", "delivery", expected=1)["ok"]
    assert not invoke(capsys, "admit", "--session", "delivery", "--task", "Edit studio roles",
                      "--workflow", manager_session.WORKFLOW_ID, expected=1)["ok"]
    assert not invoke(capsys, "org-edit", "list", "--session", "missing", expected=1)["ok"]
    invoke(capsys, "admit", "--session", "manager", "--task", "Prepare studio definitions",
           "--workflow", manager_session.WORKFLOW_ID)
    for command, options in (("switch", ["--role", "role-producer"]), ("handoff", ["--text", "delegate"]),
                             ("rework", ["--reason", "rework"]), ("completion-hook", [])):
        assert not invoke(capsys, command, "--session", "manager", *options, expected=1)["ok"]
    for payload in ("", "[]", '{"broken"'):
        assert not invoke(capsys, "org-edit", "preview", "--session", "manager",
                          "--request-json", payload, expected=1)["ok"]
    data = {"kind": "role", "target_id": "role-example", "artifact_markdown": "Synthetic example"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
    invoke(capsys, "org-edit", "stage", "--session", "manager", "--request-json", "-")
    assert calls == [("game", assigned, "manager", "stage", data)]
    assign(root, project)
    assert not invoke(capsys, "org-edit", "list", "--session", "manager", expected=1)["ok"]
    monkeypatch.chdir(root)
    assert not invoke(capsys, "admit", "--session", "other", "--task", "edit studio roles",
                      "--workflow", manager_session.WORKFLOW_ID, "--repo", str(project), expected=1)["ok"]
    assert len(calls) == 1


def test_manager_refuses_managed_sessions_and_overrides_but_tolerates_shared_edits(studio, capsys):
    root, project, _ = studio
    data = root / "orgs/game/data"
    with sqlite3.connect(data / session_hook.STORE_FILENAME) as database:
        database.execute("CREATE TABLE runs (run_id TEXT)")
        database.execute("CREATE TABLE assignments (snapshot TEXT)")
        database.execute("INSERT INTO assignments VALUES (?)", (json.dumps({"session_id": "worker"}),))

    def explicit(session, *options, expected=1):
        return invoke(capsys, "admit", "--session", session, "--task", "Edit studio roles",
                      "--workflow", manager_session.WORKFLOW_ID, *options, expected=expected)

    assert "REFUSE_MANAGED" in explicit("worker")["error"]
    for options in (("--repo", str(project)), ("--org", "game"), ("--assigned-paths", "docs"),
                    ("--workflow-run-id", "other")):
        assert not explicit("manager", *options)["ok"]
    explicit("manager", expected=0)
    assert not invoke(capsys, "record", "--session", "manager", "--actions", "read_file",
                      "--no-git-check", expected=1)["ok"]
    (project / "game.txt").write_text("project change", encoding="utf-8")
    assert invoke(capsys, "org-edit", "list", "--session", "manager")["ok"]
    row = invoke(capsys, "record", "--session", "manager", "--actions", "read_file", "--outcome", "passed")
    assert row["passed"] and not row["git_check"]["violations"]
    assert "Working files changed" in row["git_check"]["reasons"]


def test_mandatory_policy_tampering_refuses_manager(studio, capsys):
    root, _, _ = studio
    knowledge = root / "orgs/game/knowledge"
    policy = next(knowledge.rglob("policy-secrets.md"))
    policy.write_text(policy.read_text(encoding="utf-8") + "\nModified policy\n", encoding="utf-8")
    refusal = invoke(capsys, "admit", "--session", "manager", "--task", "Edit studio roles",
                     "--workflow", manager_session.WORKFLOW_ID, expected=1)
    assert "REFUSE_POLICY" in refusal["error"]


def test_project_chat_previews_stages_and_checks_an_actual_proposal(studio, capsys, monkeypatch):
    import os

    mkdir = os.mkdir

    def limited_mkdir(path, mode=0o777, **kwargs):
        if os.name == "nt" and mode == 0o700 and Path(path).name.startswith(".create-"):
            raise PermissionError("Sandbox cannot open a private staging directory")
        return mkdir(path, mode, **kwargs)

    monkeypatch.setattr(os, "mkdir", limited_mkdir)
    root, _, _ = studio
    invoke(capsys, "admit", "--session", "manager", "--task", "Create a playtest policy for our studio",
           "--auto-role")
    catalog = invoke(capsys, "org-edit", "list", "--session", "manager")
    assert any(entry["target_id"] == "role-producer" for entry in catalog["documents"])
    current = invoke(capsys, "org-edit", "get", "--session", "manager", "--request-json",
                     json.dumps({"kind": "role", "target_id": "role-producer"}))
    assert "id: role-producer" in current["markdown"]
    payload = json.dumps({
        "kind": "policy", "target_id": "policy-playtest-notes",
        "artifact_markdown": (
            "---\nid: policy-playtest-notes\ntype: policy\nsource: synthetic\nowner: test\n"
            "title: Playtest notes\ndescription: Capture a playtest observation.\ntags: [playtest]\n"
            "confidence: 0.9\neffective_from: 2026-01-01\n---\n\nRecord one observation per playtest.\n"
        ),
        "attach_roles": ["role-producer"],
    })
    preview = invoke(capsys, "org-edit", "preview", "--session", "manager", "--request-json", payload)
    assert preview["diffs"]
    staged = invoke(capsys, "org-edit", "stage", "--session", "manager", "--request-json", payload)
    proposal = staged["proposal"]
    assert proposal["status"] == "staged" and proposal["owner_review_required"]
    draft = root / "orgs/game/knowledge/proposals" / proposal["id"]
    meta = json.loads((draft / "proposal.json").read_text(encoding="utf-8"))
    assert meta["attach_roles"] == ["role-producer"]
    status = invoke(capsys, "org-edit", "status", "--session", "manager", "--request-json",
                    json.dumps({"id": proposal["id"]}))
    assert status["proposal"] == proposal
    assert not list((root / "orgs/game/knowledge").rglob("policy-playtest-notes.md"))
    assert "policy-playtest-notes" not in current["markdown"]
    still_current = invoke(capsys, "org-edit", "get", "--session", "manager", "--request-json",
                           json.dumps({"kind": "role", "target_id": "role-producer"}))
    assert still_current["markdown"] == current["markdown"]


def test_dashboard_exports_manager_and_catalogs_additional_workflows(studio, capsys, tmp_path):
    root, _, _ = studio
    org = resolve_org(root, "game")
    (org.knowledge_dir / "workflows/playtest-checklist.md").write_text(
        "---\nid: playtest-checklist\ntype: workflow\nsource: synthetic\nowner: test\n"
        "confidence: 0.9\neffective_from: 2026-01-01\nsteps: [role-qa-tester]\n---\n\nCheck the build.\n",
        encoding="utf-8",
    )
    invoke(capsys, "admit", "--session", "manager", "--task", "Edit studio roles",
           "--workflow", manager_session.WORKFLOW_ID)
    with pytest.raises(ValueError, match="seven game-delivery steps"):
        session_hook.load_workflow_config(org.knowledge_dir, "playtest-checklist")
    output = tmp_path / "out"
    export_ui(output, org=org)
    workflow = json.loads((output / "workflow.json").read_text(encoding="utf-8"))
    assert workflow.get("ok", True), workflow
    assert workflow["default_workflow"] == "game-delivery"
    assert {row["id"]: row["steps"] for row in workflow["workflows"]} == {
        "game-delivery": session_hook.STUDIO_STEPS, "playtest-checklist": ["role-qa-tester"],
    }
    assert workflow["sessions"][0]["workflow_id"] == manager_session.WORKFLOW_ID


def test_owner_approved_workflow_runs_only_for_the_mapped_studio_team(studio, capsys, monkeypatch):
    root, project, assigned = studio
    org = resolve_org(root, "game")
    workflow_id = "playtest-checklist"
    invoke(capsys, "admit", "--session", "manager", "--task", "Create a playtest workflow for our studio",
           "--auto-role")
    payload = json.dumps({
        "kind": "workflow", "target_id": workflow_id,
        "artifact_markdown": (
            "---\nid: playtest-checklist\ntype: workflow\nsource: studio\nowner: team\n"
            "confidence: 0.9\neffective_from: 2026-01-01\n"
            "steps: [role-producer, role-qa-tester, role-ui-effects-artist]\n"
            "rework_roles: [role-ui-effects-artist]\nrework_target: role-qa-tester\n---\n\nCheck the build.\n"
        ),
    })
    preview = invoke(capsys, "org-edit", "preview", "--session", "manager", "--request-json", payload)
    assert preview["diffs"]
    staged = invoke(capsys, "org-edit", "stage", "--session", "manager", "--request-json", payload)
    proposal = staged["proposal"]
    assert proposal["team_id"] == "game-dev-studio" and proposal["owner_review_required"]

    def admit(session, *options, expected=0):
        return invoke(capsys, "admit", "--session", session, "--task", "Check the playtest build",
                      "--workflow", workflow_id, *options, expected=expected)

    assert "unavailable for the directory team" in admit("draft", expected=1)["error"]
    detail = authoring.get_proposal(org.knowledge_dir, proposal["id"], org=org, include_preview=True)
    assert approve_manager_proposal(org, {"id": proposal["id"], "revision": detail["manager_review_revision"]})["ok"]
    profiles = {(row["workflow_id"], row["role_id"]) for row in panel(org)["profiles"]}
    assert {("game-delivery", "role-producer"), (workflow_id, "role-ui-effects-artist")} <= profiles

    monkeypatch.chdir(project)
    assert "assigned to the directory team" in admit("unmapped", "--org", "game", expected=1)["error"]
    monkeypatch.chdir(assigned)
    suggestion = invoke(capsys, "suggest-role", "--task", "role-qa-tester", "--workflow", workflow_id)
    assert suggestion["suggested_role"] == "role-qa-tester"
    auto = admit("auto-playtest", "--auto-role", "--provider", "codex")
    assert auto["workflow_id"] == workflow_id and (workflow_id, auto["role_id"]) in profiles
    result = admit("playtest")
    assert (result["org_id"], result["team_id"], result["workflow_id"], result["role_id"]) == (
        "game", "game-dev-studio", workflow_id, "role-producer",
    )
    assert {"policy-secrets", "policy-destructive-ops"} <= set(result["required_ids"])
    assert "requires an explicit passing" in invoke(
        capsys, "handoff", "--session", "playtest", "--text", "Check the build", expected=1,
    )["error"]
    assert invoke(capsys, "watchdog", "--session", "playtest")["ok"]

    def record():
        row = invoke(capsys, "record", "--session", "playtest", "--actions", "read_file", "--outcome", "passed")
        assert row["passed"] and row["git_check"]["active"]

    def handoff():
        return invoke(capsys, "handoff", "--session", "playtest", "--text", "Check the build")

    record()
    assert handoff()["role_id"] == "role-qa-tester"
    assert "only allowed" in invoke(capsys, "rework", "--session", "playtest", "--reason", "Retry", expected=1)["error"]
    record()
    assert handoff()["role_id"] == "role-ui-effects-artist"
    denied = invoke(capsys, "rework", "--session", "playtest", "--reason", "Override",
                    "--target-role", "role-producer", expected=1)
    assert "configured earlier step" in denied["error"]
    rework = invoke(capsys, "rework", "--session", "playtest", "--reason", "Recheck the candidate")
    assert rework["role_id"] == "role-qa-tester"
    record()
    assert handoff()["role_id"] == "role-ui-effects-artist"
    record()
    assert handoff()["completed"]
    completion = invoke(capsys, "completion-hook", "--session", "playtest")
    assert completion["workflow_id"] == workflow_id
    assert completion["completion_hook"]["status"] == "skipped"

    path = org.knowledge_dir / "workflows" / f"{workflow_id}.md"
    artifact = path.read_text(encoding="utf-8")
    path.rename(path.with_name("original-playtest-checklist.md"))
    path.write_text(artifact.replace("id: playtest-checklist", "id: different-workflow", 1), encoding="utf-8")
    assert "does not match the assigned workflow" in admit("mismatched", expected=1)["error"]
