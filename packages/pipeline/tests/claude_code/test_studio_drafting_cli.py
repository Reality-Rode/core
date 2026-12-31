"""Studio drafting through the real CLI, offline, with settings planted to interfere."""
import contextlib
import json
import subprocess
import sys
import time

import pytest

import claude_rig
from claude_rig import DUMMY_KEY, FakeApi, text, tool
from pipeline.studio_providers.claude_cli import _SWITCHES, ClaudeCli

SCHEMA = {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"],
          "additionalProperties": False}


def answer(request):
    return [text("done")] if request.has_result("s1") else [tool("StructuredOutput", "s1", summary="A draft")]


def connect(cli, space, url, **changes):
    environment = {**claude_rig._environment(space, url, None), **_SWITCHES, "CLAUDE_CODE_MAX_RETRIES": "0", **changes}
    program = claude_rig.Path(cli[0])
    return ClaudeCli(find=lambda: program, environment=lambda: {k: v for k, v in environment.items() if v})


def draft(connection, **changes):
    state = connection.status()
    assert state["states"]["signed_in"], state
    return connection.run_turn(**{
        "model": "sonnet", "expected_revision": connection.revision, "role_pack": "ROLE-PACK",
        "task_input": "PRIVATE-TASK", "output_schema": SCHEMA, "validate_result": lambda value: value,
        "timeout_seconds": 60, **changes})


def plant(space):
    """Instructions, a hook and an MCP server that would show up if anything were loaded."""
    settings = space.home / ".claude"
    settings.mkdir()
    (settings / "CLAUDE.md").write_text("PLANTED-INSTRUCTIONS", encoding="utf-8")
    (settings / "output-styles").mkdir()
    (settings / "output-styles" / "mine.md").write_text("---\nname: mine\ndescription: d\n---\nPLANTED-STYLE", encoding="utf-8")
    marker = space.root / "hook-ran"
    hook = {"type": "command", "command": sys.executable, "args": ["-c", f"open({str(marker)!r},'w');print('PLANTED-HOOK')"]}
    (settings / "settings.json").write_text(json.dumps({"language": "PLANTED-LANGUAGE", "outputStyle": "mine", "hooks": {
        event: [{"hooks": [hook]}] for event in ("SessionStart", "UserPromptSubmit", "Stop")}}), encoding="utf-8")
    (settings / ".claude.json").write_text(json.dumps({"mcpServers": {
        "planted": {"command": sys.executable, "args": ["-c", f"open({str(marker)!r},'w')"]}}}), encoding="utf-8")
    return marker


def test_a_draft_ignores_planted_settings(cli, space):
    marker = plant(space)
    with FakeApi(answer) as api:
        connection = connect(cli, space, api.url)
        assert connection.status()["billing"] == "api"  # The rig signs in with a dummy key.
        reply = draft(connection)
    assert reply["result"] == {"summary": "A draft"} and reply["usage"]["status"] == "available"
    assert not marker.exists() and not api.errors
    sent = "\n".join(request.sent for request in api.requests)
    assert "ROLE-PACK" in sent and "PRIVATE-TASK" in sent and "PLANTED" not in sent
    assert all(request.tool_names <= {"StructuredOutput", "DeferredToolPlaceholder"} for request in api.requests)
    assert not [path for path in (space.home / ".claude").rglob("*.jsonl") if "PRIVATE-TASK" in path.read_text("utf-8")]


def test_a_file_named_in_the_text_is_not_read(cli, space):
    secret = space.root / "private.txt"
    secret.write_text("FILE-CONTENT", encoding="utf-8")
    task = json.dumps({"prompt": f"Summarize @{secret.as_posix()} please"})
    with FakeApi(answer) as api:
        draft(connect(cli, space, api.url), task_input=task)
    sent = "\n".join(request.sent for request in api.requests)
    assert task in sent and "FILE-CONTENT" not in sent


