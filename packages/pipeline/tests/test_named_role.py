"""Explicit user assignments take precedence over the work described after them."""
import io
import json
import shlex
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from pipeline import claude_hook, codex_hook, manager_session, named_role
from test_claude_hook import SESSION, host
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

STUDIO = {
    "role-gameplay-engineer": "Gameplay Engineer",
    "role-3d-character-artist": "3D Character Artist",
    "role-3d-environment-artist": "3D Environment Artist",
    "role-level-designer": "Level Designer",
    "role-sound-designer": "Sound Designer",
    "role-ui-effects-artist": "UI and Effects Artist",
    "role-qa-tester": "QA Tester",
    "role-security-reviewer": "Security Reviewer",
    "role-producer": "Producer",
    MANAGER: "Organization Manager",
}


@pytest.mark.parametrize("text", [
    "I want the character to jump higher",
    "I want the gameplay to feel faster",
    "I want the environment to look darker",
    "I want the level to be bigger",
    "Move to the environment and place trees",
    "Security: check the login",
    "Gameplay: fix the jump",
    "Level: add walls",
    "Sound, add a footstep",
    "Character, make it taller",
    "Game, set the speed to 5",
    "Go to level design and check the walls",
    "Use the sound role model idea",
    "you're right, go ahead",
    "I want the producer to check the build",
    "I want the QA tester to be faster",
    "I want the environment artist",
    "QA: run tests",
    "Switch to 3D",
    "Change to gameplay",
    "Go to level design and check the role menu",
    "Move to sound and review the role",
])
def test_ordinary_studio_message(text):
    assert named_role.assignment(text, STUDIO) == (None, None)


@pytest.mark.parametrize("text,expected", [
    ("you are now the QA tester", "role-qa-tester"),
    ("act like the producer", "role-producer"),
    ("Start a new session as the producer", "role-producer"),
    ("can we switch you to gameplay engineer", "role-gameplay-engineer"),
    ("Start as the organizational manger?", MANAGER),
    (OPENING, MANAGER),
    ("be the 3d charcter artist", "role-3d-character-artist"),
    ("switch to QA and run the tests", "role-qa-tester"),
    ("ok now be the gameplay engineer and add a dash move in src", "role-gameplay-engineer"),
    ("You are the producer. What should we do next?", "role-producer"),
    ("go back to being the organization manager", MANAGER),
    ("I want the producer back", "role-producer"),
    ("I want the producer to be back", "role-producer"),
    ("I want the org manager to be", MANAGER),
    ("I want the role-level-designer", "role-level-designer"),
    ("Security reveiwer: check the login", "role-security-reviewer"),
    ("Switch to UI", "role-ui-effects-artist"),
    ("I want the UI and effects artist", "role-ui-effects-artist"),
    ("Move to environment artist", "role-3d-environment-artist"),
])
def test_studio_assignment(text, expected):
    assert named_role.assignment(text, STUDIO) == (expected, None)


@pytest.mark.parametrize("text", ["Change your role to level design", "Switch to the level design role"])
def test_explicit_role_problem(text):
    role, problem = named_role.assignment(text, STUDIO)
    assert role is None and problem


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
    call = adapter.command("assign --session editor --paths design/")
    result = adapter.policy(dict(session_id="editor", tool_name="Bash", tool_input={"command": call}))
    assert "wants to edit" in str(result)
    assert not adapter.limits("editor", adapter.load("editor")).get("assigned_paths")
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
    for task in ("Fix the producer screen", "Ask what the producer does", "Don't be the producer",
                 "Here is the log:\nrole-gameplay-engineer"):
        suggestion = invoke(capsys, "suggest-role", "--task", task)
        assert not any(item.startswith("name:") for item in suggestion["matched_signals"])
    for task, role in [("Have the producer plan the menu", "role-producer"),
                       ("Ask the gameplay engineer to fix the jump", "role-gameplay-engineer")]:
        suggestion = invoke(capsys, "suggest-role", "--task", task)
        assert suggestion["suggested_role"] == role and any(
            signal.startswith("name:") for signal in suggestion["matched_signals"])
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
    invoke(capsys, "org-edit", "preview", "--session", "chat", "--request-json", json.dumps(request))
    invoke(capsys, "org-edit", "prefer", "--session", "chat", "--request-json",
           json.dumps({"roles": {"role-producer": [{"use": ["openai"]}]}}))
    staged = invoke(capsys, "org-edit", "stage", "--session", "chat", "--request-json", json.dumps(request))
    assert staged["proposal"]["owner_review_required"]
    row = invoke(capsys, "record", "--session", "chat", "--actions", "read_file", "--outcome", "passed")
    assert row["passed"] and "HEAD moved from" in str(row["git_check"]["reasons"])


