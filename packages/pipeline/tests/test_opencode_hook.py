"""What the OpenCode hook adapter does differently from Claude Code's. No CLI is needed."""
import io
import json
from pathlib import Path
import sys
import time

from pipeline import claude_usage, opencode_hook, opencode_plugin
import pytest

ROOT = Path(__file__).resolve().parents[3]
SESSION = "ses_0a1b2c3d4e5fABCDEFGHIJKLMN"
AGENT = "ses_0a1b2c3d4e60ABCDEFGHIJKLMN"
IMPLEMENT = "Implement the login form"


@pytest.fixture
def fire(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "another"))  # Left over from Claude Code.
    monkeypatch.chdir(project)
    options = [f"--data-dir={tmp_path / 'data'}", f"--knowledge-dir={ROOT / 'knowledge'}"]

    def send(name, **changes):
        event = {"session_id": SESSION, "cwd": str(project), "hook_event_name": name, **changes}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(event).encode())))
        capsys.readouterr()
        assert opencode_hook.main([*options, name]) == 0
        return json.loads(capsys.readouterr().out)
    send.project, send.data, send.options = project, tmp_path / "data", options
    return send


def _saved(fire, key=SESSION):
    return json.loads((fire.data / "opencode-sessions" / key / "state.json").read_text(encoding="utf-8"))


def _record(fire, key=SESSION):
    return json.loads((fire.data / "role-sessions" / f"{key}.json").read_text(encoding="utf-8"))


def test_the_plugin_gets_a_file_with_the_context(fire):
    reply = fire("UserPromptSubmit", prompt=IMPLEMENT, provider="xai")
    assert "hookSpecificOutput" not in reply
    assert "RealityRode is active" in Path(reply["context_file"]).read_text(encoding="utf-8")
    assert _saved(fire)["project"] == str(fire.project)
    assert _record(fire)["provider"] == "xai" and _record(fire)["task"] == "OpenCode session"
    # A later message with another model still gets the file, and keeps the role and provider.
    again = fire("UserPromptSubmit", prompt="Review the diff", provider="openai")
    assert again["context_file"] == reply["context_file"]
    assert _record(fire)["provider"] == "xai" and _saved(fire)["role"] == "role-implementer"


def test_a_greeting_does_not_fix_the_role(fire):
    fire("UserPromptSubmit", prompt="hi")
    assert _saved(fire)["role"] == "role-planner"
    reply = fire("UserPromptSubmit", prompt="Fix the total function in old.py")
    assert _saved(fire)["role"] == "role-implementer"
    assert "Role: role-implementer" in Path(reply["context_file"]).read_text(encoding="utf-8")


def test_quotes_from_the_run_command_do_not_change_the_role(fire):
    fire("UserPromptSubmit", prompt=f'"{IMPLEMENT}"')
    quoted = _saved(fire)["role"]
    fire("UserPromptSubmit", session_id=AGENT, prompt=IMPLEMENT)
    assert quoted == _saved(fire, AGENT)["role"] == "role-implementer"


def test_an_agent_gets_its_own_context_and_record(fire):
    main = fire("UserPromptSubmit", prompt=IMPLEMENT)
    agent = fire("SubagentStart", agent_id=AGENT, agent_type="general", provider="openai")
    assert agent["context_file"] != main["context_file"]
    key = f"{SESSION}-{AGENT}"
    assert _record(fire, key)["provider"] == "openai" and _record(fire, key)["workflow_run_id"] == SESSION


def test_a_new_role_replaces_the_context_and_keeps_the_provider(fire):
    path = Path(fire("UserPromptSubmit", prompt=IMPLEMENT, provider="xai")["context_file"])
    before = path.read_text(encoding="utf-8")
    assert opencode_hook.main([*fire.options, "role", f"--session={SESSION}", "--role=role-reviewer"]) == 0
    after = path.read_text(encoding="utf-8")
    assert after != before and after.count("RealityRode is active") == 1
    assert _saved(fire)["role"] == "role-reviewer" and _record(fire)["provider"] == "xai"


