"""Codex hook adapter: admit a session, add its role pack and record its work.

Codex sends nearly the same hook events as Claude Code, so this reuses the adapter in
`claude_hook` and holds only the differences.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
from typing import Any

from . import claude_hook, usage

# Registered hooks disable Codex's hook limit, so this is the only limit on hook context.
# Command output must also fit within Codex's default tool output limit.
CONTEXT_BYTES = 36_000
_PERMISSION = "The user gave that permission until the task or role changes. Make the same call again."
EDIT_CHECK = "edit-check"
LOG_TAIL = 1_000_000  # Bytes. A long tool result can stand between two sizes.
_THREAD = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_SESSION = re.compile(rf"--session=({_THREAD})(?:-({_THREAD}))?(?:-task-\d+)?")
_PATCHED = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE)
# Codex also accepts spaces before a file's line. In a patch they can be ordinary text too, so only the check counts them.
_POSSIBLE = re.compile(_PATCHED.pattern.replace("^", r"^\s*", 1), re.MULTILINE)
# Codex applies this form itself. The quotes keep the shell from changing the text.
_SHELL_PATCH = re.compile(r"\s*apply_?patch <<(['\"])(\w+)\1\n(.*\n)\2\s*", re.DOTALL)
_ALLOWED = re.compile(r"[ ]{0,3}(?P<quote>\x60?)allow (?P<code>[0-9a-f]{8})(?P=quote)\.?\s*", re.IGNORECASE)


class AskInChat(claude_hook.Adapter):
    """For an application whose hooks can refuse a call, but cannot ask the user about it."""

    permission_note = ""

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        allowed = _ALLOWED.fullmatch(str(event.get("prompt") or ""))
        key = claude_hook._identifier(event, "session_id")
        self.permission_note = ""
        if allowed and not event.get("agent_id"):
            with self.lock(key):
                state = self.load(key)
                if state and not state.get("parent") and (action := state.get("pending", {}).pop(allowed["code"].lower(), None)):
                    state["allowed"] = [*state.get("allowed", []), action]
                    self.save(key, state)
                    self.permission_note = _PERMISSION
        reply = super().prompt(event)
        if not self.permission_note:
            return reply
        context = (reply.get("hookSpecificOutput") or {}).get("additionalContext")
        return {**reply, **claude_hook._context_reply(event, "\n\n".join(filter(None, (context, self.permission_note))))}

    def ask(self, event: dict[str, Any], state: dict[str, Any] | None, reason: str) -> dict[str, Any]:
        """Refuse the call until the user allows it in a message."""
        if not state:
            return claude_hook._decision("deny", f"{reason} Ask the user to send a new message, which admits the session.")
        tool = event["tool_name"]
        # A retry of an adapter command can spell the same options differently. Keep all
        # values, the destination role and the working folder in the permission.
        shell = tool in claude_hook._SHELL_TOOLS
        actor = claude_hook._actor(event)
        call = [event["session_id"], event.get("agent_id"), state["harness_session"], state.get("role"), tool]
        if shell:
            call.append(event.get("call_folder") or event.get("cwd"))
            command = event["tool_input"].get("command") or ""
            args = self._arguments(command)
            if args and args.event in ("assign", "role", "new-task", "handoff"):
                call.extend([self.command(), vars(args), reason])
            else:
                call.append(command)
        action = hashlib.sha256(json.dumps(call, sort_keys=True).encode()).hexdigest()
        # An agent asks through its parent, but only that actor can retry this action.
        key = state["parent"] or actor
        with self.lock(key):
            owner = self._admitted(key)
            if action in owner.get("allowed", ()):
                return {}
            pending = owner.setdefault("pending", {})
            code = next((code for code, request in pending.items() if request == action), None)
            if not code and shell and "could go around" in reason:
                attempts = owner.setdefault("simplify", [])
                if action not in attempts:
                    attempts.append(action)
                    del attempts[:-64]
                    self.save(key, owner)
                    return claude_hook._decision("deny", (
                        "RealityRode can't tell that this command only reads. Try plain separate commands "
                        "such as Get-Content, Get-ChildItem, Select-String, cat, rg, git status, git log, "
                        "git show, git diff or plain test runs. These need no approval. "
                        "Running exactly the same command again will ask the user for approval."))
            if not code:
                code = secrets.token_hex(4)
                while code in pending:
                    code = secrets.token_hex(4)
                pending[code] = action
                self.save(key, owner)
        if not shell:
            reason = (f"RealityRode does not know whether {tool} can change files. "
                      "Approval covers this tool until the task or role changes.")
        elif not (args and args.event in ("assign", "role", "new-task", "handoff")):  # Their reason says it all.
            reason = claude_hook._show_command(event, reason)
        return claude_hook._decision("deny", f"{reason}\nSend only `allow {code}` to approve.")

    def _is_doctor(self, command: str) -> bool:
        """The check that the user runs through the plugin."""
        def plain(text: str) -> str:
            return re.sub("[\"']", "", text.strip().removeprefix("& ")).replace("\\", "/")

        if not self.launcher:
            return False
        doctor = plain(" ".join([*self.launcher[:-1], "doctor"]))

        rest = plain(command).removeprefix(doctor)
        return rest != plain(command) and re.fullmatch(r"(?: --session [\w-]+)?", rest) is not None

    # A permission ends with the task or role it was given for.

    @staticmethod
    def _forget_permissions(state: dict[str, Any]) -> bool:
        attempts = state.pop("simplify", None)
        pending = state.pop("pending", None)
        return bool(state.pop("allowed", None) or pending or attempts)

    def admit(self, key: str, state: dict[str, Any], label: str, text: str, next_role: str | None = None,
              *, unsure: bool = False) -> dict[str, Any]:
        self._forget_permissions(state)
        return super().admit(key, state, label, text, next_role, unsure=unsure)

    def switch(self, key: str, state: dict[str, Any], role: str) -> dict[str, Any]:
        if state.get("role") != role:
            self._forget_permissions(state)
        return super().switch(key, state, role)

    def handoff(self, args: argparse.Namespace) -> str:
        result = super().handoff(args)
        with self.lock(args.session):
            state = self._admitted(args.session)
            if self._forget_permissions(state):
                self.save(args.session, state)
        return result


def only_reads(event: dict[str, Any]) -> bool:
    tool = event.get("tool_name")
    if tool == "view_image" or claude_hook._READING_MCP_TOOL.fullmatch(str(tool)):
        return True
    command = (event.get("tool_input") or {}).get("command")
    return (tool in claude_hook._SHELL_TOOLS and isinstance(command, str)
            and all(claude_hook._only_reads(part) for part in claude_hook._commands(command)))


class Adapter(AskInChat):
    app = "Codex"
    app_id = "codex"
    notices = ("PermissionRequest",)
    question_tool = None  # Codex offers its own only in plan mode.
    provider = "openai"
    module = "pipeline.codex_hook"
    drafts = "codex-sessions"
    context_limit = 16_500  # Older plugins still let Codex cut the middle out of long replies.
    events = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "SubagentStart", "SubagentStop", "Stop", "SessionEnd")

    # Tools that cannot change project files themselves. An agent they start has its own role.
    other_tools = (
        "create_goal", "get_goal", "list_agent_models", "list_mcp_resource_templates", "list_mcp_resources",
        "read_mcp_resource", "spawn_agent", "update_goal", "update_plan", "view_image", "web_search",
        # Codex 0.180.0 puts the group in front of these names, but not of the others.
        "multi_agent_v1close_agent", "multi_agent_v1resume_agent", "multi_agent_v1send_input", "multi_agent_v1wait_agent",
    )

    @staticmethod
    def add_arguments(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--full-context", action="store_true")

    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__(args)
        self.full_context = getattr(args, "full_context", False) or getattr(args, "event", None) in ("role", "handoff", "new-task")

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
        self._missed_checks(event)
        for key in dict.fromkeys((claude_hook._actor(event), claude_hook._identifier(event, "session_id"))):
            if state := self.load(key):
                return {**event, "cwd": state["project"], "call_folder": event.get("cwd")}
        return event

    def _check_file(self, event: dict[str, Any], call: str) -> Path:
        return self.folder(claude_hook._actor(event)) / "checks" / hashlib.sha256(call.encode()).hexdigest()

    def _missed_checks(self, event: dict[str, Any]) -> None:
        """The same missing Python can prevent both tool hooks from running."""
        calls = set()
        if (event["hook_event_name"] == "PostToolUse" and event.get("tool_name") in ("Bash", "apply_patch")
                and not only_reads(event)):
            calls.add(event["tool_use_id"])
        if event.get("transcript_path") and event["hook_event_name"] != "PostToolUse":
            try:
                if path := self._log(event):
                    calls.update(_finished_calls(path))
            except OSError:
                pass  # A busy log must not prevent a policy check.
        for call in calls:
            mark = self._check_file(event, call)
            if mark.exists():
                continue
            setup = self.command().removesuffix(" hook") if self.launcher else "python integrations/codex/realityrode.py"
            self.extra["systemMessage"] = (
                f"RealityRode missed a tool call. Edits made by that call were not checked. Review the changes. "
                f"Restore Python if needed, run `{setup} setup`, run the two commands it prints and trust the hooks again.")
            if event["hook_event_name"] in ("UserPromptSubmit", "PostToolUse", "PreToolUse"):
                mark.parent.mkdir(parents=True, exist_ok=True)
                mark.touch()

    def _warn(self, event: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
        if notice := self.extra.get("systemMessage"):
            output = reply.setdefault("hookSpecificOutput", {"hookEventName": event["hook_event_name"]})
            field = "permissionDecisionReason" if "permissionDecision" in output else "additionalContext"
            output[field] = f"Tell the user now. {notice}\n{output.get(field, '')}"
        return reply

    def tool(self, event: dict[str, Any]) -> dict[str, Any]:
        return self._warn(event, super().tool(event))

    def limits(self, key: str, state: dict[str, Any]) -> dict[str, Any]:
        limits = super().limits(key, state)
        if not limits.get("role_id"):
            raise claude_hook.HookError("The chat has no role")
        return limits

    def _admission(self, key: str, state: dict[str, Any], label: str, text: str) -> list[str]:
        command = super()._admission(key, state, label, text)
        # Codex has no --claude-session for the harness to inherit a feature from. This reads one session and refuses nothing.
        previous = self.load(state["parent"] or key) if state["parent"] or state["tasks"] > 1 else None
        if previous and previous["harness_session"] != state["harness_session"]:
            command.append(f"--feature-from={previous['harness_session']}")
        return command

    def measured(self, key: str, state: dict[str, Any]) -> list[str]:
        return []  # The harness reads Codex's own log.

    def command(self, *arguments: str) -> str:
        command = super().command(*arguments)
        # PowerShell needs this before a quoted program.
        return f"& {command}" if os.name == "nt" and command.startswith("'") else command

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        suffix = "" if state["parent"] else (
            "\n- These commands write outside the project. If the sandbox stops one, ask the user to allow it.")
        if suffix and self.full_context:
            suffix += " Their replies can be long, so let them print up to 10000 tokens."
        return super().context(key, state, reply, suffix=suffix)

    def fit_context(self, reply: dict[str, Any], frame: str, file: Path) -> str:
        if self.permission_note:
            frame += "\n\n" + self.permission_note  # AskInChat appends this after the pack.
        if self.full_context:
            def size(text: str) -> int:
                return len(text.encode("utf-8"))

            return claude_hook.fit_pack(reply, CONTEXT_BYTES - size(frame) + 2, file, size)
        try:
            return super().fit_context(reply, frame, file)
        except claude_hook.HookError as exc:
            raise claude_hook.HookError(
                f"{exc}. Repeat steps 2 to 4 of the RealityRode guide for Codex, trust the hooks again and start a new session") from exc

    def inherits(self, event: dict[str, Any]) -> bool:
        return False  # The harness reads this from Codex's own log.

    def title(self, event: dict[str, Any]) -> object:
        return None  # Nothing says whether the user or the app wrote a thread's name.

    def session_start(self, event: dict[str, Any]) -> dict[str, Any]:
        if event.get("source") != "compact":  # The user may have stopped trusting the hook since.
            for mark in self.root.glob(f"{claude_hook._identifier(event, 'session_id')}*/{EDIT_CHECK}"):  # Agents' too.
                mark.unlink(missing_ok=True)
        return super().session_start(event)

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        # An agent's instructions arrive as a prompt too. SubagentStart already admitted it.
        if event.get("agent_id"):
            return {}
        return self._warn(event, super().prompt(event))

    def policy(self, event: dict[str, Any]) -> dict[str, Any]:
        folder = self.folder(claude_hook._actor(event))
        if folder.is_dir():
            (folder / EDIT_CHECK).touch()  # Shows the doctor that this session's calls are checked.
        if only_reads(event):
            return self._warn(event, {})
        reply = self._tool_policy(event)
        if not reply and event.get("tool_name") in ("Bash", "apply_patch") and event.get("tool_use_id"):
            mark = self._check_file(event, event["tool_use_id"])
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.touch()
        return self._warn(event, reply)

    def _tool_policy(self, event: dict[str, Any]) -> dict[str, Any]:
        command = str((event.get("tool_input") or {}).get("command") or "")
        if event.get("tool_name") == "Bash":
            patch = _SHELL_PATCH.fullmatch(command)
            if patch and f"\n{patch[2]}\n" not in f"\n{patch[3]}":
                event = {**event, "tool_name": "apply_patch", "tool_input": {"command": patch[3]}}
            elif re.search(r"apply_?patch", command) and "*** Begin Patch" in command:
                # Codex can report an edit as a shell call instead of a patch.
                reply = super().policy(event)
                if reply or not super().policy({**event, "tool_name": "apply_patch", "tool_input": {}}):
                    return reply
                return self.ask(event, self.load(claude_hook._actor(event)), (
                    "This form of a patch cannot be checked against assigned paths. "
                    "Send it as `apply_patch <<'EOF'` with nothing before or after it."))
        return super().policy(event)

    def watch(self, event: dict[str, Any], key: str) -> dict[str, Any]:
        self._acknowledge(event, key)
        return super().watch(event, key)

    def _acknowledge(self, event: dict[str, Any], key: str) -> None:
        """Codex starts no hook when an agent's conversation was compacted, so its log has to show that."""
        path = self._log(event) if event.get("agent_id") else None
        if path and (mark := _last_compaction(path)):
            with self.lock(key):
                if (state := self.load(key)) and state.get("compaction") != mark:
                    self.harness("watchdog", f"--session={state['harness_session']}", "--ack-reset", f"--repo={state['project']}")
                    self.new_warning(state, {"verdict": "ok"})
                    state.update(watched=0, compaction=mark)
                    self.save(key, state)

    def context_size(self, event: dict[str, Any], key: str, state: dict[str, Any]) -> int | None:
        path = self._log(event)
        return _last_size(path) if path else None

    @staticmethod
    def _log(event: dict[str, Any]) -> Path | None:
        thread = event.get("agent_id") or event["session_id"]
        path = Path(str(event.get("transcript_path") or ""))
        if thread not in path.name:  # An agent has its own log.
            path = next(usage.logs(thread), None)
        return path if path and path.is_file() else None

    def subagent_stop(self, event: dict[str, Any]) -> dict[str, Any]:
        self._acknowledge(event, claude_hook._actor(event))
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
            failed = reply.get("ok") is not True
            if failed:
                reply = {"verdict": "unknown", "reason": str(reply.get("error") or "it did not answer")}
            # Codex itself does not see this message. Leave the reason for the next check during the work.
            seen = {"told": sorted({*state.get("told", []), *state.get("told_user", [])})}
            new = self.new_warning(seen, reply)
            state.update(warned=seen["warned"], told_user=seen["told"])
            self.save(key, state)
        if not new:
            return {}
        if failed:
            return {"systemMessage": f"RealityRode could not check this session's size: {reply['reason']}."}
        advice = " Run /compact before more work." if reply["verdict"] == "reset_or_compact" and not state["parent"] else ""
        return {"systemMessage": f"RealityRode watchdog: {reply['reason']}.{advice}"}

    def targets(self, event: dict[str, Any]) -> list[str]:
        return self._paths(_POSSIBLE, event)

    @staticmethod
    def edited(event: dict[str, Any]) -> list[str]:
        """A patch can change several files. Its paths start at the folder of the call."""
        return Adapter._paths(_PATCHED, event)

    @staticmethod
    def _paths(pattern: re.Pattern[str], event: dict[str, Any]) -> list[str]:
        if event.get("tool_name") != "apply_patch":
            return []
        folder = Path(str(event.get("call_folder") or "."))
        return [str(folder / path) for path in pattern.findall(str((event.get("tool_input") or {}).get("command") or ""))]


