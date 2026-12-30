"""Directory-routed Studio permissions, using real Git and an isolated operator registry."""

import shutil

import pytest
import yaml

from pipeline import session_hook
from test_studio_handoff import git_project
from test_team_admission import ROOT, _assign, harness


READERS = ["role-producer", "role-game-designer", "role-qa-tester", "role-reviewer", "role-security-reviewer"]


@pytest.fixture
def routed_studio(harness, tmp_path, monkeypatch):
    root, cli = harness
    project = git_project(tmp_path / "project")
    org = root / "orgs" / "example"
    knowledge = org / "knowledge"
    shutil.copytree(ROOT / "templates" / "game-dev-studio" / "knowledge", knowledge)
    (org / "org.yaml").write_text(yaml.safe_dump({
        "id": "example", "name": "Example",
        "template": {"id": "game-dev-studio", "version": "1.0.0", "git_sha": "a" * 40},
        "default_workflow": "game-delivery", "active_roles": session_hook.STUDIO_STEPS,
        "target_repo": {"path": str(project), "default_branch": "main"},
        "teams": [{"id": "crew", "name": "Crew", "role_ids": session_hook.STUDIO_STEPS,
                   "workflow_ids": ["game-delivery"]}],
    }), encoding="utf-8")
    workflow = knowledge / "workflows" / "game-delivery.md"
    original = workflow.read_text(encoding="utf-8")

    def enroll(roles, team="crew"):
        mapping = yaml.safe_dump({"docs_editors": {team: roles}})
        workflow.write_text(original.replace("---\n", "---\n" + mapping, 1), encoding="utf-8")

    enroll(READERS)
    _assign(root, "example", "crew", project)
    monkeypatch.chdir(project)
    (project / "docs").mkdir()
    return cli, project, enroll


def record(cli):
    return cli("record", "--session", "brief", "--actions", "edit_file", "--shell-ran", "--outcome", "passed")


@pytest.mark.parametrize("role", READERS)
def test_ordinary_docs_are_allowed_but_code_is_still_forbidden(routed_studio, role):
    cli, project, _ = routed_studio
    admitted = cli("admit", "--session", "brief", "--task", f"Assign {role} to document the brief", "--auto-role")
    assert admitted["role_id"] == role and admitted["studio_mode"] == "ticket"
    assert admitted["docs_only"] and admitted["assigned_paths"] == ["docs/"]
    assert "edit-code" in admitted["forbidden"] and "Documentation assignment" in admitted["pack_text"]
    (project / "docs" / "brief.md").write_text("Proposed rules\n", encoding="utf-8")
    assert record(cli)["passed"]
    (project / "code.py").write_text("pass\n", encoding="utf-8")
    result = record(cli)
    assert not result["passed"] and "edit-code" in result["git_check"]["violations"]


def test_handoff_recomputes_permissions_and_respects_a_narrower_assignment(routed_studio):
    cli, project, _ = routed_studio
    cli("admit", "--session", "brief", "--task", "Prepare a brief")
    assert record(cli)["passed"]
    designer = cli("handoff", "--session", "brief", "--text", "Write design",
                   "--assigned-paths", "docs/design.md")
    assert designer["docs_only"] and designer["assigned_paths"] == ["docs/design.md"]
    (project / "docs" / "design.md").write_text("Timing\n", encoding="utf-8")
    assert record(cli)["passed"]
    other = project / "docs" / "other.md"
    other.write_text("Not assigned\n", encoding="utf-8")
    blocked = cli("handoff", "--session", "brief", "--text", "Proceed", ok=False)
    assert "edit-code" in blocked["git_check"]["violations"]
    other.unlink()
    assert record(cli)["passed"]
    engineer = cli("handoff", "--session", "brief", "--text", "Proceed")
    assert engineer["role_id"] == "role-gameplay-engineer"
    assert "docs_only" not in engineer and not engineer.get("assigned_paths")
    assert "Documentation assignment" not in engineer["pack_text"]


def test_wrong_team_and_mid_step_addition_cannot_authorize_existing_edits(routed_studio):
    cli, project, enroll = routed_studio
    enroll(READERS, "other")
    args = ("admit", "--session", "brief", "--task", "Prepare a brief")
    assert "docs_only" not in cli(*args)
    (project / "docs" / "brief.md").write_text("Unapproved\n", encoding="utf-8")
    enroll(READERS)
    assert "docs_only" not in cli(*args)
    assert not record(cli)["passed"]


