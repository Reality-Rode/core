"""Run studio conversations through the Codex hook without a model or live tools."""
import json
from types import SimpleNamespace

import pytest

from pipeline import claude_hook, codex_hook
from test_codex_hook import _patch, _shell
from test_team_admission import _document, artist_project, harness  # noqa: F401

MANAGER = "role-organization-manager"
PRODUCER = "role-producer"
ENGINEER = "role-gameplay-engineer"
ARTIST = "role-character"

OPEN = "Open this chat as the organizational manger and tell me once you are"
DASH = "ok now be the gameplay engineer and add a dash move in src"
# Each test has an empty, private approval sequence. Never turn hook or tool text into a user message.
APPROVE = "Approve folder assignment request 1"


class Chat:
    def __init__(self, project):
        self.adapter = codex_hook.Adapter(SimpleNamespace(org="games", data_dir=None, knowledge_dir=None, launcher=None))
        self.event = dict(session_id="chat", cwd=str(project))

    def turn(self, message, role):
        previous = self.adapter.load("chat")
        reply = self.adapter.prompt(dict(self.event, hook_event_name="UserPromptSubmit", prompt=message))
        assert "systemMessage" not in reply and "decision" not in reply, reply
        if not previous or previous["role"] != role:
            assert f"Role: {role}" in reply["hookSpecificOutput"]["additionalContext"]
        state = self.adapter.load("chat")
        limits = self.adapter.limits("chat", state)
        assert state["role"] == limits["role_id"] == role, message
        assert self.policy(_shell("git status")) == {}
        return limits

    def policy(self, call):
        return self.adapter.policy(dict(self.event, hook_event_name="PreToolUse", **call))

    def denied(self, call):
        output = self.policy(call)["hookSpecificOutput"]
        assert output["permissionDecision"] == "deny"
        return output["permissionDecisionReason"]

    def requests(self):
        counter = self.adapter.root / "approval-sequence.json"
        return json.loads(counter.read_bytes()) if counter.exists() else 0

    def edit(self, role, folder, follow_up=None):
        command = _shell(self.adapter.command(f"assign --session chat --paths {folder}"))
        patch = _patch(f"*** Add File: {folder}example.txt", "+example")
        assert "no folders" in self.denied(patch)
        question = self.denied(command)
        assert f"wants to edit files in {folder} for this chat" in question
        assert f"`{APPROVE}`" in question and self.requests() == 1
        if follow_up:
            self.turn(follow_up, role)
            assert self.denied(command) == question
        self.turn(APPROVE, role)
        assert self.adapter.load("chat")["approvals"]["1"]["decision"] == "approve"
        assert self.policy(command) == {}
        self.adapter.assign(SimpleNamespace(session="chat", paths=folder))
        assert self.policy(command) == {}
        assert self.policy(patch) == {}
        assert "may edit only" in self.denied(_patch("*** Add File: outside.txt", "+example"))
        assert self.requests() == 1


@pytest.fixture
def chat(artist_project, monkeypatch):  # noqa: F811
    _, org, project = artist_project
    _document(org / "knowledge", ARTIST, "role", title="3D Character Artist",
              routing_keywords=["militia model", "character model"], required_ids=["policy-assigned-paths"])
    monkeypatch.setattr(claude_hook, "find_code_root", lambda: org.parents[1])
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return Chat(project)


def test_manager_export(chat):
    chat.turn(OPEN, MANAGER)
    chat.turn("Copy this entire chat into one log file that I can share with the developers", MANAGER)
    assert chat.policy(_shell(chat.adapter.command("save-chat --session chat"))) == {}
    assert "Only this chat" in chat.denied(_shell(chat.adapter.command("save-chat --session other")))
    assert chat.requests() == 0


def test_manager_draft(chat):
    chat.turn("Start as the Organization Manager", MANAGER)
    chat.turn("List the roles in our studio", MANAGER)
    assert chat.policy(_shell(chat.adapter.command("org-edit list --session chat"))) == {}
    chat.turn("Draft a role for a sound designer", MANAGER)
    assert chat.policy(_shell(chat.adapter.command("org-edit stage --session chat --request-json -"))) == {}
    assert "may not edit files" in chat.denied(_patch("*** Add File: game.py", "+example"))
    assert chat.requests() == 0


@pytest.mark.parametrize("prompt,role,command", [
    ("hey can you look at why units get stuck on walls", PRODUCER, "Get-Content src/game.py"),
    ("Review the last commit", "role-reviewer", "git show HEAD"),
    ("what's in this project?", PRODUCER, "git ls-files"),
    ("be the 3d charcter artist", ARTIST, "Get-ChildItem Art/Cast"),
    ("switch to QA and run the tests", "role-qa-tester", "python -B -m unittest discover -s tests"),
    ("what roles can you be?", PRODUCER, "python -m pipeline.session_hook features"),
])
def test_routine_commands(chat, prompt, role, command):
    chat.turn(prompt, role)
    assert chat.policy(_shell(command)) == {}
    assert "may not edit files" in chat.denied(_patch("*** Add File: game.py", "+example"))
    assert chat.requests() == 0


def test_producer_switches_to_engineer(chat):
    chat.turn("You are the producer. What should we do next?", PRODUCER)
    chat.turn(DASH, ENGINEER)
    chat.edit(ENGINEER, "src/")


def test_model_ticket(chat):
    chat.turn("make the militia model look better", ARTIST)
    chat.edit(ARTIST, "Art/Cast/")


def test_health_bar(chat):
    chat.turn("add a health bar to the UI", ENGINEER)
    chat.edit(ENGINEER, "src/")
    chat.turn("looks good, we're done", ENGINEER)
    assert chat.requests() == 1


def test_first_ticket_does_not_imply_editor_access(chat):
    chat.turn("Plan the next milestone", PRODUCER)
    chat.turn("ok start on the first ticket", PRODUCER)
    assert "may not edit files" in chat.denied(_patch("*** Add File: src/game.py", "+example"))
    assert chat.requests() == 0


def test_returning_to_manager_drops_edit_access(chat):
    chat.turn(OPEN, MANAGER)
    chat.turn(DASH, ENGINEER)
    chat.edit(ENGINEER, "src/", follow_up="you're right, go ahead")
    limits = chat.turn("go back to being the organization manager", MANAGER)
    assert not limits.get("assigned_paths")
    assert not chat.adapter.load("chat").get("approvals")
    assert "may not edit files" in chat.denied(_patch("*** Add File: src/example.txt", "+example"))
    assert chat.requests() == 1
