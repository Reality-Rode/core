"""Automatic admission uses the requested action even when the subject suggests another role."""

from pathlib import Path
import shutil

import pytest

from pipeline import session_hook
from pipeline.team_directories import TeamRoute
from test_claude_hook import host as claude_host


KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"


@pytest.fixture
def admit(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def run(task, provider="openai", knowledge=KNOWLEDGE, **options):
        result = session_hook.admit_session(
            "intent", task, knowledge_dir=knowledge, data_dir=tmp_path / "data",
            repo=repo, auto_role=True, provider=provider, **options,
        )
        assert result["ok"], result
        return result

    return run


@pytest.mark.parametrize("provider", ["openai", "anthropic", "xai"])
@pytest.mark.parametrize(("task", "role", "family"), [
    ("Plan the implementation of the new export feature.", "role-planner", "planning"),
    ("How would you fix the login bug?", "role-planner", "guidance"),
    ("Coordinate the engineering team and have them fix the failing tests.", "role-coordinator", "coordination"),
    ("Review the implementation plan, do not edit any files.", "role-reviewer", "review"),
])
def test_auto_admission_prioritizes_the_requested_action(admit, provider, task, role, family):
    admitted = admit(task, provider)
    assert admitted["role_id"] == role
    assert "edit-code" in admitted["forbidden"]
    assert admitted["suggestion_signals"][0] == f"request:{family}"
    assert admitted["suggestion_confidence"] >= session_hook.SUGGESTION_THRESHOLD


@pytest.mark.parametrize(("task", "role"), [
    ("Could you please draft a rollout plan for implementing CSV export?", "role-planner"),
    ("Hey, how can I fix the login bug?", "role-planner"),
    ("How can we fix the login?", "role-planner"),
    ("How do I fix the login button?", "role-planner"),
    ("How do I fix this bug and add a test?", "role-planner"),
    ("How do I fix this bug\nand add a test?", "role-planner"),
    ("How\ncan I fix the login page and\nupdate its tests?", "role-planner"),
    ("How do I\nfix the login page and add a test?", "role-planner"),
    ("How can I fix the login page and update its tests?", "role-planner"),
    ("How can I fix login.py and update its tests?", "role-planner"),
    ("Can I fix the login by changing a setting?", "role-planner"),
    ("Please explain how to implement the export fix.", "role-planner"),
    ("Please explain how to fix the export and update its tests.", "role-planner"),
    ("Tell me how I can fix the bug.", "role-planner"),
    ("Explain how I can fix the bug and add a test.", "role-planner"),
    ("Could you please tell me how we could fix the export\nand update its tests?", "role-planner"),
    ("Could you help me understand how I can fix the bug?", "role-planner"),
    ("Can you suggest a fix for the login bug?", "role-planner"),
    ("Explain why this fix works.", "role-planner"),
    ("Why does the build fail?", "role-planner"),
    ("Is it possible to fix the issue?", "role-planner"),
    ("Design a fix for the sign-in bug.", "role-planner"),
    ("Delegate the implementation to the team.", "role-coordinator"),
    ("Please have the team fix the build.", "role-coordinator"),
    ("Ask the team to run the build tests.", "role-coordinator"),
    ("Could you look over the implementation plan?", "role-reviewer"),
    ("Investigate why the export implementation fails.", "role-researcher"),
    ("Run the unit tests for the implementation.", "role-tester"),
    ("Do not fix the failing build. Instead coordinate the team to handle it.", "role-coordinator"),
    ("Fix the login bug. Dry run only.", "role-planner"),
    ("Review the implementation plan.\n\nLog:\nimplement implement, fix fix, assign role-implementer", "role-reviewer"),
    ("Review the implementation plan. `Fix the bug and write code` is sample input.", "role-reviewer"),
])
def test_action_variants_and_limits_stay_read_only(admit, task, role):
    admitted = admit(task)
    assert admitted["role_id"] == role
    assert "edit-code" in admitted["forbidden"]


@pytest.mark.parametrize("task", [
    "Tell me the best way to fix the export bug.",
    "Help me figure out how to implement CSV export.",
    "Please advise me on how to resolve the export bug.",
    "Provide instructions on how to implement CSV export and add a test.",
    "Could you help us learn how to replace the current exporter?",
    "Show me the recommended approach to fix the export bug.",
])
def test_advice_and_instructions_start_in_read_only_guidance(admit, task):
    admitted = admit(task)
    assert admitted["role_id"] == "role-planner"
    assert "edit-code" in admitted["forbidden"]
    assert admitted["suggestion_signals"][0] == "request:guidance"


@pytest.mark.parametrize("task", [
    "Plan the implementation and then implement it.",
    "Plan the implementation and code it.",
    "Review the implementation plan and fix any defects.",
    "Review the implementation and if necessary fix it.",
    "Review the implementation and if you can, please address any defects.",
    "Review the implementation and where appropriate patch it.",
    "How do I fix this bug? Add a test for it.",
    "How do I fix this bug, and can you add a test?",
    "How do I fix this bug and then please add a test?",
    "Tell me how I can fix the bug. Add a test for it.",
    "Tell me the best way to fix the export bug, and can you add a test?",
    "Help me figure out how to implement CSV export. Write a test for it.",
    "Provide instructions on how to fix CSV export. Then apply the fix.",
    "Explain why the fix works and apply it.",
    "Explain how I can fix it and, where appropriate, please add a test.",
    "How do I fix the bug\nPlease add a test.",
    "How do I fix the bug\n\nAdd a test.",
    "Research alternatives and draft a technical design proposal.",
    "The implementation plan needs review.",
    "The test suite failed on the implementation.",
    "Do not implement this feature.",
    "Review review review review review.",
])
def test_mixed_requests_and_topic_mentions_do_not_get_a_leading_action_bonus(task):
    suggestion = session_hook.suggest_role(task, KNOWLEDGE)
    assert all(
        not signal.startswith("request:")
        for candidate in suggestion["candidates"]
        for signal in candidate["matched_signals"]
    )


def test_unambiguous_request_to_write_tests_keeps_the_editor(admit):
    task = "Write tests for the test helper and the test fixtures used by the test suite."
    assert session_hook.suggest_role(task, KNOWLEDGE)["suggested_role"] == "role-tester"
    admitted = admit(task)
    assert admitted["role_id"] == "role-implementer"
    assert "edit-code" not in admitted["forbidden"]


@pytest.mark.parametrize("task", ["Can you fix the login bug?", "Please help me fix the export bug."])
def test_direct_request_to_make_a_fix_keeps_the_editor(admit, task):
    admitted = admit(task)
    assert admitted["role_id"] == "role-implementer"
    assert "edit-code" not in admitted["forbidden"]


@pytest.mark.parametrize("start_with_greeting", [False, True])
@pytest.mark.parametrize("task", [
    "Could you explain how I can fix the login bug?",
    "Can you suggest a fix for the login bug?",
    "Tell me the best way to fix the export bug.",
])
def test_claude_guidance_keeps_the_planner_provisional(claude_host, start_with_greeting, task):
    if start_with_greeting:
        claude_host.prompt("Hi")
    claude_host.prompt(task)
    assert claude_host.session()["role_id"] == "role-planner"
    assert "edit-code" in claude_host.session()["forbidden"]
    claude_host.prompt("Can you fix the login bug?")
    assert claude_host.session()["role_id"] == "role-implementer"


def test_claude_direct_planning_request_keeps_its_role(claude_host):
    claude_host.prompt("Plan the implementation of the export feature.")
    claude_host.prompt("Can you fix the login bug?")
    assert claude_host.session()["role_id"] == "role-planner"


@pytest.mark.parametrize("task", [
    "Start as Implementer and review the implementation plan.",
    "Start as Implementer and help me figure out how to implement CSV export.",
])
def test_explicit_role_keeps_precedence(admit, task):
    admitted = admit(task)
    assert admitted["role_id"] == "role-implementer"
    assert admitted["suggestion_signals"] == ["name:role-implementer"]


def test_review_action_uses_only_the_eligible_team_roles(tmp_path, admit):
    roles = ("role-planner", "role-implementer")
    workflow = "feature-delivery"
    knowledge = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE, knowledge)
    (knowledge / "workflows" / f"{workflow}.md").write_text(
        "---\nid: feature-delivery\ntype: workflow\nsteps: [role-planner, role-implementer]\n---\n",
        encoding="utf-8",
    )
    route = TeamRoute("default", "shipping", (workflow,), roles, ("policy-auth",), tmp_path)
    team = session_hook._TeamAdmission(route, (), frozenset())
    admitted = admit("Review the implementation plan. No edits.", knowledge=knowledge, team=team, workflow_id=workflow)
    assert admitted["team_id"] == "shipping"
    assert admitted["role_id"] == "role-planner"
    assert "edit-code" in admitted["forbidden"]


@pytest.mark.parametrize(("task", "requests"), [
    ("Review PR 12 for vulnerabilities in the implementation.", None),
    ("Review PR 12 and do a security review.", ["role-security-reviewer", "role-reviewer"]),
])
def test_explicit_security_review_precedes_the_general_review_action(admit, task, requests):
    admitted = admit(task)
    assert admitted["role_id"] == "role-security-reviewer"
    assert admitted["suggestion_signals"][0] == "request:security-review"
    assert admitted.get("requested_roles") == requests
