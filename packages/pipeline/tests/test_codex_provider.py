import json
import sys
import threading
from collections import deque
from pathlib import Path

import pytest

from pipeline import codex_provider
from pipeline.codex_provider import (
    CodexProvider,
    CodexProviderError,
    StdioTransport,
    probe_provider,
    validate_managed_turn_inputs,
)


@pytest.fixture
def binding():
    fixture = Path(__file__).parent / "fixtures" / "workflow_v2" / "provider.json"
    return json.loads(fixture.read_text(encoding="utf-8"))["provider_binding"]


def notification(method, **params):
    return {"method": method, "params": params}


def item(kind, *, thread_id="thread-1", **properties):
    return notification(
        "item/completed",
        threadId=thread_id,
        turnId="turn-1",
        item={"type": kind, **properties},
    )


def completed(status="completed", *, thread_id="thread-1", **details):
    return notification(
        "turn/completed",
        threadId=thread_id,
        turn={"id": "turn-1", "status": status, **details},
    )


class FakeAppServer:
    def __init__(
        self,
        *,
        account="chatgpt",
        listed_model="codex-default",
        selected_model="codex-default",
        events=None,
        after_start=None,
        reply_overrides=None,
    ):
        self.sent = []
        self.inbound = deque()
        self.account = account
        self.email = "example@example.test"
        self.selected_model = selected_model
        self.listed_model = listed_model
        self.events = events if events is not None else [
            item("agentMessage", phase="final_answer", text='{"echo":"fixture"}'),
            completed(),
        ]
        self.after_start = after_start
        self.reply_overrides = reply_overrides or {}
        self.closed = False

    def send(self, message):
        self.sent.append(message)
        method = message.get("method")
        if "id" not in message or method is None:  # A notification or a denial response.
            return
        replies = {
            "initialize": {"userAgent": "realityrode/0.179.0 (fixture)"},
            "account/read": {
                "account": {"type": self.account, "email": self.email} if self.account else None,
                "requiresOpenaiAuth": True,
            },
            "model/list": {"data": [{"id": self.listed_model}]},
            "configRequirements/read": {"requirements": None},
            "hooks/list": {"data": [{"cwd": "fixture", "hooks": [], "warnings": [], "errors": []}]},
            "thread/start": {
                "isolatedDynamicTools": True,
                "instructionSources": [],
                "model": self.selected_model,
                "modelProvider": "openai",
                "thread": {
                    "id": f"thread-{self.methods().count('thread/start')}",
                    "ephemeral": True, "environments": [], "cliVersion": "0.179.0",
                },
                "approvalPolicy": "never",
                "sandbox": {"type": "readOnly", "networkAccess": False},
            },
            "turn/start": {"turn": {"id": "turn-1"}},
            "turn/interrupt": {},
            "account/login/start": {
                "loginId": "login-1",
                "type": "chatgpt",
                "authUrl": "https://auth.openai.com/oauth/authorize?state=synthetic",
            },
            "account/login/cancel": {"status": "canceled"},
        }
        reply = replies[method]
        reply.update(self.reply_overrides.get(method, {}))
        self.inbound.append({"id": message["id"], "result": reply})
        if method == "turn/start":
            self.inbound.extend(self.events)
            if self.after_start:
                self.after_start()

    def receive(self, timeout):
        if not self.inbound:
            raise CodexProviderError("REFUSE_CONNECTION_LOST")
        message = self.inbound.popleft()
        if isinstance(message, Exception):
            raise message
        return message

    def close(self):
        self.closed = True

    def methods(self):
        return [entry["method"] for entry in self.sent if "method" in entry]


def probe(binding, fake, **options):
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        return client.probe(synthetic_input="fixture", timeout_seconds=5, **options)


@pytest.mark.parametrize(
    ("options", "reason", "signed_in", "available"),
    [
        ({"account": None}, "REFUSE_SIGNED_OUT", False, False),
        ({"account": "apiKey"}, "REFUSE_AUTH_POLICY", False, False),
        ({"account": "chatgptAuthTokens"}, "REFUSE_AUTH_POLICY", False, False),
        ({"listed_model": "different"}, "REFUSE_MODEL", True, False),
    ],
)
def test_preconditions_refuse_without_starting_a_thread(binding, options, reason, signed_in, available):
    fake = FakeAppServer(**options)
    report = probe(binding, fake)
    assert report["refusal"] == reason
    assert report["states"] == {
        "installed": True,
        "signed_in": signed_in,
        "model_available": available,
        "probe": "unverified",
        "execution_permitted": False,
    }
    assert "thread/start" not in fake.methods()
    assert "example@example.test" not in json.dumps(report)
    if not signed_in:
        assert "model/list" not in fake.methods()


