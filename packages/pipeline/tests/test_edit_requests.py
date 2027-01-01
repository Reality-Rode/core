"""Which role a request starts with. Every provider must give the same answer."""
from functools import partial
import json
from pathlib import Path
import shutil
import time
from types import SimpleNamespace

import pytest

from pipeline import session_hook
from pipeline.edit_requests import asks_for_a_change, opens_with_a_change, rules_out_edits

ROOT = Path(__file__).resolve().parents[3]
PROVIDERS = ("openai", "xai", "anthropic")
WRITER = "role-implementer"


@pytest.fixture
def admit(tmp_path):
    numbers = iter(range(1000))
    repo = tmp_path / "repo"
    repo.mkdir()

    def run(task, provider="openai", session=None, knowledge=ROOT / "knowledge", **options):
        return session_hook.admit_session(
            session or f"session-{next(numbers)}", task, knowledge_dir=knowledge, data_dir=tmp_path / "data",
            repo=repo, auto_role=True, provider=provider, **options)

    return run


def may_edit(reply):
    assert reply["ok"], reply
    return "edit-code" not in reply["forbidden"]


CHANGES = [
    # The problem comes first, and its words match another role.
    "One of the unit tests fails because the last price is skipped. Please fix it.",
    "The cart test fails on Windows! Can you fix this?",
    "The regression tests are red. So fix the bug, please.",
    "Rename this function",
    "Rename the discount function to apply_discount everywhere.",
    "Write tests for the total function.",
    "Update the README with an example of the discount function.",
    "Can you please make the header blue?",
    "Rename the branch selector component.",
    "Change the schedule text on the home page.",
    "Update the design doc with the new endpoint.",
    "please fix the login form\n\nIt fails for empty names.",
    "Bump the version to 1.2.3",
    "Set the timeout to 30s",
]
# These rule out edits, or put them off until the user agrees.
LIMITED = [
    "Don't edit anything. Explain what the discount function does.",
    "Do not change any files. Tell me why total() returns NaN.",
    "Read-only please: where is the discount applied?",
    "Explain the cart module, no edits.",
    "Summarize this repository without changing anything.",
    "Update the header. I don\u2019t want you to change anything yet, just show me the diff.",
    "Rename the totals. Leave the files alone.",
    "Rename the cart, but do not update files yet.",
    "Rename the cart. You cannot edit files, so show me the change here.",
    "Remove the old cart. Dry run only.",
    "Fix the totals. Dry run only.",
    "Fix the totals. This is a dry run.",
    "Implement the login form, read-only.",
    "Fix the login bug but don't change anything.",
    "Implement the parser fix\n\nDo not touch the code",
    "Fix the build. No code changes, please.",
    "Rename the cart. Ask me first.",
    "Rename the cart. Wait for my OK.",
    "Fix the totals. Ask before you change files.",
    "Fix the totals. Do not implement anything.",
    "Fix the totals. Hands off the code.",
    "Fix the totals. Nothing should be changed.",
    "Rename the cart after I approve it.",
    "Rename the cart. Hold off on edits for now.",
    "Rename the cart. Stay out of the files.",
    "Rename the totals. Tell me what you would change.",
    "Fix the totals. Refrain from editing files.",
    "Fix the totals. Skip the edits.",
    "Rename the cart. I don`t want edits.",
    *(f"Fix the login bug. {limit}" for limit in (
        "Don't change anything - just explain.", "Don't change anything \u2014 just explain.",
        "Do not change anything thanks", "do not change any code pls", "Don't change anything or commit.",
        "Don't change anything because prod is frozen.", "No changes to the code.", "No changes to any files.",
        "Don't make changes to the code.", "Do not make any changes to the repository.",
        "Don't edit or create files.", "Do not create or modify files.", "Do not change files or run commands.",
        "Don't change any code or tests.", "Stay read-only.", "Keep it read-only.", "No modifications.",
        "You are not allowed to edit files.", "Editing is not allowed.", "I don't want anything changed.",
        "Don't implement it.", "No code.", "Analysis only.", "Check with me before editing.",
        "Don't change anything, just update me on the cause.", "Don't change any files, just add notes here in chat.",
        "Don't change the code, only comment on it.",
        "Don't start until I approve.", "Do not proceed until I confirm.", "Do not apply it unless I approve.",
        "Don't forget to ask me first.", "Don't change anything without asking me first.",
        "Don't make any changes without asking me.", "Don't edit anything without my approval.", "Don't do anything yet.",
        "Don't start until I say go.", "You're not allowed to edit files.", "This is a read-only task.",
        "You have read-only access.", "Don't apply the fix.")),
    "Before changing anything, explain how you would implement OAuth.",
    "Before making changes, explain how you would fix the crash.",
    "Dry run - fix the login bug",
    "[dry run] Fix the login bug",
    "Fix the login bug \u2014 dry run",
    "Fix the login bug in dry-run mode",
    "Fix the login bug without editing.",
    "Fix the login bug without making changes to the code",
    "Fix the login bug don't change anything",
    "Fix the login bug.\n- no edits",
    "Fix the login bug. Log:\nTypeError: x is not a function\nDon't change anything",
    "Fix the login bug. Log:\nTypeError: x is not a function\n\nNo edits.",
    *(f"Fix the login errors:\n- empty names fail\n{limit}" for limit in (
        "- Do not change anything", "No edits.", "Make no changes", "No changes please", "- Read-only.", "You must not edit files.",
        "You can't edit files", "You can\u2019t edit files", "Mode: read-only", "Constraint: do not edit files")),
    "Fix the login bug. Log:\nTypeError\nYou can't edit files",
    "Fix the login bug, mode: read-only",
    "Fix the login bug. My rule: no edits.",
    *(f"Fix the login bug. {limit}" for limit in (
        "Please note: read-only", "Hard constraint: dry run", "The rule: read-only", "The mode: read-only", "Work mode: dry run")),
    "Fix the login bug but please note: read-only",
    "Fix the login bug. Mode: read-only",
    "Fix the login bug. Important: dry run",
    "Fix the 5\" header. No edits. Use 6\" now",
    "Fix the login bug.\n" + "This is the background. " * 200 + "\nDo not edit anything.",
]
UNCLEAR = [
    "What does src/cart.py do?",
    "Is the login safe?",
    "Check src/cart.py for problems.",
    "Make sure the tests pass.",
    "Did my last update break any tests?",
    "Run the tests after the update and report coverage.",
    "Tell me how to improve test coverage.",
    "Plan how we could rename the cart and add coupon codes.",
    "Create a plan for the login page.",
    "Review the cart and write up your findings.",
    "Write a detailed explanation of the cart module.",
    "Write a short, clear summary of cart.py.",
    "Make sense of this stack trace.",
    "Update me on the state of the project.",
    "Is it safe to rename the function and update the callers?",
    "Can I delete this file and remove its import?",
    "Make a recommendation about which library to use.",
    "Make a table comparing the two carts.",
    "I will rename the function myself.",
    "Delete is slow. Find out the reason.",
    "Add-ons are broken. Investigate.",
    "Fix ideas for the cart, please.",
    "Explain this SQL:\ndelete from cart",
    "The commit says: remove the old cart. Is that right?",
    "Look at this log:\nupdate finished\nWhat happened?",
    "Add comments to the PR.",
    "Act as the reviewer. Rename the cart.",
    "Fix the totals. Give me the diff here in chat.",
    "Fix the totals later. Today look at the cart.",
    "Would you change this function?",
    "Move on to the next question.",
    "Write a commit message for my staged changes.",
    "Write access fails on the server. Look into it.",
    "Add your thoughts on cart.py.",
    "Make the test run",
    "Move forward with the test run",
    "Write the results of the test run",
    "Write a threat model for the login flow",
    "Write a strategy for the login page",
    "Write a specification of the login page",
    "Set out the options for caching",
    "Can you delete things?",
    "Convert 5 miles to km",
    "The unit test fails. Did anyone fix it?",
    "The unit tests fail. Tell me why, then fix it.",
    "Run the unit tests. The team will fix it.",
    "The unit test says fix it.",
]


