"""Local JSONL client for the Codex App Server.

Each turn requires an App Server attestation for an ephemeral thread with a
fixed empty tool catalog, no environments, and no inherited instructions.
The connection must pass a synthetic structured-output probe before it can
release a managed result.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .redaction import redact_text
from .workflow_spec import WorkflowContractError


_APPROVED_ARGS = ["app-server"]
_CHATGPT_BASE_URL = "https://chatgpt.com/backend-api/"
_LAUNCH_ARGS = (
    *_APPROVED_ARGS,
    "--listen",
    "stdio://",
    "-c",
    'cli_auth_credentials_store="keyring"',
    "-c",
    'model_provider="openai"',
    "-c",
    f'chatgpt_base_url="{_CHATGPT_BASE_URL}"',
)
_ISOLATION_VERSION = "0.179.0"
_BASE_INSTRUCTIONS = "Return only the requested structured result."
_PROBE_INSTRUCTIONS = "Echo the supplied synthetic fixture exactly in the requested JSON object."
_CAPABILITIES = {"fresh_thread", "tool_denial", "structured_result"}
_MAX_FRAME = 1024 * 1024
_MAX_ROLE_PACK_BYTES = 32_000
_MAX_TASK_INPUT_BYTES = 640_000
# Reserve space for the JSON-RPC ID, thread ID and fixed turn parameters.
_TURN_FRAME_OVERHEAD = 4096
_UNAVAILABLE = {"status": "unavailable", "reason": "provider did not report usage"}
_SAFE_ITEMS = {"userMessage", "agentMessage", "reasoning"}
_AUTH_ORIGINS = {"auth.openai.com", "chatgpt.com"}
UNCONFIGURED_MODEL = "rr-model-not-configured"
_MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}")


def valid_model_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and _MODEL_ID.fullmatch(value) is not None
        and value != UNCONFIGURED_MODEL
        and redact_text(value) == value
    )


class CodexProviderError(WorkflowContractError):
    """A redacted provider failure with a machine-readable reason."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class CodexTransport(Protocol):
    def send(self, message: dict[str, object]) -> None: ...

    def receive(self, timeout: float) -> dict[str, object]: ...

    def close(self) -> None: ...


def _object(value: object, reason: str = "REFUSE_PROTOCOL") -> dict:
    if not isinstance(value, dict):
        raise CodexProviderError(reason)
    return value