def test_model_catalog_is_paginated_sanitized_and_binds_selected_thread(binding):
    class PagedAppServer(FakeAppServer):
        def send(self, message):
            if message.get("method") == "model/list":
                if message["params"].get("cursor") == "page-two":
                    catalog = {"data": [{"id": "codex-default"}, {"id": "alternate-model"}], "nextCursor": None}
                else:
                    catalog = {
                        "data": [
                            {"id": "codex-default", "description": "private fixture description"},
                            {"id": "hidden-model", "hidden": True},
                            {"id": "invalid model"},
                            {"id": "sk-fake123456789012345678"},
                            {"id": "rr-model-not-configured"},
                        ],
                        "nextCursor": "page-two",
                    }
                self.reply_overrides["model/list"] = catalog
            if message.get("method") == "turn/start":
                thread_id = message["params"]["threadId"]
                self.events = [
                    item("agentMessage", thread_id=thread_id, phase="final_answer", text='{"echo":"fixture"}'),
                    completed(thread_id=thread_id),
                ]
            super().send(message)

    fake = PagedAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        report = client.status()
        assert report["available_models"] == ["codex-default", "alternate-model"]
        assert report["states"]["model_available"]
        assert "private fixture" not in json.dumps(report)
        assert client.probe(synthetic_input="fixture", timeout_seconds=5)["states"]["execution_permitted"]
        assert client.select_model("unlisted-model")["refusal"] == "REFUSE_MODEL"
        assert client.status()["states"]["execution_permitted"]
        changed = client.select_model("alternate-model")
        assert changed["states"]["model_available"]
        assert not changed["states"]["execution_permitted"]
        fake.selected_model = "alternate-model"
        assert client.probe(synthetic_input="fixture", timeout_seconds=5)["states"]["execution_permitted"]
        client.run_turn(
            role_pack="Synthetic role", task_input="Synthetic draft request",
            output_schema={"type": "object"}, validate_result=dict, timeout_seconds=5,
        )

    thread_models = [entry["params"]["model"] for entry in fake.sent if entry.get("method") == "thread/start"]
    assert thread_models == ["codex-default", "alternate-model", "alternate-model"]


def test_repeating_catalog_cursor_fails_closed(binding):
    fake = FakeAppServer(reply_overrides={"model/list": {"nextCursor": "repeated-page"}})
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        report = client.status()
    assert report["refusal"] == "REFUSE_PROTOCOL"
    assert report["available_models"] == []
    assert "thread/start" not in fake.methods()


def test_selected_model_mismatch_refuses_before_turn(binding):
    fake = FakeAppServer(selected_model="different")
    assert probe(binding, fake)["refusal"] == "REFUSE_MODEL"
    assert "turn/start" not in fake.methods()


@pytest.mark.parametrize(
    ("method", "reply", "starts_thread"),
    [
        ("initialize", {"userAgent": "realityrode/0.178.0 (fixture)"}, False),
        ("initialize", {"userAgent": None}, False),
        ("configRequirements/read", {"requirements": {"hooks": {"SessionStart": [{}]}}}, False),
        ("configRequirements/read", {"requirements": {"featureRequirements": {"hooks": True}}}, False),
        ("thread/start", {"isolatedDynamicTools": False}, True),
        ("thread/start", {"isolatedDynamicTools": None}, True),
        ("thread/start", {"instructionSources": ["private-path"]}, True),
        ("thread/start", {"thread": {"id": "a", "ephemeral": True, "environments": ["local"],
                                       "cliVersion": "0.179.0"}}, True),
        ("thread/start", {"thread": {"id": "a", "ephemeral": True, "environments": [],
                                       "cliVersion": "0.180.0"}}, True),
        ("thread/start", {"sandbox": {"type": "readOnly", "networkAccess": True}}, True),
        ("hooks/list", {"data": []}, True),
        ("hooks/list", {"data": [{"hooks": [{}], "warnings": [], "errors": []}]}, True),
        ("hooks/list", {"data": [{"hooks": [], "warnings": ["private warning"], "errors": []}]}, True),
    ],
)
def test_isolation_refuses_before_sending_any_prompt(binding, method, reply, starts_thread):
    fake = FakeAppServer(reply_overrides={method: reply})
    report = probe(binding, fake)
    assert report["refusal"] == "REFUSE_TOOL_ISOLATION"
    assert not report["states"]["execution_permitted"]
    assert ("thread/start" in fake.methods()) is starts_thread
    assert "turn/start" not in fake.methods()
    assert "private" not in json.dumps(report)