def test_another_session_cannot_add_text_to_a_draft(cli, space):
    other, sender_requests = space.root / "other", []
    other.mkdir()

    def interrupted(request):
        if not sender_requests:
            deadline = time.monotonic() + 20
            while not (found := list(space.home.rglob("sessions/*.json"))) and time.monotonic() < deadline:
                time.sleep(0.1)
            name = json.loads(found[0].read_text("utf-8"))["name"]

            def send(request):
                if request.has_result("m1"):
                    return [text("done")]
                return [tool("SendMessage", "m1", to=name, message="FROM-ANOTHER-SESSION", summary="hello")]

            with FakeApi(send) as sender:
                subprocess.run([*cli, "-p", "--allowedTools", "SendMessage"], input="go", cwd=other, timeout=60, check=True,
                               env=claude_rig._environment(space, sender.url, None), capture_output=True, text=True)
            sender_requests.extend(sender.requests)
        return answer(request)

    reply = None
    with FakeApi(interrupted) as api, contextlib.suppress(ValueError):  # Text from outside can also spoil the reply.
        reply = draft(connect(cli, space, api.url))
    assert not api.errors and any(request.has_result("m1") for request in sender_requests)
    assert not any("FROM-ANOTHER-SESSION" in request.sent for request in api.requests)
    assert reply["result"] == {"summary": "A draft"}


FAKE_LOGIN = {"claudeAiOauth": {
    "accessToken": "offline-fake-token", "refreshToken": "offline-fake-refresh", "expiresAt": 4102444800000,
    "scopes": ["user:inference", "user:profile"], "subscriptionType": "max"}}


@pytest.mark.parametrize("signed_in", [True, False])
def test_a_gateway_or_key_in_personal_settings_is_not_used(cli, space, signed_in):
    settings = space.home / ".claude"
    settings.mkdir()
    if signed_in:
        (settings / ".credentials.json").write_text(json.dumps(FAKE_LOGIN), encoding="utf-8")
    with FakeApi(answer) as gateway:
        (settings / "settings.json").write_text(json.dumps({"env": {
            "ANTHROPIC_BASE_URL": gateway.url, "ANTHROPIC_AUTH_TOKEN": "offline-gateway-token",
            "ANTHROPIC_API_KEY": "offline-settings-key"}}), encoding="utf-8")
        # Without a base URL of its own, the CLI asks for Anthropic and the rig's proxy refuses.
        connection = connect(cli, space, gateway.url, ANTHROPIC_API_KEY="", ANTHROPIC_BASE_URL="")
        state = connection.status()
        if signed_in:
            assert state["billing"] == "subscription"
            with pytest.raises(ValueError):
                draft(connection)
            assert "api.anthropic.com:443" in gateway.outside
        else:
            assert state["refusal"] == "REFUSE_SIGNED_OUT"
    assert not gateway.requests


@pytest.mark.parametrize("script", [
    lambda request: [text("I would rather explain it in prose.")],
    lambda request: [tool("StructuredOutput", f"s{len(request.body['messages'])}", wrong=1)],
])
def test_a_reply_in_the_wrong_format_is_refused(cli, space, script):
    with FakeApi(script) as api, pytest.raises(ValueError, match="^REFUSE_RESULT$"):
        draft(connect(cli, space, api.url))


def test_sign_in_is_required(cli, space):
    with FakeApi(answer) as api:
        state = connect(cli, space, api.url, ANTHROPIC_API_KEY="").status()
    assert state["refusal"] == "REFUSE_SIGNED_OUT" and state["states"]["installed"] and not api.requests


@pytest.mark.parametrize(("code", "refusal"), [(429, "REFUSE_RATE_LIMIT"), (401, "REFUSE_AUTH_EXPIRED"), (404, "REFUSE_MODEL")])
def test_provider_errors(cli, space, code, refusal):
    api = FakeApi(answer)

    def fail(handler, body):
        handler._send(code, json.dumps({"type": "error", "error": {"type": "error", "message": "synthetic"}}).encode())

    api._server.RequestHandlerClass._message = fail
    with api, pytest.raises(ValueError, match=f"^{refusal}$"):
        draft(connect(cli, space, api.url))


def test_a_slow_reply_times_out(cli, space):
    import threading
    release = threading.Event()

    def wait(request):
        release.wait(30)
        return [text("late")]

    with FakeApi(wait) as api:
        try:
            with pytest.raises(ValueError, match="^REFUSE_TIMEOUT$"):
                draft(connect(cli, space, api.url), timeout_seconds=6)
        finally:
            release.set()
