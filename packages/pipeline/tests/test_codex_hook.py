"""What the Codex hook adapter does differently from Claude Code's. No CLI is needed."""
import argparse
import io
import json
import os
from pathlib import Path
import sys

from pipeline import claude_hook, codex_hook, codex_plugin, session_hook
import pytest

ROOT = Path(__file__).resolve().parents[3]
SESSION = "01a2caef-5f9c-7080-b642-8d7931810b5a"
AGENT = "01a2caef-60ff-7ce0-8523-650e9e85fcdb"


@pytest.fixture
def fire(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    monkeypatch.setenv("CODEX_THREAD_ID", "")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "another"))  # Left over from Claude Code.
    monkeypatch.chdir(project)

    def send(name, **changes):
        event = {"session_id": SESSION, "cwd": str(project), "hook_event_name": name, **changes}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(event).encode())))
        capsys.readouterr()
        assert codex_hook.main([f"--data-dir={tmp_path / 'data'}", f"--knowledge-dir={ROOT / 'knowledge'}", name]) == 0
        return json.loads(capsys.readouterr().out)
    send.project, send.data = project, tmp_path / "data"
    return send


def _saved(fire, key=SESSION):
    return json.loads((fire.data / "codex-sessions" / key / "state.json").read_text(encoding="utf-8"))


def _actions(fire, key=SESSION):
    files = (fire.data / "codex-sessions" / key / "actions").glob("*.json")
    return sorted((json.loads(path.read_text(encoding="utf-8")) for path in files), key=lambda item: item.get("path", ""))


def test_the_session_is_admitted_for_openai_in_the_folder_codex_names(fire):
    reply = fire("UserPromptSubmit", prompt="Implement the login form")
    assert "RealityRode is active" in reply["hookSpecificOutput"]["additionalContext"]
    assert _saved(fire)["project"] == str(fire.project)
    record = json.loads((fire.data / "role-sessions" / f"{SESSION}.json").read_text(encoding="utf-8"))
    assert record["provider"] == "openai" and record["task"] == "Codex session"


def test_an_agents_instructions_do_not_change_its_parent(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    before = _saved(fire)
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    assert fire("UserPromptSubmit", agent_id=AGENT, agent_type="default", prompt="Review it") == {}
    assert _saved(fire) == before and _saved(fire, f"{SESSION}-{AGENT}")["parent"] == SESSION


def test_a_later_task_can_get_a_role_that_may_edit(fire, capsys):
    fire("UserPromptSubmit", prompt="Review the login form")
    assert _saved(fire)["role"] == "role-reviewer"
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}", "new-task",
                            f"--session={SESSION}", "--task=Rename the total function"]) == 0
    assert _saved(fire)["role"] == "role-implementer"
    # An agent belongs to the task that started it.
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    runs = {json.loads(path.read_text(encoding="utf-8"))["workflow_run_id"]
            for name in (f"{SESSION}-task-2", f"{SESSION}-{AGENT}") for path in [fire.data / "role-sessions" / f"{name}.json"]}
    assert runs == {f"{SESSION}-task-2"}


def test_the_user_hears_once_about_a_large_session(fire, monkeypatch):
    fire("UserPromptSubmit", prompt="Implement the login form")
    assert fire("Stop") == {}
    log = Path(os.environ["CODEX_HOME"]) / "sessions" / f"rollout-x-{SESSION}.jsonl"
    log.parent.mkdir(parents=True)
    usage = {"input_tokens": 160_000, "cached_input_tokens": 0, "output_tokens": 5, "reasoning_output_tokens": 0,
             "total_tokens": 160_005}
    events = [{"type": "session_meta", "payload": {"id": SESSION}},
              *({"type": "event_msg", "timestamp": "2026-12-31T00:00:00Z", "payload": payload} for payload in (
                  {"type": "task_started", "turn_id": "turn-1"},
                  {"type": "token_count", "info": {"total_token_usage": usage, "last_token_usage": usage}}))]
    log.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    assert "/compact" in fire("Stop")["systemMessage"]
    assert fire("Stop") == {}


def test_every_file_in_a_patch_is_recorded(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    text = ("*** Begin Patch\n*** Add File: a.py\n+*** Delete File: text.py\n*** Update File: old name.py\n*** Move to: new.py\n"
            "@@\n-x\n+y\n*** Delete File: gone.py\n*** End Patch")
    # Codex names the folder of the call in `cwd` and the project in `workspace_cwd`.
    call = {"tool_name": "apply_patch", "tool_input": {"command": text}, "tool_use_id": "one",
            "cwd": str(fire.project / "src"), "workspace_cwd": str(fire.project)}
    fire("PostToolUse", **call)
    fire("PostToolUse", **call)  # The same event can arrive twice.
    assert [item["path"] for item in _actions(fire)] == ["src/a.py", "src/gone.py", "src/new.py", "src/old name.py"]
    fire("PostToolUse", tool_name="Bash", tool_input={"command": "*** Add File: no.py"}, tool_use_id="two")
    assert {"tool": "Bash", "failed": False} in _actions(fire)


@pytest.mark.parametrize("session, thread", [
    (SESSION, SESSION), (f"{SESSION}-task-2", SESSION), (f"{SESSION}-{AGENT}", AGENT), ("something-else", None)])
def test_token_use_is_read_from_the_right_thread(tmp_path, monkeypatch, session, thread):
    monkeypatch.setenv("CODEX_THREAD_ID", "left-over")
    monkeypatch.setattr(session_hook, "main", lambda argv: print(json.dumps({"thread": os.environ.get("CODEX_THREAD_ID")})))
    adapter = codex_hook.Adapter(argparse.Namespace(org=None, data_dir=tmp_path, knowledge_dir=None, launcher=None))
    assert adapter.harness("show", f"--session={session}") == {"thread": thread}


def test_setup_replaces_only_its_own_folder(tmp_path):
    folder, launcher = tmp_path / "codex-plugin", ["/a python", "-I", "/realityrode.py"]
    codex_plugin.build(folder, launcher)
    codex_plugin.build(folder, launcher)
    hooks = json.loads((folder / "plugins/realityrode/hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(hooks) == set(codex_hook.Adapter.events)
    assert hooks["Stop"][0]["hooks"][0]["command"] == "'/a python' -I /realityrode.py hook Stop"
    assert hooks["Stop"][0]["hooks"][0]["commandWindows"] == '"/a python" -I /realityrode.py hook Stop'
    (folder / codex_plugin._MARK).unlink()
    with pytest.raises(claude_hook.HookError, match="not created by this command"):
        codex_plugin.build(folder, launcher)


def test_setup_refuses_a_misplaced_organization():
    with pytest.raises(SystemExit):
        codex_plugin.setup(["--org=acme"], [])


def test_codex_shell_calls_are_noted():
    assert session_hook.map_tool_action("exec_command", "")[1] is True