def test_revocation_is_effective_before_handoff(routed_studio):
    cli, _, enroll = routed_studio
    assert cli("admit", "--session", "brief", "--task", "Prepare a brief")["docs_only"]
    assert record(cli)["passed"]
    enroll([])
    assert "permission" in cli("handoff", "--session", "brief", "--text", "Continue", ok=False)["error"]


def test_explicit_empty_assignment_stays_read_only(routed_studio):
    cli, project, _ = routed_studio
    result = cli("admit", "--session", "brief", "--task", "Prepare a brief", "--assigned-paths", "")
    assert "docs_only" not in result
    (project / "docs" / "brief.md").write_text("Unauthorized\n", encoding="utf-8")
    assert not record(cli)["passed"]


@pytest.mark.parametrize("claim", ["docs/**", "docs/AGENTS.md", "docs/roles/", "docs/src.js", "docs/ok.md,docs/a.py"])
def test_protected_or_malformed_assignment_cannot_advertise_edit_access(routed_studio, claim):
    cli, _, _ = routed_studio
    out = cli("admit", "--session", "brief", "--task", "Prepare a brief", "--assigned-paths", claim)
    assert "docs_only" not in out and "Documentation assignment" not in out["pack_text"]


def test_new_directory_document_claim_can_be_narrowed(routed_studio):
    cli, project, _ = routed_studio
    out = cli("admit", "--session", "brief", "--task", "Prepare a brief",
              "--assigned-paths", "docs/design/")
    assert out["docs_only"]
    (project / "docs" / "design").mkdir()
    (project / "docs" / "design" / "interactions.txt").write_text("A brief", encoding="utf-8")
    assert record(cli)["passed"]
    (project / "docs" / "other.md").write_text("Other", encoding="utf-8")
    assert not record(cli)["passed"]


@pytest.mark.parametrize("exists", [True, False])
def test_a_documentation_folder_needs_no_final_slash(routed_studio, exists):
    cli, project, _ = routed_studio
    folder = project / "docs" / "design"
    if exists:
        folder.mkdir()
    out = cli("admit", "--session", "brief", "--task", "Prepare a brief", "--assigned-paths", "docs/design")
    assert out["docs_only"] and out["assigned_paths"] == ["docs/design"]
    folder.mkdir(exist_ok=True)
    (folder / "rules.md").write_text("A brief", encoding="utf-8")
    assert record(cli)["passed"]
    (project / "docs" / "design2").mkdir()
    (project / "docs" / "design2" / "rules.md").write_text("Other", encoding="utf-8")
    assert not record(cli)["passed"]


@pytest.mark.parametrize("claim", ["docs/roles", "docs/.hidden", "docs/LICENSE", "docs/new.py", "src", "docs/../src"])
def test_a_claim_without_a_final_slash_keeps_the_documentation_limits(routed_studio, claim):
    cli, project, _ = routed_studio
    (project / "docs" / "LICENSE").write_text("Terms", encoding="utf-8")
    if ".." in claim:
        assert not cli("admit", "--session", "brief", "--task", "Prepare a brief", "--assigned-paths", claim, ok=False)["ok"]
        return
    out = cli("admit", "--session", "brief", "--task", "Prepare a brief", "--assigned-paths", claim)
    assert "docs_only" not in out and "This step is read-only" in out["pack_text"]


def test_an_existing_documentation_folder_may_have_a_dot_in_its_name(routed_studio):
    cli, project, _ = routed_studio
    (project / "docs" / "v1.2").mkdir()
    out = cli("admit", "--session", "brief", "--task", "Prepare a brief", "--assigned-paths", "docs/v1.2")
    assert out["docs_only"] and "read-only" not in out["pack_text"]
    (project / "docs" / "v1.2" / "rules.md").write_text("A brief", encoding="utf-8")
    assert record(cli)["passed"]


def test_an_assigned_document_does_not_cover_a_folder_with_its_name(routed_studio):
    cli, project, _ = routed_studio
    assert cli("admit", "--session", "brief", "--task", "Prepare a brief", "--assigned-paths", "docs/a.md")["docs_only"]
    (project / "docs" / "a.md").mkdir()
    (project / "docs" / "a.md" / "b.md").write_text("Other", encoding="utf-8")
    assert not record(cli)["passed"]