@pytest.mark.parametrize("text", CHANGES)
def test_a_clear_request_for_a_change(admit, text):
    assert asks_for_a_change(text) and not rules_out_edits(text)
    assert [admit(text, provider)["role_id"] for provider in PROVIDERS] == [WRITER] * 3


@pytest.mark.parametrize("text", LIMITED)
def test_a_request_that_rules_out_edits_never_starts_with_a_role_that_may_edit(admit, text):
    assert rules_out_edits(text) and not asks_for_a_change(text)
    replies = [admit(text, provider) for provider in PROVIDERS]
    assert not any(map(may_edit, replies)) and len({reply["role_id"] for reply in replies}) == 1


@pytest.mark.parametrize("text", UNCLEAR)
def test_an_unclear_request_keeps_the_ordinary_suggestion(text):
    assert not asks_for_a_change(text) and not rules_out_edits(text)
    knowledge = ROOT / "knowledge"
    assert session_hook.choose_start_role(text, knowledge) == session_hook.suggest_role(text, knowledge)


@pytest.mark.parametrize("text", [
    "Fix the totals, but don't change the tests.",
    "Fix the login bug. Do not change anything else.",
    "Fix the login bug without changing the API.",
    "Fix the parser. No changes outside src.",
    "Fix the parser and don't commit the changes.",
    "Implement a dry-run option for the importer.",
    "Implement the dry run flag.",
    "Fix the settings page: make the name field read-only.",
    "Fix the volume modes: shared, read-only, private.",
    "Fix the generator so that it stops writing \"Do not edit this file.\" twice.",
    "Fix the bug in the README. Don't touch the code, just update the docs.",
    "Fix the login bug. Ask me before deleting files.",
    "Fix the bug where users can't edit files.",
    "Fix the button: users can't edit.",
    "Implement a check so that viewers may not edit the project.",
    "Fix the script so it exits early without changes.",
    "Fix the editor, it saves without any edits.",
    "Fix the login bug. Don't wait for my approval.",
    "Fix the login bug. Don't ask me first.",
    "Fix the login bug. No need to ask me first.",
    "Fix the login bug. Don't just do a dry run.",
    "Fix the login bug. Don't leave the code as is.",
    "Fix the login bug. Don't edit, delete or move the migrations.",
    "Fix the login bug. Ask me first if you need to delete data.",
    "Fix the login bug. Don't change the code style.",
    "Fix the login bug. Don't change this file: src/a.py.",
    "Fix the failing deploy. Log:\nterraform plan\nNo changes. Your infrastructure matches the configuration.\nError: timeout",
    "Fix the mount error. The output says:\nvolume data: read-only\nmount failed",
    "Fix the mount error\nvolume data: read-only",
    "Add a new mode: read-only",
    "Add another mode: dry run",
    "Please add a third mode: read-only",
    "Add a button with mode: read-only",
])
def test_a_limit_on_part_of_the_work_still_allows_edits(admit, text):
    assert not rules_out_edits(text)
    assert may_edit(admit(text))


