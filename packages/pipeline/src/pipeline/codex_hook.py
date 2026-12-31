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

    def run_id(self, key: str, state: dict[str, Any]) -> str:
        # Under the run of another session, the harness would take a later task for an agent's and refuse it edit rights.
        if not state["parent"]:
            return state["harness_session"]
        return (self.load(state["parent"]) or {}).get("harness_session", state["parent"])

    def prepare(self, event: dict[str, Any]) -> dict[str, Any]:
        """Codex reports the folder of one call as `cwd`. The project is where the session was admitted."""
        for key in dict.fromkeys((claude_hook._actor(event), claude_hook._identifier(event, "session_id"))):
            if state := self.load(key):
                return {**event, "cwd": state["project"], "call_folder": event.get("cwd")}
        return event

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
        notice = self._measure(claude_hook._actor(event))
        return {**super().subagent_stop(event), **notice}

    def stop(self, event: dict[str, Any]) -> dict[str, Any]:
        notice = self._measure(claude_hook._identifier(event, "session_id"))
        return {**super().stop(event), **notice}

    def _measure(self, key: str) -> dict[str, Any]:
        """Link this turn's token use to the session while Codex's log still shows the turn as running.

        The harness checks the size at the same time, so tell the user about a new warning.
        """
        with self.lock(key):
            if not (state := self.load(key)):
                return {}
            reply = self.harness("watchdog", f"--session={state['harness_session']}", "--telemetry-json={}",
                                 f"--repo={state['project']}")
            verdict = reply.get("verdict", "ok") if reply.get("ok") is True else str(reply.get("error") or "it did not answer")
            if verdict == state.get("warned", "ok"):
                return {}
            state["warned"] = verdict
            self.save(key, state)
        if verdict == "ok":
            return {}
        if reply.get("ok") is not True:
            return {"systemMessage": f"RealityRode could not check this session's size: {verdict}."}
        advice = " Run /compact before more work." if verdict == "reset_or_compact" and not state["parent"] else ""
        return {"systemMessage": f"RealityRode watchdog: {reply['reason']}.{advice}"}

    @staticmethod
    def edited(event: dict[str, Any]) -> list[str]:
        """A patch can change several files. Its paths start at the folder of the call."""
        if event.get("tool_name") != "apply_patch":
            return []
        folder = Path(str(event.get("call_folder") or "."))
        return [str(folder / path) for path in _PATCHED.findall(str((event.get("tool_input") or {}).get("command") or ""))]


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    for name in ("CLAUDE_PROJECT_DIR", "AI_AGENT"):  # Set if Claude Code started Codex.
        os.environ.pop(name, None)
    return claude_hook.main(argv, launcher, Adapter)


if __name__ == "__main__":
    sys.exit(main())
