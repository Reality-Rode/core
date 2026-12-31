"""Grok Build hook adapter: admit a session, give it its role pack and record its work.

Grok Build sends nearly the same hook events as Claude Code, so this reuses the adapter in
`claude_hook` and holds only the differences. The main one: it drops the text that a hook
returns for a new session or prompt. So the role pack waits, and the first tool result brings it.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from . import claude_hook, codex_hook

LOG_TAIL = 1_000_000  # Bytes. A long tool result can stand between two sizes.
_EDITS = {"Delete", "EditNotebook", "StrReplace", "Write", "hashline_edit", "search_replace", "write"}
_SHELLS = {"monitor", "run_terminal_command"}
_PATHS = ("file_path", "path", "target_file", "target_notebook")
_KNOWLEDGE = re.compile(r"(?:mcp__)?(?:plugin_realityrode_)?realityrode[-_]knowledge__")


class Adapter(claude_hook.Adapter):
    app = "Grok Build"
    provider = "xai"
    module = "pipeline.grok_hook"
    drafts = "grok-sessions"
    events = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
              "SubagentStart", "SubagentStop", "PostCompact", "Stop", "SessionEnd")
    # Tools that cannot change project files themselves. An agent they start has its own role.
    other_tools = (
        "ask_user_question", "enter_plan_mode", "exit_plan_mode", "get_command_or_subagent_output", "grep",
        "kill_command_or_subagent", "list_dir", "read_file", "scheduler_create", "scheduler_delete", "scheduler_list",
        "search_tool", "send_feedback", "spawn_subagent", "todo_write", "web_fetch", "web_search",
    )
    _is_doctor = codex_hook.AskInChat._is_doctor
    run_id = codex_hook.Adapter.run_id

    def measured(self, key: str, state: dict[str, Any]) -> list[str]:
        return []  # Token use is not read yet, so the harness reports it as unavailable.

    def command(self, *arguments: str) -> str:
        command = super().command(*arguments)
        shell = os.environ.get("GROK_SHELL", "").replace("\\", "/").rpartition("/")[2].lower().removesuffix(".exe")
        if os.name != "nt" or shell in ("bash", "sh"):
            return command
        command = command.replace("'\"'\"'", "''")  # The apostrophe in a path such as O'Brien.
        return f"& {command}" if command.startswith("'") else command  # PowerShell needs this before a quoted program.

    # Input

    def prepare(self, event: dict[str, Any]) -> dict[str, Any]:
        event = self._with_parent(event)
        arguments = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        tool = str(event.get("tool_name") or "")
        if tool in _EDITS:
            path = next((str(arguments[name]) for name in _PATHS if arguments.get(name)), "")
            return {**event, "tool_name": "Edit", "tool_input": {"file_path": _full(path, event)} if path else {}}
        if tool in _SHELLS:
            return {**event, "tool_name": "Bash"}
        if _KNOWLEDGE.match(tool):  # The name that the shared check knows it by.
            return {**event, "tool_name": _KNOWLEDGE.sub("mcp__realityrode-knowledge__", tool, count=1)}
        return event

    def _with_parent(self, event: dict[str, Any]) -> dict[str, Any]:
        """An agent's own events name only the agent. The draft from its start also names the session that owns it."""
        session = claude_hook._identifier(event, "session_id")
        if event["hook_event_name"] != "SubagentStart" and not event.get("agent_type"):
            return event
        agent = event.get("agent_id") if event["hook_event_name"] == "SubagentStart" else session
        saved = next(self.root.glob(f"*-{session}/state.json"), None)
        owner = saved.parent.name.removesuffix(f"-{session}") if saved else session
        # Without a draft, the agent was never admitted. It then has no role and may only read.
        return {**event, "session_id": owner, "agent_id": agent} if saved or agent != session else event

    @staticmethod
    def _is_agent(event: dict[str, Any]) -> bool:
        return bool(event.get("agent_type"))

    # The role pack waits for a tool result

    starting = False

    def _keep(self, key: str, reply: dict[str, Any]) -> dict[str, Any]:
        """Save the text that Grok Build would drop."""
        output = reply.pop("hookSpecificOutput", None) or {}
        if text := output.get("additionalContext"):
            with self.lock(key):
                if state := self.load(key):
                    # An earlier text can still be waiting if that turn used no tools.
                    self.save(key, {**state, "waiting": "\n\n".join(filter(None, (state.get("waiting"), text)))})
        return reply

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        text = super().context(key, state, reply)
        if not self.starting and state.pop("waiting", None):  # A command such as `role` prints the new text itself.
            self.save(key, state)
        return text

    def session_start(self, event: dict[str, Any]) -> dict[str, Any]:
        """Add nothing. A reopened conversation still holds the role pack, or it is still waiting.

        This can run at the same time as the first prompt, so it must not touch the text that waits.
        """
        self.starting = True
        reply = super().session_start(event)
        reply.pop("hookSpecificOutput", None)
        return reply

    def compacted(self, event: dict[str, Any]) -> dict[str, Any]:
        """The summary may have lost the role pack, so send it again."""
        key = claude_hook._actor(event)
        return self._keep(key, super().session_start({**event, "session_id": key, "source": "compact"}))

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        # An agent's instructions arrive as a prompt too. SubagentStart already admitted it.
        if self._is_agent(event):
            return {}
        return self._keep(claude_hook._identifier(event, "session_id"), super().prompt(event))

    def tool(self, event: dict[str, Any]) -> dict[str, Any]:
        reply, key = super().tool(event), claude_hook._actor(event)
        if not (self.load(key) or {}).get("waiting"):
            return reply
        with self.lock(key):
            state = self.load(key) or {}
            text = state.pop("waiting", None)
            if not text:
                return reply  # A parallel call brought it.
            self.save(key, state)
        notice = (reply.get("hookSpecificOutput") or {}).get("additionalContext")
        return {**reply, **claude_hook._context_reply(event, "\n\n".join(filter(None, (text, notice))))}

    def policy(self, event: dict[str, Any]) -> dict[str, Any]:
        tool, command = str(event.get("tool_name") or ""), str((event.get("tool_input") or {}).get("command") or "")
        if tool == "Bash" and self._is_doctor(command):
            return {}
        reads = (tool in self.other_tools or claude_hook._READING_MCP_TOOL.fullmatch(tool)
                 or tool == "Bash" and claude_hook._only_reads(command))
        # Grok Build shows the model only the first 256 characters of a refusal, so it cannot hold the role pack.
        if not reads and (self.load(claude_hook._actor(event)) or {}).get("waiting"):
            return claude_hook._decision("deny", (
                "Your role instructions come with the next result. Run list_dir on the project first, read them, "
                "then repeat this call if they allow it."))
        return super().policy(event)

    def ask(self, event: dict[str, Any], state: dict[str, Any] | None, reason: str) -> dict[str, Any]:
        """Let the user decide. In a `grok -p` run nobody can, and Grok Build would end the run there."""
        try:
            summary = json.loads(Path(event["transcript_path"]).with_name("summary.json").read_text(encoding="utf-8"))
            headless = summary["session_kind"] == "headless"
        except (KeyError, OSError, TypeError, ValueError):
            headless = False
        if not headless:
            return super().ask(event, state, reason)
        # The model sees only the start of this.
        return claude_hook._decision("deny", "This role needs the user's permission for this call, and nobody can allow it in "
                                             "this run. Work without it, and say in your reply what you could not do.")

    # Other events

    def session_end(self, event: dict[str, Any]) -> dict[str, Any]:
        # The end of an agent is not the end of the session that owns it.
        return {} if self._is_agent(event) else super().session_end(event)

    def context_size(self, event: dict[str, Any], key: str, state: dict[str, Any]) -> int | None:
        path = Path(str(event.get("transcript_path") or ""))
        return _last_size(path, state.get("compacted", 0)) if path.is_file() else None


