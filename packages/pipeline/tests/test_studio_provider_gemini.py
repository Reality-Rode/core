from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from pipeline.studio_providers import gemini
from pipeline.wizard_plan import GeneratedWizardPlan

_MODEL = "gemini-2.5-flash"
_PROJECT = "synthetic-project"
_CLIENT = "fake.apps.googleusercontent.com"
_TOKEN = "synthetic-token"
_SERVER_MARKER = "provider data must stay private"


def _entry(name: str, *methods: str) -> dict:
    return {"name": f"models/{name}", "supportedGenerationMethods": list(methods)}


def _reply(value: dict | str) -> dict:
    return {
        "modelVersion": _MODEL,
        "candidates": [{
            "finishReason": "STOP",
            "content": {"role": "model", "parts": [{"text": json.dumps(value) if isinstance(value, dict) else value}]},
        }],
    }


def _callback(url: str, values: dict, *, host: str | None = None) -> tuple[int, dict, bytes]:
    address = urlsplit(url)
    connection = http.client.HTTPConnection(address.hostname, address.port, timeout=3)
    try:
        path = address.path or "/"
        connection.request("GET", f"{path}?{urlencode(values)}", headers={} if host is None else {"Host": host})
        with connection.getresponse() as response:
            return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.delenv(gemini._CLIENT_FILE_SETTING, raising=False)
    monkeypatch.setattr(gemini, "_profile_directory", lambda: tmp_path)
    path = tmp_path / "gemini-client.json"
    path.write_text(json.dumps({"installed": {
        "client_id": _CLIENT,
        "client_secret": "synthetic-desktop-client-secret",
        "project_id": _PROJECT,
        "token_uri": "https://untrusted.example/token",
        "auth_uri": "https://untrusted.example/authorize",
    }}), encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)
    return path


@pytest.fixture
def ready(monkeypatch, configured):
    def request(host, path, *, deadline, headers, body=None):
        assert host in {"oauth2.googleapis.com", "generativelanguage.googleapis.com"}
        if path == "/token":
            return {"access_token": _TOKEN, "expires_in": 3600, "token_type": "Bearer", "refresh_token": _SERVER_MARKER}
        assert path.startswith("/v1beta/models?")
        return {"models": [_entry(_MODEL, "generateContent")]}

    monkeypatch.setattr(gemini, "_request", request)
    provider = gemini.GeminiProvider()
    params = parse_qs(urlsplit(provider.start_login()["authorization_url"]).query)
    _callback(params["redirect_uri"][0], {"state": params["state"][0], "code": "synthetic-code"})
    assert provider.wait_login(timeout_seconds=3) == {"signed_in": True}
    yield provider
    provider.close()


