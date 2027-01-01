"""Run the real Grok Build CLI against a local stand-in for a chat completions API. No account is used."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
from typing import Any

VERSION = Path(__file__).with_name("cli-version.txt").read_text(encoding="utf-8").strip()
# Account, proxy and Grok settings from the calling shell must not reach the test CLI.
_INHERITED = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)",
              "PROGRAMDATA", "LANG", "LC_ALL")
_SETTINGS = """[models]
default = "offline"

[model.offline]
model = "offline"
base_url = "http://127.0.0.1:{port}/v1"
api_key = "offline-test-key"
api_backend = "chat_completions"
context_window = 400000

[model."grok-4.7"]
model = "grok-4.7"
base_url = "http://127.0.0.1:{port}/v1"
api_key = "offline-test-key"
api_backend = "chat_completions"
context_window = 400000
supports_reasoning_effort = true
"""


def text(value: str) -> dict[str, Any]:
    return {"content": value}


def call(call_id: str, name: str, **arguments: Any) -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def shell(call_id: str, command: str) -> dict[str, Any]:
    return call(call_id, "run_terminal_command", command=command, description="Run a command")


@dataclass
class Request:
    body: dict[str, Any]

    @property
    def sent(self) -> str:
        """All text the model would see, without JSON escaping."""
        found: list[str] = []

        def walk(value: Any) -> None:
            if isinstance(value, str):
                found.append(value)
            for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
                walk(item)

        walk(self.body["messages"])
        return "\n".join(found)

    def result(self, call_id: str) -> str | None:
        """Return what Grok Build answered for one tool call."""
        return next((json.dumps(item["content"]) for item in self.body["messages"] if item.get("tool_call_id") == call_id), None)


Script = Callable[[Request], list[dict[str, Any]]]


@dataclass
class Run:
    returncode: int
    result: dict[str, Any]
    requests: list[Request]

    @property
    def session(self) -> str:
        return self.result["session_id"]


@dataclass
class Grok:
    """The CLI with a disposable project and home folder."""

    command: list[str]
    root: Path
    environment: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        self.project, self.home = self.root / "project folder", self.root / "home"
        temporary = self.root / "temp"
        for folder in (self.project, self.home / ".grok", temporary):
            folder.mkdir(parents=True)
        self.environment = {name: os.environ[name] for name in _INHERITED if name in os.environ}
        self.environment.update(
            HOME=str(self.home), USERPROFILE=str(self.home), GROK_HOME=str(self.home / ".grok"), TEMP=str(temporary),
            TMP=str(temporary), TMPDIR=str(temporary), APPDATA=str(self.home / "Roaming"), LOCALAPPDATA=str(self.home / "Local"),
            HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", NO_PROXY="127.0.0.1,localhost")

    def cli(self, *arguments: str) -> str:
        done = subprocess.run([*self.command, *arguments], cwd=self.project, env=self.environment, capture_output=True,
                              text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    @contextmanager
    def model(self, script: Script, used: Callable[[int], int] = lambda number: 100) -> Iterator[tuple[int, list[Request]]]:
        """Answer as the model on a local port."""
        requests: list[Request] = []
        errors: list[str] = []
        lock = threading.Lock()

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

            def do_GET(self) -> None:
                self._send(404, b"{}")

            def do_POST(self) -> None:
                request = Request(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
                if len(request.body.get("tools") or []) < 2:  # A title or a status line.
                    return self._send(200, _events(0, [text("title")], 10), "text/event-stream")
                with lock:
                    requests.append(request)
                    number = len(requests)
                try:  # Outside the lock, so a script may wait for another agent's request.
                    items = script(request)
                except Exception as exc:  # Reported below, not lost in a server thread.
                    errors.append(repr(exc))
                    items = [text("script error")]
                self._send(200, _events(number, items, used(number), request.body["model"]), "text/event-stream")

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            server.server_close()
        assert not errors, errors

    def run(self, prompt: str, script: Script, *arguments: str, used: Callable[[int], int] = lambda number: 100) -> Run:
        """Run one `grok -p`. `used` gives the input tokens to report for each request that offers tools."""
        with self.model(script, used) as (port, requests), self.offline(port):
            done = subprocess.run([*self.command, "-p", prompt, "--output-format", "json", "--always-approve", *arguments],
                                  cwd=self.project, env=self.environment, stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, encoding="utf-8", timeout=120)
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
        return Run(done.returncode, json.loads(done.stdout[done.stdout.index("{"):]), requests)

    @contextmanager
    def offline(self, port: int) -> Iterator[None]:
        """Make Grok Build use the stand-in."""
        settings = self.home / ".grok" / "config.toml"
        kept = settings.read_text(encoding="utf-8") if settings.exists() else ""
        # Installing a plugin adds its own section, which stays.
        settings.write_text(_SETTINGS.format(port=port) + kept, encoding="utf-8")
        try:
            yield
        finally:
            settings.write_text(kept, encoding="utf-8")


def _events(number: int, items: list[dict[str, Any]], used: int, model: str = "offline") -> bytes:
    calls = [{"index": index, **item} for index, item in enumerate(item for item in items if "function" in item)]
    said = "".join(item["content"] for item in items if "content" in item)
    delta = {"role": "assistant", **({"content": said} if said else {}), **({"tool_calls": calls} if calls else {})}
    usage = {"prompt_tokens": used, "completion_tokens": 7, "total_tokens": used + 7}
    chunks = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
              {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if calls else "stop"}], "usage": usage}]
    common = {"id": f"response_{number}", "object": "chat.completion.chunk", "created": 1, "model": model}
    return "".join(f"data: {json.dumps({**common, **chunk})}\n\n" for chunk in chunks).encode() + b"data: [DONE]\n\n"


def find_cli() -> tuple[list[str] | None, str]:
    """Return the CLI command, or the reason it cannot be used."""
    path = os.environ.get("RR_GROK_CLI") or shutil.which("grok")
    if not path:
        return None, f"Grok Build {VERSION} is not installed. Set RR_GROK_CLI to its path."
    found = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60, check=False).stdout.split()
    if VERSION not in found:
        return None, f"Grok Build {VERSION} is required, found {' '.join(found) or 'no version'}."
    return [path], VERSION
