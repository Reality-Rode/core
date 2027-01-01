"""A better role that the selected workflow leaves out is chosen as a ticket, or only named."""
import shutil
import time

import pytest
import yaml

from pipeline import session_hook
from test_team_admission import ROOT, _assign, _document, artist_project, harness  # noqa: F401

ARTIST = "role-environment"
TASK = "Fix the terrain and scenery for the harbour"  # A fix can mean code, so the workflow keeps it.
ART = "Create the terrain and scenery for the harbour"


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


@pytest.mark.parametrize("task", [
    ART, "Please create the harbour terrain", "Can you model the harbour terrain?", "Build the harbour terrain",
    "Now create the harbour terrain", "Let's create the harbour terrain", "We need to create the harbour terrain",
    "- Create the harbour terrain",
])
def test_ways_to_ask_for_art(studio, task):
    cli, _, _ = studio
    assert cli("suggest-role", "--task", task)["suggested_role"] == ARTIST


def test_addressing_the_only_artist_title_overrides_terrain_keywords(studio):
    cli, _, _ = studio
    reply = cli("suggest-role", "--task", "Artist: build the harbour terrain")
    assert reply["named_role"] and reply["suggested_role"] == "role-ui-effects-artist"


def test_a_request_to_make_art_starts_as_the_specialist(studio):
    cli, _, _ = studio
    assert cli("suggest-role", "--task", ART)["suggested_role"] == ARTIST
    ticket = cli("admit", "--session", "a", "--task", ART, "--auto-role", "--assigned-paths", "Art/World/")
    assert (ticket["role_id"], ticket["studio_mode"], ticket["assigned_paths"]) == (ARTIST, "ticket", ["Art/World/"])
    # Without paths, the ticket may not edit anything.
    ticket = cli("admit", "--session", "b", "--task", ART, "--auto-role")
    assert ticket["role_id"] == ARTIST and ticket["assigned_paths"] == [] and "read-only" in ticket["pack_text"]


@pytest.mark.parametrize("options", [[], ["--auto-role", "--assigned-paths", "src/"]])
def test_a_session_that_cannot_be_the_ticket_starts_as_before(studio, options):
    cli, _, _ = studio
    reply = cli("admit", "--session", "a", "--task", ART, *options)
    assert reply["role_id"] in session_hook.STUDIO_STEPS and reply["outside_role"]["role_id"] == ARTIST


def test_a_session_in_progress_keeps_its_role(studio):
    cli, _, _ = studio
    first = cli("admit", "--session", "a", "--task", "Fix the jump timing bug", "--auto-role")
    again = cli("admit", "--session", "a", "--task", ART, "--auto-role")
    assert again["role_id"] == first["role_id"] and again["suggested_role"] in session_hook.STUDIO_STEPS


@pytest.mark.parametrize("task", [
    "Review the terrain and scenery for the harbour", "Test the terrain and scenery for the harbour",
    "Write code for the terrain and scenery for the harbour", "Create the harbour terrain generation service",
    "Is the scenery too dark?",
    "What is the harbour terrain scenery?", "Playtest the harbour terrain scenery", "Check the harbour terrain scenery for bugs",
    "Create the harbour terrain and scenery and test it", "Create a C# class that spawns the harbour terrain scenery",
    "Script the harbour terrain scenery", "Resolve the crash in the harbour terrain scenery", "Plan the harbour terrain scenery",
    "Do not edit anything, explain the harbour terrain scenery", "Create the harbour terrain scenery, but as a dry run",
    "Build a harbour terrain loader", "Explain the harbour terrain, model and lighting", "Make a report about the harbour terrain",
])
def test_other_work_on_the_same_subject_keeps_a_workflow_role(studio, task):
    cli, org, _ = studio
    _document(org / "knowledge", ARTIST, "role", required_ids=["policy-assigned-paths"], tags=["terrain", "scenery"],
              routing_keywords=["harbour"], routing_exclusions=["terrain generation"])
    assert cli("suggest-role", "--task", task)["suggested_role"] in session_hook.STUDIO_STEPS


def test_work_for_two_specialists_starts_with_the_producer(studio):
    cli, org, _ = studio
    _document(org / "knowledge", "role-character", "role", required_ids=["policy-assigned-paths"], tags=["cavalry", "rider"],
              routing_keywords=["horse"])
    reply = cli("admit", "--session", "a", "--task", f"{ART} and add a cavalry rider with a horse", "--auto-role")
    assert reply["role_id"] == "role-producer"
    # A session with assigned paths can't plan for others, so it starts as before.
    task = ("--task", f"{ART} and add a cavalry rider with a horse", "--auto-role", "--assigned-paths", "src/")
    assert cli("admit", "--session", "b", *task)["role_id"] == "role-gameplay-engineer"


def test_the_dashboard_checks_route_as_sessions_do(studio, tmp_path):
    from pipeline.export_ui import _project_team
    from pipeline.injection_benchmark import run_benchmark
    from pipeline.org_context import resolve_org

    _, org, _ = studio
    paths = resolve_org(org.parent.parent, org.name)
    suite = tmp_path / "suite"
    (suite / "cases").mkdir(parents=True)
    (suite / "cases" / "routing.yaml").write_text(yaml.safe_dump({"cases": [
        {"id": "art", "kind": "routing", "tier": 1, "split": "dev", "tags": [], "task": ART, "acceptable_roles": [ARTIST]},
    ]}), encoding="utf-8")
    team = _project_team(paths)
    assert team.route.team_id == "art"
    options = {"knowledge_dir": paths.knowledge_dir, "active_roles": paths.manifest.active_roles}
    assert run_benchmark(suite, **options, team=team)["cases"][0]["passed"]
    assert not run_benchmark(suite, **options)["cases"][0]["passed"]