def test_a_later_task_can_get_a_role_that_may_edit(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    assert _saved(fire)["role"] == "role-reviewer"
    assert opencode_hook.main([*fire.options, "new-task", f"--session={SESSION}", "--task=Rename the total function"]) == 0
    assert _saved(fire)["role"] == "role-implementer"


def test_the_check_ignores_the_project_of_another_application(fire, capsys):
    fire("SessionStart", source="startup")
    fire.project.parent.joinpath("another").mkdir()
    opencode_plugin.doctor([*fire.options, "--json"], [sys.executable, str(ROOT / "integrations" / "opencode" / "realityrode.py")])
    [project] = [item for item in json.loads(capsys.readouterr().out)["checks"] if item["name"] == "Project"]
    assert project["detail"] == str(fire.project)


@pytest.mark.parametrize(("tool", "values", "paths"), [
    ("Edit", {"file_path": "src/a.py"}, {"src/a.py"}),
    ("apply_patch", {"command": "*** Begin Patch\n*** Add File:b.py\n+x\n*** Delete File: c.py\n*** End Patch"}, {"b.py", "c.py"}),
])
def test_edited_files_are_recorded(fire, tool, values, paths):
    fire("UserPromptSubmit", prompt=IMPLEMENT)
    values = {**values, "file_path": str(fire.project / values["file_path"])} if "file_path" in values else values
    fire("PostToolUse", tool_name=tool, tool_use_id="call-1", tool_input=values)
    files = (fire.data / "opencode-sessions" / SESSION / "actions").glob("*.json")
    assert {json.loads(path.read_text(encoding="utf-8")).get("path") for path in files} == paths


def _refusal(fire, tool, **values):
    reply = fire("PreToolUse", tool_name=tool, tool_input=values).get("hookSpecificOutput") or {}
    assert reply.get("permissionDecision") in (None, "deny")  # The plugin knows no other answer.
    return reply.get("permissionDecisionReason")


def _patch(*lines):
    return {"command": "\n".join(["*** Begin Patch", *lines, "*** End Patch"])}


def _limit(fire, **values):
    path = fire.data / "role-sessions" / f"{SESSION}.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **values}), encoding="utf-8")


def test_a_reviewer_cannot_edit(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    for call in (("Edit", {"file_path": "a.py"}), ("Write", {"file_path": "a.py"}), ("apply_patch", _patch("*** Add File:a.py", "+x"))):
        assert "may not edit files" in _refusal(fire, call[0], **call[1])
    assert _refusal(fire, "Bash", command="git status") is None
    assert _refusal(fire, "realityrode-knowledge_search", command=None) is None
    assert "does not know whether" in _refusal(fire, "other_write_it")


def test_the_user_allows_a_command_in_a_message(fire):
    path = fire("UserPromptSubmit", prompt="Review the login form")["context_file"]
    assert "only reads" in _refusal(fire, "Bash", command="make test")
    reason = _refusal(fire, "Bash", command="make test")
    code = reason.split("`allow ")[1][:8]
    # `opencode run` puts the message in quotes.
    reply = fire("UserPromptSubmit", prompt=f'"allow {code}"')
    assert "gave that permission" in reply["hookSpecificOutput"]["additionalContext"] and reply["context_file"] == path
    assert _refusal(fire, "Bash", command="make test") is None
    assert _refusal(fire, "Bash", command="make other") and _refusal(fire, "Edit", file_path="a.py")
    assert opencode_hook.main([*fire.options, "new-task", f"--session={SESSION}", "--task=Review the menu"]) == 0
    assert "only reads" in _refusal(fire, "Bash", command="make test")


def test_every_file_needs_an_assigned_path(fire):
    fire("UserPromptSubmit", prompt=IMPLEMENT)
    assert _refusal(fire, "Edit", file_path="anywhere.py") is None
    _limit(fire, assigned_paths=["src/"])
    inside = ("*** Add File:src/a.py", "+x")
    assert _refusal(fire, "Edit", file_path=str(fire.project / "src" / "a.py")) is None
    assert _refusal(fire, "apply_patch", **_patch(*inside)) is None
    assert "may edit only" in _refusal(fire, "Write", file_path="b.py")
    for line in ("*** Add File:b.py", "*** Add File: b.py", "  *** Delete File:\tb.py", "*** Update File: src/../b.py"):
        assert "may edit only" in _refusal(fire, "apply_patch", **_patch(*inside, line, "+x")), line
    assert "may edit only" in _refusal(fire, "apply_patch", **_patch("*** Update File: src/a.py", "*** Move to:b.py", "@@", "-x", "+y"))
    assert "may edit only" in _refusal(fire, "apply_patch", **_patch("no file"))


def test_an_unadmitted_session_cannot_edit(fire):
    assert "not admitted" in _refusal(fire, "Edit", file_path="a.py")


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows has PowerShell as the default shell")
@pytest.mark.parametrize(("shell", "start"), [
    ("", "& 'C:/O''Brien x/"), (r"C:\Program Files\Git\bin\bash.exe", "'C:/O'\"'\"'Brien x/")])
def test_commands_fit_the_users_shell_on_windows(fire, monkeypatch, shell, start):
    monkeypatch.setenv("SHELL", shell)
    monkeypatch.setattr(sys, "executable", r"C:\O'Brien x\python.exe")
    path = Path(fire("UserPromptSubmit", prompt=IMPLEMENT)["context_file"])
    assert f"`{start}python.exe' " in path.read_text(encoding="utf-8")


def test_a_reply_counts_once_and_only_with_counts(fire):
    def reply(ident, **tokens):
        return {"id": ident, "at": 1.9e12, "model": "m", "provider": "xai",
                "tokens": {"input": 60, "output": 4, "reasoning": 3, "cache": {"read": 40, "write": 0}, **tokens}}

    fire("UserPromptSubmit", prompt=IMPLEMENT)
    empty = reply("msg_3", input=0, output=0, reasoning=0, cache={"read": 0, "write": 0})
    first = fire("Stop", usage=[reply("msg_1"), {**reply("msg_2"), "model": "@cf/a model+"}, empty, reply("msg_4", input=None), {"id": "msg_5"}])
    path = fire.data / "opencode-usage" / f"{SESSION}.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + '{"at": 1', encoding="utf-8")  # A write was cut off.
    assert first["usage_saved"] and fire("Stop", usage=[reply("msg_1"), reply("msg_6")])["usage_saved"]
    saved = claude_usage.requests(fire.data, SESSION)
    assert [(item["input"], item["cached"], item["output"], item["reasoning"]) for item in saved] == [(100, 40, 7, 3)] * 3
    assert {item["model"] for item in saved} == {"m", "@cf/a model+"}


def test_counts_that_cannot_be_saved_do_not_stop_the_event(fire):
    fire("UserPromptSubmit", prompt=IMPLEMENT)
    (fire.data / "opencode-usage").write_text("in the way", encoding="utf-8")
    counts = {"id": "msg_1", "at": 1.9e12, "model": "m", "provider": "xai",
              "tokens": {"input": 60, "output": 4, "reasoning": 3, "cache": {"read": 40, "write": 0}}}
    reply = fire("PostToolUse", tool_name="Edit", tool_use_id="one", tool_input={"file_path": "a.py"}, usage=[counts])
    assert "usage_saved" not in reply and "systemMessage" not in reply
    assert len(list((fire.data / "opencode-sessions" / SESSION / "actions").glob("*.json"))) == 1


def test_each_role_has_an_agent():
    agents = opencode_plugin.agents(None)
    roles = opencode_plugin.claude_agents.active_roles(None)
    assert {opencode_plugin.claude_agents.role_of(name) for name in agents} == set(roles)
    assert agents["rr-reviewer"]["permission"] == {"edit": "deny"} and "permission" not in agents["rr-implementer"]
    assert "`role-reviewer`" in agents["rr-reviewer"]["prompt"] and "model" not in agents["rr-reviewer"]


def test_setup_keeps_a_file_that_someone_else_wrote(tmp_path):
    path = tmp_path / "realityrode.js"
    opencode_plugin.build(path, ["python", "a b.py"])
    opencode_plugin.build(path, ["python", "c.py"])
    assert '["python", "c.py"]' in path.read_text(encoding="utf-8")
    path.write_text("mine", encoding="utf-8")
    with pytest.raises(opencode_plugin.claude_hook.HookError, match="was not created"):
        opencode_plugin.build(path, ["python"])
    assert path.read_text(encoding="utf-8") == "mine"


def test_a_compaction_ends_the_warning(fire):
    def call(number, size, **changes):
        reply = {"id": f"msg_{number}", "at": time.time() * 1000, "model": "m", "provider": "xai", **changes,
                 "tokens": {"input": size, "output": 4, "reasoning": 0, "cache": {"read": 0, "write": 0}}}
        return fire("PostToolUse", tool_name="Bash", tool_use_id=f"call-{number}", tool_input={"command": "ls"}, usage=[reply])

    fire("UserPromptSubmit", prompt=IMPLEMENT)
    assert "Save your progress" in call(1, 120_000)["systemMessage"]
    assert "/compact" in call(2, 195_000)["systemMessage"]
    fire("SessionStart", source="compact")
    assert _record(fire)["watchdog"]["verdict"] == "ok"
    assert "systemMessage" not in call(3, 20_000) and _saved(fire)["warned"] == "ok"
    assert _record(fire)["watchdog"]["verdict"] == "ok"


def test_the_next_task_uses_the_latest_provider(fire):
    fire("UserPromptSubmit", prompt=IMPLEMENT, provider="xai")
    fire("UserPromptSubmit", prompt="Go on", provider="openai")
    assert opencode_hook.main([*fire.options, "new-task", f"--session={SESSION}", "--task=Review the diff"]) == 0
    assert _record(fire)["provider"] == "xai" and _record(fire, f"{SESSION}-task-2")["provider"] == "openai"
