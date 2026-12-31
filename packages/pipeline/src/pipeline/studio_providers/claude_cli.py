"""Draft with the operator's own installed Claude Code, one bounded request at a time.

Studio starts the unmodified `claude` program and reads its reply. It never reads, stores
or passes on a sign-in token. Each request runs in an empty folder with tools, project
instructions, hooks and MCP servers off, and the program's own start-up report must
confirm that before a reply is released. Personal settings files are ignored, so a
language or output style cannot change a draft, and a key or gateway set there cannot
receive the prompt or the bill. Only the operator's own Claude Code sign-in is used.

Prompts go through stdin. The response format is a command argument, because the CLI
accepts it no other way. For a new workflow it contains the organization's role and
policy IDs.
"""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import threading
import time
from uuid import uuid4

from ..codex_provider import CodexProviderError, valid_model_id, validate_managed_turn_inputs

CLAUDE_CLI = "claude-local"
# The oldest version these flags and reports were tested with.
MINIMUM_VERSION = (2, 1, 358)
ALIASES = ("sonnet", "opus", "haiku")
MODELS = (*ALIASES, "claude-sonnet-5-6", "claude-opus-5-6", "claude-haiku-5-5")
MAX_TURNS = 3
_ASK_SECONDS = 10  # Every catalog request waits for these short questions.
_MAX_OUTPUT = 8 * 1024 * 1024
_MAX_COMMAND = 30_000  # Windows allows 32,767 characters.
_NO_SETTINGS = ("--setting-sources", "")
# Other Claude Code sessions on this computer can otherwise add text to a request.
_NO_MESSAGES = ("--settings", '{"crossSessionInbound":"refuse"}')
_BILLING = {"claude.ai": "subscription", "api_key": "api", "api_key_helper": "api"}
# What the program needs to start and find the operator's own sign-in. Anthropic keys,
# tokens and endpoints from the dashboard's environment are left out on purpose.
_ENVIRONMENT = (
    "HOME", "USERPROFILE", "USER", "LOGNAME", "USERNAME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP", "TMPDIR",
    "LANG", "LC_ALL", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
    "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "NODE_EXTRA_CA_CERTS",
)


_SWITCHES = {
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
    # Without this, "@path" in the text sends that file's content, even with every tool off.
    "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
    # A usage limit should be reported soon, not retried until the deadline.
    "CLAUDE_CODE_MAX_RETRIES": "2",
}


def _environment() -> dict[str, str]:
    return {**{name: os.environ[name] for name in _ENVIRONMENT if name in os.environ}, **_SWITCHES}


