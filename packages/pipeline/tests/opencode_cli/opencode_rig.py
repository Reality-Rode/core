"""Run the real OpenCode CLI against a local stand-in for a chat API. No account is used."""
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
# Account, proxy and OpenCode settings from the calling shell must not reach the test CLI.
_INHERITED = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)",
              "PROGRAMDATA", "LANG", "LC_ALL")


def call(call_id: str, name: str, **arguments: Any) -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def shell(call_id: str, command: str) -> dict[str, Any]:
    return call(call_id, "bash", command=command, description="Run a command")


@dataclass
class Request:
    body: dict[str, Any]

    @property
    def system(self) -> str:
        return "\n".join(_text(item) for item in self.body["messages"] if item["role"] == "system")

    @property
    def user(self) -> str:
        return "\n".join(_text(item) for item in self.body["messages"] if item["role"] == "user")

    def result(self, call_id: str) -> str | None:
        """Return what OpenCode answered for one tool call."""
        return next((_text(item) for item in self.body["messages"] if item.get("tool_call_id") == call_id), None)


def _text(item: dict[str, Any]) -> str:
    content = item.get("content") or ""
    return content if isinstance(content, str) else "\n".join(part.get("text", "") for part in content)


# A script returns the next tool calls, or nothing to finish.
Script = Callable[[Request], list[dict[str, Any]]]


def steps(*calls: dict[str, Any]) -> Script:
    """Make these calls one after another, then finish."""
    return lambda request: next(([item] for item in calls if request.result(item["id"]) is None), [])


@dataclass
class OpenCode:
    """The CLI with a disposable project and home folder."""

    command: list[str]
    root: Path
    environment: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        self.project, self.home = self.root / "project folder", self.root / "home"
        temporary = self.root / "temp"
        self.settings = self.home / ".config" / "opencode" / "opencode.json"
        for folder in (self.project, self.settings.parent, temporary):
            folder.mkdir(parents=True)
        self.environment = {name: os.environ[name] for name in _INHERITED if name in os.environ}
        self.environment.update(
            HOME=str(self.home), USERPROFILE=str(self.home), TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary),
            XDG_CONFIG_HOME=str(self.home / ".config"), XDG_DATA_HOME=str(self.home / "data"), XDG_CACHE_HOME=str(self.home / "cache"),
            XDG_STATE_HOME=str(self.home / "state"), APPDATA=str(self.home / "Roaming"), LOCALAPPDATA=str(self.home / "Local"),
            NO_PROXY="127.0.0.1,localhost",
            OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_LSP_DOWNLOAD="1")
        self.plugins: list[str] = []

    @contextmanager
    def model(self, script: Script, used: Callable[[int], dict[str, int]] = lambda number: {"prompt": 100, "output": 7}) -> Iterator[tuple[int, list[Request]]]:
        """Answer as the model on a local port."""
        requests: list[Request] = []
        errors: list[str] = []
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def do_CONNECT(self) -> None:
                self.close_connection = True
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_CONNECT

            def do_POST(self) -> None:
                request = Request(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
                calls: list[dict[str, Any]] = []
                counts = {"prompt": 100, "output": 7}
                with lock:
                    if request.body.get("tools"):  # Otherwise OpenCode asks for a title or a summary.
                        requests.append(request)
                        counts = used(len(requests))
                if request.body.get("tools"):
                    try:
                        calls = script(request)
                    except Exception as exc:  # Reported below, not lost in a server thread.
                        errors.append(repr(exc))
                body = _events(calls, counts)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            server.server_close()
        assert not errors, errors

    def run(self, prompt: str, script: Script, *arguments: str, resume: str | None = None, provider: str = "offline",
            used: Callable[[int], dict[str, int]] = lambda number: {"prompt": 100, "output": 7}) -> Run:
        """Run one `opencode run`. `used` gives the token counts of each reply, or nothing."""
        with self.model(script, used) as (port, requests):
            command = [*self.command, "run", "--format", "json", *arguments, *(["--session", resume] if resume else []), prompt]
            done = subprocess.run(command, cwd=self.project, env=self.offline(port, provider), capture_output=True, text=True,
                                  encoding="utf-8", stdin=subprocess.DEVNULL, timeout=100)
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
        events = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        return Run(events, requests)

    def offline(self, port: int, provider: str = "offline", **settings: Any) -> dict[str, str]:
        """Make OpenCode use the stand-in, and return its environment."""
        # The stand-in refuses everything else at once. OpenCode retries for minutes after any other failure.
        url = f"http://127.0.0.1:{port}"
        model = f"{provider}/scripted"
        self.settings.write_text(json.dumps({
            "$schema": "https://opencode.ai/config.json", "model": model, "small_model": model, "plugin": self.plugins,
            "provider": {provider: {
                "npm": "@ai-sdk/openai-compatible", "name": "Offline",
                "options": {"baseURL": f"{url}/v1", "apiKey": "offline-test-key"},
                "models": {"scripted": {"name": "Scripted", "tool_call": True, "limit": {"context": 200_000, "output": 8_000}}}}},
            **settings,
        }), encoding="utf-8")
        return {**self.environment, "HTTP_PROXY": url, "HTTPS_PROXY": url}


@dataclass
class Run:
    events: list[dict[str, Any]]
    requests: list[Request]

    @property
    def session(self) -> str:
        return self.events[0]["sessionID"]


def _events(calls: list[dict[str, Any]], used: dict[str, int]) -> bytes:
    delta = {"role": "assistant", "tool_calls": [{"index": index, **item} for index, item in enumerate(calls)]} if calls else {
        "role": "assistant", "content": "done"}
    chunk = {"id": "reply", "object": "chat.completion.chunk", "created": 1, "model": "scripted"}
    chunks = [{**chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
              {**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if calls else "stop"}]}]
    if used:
        chunks[1]["usage"] = {
            "prompt_tokens": used["prompt"], "completion_tokens": used["output"], "total_tokens": used["prompt"] + used["output"],
            "prompt_tokens_details": {"cached_tokens": used.get("cached", 0)},
            "completion_tokens_details": {"reasoning_tokens": used.get("reasoning", 0)}}
    return ("".join(f"data: {json.dumps(item)}\n\n" for item in chunks) + "data: [DONE]\n\n").encode()


def find_cli() -> tuple[list[str] | None, str]:
    """Return the CLI command, or the reason it cannot be used."""
    path = os.environ.get("RR_OPENCODE_CLI") or shutil.which("opencode")
    if not path:
        return None, f"OpenCode {VERSION} is not installed. Set RR_OPENCODE_CLI to its path."
    found = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60, check=False).stdout.split()
    if not found or found[-1] != VERSION:
        return None, f"OpenCode {VERSION} is required, found {found[-1] if found else 'no version'}."
    return [path], VERSION