@pytest.mark.parametrize("text, role", [
    ("Run the tests and tell me if they pass.", "role-tester"),
    ("Review the cart and add comments.", "role-reviewer"),
    ("Plan how we could add coupon codes.", "role-planner"),
    ("What does src/cart.py do?", "role-planner"),
    ("hi", "role-planner"),
])
def test_other_requests_keep_their_read_only_role(admit, text, role):
    assert [admit(text, provider)["role_id"] for provider in PROVIDERS] == [role] * 3


def test_assigned_paths_and_agents_gain_no_edit_rights(admit):
    text = "Rename this function"
    assert not may_edit(admit(text, assigned_paths="src/"))
    assert not may_edit(admit(text, assigned_paths=""))
    assert not may_edit(admit(text, workflow_run_id="parent"))
    assert may_edit(admit(text, session="own-run", workflow_run_id="own-run"))


def test_text_pasted_below_a_question_does_not_choose_the_role(admit):
    text = ("What does this output mean? I ran it this morning on the staging server and I do not understand it.\n"
            + "12:00:01 worker 7 is idle and the queue is empty\n" * 4 + "hint: fix it, then build the code again and implement it")
    assert [admit(text, provider)["role_id"] for provider in PROVIDERS] == ["role-planner"] * 3


def test_a_request_below_a_topic_line_chooses_the_role(admit):
    assert admit("About the config:\nReview the login module for bugs")["role_id"] == "role-reviewer"


