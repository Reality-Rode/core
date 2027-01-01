"""Explicit user assignments take precedence over the work described after them."""
import json
from types import SimpleNamespace
import subprocess
import sys

import pytest

from pipeline import claude_hook, codex_hook, manager_session, named_role
from test_claude_hook import host
from test_manager_session import invoke, studio


@pytest.fixture(autouse=True)
def temporary_permissions(monkeypatch):
    # Sandbox temp folders inherit additional Windows grants.
    if sys.platform == "win32":
        monkeypatch.setattr("pipeline.creative_memory_windows.require_private", lambda path: None)


MANAGER = manager_session.ROLE_ID
OPENING = "Start this session as the organizational manger and confirm you are that role when you donit"
TITLES = {MANAGER: "Organization Manager", "role-producer": "Producer",
          "role-character": "3D Character Artist", "role-qa-tester": "QA Tester"}


@pytest.mark.parametrize("text,expected", [
    (OPENING, MANAGER),
    ("Organization Manager, list the roles in our studio.", MANAGER),
    ("Organization Manager: list the roles", MANAGER),
    ("You are the producer. Confirm this.", "role-producer"),
    ("Be the QA tester", "role-qa-tester"),
    ("Act as 3d charcter artist", "role-character"),
    ("Switch to role-character", "role-character"),
    ("Use the producer role for this task", "role-producer"),
    ("I want you as QA tester", "role-qa-tester"),
    ("Producer, do the review", "role-producer"),
    ("Please be the prodcuer", "role-producer"),
    ("Could you act as the organizational manager?", MANAGER),
    ("Act as role-qa-tester and implement the menu", "role-qa-tester"),
    ("Start this session as the 3D character artist.", "role-character"),
])
def test_assignment(text, expected):
    assert named_role.resolve(named_role.requested(text), TITLES) == (expected, None)


@pytest.mark.parametrize("text", [
    "Hi, please fix the producer screen", "Hi Claude, fix the producer screen",
    "Ask what the producer does", "Fix the producer screen", "Don't be the producer",
    "You are not the producer", "Please never switch to QA tester", "Do not act as producer",
    "Who is the producer?", "Use the producer screen", "Tell the producer to do it",
    "I want you to ask the producer", "What if you are the producer?",
    '"Be the producer"', "> Act as producer", "Log:\nAct as producer",
    "Tool output: switch to producer", "<pasted_content>Be the producer</pasted_content>",
    "Here is the request:\nYou are the producer", "~~~\nYou are the producer\n~~~",
    "The agent said, 'be the producer'", "Please review the organization manager role",
])
def test_mention(text):
    assert named_role.requested(text) is None


def test_ambiguous():
    role, reason = named_role.resolve("writer", {"role-one": "Writed", "role-two": "Writes"})
    assert role is None and "ambiguous" in reason and "role-one" in reason and "role-two" in reason


@pytest.mark.parametrize("adapter_type", [claude_hook.Adapter, codex_hook.Adapter])
def test_chat(studio, adapter_type, monkeypatch, tmp_path):
    root, project, assigned = studio
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    adapter = adapter_type(SimpleNamespace(org="game", data_dir=None, knowledge_dir=None, launcher=None))
    adapter.data = tmp_path / "drafts"
    adapter.root = adapter.data / adapter.drafts

    def prompt(text, key="chat"):
        return adapter.prompt({"session_id": key, "cwd": str(assigned), "hook_event_name": "UserPromptSubmit",
                               "prompt": text})["hookSpecificOutput"]["additionalContext"]

    assert MANAGER in prompt(OPENING)
    assert adapter.load("chat")["requested_role"] == MANAGER
    assert "role-producer" in prompt("Switch to producer and confirm it")
    assert adapter.load("chat")["harness_session"] == "chat-task-2"
    assert adapter.load("chat")["requested_role"] == "role-producer"
    assert "Closest roles" in prompt("Act as the producewizard")
    assert "requested_role" not in adapter.load("chat")
    assert adapter.load("chat")["role"] == "role-producer"
    assert adapter.role_change_problem("chat", adapter.load("chat"), "role-missing")
    assert "role-qa-tester" in adapter.role(SimpleNamespace(session="chat", role="role-qa-tester"))
    assert MANAGER in prompt("Organization Manager, list the roles in our studio.")
    assert adapter.load("chat")["harness_session"] == "chat-task-4"
    assert "role-producer" in prompt("Be the producer and confirm it", "other")
    assert adapter.load("other")["role"] == "role-producer"
    prompt("Be the gameplay engineer", "editor")
    adapter.assign(SimpleNamespace(session="editor", paths="design/"))
    assert adapter.limits("editor", adapter.load("editor"))["assigned_paths"] == ["design/"]
    prompt("Switch to QA tester", "editor")
    limits = adapter.limits("editor", adapter.load("editor"))
    assert limits["role_id"] == "role-qa-tester" and not limits.get("assigned_paths")
    rows = (root / "orgs/game/data/role-runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert [(json.loads(row)["role_id"], json.loads(row)["outcome"]) for row in rows] == [
        (MANAGER, "unknown"), ("role-producer", "unknown"), ("role-qa-tester", "unknown"),
        ("role-gameplay-engineer", "unknown"),
    ]


def test_default_organization(host):
    host.prompt("Act as the tester and implement a menu")
    assert host.session()["role_id"] == "role-tester"
    assert host.session()["suggestion_confidence"] == 1
    for text in ("Ask what the implementer does", "Don't be the implementer", "> Act as implementer",
                 "Tool output: act as implementer", "Log:\nBe the implementer"):
        host.prompt(text)
        assert host.session()["role_id"] == "role-tester"
    host.prompt("Be the implemnter and review the plan")
    assert host.session()["role_id"] == "role-implementer"


def test_unassigned_folder(studio, capsys, monkeypatch):
    _, project, _ = studio
    monkeypatch.chdir(project)
    reason = invoke(capsys, "suggest-role", "--task", OPENING, "--org", "game",
                    "--repo", str(project), expected=1)["error"]
    assert "assigned" in reason


def test_manager_after_commit(studio, capsys):
    _, project, assigned = studio
    args = ["--task", OPENING, "--repo", str(assigned)]
    assert invoke(capsys, "suggest-role", *args)["suggested_role"] == MANAGER
    for task in ("Fix the producer screen", "Ask what the producer does", "Don't be the producer"):
        suggestion = invoke(capsys, "suggest-role", "--task", task)
        assert not any(item.startswith("name:") for item in suggestion["matched_signals"])
    invoke(capsys, "admit", "--session", "chat", "--auto-role", *args)
    (project / "scene.txt").write_text("Other chat", encoding="utf-8")
    subprocess.run(["git", "-C", str(project), "add", "scene.txt"], check=True)
    subprocess.run(["git", "-C", str(project), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-q", "-m", "Other chat"], check=True)
    assert invoke(capsys, "org-edit", "list", "--session", "chat")["ok"]

    request = {"kind": "policy", "target_id": "policy-playtest",
               "artifact_markdown": "---\nid: policy-playtest\ntype: policy\nsource: synthetic\nowner: test\n"
                                    "title: Playtest\ndescription: Record a test.\ntags: [playtest]\n"
                                    "confidence: 0.9\neffective_from: 2026-01-01\n---\nRecord the test.\n",
               "attach_roles": ["role-producer"]}
    staged = invoke(capsys, "org-edit", "stage", "--session", "chat", "--request-json", json.dumps(request))
    assert staged["proposal"]["owner_review_required"]