def test_verified_probe_and_fresh_thread_for_next_turn(binding):
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        report = client.probe(synthetic_input="fixture", timeout_seconds=5)
        assert report["refusal"] is None
        assert report["states"]["execution_permitted"] is True
        assert report["probe"]["strict_output_check"] == "passed"
        assert report["probe"]["usage"]["status"] == "unavailable"

        fake.events = [
            item("agentMessage", thread_id="thread-2", phase="commentary", text="ignore"),
            notification(
                "thread/tokenUsage/updated", threadId="thread-2", turnId="turn-1",
                tokenUsage={"total": {"inputTokens": 7, "outputTokens": 2}},
            ),
            item("agentMessage", thread_id="thread-2", phase="final_answer", text='{"value":true}'),
            completed(thread_id="thread-2"),
        ]

        def validate(result):
            assert result == {"value": True}
            return {"validated": result["value"]}

        response = client.run_turn(
            role_pack="Fixed role instructions",
            task_input="Fixture",
            output_schema={"type": "object"},
            validate_result=validate,
            timeout_seconds=5,
        )
        assert response == {
            "result": {"validated": True},
            "usage": {"status": "available", "input_tokens": 7, "output_tokens": 2},
        }
        thread_requests = [entry["params"] for entry in fake.sent if entry.get("method") == "thread/start"]
        assert len(thread_requests) == 2
        assert all(
            request["ephemeral"] is True
            and request["approvalPolicy"] == "never"
            and request["sandbox"] == "read-only"
            and request["isolatedDynamicTools"] is True
            and request["dynamicTools"] == request["environments"] == []
            and request["config"] == {"features.hooks": False}
            and request["allowProviderModelFallback"] is False
            and request["baseInstructions"]
            for request in thread_requests
        )
        assert thread_requests[1]["developerInstructions"] == "Fixed role instructions"
        assert fake.sent[0]["params"]["capabilities"] == {"experimentalApi": True}
        assert fake.methods().count("hooks/list") == 2
        assert all(
            entry["params"]["environments"] == [] for entry in fake.sent if entry.get("method") == "turn/start"
        )
        assert fake.methods()[:4] == ["initialize", "initialized", "account/read", "model/list"]


def test_managed_turn_requires_fresh_isolation_attestation(binding):
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        assert client.probe(synthetic_input="fixture", timeout_seconds=5)["refusal"] is None
        fake.reply_overrides["thread/start"] = {"isolatedDynamicTools": False}
        with pytest.raises(CodexProviderError, match="REFUSE_TOOL_ISOLATION"):
            client.run_turn(
                role_pack="Fixed role instructions", task_input="Private task input",
                output_schema={}, validate_result=dict, timeout_seconds=5,
            )
        assert "Private task input" not in json.dumps(fake.sent)
    assert fake.methods().count("turn/start") == 1


def test_unverified_connection_cannot_run_managed_turn(binding):
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        with pytest.raises(CodexProviderError, match="REFUSE_PROVIDER"):
            client.run_turn(
                role_pack="Fixed role instructions", task_input="Fixture",
                output_schema={}, validate_result=dict, timeout_seconds=5,
            )
    assert fake.sent == []


def test_managed_turn_accepts_maximum_patch_in_a_single_candidate(binding):
    patch = json.dumps({"content": "\\" * 127_990}, separators=(",", ":"))
    assert 255_990 < len(patch.encode("utf-8")) <= 256_000
    task_input = json.dumps({"task": "Review the candidate", "candidate": {"patch": patch}})
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        assert client.probe(synthetic_input="fixture", timeout_seconds=5)["refusal"] is None
        fake.events = [item("agentMessage", thread_id="thread-2", text='{"ok":true}'),
                       completed(thread_id="thread-2")]
        result = client.run_turn(
            role_pack="Review instructions", task_input=task_input, output_schema={},
            validate_result=dict, timeout_seconds=5,
        )
    turn = next(entry for entry in fake.sent if entry.get("method") == "turn/start"
                and entry["params"]["threadId"] == "thread-2")
    assert turn["params"]["input"][0]["text"] == task_input
    assert len(codex_provider._encode_frame(turn, "REFUSE_PROTOCOL")) <= 1024 * 1024
    assert result["result"] == {"ok": True}