def _id(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise CodexProviderError("REFUSE_PROTOCOL")
    return value


def _decode(data: str | bytes, reason: str) -> dict:
    def unique_object(pairs: list[tuple[str, object]]) -> dict:
        parsed = dict(pairs)
        if len(parsed) != len(pairs):
            raise CodexProviderError(reason)
        return parsed

    def invalid_constant(_: str) -> None:
        raise CodexProviderError(reason)

    try:
        value = json.loads(data, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise CodexProviderError(reason) from None
    return _object(value, reason)


def _encode_frame(message: dict, reason: str) -> bytes:
    try:
        return json.dumps(message, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode("utf-8") + b"\n"
    except (TypeError, ValueError, RecursionError):
        raise CodexProviderError(reason) from None


def _inputs(prompt: str, images: tuple[bytes, ...]) -> list[dict]:
    items = [{"type": "text", "text": prompt}]
    for image in images:
        if not isinstance(image, bytes) or not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise CodexProviderError("REFUSE_TURN_INPUT")
        items.append({"type": "image", "url": "data:image/png;base64," + base64.b64encode(image).decode("ascii")})
    return items


def validate_managed_turn_inputs(
    *, role_pack: str, task_input: str, output_schema: dict, images: tuple[bytes, ...] = (),
) -> None:
    """Check the wire bounds before claiming an external dispatch effect."""
    for value, limit in ((role_pack, _MAX_ROLE_PACK_BYTES), (task_input, _MAX_TASK_INPUT_BYTES)):
        if not isinstance(value, str) or not 0 < len(value) <= limit:
            raise CodexProviderError("REFUSE_TURN_INPUT")
        try:
            byte_count = len(value.encode("utf-8"))
        except UnicodeError:
            raise CodexProviderError("REFUSE_TURN_INPUT") from None
        if byte_count > limit:
            raise CodexProviderError("REFUSE_TURN_INPUT")
    if not isinstance(output_schema, dict):
        raise CodexProviderError("REFUSE_TURN_INPUT")
    turn_content = {"input": _inputs(task_input, images), "outputSchema": output_schema}
    if len(_encode_frame(turn_content, "REFUSE_TURN_INPUT")) > _MAX_FRAME - _TURN_FRAME_OVERHEAD:
        raise CodexProviderError("REFUSE_TURN_INPUT")


class StdioTransport:
    """One owned subprocess, pinned launch arguments, bounded JSONL input."""

    def __init__(self, executable: Path):
        env = {
            key: os.environ[key]
            for key in (
                "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
                "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR",
                "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
            )
            if key in os.environ
        }
        if not executable.is_absolute() or not executable.is_file():
            raise CodexProviderError("REFUSE_NOT_INSTALLED")
        self._cwd = tempfile.TemporaryDirectory(prefix="rr-codex-", ignore_cleanup_errors=True)
        try:
            self._process = subprocess.Popen(
                [str(executable), *_LAUNCH_ARGS],
                cwd=self._cwd.name,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError:
            self._cwd.cleanup()
            raise CodexProviderError("REFUSE_LAUNCH") from None

        self._stop = threading.Event()
        self._messages: queue.Queue[bytes | None] = queue.Queue(maxsize=32)
        self._writes: queue.Queue[bytes | None] = queue.Queue(maxsize=16)
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._writer = threading.Thread(target=self._write, daemon=True)
        self._reader.start()
        self._writer.start()

    def _enqueue(self, frame: bytes | None) -> None:
        while not self._stop.is_set():
            try:
                self._messages.put(frame, timeout=0.1)
                return
            except queue.Full:
                continue

    def _read(self) -> None:
        stdout = self._process.stdout
        assert stdout is not None
        try:
            while not self._stop.is_set():
                line = stdout.readline(_MAX_FRAME + 1)
                if not line:
                    break
                self._enqueue(line)
                if len(line) > _MAX_FRAME or not line.endswith(b"\n"):
                    break
        except OSError:
            pass
        finally:
            self._enqueue(None)

    def _write(self) -> None:
        stdin = self._process.stdin
        assert stdin is not None
        try:
            while not self._stop.is_set():
                frame = self._writes.get()
                if frame is None:
                    return
                stdin.write(frame)
                stdin.flush()
        except OSError:
            self._enqueue(None)

    def send(self, message: dict[str, object]) -> None:
        if self._stop.is_set() or self._process.poll() is not None:
            raise CodexProviderError("REFUSE_CONNECTION_LOST")
        frame = _encode_frame(message, "REFUSE_PROTOCOL")
        if len(frame) > _MAX_FRAME:
            raise CodexProviderError("REFUSE_PROTOCOL")
        try:
            self._writes.put_nowait(frame)
        except queue.Full:
            raise CodexProviderError("REFUSE_CONNECTION_LOST") from None

    def receive(self, timeout: float) -> dict[str, object]:
        try:
            line = self._messages.get(timeout=timeout)
        except queue.Empty:
            raise CodexProviderError("REFUSE_TIMEOUT") from None
        if line is None:
            raise CodexProviderError("REFUSE_CONNECTION_LOST")
        if len(line) > _MAX_FRAME or not line.endswith(b"\n"):
            raise CodexProviderError("REFUSE_PROTOCOL")
        return _decode(line, "REFUSE_PROTOCOL")

    def close(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        try:
            self._writes.put_nowait(None)
        except queue.Full:
            pass
        try:
            self._process.kill()
        except ProcessLookupError:
            pass
        self._process.wait(timeout=2)
        self._reader.join(timeout=1)
        self._writer.join(timeout=1)
        if not self._writer.is_alive():
            self._process.stdin.close()
        if not self._reader.is_alive():
            self._process.stdout.close()
        self._cwd.cleanup()


def _open_transport() -> CodexTransport:
    if os.name == "nt":
        app_data = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = (app_data / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe",)
    else:
        candidates = tuple(Path(prefix, "codex") for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"))
    for executable in candidates:
        if executable.is_absolute() and executable.is_file():
            return StdioTransport(executable.resolve())
    raise CodexProviderError("REFUSE_NOT_INSTALLED")


def _binding(provider: Mapping[str, object]) -> str:
    if (
        not isinstance(provider, Mapping)
        or set(provider) != {
            "provider_id", "transport_kind", "executable_id", "approved_arguments",
            "auth_mode", "organization_id", "requested_model", "capabilities",
        }
        or provider["provider_id"] != "codex-local"
        or provider["transport_kind"] != "app_server_stdio"
        or provider["executable_id"] != "approved-codex-cli"
        or provider["approved_arguments"] != _APPROVED_ARGS
    ):
        raise CodexProviderError("REFUSE_PROVIDER_BINDING")
    if provider["auth_mode"] != "managed_oauth":
        raise CodexProviderError("REFUSE_AUTH_POLICY")
    capabilities = provider["capabilities"]
    if (
        not isinstance(capabilities, list)
        or len(capabilities) != len(_CAPABILITIES)
        or not all(isinstance(item, str) for item in capabilities)
        or set(capabilities) != _CAPABILITIES
    ):
        raise CodexProviderError("REFUSE_PROVIDER_BINDING")
    for field in ("organization_id", "requested_model"):
        value = provider[field]
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise CodexProviderError("REFUSE_PROVIDER_BINDING")
    return provider["requested_model"]


def _deadline(timeout_seconds: int) -> float:
    if type(timeout_seconds) is not int or not 0 < timeout_seconds <= 900:
        raise CodexProviderError("REFUSE_TIMEOUT")
    return time.monotonic() + timeout_seconds


def _error_reason(info: object) -> str:
    if isinstance(info, dict):
        for kind in (
            "httpConnectionFailed", "responseStreamConnectionFailed",
            "responseStreamDisconnected", "responseTooManyFailedAttempts",
        ):
            variant = info.get(kind)
            if isinstance(variant, dict):
                code = variant.get("httpStatusCode")
                if code in (401, 403):
                    return "REFUSE_AUTH_EXPIRED"
                if code == 429:
                    return "REFUSE_RATE_LIMIT"
                return "REFUSE_CONNECTION_LOST"
    if info == "unauthorized":
        return "REFUSE_AUTH_EXPIRED"
    if info in ("rateLimitExceeded", "usageLimitExceeded"):
        return "REFUSE_RATE_LIMIT"
    if info == "modelNotFound":
        return "REFUSE_MODEL"
    if info == "sandboxError":
        return "REFUSE_TOOL_ISOLATION"
    if info in ("inferenceHookDenied", "misalignmentPolicyViolation", "cyberPolicy", "bioPolicy"):
        return "REFUSE_PROVIDER_RESPONSE"
    return "REFUSE_PROVIDER_ERROR"


def _usage() -> dict[str, object]:
    return dict(_UNAVAILABLE)


class CodexProvider:
    """Single-owner App Server connection for a trusted local backend.

    The transport factory is trusted host code. Isolation is checked against
    the App Server response on every thread.
    """

    def __init__(
        self,
        provider: Mapping[str, object],
        *,
        transport_factory: Callable[[], CodexTransport] = _open_transport,
    ):
        self._model = _binding(provider)
        self._factory = transport_factory
        self._transport: CodexTransport | None = None
        self._notifications: deque[dict] = deque()
        self._started_threads: set[str] = set()
        self._next_id = 0
        self._pending_login: str | None = None
        self._server_version: str | None = None
        self._probe_passed = False
        self._probed_account: str | None = None
        self._catalog_account: str | None = None
        self.revision = ""

    def __enter__(self) -> CodexProvider:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        transport, self._transport = self._transport, None
        self._notifications.clear()
        self._started_threads.clear()
        self._pending_login = None
        self._server_version = None
        self._probe_passed = False
        self._probed_account = None
        self._catalog_account = None
        self.revision = ""
        if transport is not None:
            transport.close()

    def _connect(self, deadline: float) -> None:
        if self._transport is not None:
            return
        self._transport = self._factory()
        result = self._request(
            "initialize",
            {
                "clientInfo": {"name": "realityrode", "title": "RealityRode", "version": "1.0.0"},
                "capabilities": {"experimentalApi": True},
            },
            deadline,
        )
        user_agent = result.get("userAgent")
        if isinstance(user_agent, str):
            product = user_agent.partition(" ")[0]
            self._server_version = product.partition("/")[2]
        self._transport.send({"method": "initialized"})

    def _receive(self, deadline: float, cancel: threading.Event | None = None) -> dict:
        transport = self._transport
        assert transport is not None
        while True:
            if cancel is not None and cancel.is_set():
                raise CodexProviderError("REFUSE_CANCELLED")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CodexProviderError("REFUSE_TIMEOUT")
            try:
                message = transport.receive(min(remaining, 0.1) if cancel is not None else remaining)
                break
            except CodexProviderError as exc:
                if exc.reason != "REFUSE_TIMEOUT" or cancel is None:
                    raise
        if "method" in message and "id" in message:
            request_id = message["id"]
            if type(request_id) not in (int, str):
                raise CodexProviderError("REFUSE_PROTOCOL")
            transport.send({"id": request_id, "error": {"code": -32601, "message": "Request denied"}})
            if message["method"] == "account/chatgptAuthTokens/refresh":
                raise CodexProviderError("REFUSE_AUTH_POLICY")
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        return message

    def _request(self, method: str, params: dict | None, deadline: float) -> dict:
        transport = self._transport
        assert transport is not None
        request_id = self._next_id
        self._next_id += 1
        transport.send({"id": request_id, "method": method, "params": params})
        while True:
            message = self._receive(deadline)
            if type(message.get("id")) is int and message["id"] == request_id:
                if "error" in message:
                    failure = _object(message["error"])
                    code = failure.get("code")
                    if code in (401, 403):
                        raise CodexProviderError("REFUSE_AUTH_EXPIRED")
                    if code == 429:
                        raise CodexProviderError("REFUSE_RATE_LIMIT")
                    if method in ("thread/start", "configRequirements/read", "hooks/list"):
                        raise CodexProviderError("REFUSE_TOOL_ISOLATION")
                    raise CodexProviderError("REFUSE_PROVIDER_ERROR")
                return _object(message.get("result"))
            if "id" in message or not isinstance(message.get("method"), str):
                raise CodexProviderError("REFUSE_PROTOCOL")
            if len(self._notifications) >= 64:
                raise CodexProviderError("REFUSE_PROTOCOL")
            if method in ("thread/start", "turn/start", "account/login/start") or (
                self._pending_login is not None and message["method"] == "account/login/completed"
            ):
                self._notifications.append(message)

    def _notification(self, deadline: float, cancel: threading.Event | None = None) -> dict:
        if cancel is not None and cancel.is_set():
            raise CodexProviderError("REFUSE_CANCELLED")
        message = self._notifications.popleft() if self._notifications else self._receive(deadline, cancel)
        if "id" in message or not isinstance(message.get("method"), str):
            raise CodexProviderError("REFUSE_PROTOCOL")
        return message

    def _account(self, deadline: float) -> str | None:
        result = self._request("account/read", {"refreshToken": False}, deadline)
        account = result.get("account")
        if account is None:
            raise CodexProviderError("REFUSE_SIGNED_OUT")
        account = _object(account)
        if (
            account.get("type") != "chatgpt"
            or result.get("requiresOpenaiAuth") is not True
        ):
            raise CodexProviderError("REFUSE_AUTH_POLICY")
        user_id = result.get("userId")
        if isinstance(user_id, str) and user_id:
            return "user:" + user_id
        email = account.get("email")
        return "email:" + email if isinstance(email, str) and email else None

    def _available_models(self, deadline: float) -> list[str]:
        params: dict[str, object] = {"limit": 100, "modelProvider": "openai"}
        seen_cursors = set()
        available: dict[str, None] = {}
        while True:
            result = self._request("model/list", params, deadline)
            models = result.get("data")
            if not isinstance(models, list) or len(models) > params["limit"]:
                raise CodexProviderError("REFUSE_PROTOCOL")
            for entry in models:
                model = _object(entry)
                model_id = model.get("id")
                if valid_model_id(model_id) and model.get("hidden") is not True:
                    available[model_id] = None
            cursor = result.get("nextCursor")
            if cursor is None:
                return list(available)
            cursor = _id(cursor)
            if cursor in seen_cursors or len(seen_cursors) >= 9:
                raise CodexProviderError("REFUSE_PROTOCOL")
            seen_cursors.add(cursor)
            params["cursor"] = cursor

    def status(self, *, timeout_seconds: int = 10) -> dict[str, object]:
        return self._status(_deadline(timeout_seconds))

    def select_model(self, model: str, *, timeout_seconds: int = 10) -> dict[str, object]:
        if not valid_model_id(model):
            raise CodexProviderError("REFUSE_MODEL")
        return self._status(_deadline(timeout_seconds), select_model=model)

    def _status(self, deadline: float, *, select_model: str | None = None) -> dict[str, object]:
        states = {
            "installed": False,
            "signed_in": False,
            "model_available": False,
            "probe": "unverified",
            "execution_permitted": False,
        }
        try:
            self._connect(deadline)
            states["installed"] = True
            account = self._account(deadline)
            states["signed_in"] = True
            available_models = self._available_models(deadline)
            if self._probe_passed and account != self._probed_account:
                raise CodexProviderError("REFUSE_ACCOUNT_CHANGED")
            # Per-connection epoch, never an identifier derived from the account.
            if self._catalog_account != account:
                self._catalog_account = account
                self.revision = uuid.uuid4().hex if account else ""
            model = self._model if select_model is None else select_model
            report = {"states": states, "available_models": available_models, "refusal": None}
            if model not in available_models:
                if select_model is None:
                    self._probe_passed = False
                    self._probed_account = None
                return {**report, "refusal": "REFUSE_MODEL"}
            if model != self._model:
                self._model = model
                self._probe_passed = False
                self._probed_account = None
            states["model_available"] = True
            if self._probe_passed:
                states["probe"] = "passed"
                states["execution_permitted"] = True
            return report
        except CodexProviderError as exc:
            if exc.reason != "REFUSE_NOT_INSTALLED":
                states["installed"] = True
            if self._pending_login is None:
                self.close()
            return {"states": states, "available_models": [], "refusal": exc.reason}

    def start_login(self, *, timeout_seconds: int = 10) -> dict[str, object]:
        """Begin managed browser OAuth. Keep this connection open through completion."""
        if self._pending_login is not None:
            raise CodexProviderError("REFUSE_LOGIN_PENDING")
        deadline = _deadline(timeout_seconds)
        self._probe_passed = False
        self._probed_account = None
        try:
            self._connect(deadline)
            self._requirements(deadline)
            result = self._request("account/login/start", {"type": "chatgpt"}, deadline)
            if result.get("type") != "chatgpt" or not isinstance(result.get("authUrl"), str):
                raise CodexProviderError("REFUSE_AUTH_POLICY")
            url = result["authUrl"]
            parsed = urlsplit(url)
            if (
                len(url) > 8192
                or "\\" in url
                or any(character.isspace() or ord(character) < 32 for character in url)
                or parsed.scheme != "https"
                or parsed.netloc not in _AUTH_ORIGINS
            ):
                raise CodexProviderError("REFUSE_AUTH_POLICY")
            self._pending_login = _id(result.get("loginId"))
            return {"login_id": self._pending_login, "authorization_url": url}
        except ValueError as exc:
            self.close()
            if isinstance(exc, CodexProviderError):
                raise
            raise CodexProviderError("REFUSE_AUTH_POLICY") from None

    def wait_login(self, *, timeout_seconds: int = 120) -> dict[str, object]:
        if self._pending_login is None:
            raise CodexProviderError("REFUSE_LOGIN_MISSING")
        deadline = _deadline(timeout_seconds)
        while True:
            message = self._notification(deadline)
            if message["method"] != "account/login/completed":
                continue
            result = _object(message.get("params"))
            if result.get("loginId") != self._pending_login:
                continue
            self._pending_login = None
            if result.get("success") is not True:
                raise CodexProviderError("REFUSE_LOGIN_FAILED")
            self._account(deadline)
            return {"signed_in": True}

    def cancel_login(self, *, timeout_seconds: int = 10) -> None:
        if self._pending_login is None:
            raise CodexProviderError("REFUSE_LOGIN_MISSING")
        try:
            response = self._request(
                "account/login/cancel", {"loginId": self._pending_login}, _deadline(timeout_seconds)
            )
            if response.get("status") != "canceled":
                raise CodexProviderError("REFUSE_LOGIN_CANCEL")
        finally:
            self.close()

    def _interrupt(self, thread_id: str, turn_id: str) -> None:
        try:
            self._request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, _deadline(1))
        except CodexProviderError:
            pass  # Closing the owned process is the fallback. Never replay a turn.

    def _turn(
        self,
        prompt: str,
        schema: dict,
        deadline: float,
        cancel: threading.Event | None,
        *,
        role_pack: str | None = None,
        images: tuple[bytes, ...] = (),
        before_send: Callable[[], None] | None = None,
    ) -> dict:
        if cancel is not None and cancel.is_set():
            raise CodexProviderError("REFUSE_CANCELLED")
        if self._server_version != _ISOLATION_VERSION:
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        self._check_hook_requirements(deadline)
        sandbox = {"type": "readOnly", "networkAccess": False}
        parameters = {
            "model": self._model, "modelProvider": "openai", "sandbox": "read-only",
            "approvalPolicy": "never", "ephemeral": True,
            "isolatedDynamicTools": True, "dynamicTools": [], "environments": [],
            "allowProviderModelFallback": False,
            "baseInstructions": _BASE_INSTRUCTIONS,
            "developerInstructions": role_pack if role_pack is not None else _PROBE_INSTRUCTIONS,
            "config": {"features.hooks": False},
        }
        settings = self._request("thread/start", parameters, deadline)
        if settings.get("model") != self._model or settings.get("modelProvider") != "openai":
            raise CodexProviderError("REFUSE_MODEL")
        actual_sandbox = _object(settings.get("sandbox"), "REFUSE_TOOL_ISOLATION")
        if (
            settings.get("isolatedDynamicTools") is not True
            or settings.get("instructionSources") != []
            or actual_sandbox.get("type") != "readOnly"
            or actual_sandbox.get("networkAccess", False) is not False
            or settings.get("approvalPolicy") != "never"
        ):
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        thread = _object(settings.get("thread"))
        if (
            thread.get("cliVersion") != _ISOLATION_VERSION
            or thread.get("ephemeral") is not True
            or thread.get("environments") != []
        ):
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        thread_id = _id(thread.get("id"))
        if thread_id in self._started_threads:
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        self._started_threads.add(thread_id)
        self._check_thread_hooks(thread_id, deadline)
        if cancel is not None and cancel.is_set():
            raise CodexProviderError("REFUSE_CANCELLED")
        if before_send is not None:
            before_send()
        response = self._request(
            "turn/start",
            {"threadId": thread_id, "input": _inputs(prompt, images),
             "sandboxPolicy": sandbox, "approvalPolicy": "never", "environments": [],
             "outputSchema": schema},
            deadline,
        )
        turn_id = _id(_object(response.get("turn")).get("id"))
        try:
            return self._turn_result(thread_id, turn_id, deadline, cancel)
        except CodexProviderError:
            self._interrupt(thread_id, turn_id)
            raise

    def _check_hook_requirements(self, deadline: float) -> None:
        requirements = self._requirements(deadline)
        features = requirements.get("featureRequirements")
        if features is not None:
            features = _object(features, "REFUSE_TOOL_ISOLATION")
        if requirements.get("hooks") is not None or any(
            (features or {}).get(feature) is True for feature in ("hooks", "codex_hooks")
        ):
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")

    def _requirements(self, deadline: float) -> dict:
        result = self._request("configRequirements/read", None, deadline)
        if "requirements" not in result:
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        requirements = result["requirements"]
        if requirements is None:
            return {}
        requirements = _object(requirements, "REFUSE_TOOL_ISOLATION")
        if (
            requirements.get("cliAuthCredentialsStore") not in (None, "keyring")
            or requirements.get("chatgptBaseUrl") not in (None, _CHATGPT_BASE_URL, _CHATGPT_BASE_URL.rstrip("/"))
        ):
            raise CodexProviderError("REFUSE_AUTH_POLICY")
        return requirements

    def _check_thread_hooks(self, thread_id: str, deadline: float) -> None:
        data = self._request("hooks/list", {"threadId": thread_id}, deadline).get("data")
        if not isinstance(data, list) or len(data) != 1:
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        inventory = _object(data[0], "REFUSE_TOOL_ISOLATION")
        if any(inventory.get(key) != [] for key in ("hooks", "warnings", "errors")):
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")

    def _turn_result(
        self,
        thread_id: str,
        turn_id: str,
        deadline: float,
        cancel: threading.Event | None,
    ) -> dict:
        usage = _usage()
        final_text = None
        while True:
            event = self._notification(deadline, cancel)
            method = event["method"]
            if method == "account/updated":
                if _object(event.get("params")).get("authMode") != "chatgpt":
                    raise CodexProviderError("REFUSE_AUTH_EXPIRED")
                raise CodexProviderError("REFUSE_ACCOUNT_CHANGED")
            if method not in (
                "item/started", "item/completed", "turn/completed", "thread/tokenUsage/updated",
                "model/rerouted", "turn/diff/updated", "hook/started", "hook/completed",
            ):
                continue
            params = _object(event.get("params"))
            if params.get("threadId") != thread_id:
                continue
            if method == "turn/completed":
                turn = _object(params.get("turn"))
                if turn.get("id") != turn_id:
                    continue
                if turn.get("status") == "interrupted":
                    raise CodexProviderError("REFUSE_INTERRUPTED")
                if turn.get("status") == "failed":
                    error = turn.get("error")
                    info = error.get("codexErrorInfo") if isinstance(error, dict) else None
                    raise CodexProviderError(_error_reason(info))
                if turn.get("status") != "completed" or not isinstance(final_text, str):
                    raise CodexProviderError("REFUSE_RESULT")
                items = turn.get("items", [])
                if not isinstance(items, list):
                    raise CodexProviderError("REFUSE_PROTOCOL")
                for item in items:
                    self._item_kind(_object(item))
                return {"result": _decode(final_text, "REFUSE_RESULT"), "usage": usage}
            if params.get("turnId") != turn_id and not (
                method in ("hook/started", "hook/completed") and params.get("turnId") is None
            ):
                continue
            if method == "model/rerouted":
                raise CodexProviderError("REFUSE_MODEL")
            if method in ("turn/diff/updated", "hook/started", "hook/completed"):
                raise CodexProviderError("REFUSE_TOOL_ISOLATION")
            if method == "thread/tokenUsage/updated":
                total = _object(_object(params.get("tokenUsage")).get("total"))
                tokens = {"input_tokens": total.get("inputTokens"), "output_tokens": total.get("outputTokens")}
                if all(type(count) is int and count >= 0 for count in tokens.values()):
                    usage = {"status": "available", **tokens}
            else:
                item = _object(params.get("item"))
                kind = self._item_kind(item)
                if (
                    method == "item/completed" and kind == "agentMessage"
                    and item.get("phase") in (None, "final_answer")
                ):
                    if final_text is not None or not isinstance(item.get("text"), str):
                        raise CodexProviderError("REFUSE_RESULT")
                    final_text = item.get("text")

    @staticmethod
    def _item_kind(item: dict) -> str:
        kind = item.get("type")
        if not isinstance(kind, str) or kind not in _SAFE_ITEMS:
            raise CodexProviderError("REFUSE_TOOL_ISOLATION")
        return kind

    def probe(
        self,
        *,
        synthetic_input: str,
        timeout_seconds: int,
        cancel: threading.Event | None = None,
        include_models: bool = False,
    ) -> dict[str, object]:
        if not isinstance(synthetic_input, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", synthetic_input):
            raise CodexProviderError("REFUSE_PROBE_INPUT")
        self._probe_passed = False
        self._probed_account = None
        deadline = _deadline(timeout_seconds)
        snapshot = self._status(deadline)
        states = snapshot["states"]
        if not include_models:
            snapshot.pop("available_models")
        report = {**snapshot, "probe": {"synthetic": True, "strict_output_check": "unverified", "usage": _usage()}}
        if snapshot["refusal"] is not None:
            return {**report, "refusal": snapshot["refusal"]}
        expected = {"echo": synthetic_input}
        schema = {
            "type": "object",
            "properties": {"echo": {"type": "string"}},
            "required": ["echo"],
            "additionalProperties": False,
        }
        try:
            account = self._account(deadline)
            if account is None:
                raise CodexProviderError("REFUSE_AUTH_POLICY")
            if account != self._catalog_account:
                raise CodexProviderError("REFUSE_ACCOUNT_CHANGED")
            result = self._turn(
                f"Return a JSON object with the single field echo and the exact string {synthetic_input}.",
                schema, deadline, cancel,
            )
            report["probe"]["usage"] = result["usage"]
            if result["result"] != expected:
                raise CodexProviderError("REFUSE_RESULT")
            if self._account(deadline) != account:
                raise CodexProviderError("REFUSE_ACCOUNT_CHANGED")
        except CodexProviderError as exc:
            if exc.reason == "REFUSE_RESULT":
                report["probe"]["strict_output_check"] = "failed"
            if include_models and exc.reason in {"REFUSE_ACCOUNT_CHANGED", "REFUSE_AUTH_EXPIRED", "REFUSE_SIGNED_OUT"}:
                report["available_models"] = []
            states["probe"] = "failed"
            self.close()
            return {**report, "refusal": exc.reason}
        states["probe"] = report["probe"]["strict_output_check"] = "passed"
        self._probed_account = account
        states["execution_permitted"] = self._probe_passed = True
        return {**report, "refusal": None}

    def run_turn(
        self,
        *,
        role_pack: str,
        task_input: str,
        output_schema: dict,
        validate_result: Callable[[Mapping[str, object]], dict],
        timeout_seconds: int,
        cancel: threading.Event | None = None,
        images: tuple[bytes, ...] = (),
        before_send: Callable[[], None] | None = None,
    ) -> dict[str, object]:
        """Run inside the probed connection and validate before releasing output."""
        validate_managed_turn_inputs(role_pack=role_pack, task_input=task_input, output_schema=output_schema, images=images)
        if not self._probe_passed:
            raise CodexProviderError("REFUSE_PROVIDER")
        deadline = _deadline(timeout_seconds)
        try:
            if self._account(deadline) != self._probed_account:
                raise CodexProviderError("REFUSE_ACCOUNT_CHANGED")
            result = self._turn(
                task_input, output_schema, deadline, cancel, role_pack=role_pack, images=images, before_send=before_send,
            )
            if self._account(deadline) != self._probed_account:
                raise CodexProviderError("REFUSE_ACCOUNT_CHANGED")
            try:
                validated = validate_result(result["result"])
            except ValueError:
                raise CodexProviderError("REFUSE_RESULT") from None
            return {"result": _object(validated, "REFUSE_RESULT"), "usage": result["usage"]}
        except CodexProviderError:
            self.close()
            raise


def probe_provider(
    provider: Mapping[str, object], *, synthetic_input: str, timeout_seconds: int,
) -> dict[str, object]:
    with CodexProvider(provider) as connection:
        return connection.probe(synthetic_input=synthetic_input, timeout_seconds=timeout_seconds)
