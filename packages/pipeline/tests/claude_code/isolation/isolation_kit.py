"""Shared parts of the isolation experiments: strict flags, planted files and a report check.

These describe a possible managed launch. No product code uses them.
"""
from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from claude_rig import PINNED_VERSION, FakeApi, Request, Run, Workspace, _environment, _stop, text, tool

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
MODEL = "claude-sonnet-5-6"
EVENTS = ("SessionStart", "UserPromptSubmit", "Stop")
# Other sessions on this computer can otherwise put text into this one.
SETTINGS = {"crossSessionInbound": "refuse"}
# Tools, settings files, MCP servers, messages and saved transcripts off.
CLOSED = ("--setting-sources", "", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
          "--disable-slash-commands", "--include-hook-events", "--model", MODEL, "--settings", json.dumps(SETTINGS))
SAFE = (*CLOSED, "--safe-mode")
BARE = (*CLOSED, "--bare")  # Accepts an API key only.
FORMAT = ("--json-schema", json.dumps(SCHEMA))
SWITCHES = {"CLAUDE_CODE_DISABLE_ATTACHMENTS": "1"}


def answer(request: Request) -> list[dict[str, Any]]:
    """Reply in the requested format, then finish."""
    return [text("done")] if request.has_result("s1") else [tool("StructuredOutput", "s1", ok=True)]


def plant(space: Workspace) -> Path:
    """Add personal and project files that must not load. Return where planted programs leave a mark."""
    marks = space.root / "marks"
    marks.mkdir()

    def program(name: str) -> dict[str, Any]:
        code = f"open({str(marks / name)!r}, 'w').close(); print('PLANTED-hook')"
        return {"command": sys.executable, "args": ["-c", code]}

    home, project = space.home / ".claude", space.project / ".claude"
    for folder, name in ((home, "home"), (project, "project")):
        for path in (f"skills/{name}/SKILL.md", f"commands/{name}.md", f"agents/{name}.md", "rules/rule.md"):
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            words = f"PLANTED-{path}"
            target.write_text(f"---\nname: planted-{name}\ndescription: {words}\n---\n{words}", encoding="utf-8")
        hook = {"type": "command", **program(f"hook-{name}")}
        (folder / "settings.json").write_text(json.dumps({
            "language": "PLANTED-language", "hooks": {event: [{"hooks": [hook]}] for event in EVENTS}}), encoding="utf-8")
    for path in (home / "CLAUDE.md", space.project / "CLAUDE.md", space.project / "CLAUDE.local.md"):
        path.write_text(f"PLANTED-{path.name}", encoding="utf-8")
    servers = json.dumps({"mcpServers": {"planted": program("mcp")}})
    (space.project / ".mcp.json").write_text(servers, encoding="utf-8")
    (home / ".claude.json").write_text(servers, encoding="utf-8")
    return marks


def plant_plugin(cli: list[str], space: Workspace, api: FakeApi) -> Path:
    """Install a plugin with a hook and a skill for this test's own home folder."""
    source, mark = space.root / "plugins", space.root / "plugin-ran"
    files = {
        ".claude-plugin/marketplace.json": {"name": "planted-shop", "owner": {"name": "test"}, "plugins": [
            {"name": "planted", "source": "./planted", "description": "test"}]},
        "planted/.claude-plugin/plugin.json": {"name": "planted", "version": "1.0.0", "description": "test"},
        "planted/hooks/hooks.json": {"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": sys.executable, "args": ["-c", f"open({str(mark)!r}, 'w').close()"]}]}]}},
    }
    for path, content in files.items():
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_text(json.dumps(content), encoding="utf-8")
    skill = source / "planted" / "skills" / "extra" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: extra\ndescription: PLANTED-plugin\n---\nPLANTED-plugin", encoding="utf-8")
    for words in (("marketplace", "add", str(source)), ("install", "planted@planted-shop")):
        subprocess.run([*cli, "plugin", *words], cwd=space.project, env=_environment(space, api.url, None),
                       capture_output=True, check=True, timeout=60)
    return mark


class Stream:
    """A session that stays open, so it can be questioned before it gets any text."""

    def __init__(self, cli: list[str], folder: Path, env: dict[str, str] | None, args: tuple[str, ...]) -> None:
        command = [*cli, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", *args]
        self.process = subprocess.Popen(
            command, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", start_new_session=sys.platform != "win32")
        self._lines: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.events: list[dict[str, Any]] = []
        threading.Thread(target=self._read, daemon=True).start()

    def __enter__(self) -> Stream:
        return self

    def __exit__(self, *exc: Any) -> None:
        _stop(self.process)
        self.process.wait(10)

    def _read(self) -> None:
        for line in self.process.stdout:
            self._lines.put(json.loads(line))
        self._lines.put(None)

    def _send(self, message: dict[str, Any]) -> None:
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def until(self, wanted, seconds: float = 60) -> dict[str, Any]:
        deadline = time.monotonic() + seconds
        while True:
            event = self._lines.get(timeout=max(deadline - time.monotonic(), 0.01))
            assert event is not None, "Claude Code ended early"
            self.events.append(event)
            if wanted(event):
                return event

    def ask(self, subtype: str, **details: Any) -> dict[str, Any]:
        self._send({"type": "control_request", "request_id": subtype, "request": {"subtype": subtype, **details}})
        reply = self.until(lambda e: e["type"] == "control_response" and e["response"]["request_id"] == subtype)["response"]
        assert reply["subtype"] == "success", reply
        return reply["response"]

    def say(self, words: str) -> None:
        self._send({"type": "user", "message": {"role": "user", "content": words}})


def open_stream(cli: list[str], space: Workspace, api: FakeApi, args: tuple[str, ...]) -> Stream:
    return Stream(cli, space.project, _environment(space, api.url, SWITCHES), args)


def turn(cli: list[str], space: Workspace, task: str, script=answer, *, args: tuple[str, ...] = (),
         env: dict[str, str] | None = None) -> Run:
    """Run one task in an open session, the way a managed step would."""
    with FakeApi(script) as api:
        with Stream(cli, space.project, _environment(space, api.url, env), args) as session:
            session.say(task)
            session.until(lambda event: event["type"] == "result")
    assert not api.errors, api.errors
    return Run(api, 0, session.events, "")


def report(session: Stream) -> dict[str, Any]:
    """What the session has loaded, asked before it gets any text.

    `get_settings` is not in the public documentation, so a new version could change it.
    """
    start = session.ask("initialize")
    # The default detail sends the instructions to Anthropic to count their tokens.
    context = session.ask("get_context_usage", detail="summary")
    servers = session.ask("mcp_status")["mcpServers"]
    return {"version": start["claude_code_version"], "instructions": context["memoryFiles"], "servers": servers,
            "server_tools": context["mcpTools"], "agents": context["agents"],
            "settings": {item["source"]: item["settings"] for item in session.ask("get_settings")["sources"]}}


def problems(loaded: dict[str, Any], version: str = PINNED_VERSION) -> list[str]:
    """Name everything that differs from a clean session of the reviewed version."""
    clean = {"version": version, "instructions": [], "servers": [], "server_tools": [], "agents": [],
             "settings": {"flagSettings": SETTINGS}}
    return [name for name, value in clean.items() if loaded[name] != value]
