"""What the OpenCode hook adapter does differently from Claude Code's. No CLI is needed."""
import io
import json
from pathlib import Path
import sys

from pipeline import opencode_hook, opencode_plugin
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
    ("apply_patch", {"command": "*** Begin Patch\n*** Add File: b.py\n+x\n*** Delete File: c.py\n*** End Patch"}, {"b.py", "c.py"}),
])
def test_edited_files_are_recorded(fire, tool, values, paths):
    fire("UserPromptSubmit", prompt=IMPLEMENT)
    values = {**values, "file_path": str(fire.project / values["file_path"])} if "file_path" in values else values
    fire("PostToolUse", tool_name=tool, tool_use_id="call-1", tool_input=values)
    files = (fire.data / "opencode-sessions" / SESSION / "actions").glob("*.json")
    assert {json.loads(path.read_text(encoding="utf-8")).get("path") for path in files} == paths


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows has PowerShell as the default shell")
@pytest.mark.parametrize(("shell", "start"), [
    ("", "& 'C:/O''Brien x/"), (r"C:\Program Files\Git\bin\bash.exe", "'C:/O'\"'\"'Brien x/")])
def test_commands_fit_the_users_shell_on_windows(fire, monkeypatch, shell, start):
    monkeypatch.setenv("SHELL", shell)
    monkeypatch.setattr(sys, "executable", r"C:\O'Brien x\python.exe")
    path = Path(fire("UserPromptSubmit", prompt=IMPLEMENT)["context_file"])
    assert f"`{start}python.exe' " in path.read_text(encoding="utf-8")


def test_setup_keeps_a_file_that_someone_else_wrote(tmp_path):
    path = tmp_path / "realityrode.js"
    opencode_plugin.build(path, ["python", "a b.py"])
    opencode_plugin.build(path, ["python", "c.py"])
    assert '["python", "c.py"]' in path.read_text(encoding="utf-8")
    path.write_text("mine", encoding="utf-8")
    with pytest.raises(opencode_plugin.claude_hook.HookError, match="was not created"):
        opencode_plugin.build(path, ["python"])
    assert path.read_text(encoding="utf-8") == "mine"
