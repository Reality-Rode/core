"""Token use from the real CLI: its telemetry, its result and the watchdog warning. See README.md for how to run these."""
import json
import threading

from claude_rig import run_claude, text, tool
import pytest

from pipeline import claude_receiver, claude_usage
from test_claude_hook_cli import ENV, _install


def _used(plain, read, short, long, output):
    return {"input_tokens": plain, "cache_read_input_tokens": read, "cache_creation_input_tokens": short + long,
            "cache_creation": {"ephemeral_5m_input_tokens": short, "ephemeral_1h_input_tokens": long}, "output_tokens": output}


@pytest.fixture
def receiver(tmp_path):
    with claude_receiver.Receiver(tmp_path / "data", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def test_telemetry_and_the_result_agree(cli, space, receiver):
    def script(request):
        if "CHILD" in json.dumps(request.body["messages"][0]):
            return [text("child")], _used(7, 0, 50, 0, 3)
        if request.has_result("agent"):
            return [text("done")], _used(20, 1000, 0, 30, 5)
        return [tool("Agent", "agent", description="x", prompt="CHILD", subagent_type="general-purpose", model="haiku")], \
            _used(100, 0, 900, 100, 10)

    space.add_probe("SubagentStart")
    run = run_claude(cli, space, "SECRET prompt", script, env=claude_usage.settings(receiver.server_port))
    assert run.returncode == 0 and run.api.outside == [], run.stderr
    session = run.result["session_id"]
    [file] = claude_usage.folder(receiver.data).iterdir()
    assert "SECRET" not in file.read_text(encoding="utf-8")
    saved = claude_usage.requests(receiver.data, session)
    [child] = [item for item in saved if item["agent"]]
    assert child["agent"] == space.fired("SubagentStart")[0]["agent_id"]
    assert {name: child[name] for name in ("input", "cache_write_5m", "output")} == {"input": 57, "cache_write_5m": 50, "output": 3}
    first = saved[0]
    assert {name: first[name] for name in ("input", "cached", "cache_write_5m", "cache_write_1h", "output")} == {
        "input": 1100, "cached": 0, "cache_write_5m": 900, "cache_write_1h": 100, "output": 10}
    assert all(item["provider"] == "anthropic" and item["conversation"] for item in saved)

    claude_usage.save_result(receiver.data, run.result)
    result = json.loads((claude_usage.folder(receiver.data) / f"{session}.result.json").read_text(encoding="utf-8"))["models"]
    for name in ("input", "cached", "cache_write_5m", "cache_write_1h", "output"):
        assert sum(item[name] for item in result) == sum(item[name] for item in saved), name


def test_a_large_conversation_warns_claude_during_the_task(cli, space, tmp_path, receiver):
    """The warning depends on how soon Claude Code exports, so the script works for a few seconds."""
    assert _install(space, tmp_path) == receiver.data

    def script(request):
        done = sum(request.has_result(f"wait{number}") for number in range(10))
        if done == 10 or "RealityRode watchdog" in request.sent:
            return [text("done")], _used(110_000, 0, 0, 0, 1)
        command = f"sleep 2; echo {done}"
        return [tool("Bash", f"wait{done}", command=command, description="wait")], _used(110_000, 0, 0, 0, 1)

    run = run_claude(cli, space, "Implement the login form", script, args=("--permission-mode", "bypassPermissions"),
                     env={**ENV, **claude_usage.settings(receiver.server_port)})
    assert run.returncode == 0 and run.reached_model("RealityRode watchdog"), run.stderr
    [state] = [json.loads(path.read_text(encoding="utf-8")) for path in (receiver.data / "role-sessions").glob("*.json")]
    assert state["meter"] == {"source": "claude-code", "id": run.result["session_id"]}
    assert state["watchdog"]["verdict"] == "warn"
