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

from . import claude_hook, claude_usage, codex_hook

LOG_TAIL = 1_000_000  # Bytes. A long tool result can stand between two sizes.
_EDITS = {"Delete", "EditNotebook", "StrReplace", "Write", "hashline_edit", "search_replace", "write"}
_SAVE_USAGE = {"UserPromptSubmit", "SubagentStart", "Stop", "StopCancelled", "SessionEnd"}
_SHELLS = {"monitor", "run_terminal_command"}
_PATHS = ("file_path", "path", "target_file", "target_notebook")
_KNOWLEDGE = re.compile(r"(?:mcp__)?(?:plugin_realityrode_)?realityrode[-_]knowledge__")


class Adapter(claude_hook.Adapter):
    app = "Grok Build"
    app_id = "grok-build"
    provider = "xai"
    module = "pipeline.grok_hook"
    drafts = "grok-sessions"
    events = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
              "SubagentStart", "SubagentStop", "PostCompact", "Stop", "StopCancelled", "SessionEnd")
    notices = ("Notification",)
    question_tool = "ask_user_question"
    # Tools that cannot change project files themselves. An agent they start has its own role.
    other_tools = (
        "ask_user_question", "enter_plan_mode", "exit_plan_mode", "get_command_or_subagent_output", "grep",
        "kill_command_or_subagent", "list_dir", "read_file", "scheduler_create", "scheduler_delete", "scheduler_list",
        "search_tool", "send_feedback", "spawn_subagent", "todo_write", "web_fetch", "web_search",
    )
    _is_doctor = codex_hook.AskInChat._is_doctor
    run_id = codex_hook.Adapter.run_id

    def measured(self, key: str, state: dict[str, Any]) -> list[str]:
        owner = self.owner(key, state)
        return [f"--claude-session={'/'.join([claude_usage.grok_session(owner[0]), *owner[1:]])}"]

    def _save_usage(self, session: str) -> None:
        """Keep the token counts of finished turns. Grok Build writes a turn's counts after the hook for its end.

        A problem with the counts must not stop the event itself. The next event saves them again.
        """
        try:
            root = Path(os.getenv("GROK_HOME") or Path.home() / ".grok") / "sessions"
            folder = next(root.glob(f"*/{session}"), None)
            if not folder:
                return
            # The session lists all agents, also those that an agent started. One in a worktree is saved in another folder.
            agents = {path.name: next(root.glob(f"*/{path.name}/usage.json"), None) for path in folder.glob("subagents/*")
                      if claude_hook._ID.fullmatch(path.name)}
            with self.lock(f"{session}-usage"):
                claude_usage.save_turns(self.usage_data(), session, _counts(folder / "usage.json"),
                                        {name: _counts(path) for name, path in agents.items() if path})
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"RealityRode could not save token counts: {type(exc).__name__}", file=sys.stderr)

    def finalize(self, key: str, state: dict[str, Any], *arguments: Any, **options: Any) -> Any:
        self._save_usage(self.owner(key, state)[0])
        return super().finalize(key, state, *arguments, **options)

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
        if event["hook_event_name"] in _SAVE_USAGE:
            self._save_usage(claude_hook._identifier(event, "session_id"))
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

    def inherits(self, event: dict[str, Any]) -> bool:
        return not (self._is_agent(event) or event.get("agent_id")) and bool(_summary(event).get("parent_session_id"))

    def title(self, event: dict[str, Any]) -> object:
        """Return the title that the user gave the chat. Grok Build's own can repeat the first message."""
        summary = _summary(event)
        return summary.get("generated_title") if summary.get("title_is_manual") is True else None

    # The role pack waits for a tool result

    waits = False  # Whether this event's reply cannot reach the model.

    def _keep(self, key: str, reply: dict[str, Any]) -> dict[str, Any]:
        """Save a notice that Grok Build would drop."""
        output = reply.pop("hookSpecificOutput", None) or {}
        if text := output.get("additionalContext"):
            with self.lock(key):
                if state := self.load(key):
                    # An earlier text can still be waiting if that turn used no tools.
                    self.save(key, {**state, "waiting": "\n\n".join(filter(None, (state.get("waiting"), text)))})
        return reply

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        """Return the role pack, or save it to wait. One write marks it as delivered, so a hook that stops cannot lose it."""
        text = super().context(key, {**state, "delivered": True}, reply)
        state.update(delivered=True, waiting=text if self.waits else None)
        self.save(key, state)
        return "" if self.waits else text

    def session_start(self, event: dict[str, Any]) -> dict[str, Any]:
        """Add nothing. A reopened conversation still holds the role pack, or it is still waiting."""
        key = claude_hook._identifier(event, "session_id")
        if event.get("source") == "new":
            return {}  # The first prompt does the rest. Grok Build does not wait for this hook, so a short run can end first.
        with self.lock(key):
            (self.folder(key) / "ended").unlink(missing_ok=True)
            if not (state := self.load(key)):
                return {}
            self.save(key, state)  # A resumed session is active again.
        return self.recover(key, {})

    def compacted(self, event: dict[str, Any]) -> dict[str, Any]:
        """The summary may have lost the role pack, so send it again."""
        self.waits, key = True, claude_hook._actor(event)
        with self.lock(key):
            if state := self.load(key):
                self.reset_size(state)
                self.context(key, state, self.show(key, state))
        return {}

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        # An agent's instructions arrive as a prompt too. SubagentStart already admitted it.
        if self._is_agent(event):
            return {}
        self.waits, key = True, claude_hook._identifier(event, "session_id")
        first = not (self.folder(key) / "state.json").is_file()
        reply = self._keep(key, super().prompt(event))
        if first:
            try:
                self.recover(key, reply)
            except Exception as exc:  # It is about other sessions. This one is admitted.
                reply["systemMessage"] = (f"RealityRode could not record earlier tasks: {type(exc).__name__}. "
                                          "The next new session tries again.")
        return reply

    @staticmethod
    def _missing(state: dict[str, Any] | None) -> bool:
        """Whether the model has not received its role pack. Delivery is not marked if the hook stopped early."""
        return bool(state) and bool(state.get("waiting") or not state.get("delivered"))

    def tool(self, event: dict[str, Any]) -> dict[str, Any]:
        reply, key = super().tool(event), claude_hook._actor(event)
        if not self._missing(self.load(key)):
            return reply
        with self.lock(key):
            state = self.load(key)
            if not self._missing(state):
                return reply  # A parallel call brought it.
            if state.get("delivered"):
                text = state.pop("waiting")
                self.save(key, state)
            else:
                text = self.context(key, state, self.show(key, state))
        notice = (reply.get("hookSpecificOutput") or {}).get("additionalContext")
        return {**reply, **claude_hook._context_reply(event, "\n\n".join(filter(None, (text, notice))))}

    def policy(self, event: dict[str, Any]) -> dict[str, Any]:
        tool, command = str(event.get("tool_name") or ""), str((event.get("tool_input") or {}).get("command") or "")
        if tool == "Bash" and self._is_doctor(command):
            return {}
        reads = (tool in self.other_tools or claude_hook._READING_MCP_TOOL.fullmatch(tool)
                 or tool == "Bash" and claude_hook._only_reads(command))
        # Grok Build shows the model only the first 256 characters of a refusal, so it cannot hold the role pack.
        if not reads and self._missing(self.load(claude_hook._actor(event))):
            return claude_hook._decision("deny", (
                "Your role instructions come with the next result. Run list_dir on the project first, read them, "
                "then repeat this call if they allow it."))
        return super().policy(event)

    def ask(self, event: dict[str, Any], state: dict[str, Any] | None, reason: str) -> dict[str, Any]:
        """Let the user decide. In a `grok -p` run nobody can, and Grok Build would end the run there."""
        # An agent has its own log, which does not say this. The log of the session that owns it does.
        folder = Path(str(event.get("transcript_path") or "")).parent
        try:
            summary = next(folder.parent.parent.glob(f"*/{claude_hook._identifier(event, 'session_id')}/summary.json"))
            headless = json.loads(summary.read_text(encoding="utf-8"))["session_kind"] == "headless"
        except (KeyError, OSError, StopIteration, TypeError, ValueError):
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
    file = Path(path)
    return str(Path(str(event.get("cwd") or ".")) / (file.expanduser() if file.parts[:1] == ("~",) else file))


def _summary(event: dict[str, Any]) -> dict[str, Any]:
    """Return what Grok Build's own list of chats says about this one."""
    try:
        path = Path(str(event.get("transcript_path") or ""))
        # A relative path would name a file of the project.
        found = json.loads(path.with_name("summary.json").read_text(encoding="utf-8")) if path.is_absolute() else None
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def _counts(path: Path) -> Any:
    """Return Grok Build's token counts of a session. The file holds nothing else."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # No turn has ended yet, or Grok Build is writing the file.
        return None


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
