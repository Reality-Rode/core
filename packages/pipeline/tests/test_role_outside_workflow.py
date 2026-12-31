"""A better role that the selected workflow leaves out is named, but never chosen."""
import shutil

import pytest
import yaml

from pipeline import session_hook
from test_team_admission import ROOT, _assign, _document, artist_project, harness  # noqa: F401

ARTIST = "role-environment"
TASK = "Model the terrain and scenery for the harbour"


def _org(org, **changes):
    path = org / "org.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config.update(changes)
    path.write_text(yaml.safe_dump(config), encoding="utf-8")


@pytest.fixture
def studio(artist_project):  # noqa: F811
    cli, org, project = artist_project
    _document(org / "knowledge", ARTIST, "role", required_ids=["policy-assigned-paths"], tags=["terrain", "scenery"],
              routing_keywords=["harbour"])
    return cli, org, project


def test_a_better_role_is_named_with_its_ticket(studio):
    cli, _, _ = studio
    reply = cli("admit", "--session", "a", "--task", TASK, "--auto-role")
    assert reply["role_id"] in session_hook.STUDIO_STEPS and reply["suggested_role"] in session_hook.STUDIO_STEPS
    assert reply["outside_role"] == {"role_id": ARTIST, "ticket_folders": ["Art/World/", "Proof/World/"], "workflows": []}
    assert ARTIST in reply["role_suggestion_note"] and "specialist ticket" in reply["role_suggestion_note"]
    assert not reply.get("assigned_paths")
    assert cli("suggest-role", "--task", TASK)["outside_role"]["role_id"] == ARTIST
    # The advice works.
    ticket = cli("admit", "--session", "b", "--task", f"Assign {ARTIST}. {TASK}", "--auto-role", "--assigned-paths", "Art/World/")
    assert ticket["role_id"] == ARTIST and ticket["assigned_paths"] == ["Art/World/"] and "outside_role" not in ticket


def test_the_note_changes_no_choice(studio):
    cli, org, _ = studio
    found = cli("suggest-role", "--task", TASK)
    _document(org / "knowledge", ARTIST, "role", required_ids=["policy-assigned-paths"])
    plain = cli("suggest-role", "--task", TASK)
    assert "outside_role" not in plain
    assert {key: found[key] for key in plain} == plain


@pytest.mark.parametrize("task", ["Fix the jump timing bug", "Review the pull request diff", "hello"])
def test_an_unrelated_task_names_no_other_role(studio, task):
    cli, _, _ = studio
    reply = cli("admit", "--session", "a", "--task", task, "--auto-role")
    assert "outside_role" not in reply and ARTIST not in reply.get("role_suggestion_note", "")


@pytest.mark.parametrize("restriction", ["excluded", "inactive", "unassigned"])
def test_a_role_that_the_team_may_not_use_is_never_named(studio, restriction):
    cli, org, _ = studio
    config = yaml.safe_load((org / "org.yaml").read_text(encoding="utf-8"))
    if restriction != "excluded":
        config["teams"][0]["role_ids"].remove(ARTIST)
    if restriction != "unassigned":
        config["active_roles"].remove(ARTIST)
        config["teams"][0]["role_ids"] = [role for role in config["teams"][0]["role_ids"] if role != ARTIST]
    if restriction == "excluded":
        config["excluded_ids"] = [ARTIST]
    _org(org, **config)
    assert ARTIST not in str(cli("admit", "--session", "a", "--task", TASK, "--auto-role"))


def test_a_role_without_a_ticket_or_workflow_says_so(studio):
    cli, org, _ = studio
    _document(org / "knowledge", "role-extra", "role", tags=["budget", "invoice"], routing_keywords=["ledger"])
    reply = cli("admit", "--session", "a", "--task", "Check the invoice budget ledger")
    assert reply["outside_role"] == {"role_id": "role-extra", "ticket_folders": [], "workflows": []}
    assert "ask the owner" in reply["role_suggestion_note"]


def test_another_workflow_of_the_team_is_named(harness, tmp_path, monkeypatch):  # noqa: F811
    root, cli = harness
    org, project = root / "orgs" / "shop", tmp_path / "shop"
    project.mkdir()
    knowledge = org / "knowledge"
    shutil.copytree(ROOT / "knowledge" / "roles", knowledge / "roles")
    for policy in (ROOT / "knowledge").glob("policy-*.md"):
        shutil.copyfile(policy, knowledge / policy.name)
    shutil.copytree(ROOT / "knowledge" / "notes", knowledge / "notes")
    _document(knowledge, "build", "workflow", steps=["role-planner", "role-implementer"])
    _document(knowledge, "audit", "workflow", steps=["role-planner", "role-security-reviewer"])
    roles = ["role-planner", "role-implementer", "role-security-reviewer"]
    (org / "org.yaml").write_text(yaml.safe_dump({
        "id": "shop", "name": "Shop", "default_workflow": "build", "active_roles": roles,
        "teams": [{"id": "web", "name": "Web", "role_ids": roles, "workflow_ids": ["build", "audit"]}],
    }), encoding="utf-8")
    _assign(root, "shop", "web", project)
    monkeypatch.chdir(project)
    reply = cli("admit", "--session", "a", "--task", "Security review PR 12", "--auto-role")
    assert reply["role_id"] in ("role-planner", "role-implementer")
    assert reply["outside_role"] == {"role_id": "role-security-reviewer", "ticket_folders": [], "workflows": ["audit"]}
    assert "--auto-role and --workflow audit" in reply["role_suggestion_note"]
    assert cli("admit", "--session", "b", "--task", "Security review PR 12", "--auto-role", "--workflow", "audit")["role_id"] == "role-security-reviewer"
