"""Chat introductions leave role selection to the first real request on each provider."""

import json

import pytest

from test_claude_hook import SESSION as CLAUDE, host as claude_host  # noqa: F401
from test_codex_hook import SESSION as CODEX, fire as codex_fire  # noqa: F401
from test_grok_hook import SESSION as GROK, fire as grok_fire  # noqa: F401
from test_opencode_hook import SESSION as OPENCODE, fire as opencode_fire  # noqa: F401


INTRODUCTION = (
    "I’m going to create this chat here so our team can route any requests that come in "
    "while they are preparing the next release."
)
COORDINATION = "You are taking over coordination of the Juniper engineering team."
HANDOFF = (
    "Juniper — Engineering Team Handoff\n\n"
    "Repository: example\nObjective: improve the integration\n\n"
)
HEADED_COORDINATION = HANDOFF + "Current release: 0.3.1\n\n⸻\n\n1. Instructions from the owner\n\n" + COORDINATION
SHORT_INTRODUCTION = "I created this chat for future work."
IMPLEMENTATION = "Create a new settings page."


@pytest.fixture(params=[
    pytest.param(("claude_host", CLAUDE), id="claude"),
    pytest.param(("codex_fire", CODEX), id="codex"),
    pytest.param(("grok_fire", GROK), id="grok"),
    pytest.param(("opencode_fire", OPENCODE), id="opencode"),
])
def prompt(request):
    fixture, session = request.param
    driver = request.getfixturevalue(fixture)
    fire = driver.fire if session == CLAUDE else driver

    def submit(text):
        fire("UserPromptSubmit", prompt=text)
        if session == GROK:
            fire("PostToolUse", tool_name="list_dir", tool_input={})
        path = driver.data / "role-sessions" / f"{session}.json"
        return json.loads(path.read_text(encoding="utf-8"))

    return submit


@pytest.mark.parametrize(("introduction", "task", "role"), [
    (INTRODUCTION, COORDINATION, "role-coordinator"),
    (INTRODUCTION, HANDOFF + COORDINATION, "role-coordinator"),
    (INTRODUCTION, HEADED_COORDINATION, "role-coordinator"),
    (INTRODUCTION, "## Web Platform Handoff\n\n---\nRepository: web\n\n"
     "You're taking over coordination for the web platform team.", "role-coordinator"),
    pytest.param("Hi, I'm setting up this conversation so our team can send you tasks later.",
                 IMPLEMENTATION, "role-implementer", id="recipient_before_work"),
    ("We're opening this thread for overflow work from our team.", "Review the login diff.", "role-reviewer"),
    ("I created this chat to route requests here later.", "Plan the next milestone.", "role-planner"),
])
def test_an_introduction_leaves_the_role_for_the_first_task(prompt, introduction, task, role):
    first = prompt(introduction)
    assert first["role_id"] == "role-planner" and "edit-code" in first["forbidden"]

    selected = prompt(task)
    assert selected["role_id"] == role
    assert ("edit-code" in selected["forbidden"]) == (role != "role-implementer")
    # A follow-up after the first task keeps that role, even if the first task chose the default planner.
    follow_up = "Review the login diff." if role == "role-implementer" else IMPLEMENTATION
    assert prompt(follow_up)["role_id"] == role


@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
def test_a_greeting_before_an_introduction_keeps_the_role_provisional(prompt, later):
    if later:
        prompt(INTRODUCTION)
    initial = prompt("Hello!\nI'm going to create this chat for future work.")
    assert initial["role_id"] == "role-planner" and "edit-code" in initial["forbidden"]
    assert prompt(IMPLEMENTATION)["role_id"] == "role-implementer"


@pytest.mark.parametrize("task", [
    "Create a new chat panel in the sidebar.",
    "I’m going to create this chat feature in app.py.",
    "Create a file for this chat.",
    INTRODUCTION + "\n\n" + IMPLEMENTATION,
    "I’m going to create this chat for future work, but please create a new settings page now.",
])
def test_a_creation_request_still_selects_implementation(prompt, task):
    assert prompt(task)["role_id"] == "role-implementer"


def test_a_mixed_prompt_can_select_the_task_after_an_intro(prompt):
    prompt(INTRODUCTION)
    assert prompt(INTRODUCTION + " " + IMPLEMENTATION)["role_id"] == "role-implementer"


@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
def test_an_ordinary_review_request_about_a_handoff_selects_the_reviewer(prompt, later):
    if later:
        prompt(INTRODUCTION)
    selected = prompt("Review the handoff\nFocus on the login changes.")
    assert selected["role_id"] == "role-reviewer" and "edit-code" in selected["forbidden"]