def test_a_repeated_admission_keeps_the_role_of_the_work_in_progress(admit):
    assert may_edit(admit("Rename this function", session="s"))
    assert may_edit(admit("Fix the totals. Dry run only.", session="s"))
    for number, text in enumerate(("Fix the totals. Dry run only.", "Write tests for the total function.")):
        assert admit(text, session=f"again-{number}")["role_id"] == admit(text, session=f"again-{number}")["role_id"]
    assert not may_edit(admit("hi", session="t"))
    assert may_edit(admit("Fix the login bug", session="t"))


def test_a_new_task_after_a_recorded_one_follows_the_rule(admit, tmp_path):
    admit("hi", session="s")
    path = tmp_path / "data" / "role-sessions" / "s.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"completed": True}), encoding="utf-8")
    assert may_edit(admit("Rename this function", session="s"))


def test_an_organization_without_an_implementer_keeps_its_own_role(admit, tmp_path):
    knowledge = tmp_path / "knowledge"
    shutil.copytree(ROOT / "knowledge", knowledge)
    (knowledge / "roles" / "role-implementer.md").unlink()
    workflow = knowledge / "workflows" / "feature-delivery.md"
    workflow.write_text(workflow.read_text(encoding="utf-8").replace("role-implementer", "role-coordinator"), encoding="utf-8")
    assert admit("Rename this function", knowledge=knowledge)["role_id"] == "role-planner"


def test_a_role_that_may_edit_first_in_the_workflow_does_not_escape_a_limit(admit, tmp_path):
    knowledge = tmp_path / "knowledge"
    shutil.copytree(ROOT / "knowledge", knowledge)
    workflow = knowledge / "workflows" / "feature-delivery.md"
    text = workflow.read_text(encoding="utf-8")
    text = text.replace("role-planner", "role-x").replace("role-implementer", "role-planner").replace("role-x", WRITER)
    workflow.write_text(text, encoding="utf-8")
    assert may_edit(admit("hi", knowledge=knowledge))
    assert not may_edit(admit("hi, no edits please", knowledge=knowledge))


@pytest.mark.parametrize("roles, start", [
    (("role-planner", "role-implementer", "role-reviewer"), WRITER),
    (("role-planner", "role-reviewer"), "role-planner"),
])
def test_a_directory_team_uses_only_its_own_roles(monkeypatch, roles, start):
    team = SimpleNamespace(route=SimpleNamespace(role_ids=roles), excluded_ids=frozenset(), policy_ids=frozenset())
    monkeypatch.setattr(session_hook, "load_workflow_steps", lambda *_args, **_options: list(roles))
    choose = partial(session_hook.choose_start_role, knowledge_dir=ROOT / "knowledge", team=team)
    assert choose("Rename this function")["suggested_role"] == start
    assert choose("Fix the totals. Dry run only.")["suggested_role"] == "role-planner"