@pytest.mark.parametrize("adapter_type", [claude_hook.Adapter, codex_hook.Adapter])
def test_unassigned_chat(studio, monkeypatch, tmp_path, adapter_type):
    _, project, _ = studio
    monkeypatch.chdir(project)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    adapter = adapter_type(SimpleNamespace(org="game", data_dir=None, knowledge_dir=None, launcher=None))
    adapter.root = tmp_path / "drafts"
    event = dict(session_id="chat", cwd=str(project), hook_event_name="UserPromptSubmit")
    reply = adapter.prompt(dict(event, prompt="Start as the Organization Manager"))
    assert "assign this folder" in str(reply) and adapter.load("chat")["open"]
    reply = adapter.prompt(dict(event, prompt="Switch to QA and run the tests"))
    assert adapter.load("chat")["role"] == "role-qa-tester", reply
    reply = adapter.prompt(dict(event, prompt="Be the Organization Manager"))
    assert "assign this folder" in str(reply) and adapter.load("chat")["role"] == "role-qa-tester"


@pytest.mark.parametrize("adapter_type", [claude_hook.Adapter, codex_hook.Adapter])
def test_draft_from_chat(studio, monkeypatch, tmp_path, adapter_type, capsys):
    from test_organization_manager import markdown
    from test_needless_codes import decision

    _, project, assigned = studio
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setattr(claude_hook, "record_root", lambda _: tmp_path)
    launcher = [str(tmp_path / "test tools/python.exe"), "-B", str(tmp_path / "hook scripts/realityrode.py"),
                "--org=game", "hook"]
    adapter = adapter_type(SimpleNamespace(org="game", data_dir=None, knowledge_dir=None, launcher=launcher))
    event = dict(session_id="chat", cwd=str(assigned), hook_event_name="UserPromptSubmit")
    adapter.prompt(dict(event, prompt="Be the producer"))
    reply = adapter.prompt(dict(event, prompt="Draft a role for a sound designer"))
    assert MANAGER in str(reply) and "Proposals" in str(reply)
    assert adapter.load("chat")["harness_session"] == "chat-task-2"
    notes = reply["hookSpecificOutput"]["additionalContext"]
    listing = adapter.command("org-edit list --session chat")
    stage = adapter.command("org-edit stage --session chat --request-json -")
    assert listing in notes and stage in notes
    assert "same interpreter" not in notes and "as admission" not in notes
    assert "org-edit list --session chat-task" not in notes
    if sys.platform == "win32":
        # Codex uses PowerShell on Windows, Claude Code uses Bash.
        start = "& '" if adapter_type is codex_hook.Adapter else "'"
        assert listing.startswith(start) and stage.startswith(start)
    assert adapter.command("save-chat --session chat") in notes.split("## RealityRode session")[-1].splitlines()[2]
    assert decision(adapter, listing.replace("--session chat", "--session other")) == "deny"
    assert decision(adapter, stage.replace("--session chat", "--session other")) == "deny"
    denied = adapter.policy(dict(event, tool_name="Edit", tool_input={"file_path": "menu.txt"}))
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    request = dict(kind="role", target_id="role-sound-designer", artifact_markdown=markdown(
        "role", "role-sound-designer", title="Sound Designer"))
    (project / "unrelated.txt").write_text("other chat")

    def run(operation, payload):
        data = json.dumps(payload)
        command = listing if operation == "list" else stage.replace("stage", operation)
        shell = command if operation == "list" else f"@'\n{data}\n'@ | {command}"
        assert decision(adapter, shell) == "run", operation
        monkeypatch.setattr(sys, "stdin", io.StringIO(data))
        args = ["--org=game", *shlex.split(command.split(" hook ")[1])]
        assert claude_hook.main(args, launcher=launcher, adapter_type=adapter_type) == 0
        result = json.loads(capsys.readouterr().out)
        assert result["ok"], result
        return result

    assert any(doc["target_id"] == "role-producer" for doc in run("list", {})["documents"])
    run("get", {"kind": "role", "target_id": "role-producer"})
    run("preview", request)
    run("prefer", {"roles": {"role-producer": [{"use": ["openai"]}]}})
    result = run("stage", request)
    assert run("status", {"id": result["proposal"]["id"]})["proposal"] == result["proposal"]
    assert result["proposal"]["id"] and result["proposal"]["owner_review_required"]
    assert result["proposal"]["id"] in result["review"] and "Proposals" in result["review"]
    assert adapter.harness("record", "--session=chat-task-2", "--actions=read_file", "--outcome=passed")["passed"]
    save = adapter.prompt(dict(event, prompt="Copy this whole conversation into a single log I can send the dev team of reality rode"))
    assert "save-chat" not in str(save)
    assert adapter.load("chat")["role"] == MANAGER
    reply = adapter.prompt(dict(event, session_id="other", prompt="List the roles in our studio"))
    assert MANAGER in str(reply) and adapter.command("org-edit list --session other") in reply["hookSpecificOutput"]["additionalContext"]