def _finished_calls(path: Path) -> set[str]:
    possible, finished = set(), set()
    for line in _tail(path):
        if b'"call_id"' not in line:
            continue
        try:
            item = json.loads(line)
            if item.get("type") != "response_item":
                continue
            payload = item["payload"]
            call = payload["call_id"]
            if payload.get("name") == "apply_patch":
                possible.add(call)
            elif payload.get("name") == "exec_command":
                if not only_reads({"tool_name": "Bash", "tool_input": {"command": json.loads(payload["arguments"])["cmd"]}}):
                    possible.add(call)
            elif call in possible and payload.get("type") in ("function_call_output", "custom_tool_call_output"):
                if not str(payload["output"]).startswith("Command blocked by PreToolUse"):
                    finished.add(call)
        except (ValueError, KeyError, TypeError):
            continue
    return finished


def _tail(path: Path) -> list[bytes]:
    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, os.SEEK_END) - LOG_TAIL))
        return stream.read().splitlines()


def _last_compaction(path: Path) -> str | None:
    """Return the time of the last compaction near the end of Codex's log."""
    for line in reversed(_tail(path)):
        if b'"compacted"' in line:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get("type") == "compacted":
                return str(item.get("timestamp"))
    return None


def _last_size(path: Path) -> int | None:
    """Read the end of Codex's log. A size from before a compaction no longer counts."""
    for line in reversed(_tail(path)):
        if b'"token_count"' not in line and b'"compacted"' not in line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue  # The first line can be cut, and Codex may still be writing the last one.
        if item.get("type") == "compacted":
            return None
        payload = item.get("payload") or {}
        if item.get("type") == "event_msg" and payload.get("type") == "token_count":
            size = ((payload.get("info") or {}).get("last_token_usage") or {}).get("input_tokens")
            if type(size) is int and size > 0:
                return size
    return None


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    for name in ("CLAUDE_PROJECT_DIR", "AI_AGENT"):  # Set if Claude Code started Codex.
        os.environ.pop(name, None)
    return claude_hook.main(argv, launcher, Adapter)


if __name__ == "__main__":
    sys.exit(main())