def test_pkce_callback_and_token_use_are_bounded_and_private(monkeypatch, configured, capsys):
    requests = []

    def request(host, path, *, deadline, headers, body=None):
        requests.append((host, path, headers, body))
        if path == "/token":
            return {"access_token": _TOKEN, "expires_in": 3600, "token_type": "Bearer", "refresh_token": _SERVER_MARKER}
        if len(requests) == 2:
            return {
                "models": [
                    _entry(_MODEL, "generateContent"), _entry("gemini-embed", "embedContent"),
                    _entry("../gemini-untrusted", "generateContent"), _entry("gemini/invalid", "generateContent"),
                    _entry("gemini-unsupported", "countTokens"),
                ],
                "nextPageToken": "cursor&separator",
            }
        return {"models": [_entry("gemini-2.5-pro", "generateContent"), _entry(_MODEL, "generateContent")]}

    monkeypatch.setattr(gemini, "_request", request)
    provider = gemini.GeminiProvider()
    assert provider.status() == {
        "states": {"installed": True, "signed_in": False}, "available_models": [], "refusal": None,
    }
    login = urlsplit(provider.start_login()["authorization_url"])
    params = parse_qs(login.query)
    assert (login.scheme, login.netloc, login.path) == ("https", "accounts.google.com", "/o/oauth2/v2/auth")
    assert params["client_id"] == [_CLIENT]
    assert params["access_type"] == ["online"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["response_type"] == ["code"]
    assert "client_secret" not in params
    assert params["scope"][0].split() == list(gemini._SCOPES)
    address = params["redirect_uri"][0]
    assert urlsplit(address).hostname == "127.0.0.1"
    assert urlsplit(address).path == ""
    state = params["state"][0]
    with pytest.raises(ValueError, match="^REFUSE_LOGIN_PENDING$"):
        provider.start_login()
    with pytest.raises(ValueError, match="^REFUSE_TIMEOUT$"):
        provider.wait_login(timeout_seconds=0)
    assert _callback(address, {"state": "wrong", "code": "synthetic-code"})[0] == 400
    assert _callback(address, {"state": state, "code": "synthetic-code"}, host="untrusted.example")[0] == 400
    assert not requests
    status, headers, page = _callback(address, {"state": state, "code": "synthetic-code"})
    assert status == 200
    assert headers["Cache-Control"] == "no-store"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert "Server" not in headers
    assert b"synthetic-code" not in page and state.encode() not in page
    assert provider.wait_login(timeout_seconds=3) == {"signed_in": True}
    assert provider.revision and _TOKEN not in provider.revision
    assert len(requests) == 3
    token_host, token_path, token_headers, token_body = requests[0]
    assert (token_host, token_path) == ("oauth2.googleapis.com", "/token")
    assert token_headers == {"Content-Type": "application/x-www-form-urlencoded"}
    exchange = parse_qs(token_body.decode())
    assert exchange["code"] == ["synthetic-code"]
    assert exchange["redirect_uri"] == [address]
    assert exchange["grant_type"] == ["authorization_code"]
    assert exchange["client_id"] == [_CLIENT]
    assert exchange["client_secret"] == ["synthetic-desktop-client-secret"]
    verifier = exchange["code_verifier"][0]
    assert 43 <= len(verifier) <= 128
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert params["code_challenge"] == [challenge]
    assert parse_qs(urlsplit(requests[2][1]).query)["pageToken"] == ["cursor&separator"]
    for host, path, headers, body in requests[1:]:
        assert host == "generativelanguage.googleapis.com"
        assert urlsplit(path).path == "/v1beta/models"
        assert headers == {"Authorization": f"Bearer {_TOKEN}", "x-goog-user-project": _PROJECT}
        assert body is None
    report = provider.status()
    assert report == {
        "states": {"installed": True, "signed_in": True},
        "available_models": [_MODEL, "gemini-2.5-pro"], "refusal": None,
    }
    assert all(value not in str(report) for value in (_TOKEN, _PROJECT, _SERVER_MARKER, _CLIENT))
    assert capsys.readouterr().err == ""
    assert [path.name for path in configured.parent.iterdir()] == [configured.name]


def test_config_is_optional_and_must_be_google_desktop_json(configured):
    provider = gemini.GeminiProvider()
    configured.write_text(json.dumps({"web": {"client_id": _CLIENT}}), encoding="utf-8")
    with pytest.raises(ValueError, match="^REFUSE_AUTH_POLICY$"):
        provider.start_login()
    configured.unlink()
    assert provider.status()["states"] == {"installed": False, "signed_in": False}
    with pytest.raises(ValueError, match="^REFUSE_NOT_INSTALLED$"):
        provider.start_login()


def test_denied_consent_and_cancel_do_not_establish_new_session(monkeypatch, configured):
    def unexpected(*args, **kwargs):
        pytest.fail("no Google API request expected")

    monkeypatch.setattr(gemini, "_request", unexpected)
    provider = gemini.GeminiProvider()
    params = parse_qs(urlsplit(provider.start_login()["authorization_url"]).query)
    status, _, page = _callback(
        params["redirect_uri"][0], {"state": params["state"][0], "error": "access_denied"},
    )
    assert status == 200 and b"access_denied" not in page
    with pytest.raises(ValueError, match="^REFUSE_LOGIN_FAILED$"):
        provider.wait_login(timeout_seconds=3)
    provider.start_login()
    provider.cancel_login()
    with pytest.raises(ValueError, match="^REFUSE_LOGIN_MISSING$"):
        provider.wait_login(timeout_seconds=3)
    assert provider.status()["states"] == {"installed": True, "signed_in": False}
    assert provider.revision == ""


def test_token_timeout_finishes_login_with_redacted_error(monkeypatch, configured):
    def request(*args, **kwargs):
        raise ValueError("REFUSE_TIMEOUT")

    monkeypatch.setattr(gemini, "_request", request)
    provider = gemini.GeminiProvider()
    params = parse_qs(urlsplit(provider.start_login()["authorization_url"]).query)
    _callback(params["redirect_uri"][0], {"state": params["state"][0], "code": "synthetic-code"})
    with pytest.raises(ValueError, match="^REFUSE_LOGIN_FAILED$"):
        provider.wait_login(timeout_seconds=3)
    assert provider.revision == ""


def test_expired_and_revoked_sessions_erase_revision(monkeypatch, ready):
    def request(*args, **kwargs):
        raise ValueError("REFUSE_AUTH_EXPIRED")

    revision = ready.revision
    monkeypatch.setattr(gemini, "_request", request)
    with pytest.raises(ValueError, match="^REFUSE_AUTH_EXPIRED$"):
        ready.probe(model=_MODEL, timeout_seconds=3, expected_revision=revision)
    assert ready.status()["refusal"] == "REFUSE_AUTH_EXPIRED"
    assert ready.revision == ""
    assert ready.status()["available_models"] == []


def test_account_replacement_changes_revision_only_after_successful_wait(ready):
    revision = ready.revision
    params = parse_qs(urlsplit(ready.start_login()["authorization_url"]).query)
    _callback(params["redirect_uri"][0], {"state": params["state"][0], "code": "another-code"})
    assert ready.revision == revision
    assert ready.wait_login(timeout_seconds=3) == {"signed_in": True}
    assert ready.revision != revision
    with pytest.raises(ValueError, match="^REFUSE_ACCOUNT_CHANGED$"):
        ready.probe(model=_MODEL, timeout_seconds=3, expected_revision=revision)


def test_replacing_operator_registration_disables_the_old_account(ready, configured):
    assert ready.revision
    configured.write_text(json.dumps({"installed": {
        "client_id": "other.apps.googleusercontent.com", "project_id": _PROJECT,
    }}), encoding="utf-8")
    assert ready.status()["refusal"] == "REFUSE_ACCOUNT_CHANGED"
    assert not ready.revision


def test_expiry_and_unknown_revision_prevent_sending(monkeypatch, ready):
    def unexpected(*args, **kwargs):
        pytest.fail("no prompt should be sent")

    monkeypatch.setattr(gemini, "_request", unexpected)
    with pytest.raises(ValueError, match="^REFUSE_ACCOUNT_CHANGED$"):
        ready.probe(model=_MODEL, timeout_seconds=3, expected_revision="old-revision")
    now = time.monotonic()
    monkeypatch.setattr(gemini.time, "monotonic", lambda: now + 3601)
    assert ready.status()["states"]["signed_in"] is False
    with pytest.raises(ValueError, match="^REFUSE_AUTH_EXPIRED$"):
        ready.probe(model=_MODEL, timeout_seconds=3)


def test_nested_plan_generation_uses_structured_output_and_local_validator(monkeypatch, ready):
    plan = {
        "team_name": "Test team",
        "workflow": {"id": "workflow-test", "name": "Test workflow", "steps": ["role-tester"], "channels": []},
        "roles": [{
            "id": "role-tester", "name": "Tester", "instructions": "Check the prototype.",
            "output_contract": "A report with results.", "required_ids": ["policy-testing"],
            "tags": ["testing"], "allowed_tags": ["testing"],
        }],
        "policies": [{"id": "policy-testing", "name": "Testing", "body": "Record steps and outcomes.",
                      "tags": ["testing"]}],
    }
    inputs = []

    def request(host, path, *, deadline, headers, body):
        assert (host, path) == ("generativelanguage.googleapis.com", f"/v1beta/models/{_MODEL}:generateContent")
        assert headers == {
            "Content-Type": "application/json", "Authorization": f"Bearer {_TOKEN}", "x-goog-user-project": _PROJECT,
        }
        inputs.append(json.loads(body))
        response = _reply(plan)
        parts = response["candidates"][0]["content"]["parts"]
        parts.insert(0, {"thought": True, "text": _SERVER_MARKER})
        response["usageMetadata"] = {"promptTokenCount": 10, "candidatesTokenCount": 42, "extra": _SERVER_MARKER}
        return response

    monkeypatch.setattr(gemini, "_request", request)
    options = {
        "model": _MODEL, "role_pack": "Design a team.", "task_input": '{"description":"Synthetic prototype"}',
        "output_schema": GeneratedWizardPlan.model_json_schema(),
        "validate_result": lambda result: GeneratedWizardPlan.model_validate(result).model_dump(),
        "timeout_seconds": 3, "expected_revision": ready.revision,
    }
    assert ready.run_turn(**options) == {
        "result": plan,
        "usage": {"status": "available", "input_tokens": 10, "output_tokens": 42},
    }
    assert len(inputs) == 1
    sent = inputs[0]
    assert set(sent) == {"systemInstruction", "contents", "generationConfig"}
    assert sent["systemInstruction"] == {"parts": [{"text": options["role_pack"]}]}
    assert sent["contents"] == [{"role": "user", "parts": [{"text": options["task_input"]}]}]
    generation = sent["generationConfig"]
    assert generation["candidateCount"] == 1 and generation["maxOutputTokens"] == 8192
    assert generation["responseMimeType"] == "application/json"
    schema = generation["responseJsonSchema"]
    assert set(schema["required"]) == {"team_name", "workflow", "roles", "policies"}
    assert schema["additionalProperties"] is False
    assert schema["properties"]["workflow"]["properties"]["steps"]["maxItems"] == 12
    assert "channels" in schema["properties"]["workflow"]["required"]
    assert "tags" in schema["properties"]["roles"]["items"]["required"]
    assert schema["properties"]["roles"]["items"]["properties"]["id"] == {"type": "string"}
    assert "$defs" not in schema and "$ref" not in str(schema)
    plan["workflow"]["steps"] = ["role-missing"]
    with pytest.raises(ValueError, match="^REFUSE_RESULT$"):
        ready.run_turn(**options)
    assert len(inputs) == 2


def test_gemini_transport_draft_codex_refine_gemini_refine(monkeypatch, tmp_path, ready):
    from pipeline import workflow_access
    from pipeline.drafter import StudioProvider
    from pipeline.studio_connections import CODEX, GEMINI
    from test_studio_connections import BRIEF, LocalCodex, catalog, select
    from test_workflow_provider_api import document

    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: tmp_path / "profile")
    calls = []
    revision = ready.revision

    def request(host, path, *, deadline, headers, body=None):
        assert host == "generativelanguage.googleapis.com"
        if path.startswith("/v1beta/models?"):
            return {"models": [_entry(_MODEL, "generateContent")]}
        assert path == f"/v1beta/models/{_MODEL}:generateContent"
        sent = json.loads(body)
        data = json.loads(sent["contents"][0]["parts"][0]["text"])
        calls.append(data)
        if "artifact_markdown" in data:
            return _reply(data)
        text = document({"id": BRIEF["target_id"], "type": BRIEF["kind"]})
        return _reply({"artifact_markdown": text, "summary": "Sample policy"})

    monkeypatch.setattr(gemini, "_request", request)
    worker = StudioProvider(root, connection_factory=LocalCodex, gemini_provider=ready)
    try:
        rows = catalog(worker)
        a, b = select(rows[CODEX]), select(rows[GEMINI], _MODEL)
        original = worker.request("default", "draft", {**BRIEF, **b})
        assert original["source"] == {"provider": GEMINI, "model": _MODEL}
        assert BRIEF["prompt"] not in json.dumps(calls[0])
        assert calls[1]["prompt"] == BRIEF["prompt"]
        middle = worker.request("default", "refine", {**a, "proposal": original["draft"], "feedback": "Revise."})
        assert middle["source"]["provider"] == CODEX
        assert select(catalog(worker)[GEMINI], _MODEL) == b
        final = worker.request("default", "refine", {**b, "proposal": middle["draft"], "feedback": "Clarify."})
        assert final["source"] == original["source"]
        assert ready.revision == revision and len(calls) == 3
        assert calls[2]["proposal"] == middle["draft"]
        assert not list(root.iterdir())
    finally:
        worker.close()