def test_a_long_task_is_quick():
    started = time.monotonic()
    assert not session_hook._asks_to_make("x" + "\n" * 50_000 + "y" + " " * 50_000 + "z")
    assert not session_hook._asks_for_specialist_review("x" + "\n" * 50_000 + "y" + " " * 50_000 + "z")
    assert time.monotonic() - started < 5


CRITIC = "role-scenery-reviewer"


@pytest.fixture
def critic(studio):
    """Offer a specialist reviewer next to the artist, whose words match the same work."""
    cli, org, _ = studio
    _document(org / "knowledge", CRITIC, "role", required_ids=["policy-assigned-paths"], allowed_tags=["scenery-review"],
              routing_keywords=["harbour", "lighthouse"], routing_exclusions=["terrain generation"])
    config = yaml.safe_load((org / "org.yaml").read_text(encoding="utf-8"))
    config["active_roles"].append(CRITIC)
    config["teams"][0]["role_ids"].append(CRITIC)
    _org(org, **config)
    _offer(org, {CRITIC: ["Proof/World/"]})
    return cli, org


def _offer(org, extra):
    path = next((org / "knowledge").rglob("game-delivery.md"))
    _, head, body = path.read_text(encoding="utf-8").split("---", 2)
    fields = yaml.safe_load(head)
    fields["ticket_roles"] |= extra
    path.write_text(f"---\n{yaml.safe_dump(fields)}---{body}", encoding="utf-8")


@pytest.mark.parametrize("task", [
    "Review the harbour terrain and scenery", "Please review the lighthouse against the approved references",
    "Can you review the harbour lighting?", "Independent second review of the harbour, draft 2", "Art review: the lighthouse",
    "Review the lighthouse. Do not edit anything.", "Independently review the lighthouse", "Re-review the lighthouse",
])
def test_a_review_starts_as_the_specialist_reviewer(critic, task):
    cli, _ = critic
    assert cli("suggest-role", "--task", task)["suggested_role"] == CRITIC
    ticket = cli("admit", "--session", "a", "--task", task, "--auto-role")
    assert (ticket["role_id"], ticket["studio_mode"], ticket["assigned_paths"]) == (CRITIC, "ticket", [])


@pytest.mark.parametrize("task", [
    "Review the diff", "Review the code changes", "Review the code that loads the harbour", "Review the harbour pull request",
    "Review the diff of the lighthouse", "Security review of the lighthouse", "Review the lighthouse for vulnerabilities",
    "Review the terrain generation in the harbour", "Review the inventory", "Review Lighthouse.cs", "Review the C# in the lighthouse",
    "Review the lighthouse shader", "Review the lighthouse collision", "Review my changes to the lighthouse",
    "Review the lighthouse controller", "Review the lighthouse loader",
])
def test_other_reviews_stay_with_the_workflow(critic, task):
    cli, _ = critic
    assert cli("suggest-role", "--task", task)["suggested_role"] in ("role-reviewer", "role-security-reviewer")


@pytest.mark.parametrize("task", [
    "Address the review of the harbour", "What did the review of the harbour find?", "Create the harbour terrain and review it",
    "Test the harbour", "Review the plan for the harbour", "The review of the harbour is finished. Close the ticket",
    "The review of the harbour found three problems, address them", "Another review of the harbour is not needed",
    "Update the terrain. Review the harbour afterwards.", "Review the harbour and update it", "Review the harbour and delete old files",
    "Review of the harbour was done",
])
def test_a_task_that_only_mentions_a_review_is_no_review(critic, task):
    cli, _ = critic
    assert cli("suggest-role", "--task", task)["suggested_role"] in session_hook.STUDIO_STEPS


def test_making_work_still_starts_as_the_artist(critic):
    cli, org = critic
    _document(org / "knowledge", CRITIC, "role", required_ids=["policy-assigned-paths"], allowed_tags=["scenery-review"],
              routing_keywords=["lighthouse"])
    assert cli("suggest-role", "--task", ART)["suggested_role"] == ARTIST


def test_a_review_that_cannot_be_the_ticket_starts_as_before(critic):
    cli, _ = critic
    task = ("--task", "Review the lighthouse", "--auto-role")
    assert cli("admit", "--session", "a", *task, "--assigned-paths", "src/")["role_id"] == "role-reviewer"
    ticket = cli("admit", "--session", "b", *task, "--assigned-paths", "Proof/World/")
    assert (ticket["role_id"], ticket["assigned_paths"]) == (CRITIC, ["Proof/World/"])


def test_a_role_that_cannot_record_a_review_is_not_chosen(critic):
    cli, org = critic
    _document(org / "knowledge", ARTIST, "role", required_ids=["policy-assigned-paths"], tags=["review"], routing_keywords=["mountain"])
    assert cli("suggest-role", "--task", "Review the mountain")["suggested_role"] == "role-reviewer"