ORDINARY = [
    "you're right, go ahead", "be careful with the save files", "You are missing the point, read it again",
    "switch to the main branch", "Switch to dark mode in the menu", "Be careful, fix the jump bug",
    "You are right handed in this game, fix the camera",
    "Be concise.", "Please be careful", "Please be brief and fix the menu", "Be quiet now",
    "Be sure to save", "Be kind", "You are close", "You are here", "You are doing fine",
    "You're nearly there", "You're done", "You're welcome", "Switch to fullscreen",
    "Switch to windowed mode", "Switch to the next tab", "Use the producer screen",
    "Use the mouse", "Use an atlas", "As the game loads, show progress", "As usual, test this",
    "As the sun sets, fade out", "Switch to implementer.py", "You are the implementer?",
    "    Be the implementer", "Switch to implementer.py: file not found", "Read: check this",
    "You are the Organization Manager?", "Switch to Organization Manager.md",
]


@pytest.mark.parametrize("adapter_type", [claude_hook.Adapter, codex_hook.Adapter])
def test_prompt_table(tmp_path, monkeypatch, adapter_type):
    from pipeline import session_hook

    titles = {**TITLES, "role-lead": "Lead", "role-implementer": "Implementer", "role-tester": "Tester"}
    docs = [dict(type="role", id=key, frontmatter={"title": title}) for key, title in titles.items()]
    monkeypatch.setattr("pipeline.role_injection_export.discover_active_docs", lambda path: docs)
    monkeypatch.setattr(session_hook, "load_workflow_steps", lambda *a, **kw: list(titles))
    adapter = adapter_type(SimpleNamespace(org=None, data_dir=tmp_path, knowledge_dir=None, launcher=None))

    def harness(command, *args):
        if command == "show":
            return {"ok": False}
        task = next(arg[7:] for arg in args if arg.startswith("--task="))
        result = session_hook._best_role(task, tmp_path, "test", team=None)
        return dict(result, role_id=result["suggested_role"], suggestion_confidence=1, pack_text="pack",
                    requested_roles=bool(result.get("role_problem")), role_suggestion_note=result.get("role_problem"))

    monkeypatch.setattr(adapter, "harness", harness)
    monkeypatch.setattr(adapter, "watch", lambda *a: {})
    monkeypatch.setattr(adapter, "limits", lambda *a: {"role_id": "before"})
    monkeypatch.setattr(adapter, "change_role", lambda key, state, role: role)
    examples = {
        MANAGER: ["Start as the Organization Manager", "Start as org manager", "act as orgnaizational manger",
                  "be the orginization manager", "be the organisation manager"],
        "role-producer": ["start as the producer", "you should be the producer", "I need you to be producer",
                          "I want the producer now", "as the producer, do this", "take the role of producer",
                          "go back to being the producer", "can you be the producer again?",
                          "change your role to producer", "make yourself the producer",
                          "let's start with you as producer", "Be the producer instead of reviewer"],
        "role-qa-tester": ["start this chat as the QA tester", "QA role please", "switch to QA and run the tests",
                           "Begin a session off as QA", "open the chat as QA", "move back to QA", "work as QA"],
        "role-character": ["hey, be the 3d charcter artist", "become character artist", "you'll be character artist"],
        "role-tester": ["Use the role of Tester", "Be the implementer, actually be the tester"],
        None: ORDINARY,
    }
    for expected, messages in examples.items():
        for i, message in enumerate(messages):
            key = f"chat-{expected}-{i}"
            event = dict(session_id=key, cwd=str(tmp_path), hook_event_name="UserPromptSubmit", prompt=message)
            for _ in range(2):
                reply = adapter.prompt(event)
                assert adapter.load(key).get("requested_role") == expected, (message, reply)
                assert "No available role" not in str(reply), message
                if expected is None:
                    assert not manager_session.named(message)