@pytest.mark.parametrize("separator", [".\n\n", " — "])
def test_a_review_after_the_introduction_selects_the_reviewer(prompt, separator):
    text = INTRODUCTION.removesuffix(".") + separator + "Review the login diff."
    assert prompt(text)["role_id"] == "role-reviewer"


def test_a_headed_handoff_with_restrictions_selects_a_read_only_coordinator(prompt):
    prompt(INTRODUCTION)
    handoff = HEADED_COORDINATION + "\n\nDo not install packages.\nRead-only.\n\n" + "Background details. " * 150
    selected = prompt(handoff)
    assert selected["role_id"] == "role-coordinator" and "edit-code" in selected["forbidden"]


@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
def test_a_headed_handoff_after_an_introduction_selects_the_coordinator(prompt, later):
    if later:
        prompt(INTRODUCTION)
    handoff = "## Web Platform Handoff\n\n---\nRepository: web\n\n" + COORDINATION

    selected = prompt(SHORT_INTRODUCTION + "\n\n" + handoff)
    assert selected["role_id"] == "role-coordinator" and "edit-code" in selected["forbidden"]


@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
@pytest.mark.parametrize("indent", ["  ", "   ", "    ", "\t", "> "],
                         ids=["two-spaces", "three-spaces", "code-spaces", "code-tab", "quote"])
def test_handoff_indentation_distinguishes_an_assignment_from_a_block(prompt, later, indent):
    if later:
        prompt(INTRODUCTION)
    selected = prompt(f"{HANDOFF}{indent}1. Instructions from the owner\n{indent}{COORDINATION}")
    role = "role-coordinator" if indent in ("  ", "   ") else "role-planner"
    assert selected["role_id"] == role and "edit-code" in selected["forbidden"]


def test_a_handoff_can_have_quoted_values_on_one_line(prompt):
    prompt(INTRODUCTION)
    handoff = 'Engineering Team Handoff\nRepository: `web`\nObjective: Update the team\'s "build" guide.\n'
    selected = prompt(handoff + COORDINATION)
    assert selected["role_id"] == "role-coordinator" and "edit-code" in selected["forbidden"]


@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
@pytest.mark.parametrize("objective", [
    "Update the Example App at https://example.com.",
    "Build a mock server for integration tests.",
    "Add a sample configuration file.",
    "Write a usage example.",
    "Write sample instructions for the contributor guide.",
], ids=["project-and-url", "mock-server", "sample-configuration", "usage-example", "sample-instructions"])
def test_handoff_metadata_can_describe_the_project_or_work(prompt, later, objective):
    if later:
        prompt(INTRODUCTION)
    selected = prompt(f"Engineering Team Handoff\nRepository: example\nObjective: {objective}\n{COORDINATION}")
    assert selected["role_id"] == "role-coordinator" and "edit-code" in selected["forbidden"]


@pytest.mark.parametrize(("start", "end"), [
    ("<example>", "</example>"),
    ('"', '"'),
    ('"A \\"quoted\\" term', '"'),
    ("“", "”"),
    ("```text", "```"),
    ("~~~", "~~~"),
    ("<!--", "-->"),
])
@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
@pytest.mark.parametrize("example", [IMPLEMENTATION, COORDINATION], ids=["edit", "takeover"])
def test_examples_embedded_in_handoff_metadata_cannot_choose_the_role(prompt, start, end, later, example):
    if later:
        prompt(INTRODUCTION)
    handoff = f"Engineering Team Handoff\nObjective: {start}\n{example}\n{end}"
    selected = prompt(SHORT_INTRODUCTION + "\n\n" + handoff)
    assert selected["role_id"] == "role-planner" and "edit-code" in selected["forbidden"]
    assert prompt(IMPLEMENTATION)["role_id"] == "role-implementer"


@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
@pytest.mark.parametrize("text", [
    f"Engineering Team Handoff\nObjective: {IMPLEMENTATION}",
    f"Engineering Team Handoff\nLog:\n{COORDINATION}",
    f"Engineering Team Handoff\n> {IMPLEMENTATION}",
    f"Engineering Team Handoff\n```text\n{COORDINATION}\n```",
    f"Example Handoff\n{COORDINATION}",
    pytest.param(f"Engineering Team Handoff\nObjective: example below:\n{COORDINATION}", id="metadata-introduces-example"),
    pytest.param(f"Engineering Team Handoff\nObjective: The next line is an example.\n  {COORDINATION}",
                 id="metadata-describes-example"),
    pytest.param(f"Engineering Team Handoff\nObjective: A sample will follow.\n{COORDINATION}",
                 id="metadata-announces-sample"),
    pytest.param(f"Engineering Team Handoff\nObjective: Sample handoff follows.\n{COORDINATION}",
                 id="metadata-announces-sample-handoff"),
    pytest.param(f"Engineering Team Handoff\nObjective: The following sample handoff is for reference only.\n  {COORDINATION}",
                 id="metadata-reference-handoff"),
    pytest.param(f"Engineering Team Handoff\nObjective: This sample handoff is illustrative.\n  {COORDINATION}",
                 id="metadata-illustrative-handoff"),
])
def test_handoff_data_cannot_choose_the_role(prompt, later, text):
    if later:
        prompt(INTRODUCTION)
    selected = prompt(text)
    assert selected["role_id"] == "role-planner" and "edit-code" in selected["forbidden"]
    assert prompt(IMPLEMENTATION)["role_id"] == "role-implementer"


