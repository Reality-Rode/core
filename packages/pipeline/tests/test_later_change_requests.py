"""A description followed by a request in a chat that started with a greeting."""
import json

import pytest

from test_claude_hook import host
from test_codex_hook import SESSION, _patch, _refusal, _saved, fire

CHANGES = [
    "The total is rounded wrong on the invoice page, please fix it",
    "When I click save nothing happens, can you fix that?",
    "The login page shows a blank screen after I sign in. Please fix it.",
    "I'm getting a 500 error on checkout, please fix it",
    "The app crashes when I open settings, please fix this",
]
REFUSED = [
    "Why is the button broken, and can you explain how to fix it?",
    "Should we fix it?",
    "Review the login button and fix what you find",
    "Explain the bug, then fix it",
    "The button is broken, please fix it, but don't change anything yet",
    "The reviewer said please fix it",
    "Yesterday I asked Codex to fix it",
    "The ticket says: fix the button",
    "My colleague will fix it",
    "If it breaks again, fix it",
    "Later, please fix it",
    "Error: build failed, please update the config",
    "[INFO] Build failed, please fix it",
    "src/login.py, please fix it",
    "> Login is broken, please fix it",
    "Login failed. Please create a new account.",
]


@pytest.mark.parametrize("text", CHANGES + REFUSED)
def test_later_request(host, text):
    host.prompt("hi")
    assert host.session()["role_id"] == "role-planner"
    assert host.policy("Write", file_path="old.py")[0] == "deny"
    host.prompt(text)
    assert ("edit-code" in host.session()["forbidden"]) == (text in REFUSED)
    if text in CHANGES:
        assert host.policy("Write", file_path="old.py")[0] is None
    else:
        assert host.policy("Write", file_path="old.py")[0] == "deny"


@pytest.mark.parametrize("text", [CHANGES[0], REFUSED[-1]])
def test_later_codex_request(fire, text):
    patch = _patch("*** Update File: old.py", "+x")
    fire("UserPromptSubmit", prompt="hi")
    assert _saved(fire)["role"] == "role-planner"
    assert _refusal(fire, patch)
    fire("UserPromptSubmit", prompt=text)
    session = json.loads((fire.data / "role-sessions" / f"{SESSION}.json").read_text(encoding="utf-8"))
    assert ("edit-code" in session["forbidden"]) == (text in REFUSED)
    if text in CHANGES:
        assert _refusal(fire, patch) is None
    else:
        assert _refusal(fire, patch)
