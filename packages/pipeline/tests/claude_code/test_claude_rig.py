"""Fast checks of the rig and the saved hook inputs. No CLI needed."""
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

from claude_rig import _environment, FakeApi, PINNED_VERSION, Request, text, tool

SAMPLES = sorted(Path(__file__).with_name("hook_inputs").glob("*.json"))


def _post(url, body):
    request = urllib.request.Request(url + "/v1/messages", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=10) as reply:
        return reply.read().decode()


def test_api_serves_scripted_replies_and_keeps_requests():
    with FakeApi(lambda request: [text("hello"), tool("Read", "t1", file_path="a")]) as api:
        plain = json.loads(_post(api.url, {"model": "m", "messages": [{"role": "user", "content": "line\n\"quoted\""}]}))
        stream = _post(api.url, {"model": "m", "stream": True, "messages": []})
    assert plain["stop_reason"] == "tool_use" and plain["content"][0]["text"] == "hello"
    assert stream.startswith("event: message_start\n") and stream.endswith('{"type": "message_stop"}\n\n')
    assert "line\n\"quoted\"" in api.requests[0].sent


def test_other_hosts_are_refused_and_recorded():
    with FakeApi(lambda request: []) as api:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": api.url, "https": api.url}))
        for url in ("http://example.invalid/", "https://example.invalid/"):
            with pytest.raises((urllib.error.URLError, OSError)):
                opener.open(url, timeout=10)
    assert api.outside == ["http://example.invalid/", "example.invalid:443"]


def test_caller_account_and_settings_do_not_reach_the_cli(space, monkeypatch):
    for name in ("ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USER_EMAIL", "PYTHONPATH"):
        monkeypatch.setenv(name, "from-the-caller")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-the-caller")
    env = _environment(space, "http://127.0.0.1:1", None)
    assert "from-the-caller" not in env.values()
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "CLAUDE_CONFIG_DIR", "TEMP", "TMP", "TMPDIR"):
        assert Path(env[name]).is_relative_to(space.root)


def test_request_finds_tool_results():
    request = Request({"messages": [{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "denied"}]}]})
    assert "denied" in request.result("t1")
    assert not request.has_result("t2")


def test_probe_can_answer_one_agent_type_only(space):
    space.add_probe("PreToolUse", {"answer": 1}, only_agent="reviewer")
    command = [space.hooks["PreToolUse"][0]["hooks"][0]["command"], *space.hooks["PreToolUse"][0]["hooks"][0]["args"]]
    outputs = [subprocess.run(command, input=json.dumps({"hook_event_name": "PreToolUse", **extra}), text=True,
                              capture_output=True, check=True, timeout=30).stdout
               for extra in ({}, {"agent_type": "other"}, {"agent_type": "reviewer"})]
    assert outputs[:2] == ["", ""] and json.loads(outputs[2]) == {"answer": 1}
    assert len(space.fired("PreToolUse")) == 3


def test_version_is_pinned_exactly():
    assert re.fullmatch(r"\d+\.\d+\.\d+", PINNED_VERSION)


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
def test_saved_hook_inputs_are_sanitized(path):
    raw = path.read_text(encoding="utf-8")
    sample = json.loads(raw)
    assert sample["hook_event_name"] == path.stem.split(".")[0]
    assert sample["session_id"] == "00000000-0000-4000-8000-000000000001"
    homes = set(re.findall(r"Users\\\\([^\\\"]+)", raw)) | set(re.findall(r"/(?:home|Users)/([^/\"]+)", raw))
    assert homes <= {"example"}
    assert "@" not in raw


def test_saved_hook_inputs_cover_each_event():
    assert {path.stem for path in SAMPLES} == {
        "SessionStart", "UserPromptSubmit", "UserPromptSubmit.agent-finished", "PreToolUse", "PreToolUse.subagent",
        "PostToolUse", "PostToolUse.subagent", "PostToolUseFailure", "SubagentStart", "SubagentStop", "Stop", "SessionEnd",
    }


def test_simultaneous_hooks_all_reach_the_log(space):
    """Parallel appends to one file can overwrite each other on Windows."""
    space.add_probe("PreToolUse")
    hook = space.hooks["PreToolUse"][0]["hooks"][0]
    count = 24
    running = [subprocess.Popen([hook["command"], *hook["args"]], stdin=subprocess.PIPE, text=True) for _ in range(count)]
    # Release them together. Each one waits for its input.
    for number, process in enumerate(running):
        process.stdin.write(json.dumps({"hook_event_name": "PreToolUse", "tool_use_id": str(number)}))
    for process in running:
        process.stdin.close()
    assert [process.wait(timeout=30) for process in running] == [0] * count
    assert {item["tool_use_id"] for item in space.fired("PreToolUse")} == {str(n) for n in range(count)}
