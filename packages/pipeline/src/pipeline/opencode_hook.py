"""OpenCode hook adapter: admit a session, give it its role pack and record its work.

OpenCode has no command hooks. The plugin in `integrations/opencode` turns its events into
the ones that `claude_hook` handles, so this holds only the differences.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any

from . import claude_hook, codex_hook


class Adapter(claude_hook.Adapter):
    app = "OpenCode"
    provider = "opencode"  # The plugin names the provider of each session's model.
    module = "pipeline.opencode_hook"
    drafts = "opencode-sessions"
    context_limit = 200_000  # OpenCode sends the whole system prompt.
    events = ("SessionStart", "UserPromptSubmit", "PostToolUse", "SubagentStart", "SubagentStop", "Stop", "SessionEnd")
    written: Path | None = None

    def prepare(self, event: dict[str, Any]) -> dict[str, Any]:
        self.provider = str(event.get("provider") or self.provider)
        prompt = str(event.get("prompt") or "")
        # `opencode run` puts a message with spaces in quotes.
        if len(prompt) > 1 and prompt[0] == prompt[-1] == '"' and '"' not in prompt[1:-1]:
            event = {**event, "prompt": prompt[1:-1]}
        return event

    def admit(self, key: str, state: dict[str, Any], label: str, text: str) -> dict[str, Any]:
        self.provider = state.setdefault("provider", self.provider)
        return super().admit(key, state, label, text)

    def command(self, *arguments: str) -> str:
        command = super().command(*arguments)
        # OpenCode uses PowerShell on Windows unless the user chose another shell. PowerShell needs this before a quoted program.
        shell = os.environ.get("SHELL", "").replace("\\", "/").rpartition("/")[2].lower().removesuffix(".exe")
        if os.name != "nt" or shell in ("bash", "sh", "zsh"):
            return command
        command = command.replace("'\"'\"'", "''")  # The apostrophe in a path such as O'Brien.
        return f"& {command}" if command.startswith("'") else command

    # Codex's harness sessions also have no Claude Code session to name.
    run_id = codex_hook.Adapter.run_id

    def _admitted(self, key: str) -> dict[str, Any]:
        state = super()._admitted(key)
        self.provider = state.get("provider", self.provider)
        return state

    def measured(self, key: str, state: dict[str, Any]) -> list[str]:
        return []

    def context_size(self, event: dict[str, Any], key: str, state: dict[str, Any]) -> int | None:
        return None

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        """Save the text too. The plugin adds the file to each request, so a new role replaces the old one."""
        text = super().context(key, state, reply)
        self.written = self.folder(key) / "context.md"
        self.written.write_text(text, encoding="utf-8", newline="\n")
        return text

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        key = claude_hook._identifier(event, "session_id")
        # The plugin sends no text for its own commands. They are not a new task.
        reply = super().prompt(event) if str(event.get("prompt") or "").strip() else {}
        return self._with_file(key, reply)

    def subagent_start(self, event: dict[str, Any]) -> dict[str, Any]:
        return self._with_file(claude_hook._actor(event), super().subagent_start(event))

    def _with_file(self, key: str, reply: dict[str, Any]) -> dict[str, Any]:
        if self.written:
            reply = {name: value for name, value in reply.items() if name != "hookSpecificOutput"}
        path = self.folder(key) / "context.md"
        return {**reply, "context_file": str(path)} if path.is_file() else reply

    @staticmethod
    def edited(event: dict[str, Any]) -> list[str]:
        if event.get("tool_name") == "apply_patch":
            return codex_hook.Adapter.edited({**event, "call_folder": event.get("cwd")})
        return claude_hook.Adapter.edited(event)


def forget_other_applications() -> None:
    """Drop what another application set, if it started OpenCode."""
    for name in ("CLAUDE_PROJECT_DIR", "AI_AGENT", "CODEX_THREAD_ID"):
        os.environ.pop(name, None)


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    forget_other_applications()
    return claude_hook.main(argv, launcher, Adapter)


if __name__ == "__main__":
    sys.exit(main())
