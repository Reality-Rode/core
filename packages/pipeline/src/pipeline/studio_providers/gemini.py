"""OAuth-only Gemini Developer API connection for the owned Studio worker."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import math
import os
import re
import secrets
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from ..operator_store import _checkout_or_org, _open_checked, _plain_directory
from ..workflow_access import _profile_directory

_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_HOST = "oauth2.googleapis.com"
_API_HOST = "generativelanguage.googleapis.com"
_MODELS_PATH = "/v1beta/models"
_SCOPES = (
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/generative-language.retriever",
)
_LOOPBACK = "127.0.0.1"
_CALLBACK = "/"
_LOGIN_SECONDS = 180
_MAX_ACCESS_SECONDS = 3600
_MAX_CLIENT_BYTES = 16 * 1024
_CLIENT_FILE_SETTING = "RR_GEMINI_DESKTOP_CLIENT_FILE"
_MAX_REQUEST_BYTES = 256 * 1024
_MAX_RESULT_BYTES = 128 * 1024
_MAX_RESPONSE_BYTES = 512 * 1024
_MAX_MODEL_PAGES = 16
_MODEL = re.compile(r"gemini-[a-z0-9][a-z0-9.-]{0,95}")
_PROJECT = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")
_CLIENT = re.compile(r"[A-Za-z0-9_-]{1,240}\.apps\.googleusercontent\.com")
_SECRET = re.compile(r"[A-Za-z0-9_-]{1,256}")
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]{1,8192}={0,2}")


@dataclass(frozen=True)
class _Config:
    client_id: str
    secret: str | None = field(repr=False)
    project: str


@dataclass(frozen=True)
class _Session:
    token: str = field(repr=False)
    project: str
    expires: float
    client_id: str = field(repr=False)
    revision: str = field(default_factory=secrets.token_urlsafe)

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "x-goog-user-project": self.project}


@dataclass
class _Login:
    done: threading.Event = field(default_factory=threading.Event)
    refusal: str | None = None
    session: _Session | None = None
    models: frozenset[str] = frozenset()


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _finite_number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def _decode_object(raw: bytes, refusal: str) -> dict:
    try:
        value = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object,
            parse_constant=_finite_number, parse_float=_finite_number,
        )
    except (ValueError, RecursionError):
        raise ValueError(refusal) from None
    if not isinstance(value, dict):
        raise ValueError(refusal)
    return value


def client_managed() -> bool:
    # An invalid deployment setting must never silently select a different app.
    return _CLIENT_FILE_SETTING in os.environ


def _client_path() -> Path:
    if client_managed():
        path = Path(os.environ[_CLIENT_FILE_SETTING])
    else:
        path = _profile_directory() / "gemini-client.json"
    if not path.is_absolute() or path.suffix.lower() != ".json" or str(path).startswith(("//", "\\\\")):
        raise ValueError("REFUSE_AUTH_POLICY")
    if os.name == "nt":
        import ctypes

        if ":" in str(path)[2:] or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise ValueError("REFUSE_AUTH_POLICY")
    return path


def _load_config() -> _Config:
    try:
        path = _client_path()
        _plain_directory(path.parent)
        if any(_checkout_or_org(directory) for directory in path.parents):
            raise ValueError("REFUSE_AUTH_POLICY")
        with _open_checked(path, os.O_RDONLY) as descriptor:
            with open(descriptor, "rb", closefd=False) as stream:
                raw = stream.read(_MAX_CLIENT_BYTES + 1)
    except FileNotFoundError:
        raise ValueError("REFUSE_NOT_INSTALLED") from None
    except (OSError, ValueError):
        raise ValueError("REFUSE_AUTH_POLICY") from None
    if len(raw) > _MAX_CLIENT_BYTES:
        raise ValueError("REFUSE_AUTH_POLICY")
    return _parse_config(_decode_object(raw, "REFUSE_AUTH_POLICY"))


def _parse_config(data: dict) -> _Config:
    installed = data.get("installed")
    if not isinstance(installed, dict) or "web" in data:
        raise ValueError("REFUSE_AUTH_POLICY")
    client_id = installed.get("client_id")
    project = installed.get("project_id")
    secret = installed.get("client_secret")
    if not isinstance(client_id, str) or not _CLIENT.fullmatch(client_id):
        raise ValueError("REFUSE_AUTH_POLICY")
    if not isinstance(project, str) or not _PROJECT.fullmatch(project):
        raise ValueError("REFUSE_AUTH_POLICY")
    if secret is not None and (not isinstance(secret, str) or not _SECRET.fullmatch(secret)):
        raise ValueError("REFUSE_AUTH_POLICY")
    return _Config(client_id, secret, project)


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError("REFUSE_TIMEOUT")
    return remaining


def _request(
    host: str, path: str, *, deadline: float, body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> dict:
    # Direct verified TLS, with no redirects, proxy environment, or implicit credentials.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    connection = http.client.HTTPSConnection(host, timeout=_remaining(deadline), context=context)
    try:
        connection.request("GET" if body is None else "POST", path, body=body, headers={
            "Accept": "application/json", **(headers or {}),
        })
        with connection.getresponse() as response:
            if response.status != 200:
                refusals = {
                    400: "REFUSE_LOGIN_FAILED" if host == _TOKEN_HOST else "REFUSE_PROVIDER_ERROR",
                    401: "REFUSE_AUTH_EXPIRED",
                    403: "REFUSE_AUTH_POLICY",
                    404: "REFUSE_MODEL",
                    429: "REFUSE_RATE_LIMIT",
                }
                raise ValueError(refusals.get(response.status, "REFUSE_PROVIDER_ERROR"))
            chunks = bytearray()
            while len(chunks) <= _MAX_RESPONSE_BYTES:
                timeout = _remaining(deadline)
                if connection.sock is not None:
                    connection.sock.settimeout(timeout)
                chunk = response.read1(min(65536, _MAX_RESPONSE_BYTES + 1 - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
            if response.length:
                raise ValueError("REFUSE_PROVIDER_RESPONSE")
            _remaining(deadline)
    except TimeoutError:
        raise ValueError("REFUSE_TIMEOUT") from None
    except (OSError, http.client.HTTPException):
        raise ValueError("REFUSE_CONNECTION_LOST") from None
    finally:
        connection.close()
    if len(chunks) > _MAX_RESPONSE_BYTES:
        raise ValueError("REFUSE_PROVIDER_RESPONSE")
    return _decode_object(chunks, "REFUSE_PROVIDER_RESPONSE")


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        accepted = self.server.accept_callback(self.path, self.headers.get_all("Host"))
        body = (
            b"Google sign-in response received. Return to RealityRode."
            if accepted else b"Invalid Google sign-in response."
        )
        self.send_response_only(200 if accepted else 400)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        pass


class _CallbackServer(HTTPServer):
    allow_reuse_address = False
    allow_reuse_port = False
    timeout = 0.2

    def __init__(self, state: str):
        self._state = state
        self.code: str | None = None
        self.received = False
        super().__init__((_LOOPBACK, 0), _CallbackHandler)
        self.authority = f"{_LOOPBACK}:{self.server_port}"
        self.redirect_uri = f"http://{self.authority}"

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def get_request(self) -> tuple:
        connection, address = super().get_request()
        connection.settimeout(1)
        return connection, address

    def handle_error(self, *_: object) -> None:
        pass

    def accept_callback(self, target: str, hosts: list[str] | None) -> bool:
        path, separator, query = target.partition("?")
        if self.received or hosts != [self.authority] or path != _CALLBACK or not separator or len(query) > 8192:
            return False
        try:
            fields = parse_qs(query, keep_blank_values=True, max_num_fields=12)
        except ValueError:
            return False
        states = fields.get("state", [])
        if len(states) != 1 or not hmac.compare_digest(self._state.encode(), states[0].encode()):
            return False
        codes, errors = fields.get("code", []), fields.get("error", [])
        if len(codes) == 1 and not errors and re.fullmatch(r"[!-~]{1,4096}", codes[0]):
            self.code = codes[0]
        elif codes or len(errors) != 1 or not errors[0]:
            return False
        self.received = True
        return True


def _discover(session: _Session, deadline: float) -> frozenset[str]:
    models = set()
    seen = set()
    query = {"pageSize": "100"}
    for _ in range(_MAX_MODEL_PAGES):
        response = _request(_API_HOST, f"{_MODELS_PATH}?{urlencode(query)}", deadline=deadline, headers=session.headers())
        entries = response.get("models", [])
        if not isinstance(entries, list):
            raise ValueError("REFUSE_PROVIDER_RESPONSE")
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name, methods = entry.get("name"), entry.get("supportedGenerationMethods")
            if not isinstance(name, str) or not name.startswith("models/"):
                continue
            model = name.removeprefix("models/")
            if _MODEL.fullmatch(model) and isinstance(methods, list) and "generateContent" in methods:
                models.add(model)
        page_token = response.get("nextPageToken", "")
        if page_token == "":
            return frozenset(models)
        if not isinstance(page_token, str) or not re.fullmatch(r"[!-~]{1,2048}", page_token) or page_token in seen:
            break
        seen.add(page_token)
        query["pageToken"] = page_token
    raise ValueError("REFUSE_PROVIDER_RESPONSE")


def _exchange(config: _Config, server: _CallbackServer, verifier: str, deadline: float) -> _Session:
    data = {
        "client_id": config.client_id,
        "code": server.code,
        "code_verifier": verifier,
        "grant_type": "authorization_code",
        "redirect_uri": server.redirect_uri,
    }
    if config.secret is not None:
        data["client_secret"] = config.secret
    response = _request(
        _TOKEN_HOST, "/token", deadline=deadline, body=urlencode(data).encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    token, lifetime, kind = response.get("access_token"), response.get("expires_in"), response.get("token_type")
    if (
        not isinstance(kind, str) or kind.lower() != "bearer"
        or not isinstance(token, str) or not _BEARER.fullmatch(token)
        or type(lifetime) is not int or lifetime <= 0
    ):
        raise ValueError("REFUSE_AUTH_POLICY")
    scope = response.get("scope")
    if scope is not None and (not isinstance(scope, str) or not set(_SCOPES).issubset(scope.split())):
        raise ValueError("REFUSE_AUTH_POLICY")
    return _Session(token, config.project, time.monotonic() + min(lifetime, _MAX_ACCESS_SECONDS), config.client_id)


def _gemini_schema(schema: dict) -> dict:
    # Inline the local Pydantic definitions and leave unsupported constraints to
    # the full local validator. Only carry the keywords used by Studio schemas.
    definitions = schema.get("$defs", {})
    nodes = 0

    def translate(node: dict, depth: int) -> dict:
        nonlocal nodes
        nodes += 1
        if depth > 16 or nodes > 512:
            raise ValueError("REFUSE_TURN_INPUT")
        if "$ref" in node:
            reference = node["$ref"]
            if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
                raise ValueError("REFUSE_TURN_INPUT")
            return translate(definitions[reference.removeprefix("#/$defs/")], depth + 1)
        result = {
            key: node[key] for key in (
                "type", "description", "enum", "required", "minItems", "maxItems", "minimum", "maximum",
            ) if key in node
        }
        if "properties" in node:
            result["properties"] = {key: translate(value, depth + 1) for key, value in node["properties"].items()}
        if "items" in node:
            result["items"] = translate(node["items"], depth + 1)
        if "additionalProperties" in node:
            extra = node["additionalProperties"]
            result["additionalProperties"] = extra if isinstance(extra, bool) else translate(extra, depth + 1)
        if "anyOf" in node:
            result["anyOf"] = [translate(branch, depth + 1) for branch in node["anyOf"]]
        return result

    return translate(schema, 0)


def _decode_result(response: dict, model: str) -> dict:
    if response.get("modelVersion") != model:
        raise ValueError("REFUSE_MODEL")
    feedback = response.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED"):
        raise ValueError("REFUSE_RESULT")
    candidates = response.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        raise ValueError("REFUSE_RESULT")
    candidate = candidates[0]
    reason = candidate.get("finishReason")
    if reason in ("MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL", "TOO_MANY_TOOL_CALLS") or any(
        key in candidate for key in ("groundingMetadata", "urlContextMetadata")
    ):
        raise ValueError("REFUSE_TOOL_ISOLATION")
    content = candidate.get("content")
    if reason != "STOP" or not isinstance(content, dict) or content.get("role") != "model":
        raise ValueError("REFUSE_RESULT")
    parts = content.get("parts")
    if not isinstance(parts, list) or not parts:
        raise ValueError("REFUSE_RESULT")
    text = []
    for part in parts:
        if not isinstance(part, dict) or part.keys() - {"text", "thought", "thoughtSignature"}:
            raise ValueError("REFUSE_TOOL_ISOLATION")
        if not isinstance(part.get("text"), str) or type(part.get("thought", False)) is not bool:
            raise ValueError("REFUSE_RESULT")
        if not part.get("thought"):
            text.append(part["text"])
    try:
        raw = "".join(text).encode("utf-8")
    except UnicodeError:
        raise ValueError("REFUSE_RESULT") from None
    if len(raw) > _MAX_RESULT_BYTES:
        raise ValueError("REFUSE_RESULT")
    return _decode_object(raw, "REFUSE_RESULT")


def _usage(response: dict) -> dict:
    metadata = response.get("usageMetadata")
    if isinstance(metadata, dict):
        inputs, outputs = metadata.get("promptTokenCount"), metadata.get("candidatesTokenCount")
        if type(inputs) is int and type(outputs) is int and inputs >= 0 and outputs >= 0:
            return {"status": "available", "input_tokens": inputs, "output_tokens": outputs}
    return {"status": "unavailable"}


def _validate_probe(result: dict) -> dict:
    if set(result) != {"ok"} or result["ok"] is not True:
        raise ValueError("REFUSE_RESULT")
    return result


class GeminiProvider:
    """One desktop connection with an in-memory session and revision."""

    def __init__(self):
        self._lock = threading.Lock()
        self._login: _Login | None = None
        self._session: _Session | None = None
        self._models: frozenset[str] = frozenset()
        self._refusal: str | None = None

    def _clear_session(self, refusal: str | None = None) -> None:
        self._session = None
        self._models = frozenset()
        self._refusal = refusal

    def _expire_session(self) -> None:
        if self._session is not None and self._session.expires <= time.monotonic():
            self._clear_session("REFUSE_AUTH_EXPIRED")

    @property
    def revision(self) -> str:
        with self._lock:
            self._expire_session()
            return self._session.revision if self._session is not None else ""

    def status(self) -> dict:
        managed = client_managed()
        try:
            config = _load_config()
            problem = None
        except ValueError as exc:
            problem = "REFUSE_GEMINI_CONFIG" if managed or str(exc) != "REFUSE_NOT_INSTALLED" else str(exc)
        installed = problem is None
        with self._lock:
            self._expire_session()
            if not installed:
                self._clear_session()
            elif self._session and (self._session.project, self._session.client_id) != (config.project, config.client_id):
                self._clear_session("REFUSE_ACCOUNT_CHANGED")
            return {
                **({"client_managed": True} if managed else {}),
                "states": {"installed": installed, "signed_in": self._session is not None},
                "available_models": sorted(self._models),
                "refusal": problem or self._refusal,
            }

    def refresh(self, *, timeout_seconds: int = 10) -> dict:
        previous_status = self.status()
        with self._lock:
            session = self._session
        if session is None:
            return previous_status
        try:
            models = _discover(session, time.monotonic() + timeout_seconds)
        except ValueError as exc:
            with self._lock:
                if self._session is session:
                    if str(exc) in ("REFUSE_AUTH_EXPIRED", "REFUSE_AUTH_POLICY"):
                        self._clear_session(str(exc))
                    else:
                        self._models = frozenset()
                        self._refusal = str(exc)
        else:
            with self._lock:
                if self._session is session:
                    self._models = models
                    self._refusal = None if models else "REFUSE_MODEL"
        return self.status()

    def start_login(self) -> dict:
        with self._lock:
            if self._login is not None and not self._login.done.is_set():
                raise ValueError("REFUSE_LOGIN_PENDING")
            config = _load_config()
            state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=")
            try:
                server = _CallbackServer(state)
            except OSError:
                raise ValueError("REFUSE_LOGIN_FAILED") from None
            login = _Login()
            self._login = login
            worker = threading.Thread(target=self._finish_login, args=(login, config, server, verifier), daemon=True)
            try:
                worker.start()
            except RuntimeError:
                self._login = None
                server.server_close()
                raise ValueError("REFUSE_LOGIN_FAILED") from None
            params = {
                "client_id": config.client_id,
                "redirect_uri": server.redirect_uri,
                "response_type": "code",
                "scope": " ".join(_SCOPES),
                "code_challenge_method": "S256",
                "code_challenge": challenge.decode("ascii"),
                "state": state,
                "access_type": "online",
                "prompt": "select_account",
            }
            return {"authorization_url": f"{_AUTH_URL}?{urlencode(params)}"}

    def _finish_login(self, login: _Login, config: _Config, server: _CallbackServer, verifier: str) -> None:
        try:
            deadline = time.monotonic() + _LOGIN_SECONDS
            with server:
                while not server.received and not login.done.is_set():
                    _remaining(deadline)
                    server.handle_request()
            if login.done.is_set():
                return
            if server.code is None:
                raise ValueError("REFUSE_LOGIN_FAILED")
            login_deadline = min(deadline, time.monotonic() + 15)
            session = _exchange(config, server, verifier, login_deadline)
            if login.done.is_set():
                return
            models = _discover(session, min(login_deadline, session.expires))
        except (ValueError, OSError) as exc:
            refusal = str(exc) if isinstance(exc, ValueError) else "REFUSE_LOGIN_FAILED"
            if refusal == "REFUSE_TIMEOUT":
                refusal = "REFUSE_LOGIN_FAILED"
            with self._lock:
                if self._login is login:
                    login.refusal = refusal
                    login.done.set()
        else:
            with self._lock:
                if self._login is login:
                    login.session, login.models = session, models
                    login.done.set()

    def wait_login(self, *, timeout_seconds: int) -> dict:
        with self._lock:
            login = self._login
        if login is None:
            raise ValueError("REFUSE_LOGIN_MISSING")
        if not login.done.wait(timeout_seconds):
            raise ValueError("REFUSE_TIMEOUT")
        with self._lock:
            if self._login is not login:
                raise ValueError("REFUSE_CANCELLED")
            self._login = None
            if login.refusal is not None:
                raise ValueError(login.refusal)
            if login.session is None or login.session.expires <= time.monotonic():
                raise ValueError("REFUSE_AUTH_EXPIRED")
            self._session, self._models = login.session, login.models
            self._refusal = None if login.models else "REFUSE_MODEL"
        return {"signed_in": True}

    def _cancel_login(self) -> None:
        if self._login is not None:
            self._login.session = None
            self._login.done.set()
            self._login = None

    def cancel_login(self) -> None:
        with self._lock:
            self._cancel_login()

    def close(self) -> None:
        with self._lock:
            self._cancel_login()
            self._clear_session()

    def probe(self, *, model: str, timeout_seconds: int, expected_revision: str | None = None) -> dict:
        report = self.run_turn(
            model=model, role_pack="Return the JSON object with ok set to true.",
            task_input='{"check":"studio-connection"}',
            output_schema={
                "type": "object", "properties": {"ok": {"type": "boolean"}},
                "required": ["ok"], "additionalProperties": False,
            },
            validate_result=_validate_probe, timeout_seconds=timeout_seconds, expected_revision=expected_revision,
        )
        return {"usage": report["usage"]}

    def run_turn(
        self, *, model: str, role_pack: str, task_input: str, output_schema: dict,
        validate_result: Callable[[dict], dict], timeout_seconds: int, expected_revision: str | None = None,
    ) -> dict:
        if not isinstance(model, str) or not _MODEL.fullmatch(model):
            raise ValueError("REFUSE_MODEL")
        if not all(isinstance(value, str) and value.strip() for value in (role_pack, task_input)):
            raise ValueError("REFUSE_TURN_INPUT")
        try:
            request = json.dumps({
                "systemInstruction": {"parts": [{"text": role_pack}]},
                "contents": [{"role": "user", "parts": [{"text": task_input}]}],
                "generationConfig": {
                    "candidateCount": 1, "maxOutputTokens": 8192,
                    "responseMimeType": "application/json", "responseJsonSchema": _gemini_schema(output_schema),
                },
            }, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            raise ValueError("REFUSE_TURN_INPUT") from None
        if len(request) > _MAX_REQUEST_BYTES:
            raise ValueError("REFUSE_TURN_INPUT")
        with self._lock:
            self._expire_session()
            session = self._session
            if session is None:
                raise ValueError(self._refusal or "REFUSE_SIGNED_OUT")
            if expected_revision is not None and expected_revision != session.revision:
                raise ValueError("REFUSE_ACCOUNT_CHANGED")
            if model not in self._models:
                raise ValueError("REFUSE_MODEL")
        deadline = time.monotonic() + timeout_seconds
        try:
            response = _request(
                _API_HOST, f"{_MODELS_PATH}/{model}:generateContent", deadline=deadline, body=request,
                headers={"Content-Type": "application/json", **session.headers()},
            )
        except ValueError as exc:
            with self._lock:
                if self._session is session and str(exc) == "REFUSE_AUTH_EXPIRED":
                    self._clear_session("REFUSE_AUTH_EXPIRED")
                elif self._session is session and str(exc) == "REFUSE_MODEL":
                    self._models = self._models - {model}
            raise
        candidate = _decode_result(response, model)
        try:
            result = validate_result(candidate)
        except ValueError:
            raise ValueError("REFUSE_RESULT") from None
        if not isinstance(result, dict):
            raise ValueError("REFUSE_RESULT")
        with self._lock:
            self._expire_session()
            if self._session is not session:
                raise ValueError(self._refusal or "REFUSE_ACCOUNT_CHANGED")
            if model not in self._models:
                raise ValueError("REFUSE_MODEL")
        return {"result": result, "usage": _usage(response)}
