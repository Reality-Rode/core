"""OpenCode hook adapter: admit a session, give it its role pack and record its work.

OpenCode has no command hooks. The plugin in `integrations/opencode` turns its events into
the ones that `claude_hook` handles, so this holds only the differences.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
from typing import Any

from . import chat_signals, claude_hook, claude_usage, codex_hook

# OpenCode needs no space after the colon. The check before an edit also counts lines that start with spaces.
_PATCHED = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to):[^\S\n]*(\S.*?)\s*$", re.MULTILINE)
_POSSIBLE = re.compile(_PATCHED.pattern.replace("^", r"^\s*", 1), re.MULTILINE)
_KNOWLEDGE = "realityrode-knowledge_"
_NO_TITLE = re.compile(r"(New|Child) session - \d{4}-")  # Until OpenCode has written one.
_FORKED = re.compile(r" \(fork #\d+\)$")


class Adapter(codex_hook.AskInChat):
    app = "OpenCode"
    app_id = "opencode"
    notices = ("Notification",)  # The plugin sends these for OpenCode's own questions and permission prompts.
    question_tool = "question"
    provider = "opencode"  # The plugin names the provider of each session's model.
    module = "pipeline.opencode_hook"
    drafts = "opencode-sessions"
    context_limit = 200_000  # OpenCode sends the whole system prompt.
    events = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "SubagentStart", "SubagentStop", "Stop", "SessionEnd")
    written = ""

    def prepare(self, event: dict[str, Any]) -> dict[str, Any]:
        self.provider = str(event.get("provider") or self.provider)
        if event.get("usage"):
            self._save_usage(event)
        prompt = str(event.get("prompt") or "")
        # `opencode run` puts a message with spaces in quotes.
        if len(prompt) > 1 and prompt[0] == prompt[-1] == '"' and '"' not in prompt[1:-1]:
            event = {**event, "prompt": prompt[1:-1]}
        return event

    def inherits(self, event: dict[str, Any]) -> bool:
        # OpenCode says it only in the title. An agent never starts with a copy.
        return not event.get("agent_id") and bool(_FORKED.search(str(event.get("session_title") or "")))

    def title(self, event: dict[str, Any]) -> object:
        title = str(event.get("session_title") or "")
        return None if _NO_TITLE.match(title) else title

    def admit(self, key: str, state: dict[str, Any], label: str, text: str, next_role: str | None = None,
              *, unsure: bool = False) -> dict[str, Any]:
        self.provider = state.setdefault("provider", self.provider)
        return super().admit(key, state, label, text, next_role, unsure=unsure)

    def _remember_provider(self, event: dict[str, Any]) -> None:
        """The user can choose another model at any time. It applies from the next task or role."""
        key = claude_hook._identifier(event, "session_id")
        with self.lock(key):
            if event.get("provider") and (state := self.load(key)) and state.get("provider") != event["provider"]:
                state["provider"] = event["provider"]
                self.save(key, state)

    def _save_usage(self, event: dict[str, Any]) -> None:
        """A problem with the counts must not stop the event itself. The plugin sends them again until they are saved."""
        try:
            session = claude_hook._identifier(event, "session_id")
            with self.lock(f"{session}-usage"):
                claude_usage.save_replies(self.usage_data(), session, event.get("agent_id"), event["usage"])
            self.extra["usage_saved"] = True
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"RealityRode could not save token counts: {type(exc).__name__}", file=sys.stderr)

    def command(self, *arguments: str) -> str:
        command = super().command(*arguments)
        # OpenCode uses PowerShell on Windows unless the user chose another shell. PowerShell needs this before a quoted program.
        shell = os.environ.get("SHELL", "").replace("\\", "/").rpartition("/")[2].lower().removesuffix(".exe")
        if os.name != "nt" or shell in ("bash", "sh", "zsh"):
            return command
        command = command.replace("'\"'\"'", "''")  # The apostrophe in a path such as O'Brien.
        return f"& {command}" if command.startswith("'") else command

    def _admitted(self, key: str) -> dict[str, Any]:
        state = super()._admitted(key)
        self.provider = state.get("provider", self.provider)
        return state

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        """Save the text too. The plugin adds the file to each request, so a new role replaces the old one."""
        self.written = super().context(key, state, reply)
        (self.folder(key) / "context.md").write_text(self.written, encoding="utf-8", newline="\n")
        return self.written

    def session_start(self, event: dict[str, Any]) -> dict[str, Any]:
        # An agent's conversation is compacted on its own.
        return super().session_start({**event, "session_id": claude_hook._actor(event)})

    def tool(self, event: dict[str, Any]) -> dict[str, Any]:
        """A call that only reads is not recorded, but the conversation may have grown."""
        return self.watch(event, claude_hook._actor(event)) if event.get("reading") else super().tool(event)

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        self._remember_provider(event)
        key = claude_hook._identifier(event, "session_id")
        # The plugin sends no text for its own commands. They are not a new task.
        reply = super().prompt(event) if str(event.get("prompt") or "").strip() else {}
        return self._with_file(key, reply)

    def subagent_start(self, event: dict[str, Any]) -> dict[str, Any]:
        return self._with_file(claude_hook._actor(event), super().subagent_start(event))

    def _with_file(self, key: str, reply: dict[str, Any]) -> dict[str, Any]:
        output = reply.get("hookSpecificOutput") or {}
        if self.written and output:
            notice = output["additionalContext"].replace(self.written, "").strip()
            reply = {**reply, "hookSpecificOutput": {**output, "additionalContext": notice}} if notice else {
                name: value for name, value in reply.items() if name != "hookSpecificOutput"}
        path = self.folder(key) / "context.md"
        if not path.is_file():
            return reply
        # The plugin removes this file when OpenCode closes, because a hook would be stopped then.
        waiting = chat_signals.wait_file(path.parent)
        return {**reply, "context_file": str(path), **({"waiting_file": str(waiting)} if waiting else {})}

    def policy(self, event: dict[str, Any]) -> dict[str, Any]:
        tool = str(event.get("tool_name") or "")
        if tool == "Bash" and self._is_doctor(str((event.get("tool_input") or {}).get("command") or "")):
            return {}
        if tool.startswith(_KNOWLEDGE):  # The name that the shared check knows it by.
            event = {**event, "tool_name": f"mcp__realityrode-knowledge__{tool.removeprefix(_KNOWLEDGE)}"}
        return super().policy(event)

    def targets(self, event: dict[str, Any]) -> list[str]:
        return self._paths(_POSSIBLE, event)

    @staticmethod
    def edited(event: dict[str, Any]) -> list[str]:
        return Adapter._paths(_PATCHED, event)

    @staticmethod
    def _paths(pattern: re.Pattern[str], event: dict[str, Any]) -> list[str]:
        """Return the files of a patch, or of an edit. Relative paths start at the project."""
        found = (pattern.findall(str((event.get("tool_input") or {}).get("command") or ""))
                 if event.get("tool_name") == "apply_patch" else claude_hook.Adapter.edited(event))
        return [str(Path(event["cwd"]) / path) for path in found]


def forget_other_applications() -> None:
    """Drop what another application set, if it started OpenCode."""
    for name in ("CLAUDE_PROJECT_DIR", "AI_AGENT", "CODEX_THREAD_ID"):
        os.environ.pop(name, None)


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    forget_other_applications()
    return claude_hook.main(argv, launcher, Adapter)


if __name__ == "__main__":
    sys.exit(main())
