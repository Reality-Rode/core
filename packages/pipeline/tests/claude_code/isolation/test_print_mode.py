"""What `claude -p` loads, sends and reports, with and without strict flags."""
import json
import threading
import time

import pytest

from claude_rig import FakeApi, run_claude, text, tool
from isolation_kit import BARE, FORMAT, SAFE, SWITCHES, answer, open_stream, plant, plant_plugin, report


def sent(run):
    return "\n".join(request.sent for request in run.api.requests)


def init(run):
    return next(event for event in run.events if event.get("subtype") == "init")


def test_without_flags_everything_planted_loads(cli, space):
    marks = plant(space)
    run = run_claude(cli, space, "TASK", lambda request: [text("done")])
    assert {path.name for path in marks.iterdir()} == {"hook-home", "hook-project", "mcp"}
    for name in ("CLAUDE.md", "CLAUDE.local.md", "rules/rule.md", "skills/home", "agents/project", "language", "hook"):
        assert f"PLANTED-{name}" in sent(run), name


@pytest.mark.parametrize("flags", [SAFE, BARE], ids=["safe", "bare"])
def test_strict_flags_load_nothing_planted(cli, space, flags):
    marks = plant(space)
    role = space.root / "role.txt"
    role.write_text("ROLE-PACK", encoding="utf-8")
    run = run_claude(cli, space, "PRIVATE-TASK", answer, env=SWITCHES,
                     args=(*flags, *FORMAT, "--system-prompt-file", str(role)))
    assert run.result["structured_output"] == {"ok": True}
    assert "ROLE-PACK" in sent(run) and "PRIVATE-TASK" in sent(run)
    assert "PLANTED" not in sent(run) and not list(marks.iterdir()) and not run.api.outside
    assert init(run)["tools"] == ["StructuredOutput"] and init(run)["mcp_servers"] == []
    saved = [path for path in space.home.rglob("*") if path.is_file()]
    assert not [path for path in saved if "PRIVATE-TASK" in path.read_text("utf-8", "ignore")]


@pytest.mark.parametrize(("flags", "loads"), [((), True), (SAFE, False), (BARE, False)], ids=["plain", "safe", "bare"])
def test_an_installed_plugin(cli, space, flags, loads):
    with FakeApi(answer) as api:
        mark = plant_plugin(cli, space, api)
    run = run_claude(cli, space, "TASK", answer, args=(*flags, *FORMAT), env=SWITCHES)
    assert mark.exists() is loads
    assert any(item["name"] == "planted" for item in init(run)["plugins"]) is loads
    # A plugin's skill can be listed too late for a short run, so only its absence is checked in the request.
    assert loads or "PLANTED-plugin" not in sent(run)


@pytest.mark.parametrize(("flags", "switches", "read"), [(SAFE, {}, True), (SAFE, SWITCHES, False), (BARE, {}, False)],
                         ids=["safe", "safe-with-switch", "bare"])
def test_a_file_named_in_the_text(cli, space, flags, switches, read):
    """Safe mode still replaces @path with the file, with every tool off."""
    secret = space.root / "private.txt"
    secret.write_text("FILE-CONTENT", encoding="utf-8")
    run = run_claude(cli, space, json.dumps({"task": f"See @{secret.as_posix()} now"}), answer, env=switches,
                     args=(*flags, *FORMAT))
    assert ("FILE-CONTENT" in sent(run)) is read


def test_a_call_to_a_tool_that_is_off_does_nothing(cli, space):
    target = space.project / "made.txt"

    def script(request):
        if not request.has_result("w1"):
            return [tool("Write", "w1", file_path=str(target), content="x"), tool("Bash", "b1", command="echo x > made.txt")]
        return answer(request)

    run = run_claude(cli, space, "TASK", script, args=(*SAFE, *FORMAT), env=SWITCHES)
    assert not target.exists()
    refused = [request for request in run.api.requests if request.has_result("w1")][0]
    assert "No such tool available" in refused.result("w1") and "No such tool available" in refused.result("b1")
    # The attempt shows in the output, so a caller can refuse the whole reply.
    calls = [block["name"] for event in run.events if event["type"] == "assistant"
             for block in event["message"]["content"] if block["type"] == "tool_use"]
    assert {"Write", "Bash"} <= set(calls)


def test_text_that_looks_like_a_command_is_not_sent(cli, space):
    """A managed task must not start with a slash. JSON never does."""
    bare = run_claude(cli, space, "/context", answer, args=(*SAFE, *FORMAT), env=SWITCHES)
    assert not bare.api.requests
    wrapped = run_claude(cli, space, json.dumps({"task": "/context"}), answer, args=(*SAFE, *FORMAT), env=SWITCHES)
    assert '{"task": "/context"}' in sent(wrapped)


def test_an_inherited_variable_changes_the_request(cli, space):
    """Flags do not cover the environment. The launcher has to choose every variable."""
    extra = {"CLAUDE_CODE_EXTRA_BODY": json.dumps({"metadata": {"planted": "1"}})}
    run = run_claude(cli, space, "TASK", answer, args=(*SAFE, *FORMAT), env={**SWITCHES, **extra})
    assert run.api.requests[0].body["metadata"] == {"planted": "1"}


def test_the_largest_managed_task_arrives_whole(cli, space):
    task = json.dumps({"task": "A" * 639_000 + "END"})
    run = run_claude(cli, space, task, answer, args=(*SAFE, *FORMAT), env=SWITCHES)
    assert task in sent(run) and run.result["structured_output"] == {"ok": True}


def test_the_report_names_the_version(cli, space):
    run = run_claude(cli, space, "TASK", answer, args=(*SAFE, *FORMAT), env=SWITCHES)
    version = init(run)["claude_code_version"]
    assert run.api.requests[0].sent.count(f"cc_version={version}") == 1


def test_loaded_files_can_be_checked_before_any_text_is_sent(cli, space):
    plant(space)
    with FakeApi(answer) as api:
        with open_stream(cli, space, api, ()) as session:
            loaded = report(session)
        assert "CLAUDE.md" in json.dumps(loaded["instructions"]) and loaded["servers"] and loaded["agents"]
        assert {"userSettings", "projectSettings"} <= set(loaded["settings"])
        with open_stream(cli, space, api, (*SAFE, *FORMAT)) as session:
            assert report(session) == dict.fromkeys(("instructions", "servers", "server_tools", "agents", "settings"), [])
            assert not api.requests  # Nothing has left yet.
            session.say("PRIVATE-TASK")
            reply = session.until(lambda event: event["type"] == "result")
        assert reply["structured_output"] == {"ok": True}
        assert any("PRIVATE-TASK" in request.sent for request in api.requests)


def test_a_cancelled_session_ends_without_a_result(cli, space):
    started, release = threading.Event(), threading.Event()

    def script(request):
        started.set()
        release.wait(30)
        return answer(request)

    with FakeApi(script) as api:
        try:
            with open_stream(cli, space, api, (*SAFE, *FORMAT)) as session:
                session.say("TASK")
                assert started.wait(60)
                begun = time.monotonic()
            assert session.process.poll() is not None and time.monotonic() - begun < 10
        finally:
            release.set()
        count = len(api.requests)
        time.sleep(1)
        assert len(api.requests) == count  # Nothing retries after the end.