@pytest.mark.parametrize(
    "overrides",
    [
        {"role_pack": "é" * 16_001},
        {"task_input": "é" * 320_001},
        {"task_input": "\\" * 530_000},
        {"task_input": "\ud800"},
        {"output_schema": {"description": "x" * (1024 * 1024)}},
        {"output_schema": {"maximum": float("nan")}},
    ],
)
def test_preflight_rejects_oversize_or_invalid_wire_data_without_connecting(binding, overrides):
    inputs = {"role_pack": "Review instructions", "task_input": "Synthetic task", "output_schema": {}}
    inputs.update(overrides)
    with pytest.raises(CodexProviderError, match="REFUSE_TURN_INPUT"):
        validate_managed_turn_inputs(**inputs)
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        with pytest.raises(CodexProviderError, match="REFUSE_TURN_INPUT"):
            client.run_turn(**inputs, validate_result=dict, timeout_seconds=5)
    assert fake.sent == []


def test_a_changed_account_requires_a_new_probe(binding):
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        assert client.probe(synthetic_input="fixture", timeout_seconds=5)["refusal"] is None
        fake.email = "different@example.test"
        with pytest.raises(CodexProviderError, match="REFUSE_ACCOUNT_CHANGED"):
            client.run_turn(
                role_pack="Fixed role instructions", task_input="Fixture",
                output_schema={}, validate_result=dict, timeout_seconds=5,
            )
    assert fake.methods().count("turn/start") == 1


@pytest.mark.parametrize(
    "events",
    [
        [item("agentMessage", text="private malformed output"), completed()],
        [item("agentMessage", text='{"echo":"bad"}'), completed()],
        [item("agentMessage", text='{"echo":"bad","echo":"fixture"}'), completed()],
        [completed()],
    ],
)
def test_invalid_probe_response_does_not_leak_output(binding, events):
    report = probe(binding, FakeAppServer(events=events))
    assert report["refusal"] == "REFUSE_RESULT"
    assert report["probe"]["strict_output_check"] == "failed"
    assert not report["states"]["execution_permitted"]
    assert "private malformed output" not in json.dumps(report)


@pytest.mark.parametrize(
    "event",
    [
        {"id": "approval-1", "method": "item/commandExecution/requestApproval", "params": {}},
        {"id": 0, "method": "item/tool/call", "params": {}},
        item("commandExecution"),
        item("collabAgentToolCall"),
        item("mcpToolCall"),
    ],
)
def test_rejects_tool_requests_and_items(binding, event):
    fake = FakeAppServer(events=[event])
    report = probe(binding, fake)
    assert report["refusal"] == "REFUSE_TOOL_ISOLATION"
    assert not report["states"]["execution_permitted"]
    assert "turn/interrupt" in fake.methods()
    if "id" in event:
        responses = [entry for entry in fake.sent if "error" in entry]
        assert responses == [{"id": event["id"], "error": {"code": -32601, "message": "Request denied"}}]


def test_cancel_interrupts_owned_turn(binding):
    cancel = threading.Event()
    fake = FakeAppServer(after_start=cancel.set)
    report = probe(binding, fake, cancel=cancel)
    assert report["refusal"] == "REFUSE_CANCELLED"
    interrupt = next(entry for entry in fake.sent if entry.get("method") == "turn/interrupt")
    assert interrupt["params"] == {"threadId": "thread-1", "turnId": "turn-1"}
    assert fake.closed
    assert fake.methods().count("turn/start") == 1


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (CodexProviderError("REFUSE_CONNECTION_LOST"), "REFUSE_CONNECTION_LOST"),
        (CodexProviderError("REFUSE_TIMEOUT"), "REFUSE_TIMEOUT"),
        (completed("interrupted"), "REFUSE_INTERRUPTED"),
        (completed("failed", error={"codexErrorInfo": "unauthorized"}), "REFUSE_AUTH_EXPIRED"),
        (completed("failed", error={"codexErrorInfo": "rateLimitExceeded"}), "REFUSE_RATE_LIMIT"),
        (completed("failed", error={"codexErrorInfo": "inferenceHookDenied"}), "REFUSE_PROVIDER_RESPONSE"),
    ],
)
def test_stream_failures_never_retry(binding, event, reason):
    fake = FakeAppServer(events=[event])
    assert probe(binding, fake)["refusal"] == reason
    assert fake.methods().count("turn/start") == 1
    assert fake.closed


