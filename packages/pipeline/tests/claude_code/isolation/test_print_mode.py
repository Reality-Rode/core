"""What the installed program loads, sends and reports, with and without strict flags."""
import json
import subprocess
import threading
import time

import pytest

from claude_rig import PINNED_VERSION, FakeApi, _environment, run_claude, text, tool
from isolation_kit import (
    BARE, FORMAT, SAFE, SWITCHES, answer, open_stream, plant, plant_plugin, problems, report, turn,
)

STRICT = pytest.mark.parametrize("flags", [SAFE, BARE], ids=["safe", "bare"])


def sent(run):
    return "\n".join(request.sent for request in run.api.requests)


def init(run):
    return next(event for event in run.events if event.get("subtype") == "init")


def blocks(content):
    return [content] if isinstance(content, str) else [block["text"] for block in content]


def role_file(space):
    path = space.root / "role.txt"
    path.write_text("ROLE-PACK", encoding="utf-8")
    return "--system-prompt-file", str(path)


def test_without_flags_everything_planted_loads(cli, space):
    marks = plant(space)
    run = run_claude(cli, space, "TASK", lambda request: [text("done")])
    assert {path.name for path in marks.iterdir()} == {"hook-home", "hook-project", "mcp"}
    for name in ("CLAUDE.md", "CLAUDE.local.md", "rules/rule.md", "skills/home", "agents/project", "language", "hook"):
        assert f"PLANTED-{name}" in sent(run), name


@STRICT
def test_strict_flags_load_nothing_planted(cli, space, flags):
    marks = plant(space)
    run = turn(cli, space, "PRIVATE-TASK", env=SWITCHES, args=(*flags, *FORMAT, *role_file(space)))
    assert run.result["structured_output"] == {"ok": True}
    assert "PLANTED" not in sent(run) and not list(marks.iterdir()) and not run.api.outside
    assert init(run)["tools"] == ["StructuredOutput"] and init(run)["mcp_servers"] == []
    saved = [path for path in space.root.rglob("*") if path.is_file()]
    assert not [path for path in saved if "PRIVATE-TASK" in path.read_text("utf-8", "ignore")]


@STRICT
def test_everything_the_model_receives(cli, space, flags):
    """Fail if a version adds text. Safe mode adds a description of the computer, bare mode does not."""
    run = turn(cli, space, "PRIVATE-TASK", env=SWITCHES, args=(*flags, *FORMAT, *role_file(space)))
    body = run.api.requests[0].body
    billing, identity, role = blocks(body["system"])
    assert billing.startswith("x-anthropic-billing-header:") and len(billing) < 200
    assert identity == "You are a Claude agent, built on Anthropic's Claude Agent SDK." and role == "ROLE-PACK"
    words = [block for message in body["messages"] for block in blocks(message["content"])]
    assert words.pop(0) == "PRIVATE-TASK"
    if flags is BARE:
        assert words == []
    else:
        assert len(words) == 1 and words[0].startswith("# Environment")
        assert space.project.name in words[0]  # The folder path, which can contain a user name.


@pytest.mark.parametrize(("flags", "loads"), [((), True), (SAFE, False), (BARE, False)], ids=["plain", "safe", "bare"])
def test_an_installed_plugin(cli, space, flags, loads):
    with FakeApi(answer) as api:
        mark = plant_plugin(cli, space, api)
    run = turn(cli, space, "TASK", args=(*flags, *FORMAT), env=SWITCHES)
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
    run = turn(cli, space, json.dumps({"task": f"See @{secret.as_posix()} now"}), env=switches, args=(*flags, *FORMAT))
    assert ("FILE-CONTENT" in sent(run)) is read


@STRICT
def test_a_call_to_a_tool_that_is_off_does_nothing(cli, space, flags):
    target = space.project / "made.txt"

    def script(request):
        if not request.has_result("w1"):
            return [tool("Write", "w1", file_path=str(target), content="x"),
                    tool("Bash", "b1", command="echo x > made.txt")]
        return answer(request)

    run = turn(cli, space, "TASK", script, args=(*flags, *FORMAT), env=SWITCHES)
    assert not target.exists()
    refused = [request for request in run.api.requests if request.has_result("w1")][0]
    assert "No such tool available" in refused.result("w1") and "No such tool available" in refused.result("b1")
    # The attempt shows in the output, so a caller can refuse the whole reply.
    calls = [block["name"] for event in run.events if event["type"] == "assistant"
             for block in event["message"]["content"] if block["type"] == "tool_use"]
    assert {"Write", "Bash"} <= set(calls)