@pytest.mark.parametrize(
    ("response", "refusal"),
    [
        ({**_reply({"ok": True}), "modelVersion": "gemini-2.5-flash-001"}, "REFUSE_MODEL"),
        ({"candidates": []}, "REFUSE_MODEL"),
        (_reply('{"ok":true,"ok":true}'), "REFUSE_RESULT"),
        (_reply('{"ok":true,"extra":1e999}'), "REFUSE_RESULT"),
        (_reply('{"ok":true,'), "REFUSE_RESULT"),
        (_reply('{"ok":1}'), "REFUSE_RESULT"),
        (_reply("x" * (gemini._MAX_RESULT_BYTES + 1)), "REFUSE_RESULT"),
        ({
            "modelVersion": _MODEL, "candidates": [{
                "content": {"role": "model", "parts": [{"functionCall": {"name": "unexpected"}}]},
                "finishReason": "STOP",
            }],
        }, "REFUSE_TOOL_ISOLATION"),
        ({
            "modelVersion": _MODEL, "candidates": [{
                "content": {"role": "model", "parts": [{"text": '{"ok":true}'}]},
                "finishReason": "MAX_TOKENS",
            }],
        }, "REFUSE_RESULT"),
    ],
)
def test_malformed_or_unverified_turns_fail_without_retries(monkeypatch, ready, response, refusal):
    calls = []

    def request(*args, **kwargs):
        calls.append(1)
        return response

    monkeypatch.setattr(gemini, "_request", request)
    with pytest.raises(ValueError, match=f"^{refusal}$"):
        ready.probe(model=_MODEL, timeout_seconds=3)
    assert calls == [1]