def test_conflicting_names():
    titles = {"role-a": "Implementer", "role-b": "Tester", "role-c": "Artist"}
    assert named_role.assignment("Artist, draw a cat", titles)[0] == "role-c"
    role, reason = named_role.assignment("Be the implementer and be the tester", titles)
    assert not role and "role-a" in reason and "role-b" in reason
    assert named_role.assignment("Take the role of astronaut", titles)[1]
    assert named_role.assignment("As the astronaut role", titles)[1]
    assert named_role.mentions("have the producer inspect this", "producer")
    assert not named_role.mentions("have the producer screen fixed", "producer")
    assert named_role.assignment("Read: check this", {"role-lead": "Lead"}) == (None, None)
    assert named_role.next_task("chat", {"tasks": 1}, {"studio_project": "test"}, "role-b")
    assert not named_role.next_task("chat", {"tasks": 1}, {"studio_project": "test", "managed": True}, "role-b")


@pytest.mark.parametrize("message", [
    "Switch to implementer.py", "You are the implementer?", "    Be the implementer",
    "Switch to implementer.py: file not found", "Log:\nBe the implementer",
])
def test_no_edit_role_on_admission(host, message):
    host.prompt(message)
    assert host.session()["role_id"] != "role-implementer"
    host.prompt(message)
    assert host.session()["role_id"] != "role-implementer"


def test_ordinary_be_request_can_start_a_task(host):
    host.prompt("Review the login form")
    adapter = host.adapter()

    command = adapter.command("new-task", "--session", SESSION, '--task "Please be brief and fix the menu"')
    assert host.policy("Bash", command=command)[0] != "deny"


