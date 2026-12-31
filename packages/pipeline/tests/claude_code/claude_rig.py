"""Run the real Claude Code CLI against a local stand-in for the Messages API.

No account is used and no request leaves this machine. The CLI gets a dummy key,
a temporary home folder and an environment built from a short allowlist. Any other
host it tries to reach goes to a local proxy that refuses and records the attempt.

Scripted replies show what Claude Code does with hooks, tools and context. They say
nothing about how a real model would answer.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
from typing import Any

PINNED_VERSION = (Path(__file__).with_name("cli-version.txt")).read_text(encoding="utf-8").strip()
DUMMY_KEY = "offline-test-key"

# Enough to start a process and find Git Bash. Account, proxy and Claude settings
# from the calling shell must not reach the test CLI.
_INHERITED = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "LANG", "LC_ALL", "CLAUDE_CODE_GIT_BASH_PATH",
)


def text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}


def tool(name: str, call_id: str, **arguments: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}


@dataclass
class Request:
    """One captured Messages API request."""

    body: dict[str, Any]

    @property
    def sent(self) -> str:
        """All text the model would see, without JSON escaping."""
        found: list[str] = []

        def walk(value: Any) -> None:
            if isinstance(value, str):
                found.append(value)
            elif isinstance(value, dict):
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        walk(self.body.get("system"))
        walk(self.body.get("messages"))
        return "\n".join(found)

    @property
    def tool_names(self) -> set[str]:
        return {item.get("name", "") for item in self.body.get("tools") or []}

    def has_result(self, call_id: str) -> bool:
        return self.result(call_id) is not None

    def result(self, call_id: str) -> str | None:
        """Return what the CLI answered for one tool call."""
        for message in self.body.get("messages") or []:
            content = message.get("content")
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "tool_result" and block.get("tool_use_id") == call_id:
                    return json.dumps(block.get("content"), ensure_ascii=False)
        return None


Reply = list[dict[str, Any]]
Script = Callable[[Request], Reply | tuple[Reply, dict[str, Any]]]


class FakeApi:
    """Serve scripted replies on localhost and keep every request."""

    def __init__(self, script: Script) -> None:
        self.requests: list[Request] = []
        self.counted: list[Request] = []  # Text sent only to count its tokens.
        self.outside: list[str] = []
        self.errors: list[str] = []
        self._lock = threading.Lock()
        api = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _outside(self) -> bool:
                """Absolute URLs and CONNECT mean the CLI used the refusing proxy."""
                if self.command != "CONNECT" and self.path.startswith("/"):
                    return False
                with api._lock:
                    api.outside.append(self.path)
                self.close_connection = True
                self._send(403, b"{}")
                return True

            def do_CONNECT(self) -> None:
                self._outside()

            def do_HEAD(self) -> None:
                if not self._outside():
                    self._send(200, b"")

            def do_GET(self) -> None:
                if not self._outside():
                    self._send(404, b'{"type":"error","error":{"type":"not_found_error","message":"offline"}}')

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self._outside():
                    return
                route = self.path.split("?")[0]
                if route.endswith("/count_tokens"):
                    with api._lock:
                        api.counted.append(Request(json.loads(raw)))
                    self._send(200, b'{"input_tokens":1}')
                elif route != "/v1/messages":
                    self._send(404, b"{}")
                else:
                    self._message(json.loads(raw))

            def _message(self, body: dict[str, Any]) -> None:
                request = Request(body)
                with api._lock:
                    api.requests.append(request)
                    number = len(api.requests)
                # Outside the lock, so a script may wait for another agent's request.
                try:
                    reply = script(request)
                except Exception as exc:  # Reported by run_claude, not lost in a server thread.
                    api.errors.append(repr(exc))
                    reply = [text("script error")]
                # A script can add the token use to report.
                blocks, used = reply if isinstance(reply, tuple) else (reply, {})
                message = {
                    "id": f"msg_{number}", "type": "message", "role": "assistant",
                    "model": body.get("model"), "content": blocks, "stop_sequence": None,
                    "stop_reason": "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn",
                    "usage": {"input_tokens": 1, "output_tokens": 1, **used},
                }
                if body.get("stream"):
                    self._send(200, _events(message), "text/event-stream")
                else:
                    self._send(200, json.dumps(message).encode())

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *args: Any) -> None:
                # The CLI drops idle connections when it exits.
                if not isinstance(sys.exc_info()[1], ConnectionError):
                    super().handle_error(*args)

        self._server = Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def __enter__(self) -> FakeApi:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._server.shutdown()
        self._server.server_close()


def _events(message: dict[str, Any]) -> bytes:
    """Encode a finished message as the API's server-sent events."""
    events: list[dict[str, Any]] = [
        {"type": "message_start", "message": {**message, "content": [], "stop_reason": None}}]
    for index, block in enumerate(message["content"]):
        if block["type"] == "tool_use":
            start = {**block, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        else:
            start = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": block["text"]}
        events += [
            {"type": "content_block_start", "index": index, "content_block": start},
            {"type": "content_block_delta", "index": index, "delta": delta},
            {"type": "content_block_stop", "index": index},
        ]
    events += [
        {"type": "message_delta", "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None},
         "usage": {"output_tokens": message["usage"]["output_tokens"]}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


_HOOK = Path(__file__).with_name("hook_probe.py")


@dataclass
class Workspace:
    """A disposable project, home folder and hook log for one test."""

    root: Path
    hooks: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # The space catches quoting mistakes that only show up in real user folders.
        self.project = self.root / "project folder"
        self.home = self.root / "home"
        self.log = self.root / "hook-log"
        self.project.mkdir(parents=True)
        self.home.mkdir()
        self.log.mkdir()

    def add_hook(self, event: str, args: list[str], matcher: str | None = None, **options: Any) -> None:
        """Register a Python hook without a shell, so quoting is the same on every system."""
        entry: dict[str, Any] = {"hooks": [{"type": "command", "command": sys.executable, "args": args, "timeout": 60, **options}]}
        if matcher:
            entry["matcher"] = matcher
        self.hooks.setdefault(event, []).append(entry)

    def add_probe(self, event: str, reply: dict[str, Any] | None = None, *, matcher: str | None = None,
                  only_agent: str | None = None) -> None:
        """Log the hook's input and print `reply`, optionally for one agent type only."""
        path = self.root / f"reply-{event}-{len(self.hooks.get(event, []))}.json"
        path.write_text(json.dumps({"reply": reply, "only_agent": only_agent}), encoding="utf-8")
        self.add_hook(event, ["-I", "-B", str(_HOOK), str(self.log), str(path)], matcher)

    def fired(self, event: str) -> list[dict[str, Any]]:
        """Return the input of every logged run of one hook event."""
        saved = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(self.log.iterdir())]
        return [item for item in saved if item.get("hook_event_name") == event]


@dataclass
class Run:
    api: FakeApi
    returncode: int
    events: list[dict[str, Any]]
    stderr: str

    @property
    def result(self) -> dict[str, Any]:
        return next((e for e in reversed(self.events) if e.get("type") == "result"), {})

    def reached_model(self, value: str) -> bool:
        """True if any request to the model contained this exact text."""
        return any(value in request.sent for request in self.api.requests)


def find_cli() -> tuple[list[str] | None, str]:
    """Return the CLI command, or the reason it cannot be used."""
    path = os.environ.get("RR_CLAUDE_CLI") or shutil.which("claude")
    if not path:
        return None, f"Claude Code {PINNED_VERSION} is not installed. Set RR_CLAUDE_CLI to its path."
    try:
        found = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"Claude Code did not start: {exc}"
    version = (found.split() or ["unknown"])[0]
    if version != PINNED_VERSION and os.environ.get("RR_CLAUDE_CLI_ANY_VERSION") != "1":
        return None, f"Claude Code {PINNED_VERSION} is required, found {version}."
    return [path], version


def _environment(space: Workspace, url: str, extra: dict[str, str] | None) -> dict[str, str]:
    env = {name: os.environ[name] for name in _INHERITED if name in os.environ}
    home, temporary = str(space.home), str(space.root / "temp")
    Path(temporary).mkdir(exist_ok=True)
    env.update({
        "HOME": home, "USERPROFILE": home, "TEMP": temporary, "TMP": temporary, "TMPDIR": temporary,
        "APPDATA": str(space.home / "AppData" / "Roaming"), "LOCALAPPDATA": str(space.home / "AppData" / "Local"),
        "CLAUDE_CONFIG_DIR": str(space.home / ".claude"),
        "ANTHROPIC_API_KEY": DUMMY_KEY, "ANTHROPIC_BASE_URL": url,
        "HTTP_PROXY": url, "HTTPS_PROXY": url, "NO_PROXY": "127.0.0.1,localhost",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
    })
    return {**env, **(extra or {})}


def run_claude(cli: list[str], space: Workspace, prompt: str, script: Script, *, args: tuple[str, ...] = (),
               env: dict[str, str] | None = None, timeout: float = 90) -> Run:
    """Run one `claude -p` session and return what it did."""
    settings = space.root / "settings.json"
    settings.write_text(json.dumps({"hooks": space.hooks}), encoding="utf-8")
    command = [*cli, "-p", "--output-format", "stream-json", "--verbose", "--settings", str(settings), *args]
    with FakeApi(script) as api:
        process = subprocess.Popen(
            command, cwd=space.project, env=_environment(space, api.url, env), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            start_new_session=os.name != "nt",
        )
        try:
            out, err = process.communicate(prompt, timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop(process)
            out, err = process.communicate()
            raise AssertionError(f"Claude Code did not finish in {timeout} s\n{out[-2000:]}\n{err[-2000:]}") from None
    assert not api.errors, api.errors
    events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    return Run(api, process.returncode, events, err)


def _stop(process: subprocess.Popen[str]) -> None:
    """End the CLI and the hooks it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        os.killpg(process.pid, signal.SIGKILL)