def test_disconnect_during_turn_rejects_result(monkeypatch, ready):
    revision = ready.revision

    def request(host, path, **kwargs):
        assert path.endswith(":generateContent")
        ready.close()
        return _reply({"ok": True})

    monkeypatch.setattr(gemini, "_request", request)
    with pytest.raises(ValueError, match="^REFUSE_ACCOUNT_CHANGED$"):
        ready.probe(model=_MODEL, timeout_seconds=3, expected_revision=revision)
    assert ready.revision == ""


def test_refresh_verifies_model_removal_without_sending_a_turn(monkeypatch, ready):
    def request(host, path, **kwargs):
        assert path.startswith("/v1beta/models?")
        assert kwargs.get("body") is None
        return {"models": []}

    monkeypatch.setattr(gemini, "_request", request)
    revision = ready.revision
    assert ready.refresh()["available_models"] == []
    assert ready.revision == revision
    with pytest.raises(ValueError, match="^REFUSE_MODEL$"):
        ready.probe(model=_MODEL, timeout_seconds=3, expected_revision=revision)


@pytest.mark.parametrize(
    ("status", "refusal"),
    [(307, "REFUSE_PROVIDER_ERROR"), (403, "REFUSE_AUTH_POLICY"), (429, "REFUSE_RATE_LIMIT")],
)
def test_transport_refuses_redirects_and_never_reads_error_body(monkeypatch, status, refusal):
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read1(self, _):
            pytest.fail("provider error body should never be read")

        status = None

    class Connection:
        def __init__(self, host, *, timeout, context):
            assert host == "generativelanguage.googleapis.com"
            assert timeout > 0
            assert context.check_hostname and context.keylog_filename is None

        def request(self, method, path, **kwargs):
            calls.append((method, path))

        def getresponse(self):
            response = Response()
            response.status = status
            return response

        def close(self):
            pass

    monkeypatch.setattr(gemini.http.client, "HTTPSConnection", Connection)
    with pytest.raises(ValueError, match=f"^{refusal}$"):
        gemini._request("generativelanguage.googleapis.com", "/v1beta/models", deadline=time.monotonic() + 3)
    assert calls == [("GET", "/v1beta/models")]