def test_managed_browser_login_and_identity_redaction(binding):
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        login = client.start_login()
        assert login["login_id"] == "login-1"
        assert login["authorization_url"].startswith("https://auth.openai.com/")
        assert fake.sent[-1]["params"] == {"type": "chatgpt"}
        fake.inbound.extend([
            notification("account/login/completed", loginId="other", success=True),
            notification("account/login/completed", loginId="login-1", success=True),
        ])
        assert client.wait_login() == {"signed_in": True}
        client.start_login()
        client.cancel_login()
    assert fake.closed


@pytest.mark.parametrize(
    "requirements", [{"cliAuthCredentialsStore": "file"}, {"chatgptBaseUrl": "https://example.test/"}],
)
def test_managed_auth_override_cannot_redirect_login_or_probe(binding, requirements):
    fake = FakeAppServer(reply_overrides={"configRequirements/read": {"requirements": requirements}})
    assert probe(binding, fake)["refusal"] == "REFUSE_AUTH_POLICY"
    assert "thread/start" not in fake.methods()

    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        with pytest.raises(CodexProviderError, match="REFUSE_AUTH_POLICY"):
            client.start_login()
    assert "account/login/start" not in fake.methods()


def test_binding_rejects_custom_launch_and_auth_fields(binding):
    with pytest.raises(CodexProviderError, match="REFUSE_PROVIDER_BINDING"):
        probe_provider({**binding, "approved_arguments": ["app-server", "--listen", "off"]},
                       synthetic_input="fixture", timeout_seconds=5)
    with pytest.raises(CodexProviderError, match="REFUSE_AUTH_POLICY"):
        CodexProvider({**binding, "auth_mode": "api_key"})


def test_stdio_transport_with_local_jsonl_fixture(monkeypatch):
    script = """
import json, sys
message = json.loads(sys.stdin.readline())
print(json.dumps({"id": message["id"], "result": {}}), flush=True)
"""
    monkeypatch.setattr(codex_provider, "_LAUNCH_ARGS", ("-u", "-c", script))
    transport = StdioTransport(Path(sys.executable))
    try:
        transport.send({"id": 0, "method": "initialize", "params": {}})
        assert transport.receive(5) == {"id": 0, "result": {}}
        with pytest.raises(CodexProviderError, match="REFUSE_CONNECTION_LOST"):
            transport.receive(5)
    finally:
        transport.close()


def test_inline_reference_uses_no_project_path_or_tool(binding):
    fake = FakeAppServer()
    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        client.probe(synthetic_input="fixture", timeout_seconds=5)
        fake.events = [
            item("agentMessage", thread_id="thread-2", phase="final_answer", text='{"value":true}'),
            completed(thread_id="thread-2"),
        ]
        checked = []
        client.run_turn(
            role_pack="Review the reference", task_input="Approved excerpt",
            output_schema={"type": "object"}, validate_result=dict, timeout_seconds=5,
            images=(b"\x89PNG\r\n\x1a\n",), before_send=lambda: checked.append(fake.methods()[-1]),
        )
        assert checked == ["hooks/list"]
        turn = [entry["params"] for entry in fake.sent if entry.get("method") == "turn/start"][-1]
        assert turn["input"] == [
            {"type": "text", "text": "Approved excerpt"},
            {"type": "image", "url": "data:image/png;base64,iVBORw0KGgo="},
        ]
        assert turn["environments"] == [] and turn["approvalPolicy"] == "never"


def test_recheck_and_frame_bound_prevent_sending_references(binding):
    fake = FakeAppServer()

    def revoked():
        raise ValueError("revoked")

    with CodexProvider(binding, transport_factory=lambda: fake) as client:
        client.probe(synthetic_input="fixture", timeout_seconds=5)
        kwargs = dict(role_pack="Reviewer", task_input="Private excerpt", output_schema={"type": "object"},
                      validate_result=dict, timeout_seconds=5)
        with pytest.raises(CodexProviderError, match="REFUSE_TURN_INPUT"):
            client.run_turn(**kwargs, images=(b"\x89PNG\r\n\x1a\n" + b"x" * 1048576,))
        with pytest.raises(ValueError, match="revoked"):
            client.run_turn(**kwargs, before_send=revoked)
        assert fake.methods().count("turn/start") == 1  # Synthetic probe only.
        assert "Private excerpt" not in json.dumps(fake.sent)