@pytest.mark.parametrize("adapter_type", [claude_hook.Adapter, codex_hook.Adapter])
def test_template_specialists(studio, monkeypatch, tmp_path, adapter_type):
    from test_team_admission import _document
    from test_needless_codes import decision
    from pipeline import session_hook

    root, project, assigned = studio
    monkeypatch.setattr(claude_hook, "find_code_root", lambda: root)
    org = root / "orgs/game"
    knowledge = org / "knowledge"
    manifest = yaml.safe_load((org / "org.yaml").read_text(encoding="utf-8"))
    artists = {"role-3d-character-artist": ["Characters/"], "role-3d-environment-artist": ["World/"]}
    for role in artists:
        _document(knowledge, role, "role", title=role[5:].replace("-", " ").title(),
                  required_ids=["policy-assigned-paths"])
    _document(knowledge, "role-writer", "role", title="Technical Writer", forbidden=["edit-code"])
    manifest["active_roles"].extend([*artists, "role-writer"])
    (org / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _document(knowledge, "game-delivery", "workflow", steps=session_hook.STUDIO_STEPS, ticket_roles=artists,
              docs_editors={"game-dev-studio": ["role-writer", "role-producer"]})
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    adapter = adapter_type(SimpleNamespace(org="game", data_dir=None, knowledge_dir=None, launcher=None))
    adapter.root = tmp_path / "drafts"
    event = dict(session_id="chat", cwd=str(assigned), hook_event_name="UserPromptSubmit")
    first = adapter.prompt(dict(event, prompt="be the 3d charcter artist"))
    limits = adapter.limits("chat", adapter.load("chat"))
    assert limits["role_id"] == "role-3d-character-artist", first
    names = next(line for line in first["hookSpecificOutput"]["additionalContext"].splitlines()
                 if "Roles that the user can name:" in line)
    assert all(name in names for name in ("3D Character Artist", "Technical Writer", "Organization Manager"))
    assert "Implementer" not in names
    assert limits["studio_mode"] == "ticket" and not limits.get("assigned_paths")
    assert decision(adapter, adapter.command("assign --session chat --paths Characters/")) == "ask"
    assert decision(adapter, adapter.command("assign --session chat --paths World/")) == "deny"
    adapter.prompt(dict(event, prompt="Switch to environment artist"))
    assert adapter.load("chat")["role"] == "role-3d-environment-artist"
    assert "role-3d-character-artist" in adapter.role(SimpleNamespace(session="chat", role="role-3d-character-artist"))
    before = adapter.load("chat")
    for name in ("Artist", "Astronaut", "Implementer"):
        command = adapter.command(f'role --session chat --role "{name}"')
        assert decision(adapter, command) == "deny"
        with pytest.raises(claude_hook.HookError) as error:
            adapter.role(SimpleNamespace(session="chat", role=name))
        assert "role-implementer" not in str(error.value)
        if name == "Artist":
            assert all(role in str(error.value) for role in artists)
        assert adapter.load("chat") == before
    assert decision(adapter, adapter.command('role --session chat --role "Gameplay Engineer"')) == "run"
    adapter.role(SimpleNamespace(session="chat", role="Gameplay Enginer"))
    assert adapter.load("chat")["role"] == "role-gameplay-engineer"
    adapter.prompt(dict(event, prompt="Switch to technical writer"))
    assert adapter.load("chat")["role"] == "role-writer"
    adapter.prompt(dict(event, prompt="Switch to gameplay engineer"))
    adapter.prompt(dict(event, prompt="you're right, go ahead"))
    args = SimpleNamespace(session="chat", task="you're right, go ahead", event="new-task", provider_exception=None)
    state = adapter.load("chat")
    assert adapter._preview(args, state, adapter.limits("chat", state))["role_id"] == "role-gameplay-engineer"
    adapter.new_task(args)
    assert adapter.load("chat")["role"] == "role-gameplay-engineer"
    args.task = "Be the QA tester"
    adapter.new_task(args)
    assert adapter.load("chat")["role"] == "role-qa-tester"


def test_capital_letters_choose_the_same_role():
    from pathlib import Path

    from pipeline.session_hook import suggest_role

    knowledge = Path(__file__).resolve().parents[3] / "knowledge"
    task = "Run pytest acceptance checks and verify there are no regressions"
    assert suggest_role(task.upper() + "!!!", knowledge)["suggested_role"] == suggest_role(task, knowledge)["suggested_role"]