@pytest.mark.parametrize("later", [False, True], ids=["fresh", "later"])
@pytest.mark.parametrize("prefix", [" \n", " \t\n  Hello\n\n  ", "\nHello\n\t"],
                         ids=["blank-line", "spaced-greeting", "indented-heading"])
def test_whitespace_before_a_handoff_example_keeps_the_role_provisional(prompt, later, prefix):
    if later:
        prompt(INTRODUCTION)
    text = f"{SHORT_INTRODUCTION}\n{prefix}Engineering Team Handoff\nObjective: <example>\n{IMPLEMENTATION}\n</example>"
    selected = prompt(text)
    assert selected["role_id"] == "role-planner" and "edit-code" in selected["forbidden"]
    assert prompt(IMPLEMENTATION)["role_id"] == "role-implementer"


@pytest.mark.parametrize("preamble", ["", INTRODUCTION])
@pytest.mark.parametrize("indent", ["    ", "\t", " \t"], ids=["spaces", "tab", "space-tab"])
def test_an_indented_example_after_a_greeting_cannot_choose_the_role(prompt, preamble, indent):
    if preamble:
        prompt(preamble)
    selected = prompt(f"{SHORT_INTRODUCTION}\n\nHello\n\n{indent}{IMPLEMENTATION}")
    assert selected["role_id"] == "role-planner" and "edit-code" in selected["forbidden"]
    assert prompt(IMPLEMENTATION)["role_id"] == "role-implementer"


@pytest.mark.parametrize("heading", [
    "Not a handoff",
    "Example handoff",
    "## Web Platform — Sample Handoff",
    SHORT_INTRODUCTION + "\n\n> Web Platform Handoff",
    SHORT_INTRODUCTION.removesuffix(".") + "\n    Web Platform Handoff",
])
def test_a_nonassigning_heading_keeps_the_role_provisional(prompt, heading):
    prompt(INTRODUCTION)
    assert prompt(heading + "\n" + COORDINATION)["role_id"] == "role-planner"
    assert prompt(IMPLEMENTATION)["role_id"] == "role-implementer"


@pytest.mark.parametrize("text", [
    f"> {INTRODUCTION}",
    HANDOFF + f"> {COORDINATION}",
    HANDOFF + f"```text\n{COORDINATION}\n```",
    HANDOFF + "Log:\n" + COORDINATION,
    HANDOFF + "Objective: " + COORDINATION,
    HANDOFF + "You are not taking over coordination of the Juniper engineering team.",
    HANDOFF + "You are taking over coordination of the Juniper engineering team later.",
    HANDOFF + "Objective: " + "detail " * 150 + "\n" + COORDINATION,
    INTRODUCTION + f"\n\n> {COORDINATION}",
])
def test_quoted_or_nonassigning_text_leaves_the_default_in_place(prompt, text):
    prompt(INTRODUCTION)
    assert prompt(text)["role_id"] == "role-planner"
    assert prompt(IMPLEMENTATION)["role_id"] == "role-implementer"


def test_an_introduction_does_not_discard_an_edit_limit(prompt):
    first = prompt(INTRODUCTION + "\n\n" + IMPLEMENTATION + "\nDo not edit any files.")
    assert "edit-code" in first["forbidden"]
    assert prompt(IMPLEMENTATION)["role_id"] == first["role_id"]


def test_an_already_chosen_role_does_not_become_provisional(prompt):
    assert prompt("Review the login diff.")["role_id"] == "role-reviewer"
    assert prompt(INTRODUCTION)["role_id"] == "role-reviewer"
    assert prompt(HEADED_COORDINATION)["role_id"] == "role-reviewer"


def test_an_assigned_session_keeps_its_role_and_paths(claude_host):
    claude_host.git("init", "-q")
    claude_host.assign("src/")
    claude_host.prompt(INTRODUCTION)
    claude_host.prompt(HEADED_COORDINATION)

    saved = claude_host.session()
    assert saved["role_id"] == "role-implementer" and saved["assigned_paths"] == ["src/"]
    assert claude_host.policy("Write", file_path="other.py")[0] == "deny"