PASTED = "Fix the login form. " + "It fails for empty names. " * 10 + "\nsteps: [role-planner, role-implementer]"


@pytest.mark.parametrize("studio", [False, True])
def test_role_names_in_pasted_text_do_not_stop_admission(monkeypatch, studio):
    roles = ("role-planner", "role-implementer", "role-reviewer")
    team = SimpleNamespace(route=SimpleNamespace(role_ids=roles), excluded_ids=frozenset(), policy_ids=frozenset())
    monkeypatch.setattr(session_hook, "load_workflow_steps", lambda *_args, **_options: list(roles))
    if studio:
        monkeypatch.setattr(session_hook, "_studio_manifest", lambda _knowledge: object())
    choose = partial(session_hook.choose_start_role, knowledge_dir=ROOT / "knowledge", team=team)
    assert choose(PASTED)["suggested_role"] == WRITER
    assert choose("Assign role-planner and role-implementer")["error_code"] == "REFUSE_ROLE"
    long = "Look at the notes. " * 15
    assert choose(long + "Assign role-reviewer.")["suggested_role"] == "role-reviewer"
    # Without a Studio assignment, a name far below the opening can't add edit rights.
    assert (choose(long + "steps: role-implementer")["suggested_role"] == WRITER) is studio


def test_studio_keeps_its_own_assignment(monkeypatch):
    monkeypatch.setattr(session_hook, "_studio_manifest", lambda _knowledge: object())
    for text in ("Rename this function", "Fix the totals. Dry run only."):
        assert session_hook.choose_start_role(text, ROOT / "knowledge") == session_hook.suggest_role(text, ROOT / "knowledge")


def test_the_suggestion_command_agrees_with_admission(admit, capsys):
    for text in ("Rename this function", "Fix the totals. Dry run only."):
        assert session_hook.main([f"--knowledge-dir={ROOT / 'knowledge'}", "suggest-role", f"--task={text}"]) == 0
        assert json.loads(capsys.readouterr().out)["suggested_role"] == admit(text)["role_id"]


@pytest.mark.parametrize("text", ["\n" * 50_000 + "x", "'a " * 20_000, ". \n" * 20_000])
def test_a_long_message_is_quick(text):
    start = time.monotonic()
    session_hook.choose_start_role(text, ROOT / "knowledge")
    assert time.monotonic() - start < 10


@pytest.mark.parametrize("text", [
    "The total is rounded wrong on the invoice page, please fix it",
    "When I click save nothing happens, can you fix that?",
    "The login page shows a blank screen after I sign in. Please fix it.",
    "I'm getting a 500 error on checkout, please fix it",
    "The dark mode colors are hard to read, please change them",
    "Login is broken, please fix it",
    "The app crashes when I open settings, please fix this",
    "The search results are sorted in the wrong order. Can you correct that?",
    "Our readme still mentions the old name, please update it",
    "The import works on desktop. It fails on mobile. Please fix that",
    "The invoice total is off by a cent, please fix it",
    "There are no labels on the icons, please add the labels",
    "The sidebar jumps when I resize the window. Can you fix that?",
    "There's a bug in the login button, please fix it",
    "The login button doesn't work. Can you fix it?",
    "The header overlaps the menu on mobile, fix that please",
    "I found a typo in the readme, could you please correct it",
    "The export is missing a date column. Please add the date to the file.",
    "The footer is not aligned. Please fix it.",
    "The icons are broken, fix them",
    "Our search only works on desktop. Please fix this!",
    "The links don\u2019t work; could you fix these?",
    "The labels are wrong, correct those, thanks.",
    "The dashboard crashes. Update my dashboard",
    "My tests fail, repair our tests",
    "The dialog won't close, please fix it",
    "The sidebar is too wide. Please fix it",
])
def test_description_then_change(text):
    assert opens_with_a_change(text)
    assert not asks_for_a_change(text)