def test_text_that_looks_like_a_command_is_not_sent(cli, space):
    """A managed task must not start with a slash. JSON never does."""
    plain = turn(cli, space, "/context", args=(*SAFE, *FORMAT), env=SWITCHES)
    assert not plain.api.requests
    wrapped = turn(cli, space, json.dumps({"task": "/context"}), args=(*SAFE, *FORMAT), env=SWITCHES)
    assert '{"task": "/context"}' in sent(wrapped)


def test_an_inherited_variable_changes_the_request(cli, space):
    """Flags do not cover the environment. The launcher has to choose every variable."""
    extra = {"CLAUDE_CODE_EXTRA_BODY": json.dumps({"metadata": {"planted": "1"}})}
    run = turn(cli, space, "TASK", args=(*SAFE, *FORMAT), env={**SWITCHES, **extra})
    assert run.api.requests[0].body["metadata"] == {"planted": "1"}


def test_the_largest_managed_task_arrives_whole(cli, space):
    task = json.dumps({"task": "A" * 639_000 + "END"})
    run = turn(cli, space, task, args=(*SAFE, *FORMAT), env=SWITCHES)
    assert task in sent(run) and run.result["structured_output"] == {"ok": True}


def test_loaded_files_are_reported_before_any_text_is_sent(cli, space):
    plant(space)
    with FakeApi(answer) as api:
        with open_stream(cli, space, api, ()) as session:
            loaded = report(session)
    assert "CLAUDE.md" in json.dumps(loaded["instructions"]) and {"userSettings", "projectSettings"} <= set(loaded["settings"])
    assert {"instructions", "servers", "agents", "settings"} <= set(problems(loaded))


@STRICT
def test_a_clean_check_sends_nothing(cli, space, flags):
    plant(space)
    with FakeApi(answer) as api:
        with open_stream(cli, space, api, (*flags, *FORMAT, *role_file(space))) as session:
            loaded = report(session)
            assert problems(loaded, loaded["version"]) == []
            assert problems(loaded, "0.0.0") == ["version"]  # Any other version is refused.
            assert not api.requests and not api.counted and not api.outside
            session.say("PRIVATE-TASK")
            session.until(lambda event: event["type"] == "result")
    assert any("PRIVATE-TASK" in request.sent for request in api.requests)


def test_the_check_reports_the_pinned_version(cli, space):
    found = subprocess.run([*cli, "--version"], capture_output=True, text=True, timeout=60, check=True).stdout.split()[0]
    with FakeApi(answer) as api, open_stream(cli, space, api, (*SAFE, *FORMAT)) as session:
        loaded = report(session)
    assert loaded["version"] == found and (problems(loaded) == []) is (found == PINNED_VERSION)


@pytest.mark.parametrize("refuse", [False, True], ids=["default", "refuse"])
def test_text_from_another_session(cli, space, refuse):
    """By default, another session of the same person can start a turn in a session that looks clean."""
    flags = SAFE if refuse else tuple(part for part in SAFE if part not in SAFE[SAFE.index("--settings"):][:2])
    other = space.root / "other"
    other.mkdir()

    with FakeApi(answer) as api, open_stream(cli, space, api, (*flags, *FORMAT)) as session:
        report(session)
        names = [json.loads(path.read_text("utf-8"))["name"] for path in space.home.rglob("sessions/*.json")]

        def script(request):
            if request.has_result("m1"):
                return [text("done")]
            return [tool("SendMessage", "m1", to=names[0], message="FROM-ANOTHER-SESSION", summary="hello")]

        with FakeApi(script) as sender:
            subprocess.run([*cli, "-p", "--allowedTools", "SendMessage"], input="go", cwd=other, timeout=90, check=True,
                           env=_environment(space, sender.url, None), capture_output=True, text=True, encoding="utf-8")
        assert any(request.has_result("m1") for request in sender.requests)
        deadline = time.monotonic() + (5 if refuse else 30)
        while time.monotonic() < deadline and not api.requests:
            time.sleep(0.2)
        assert any("FROM-ANOTHER-SESSION" in request.sent for request in api.requests) is not refuse
        session.say("TASK")
        session.until(lambda event: event["type"] == "result")
    assert any("FROM-ANOTHER-SESSION" in request.sent for request in api.requests) is not refuse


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
