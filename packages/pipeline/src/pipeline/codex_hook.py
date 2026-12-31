"""Codex hook adapter: admit a session, add its role pack and record its work.

Codex sends nearly the same hook events as Claude Code, so this reuses the adapter in
`claude_hook` and holds only the differences. It does not check edits before they happen.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
from typing import Any

from . import claude_hook

# Codex cuts the middle out of context above about 2,500 tokens, so the registered hooks raise that limit.
# It counts four bytes as a token.
CONTEXT_TOKENS = 6_000
_THREAD = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_SESSION = re.compile(rf"--session=({_THREAD})(?:-({_THREAD}))?(?:-task-\d+)?")
_PATCHED = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE)


class Adapter(claude_hook.Adapter):
    app = "Codex"
    provider = "openai"
    module = "pipeline.codex_hook"
    drafts = "codex-sessions"
    context_limit = 16_000  # Leaves room for longer characters.
    events = ("SessionStart", "UserPromptSubmit", "PostToolUse", "SubagentStart", "SubagentStop", "Stop", "SessionEnd")

    def harness(self, *command: str) -> dict[str, Any]:
        """Name the thread, as Codex does for the commands it runs, so that the harness finds its token use."""
        session = next(filter(None, map(_SESSION.fullmatch, command)), None)
        if session:
            os.environ["CODEX_THREAD_ID"] = session[2] or session[1]
        else:
            os.environ.pop("CODEX_THREAD_ID", None)
        return super().harness(*command)

    def measured(self, key: str, state: dict[str, Any]) -> list[str]:
        return []  # The harness reads Codex's own log.

    def command(self, *arguments: str) -> str:
        command = super().command(*arguments)
        # PowerShell needs this before a quoted program.
        return f"& {command}" if os.name == "nt" and command.startswith("'") else command

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        text = super().context(key, state, reply)
        return text if state["parent"] else (
            f"{text}\n- These commands save records outside the project. If the sandbox stops one, ask the user to allow it.")

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        # An agent's instructions arrive as a prompt too. SubagentStart already admitted it.
        return {} if event.get("agent_id") else super().prompt(event)

    def watch(self, event: dict[str, Any], key: str) -> dict[str, Any]:
        return {}

    def subagent_stop(self, event: dict[str, Any]) -> dict[str, Any]:
        self._measure(claude_hook._actor(event))
        return super().subagent_stop(event)

    def stop(self, event: dict[str, Any]) -> dict[str, Any]:
        self._measure(claude_hook._identifier(event, "session_id"))
        return super().stop(event)

    def _measure(self, key: str) -> None:
        """Link this turn's token use to the session while Codex's log still shows the turn as running."""
        with self.lock(key):
            if state := self.load(key):
                self.harness("watchdog", f"--session={state['harness_session']}", "--telemetry-json={}",
                             f"--repo={state['project']}")

    @staticmethod
    def edited(event: dict[str, Any]) -> list[str]:
        """A patch can change several files. Its paths start at the folder that the call ran in."""
        if event.get("tool_name") != "apply_patch":
            return []
        folder = Path(str(event.get("workspace_cwd") or event.get("cwd") or "."))
        return [str(folder / path) for path in _PATCHED.findall(str((event.get("tool_input") or {}).get("command") or ""))]


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    for name in ("CLAUDE_PROJECT_DIR", "AI_AGENT"):  # Set if Claude Code started Codex.
        os.environ.pop(name, None)
    return claude_hook.main(argv, launcher, Adapter)


if __name__ == "__main__":
    sys.exit(main())