def find_executable() -> Path | None:
    """Find the installed program. Relative PATH entries could point into a project."""
    name = "claude.exe" if os.name == "nt" else "claude"
    folders = [Path(entry) for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    for folder in (*folders, Path.home() / ".local" / "bin"):
        if not folder.is_absolute():
            continue
        candidates = [folder / name]
        if os.name == "nt":
            # npm adds a batch file. Starting that would pass arguments through a shell.
            candidates.append(folder / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / name)
        for candidate in candidates:
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
    return None


class ClaudeCli:
    """The connection used by the Studio worker. The program owns the account."""

    def __init__(self, find: Callable[[], Path | None] | None = None,
                 environment: Callable[[], dict[str, str]] = _environment, ask_seconds: float | None = None):
        self.ask_seconds = ask_seconds
        self._find = find or find_executable
        self._environment = environment
        self._lock = threading.Lock()
        self._running: _Process | None = None
        self._versions: dict[tuple, tuple[int, ...]] = {}
        self._account: bytes | None = None
        self._billing: str | None = None
        self.revision = ""

    def close(self) -> None:
        """End a running request and everything it started."""
        with self._lock:
            running = self._running
        if running is not None:
            running.cancel()

    # Connection

    def status(self) -> dict:
        installed, billing, refusal = False, None, None
        try:
            executable = self._executable()
            installed = True
            billing = self._sign_in(executable)
        except ValueError as exc:
            refusal = str(exc)
            installed = installed or refusal != "REFUSE_NOT_INSTALLED"
            self._account, self._billing, self.revision = None, None, ""
        return {
            "states": {"installed": installed, "signed_in": billing is not None},
            "available_models": list(MODELS) if billing else [], "refusal": refusal, "billing": billing,
        }

    def _executable(self) -> Path:
        executable = self._find()
        if executable is None:
            raise ValueError("REFUSE_NOT_INSTALLED")
        try:
            info = executable.stat()
        except OSError:
            raise ValueError("REFUSE_NOT_INSTALLED") from None
        key = (str(executable), info.st_mtime_ns, info.st_size)
        if key not in self._versions:
            found = re.match(r"(\d+)\.(\d+)\.(\d+)", self._ask(executable, "--version"))
            if not found:
                raise ValueError("REFUSE_CLI_VERSION")
            self._versions = {key: tuple(map(int, found.groups()))}
        if self._versions[key] < MINIMUM_VERSION:
            raise ValueError("REFUSE_CLI_VERSION")
        return executable

    def _ask(self, executable: Path, *arguments: str) -> str:
        with tempfile.TemporaryDirectory(prefix="rr-claude-", ignore_cleanup_errors=True) as folder:
            try:
                running = _Process([str(executable), *arguments], Path(folder), self._environment())
            except OSError:
                raise ValueError("REFUSE_LAUNCH") from None
            try:
                return running.finish(b"", self.ask_seconds or _ASK_SECONDS).decode("utf-8", "replace")
            finally:
                running.end()

    def _sign_in(self, executable: Path) -> str:
        """Return who pays. Keep only a digest of the account, to notice a change."""
        report = _object(self._ask(executable, *_NO_SETTINGS, "auth", "status", "--json"))
        if report.get("loggedIn") is not True:
            raise ValueError("REFUSE_SIGNED_OUT")
        billing = _BILLING.get(str(report.get("authMethod")))
        if billing is None or report.get("apiProvider") != "firstParty":
            raise ValueError("REFUSE_AUTH_POLICY")
        fields = ("authMethod", "apiKeySource", "email", "orgId", "subscriptionType", "configDirectory")
        account = hashlib.sha256(json.dumps([str(executable), *(report.get(name) for name in fields)]).encode()).digest()
        if account != self._account:
            self._account, self.revision = account, uuid4().hex
        self._billing = billing
        return billing

    def _check(self, revision: str) -> Path:
        """Ask the program again. The operator may have changed accounts outside Studio."""
        executable = self._executable()
        self._sign_in(executable)
        if not revision or revision != self.revision:
            raise ValueError("REFUSE_ACCOUNT_CHANGED")
        return executable

    # Requests

    def probe(self, *, model: str, expected_revision: str, timeout_seconds: int) -> dict:
        def validate(candidate: dict) -> dict:
            if candidate != {"ok": True}:
                raise ValueError("REFUSE_RESULT")
            return candidate

        return self.run_turn(
            model=model, expected_revision=expected_revision, role_pack="Return the requested JSON object.",
            task_input='Return {"ok": true}.', validate_result=validate, timeout_seconds=timeout_seconds,
            output_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
                           "additionalProperties": False},
        )

    def run_turn(
        self, *, model: str, role_pack: str, task_input: str, output_schema: dict,
        validate_result: Callable[[dict], dict], timeout_seconds: int, expected_revision: str,
    ) -> dict:
        if not valid_model_id(model):
            raise ValueError("REFUSE_MODEL")
        try:
            validate_managed_turn_inputs(role_pack=role_pack, task_input=task_input, output_schema=output_schema)
        except CodexProviderError as exc:
            raise ValueError(exc.reason) from None
        deadline = time.monotonic() + timeout_seconds
        executable = self._check(expected_revision)
        with tempfile.TemporaryDirectory(prefix="rr-claude-", ignore_cleanup_errors=True) as folder:
            work, instructions = Path(folder, "empty"), Path(folder, "instructions.txt")
            work.mkdir()
            instructions.write_text(role_pack, encoding="utf-8", newline="\n")
            command = [
                str(executable), "-p", "--output-format", "stream-json", "--verbose", "--include-hook-events",
                "--json-schema", json.dumps(output_schema, separators=(",", ":")), "--model", model,
                *_NO_SETTINGS, *_NO_MESSAGES, "--tools", "", "--strict-mcp-config", "--safe-mode", "--no-session-persistence",
                "--max-turns", str(MAX_TURNS), "--system-prompt-file", str(instructions),
            ]
            if len(subprocess.list2cmdline(command)) > _MAX_COMMAND:
                raise ValueError("REFUSE_TURN_INPUT")
            output = self._run(command, work, task_input, deadline)
        events = _events(output)
        _check_isolation(events, self._billing, direct="ANTHROPIC_BASE_URL" not in self._environment())
        reply = _reply(events, model)
        # Release nothing if the account changed while the request was running.
        self._check(expected_revision)
        try:
            result = validate_result(reply["structured_output"])
        except ValueError:
            raise ValueError("REFUSE_RESULT") from None
        if not isinstance(result, dict):
            raise ValueError("REFUSE_RESULT")
        return {"result": result, "usage": _usage(reply)}

    def _run(self, command: list[str], folder: Path, task: str, deadline: float) -> bytes:
        with self._lock:
            if self._running is not None:
                raise ValueError("REFUSE_BACKEND_BUSY")
            try:
                running = self._running = _Process(command, folder, self._environment())
            except OSError:
                raise ValueError("REFUSE_LAUNCH") from None
        try:
            return running.finish(task.encode("utf-8"), max(deadline - time.monotonic(), 0.1))
        finally:
            running.end()
            with self._lock:
                self._running = None


