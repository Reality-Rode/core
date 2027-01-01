"""Run the real Codex CLI against a local stand-in for the Responses API. No account is used."""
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
# Account, proxy and Codex settings from the calling shell must not reach the test CLI.
_INHERITED = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)",
              "PROGRAMDATA", "LANG", "LC_ALL")


def text(value: str) -> dict[str, Any]:
    return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": value, "annotations": []}]}


def call(call_id: str, name: str, namespace: str | None = None, **arguments: Any) -> dict[str, Any]:
    return {"type": "function_call", "call_id": call_id, "name": name, "arguments": json.dumps(arguments),
            **({"namespace": namespace} if namespace else {})}


def patch(call_id: str, *lines: str, **options: Any) -> dict[str, Any]:
    """Codex applies this form itself, in PowerShell too, instead of running a shell."""
    body = "\n".join(["*** Begin Patch", *lines, "*** End Patch"])
    return call(call_id, "exec_command", cmd=f"apply_patch <<'EOF'\n{body}\nEOF", **options)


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

        walk([self.body.get("instructions"), self.body.get("input")])
        return "\n".join(found)

    def result(self, call_id: str) -> str | None:
        """Return what Codex answered for one tool call."""
        return next((json.dumps(item.get("output")) for item in self.body["input"]
                     if item.get("call_id") == call_id and item["type"].endswith("_output")), None)


Script = Callable[[Request], list[dict[str, Any]]]


@dataclass
class Run:
    returncode: int
    events: list[dict[str, Any]]
    stderr: str
    requests: list[Request]

    @property
    def session(self) -> str:
        return next(event["thread_id"] for event in self.events if event["type"] == "thread.started")

    def reached_model(self, value: str) -> bool:
        return any(value in request.sent for request in self.requests)


@dataclass
class Codex:
    """The CLI with a disposable project and home folder."""

    command: list[str]
    root: Path
    environment: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        self.project, self.home = self.root / "project folder", self.root / "home"
        temporary = self.root / "temp"
        for folder in (self.project, self.home / ".codex", temporary):
            folder.mkdir(parents=True)
        self.environment = {name: os.environ[name] for name in _INHERITED if name in os.environ}
        self.environment.update(
            HOME=str(self.home), USERPROFILE=str(self.home), CODEX_HOME=str(self.home / ".codex"), TEMP=str(temporary),
            TMP=str(temporary), TMPDIR=str(temporary), APPDATA=str(self.home / "Roaming"), LOCALAPPDATA=str(self.home / "Local"),
            OFFLINE_KEY="offline-test-key", HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
            NO_PROXY="127.0.0.1,localhost")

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
                with lock:
                    requests.append(request)
                    number = len(requests)
                try:  # Outside the lock, so a script may wait for another agent's request.
                    items = script(request)
                except Exception as exc:  # Reported below, not lost in a server thread.
                    errors.append(repr(exc))
                    items = [text("script error")]
                self._send(200, _events(number, items, used(number)), "text/event-stream")

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            server.server_close()
        assert not errors, errors

    def run(self, prompt: str, script: Script, *arguments: str, resume: str | None = None, trust_hooks: bool = True,
            used: Callable[[int], int] = lambda number: 100) -> Run:
        """Run one `codex exec`. `used` gives the input tokens to report for each request."""
        with self.model(script, used) as (port, requests):
            settings = ("approval_policy=\"never\"", "sandbox_mode=\"danger-full-access\"")
            command = [*self.command, "exec", *(["resume"] if resume else []), "--json", "--skip-git-repo-check",
                       *(["--dangerously-bypass-hook-trust"] if trust_hooks else []), *self.offline(port),
                       *(part for setting in settings for part in ("-c", setting)),
                       *arguments, *([resume] if resume else []), "-"]
            done = subprocess.run(command, cwd=self.project, env=self.environment, input=prompt, capture_output=True,
                                  text=True, encoding="utf-8", timeout=120)
        events = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
        return Run(done.returncode, events, done.stderr, requests)

    @staticmethod
    def offline(port: int) -> list[str]:
        """Return the options that make Codex use the stand-in."""
        settings = {
            "model": "offline", "model_provider": "offline",
            "model_providers.offline.name": "offline", "model_providers.offline.wire_api": "responses",
            "model_providers.offline.env_key": "OFFLINE_KEY",
            "model_providers.offline.base_url": f"http://127.0.0.1:{port}/v1",
        }
        return [part for name, value in settings.items() for part in ("-c", f"{name}={json.dumps(value)}")]


def _events(number: int, items: list[dict[str, Any]], used: int) -> bytes:
    items = [{"id": f"item_{number}_{index}", "status": "completed", **item} for index, item in enumerate(items)]
    events: list[dict[str, Any]] = [{"type": "response.created", "response": {"id": f"response_{number}"}}]
    for index, item in enumerate(items):
        events += [{"type": f"response.output_item.{step}", "output_index": index, "item": item} for step in ("added", "done")]
    events.append({"type": "response.completed", "response": {
        "id": f"response_{number}", "status": "completed", "output": items,
        "usage": {"input_tokens": used, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 7,
                  "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": used + 7}}})
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()


def find_cli() -> tuple[list[str] | None, str]:
    """Return the CLI command, or the reason it cannot be used."""
    path = os.environ.get("RR_CODEX_CLI") or shutil.which("codex")
    if not path:
        return None, f"Codex {VERSION} is not installed. Set RR_CODEX_CLI to its path."
    found = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60, check=False).stdout.split()
    if not found or found[-1] != VERSION:
        return None, f"Codex {VERSION} is required, found {found[-1] if found else 'no version'}."
    return [path], VERSION