@pytest.mark.parametrize("text", [
    "The manager said the cart is broken, please fix it",
    "Our team wants the page changed, fix it",
    "The developer asked me to pass this along, please fix it",
    "My boss wrote please fix it, fix it",
    "The app is slow if traffic spikes, fix it",
    "The cart is broken once again, fix it after I approve",
    "The search is slow. Wait for me. Fix it",
    "The button is broken. Explain the cause. Please fix it",
    "The app needs a security review, fix it",
    "The build is broken. Plan the work, fix it",
    "The app is broken. Compare both versions, fix it",
    "The cart is broken. Investigate this. Fix it",
    "The checkout is broken. No edits. Fix it",
    "The app is crashing but do not touch files, fix it",
    "The site is down. Only discuss it, fix it",
    "The app is slow. After I confirm, fix it",
    "The app crashes tomorrow morning, please fix it",
    "The total is wrong next Friday, please fix it",
    "The page is slow pending permission, fix it",
    "The login is broken? Please fix it",
    "The screen says ?please fix it?, fix it",
    "The dialog reads: please fix it, fix it",
    "The page is broken [read only], fix it",
    "The file is missing ? fix it",
    "WARN Login is broken, please fix it",
    "E502 Gateway is unavailable. Please fix it",
    "2026-07-04 12:42 build is broken, please fix it",
    "src/lib/page.ts is missing, fix it",
    "The page is blank, please fix it dont edit yet",
    "The page is blank, please fix it si puedes",
    "Changes need my sign off, please fix it", "The code is frozen, please fix it", "The branch is locked, please fix it",
    "It is only a question, please fix it", "This is an example of a request, please remove the files",
    "Why is the button broken, and can you explain how to fix it?", "Should we fix it?",
    "Review the login button and fix what you find", "Explain the bug, then fix it",
    "The reviewer said please fix it", "Yesterday I asked Codex to fix it",
    "The ticket says: fix the button", "My colleague will fix it", "If it breaks again, fix it",
    "Later, please fix it", "Error: build failed, please update the config",
    "Login failed. Please create a new account.", "Login failed. Please fix it.",
    "INFO build failed, please fix it", "src/cart.py, fix it", "> The cart is broken. Fix it",
    "The cart is broken: fix it", "The cart is broken? Can you fix it?",
    "The changes are prohibited, please fix it", "The changes are forbidden, fix it",
    "The cart is broken. The changes are prohibited. Fix it",
    "The cart is broken\nPlease fix it",
    "The cart is broken." + " " * 975 + "Fix it",
    "The cart is broken." + " " * 975 + "Fix it after I confirm",
    *("The cart is broken, " + end for end in (
        "we could fix it", "I'll fix it", "fix a bug", "fix your cart", "fix the",
        "please fix it, but don't change anything yet", "fix it, after I confirm",
        "fix it - later", "fix it (no edits)", "fix it DONT EDIT YET", "fix it sin editar",
        "fix it and explain", "fix it. Update the tests", "fix it, fix that",
        "review it, fix it", "investigate it then fix it", "write the plan", "add the report",
        "fix it?", "fix it if possible", "fix the cart tomorrow", "fix it \u2014 wait for me",
        "fix the cart in the morning", "fix the cart in the future", "fix the cart on my signal",
        "fix the cart on my go",
        "fix it [after approval]", "fix it dont edit yet", "fix the cart sin editar")),
    "\u201cThe cart is broken. Fix it\u201d",
    pytest.param("The cart is broken, " + "fix it " * 20000, id="long repeated requests"),
])
def test_unclear_or_limited_description(text):
    assert not opens_with_a_change(text)


@pytest.mark.parametrize("text", [
    "Fix it, the total is wrong", "Fix this, it crashes on load", "Update them, they are outdated",
    "Please fix it, after I confirm", "Hi Claude, please fix it, thanks", "Build the new page",
])
def test_direct_requests_keep_the_original_opening_rule(text):
    assert opens_with_a_change(text)