_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class _Process:
    """One request in its own process tree, which always ends with the request."""

    def __init__(self, command: list[str], folder: Path, environment: dict[str, str]):
        self._cancelled = False
        self._ending = threading.Lock()  # A cancel can arrive while the request is ending.
        self._job = _windows_job() if os.name == "nt" else None
        try:
            self._process = subprocess.Popen(
                command, cwd=folder, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW, start_new_session=os.name != "nt",
            )
        except BaseException:
            _close_job(self._job)
            raise
        if self._job is not None and not _assign(self._job, self._process):
            self.end()
            raise OSError("The process could not be contained")

    def finish(self, task: bytes, seconds: float) -> bytes:
        try:
            output, _ = self._process.communicate(task, timeout=seconds)
        except subprocess.TimeoutExpired:
            raise ValueError("REFUSE_TIMEOUT") from None
        if self._cancelled:
            raise ValueError("REFUSE_CANCELLED")
        if len(output) > _MAX_OUTPUT:
            raise ValueError("REFUSE_RESPONSE_SIZE")
        return output

    def cancel(self) -> None:
        self._cancelled = True
        with self._ending:
            self._stop()

    def _stop(self) -> None:
        if self._job is not None:
            _terminate(self._job)
        elif os.name != "nt":
            try:
                os.killpg(self._process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if self._process.poll() is None:
            self._process.kill()

    def end(self) -> None:
        with self._ending:
            self._stop()
            job, self._job = self._job, None
            _close_job(job)
        try:
            self._process.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            pass


# A Windows job ends every process in it when Studio's worker goes away, even if the
# worker itself is stopped by force.
def _windows_job():
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("Basic", Basic), ("IoCounters", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel = _kernel()
    job = kernel.CreateJobObjectW(None, None)
    limits = Extended()
    limits.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        _close_job(job)
        raise OSError("A Windows job is unavailable")
    return job


def _kernel():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel


def _assign(job, process: subprocess.Popen) -> bool:
    return bool(_kernel().AssignProcessToJobObject(job, int(process._handle)))


def _terminate(job) -> None:
    _kernel().TerminateJobObject(job, 1)


def _close_job(job) -> None:
    if job:
        _kernel().CloseHandle(job)


# Replies. Provider text never leaves this module, only fixed refusals.


def _object(text: str | bytes) -> dict:
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("REFUSE_PROTOCOL") from None
    if not isinstance(value, dict):
        raise ValueError("REFUSE_PROTOCOL")
    return value


def _events(output: bytes) -> list[dict]:
    return [_object(line) for line in output.splitlines() if line.strip()]


def _check_isolation(events: list[dict], billing: str | None, *, direct: bool) -> None:
    """Refuse a reply unless the program reports that nothing extra was loaded or in between."""
    # Company-managed hooks still run in safe mode. Report them instead of drafting with them.
    if any(str(event.get("subtype", "")).startswith("hook_") for event in events):
        raise ValueError("REFUSE_MANAGED_SETTINGS")
    start = next((event for event in events if event.get("type") == "system" and event.get("subtype") == "init"), None)
    if start is None:
        # Without a sign-in the program can stop before it reports.
        reply = next((event for event in events if event.get("type") == "result"), {})
        raise ValueError(_refusal(reply) if reply.get("is_error") else "REFUSE_PROTOCOL")
    plugins = start.get("plugins")
    if (
        start.get("tools") != ["StructuredOutput"] or start.get("mcp_servers") != []
        or start.get("output_style") != "default" or not isinstance(plugins, list)
        or any(not isinstance(item, dict) or not str(item.get("source", "")).endswith("@builtin") for item in plugins)
    ):
        raise ValueError("REFUSE_TOOL_ISOLATION")
    # Company-managed settings can still send requests through a gateway.
    if direct and start.get("served_by_anthropic") is not True:
        raise ValueError("REFUSE_AUTH_POLICY")
    if (start.get("apiKeySource") == "none") != (billing == "subscription"):
        raise ValueError("REFUSE_ACCOUNT_CHANGED")


def _refusal(reply: dict) -> str:
    code, detail = reply.get("api_error_status"), str(reply.get("result") or "").casefold()
    if str(reply.get("subtype", "")).startswith("error_max_"):
        return "REFUSE_RESULT"
    if code in (401, 403):
        return "REFUSE_AUTH_EXPIRED"
    if code == 404:
        return "REFUSE_MODEL"
    if code == 429:
        return "REFUSE_RATE_LIMIT"
    if "not logged in" in detail or "/login" in detail:
        return "REFUSE_SIGNED_OUT"
    if any(phrase in detail for phrase in ("credit balance", "usage limit", "hit your limit", "limit reached")):
        return "REFUSE_QUOTA"
    return "REFUSE_CONNECTION_LOST"


def _reply(events: list[dict], model: str) -> dict:
    reply = next((event for event in reversed(events) if event.get("type") == "result"), None)
    if reply is None:
        raise ValueError("REFUSE_CONNECTION_LOST")
    if reply.get("is_error") is not False or reply.get("subtype") != "success":
        raise ValueError(_refusal(reply))
    if not isinstance(reply.get("structured_output"), dict):
        raise ValueError("REFUSE_RESULT")
    # The program can fall back to another model. Never label its answer as the chosen one.
    used = {str((event.get("message") or {}).get("model")) for event in events if event.get("type") == "assistant"}
    if not used or not all(
        name.startswith(f"claude-{model}-") if model in ALIASES else name == model for name in used
    ):
        raise ValueError("REFUSE_MODEL")
    return reply


def _usage(reply: dict) -> dict:
    usage = reply.get("usage")
    if isinstance(usage, dict):
        # The CLI reports cached input separately. Studio shows one input figure.
        parts = [usage.get(name, 0) for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
        output = usage.get("output_tokens")
        if "input_tokens" in usage and all(type(value) is int and value >= 0 for value in (*parts, output)):
            return {"status": "available", "input_tokens": sum(parts), "output_tokens": output}
    return {"status": "unavailable"}