def _full(path: str, event: dict[str, Any]) -> str:
    """Return the file that Grok Build opens. It also accepts a file address and `~`."""
    if path.startswith("file://"):
        path = url2pathname(urlsplit(path).path)
    return str(Path(str(event.get("cwd") or ".")) / Path(path).expanduser())


def _last_size(path: Path, after: float) -> int | None:
    """Read from the end of Grok Build's log how many tokens the conversation holds. Only the counts are used."""
    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, os.SEEK_END) - LOG_TAIL))
        lines = stream.read().splitlines()
    for line in reversed(lines):
        if b'"totalTokens"' not in line:
            continue
        try:
            item = json.loads(line)
            size = item["params"]["_meta"]["totalTokens"]
        except (KeyError, TypeError, ValueError):
            continue  # Another kind of entry, or a line that is cut or still being written.
        if type(size) is int and size > 0:
            return size if item.get("timestamp", 0) >= after else None
    return None


def forget_other_applications() -> None:
    """These are set if Claude Code or Codex started Grok Build."""
    for name in ("AI_AGENT", "CODEX_THREAD_ID"):
        os.environ.pop(name, None)


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    forget_other_applications()
    return claude_hook.main(argv, launcher, Adapter)


if __name__ == "__main__":
    sys.exit(main())
