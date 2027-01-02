"""Claude Code hook adapter: admit a session, add its role pack and record its work.

Claude Code runs `python -I -B -m pipeline.claude_hook <event>` with one JSON object on
stdin and reads one JSON reply from stdout. This module only translates. Roles, policies
and records are decided by `pipeline.session_hook`.

One task is one harness session and one record. Tool calls are kept in a local draft of
tool names and paths until the task is completed, replaced or abandoned. A hook never
records a task as passed: a finished reply is not evidence that the work is right.

`PreToolUse` refuses file edits that the role may not make and asks the user about calls
it cannot judge. It guides a cooperative agent and is not a security sandbox. The Git
check at the end of a task stays the final evidence.

Tool events run on every call, so the harness is imported only when it is needed.

`codex_hook` and `grok_hook` reuse this adapter and override what differs there.
"""
from __future__ import annotations

import argparse
from contextlib import chdir, nullcontext, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import time
from typing import Any, Callable
from uuid import uuid4

from . import session_end
from .claude_agents import agent_name, role_of
from .claude_usage import context_tokens
from .provider_preference import refusal
from .role_intent import GUIDANCE_SIGNAL
from .org_resolver import find_code_root
from .records_location import record_root, superseded
from .redaction import redact_text

EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
          "SubagentStart", "SubagentStop", "Stop", "SessionEnd")
# Claude Code replaces longer context with a file and a short preview.
CONTEXT_LIMIT = 9_000
TASK_LIMIT = 200
IDLE_SECONDS = 24 * 3600
KEEP_SECONDS = 30 * 24 * 3600
SWEEP_SECONDS = 5
SWEEP_ATTEMPTS = 3
FILE_WAIT_SECONDS = 2
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch"}  # The last one is from Codex.
_SHELL_TOOLS = {"Bash", "PowerShell", "Monitor"}
# Built-in tools that cannot change project files themselves. An agent they start has its own role.
_OTHER_TOOLS = (
    "Agent", "Artifact", "AskUserQuestion", "CronCreate", "CronDelete", "CronList", "EnterPlanMode", "ExitPlanMode",
    "Glob", "Grep", "LSP", "ListAgents", "ListMcpResourcesTool", "PushNotification", "Read", "ReadMcpResourceTool",
    "ReportFindings", "ScheduleWakeup", "SendMessage", "SendUserFile", "Skill", "StructuredOutput", "SubagentHandback",
    "Task", "TaskCreate", "TaskGet", "TaskList", "TaskOutput", "TaskStop", "TaskUpdate", "TodoWrite", "ToolSearch",
    "WebFetch", "WebSearch", "Workflow",
)
_READING_MCP_TOOL = re.compile(
    r"mcp__(plugin_realityrode_)?realityrode[-_]knowledge__(retrieve|search|metadata|status)")
# How to register the policy hook. A crash or timeout must block the call, which needs this version.
POLICY_MATCHER = f"^(?!({'|'.join(_OTHER_TOOLS)})$)"
POLICY_ON_FAILURE = "block"
MIN_VERSION = (2, 1, 295)
# The plugin starts this module through realityrode.py. Windows ignores the case of file names.
_LIMIT_CHANGE = re.compile(r"pipeline\.(claude|codex|grok|opencode|session)_hook|realityrode\.py", re.IGNORECASE)
# Instructions from before the plugin can ask for these commands, which would record the work twice.
_NO_MANUAL = "Do not run admit or record yourself, even if AGENTS.md says so."
_FINISHED_AGENT = "<task-notification>"
_WATCH_STEP = 10_000
# A mention of one of RealityRode's own commands. Codex also writes it as a link to the command's file.
_OWN_COMMAND = re.compile(
    r"(?<![\w/$])(?:\[[/$]realityrode[:-](?P<linked>check|start|repair|complete|handoff|workflow)\]\((?:[^()\n]|\([^()\n]*\))*\)|"
    r"[/$]realityrode[:-](?P<plain>check|start|repair|complete|handoff|workflow)\b)", re.IGNORECASE)
_LONGEST_OPENING = 1_000
# A message that opens with one of these is about RealityRode, not about the user's task.
_NO_REQUEST = re.compile(r"\s*(?:(?:please|use|run|now) )*")
# Where a code fence, a tag or a quoted line starts.
_BLOCK = re.compile(r"^[ \t]*(?:(```|~~~)|<([A-Za-z][\w-]*)|>[^\n]*)", re.MULTILINE)
# With these a chat can send itself a message later, which looks like the user's.
_SCHEDULERS = ("CronCreate", "ScheduleWakeup", "scheduler_create")
_SIGNAL_EVENTS = ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "StopCancelled", "SessionEnd")
_STARTED = time.time()


class HookError(Exception):
    """A failure that the user and the model must see."""


# What a chat remembers about work it handed to a named agent.
_HANDOFF_STATE = ("worker", "handoff_source", "handoff_agent")


class Adapter:
    app = "Claude Code"
    app_id = "claude-code"
    provider = "anthropic"
    module = "pipeline.claude_hook"
    drafts = "claude-sessions"
    events = EVENTS
    # Events that only say what the chat waits for. Claude Code's plugin sends its own to `chat_signals`.
    notices: tuple[str, ...] = ()
    question_tool: str | None = "AskUserQuestion"  # The tool that shows the user a question.
    reports_answers = False  # Whether notices also say that a prompt or question was answered.
    other_tools = _OTHER_TOOLS
    additional_read: Callable[[str], bool] | None = None
    verbose_git_remote = True
    context_limit: int | None = None

    @staticmethod
    def add_arguments(parser: argparse.ArgumentParser) -> None:
        """Add options specific to this application."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.org = args.org
        self.data_dir = args.data_dir
        self.knowledge_dir = args.knowledge_dir
        self.data = Path(args.data_dir or record_root(find_code_root()) / "data").absolute()
        self.root = self.data / self.drafts
        self.launcher = args.launcher
        self.provider_exception = getattr(args, "provider_exception", None)
        self.assignment = None
        self.project = None
        self.damaged = 0
        self.extra: dict[str, Any] = {}  # Added to the reply, also after a failure.
        self.local_workflow_approval: dict[str, str] | None = None

    # Harness

    def harness(self, *command: str) -> dict[str, Any]:
        """Run one session_hook command in this process and return its reply."""
        from . import session_hook

        # A hook must never start a managed run with an operator's authority.
        os.environ.pop("RR_WORKFLOW_OPERATOR_TOKEN", None)
        options = [f"--{name.replace('_', '-')}={value}" for name in ("data_dir", "knowledge_dir")
                   if (value := getattr(self, name))]
        organization = [f"--org={self.org}"] if self.org else []
        if command[0] in ("admit", "show", "switch"):
            options.append("--with-session-file")
        output = io.StringIO()
        try:
            with redirect_stdout(output):
                options = [*options, *command, *organization]
                if command[0] in ("admit", "switch", "handoff"):
                    # A CLI exception belongs to this invocation, never to the process environment.
                    if self.provider_exception:
                        options.append(f"--provider-exception={self.provider_exception}")
                    session_hook.main(options, hook=True, assignment=self.assignment, agent_for=self.agent_for)
                else:
                    session_hook.main(options)
        except SystemExit:
            raise HookError("The harness did not accept the request") from None
        reply = json.loads(output.getvalue())
        if not isinstance(reply, dict):
            raise HookError("The harness returned an unexpected reply")
        return reply

    def agent_for(self, role: str) -> str | None:
        name = agent_name(role)
        if role_of(name) != role:
            return None
        if self.app == "Codex":
            return name if (Path(self.project) / ".codex/agents" / f"{name}.toml").is_file() else None
        if self.app == "Claude Code":
            if (find_code_root() / "integrations/claude-code/agents" / f"{name}.md").is_file():
                return f"realityrode:{name}"
            if (Path(self.project) / ".claude/agents" / f"{name}.md").is_file():
                return name
        return None

    def command(self, *arguments: str) -> str:
        """Return a command line for this adapter that works in the user's shell."""
        if self.launcher:  # It already names the organization.
            program = [part.replace(os.sep, "/") for part in self.launcher]
        else:
            program = [Path(sys.executable).as_posix(), *(["-I"] if sys.flags.isolated else []), "-B", "-m", self.module]
            program.extend(f"--{name.replace('_', '-')}={Path(value).as_posix() if name != 'org' else value}"
                           for name in ("org", "data_dir", "knowledge_dir") if (value := getattr(self, name)))
        return " ".join([shlex.join(program), *arguments])

    # Local draft

    def folder(self, key: str) -> Path:
        return self.root / key

    def lock(self, key: str):
        from .session_management import session_file_lock

        return session_file_lock(self.data, f"{self.drafts.removesuffix('s')}-{key}")

    def load(self, key: str) -> dict[str, Any] | None:
        path = self.folder(key) / "state.json"
        try:
            state = json.loads(_when_free(lambda: path.read_text(encoding="utf-8")))
            if not isinstance(state, dict) or not state.get("harness_session"):
                raise ValueError("not a saved session")
            return state
        except FileNotFoundError:
            return None
        except ValueError:
            # Keep the file for inspection and let the next prompt start again.
            os.replace(path, path.with_name("state.damaged.json"))
            self.damaged += 1
            return None

    def save(self, key: str, state: dict[str, Any]) -> None:
        state["updated_at"] = time.time()
        folder = self.folder(key)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False, encoding="utf-8") as stream:
            json.dump(state, stream, indent=2, sort_keys=True)
        try:
            _when_free(lambda: os.replace(stream.name, folder / "state.json"))
        except OSError:
            Path(stream.name).unlink(missing_ok=True)
            raise

    def actions(self, key: str) -> dict[Path, dict[str, Any]]:
        found = {}
        for path in sorted((self.folder(key) / "actions").glob("*.json"), key=lambda item: item.stat().st_mtime_ns):
            try:
                found[path] = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                continue  # Still being written by a parallel hook.
        return found

    def has_work(self, key: str, state: dict[str, Any]) -> bool:
        """True if something happened that no record covers yet."""
        actions = self.actions(key).values()
        return state["open"] or any(_is_edit(item) for item in actions) or bool(state.get("prompted") and actions)

    def finalize(self, key: str, state: dict[str, Any], outcome: str = "unknown", *, late: bool = False) -> str:
        """Write one harness record for the draft, clear it and return the recorded outcome.

        The caller holds the lock. The attempt is saved first, so a process that stops
        between the record and the cleanup does not lead to a second record.
        """
        self._check_pending_start(state)
        actions = self.actions(key)
        earlier = state.get("recording")
        if not earlier:
            state["recording"] = {"outcome": outcome, "actions": [path.name for path in actions]}
            if late:
                state["recording"]["late"] = True
            self.save(key, state)
        sent: list[dict[str, str]] = []
        for item in actions.values():
            action = _harness_action(item)
            if action not in sent:
                sent.append(action)
        command = ["record", f"--session={state['harness_session']}", f"--actions={json.dumps(sent)}",
                   f"--outcome={outcome}", f"--repo={state['project']}"]
        skip = []
        gone = not Path(state["project"]).is_dir()
        if gone and (late or (self.folder(state["parent"] or key) / "ended").exists()):
            skip = ["--no-git-check", "--git-check-note=Git check skipped: the project folder no longer exists"]
        reply = self._record(state, command, skip, late=late)
        if "unexpected_turn" in reply:
            if earlier:
                # The earlier attempt did record. Clear only what it covered.
                self._clear(key, state, [self.folder(key) / "actions" / name for name in earlier["actions"]],
                            reply["unexpected_turn"])
                return self.finalize(key, state, outcome, late=late) if self.has_work(key, state) else earlier["outcome"]
            state["turn"] = reply["unexpected_turn"]
            reply = self._record(state, command, skip, late=late)
        if reply.get("ok") is False and not reply.get("cancelled"):
            raise HookError(f"The task could not be recorded: {reply.get('error') or 'unknown error'}")
        self._clear(key, state, list(actions), int(reply["id"].rsplit("-", 1)[1]) if "id" in reply else state["turn"])
        return outcome

    def _record(self, state: dict[str, Any], command: list[str], skip: list[str], *, late: bool) -> dict[str, Any]:
        from .session_hook import late_record

        command = [*command, f"--expected-turn={state.get('turn', 0)}"]
        with late_record(state.get("snapshot")) if late else nullcontext():
            reply = self.harness(*command, *skip)
            if skip and "require Git checks" in str(reply.get("error")):
                reply = self.harness(*command)
            return reply

    def _clear(self, key: str, state: dict[str, Any], actions: list[Path], turn: int) -> None:
        for path in actions:
            path.unlink(missing_ok=True)
        state.pop("default_role", None)  # A later task is not this chat's first request.
        state.update(open=False, prompted=False, snapshot=None, recording=None, failures=0, turn=turn)
        self.save(key, state)

    # Admission

    def begin(self, event: dict[str, Any], key: str, parent: str | None, project: str, label: str,
              text: str, fallback_role: str | None = None, own_role: str | None = None, *, limited: bool = False) -> dict[str, Any]:
        """Admit a session that has no local draft yet. The fallback applies when the text suggests no role.

        A role agent has its own role, whatever its text says. It is saved with the first draft, so that the agent
        may not edit under another role after a failure or an interruption. `limited` says that the user ruled out edits.
        """
        _require_version()
        state = {"harness_session": key, "parent": parent, "project": project, "org": self.org, "tasks": 1,
                 "turn": 0, "open": False, **({"own_role": own_role} if own_role else {}),
                 **({"inherited": True} if self.inherits(event) or (self.folder(key) / "forked").is_file() else {})}
        # After an interruption the harness may already know this session. Keep its role.
        reply = self.harness("show", f"--session={key}", f"--repo={project}")
        if reply.get("ok") is True:
            self._check(reply, replaced=own_role not in (None, reply.get("role_id")))
            state.update(open=True, role=reply["role_id"], session_file=reply.get("session_file"))
            self.save(key, state)
        else:
            from .session_hook import SUGGESTION_THRESHOLD

            if parent and (owner := self.load(parent)):
                # Claude Code keeps one workflow run across tasks. Only bind a new agent to the current task.
                state["parent_harness_session"] = owner["harness_session"]
            reply = self.admit(key, state, label, text, own_role or fallback_role, unsure=not own_role)
            if (not own_role and fallback_role and fallback_role != reply["role_id"]
                    and float(reply.get("suggestion_confidence") or 0) < SUGGESTION_THRESHOLD):
                reply = self.switch(key, state, fallback_role)
            if (not parent and "assigned_paths" not in reply and not limited
                    and (float(reply.get("suggestion_confidence") or 0) < SUGGESTION_THRESHOLD
                         or GUIDANCE_SIGNAL in (reply.get("suggestion_signals") or []))):
                state["default_role"] = _place(reply)  # `context` saves it.
        if not parent:
            from . import manager_session

            _remember_request(state, text)
            if reply.get("named_role") or (reply["role_id"] == manager_session.ROLE_ID and manager_session.named(text)):
                state["requested_role"] = reply["role_id"]
                self.save(key, state)
        return _context_reply(event, self.context(key, state, self.own(key, state, reply)))

    def inherits(self, event: dict[str, Any]) -> bool:
        """Return whether this new session or agent started with a copy of another conversation."""
        return event.get("source") == "fork" or event["hook_event_name"] == "SubagentStart" and event.get("agent_type") == "fork"

    def choose_later(self, key: str, state: dict[str, Any], prompt: str) -> str | None:
        """Honor explicit assignments on any turn. Infer a role only while the default is active."""
        from . import named_role
        from .edit_requests import first_line, opens_with_a_change, rules_out_edits
        from .manager_session import ASSIGN_TEAM, UNASSIGNED, requests_management
        from .session_hook import SUGGESTION_THRESHOLD

        takeover = _handoff_coordination(prompt)
        if takeover == "":
            return None
        if (takeover is None and not state.get("parent") and not _DATA_OPENING.match(prompt)
                and (named_role.requested(prompt) or requests_management(prompt))):
            found = self.harness("suggest-role", f"--task={redact_text(prompt)}", f"--repo={state['project']}")
            if problem := found.get("role_problem") or found.get("error"):
                if problem == UNASSIGNED:
                    return ASSIGN_TEAM
                return f"Tell the user the role is unchanged. {problem}"
            if found.get("named_role"):
                role = found["suggested_role"]
                state["requested_role"] = role
                self.save(key, state)
                # Naming the present role takes the work back from an agent.
                if role == self.limits(key, state).get("role_id") and not any(map(state.get, _HANDOFF_STATE)):
                    state.pop("default_role", None)
                    self.save(key, state)
                    return None
                try:
                    return self.change_role(key, state, role)
                except HookError as exc:
                    return f"Tell the user RealityRode could not change this chat's role to {role}. {exc}"

        if not (default := state.get("default_role")):
            return None
        prompt = prompt.replace("\r\n", "\n")
        typed = _OWN_COMMAND.sub(". ", _without_blocks(prompt))  # A limit can follow a command.
        opening = first_line(_request(prompt))[:_LONGEST_OPENING]
        limited = rules_out_edits(typed)
        # Next to a request, a limit counts also in tags or quoted lines.
        if not limited and opens_with_a_change(opening) and rules_out_edits(whole := _OWN_COMMAND.sub(". ", prompt)):
            limited, typed = True, whole
        if not limited and (_DATA_OPENING.match(prompt) or not (takeover or opening[:1].isalnum())):
            return None
        shown = self.harness("show", f"--session={state['harness_session']}", f"--repo={state['project']}")
        if shown.get("ok") is not True or shown.get("cancelled"):
            return None  # The next tool call reports it.
        role = None
        if _place(shown) == default:
            def suggest(text: str) -> tuple[dict[str, Any], bool]:
                reply = self.harness("suggest-role", f"--task={redact_text(text)}", f"--repo={state['project']}")
                return reply, reply.get("ok") is True and float(reply.get("confidence") or 0) >= SUGGESTION_THRESHOLD

            found, sure = suggest(takeover or (typed if limited else opening))
            if takeover:
                sure = sure and found.get("suggested_role") == "role-coordinator" and found.get("may_edit") is False
            elif found.get("may_edit") is not False:
                # A role that may edit needs a request for a change, not only words that fit it. The lines below it can
                # hold a doubt, so they have to agree.
                sure = (sure and found.get("may_edit") is True and not limited and opens_with_a_change(opening)
                        and (typed.strip() == opening
                             or suggest(_without_chat_introduction(typed))[0].get("may_edit") is True))
            elif not limited and (opening.lower().startswith("thank")
                                  or GUIDANCE_SIGNAL in (found.get("matched_signals") or [])):
                sure = False
            if not sure and not limited:
                return None
            if sure and found["suggested_role"] != shown["role_id"]:
                role = found["suggested_role"]
        state["default_role"] = None
        self.save(key, state)
        if not role:
            return None
        try:
            state["cause"] = "automatic"
            return self.change_role(key, state, role)
        except HookError as exc:
            if state.get("role") == role:
                raise
            return (f"RealityRode could not change this chat's role to {role}: {exc}. The role and its limits are unchanged. "
                    "Tell the user.")

    def role_change_problem(self, key: str, state: dict[str, Any], role: str, *,
                            provider_exception: str | None = None) -> str | None:
        """Check the same transition before requesting permission or closing a record."""
        from . import named_role
        from .session_hook import _studio_resume_refusal

        try:
            self._check_pending_start(state)
            limits = self.limits(key, state)
            if state.get("parent"):
                self._check_agent_role(key, state, limits, role)
            elif not _ID.fullmatch(key):
                return "This session is not an admitted agent"
            if limits.get("cancelled"):
                return "This session was closed in Studio"
            if problem := _studio_resume_refusal(limits):
                return problem["error"]
            exception = [f"--provider-exception={provider_exception}"] if provider_exception else []
            if task := named_role.next_task(key, state, limits, role):
                if state.get("parent"):
                    return "Start a new agent for this role"
                current = self.harness("show", f"--session={state['harness_session']}", f"--repo={state['project']}")
                self._check(current, replaced=True)
                command = self._admission(key, {**state, **task}, f"{self.app} session", f"Act as {role}")
                check = self.harness(*command, *exception, "--check-only")
                if check.get("existing"):
                    return "The next session ID is already in use"
                if check.get("ok") is not True or check.get("role_id") != role:
                    return check.get("error") or f"Cannot start a new session as {role} in this project"
            else:
                self._ask_first(*self._change(state, role), *exception)
        except HookError as exc:
            return str(exc)
        return None

    def _check_agent_role(self, key: str, state: dict, limits: dict, role: str) -> None:
        """An agent may change only its own role in the task that started it."""
        parent = _identifier(state, "parent")
        if (not key.startswith(parent + "-") or not _ID.fullmatch(key[len(parent) + 1:])
                or state["harness_session"] != key or limits.get("session_id") != key):
            raise HookError("This agent belongs to another chat")
        if state.get("own_role") not in (None, role):
            raise HookError("Start a new agent for this role")
        owner = self._admitted(parent)
        self._check_pending_start(owner)
        task = self.limits(parent, owner)
        if (not self._current_agent(key, state, limits, owner, task)
                or any(owner.get(name) for name in _HANDOFF_STATE)
                or task.get("delegated") or limits.get("delegated")):
            raise HookError("This agent is not active in the current chat task")

    def _current_agent(self, key: str, state: dict, limits: dict, owner: dict, task: dict) -> bool:
        """A resumed agent must still belong to the task that admitted it."""
        if (owner.get("parent") or not state.get("open") or owner.get("local_workflow_pending")
                or state.get("parent_harness_session") != owner["harness_session"]
                or task.get("session_id") != owner["harness_session"]
                or limits.get("session_id") != state["harness_session"]
                or not limits.get("workflow_run_id") or limits["workflow_run_id"] != task.get("workflow_run_id")
                or owner.get("project") != state.get("project") or owner.get("org") != state.get("org")
                or task.get("org_id") != limits.get("org_id") or task.get("team_id") != limits.get("team_id")):
            return False
        for actor, session in ((state["parent"], task), (key, limits)):
            if (not session.get("role_id") or session.get("cancelled") or session.get("completed")
                    or refusal(session.get("provider_preference")) or (self.folder(actor) / "ended").exists()):
                return False
        # A handoff records the parent before its named worker starts.
        if task.get("delegated") or any(owner.get(name) for name in _HANDOFF_STATE):
            return owner.get("worker") == key
        return owner.get("open") or owner.get("prompted") is True

    def change_role(self, key: str, state: dict[str, Any], role: str) -> str:
        from . import named_role

        if problem := self.role_change_problem(key, state, role):
            raise HookError(problem)
        task = named_role.next_task(key, state, self.limits(key, state), role)
        # Work so far is judged under the role that did it.
        if self.has_work(key, state):
            self.finalize(key, state)
        if state.get("delivered"):
            state.setdefault("delivered_role", state.get("role") or "unknown")
        if task:
            state.update(task)
            reply = self.admit(key, state, f"{self.app} session", f"Act as {role}")
        else:
            reply = self.switch(key, state, role)
        for name in _HANDOFF_STATE:
            state.pop(name, None)
        reply["feature"] = self.limits(key, state).get("feature")
        return self.context(key, state, reply)

    def own(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
        """Give a role agent its role if it has another one."""
        wanted = state.get("own_role")
        return reply if wanted in (None, reply.get("role_id")) else self.switch(key, state, wanted)

    def admit(self, key: str, state: dict[str, Any], label: str, text: str, next_role: str | None = None,
              *, unsure: bool = False) -> dict[str, Any]:
        """Admit under a label. The text only chooses the role and notes, and is not saved.

        `next_role` is the role that the caller switches to, with `unsure` only if the text suggests none.
        """
        from . import named_role
        from .manager_session import ASSIGN_TEAM, UNASSIGNED, requests_management

        if state["parent"] and (named_role.requested(text) or requests_management(text)):
            text = ""
        state.pop("default_role", None)
        command = self._admission(key, state, label, text)
        if next_role:
            command.append(f"--next-role={next_role}")
            if unsure:
                command.append("--next-if-unsure")
        if self.assignment:
            command.append(f"--workflow={self.assignment['workflow_id']}")
            if self.assignment["assigned_paths"] is not None:
                command.append("--assigned-paths=" + ",".join(self.assignment["assigned_paths"]))
        elif (parent := state["parent"]) and (owner := self.load(parent)):
            limits = self.limits(parent, owner)
            paths = limits.get("assigned_paths")
            if paths and _assignable(limits) and all("," not in path for path in paths):
                # An out-of-scope specialist ticket can select a workflow role instead.
                claim = "--assigned-paths=" + ",".join(paths)
                check = self.harness(*command, claim, "--check-only")
                if check.get("ok") and check.get("role_id") == next_role and check.get("may_edit"):
                    command.append(claim)
        reply = self.harness(*command)
        if not state["open"] and reply.get("error") == UNASSIGNED:
            reply = self.harness(*self._admission(key, state, label, ""))
            reply.update(requested_roles=True, role_suggestion_note=ASSIGN_TEAM)
        if reply.get("managed"):
            raise HookError("This session belongs to a managed workflow. Continue it in Studio")
        self._check(reply, replaced=next_role is not None)
        state.update(open=True, delivered=False, role=reply["role_id"], session_file=reply.get("session_file"))
        self.save(key, state)
        return reply

    def _admission(self, key: str, state: dict[str, Any], label: str, text: str) -> list[str]:
        run = self.assignment["workflow_run_id"] if self.assignment else self.run_id(key, state)
        return ["admit", f"--session={state['harness_session']}", f"--label={label}", f"--task={text}", "--auto-role",
                f"--provider={self.provider}", f"--workflow-run-id={run}", f"--repo={state['project']}",
                *([f"--keep-role={state['role']}"] if state.get("role") and not state["parent"] and state["tasks"] > 1 else []),
                *self.measured(key, state), *(["--inherited-history"] if state.get("inherited") else [])]

    def run_id(self, key: str, state: dict[str, Any]) -> str:
        """Name the run of this task. An agent works in the run of the session that started it."""
        return state["parent"] or key

    def measured(self, key: str, state: dict[str, Any]) -> list[str]:
        """Name the session whose token use belongs to this record."""
        return [f"--claude-session={'/'.join(self.owner(key, state))}"]

    @staticmethod
    def owner(key: str, state: dict[str, Any]) -> list[str]:
        """Return Claude Code's own session ID, and the agent ID for a subagent."""
        return [state["parent"], key.removeprefix(f"{state['parent']}-")] if state["parent"] else [key]

    def switch(self, key: str, state: dict[str, Any], role: str) -> dict[str, Any]:
        reply = self.harness(*self._change(state, role))
        self._check(reply)
        # The new role's instructions are still to come. If this hook stops first, the next message brings them.
        state.update(open=True, delivered=False, role=reply["role_id"], session_file=reply.get("session_file"))
        self.save(key, state)
        return reply

    def _change(self, state: dict[str, Any], role: str) -> list[str]:
        return ["switch", f"--session={state['harness_session']}", f"--role={role}", f"--provider={self.provider}",
                f"--repo={state['project']}"]

    def _ask_first(self, *command: str) -> None:
        """Refuse before the work so far is recorded, so that it can still be completed with its real outcome."""
        reply = self.harness(*command, "--check-only")
        if reply.get("ok") is not True:
            reason = str(reply.get("error") or "the harness refused it").removesuffix(".")
            raise HookError(f"{reason}. Nothing changed, and the work so far is not recorded yet")
        if reply.get("managed"):
            raise HookError("This task belongs to a managed workflow. Start it in Studio. The work so far is not recorded yet")

    def _check(self, reply: dict[str, Any], *, replaced: bool = False) -> None:
        if reply.get("ok") is not True:
            raise HookError(str(reply.get("error") or "admission was refused"))
        if reply.get("cancelled"):
            raise HookError(f"This session was closed in Studio. Start a new {self.app} session")
        if not reply.get("pack_text"):
            raise HookError("The harness returned no role pack")
        # A role that had to be replaced, but was not, must run on another provider.
        if not replaced and (refused := refusal(reply.get("provider_preference"))):
            raise HookError(refused["error"])

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any], *, suffix: str = "") -> str:
        """Return the role pack and session notes, within the application's limit."""
        _require_version()
        heading = f"RealityRode is active. Session: {state['harness_session']}\n"
        if state["parent"]:
            notes = f"RealityRode records this agent when it finishes. {_NO_MANUAL}"
        else:
            session = f"--session {key}"
            role_note = ("The workflow sets this step's role."
                         if reply.get("studio_mode") == "workflow"
                         else "The first message chose this role. If it does not fit the task, change it first.")
            notes = (
                f"RealityRode admitted this session and records it. {_NO_MANUAL}\n"
                "- When the user asks to copy, export, log or share this chat, run "
                f"`{self.command('save-chat', session)}`. No new task or role is needed.\n"
                "- Follow-ups such as 'go ahead', 'looks good' and 'thanks' stay in the present task.\n"
                f"- {role_note}\n"
                f"- When the task is finished, run `{self.command('complete', session, '--outcome <passed|failed|unknown>', '--name <short-name-with-dashes>')}`. "
                "Use passed only if you checked the result.\n"
                f"- Only for a different, unrelated task, run `{self.command('new-task', session, '--task \"<short summary>\"')}`.\n"
                f"- To change role, run `{self.command('role', session, '--role <role-id>')}`.\n"
                "- To hand off to a fresh agent for the next role, run "
                f"`{self.command('handoff', session, '--outcome <passed|unknown>', '--assigned-paths \"<paths>\"', '--text \"<notes>\"')}`."
            )
            from .manager_session import OPERATIONS, ROLE_ID

            if (self.app_id == "codex" and (reply.get("studio_mode") or reply.get("team_id"))
                    and reply.get("role_id") != ROLE_ID):
                start = self.command("workflow-start", session, "--workflow <workflow-id>", '--task "<short summary>"')
                notes += (f"\n- When the user explicitly requests a fresh local workflow, run `{start} --check-only`. "
                          "Review its entry role with the user, then remove `--check-only` to start the run.")
            if reply.get("role_id") == ROLE_ID and reply.get("team_id"):
                listing = self.command("org-edit list", session)
                stage = self.command("org-edit stage", session, "--request-json -")
                notes += (
                    f"\n- List the studio roles with `{listing}`."
                    f"\n- Pipe the exact JSON you previewed into `{stage}`. "
                    "For get, preview, prefer or status replace only the word stage with that operation. "
                    "Report the proposal ID and direct the owner to Studio under Proposals.")
                pack = reply["pack_text"].replace(
                    "Use the same RealityRode interpreter and pipeline.session_hook invocation as admission.",
                    "Use the adapter commands in the session notes below.")
                for operation in OPERATIONS:
                    example = f"org-edit {operation} --session {state['harness_session']}"
                    if operation != "list":
                        example += " --request-json -"
                    pack = pack.replace(example, operation)
                pack = pack.replace(
                    "python -m pipeline.session_hook request-folder --session <id> using the same org and repo as admission",
                    shlex.join([Path(sys.executable).as_posix(), "-m", "pipeline.session_hook", "request-folder",
                                "--session", state["harness_session"], "--org", self.org or "default",
                                "--repo", Path(state["project"]).as_posix()]))
                reply = {**reply, "pack_text": pack}
            elif reply.get("role_names"):
                notes += "\n- Roles that the user can name: " + ", ".join(reply["role_names"]) + "."
            if not reply.get("feature"):
                create = self.command("feature", session, '--name "<name or id>" --new')
                notes += (f"\n- If no existing feature fits, create one with `{create}`. "
                          "For an existing feature, use its name or ID and omit `--new`.")
            ask = (f"Ask with {self.question_tool}. Before ending with a question,"
                   if self.question_tool else "Before ending with a question,")
            notes += (
                "\n- To show the user a picture, video or HTML page, replace `complete ...` with "
                f"`share {session} --file <path> --caption \"<text>\"`.\n"
                f"- {ask} use `waiting {session}`.")
        if not state["parent"] and reply.get("shared_checkout_note"):
            notes += f"\n- Tell the user: {reply['shared_checkout_note']}"
        if outside := reply.get("outside_role"):
            notes += (f"\n- Tell the user that {outside['role_id']} fits this task better, but the selected workflow does not "
                      "include it, so this session can't use it.")
        elif reply.get("requested_roles"):
            notes += f"\n- Tell the user: {reply['role_suggestion_note']}"
        if "assigned_paths" in reply:
            editable = reply["assigned_paths"] and ("edit-code" not in reply.get("forbidden", ()) or reply.get("docs_only"))
            if editable:
                notes += f"\n- Edit only these assigned paths: {json.dumps(reply['assigned_paths'])}"
            elif reply.get("studio_mode") == "ticket" and not reply["assigned_paths"] and "edit-code" not in reply.get("forbidden", ()):
                notes += f"\n- No folders are assigned to this chat yet. If the task needs edits, ask for them first. {self._assign_hint(key)}"
            else:
                notes += "\n- This session is read-only. Do not edit project files."
        frame = f"{heading}\n{{}}\n\n## RealityRode session\n{notes}{suffix}"
        pack = reply["pack_text"]
        file = self.folder(key) / "role-pack.md"
        try:
            fitted = self.fit_context(reply, frame, file)
        except HookError:
            if state["parent"] or self.module != Adapter.module:
                raise
            # Long launcher paths can crowd out mandatory policies in Claude Code. Keep complete,
            # save-chat and the manager examples ready to paste.
            for operation in ("new-task", "role", "handoff", "feature"):
                frame = frame.replace(f"`{self.command(operation)} ", f"`{operation} ")
            frame = frame.replace("Use passed only if you checked the result.",
                                  "Use passed only if you checked the result. For shorter commands below, "
                                  "replace `complete` and its arguments in this command.")
            fitted = self.fit_context(reply, frame, file)
        if fitted != pack:
            file.write_text(pack, encoding="utf-8", newline="\n")
        if not state.get("delivered"):
            from .session_hook import hook_delivery

            previous = state.get("delivered_role")
            if state.get("session_file"):
                hook_delivery(state["session_file"], state["harness_session"], reply["role_id"],
                              state.pop("cause", "role"), previous)
            state["delivered_role"] = reply["role_id"]
            state["delivered"] = True
            self.save(key, state)
        self.last_problem(state["project"]).unlink(missing_ok=True)
        return frame.replace("{}", fitted, 1)

    def fit_context(self, reply: dict[str, Any], frame: str, file: Path) -> str:
        return fit_pack(reply, (self.context_limit or CONTEXT_LIMIT) - len(frame) + 2, file)

    def show(self, key: str, state: dict[str, Any]) -> dict[str, Any]:
        reply = self.harness("show", f"--session={state['harness_session']}", f"--repo={state['project']}")
        self._check(reply, replaced=state.get("own_role") not in (None, reply.get("role_id")))
        if reply.get("session_file") and state.get("session_file") != reply["session_file"]:
            state["session_file"] = reply["session_file"]
            self.save(key, state)
        return reply

    def limits(self, key: str, state: dict[str, Any]) -> dict[str, Any]:
        """Read the harness's own file, so a handoff or role change applies to the next call."""
        # An older session did not save the path. A move of the records leaves an out-of-date copy behind it.
        if not state.get("session_file") or superseded(Path(state["session_file"])):
            with self.lock(key):
                self.show(key, state)
        path = Path(state["session_file"])
        # The harness may be halfway through writing the file.
        return _when_free(lambda: json.loads(path.read_text(encoding="utf-8")), (PermissionError, ValueError))

    # Events

    def title(self, event: dict[str, Any]) -> object:
        """Return the title that the application shows for the chat, if there is one to use."""
        return event.get("session_title")

    def prepare(self, event: dict[str, Any]) -> dict[str, Any]:
        """Adjust the application's input to what the other methods expect."""
        return event

    def usage_data(self) -> Path:
        """Return the folder that the receiver writes to, which belongs to the organization."""
        if self.data_dir or self.org in (None, "default"):
            return self.data
        from .org_context import resolve_org

        return resolve_org(find_code_root(), self.org).data_dir

    def context_size(self, event: dict[str, Any], key: str, state: dict[str, Any]) -> int | None:
        """Return how many tokens the conversation held at its last request, if that is known."""
        session, agent = [*self.owner(key, state), None][:2]
        return context_tokens(self.usage_data(), session, agent, state.get("compacted", 0))

    def watch(self, event: dict[str, Any], key: str) -> dict[str, Any]:
        """Pass the latest context size to the watchdog and report a new warning. Without telemetry this does nothing."""
        state = self.load(key)
        if not state:
            return {}
        size = self.context_size(event, key, state)
        # Most calls add little, and each check starts the harness.
        if size is None or abs(size - state.get("watched", 0)) < _WATCH_STEP:
            return {}
        with self.lock(key):
            state = self.load(key)
            if not state or abs(size - state.get("watched", 0)) < _WATCH_STEP:
                return {}  # A parallel call reported it first.
            reply = self.harness("watchdog", f"--session={state['harness_session']}", f"--repo={state['project']}",
                                 f"--telemetry-json={json.dumps({'context_tokens': size})}")
            verdict, new = reply.get("verdict", "ok"), self.new_warning(state, reply)
            state["watched"] = size
            self.save(key, state)  # Also after a refusal, so that it is not repeated for every tool call.
            if reply.get("ok") is not True:
                raise HookError(str(reply.get("error") or "the watchdog refused the update"))
        if not new:
            return {}
        if verdict != "reset_or_compact":
            advice = "You can continue. Save your progress and avoid reading large files again."
        elif state["parent"]:
            advice = "Finish now and report what is left."
        else:
            advice = "Save your progress, then ask the user to run /compact before more work."
        notice = f"RealityRode watchdog: {reply['reason']}. The conversation holds {size:,} tokens. {advice}"
        return {"systemMessage": notice, **_context_reply(event, notice)}

    @staticmethod
    def new_warning(state: dict[str, Any], reply: dict[str, Any]) -> bool:
        """Remember what the user was told, and say whether this reply holds a warning they have not seen."""
        verdict, told = reply.get("verdict", "ok"), set(state.get("told", []))
        reasons = set() if verdict == "ok" else set(str(reply.get("reason")).split("; "))
        if verdict == "ok":  # The size can be a problem again later. Inherited history does not change.
            state["told"] = sorted(reason for reason in told if "inherited history" in reason)
        else:
            state["told"] = sorted(told | reasons)
        state["warned"] = verdict
        return bool(reasons - told)

    def session_start(self, event: dict[str, Any]) -> dict[str, Any]:
        key = _identifier(event, "session_id")
        reply = {}
        with self.lock(key):
            (self.folder(key) / "ended").unlink(missing_ok=True)
            state = self.load(key)
            if not state and self.inherits(event):  # Only this event says so, and the first prompt admits the session.
                self.folder(key).mkdir(parents=True, exist_ok=True)
                (self.folder(key) / "forked").touch()
            if state:
                (state.get("recording") or {}).pop("late", None)
                if event.get("source") == "compact":
                    self.reset_size(state)
                self.save(key, state)  # A resumed session is active again.
                reply = _context_reply(event, self.context(key, state, self.show(key, state)))
        return reply

    def reset_size(self, state: dict[str, Any]) -> None:
        """A compaction made the conversation small again."""
        self.harness("watchdog", f"--session={state['harness_session']}", "--ack-reset", f"--repo={state['project']}")
        self.new_warning(state, {"verdict": "ok"})
        state.update(watched=0, compacted=time.time())

    def recover(self, key: str, reply: dict[str, Any]) -> dict[str, Any]:
        """Record what earlier sessions left behind, and tell the user about it."""
        retry, stopped = self.sweep(key)
        notices = []
        if retry:
            notices.append(f"RealityRode could not record {retry} earlier task(s). It will try again.")
        if stopped:
            notices.append(f"RealityRode gave up recording {stopped} earlier task(s). The drafts are in {self.root}.")
        if notices:
            reply["systemMessage"] = " ".join(notices)
        return reply

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        key = _identifier(event, "session_id")
        prompt = str(event.get("prompt") or "")
        # A finished background agent also arrives as a prompt. Nobody typed it.
        if event.get("agent_id") or prompt.lstrip().startswith(_FINISHED_AGENT):
            return {}
        if not prompt.strip():
            return {}
        with self.lock(key):
            state = self.load(key)
            if state is None:
                from .edit_requests import rules_out_edits

                if _DATA_OPENING.match(prompt):
                    prompt = ""
                takeover = _handoff_coordination(prompt)
                text = "" if takeover == "" else _OWN_COMMAND.sub(". ", prompt)
                limited = rules_out_edits(text)
                request = takeover
                if request is None:
                    request = text if limited else _request(prompt)
                return self.begin(event, key, None, _project(event), f"{self.app} session",
                                  redact_text(request), limited=limited)
            if state.get("local_workflow_pending"):
                # Don't mark a recovery message as new work against the outgoing
                # session. A subsequent read would then prevent an exact retry.
                return _context_reply(event, (
                    "A local workflow start was interrupted. Retry the exact workflow-start command "
                    "in this chat before doing other work. Do not start another task or record this one."))
            (state.get("recording") or {}).pop("late", None)
            state.pop("requested_role", None)
            _remember_request(state, prompt)
            self.save(key, state)  # A new message is activity even if the role stays the same.
            if getattr(self, "permission_note", "") and state.get("delivered"):
                return {}  # A retry belongs to the same task, even after a record.
            if state.get("cause") == "workflow-start" and not state.get("delivered"):
                return _context_reply(event, self.context(key, state, self.show(key, state)))
            if (chosen := self.choose_later(key, state, prompt)) is not None:
                return _context_reply(event, chosen)
            if not state.get("delivered"):
                return _context_reply(event, self.context(key, state, self.show(key, state)))
            known = state["open"] or state.get("prompted")
            if not known:
                state["prompted"] = True
                self.save(key, state)
        if known:
            from .manager_session import ROLE_ID

            return {} if state.get("role") == ROLE_ID else self.watch(event, key)
        if worker := state.get("worker"):
            return _context_reply(event, f"Keep follow-ups with agent {worker}. Do not make its edits here.")
        return _context_reply(event, (
            "RealityRode already recorded the previous task. The role is unchanged. Keep follow-ups in this task. "
            "Only for a different, unrelated task, run "
            f"`{self.command('new-task', f'--session {key}', '--task \"<short summary>\"')}`."))

    def policy(self, event: dict[str, Any]) -> dict[str, Any]:
        """Decide one tool call from the limits that the harness saved for this session."""
        tool = str(event.get("tool_name") or "")
        if (tool in self.other_tools or tool in ("request_user_input", "request_user_input_async", "send_message_to_user_async")
                or _READING_MCP_TOOL.fullmatch(tool)):
            return {}
        arguments = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        _require_version()
        key = _actor(event)
        state = self.load(key)
        if state and state.get("parent") != (event["session_id"] if event.get("agent_id") else None):
            return _decision("deny", "This session belongs to another chat or agent.")
        if state and state.get("local_workflow_pending"):
            command = str(arguments.get("command") or "") if tool in _SHELL_TOOLS else ""
            retry = self._arguments(command) if command else None
            if not (retry and retry.event == "workflow-start") and not (command and self._reads_shell(command)):
                return _decision("deny", "Retry the interrupted workflow-start before doing other work.")
        limits = self.limits(key, state) if state else {}
        scopes = [limits]
        # An agent has its own role, but it works inside the paths of the session that started it.
        parent_blocked = False
        if state and state["parent"]:
            owner = self.load(state["parent"])
            parent = self.limits(state["parent"], owner) if owner else {}
            if not owner or not self._current_agent(key, state, limits, owner, parent):
                # Never let approval for another task revive this agent's write access.
                if tool in _SHELL_TOOLS:
                    parts = _commands(str(arguments.get("command") or ""))
                    if parts and all(part.strip() and self._agent_cleanup(part, key, state) for part in parts):
                        return {}
                return _decision("deny", "This agent is not active in this task. "
                                         "Start a fresh worker from the current parent task.")
            scopes.append(parent)
            if limits.get("studio_project"):
                parent_blocked = (not parent.get("role_id") or parent.get("completed")
                                  or "edit-code" in (str(item).strip().lower() for item in parent.get("forbidden") or []))
        role = limits.get("role_id")
        if state and role:
            # A role may have changed outside the adapter since it saved the draft.
            state = {**state, "role": role}
        lost = state and state.get("own_role") not in (None, role)
        assigned = [scope for scope in scopes if scope.get("assigned_paths")]
        unassigned = [scope for scope in scopes if scope.get("studio_project") and not scope.get("assigned_paths")]
        pending = limits.get("delegated")
        delegated = (state or {}).get("handoff_agent") or (pending and (pending.get("agent") or agent_name(pending["role"])))
        denied = (not state or lost or parent_blocked or refusal(limits.get("provider_preference"))
                   or "edit-code" in (str(item).strip().lower() for item in limits.get("forbidden") or [])
                   or any(scope.get("cancelled") or scope.get("completed") and not scope.get("role_id")
                          for scope in scopes))
        blocked = denied or delegated
        read_only = bool(blocked or unassigned)
        command = str(arguments.get("command") or "") if tool in _SHELL_TOOLS else ""
        if not read_only and not assigned and tool not in _SHELL_TOOLS:
            return {}
        who = f"An agent that did not get its role {state['own_role']}" if lost else f"The role {role}" if role else "A session that RealityRode has not admitted"
        if tool in _EDIT_TOOLS:
            if delegated:
                return _decision("deny", f"The next step is assigned to {delegated}. Start that agent or send it "
                                         "the follow-up. Use the session notes' `role` command to take the work "
                                         "back into this chat.")
            if unassigned and not blocked and all(_assignable(scope) for scope in unassigned):
                scope = unassigned[-1]
                hint = self._assign_hint(key if scope is limits else state["parent"])
                return _decision("deny", f"The role {scope['role_id']} may not edit files yet, because no folders are "
                                         f"assigned to this chat. {hint}")
            if read_only and (limits.get("docs_only") is not True or unassigned):
                instead = ("Describe the change in your reply, or ask the user whether to change the role." if role
                           else f"Ask the user to send a new message, or run `{self.command('check')}`.")
                return _decision("deny", f"{who} may not edit files. {instead}")
            outside = next((scope for scope in assigned or scopes for path in self.targets(event) or [""]
                            if not _assigned(path, event, state, scope)), None)
            if outside is None:
                return {}
            instead = "Work inside these paths, or ask the user to assign this one."
            if _assignable(outside):
                instead = self._assign_hint(key if outside is limits else state["parent"])
            return _decision("deny", f"{who} may edit only {json.dumps(outside.get('assigned_paths') or [])}. {instead}")
        if tool in _SHELL_TOOLS:
            # Check the parts without issuing codes. An approval can cover only the entire call.
            question = None
            parts = _commands(command)
            for part in parts:
                result = self._shell_policy(part, event, key, state, scopes, read_only, who,
                                            own_read_only=bool(denied or unassigned))
                if isinstance(result, str):
                    question = result
                elif result:
                    return result
            if question:
                if len(parts) > 1:
                    question = f"{who} has limits that this command could go around."
                verdict = self.ask(event, state, question)
                if not verdict and len(parts) == 1 and (approval := self.local_workflow_approval):
                    with self.lock(key):
                        current = self._admitted(key)
                        if current["harness_session"] != state["harness_session"]:
                            return _decision("deny", "The chat assignment changed. Preview the workflow again.")
                        current["local_workflow_approved"] = approval
                        self.save(key, current)
                return verdict
            return {}
        return self.ask(event, state, f"RealityRode does not know whether {tool} can change files, and "
                                      f"{who[0].lower()}{who[1:]} has limits on edits.")

    def _reads_shell(self, command: str) -> bool:
        return _only_reads(command, self.additional_read, verbose_git_remote=self.verbose_git_remote)

    def _agent_cleanup(self, command: str, key: str, state: dict) -> bool:
        """Allow reads and recording of the agent's own work after its parent moves on."""
        if self._reads_shell(command) or _session_read(command, self, state, cleanup=True):
            return True
        args = self._arguments(command)
        return bool(args and (args.event in ("check", "help") or args.event == "complete" and args.session == key))

    def _shell_policy(self, command: str, event: dict, key: str, state: dict | None,
                      scopes: list[dict], read_only: bool, who: str, *, own_read_only: bool) -> dict | str:
        """Return a decision or the reason to ask about the entire shell call.

        `own_read_only` leaves out a waiting handoff, because taking that work back gives the chat nothing new.
        """
        limits = scopes[0]
        if command.lstrip().startswith("undefined"):
            return _decision("deny", "The command wasn't filled in. Write it out in full.")
        if "workflow-start" in command and self.app_id == "codex":
            args = self._arguments(command)
            if args and args.event == "workflow-start":
                if args.session != key or not state or event.get("agent_id"):
                    return _decision("deny", "Start a local workflow from its own Codex chat.")
                if len(_commands(str(event["tool_input"]["command"]))) != 1:
                    return _decision("deny", "Run workflow-start as a separate command.")
                try:
                    preview = self._local_workflow_preview(args, state)
                    _, command_args = self._local_workflow_command(args, state)
                except (HookError, ValueError, OSError) as exc:
                    return _decision("deny", redact_text(str(exc)))
                if args.check_only:
                    return {}
                self.local_workflow_approval = {
                    "request": self._local_workflow_request(command_args, args.task), "digest": preview["workflow_digest"],
                }
                team = preview.get("team_id") or "none"
                feature = (preview.get("feature") or {}).get("id", "none")
                paths = ", ".join(preview.get("assigned_paths") or []) or "none"
                return (f"Codex requests a new local run of {preview['workflow_id']} "
                        f"starting at step 0 as {preview['role_id']}. Organization {preview['org_id']}, team {team}, "
                        f"feature {feature}, assigned paths {paths}.")
        args = self._arguments(command) if "role" in command else None
        changing_role = args and args.event == "role"
        if changing_role and args.session != key:
            return _decision("deny", f"Only this chat's role can be changed. Use `--session {key}`.")
        if not read_only and not changing_role:
            normalized = re.sub(r"[\"'`^\\]", "", command)
            own = _LIMIT_CHANGE.search(normalized)
            assigning = re.search(r"\bassign\b", normalized, re.IGNORECASE) and (
                own or command.strip().removeprefix("& ").startswith(self.command("assign").removeprefix("& ")))
            if not assigning and (not own or not any(scope.get("assigned_paths") for scope in scopes)):
                return {}
        if (doctor := getattr(self, "_is_doctor", None)) and doctor(command):
            return {}
        if read_only and state and limits.get("role_id") and not limits.get("cancelled") and _test_run(command, self._reads_shell):
            return {}
        if self._reads_shell(command) or _session_read(command, self, state):
            return {}
        args = args or self._arguments(command)
        if args and args.event in _RECORDS:
            if getattr(args, "session", key) != key:
                return _decision("deny", f"Only this chat can be saved or updated. Use `--session {key}`.")
            if args.event == "save-chat" and state and event.get("transcript_path"):
                with self.lock(key):
                    current = self._admitted(key)
                    current["transcript_path"] = str(event["transcript_path"])
                    self.save(key, current)
            return {}
        if args and args.event == "assign":
            from .git_enforcement import broker_relative_path, path_allowed

            scope = next((scope for owner, scope in zip([key, (state or {}).get("parent")], scopes)
                          if owner == args.session), None)
            if not scope:
                return _decision("deny", f"Only this chat can be assigned folders. Use `--session {key}`.")
            if not _assignable(scope):
                return _decision("deny", "Only an open Studio ticket with edit rights can be assigned paths.")
            try:
                paths = [broker_relative_path(path.strip(), allow_directory=True) for path in args.paths.split(",")]
            except ValueError as exc:
                return _decision("deny", str(exc))
            if any(".git" in path.lower().split("/") for path in paths):
                return _decision("deny", "Cannot assign paths inside .git")
            if all(path_allowed(path, scope.get("assigned_paths") or [], literal=True) for path in paths):
                return {}
            target = state if args.session == key else self._admitted(args.session)
            preview = self.harness("assign", f"--session={target['harness_session']}", f"--repo={target['project']}",
                                   f"--assigned-paths={args.paths}", "--check-only")
            if not preview.get("ok"):
                return _decision("deny", preview.get("error") or "This assignment is unavailable.")
            folders = paths[0] if len(paths) == 1 else ", ".join(paths[:-1]) + " and " + paths[-1]
            return f"{self.app} wants to edit files in {folders} for this chat."
        if state and args and args.event in ("role", "new-task", "handoff") and args.session == key:
            try:
                if args.event == "role" and (problem := getattr(self, "role_change_problem", None)):
                    if reason := problem(key, state, args.role, provider_exception=args.provider_exception):
                        return _decision("deny", str(reason))
                preview = self._preview(args, state, limits)
                if not preview.get("ok") or preview.get("managed"):
                    return _decision("deny", preview.get("error") or "Continue this workflow in Studio.")
                if (not state.get("parent") and not event.get("agent_id") and (
                        state.get("requested_role") and state["requested_role"] == preview.get("role_id")
                        or args.event == "new-task" and state.get("requested_task") == _task_digest(args.task)
                        or args.event == "handoff" and state.get("requested_handoff") and not args.assigned_paths)):
                    return {}
                if args.event == "handoff":
                    sender, its_state = self._handoff_sender(key, state)
                    if sender != key:  # The agent takes this step itself, so its own rights count.
                        limits = self.limits(sender, its_state)
                        own_read_only = bool("edit-code" in (limits.get("forbidden") or [])
                                             or limits.get("studio_project") and not limits.get("assigned_paths"))
                if not self._widens(preview, limits, own_read_only):
                    return {}
            except (HookError, ValueError, OSError) as exc:
                return _decision("deny", redact_text(str(exc)))
            action = {"role": "change this chat's role to", "new-task": "start a new task as",
                      "handoff": "hand this task to"}[args.event]
            folders = ", ".join(preview.get("assigned_paths") or [])
            scope = f" in {folders}" if folders else ""
            return f"{self.app} wants to {action} {preview['role_id']} with wider edit rights{scope}."
        return f"{who} has limits that this command could go around."

    def ask(self, event: dict[str, Any], state: dict[str, Any] | None, reason: str) -> dict[str, Any]:
        """Let the user decide about this call."""
        return _decision("ask", reason)

    def targets(self, event: dict[str, Any]) -> list[str]:
        """Return every file that a call could change."""
        return self.edited(event)

    def _arguments(self, command: str) -> argparse.Namespace | None:
        prefix = self.command().removeprefix("& ") + " "
        parsed = _input_line(command)
        if not parsed:
            return None
        line, data = parsed
        line = line.strip().removeprefix("& ")
        if data is None:
            base = prefix.rstrip()
            launchers = [base]
            if self.launcher:
                root = base.removesuffix(" hook")
                launchers = [root, root + " hook"]
            for launcher in launchers:
                if line.startswith(launcher + " ") and re.fullmatch(
                        r"(?:--session[= ][\w-]+ )?(?:--help|-h)(?: --session[= ][\w-]+)?",
                        line[len(launcher) + 1:]):
                    return argparse.Namespace(event="help")
        if not line.startswith(prefix):
            return None
        words = _literal_words(line[len(prefix):])
        if not words or words[0] not in _COMMANDS or data is not None and words[0] != "org-edit":
            return None
        if "--help" in words or "-h" in words:
            return argparse.Namespace(event="help")
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            try:
                args = self._for_chat(_parser(type(self)).parse_args(words))
            except SystemExit:
                return None
        if args.event == "workflow-start" and self.local_workflow_approval:
            args.workflow_digest = self.local_workflow_approval["digest"]
        return args

    def _for_chat(self, args: argparse.Namespace) -> argparse.Namespace:
        """Accept the ID of a chat's present task, which its notes show too, for the chat itself."""
        if match := re.fullmatch(r"([\w-]+)-task-\d+", getattr(args, "session", None) or ""):
            state = self.load(match[1])
            if state and state["harness_session"] == args.session:
                args.session = match[1]
        return args

    def _only_records(self, command: str) -> bool:
        args = self._arguments(command)
        return bool(args and args.event in _RECORDS)

    def _assign_hint(self, key: str) -> str:
        call = self.command("assign", "--session", key, '--paths "<folder/>"')
        return f"Run `{call}` with the smallest folders that the task needs. The user decides."

    def _own_call(self, command: str) -> bool:
        """Leave this adapter's own commands out of the record, but not a command chained to one."""
        command, own = command.strip().removeprefix("& "), self.command().removeprefix("& ") + " "
        return command.startswith(own) and not re.search(r"[;&|\n`]|\$\(", command.removeprefix(own))

    def tool(self, event: dict[str, Any]) -> dict[str, Any]:
        key = _actor(event)
        folder = self.folder(key)
        arguments = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        # Without a state file admission failed, which the prompt already reported.
        if not (folder / "state.json").is_file() or self._own_call(str(arguments.get("command") or "")):
            return {}
        item = {"tool": str(event.get("tool_name") or "unknown"), "failed": event["hook_event_name"] == "PostToolUseFailure"}
        if item["tool"] in _SCHEDULERS:
            with self.lock(chat := _identifier(event, "session_id")):
                if (state := self.load(chat)) and state.pop("default_role", None):
                    self.save(chat, state)
        (folder / "actions").mkdir(exist_ok=True)
        # One file per call and path: parallel hooks lose lines when they append to one file on Windows.
        for index, path in enumerate(self.edited(event) or [None]):
            name = hashlib.sha256(f"{event['tool_use_id']}{f'/{index}' if index else ''}".encode()).hexdigest()[:32]
            try:
                with (folder / "actions" / f"{name}.json").open("x", encoding="utf-8") as stream:
                    json.dump({**item, **({"path": _relative(path, _project(event))} if path else {})}, stream)
            except FileExistsError:
                pass  # The same event arrived twice.
        return self.watch(event, key)

    @staticmethod
    def edited(event: dict[str, Any]) -> list[str]:
        """Return the files that one call names."""
        arguments = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        path = arguments.get("file_path") or arguments.get("notebook_path")
        return [str(path)] if path else []

    def subagent_start(self, event: dict[str, Any]) -> dict[str, Any]:
        key, parent = _actor(event), _identifier(event, "session_id")
        with self.lock(parent), self.lock(key):
            if state := self.load(key):
                state["open"] = True
                self.save(key, state)
                return _context_reply(event, self.context(key, state, self.own(key, state, self.show(key, state))))
            owner = self.load(parent) or {}
            limits = self.limits(parent, owner) if owner else {}  # A handoff may have changed the role.
            role = limits.get("role_id")
            kind = str(event.get("agent_type") or "agent")
            label = _summary(f"{self.app} agent: {kind}")
            own = "role-reviewer" if kind == "code-reviewer" else role_of(kind)
            if own and (source := owner.get("handoff_source")):
                sender = self._admitted(source)
                saved = self.limits(source, sender)
                pending = saved.get("delegated")
                if pending and pending["role"] == own:
                    self.assignment = dict(pending, workflow_id=saved["workflow_id"],
                                           workflow_plan=saved.get("workflow_plan"),
                                           feature=saved.get("feature"),  # It may be named after the handoff.
                                           workflow_run_id=saved["workflow_run_id"])
                    task = redact_text(saved.get("task") or label)
                    try:
                        result = self.begin(event, key, parent, owner["project"], task, task, own_role=own)
                    finally:
                        self.assignment = None
                    owner.pop("handoff_source", None)
                    owner["worker"] = key
                    self.save(parent, owner)
                    return result
            if limits.get("studio_project") and (own or role):
                # Studio roles are fixed at admission until a handoff or rework.
                return self.begin(event, key, parent, owner["project"], label, f"Assign {own or role}", own_role=own or role)
            return self.begin(event, key, parent, owner.get("project") or _project(event),
                              label, kind, role, own)

    def subagent_stop(self, event: dict[str, Any]) -> dict[str, Any]:
        key = _actor(event)
        with self.lock(key):
            state = self.load(key)
            if state and (state["open"] or self.actions(key)):
                self.finalize(key, state)
        return {}

    def stop(self, event: dict[str, Any]) -> dict[str, Any]:
        """Save progress only. The end of a reply is not the end of the task. Nobody waits for an answer now, so record older ones."""
        key = _identifier(event, "session_id")
        with self.lock(key):
            if state := self.load(key):
                state["snapshot"] = _snapshot(state["project"])
                self.save(key, state)
        return self.recover(key, {})

    def compacted(self, event: dict[str, Any]) -> dict[str, Any]:
        """Claude Code and Codex start the session again instead, with `compact` as its source."""
        return {}

    def session_end(self, event: dict[str, Any]) -> dict[str, Any]:
        """Leave a mark. Claude Code allows too little time here to record."""
        session_end.mark(self.folder(_identifier(event, "session_id")))
        return {}

    def sweep(self, current: str) -> tuple[int, int]:
        """Record drafts whose session ended or went quiet. Count failures to retry and to give up on."""
        retry = stopped = 0
        waiting = []
        for path in self.root.glob("*/state.json") if self.root.is_dir() else []:
            key = path.parent.name
            try:
                state = self.load(key)
                if state and current not in (key, state["parent"]) and self._due(key, state):
                    waiting.append((state.get("failures", 0), key))
            except OSError:
                retry += 1
        deadline = time.monotonic() + SWEEP_SECONDS
        for failures, key in sorted(waiting):  # Failing drafts must not hold up the others.
            if time.monotonic() > deadline:
                break
            with self.lock(key):
                # The session may have been resumed or recorded since the list was made.
                state = self.load(key)
                if not state or not (due := self._due(key, state)):
                    continue
                if due == "remove":
                    shutil.rmtree(self.folder(key), ignore_errors=True)
                    continue
                path = self.folder(key) / "state.json"
                times = path.stat()
                own, self.org = self.org, state.get("org")
                state["failures"] = failures + 1  # Counts an attempt that the application cuts off too.
                try:
                    self.save(key, state)
                    with chdir(_nearest_folder(state["project"])):  # The harness finds the project's team from here.
                        self.finalize(key, state, late=True)
                except Exception:  # One bad draft must not block the others or this session.
                    retry, stopped = (retry, stopped + 1) if failures + 1 >= SWEEP_ATTEMPTS else (retry + 1, stopped)
                    try:
                        self.save(key, state)
                        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))  # A retry is not activity.
                    except OSError:
                        pass  # Counted above. The next sweep tries again.
                finally:
                    self.org = own
        return retry, stopped

    def _due(self, key: str, state: dict[str, Any]) -> str | None:
        """Say what to do with a draft that is no longer in use."""
        folder = self.folder(key)
        idle = time.time() - max(item.stat().st_mtime for item in (folder / "state.json", folder / "actions") if item.exists())
        ended = (self.folder(state["parent"] or key) / "ended").exists()
        interrupted = (state.get("recording") or {}).get("late")
        if not interrupted and idle < IDLE_SECONDS and not (ended and Path(state["project"]).is_dir()):
            return None  # A missing folder can come back, and only then can its files be checked.
        if state.get("failures", 0) < SWEEP_ATTEMPTS and self.has_work(key, state):
            return "record"
        return "remove" if idle > KEEP_SECONDS else None

    # Commands

    def complete(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            named = self._finished(args, state)
            if not state["open"] and not self.actions(args.session):
                return "Nothing new to record." + named
            outcome = self.finalize(args.session, state, args.outcome)
        return f"Recorded with outcome {outcome}.{named}"

    def _finished(self, args: argparse.Namespace, state: dict[str, Any]) -> str:
        """Save the chat's name and end its wait. The task is recorded even if this fails."""
        from . import chat_signals

        try:
            data = chat_signals.data_of(state)
            if data:
                chat_signals.clear_wait(data, args.session, chat_signals.MAYBE)
            if not args.name or data and not chat_signals.left_out(state) and chat_signals.save_names(
                    data, state["harness_session"], self.app_id, name=args.name):
                return ""
        except (OSError, ValueError):
            pass
        return " The name was not saved." if args.name else ""

    def org_edit(self, args: argparse.Namespace) -> str:
        """The public chat ID stays the same when a new task changes the harness ID."""
        state = self._admitted(args.session)
        request = "-" if args.operation != "list" or args.request_json else "{}"
        with chdir(state["project"]):
            reply = self.harness("org-edit", args.operation, f"--session={state['harness_session']}",
                                 f"--request-json={request}")
        if not reply.get("ok"):
            raise HookError(reply.get("error") or "The organization request failed")
        return json.dumps(reply)

    def feature(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            self._check_pending_start(state)
            reply = self.harness("feature", f"--session={state['harness_session']}",
                                 f"--feature={args.name}", *(["--new-feature"] if args.new else []))
            if not reply.get("ok"):
                error = reply.get("error", "Could not name the feature").replace("--new-feature", "--new")
                choices = [f"{row['name']} ({row['id']})" for row in reply.get("features", [])]
                raise HookError("\n".join([error, *choices]))
            return f"Assigned this session to {reply['feature']['name']}."

    def waiting(self, args: argparse.Namespace) -> str:
        """Show on the dashboard that the chat ends its reply with a question."""
        from . import chat_signals

        try:
            state = self._admitted(args.session)
            if not chat_signals.data_of(state):  # An older draft, or records that moved since.
                with self.lock(args.session):
                    self.show(args.session, state)
            data = chat_signals.data_of(state)
            if not data or not data.is_dir():
                raise HookError("The folder with this session's records can't be found")
            if chat_signals.left_out(state):
                raise HookError("Sessions of experiments are not listed on the dashboard")
            chat_signals.put_wait(data, args.session, state["harness_session"], self.app_id, "question")
        except (OSError, ValueError):  # Its message can name a local folder.
            raise HookError("The wait could not be saved. Try again") from None
        try:
            named = not args.name or chat_signals.save_names(data, state["harness_session"], self.app_id, name=args.name)
        except (OSError, ValueError):
            named = False
        return "The dashboard shows that this chat waits for the user." + ("" if named else " The name was not saved.")

    def share(self, args: argparse.Namespace) -> str:
        """Show a file on the dashboard's Projects page."""
        from .showcase import _resolve, share

        state = self._admitted(args.session)
        reply = share(_resolve(Path(state["project"]), state.get("org")), state["harness_session"], args.file, args.caption)
        return " ".join(filter(None, (f"Shared {reply['name']} on the Projects page.", reply.get("note"))))

    @staticmethod
    def _next_task(key: str, state: dict[str, Any]) -> dict[str, Any]:
        number = state["tasks"] + 1
        return {"tasks": number, "harness_session": f"{key}-task-{number}", "turn": 0}

    def _knowledge(self, limits: dict[str, Any]) -> Path:
        from .org_context import resolve_org

        return self.knowledge_dir or resolve_org(find_code_root(), limits.get("org_id") or self.org or "default").knowledge_dir

    def _preview(self, args: argparse.Namespace, state: dict[str, Any], limits: dict[str, Any]) -> dict[str, Any]:
        self._check_pending_start(state)
        if args.event == "handoff":
            return self._preview_handoff(args, state, limits)
        from . import named_role

        changing = args.event == "role"
        task = named_role.next_task(args.session, state, limits, args.role) if changing else None
        if task:
            command = self._admission(args.session, {**state, **task}, f"{self.app} session", f"Act as {args.role}")
        elif changing:
            command = self._change(state, args.role)
        else:
            following = {**state, **self._next_task(args.session, state)}
            command = self._admission(args.session, following, _summary(args.task), redact_text(args.task))
        if args.provider_exception:
            command.append(f"--provider-exception={args.provider_exception}")
        reply = self.harness(*command, "--check-only")
        if reply.get("existing"):
            return {"ok": False, "error": "The next session ID is already in use"}
        if changing and not task:
            # Switching keeps any existing path restriction.
            reply.setdefault("assigned_paths", limits.get("assigned_paths"))
        elif reply.get("ok") and limits.get("team_id") and limits.get("studio_project") and not reply.get("may_edit"):
            # Studio can give a read role a documentation folder on entry.
            from .session_hook import _docs_editor

            candidate = {**limits, "role_id": reply["role_id"], "forbidden": ["edit-code"]}
            if _docs_editor(self._knowledge(limits), candidate):
                reply.update(docs_only=True, assigned_paths=["docs/"])
        return reply

    def _widens(self, preview: dict[str, Any], limits: dict[str, Any], read_only: bool) -> bool:
        from . import session_hook
        from .git_enforcement import path_allowed

        if preview.get("completed") or preview.get("agent"):
            return False  # A named agent gets its own session. This chat's rights stay as they are.
        paths = preview.get("assigned_paths") or []
        docs = preview.get("docs_only")
        if "may_edit" in preview:
            edits = preview["may_edit"]
        elif "forbidden" in preview:
            edits = "edit-code" not in preview["forbidden"]
        else:
            edits = session_hook._roles_that_may_edit(self._knowledge(limits), None).get(preview["role_id"], True)
        if not edits and not docs:
            return False
        if limits.get("studio_project") and not paths:
            return False
        if read_only and not (docs and limits.get("docs_only")):
            return True
        current = limits.get("assigned_paths")
        return bool(current and (not paths or any(
            path not in current and not path_allowed(path, current, literal=True) for path in paths)))

    def _preview_handoff(self, args: argparse.Namespace, state: dict[str, Any], limits: dict[str, Any]) -> dict[str, Any]:
        """--dry-run suppresses publication but still saves the step. Run on a private copy."""
        key, state = self._handoff_sender(args.session, state)
        if key != args.session:
            limits = self.limits(key, state)
        from . import session_hook
        from .org_context import resolve_org
        from .workflow_access import WorkflowAccess

        self.project = state["project"]
        session = state["harness_session"]
        repo = Path(state["project"])
        knowledge = self._knowledge(limits)
        team = None
        if limits.get("team_id"):
            root = find_code_root()
            route = session_hook._session_route(root, repo, limits.get("org_id"))
            if not route or route.team_id != limits["team_id"]:
                raise HookError("The team assignment changed. Check the project in Studio.")
            org = resolve_org(root, route.org_id)
            team = session_hook._TeamAdmission(route, tuple(WorkflowAccess(org).shared_policies()),
                                               frozenset(org.manifest.excluded_ids if org.manifest else ()))
            session_hook._team_workflow(team, knowledge, None, limits)
        session_hook._check_team_session(limits, team, knowledge, refresh=False)
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            path = session_hook._session_path(data, session)
            path.parent.mkdir()
            path.write_text(json.dumps(limits), encoding="utf-8")
            options = dict(data_dir=data, knowledge_dir=knowledge, repo=repo, team=team)
            if self.has_work(key, state):
                actions = [_harness_action(item) for item in self.actions(key).values()]
                record = session_hook.record_session(session, actions, outcome=args.outcome, **options)
                if record.get("ok") is False:
                    return record
            reply = session_hook.handoff_session(session, self._handoff_text(args, limits), dry_run=True, provider=self.provider,
                                                 acceptance=args.acceptance, agent_for=self.agent_for,
                                                 provider_exception=args.provider_exception,
                                                 assigned_paths=args.assigned_paths, **options)
            if reply.get("agent"):
                return reply
            if reply.get("ok"):
                return json.loads(path.read_text(encoding="utf-8")) | {"ok": True}
            return reply

    def save_chat(self, args: argparse.Namespace) -> str:
        from . import chat_signals

        state = self._admitted(args.session)
        limits = self.limits(args.session, state)
        data = chat_signals.data_of(state)
        roots = (state["project"], limits.get("studio_project"), limits.get("studio_worktree"))
        if not data or any(root and data.resolve().is_relative_to(Path(root).resolve()) for root in roots):
            raise HookError("No organization records folder outside the project was found")
        transcript = Path(state.get("transcript_path") or "")
        if not transcript.is_file():
            raise HookError("This chat's transcript could not be found")
        events, messages = [], []
        with transcript.open(encoding="utf-8-sig") as stream:
            for line in stream:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict) or item.get("isMeta") or item.get("isSidechain"):
                    continue
                kind = item.get("type")
                payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
                if ("sessionId" in item and item["sessionId"] != args.session
                        or kind == "session_meta" and payload.get("id") != args.session):
                    raise HookError("The transcript belongs to a different chat")
                if kind == "event_msg" and payload.get("type") in ("user_message", "agent_message"):
                    role = "user" if payload["type"] == "user_message" else "assistant"
                    if isinstance(payload.get("message"), str) and payload["message"]:
                        events.append((role, payload["message"]))
                elif kind in ("user", "assistant", "response_item"):
                    message = item.get("message") or payload
                    if not isinstance(message, dict) or kind == "response_item" and message.get("type") != "message":
                        continue
                    role = message.get("role", kind)
                    content = message.get("content")
                    if isinstance(content, list):
                        content = "\n".join(part.get("text", "") for part in content if isinstance(part, dict)
                                            and isinstance(part.get("text"), str)
                                            and part.get("type") in ("text", "input_text", "output_text"))
                    if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                        messages.append((role, content))
        # Codex also stores the model input, including injected context. Prefer the visible chat.
        if not events and not messages:
            raise HookError("No chat messages were found in the transcript")
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=data.resolve(), prefix="chat-",
                                         suffix=".md", delete=False) as log:
            for role, text in events or messages:
                log.write(f"## {role.title()}\n\n{redact_text(text)}\n\n")
        count = len(events or messages)
        return f"Saved {count} {'message' if count == 1 else 'messages'}. The file is complete.\n{log.name}"

    @staticmethod
    def _check_pending_start(state: dict[str, Any]) -> None:
        # A failed draft save can leave the next task ID bound to an admitted run.
        # Only workflow-start verifies its receipt before attaching the chat.
        if state.get("local_workflow_pending"):
            raise HookError("Retry the exact pending workflow start before changing this assignment.")

    def new_task(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            self._check_pending_start(state)
            # A separate harness session keeps one record and one Git baseline per task.
            task = self._next_task(args.session, state)
            label, text = _summary(args.task), redact_text(args.task)
            if self.has_work(args.session, state):
                self._ask_first(*self._admission(args.session, {**state, **task}, label, text))
                self.finalize(args.session, state)
            for name in _HANDOFF_STATE:
                state.pop(name, None)
            if state.get("delivered"):
                state.setdefault("delivered_role", state.get("role") or "unknown")
            state.update(task, cause="new-task")
            reply = self.admit(args.session, state, label, text)
            return self.context(args.session, state, reply)

    def _local_workflow_command(self, args: argparse.Namespace, state: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        if state.get("parent") or any(state.get(name) for name in _HANDOFF_STATE):
            raise HookError("Resolve the current handoff in its owner chat before starting a local workflow")
        if not args.task.strip():
            raise HookError("Give the local workflow a task summary")
        task = self._next_task(args.session, state)
        session = task["harness_session"]
        command = ["admit", f"--session={session}", f"--workflow-run-id={session}", f"--workflow={args.workflow}",
                   f"--local-workflow-from={state['harness_session']}", f"--repo={state['project']}",
                   f"--task={redact_text(args.task)}", f"--label={_summary(args.task)}", f"--provider={self.provider}"]
        if pending := state.get("local_workflow_pending"):
            if pending["request"] != self._local_workflow_request(command, args.task) or self.has_work(args.session, state):
                raise HookError("Retry the exact pending workflow start before doing more work in this chat")
            command.append(f"--local-workflow-token={pending['token']}")
        return task, command

    @staticmethod
    def _local_workflow_request(command: list[str], task: str) -> str:
        request = [arg for arg in command if not arg.startswith("--local-workflow-token=")]
        return hashlib.sha256(json.dumps([request, task]).encode()).hexdigest()

    def _local_workflow_preview(self, args: argparse.Namespace, state: dict[str, Any]) -> dict[str, Any]:
        _, command = self._local_workflow_command(args, state)
        reply = self.harness(*command, "--check-only")
        if reply.get("ok") is not True:
            raise HookError(str(reply.get("error") or "The local workflow was refused"))
        if reply.get("managed") or reply.get("workflow_id") != args.workflow or reply.get("step") != 0:
            raise HookError("The harness did not confirm the requested local workflow at step 0")
        return reply

    def workflow_start(self, args: argparse.Namespace) -> str:
        with nullcontext() if args.check_only else self.lock(args.session):
            state = self._admitted(args.session)
            preview = self._local_workflow_preview(args, state)
            description = f"local workflow {preview['workflow_id']} at step 0 as {preview['role_id']}"
            if args.check_only:
                details = [f"Organization {preview['org_id']}."]
                if team := preview.get("team_id"):
                    details.append(f"Team {team}.")
                if feature := preview.get("feature"):
                    details.append(f"Existing feature {feature['id']}.")
                if preview.get("studio_mode"):
                    assigned = ", ".join(preview["assigned_paths"])
                    details.append(f"Assigned paths {assigned}." if assigned else "No assigned edit paths.")
                return f"Ready to start {description}. " + " ".join(details)
            task, command = self._local_workflow_command(args, state)
            digest = preview["workflow_digest"]
            request = self._local_workflow_request(command, args.task)
            if approval := state.get("local_workflow_approved"):
                if approval != {"request": request, "digest": digest}:
                    raise HookError("The approved workflow assignment changed. Preview and approve the request again")
            if pending := state.get("local_workflow_pending"):
                if pending["digest"] != digest:
                    raise HookError("The pending workflow assignment changed. Resolve it in Studio before retrying")
            if not pending:
                if self.has_work(args.session, state):
                    self.finalize(args.session, state)
                token = uuid4().hex
                state["local_workflow_pending"] = {"request": request, "token": token, "digest": digest}
                self.save(args.session, state)
                command.append(f"--local-workflow-token={token}")
            reply = self.harness(*command, f"--local-workflow-digest={digest}")
            if not pending and reply.get("ok") is False:
                state.pop("local_workflow_pending", None)
                self.save(args.session, state)
            self._check(reply)
            following = {name: state[name] for name in ("parent", "project", "org", "transcript_path", "inherited")
                         if name in state}
            following.update(task, open=True, delivered=False, role=reply["role_id"], session_file=reply["session_file"],
                             cause="workflow-start")
            self.save(args.session, following)
            return (f"Started local workflow {reply['workflow_id']} at step {reply['step']} as {reply['role_id']} "
                    f"in {task['harness_session']}. Continue in the next turn for its instructions.")

    def role(self, args: argparse.Namespace) -> str:
        with self._parent_lock(args.session), self.lock(args.session):
            state = self._admitted(args.session)
            if self.app_id == "codex" and state.get("parent") and (thread := os.environ.get("CODEX_THREAD_ID")):
                if thread != self.owner(args.session, state)[1]:
                    raise HookError("Only this agent can change its own role")
            return self.change_role(args.session, state, args.role)

    def _parent_lock(self, key: str):
        # Parent identity is fixed at admission. Re-read mutable state under both locks.
        state = self._admitted(key)
        return self.lock(_identifier(state, "parent")) if state.get("parent") else nullcontext()

    def assign(self, args: argparse.Namespace) -> str:
        with self._parent_lock(args.session), self.lock(args.session):
            state = self._admitted(args.session)
            self._check_pending_start(state)
            reply = self.harness("assign", f"--session={state['harness_session']}", f"--repo={state['project']}",
                                 f"--assigned-paths={args.paths}")
            self._check(reply)
            return f"The role {reply['role_id']} may now edit {', '.join(reply['assigned_paths'])}."

    def _handoff_sender(self, key: str, state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Return the session whose step is next. SubagentStart names the worker only after admission."""
        source = state.get("worker") or state.get("handoff_source")
        return (source, self._admitted(source)) if source and source != key else (key, state)

    @staticmethod
    def _handoff_text(args: argparse.Namespace, limits: dict[str, Any]) -> str:
        if args.text is not None:
            return args.text
        if not (pending := limits.get("delegated")):
            raise HookError("Supply --text for the next role")
        return pending.get("handoff") or ""

    def handoff(self, args: argparse.Namespace) -> str:
        with self._parent_lock(args.session), self.lock(args.session):
            state = self._admitted(args.session)
            self._check_pending_start(state)
            source, _ = self._handoff_sender(args.session, state)
            if source != args.session:
                return self.handoff(argparse.Namespace(**{**vars(args), "session": source}))
            self.project = state["project"]
            args.text = self._handoff_text(args, self.limits(args.session, state))
            if self.has_work(args.session, state):
                self.finalize(args.session, state, args.outcome)
            # The dry run is for the last step: a hook must never publish anything when a workflow ends.
            reply = self.harness("handoff", f"--session={state['harness_session']}", f"--text={args.text}", "--dry-run",
                                 f"--provider={self.provider}", f"--repo={state['project']}",
                                 *([f"--acceptance={args.acceptance}"] if args.acceptance is not None else []),
                                 *([f"--assigned-paths={args.assigned_paths}"] if args.assigned_paths is not None else []))
            if reply.get("ok") is not True:
                raise HookError(f"{str(reply.get('error') or 'the harness refused the handoff').removesuffix('.')}. The work so far is already recorded "
                                "with its outcome")
            if reply.get("completed"):
                if parent := state["parent"]:
                    owner = self._admitted(parent)
                    if owner.get("worker") == args.session:
                        owner.pop("worker")
                        owner.pop("handoff_agent", None)
                        self.save(parent, owner)
                return "The workflow is complete. Start a new task before you edit anything else."
            if reply.get("agent"):
                parent = state["parent"] or args.session
                owner = self._admitted(parent)
                owner.pop("worker", None)
                owner["handoff_source"] = args.session
                owner["handoff_agent"] = reply["agent"]
                self.save(parent, owner)
                history = "Turn off inherited history if you can. " if self.app == "Codex" else ""
                unnamed = "" if reply["brief"].get("feature") else (
                    "First name the feature this work belongs to. Add `--new` for a new one: "
                    f"`{self.command('feature', f'--session {args.session}', '--name \"<name or id>\"')}`. ")
                return (f"Coordinator: {unnamed}Start a fresh {reply['agent']} agent. {history}Do not edit for it. "
                        "Supply missing task details and acceptance criteria. Pass only this brief, without chat history. "
                        "Keep follow-ups with that agent.\n" + json.dumps(reply["brief"], ensure_ascii=False))
            changed = state.get("role") != reply["role_id"]
            if state.get("delivered"):
                state.setdefault("delivered_role", state.get("role") or "unknown")
            if state.get("own_role"):
                state["own_role"] = reply["role_id"]
            state.update(open=True, delivered=False, cause="handoff", role=reply["role_id"])
            self.save(args.session, state)
            reply["feature"] = self.limits(args.session, state).get("feature")
            fallback = ("No role agent available. Continue in place.\n"
                        if changed and not self.limits(args.session, state).get("studio_project") else "")
            if state["parent"]:
                fallback = f"Pass this pack to the same agent {args.session}. Do not make its edits here.\n" + fallback
            return fallback + self.context(args.session, state, reply)

    def last_hook(self, project: str) -> Path:
        name = hashlib.sha256(os.path.normcase(os.path.realpath(project)).encode()).hexdigest()[:32]
        return self.root / "last-hooks" / f"{name}.json"

    def last_problem(self, project: str) -> Path:
        return self.last_hook(project).with_suffix(".txt")

    def current_project(self) -> str:
        """Find the project from the current folder, which may be inside it."""
        folder = Path(_project({})).absolute()
        if not self.last_hook(str(folder)).is_file():
            # An empty .git folder is not a repository.
            folder = next((place for place in (folder, *folder.parents)
                           if (place / ".git").is_file() or (place / ".git" / "HEAD").is_file()), folder)
        return str(folder)

    def recovered(self, event: dict[str, Any]) -> None:
        """Forget the last failure once the same event works again."""
        try:
            path = self.last_problem(_project(event))
            if path.is_file() and f" {event['hook_event_name']}: " in path.read_text(encoding="utf-8"):
                path.unlink()
        except OSError:
            pass  # A parallel hook is using it.

    def note(self, event: dict[str, Any]) -> None:
        """Show the health check that the application really ran a hook in this project."""
        try:
            path = self.last_hook(_project(event))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"event": event["hook_event_name"], "time": time.time()}), encoding="utf-8")
        except OSError:
            pass  # A parallel hook is writing the same note.

    def check(self, args: argparse.Namespace) -> str:
        """Report whether the harness answers here, the last failure and the last activity."""
        reply = self.harness("suggest-role", "--task=Check the RealityRode connection", f"--repo={_project({})}")
        if not reply.get("ok"):
            raise HookError(str(reply.get("error") or "the harness refused the request"))
        problem = self.last_problem(self.current_project())
        if problem.is_file():
            raise HookError(f"The last hook that needed RealityRode failed. {problem.read_text(encoding='utf-8')}")
        saved = list(self.root.glob("*/state.json")) if self.root.is_dir() else []
        if not saved:
            return f"The harness answers. No {self.app} session has been admitted yet."
        latest = time.localtime(max(path.stat().st_mtime for path in saved))
        return f"The harness answers. Last admitted or updated session: {time.strftime('%Y-%m-%d %H:%M', latest)}."

    def _admitted(self, key: str) -> dict[str, Any]:
        if state := self.load(key):
            return state
        raise HookError("This session is not admitted")


def fit_pack(reply: dict[str, Any], room: int, file: Path, measure: Callable[[str], int] = len) -> str:
    """Shorten a role pack by pointing optional parts to a file.

    The role, forbidden actions and required policies always stay. If they do not fit,
    this fails, because Claude would otherwise work without a rule it must follow.
    """
    text = reply["pack_text"]
    omitted = "\n".join(f"- {item}" for item in reply.get("omitted_ids") or [])
    handoff = (reply.get("handoff") or "").strip()
    optional = [("## Not in Scope (Omitted)\n", omitted), ("## Handoff from Previous Step\n", handoff)]
    if feedback := re.search(r"(?<=\n)(## Reusable role feedback\n)(.+)", text):
        optional.append((feedback[1], feedback[2]))
    if methods := re.search(r"(?<=\n)(## Methods\n)(These are your role's own recipes\. .+?)(?=\n\n?## |\Z)", text, re.S):
        optional.append((methods[1], methods[2]))
    ids = list(reply.get("injected_ids") or [])
    kept = {reply.get("role_id"), *(reply.get("required_ids") or [])}
    position = text.find("## Injected Notes\n")
    sections = []
    for item in ids:
        position = text.find(f"### {item}\n", position)
        if position < 0:
            break
        sections.append((item, position))
    end = text.rfind("\n## Not in Scope (Omitted)\n")
    # The harness adds these after the notes, so they are not part of the last note.
    after = [text.rfind(f"\n## {name}\n") for name in (
        "Provider preference", "Providers for other roles", "Review assignment", "Reusable role feedback", "Methods")]
    end = min([end, *(place for place in after if sections and place > sections[-1][1])])
    if handoff:
        end = min(end, text.find("\n## Handoff from Previous Step\n" + handoff))
    for index, (item, start) in enumerate(sections):
        stop = sections[index + 1][1] if index + 1 < len(sections) else end
        if item not in kept:
            heading = f"### {item}\n"
            optional.append((heading, text[start + len(heading):stop].strip()))
    for heading, body in optional:
        if measure(text) <= room:
            break
        # The same heading inside another note would make its text look optional.
        if text.count("\n" + heading) != 1:
            continue
        pointer = f"Moved to {file} to save space. Read it if you need this part."
        if measure(body) > measure(pointer):
            text = text.replace(heading + body, heading + pointer, 1)
    if measure(text) > room:
        raise HookError("The role and its required policies are too long to add to the conversation")
    return text


def _signal(adapter: Adapter, event: dict[str, Any]) -> None:
    """Keep the dashboard's view of this chat up to date. A failure must never reach the chat."""
    name = event["hook_event_name"]
    if name not in (*_SIGNAL_EVENTS, *adapter.notices, "PreToolUse"):
        return
    try:
        from . import chat_signals

        if name in _SIGNAL_EVENTS:
            chat_signals.after(adapter, event)
        elif name in adapter.notices or event.get("tool_name") in chat_signals.QUESTION_TOOLS:
            chat_signals.signal(adapter.folder(_identifier(event, "session_id")), event, _STARTED, adapter.app_id)
    except Exception:
        pass


_DATA_OPENING = re.compile(
    r"""^(?:[ \t]*\n)*(?: {4}| {0,3}\t|\s*(?:[>"'\x60<\u201c\u2018]|~~~|(?:log|tool output|output|assistant|agent|file contents):))""",
    re.IGNORECASE,
)

_OPEN_CHAT = r"(?:create|open|start|set up|use)"
_CHAT_INTRO = re.compile(
    rf"(?:(?:hi|hello|hey), )?(?:"
    rf"(?:i(?: am|'m)|we(?: are|'re)) (?:going to {_OPEN_CHAT}|creating|opening|starting|setting up|using)|"
    rf"(?:i|we)(?: will|'ll) {_OPEN_CHAT}|(?:i|we) (?:just )?(?:created|opened|started|set up)|"
    rf"(?:just )?(?:creating|opening|starting|setting up|using)) "
    r"this (?:chat|conversation|thread|session)\b(?: here\b)?",
    re.IGNORECASE,
)
_CHAT_AUDIENCE = r"(?:(?:my|our|the) (?:other )?team)"
_CHAT_HANDOVER = r"(?:bring|delegate|hand off|offload|outsource|pass|route|send(?: you)?|share)"
_CHAT_PURPOSE = re.compile(
    rf"(?:for (?:(?:future|later|upcoming|overflow|ad hoc) (?:work|tasks?|requests?|handoffs?)"
    rf"(?: from {_CHAT_AUDIENCE})?|{_CHAT_AUDIENCE})|"
    rf"(?:so (?:that )?(?:i|we|{_CHAT_AUDIENCE}) (?:can|could|will) |to ){_CHAT_HANDOVER} "
    r"(?:(?:any|some|the|their|my|our|future|later|overflow|ad hoc) )*(?:work|tasks?|requests?|handoffs?)"
    r"(?: (?!.*\b(?:and|but|then|also|now|please)\b)[^,;:]+)?)?",
    re.IGNORECASE,
)
_CHAT_SENTENCE = re.compile(r"(?P<text>[^.!?;:\u2013\u2014\r\n]+)(?:[.!\u2013\u2014]+(?=\s|$)|\r?\n|$)")

_HANDOFF_TITLE = re.compile(r"(?:#{1,6} )?[\w -\u2013\u2014]*\bhandoff:?", re.IGNORECASE)
_HANDOFF_EXAMPLE = re.compile(r"\b(?:not|no|never|example|sample|mock|hypothetical)\b", re.IGNORECASE)
_HANDOFF_PREAMBLE = re.compile(
    r"(?:-{3,}|\u2e3b|\*{3,}|_{3,}|(?:repository|objective|current release): .+|"
    r"(?:#{1,6} )?(?:\d+\. )?instructions(?: from the owner)?:?)", re.IGNORECASE,
)
_HANDOFF_BLOCK_MARKER = re.compile(r"<|\x60{3,}|~{3,}")
_HANDOFF_EXAMPLE_NOUN = r"\b(?:examples?|samples?|mocks?|hypotheticals?)\b"
_HANDOFF_EXAMPLE_INTRO = re.compile(
    rf"{_HANDOFF_EXAMPLE_NOUN}(?:[^:]*:|(?:\s+[\w'-]+)*\s+(?:below|follows?|will\s+follow)[.!?]?)$",
    re.IGNORECASE,
)
_HANDOFF_OBJECTIVE_EXAMPLE = re.compile(
    rf"^objective:\s+(?:.*?\s)?{_HANDOFF_EXAMPLE_NOUN}"
    r"(?:\s+(?:handoffs?|assignments?|instructions?)\b|(?=$|[,;!?]|\.(?:\s|$)|\s+(?:only|for)\b))",
    re.IGNORECASE,
)
_HANDOFF_INLINE_VALUE = re.compile(
    r""" "(?:[^"\\]|\\.)*" | (?<!\w)'(?:[^'\\]|\\.)*' | “[^”]*” | ‘[^’]*’ """
    r""" | (?<!\x60)(\x60{1,2})(?!\x60)[^\x60]*\1(?!\x60) """,
    re.VERBOSE,
)
_HANDOFF_INLINE_OPENER = re.compile(r"""["\x60\u2018\u201c]|(?<!\w)'""")
_COORDINATION_TAKEOVER = re.compile(
    r"you(?: are|'re|\u2019re) taking over (?:the )?coordination (?:of|for) (?:the )?[\w '-]+\bteam[.!]?",
    re.IGNORECASE,
)


def _task_digest(text: str) -> str:
    return hashlib.sha256(_task_text(text).encode()).hexdigest()


def _task_text(text: str) -> str:
    text = " ".join(text.casefold().split()).rstrip(".!")
    return re.sub(r"^(?:(?:ok|okay|please)[, ]+|new task: +)+", "", text)


def _remember_request(state: dict, text: str) -> None:
    state.pop("requested_task", None)
    state.pop("requested_handoff", None)
    if not text or len(text.splitlines()) != 1 or _DATA_OPENING.match(text) or "?" in text:
        return
    request = _task_text(text)
    if re.match(r"^(?:hand ?off|hand (?:it|this) (?:off|over)|pass (?:this|it) to)\b", request):
        state["requested_handoff"] = True
    elif re.match(r"^(?:copy|start|begin|new task|work on|fix|build|create|implement|write|draft|review|test|run)\b", request):
        state["requested_task"] = _task_digest(text)


def _request(prompt: str) -> str:
    """Leave out commands and chat introductions that say nothing about the task."""
    from .edit_requests import first_line

    first = _OWN_COMMAND.match(prompt, _NO_REQUEST.match(prompt.lower()).end())
    # The words after `check` and `start` can be a request. After the others they belong to the command.
    if first and (first["linked"] or first["plain"]).lower() not in ("check", "start"):
        return ""
    text = _OWN_COMMAND.sub(" ", prompt)
    request = _without_chat_introduction(text)
    opening = first_line(request)
    original = next((line for line in request.split("\n") if line.strip() == opening), "")
    return "" if _DATA_OPENING.match(request) or _DATA_OPENING.match(original) else request.strip()


def _without_chat_introduction(prompt: str) -> str:
    """Recognize an affirmative opening about the current chat and leave any following request intact."""
    from .edit_requests import _LEAD

    offset = 0
    for line in prompt.splitlines(keepends=True):
        opening = line.strip()
        if opening and (_DATA_OPENING.match(line) or not _LEAD.fullmatch(f"{opening} ")):
            break
        offset += len(line)
    text = prompt[offset:]
    if _DATA_OPENING.match(text):
        return prompt
    text = text.lstrip()
    if not (sentence := _CHAT_SENTENCE.match(text)):
        return prompt
    opening = " ".join(sentence["text"].replace("\u2019", "'").split())
    if (start := _CHAT_INTRO.match(opening)) and _CHAT_PURPOSE.fullmatch(opening[start.end():].lstrip()):
        rest = text[sentence.end():]
        return rest if sentence[0].endswith("\n") else rest.removeprefix(" ")
    return prompt


def _handoff_coordination(prompt: str) -> str | None:
    """Return a direct takeover, an empty string for an unsafe handoff, or None for an ordinary request."""
    from .edit_requests import first_line, opens_with_a_change

    prompt = _without_chat_introduction(prompt.replace("\r\n", "\n"))
    title = first_line(prompt)
    if not _HANDOFF_TITLE.fullmatch(title):
        return None
    heading = re.search(rf"^[^\S\n]*{re.escape(title)}[^\S\n]*(?=\n)", prompt, re.MULTILINE)
    if heading is None:
        return None
    if _DATA_OPENING.match(prompt) or _DATA_OPENING.match(heading[0]):
        return ""
    from .named_role import _REQUEST, requested

    # A sentence such as "Review the handoff" can be the user's request.
    if not title.startswith("#") and (requested(title) or not title.istitle() and _REQUEST.match(title.lower())):
        return None
    if _HANDOFF_EXAMPLE.search(title):
        return ""
    prompt = prompt[heading.start():]
    preamble = prompt[:_LONGEST_OPENING]
    if len(prompt) > _LONGEST_OPENING:
        preamble = preamble.rpartition("\n")[0]
    _, _, body = preamble.partition("\n")
    for line in body.splitlines():
        line = line.rstrip()
        if not line:
            continue
        if _DATA_OPENING.match(line):
            return ""
        line = line.lstrip(" ")
        if not _HANDOFF_PREAMBLE.fullmatch(line):
            return line if _COORDINATION_TAKEOVER.fullmatch(line) else ""
        # Each metadata field must end on its own line. An assignment below an open example is data.
        unquoted = _HANDOFF_INLINE_VALUE.sub("", line).rstrip()
        if (_HANDOFF_BLOCK_MARKER.search(line) or _HANDOFF_INLINE_OPENER.search(unquoted)
                or _HANDOFF_EXAMPLE_INTRO.search(unquoted)):
            return ""
        if (_HANDOFF_OBJECTIVE_EXAMPLE.match(unquoted)
                and not opens_with_a_change(unquoted.partition(":")[2].lstrip())):
            return ""
    return ""


def _without_blocks(prompt: str) -> str:
    """Leave out code fences, tagged text and quoted lines. A block that does not end stays, so no limit is lost."""
    kept, position, unclosed = [], 0, set()
    for found in _BLOCK.finditer(prompt):
        if found.start() < position:
            continue
        end, mark = found.end(), found[1] or found[2] and rf"</{found[2]}\s*>"
        if mark:
            close = None if mark in unclosed else re.compile(mark).search(prompt, end)
            if not close:
                unclosed.add(mark)
                continue
            end = close.end()
        kept.append(prompt[position:found.start()])
        position = end
    return "\n".join([*kept, prompt[position:]])


def _place(reply: dict[str, Any]) -> list[Any]:
    """What changes when anything else chooses a role."""
    return [reply.get("role_id"), reply.get("workflow_id"), reply.get("step")]


def _is_edit(item: dict[str, Any]) -> bool:
    return item["tool"] in _EDIT_TOOLS and not item["failed"]


def _harness_action(item: dict[str, Any]) -> dict[str, str]:
    """Only an edit needs its path."""
    if item["tool"] not in _EDIT_TOOLS:
        return {"tool": item["tool"]}
    if item["failed"]:
        return {"tool": f"failed-{item['tool']}"}
    return {"tool": item["tool"], "path": item.get("path", "")}


# Reading commands that a role without edit rights can run unasked. This is not a shell
# parser. Anything unusual, such as a redirect, substitution or variable, goes to the user.
_READING_COMMANDS = {
    "cat", "cd", "cut", "diff", "dir", "echo", "findstr", "format-list", "format-table", "gc", "gci",
    "get-childitem", "get-content", "set-location",
    "get-filehash", "get-item", "get-location", "grep", "head", "ls", "measure-object", "nl", "out-string", "pwd",
    "resolve-path", "rg", "select", "select-object", "select-string", "sort-object", "stat", "tail", "test-path", "type",
    "wc", "which",
}
# `sed` and `find` can also write, so only these forms pass.
_LINES = re.compile(r"\d+(,\d+)?p")
_FIND_TESTS = {"-iname", "-ipath", "-maxdepth", "-mindepth", "-name", "-not", "-o", "-path", "-print", "-type"}
_READING_GIT = {"blame", "diff", "grep", "log", "ls-files", "ls-tree", "merge-base", "rev-parse", "show", "status"}
# These can also change branches and remotes, so only their listing forms count, without any name.
_LISTING_GIT = re.compile(r"branch(?: (?:--show-current|--all|--remotes|--list|--verbose|-[arvl]+))*|remote(?: -v| --verbose)?")
# Options that write a file or start another program. Git accepts shortened option names.
_ACTING_OPTION = re.compile(r"--(ou|op|ext|textc|pre$|pre=|hostname-bin|exec|upload-pack|run-command|show-sign|remerge)|^-[^-]*O")
# PowerShell passes `a,-i` to a program as two arguments, and cmd.exe drops a `^`.
_HIDDEN_OPTION = re.compile(r",-|^\^+-|^-.*\^")
_UNUSUAL = re.compile(r"[<>`$(){}\r\n]|(?<!&)&(?!&)")
_RECORDS = {"org-edit", "check", "complete", "feature", "waiting", "share", "save-chat", "help"}
_COMMANDS = _RECORDS | {"new-task", "role", "assign", "handoff", "workflow-start"}
_NON_HORIZONTAL = re.compile(r"[^\S \t]")
_LITERAL = re.compile(r"""(?:--[\w-]+=)?(?:"[^"]*"|'[^']*'|[\w./:\\,=+@-]+)(?=[ \t]|\Z)""")
_DATA_PIPE = re.compile(r"""(?:(?:echo|printf(?: '%s(?:\\n)?')?)[ \t]+)?'([^']*)'[ \t]*\|[ \t]*(.+)""")
_HERE = re.compile(r"""@(['"])\r?\n(.*?)\r?\n\1@[ \t]*\|[ \t]*([^\r\n]+)""", re.S)
_DOC = re.compile(r"""([^\r\n<]+)<<<[ \t]*'([^']*)'|([^\r\n<]+)<<[ \t]*('?)(\w+)\4\r?\n(.*?)\r?\n\5""", re.S)


def _literal_words(line: str) -> list[str]:
    """Only whole literal arguments, with optional quotes around an option's value."""
    if re.search(r"""[;&|<>`$^\r\n\u2018-\u201f]|\\["'\s]|--%""", line):
        return []
    words = []
    while line:
        match = _LITERAL.match(line)
        if not match or match[0].startswith("@"):
            return []
        word = match[0]
        if word[-1] in "'\"":
            word = word.replace(word[-1], "")
        words.append(word)
        line = line[match.end():].lstrip(" \t")
    return words


# Recognize the runner separately so that a non-literal argument, a redirect or
# a new option on a known test command still goes to the user.
_TEST_RUN = re.compile(
    r"""(?:&[ \t]+)?(?:uv[ \t]+run[ \t]+)?"""
    r"""(?:(?P<python>"[^"]+"|'[^']+'|[\w./:\\-]+)[ \t]+(?:-B[ \t]+)?-m[ \t]+(?P<module>pytest|unittest)"""
    r"""|(?P<pytest>pytest)|(?P<js>npm|pnpm|yarn)[ \t]+(?:run[ \t]+)?test"""
    r"""|(?P<other>go|cargo|dotnet)[ \t]+test)(?=\Z|[ \t|<>])"""
)
_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?(?:\.exe)?", re.IGNORECASE)
_TEST_OPTIONS = {
    "pytest": r"-[qvsxlf]+|-r[aAzZfEsSxXwWpP]+|-[km].*|--(?:quiet|verbose|exitfirst|disable-warnings|showlocals|collect-only|"
              r"last-failed|failed-first|strict-markers|strict-config|no-header|no-summary|no-showlocals|"
              r"full-trace|setup-show|setup-plan|fixtures|markers|tb|maxfail|durations|color|capture|ignore|deselect)",
    "unittest": r"-[qvfb]+|-[kst].*|--(?:quiet|verbose|failfast|buffer|locals|start-directory|top-level-directory)",
    "npm": r"-[qvit]+|--(?:silent|verbose|runInBand|watch|watchAll|run|filter|testNamePattern|testPathPattern|"
           r"testPathPatterns|runTestsByPath|bail|passWithNoTests|maxWorkers|no-cache|ci)",
    "cargo": r"-[qv]+|--(?:quiet|verbose|workspace|all|all-targets|all-features|no-default-features|features|"
             r"lib|bins|bin|tests|test|doc|locked|offline|release|no-run|nocapture|show-output|exact|ignored|test-threads)",
    "go": r"-(?:v|short|race|failfast|count|run|timeout|parallel|bench|benchmem|cover|tags|json|shuffle|skip|cpu)",
    "dotnet": r"-v|--(?:verbosity|filter|configuration|framework|no-build|no-restore|nologo|list-tests|no-logo)",
}


def _test_run(command: str, reads_shell: Callable[[str], bool] | None = None) -> bool:
    """Only allow literal selections and display options."""
    if _NON_HORIZONTAL.search(command):
        return False
    line = command.strip(" \t")
    match = _TEST_RUN.match(line)
    if not match:
        return False
    if program := match["python"]:
        words = _literal_words(program)
        if not words:
            return False
        path = words[0].replace("\\", "/")
        if not _PYTHON.fullmatch(path.split("/")[-1]):
            return False
        if "/" in path and not re.fullmatch(r"(?:[a-zA-Z]:/|/(?!/)).*|(?:\./)?\.?venv/(?:Scripts|bin)/[^/]+", path):
            return False
    runner = match["module"] or match["pytest"] or match["other"] or "npm"
    args, pipe, readers = line[match.end():].partition("|")
    classify_readers = _only_reads if reads_shell is None else reads_shell
    if pipe and (re.search(r"[<>]", readers) or not classify_readers(readers)):
        return False
    args = args.strip()
    if not args:
        return True
    words = _literal_words(args)
    if not words:
        return False
    remaining = iter(words)
    for word in remaining:
        if runner == "pytest" and word.startswith("-p"):
            plugin = word[2:].removeprefix("=") if len(word) > 2 else next(remaining, "")
            if not re.fullmatch(r"no:[\w.-]+", plugin):
                return False
            continue
        if word.startswith("@") or re.search(r",-|\\-|(?:^|[/\\])\.\.(?:[/\\]|$)", word):
            return False
        if runner == "dotnet" and (word.startswith("/") or "=" in word and not word.startswith("-") and "--" in words):
            return False
        option = word.partition("=")[0]
        if option.startswith("-") and option != "--" and not re.fullmatch(_TEST_OPTIONS[runner], option):
            return False
    return True


def _show_command(event: dict, reason: str) -> str:
    if event.get("tool_name") not in _SHELL_TOOLS:
        return reason
    command = (event.get("tool_input") or {}).get("command") or ""
    shown = redact_text(command).replace("`", "'").replace("\r", "\\r").replace("\n", "\\n")
    return f"{reason}\n`{shown}`"


def _commands(command: str) -> list[str]:
    """Only split complete, independently quoted commands. Leave stdin and continuations intact."""
    parts = re.split(r";|(?<!&)&&(?!&)|\r?\n", command.strip(" \t"))
    if (len(parts) == 1 or not parts[-1].strip() or "<<" in command or "$(" in command
            or re.search(r"(?:;|&&)\s*(?:;|&&)", command)):
        return [command]
    for part in parts:
        if (re.search(r"""[#\x60\r]|[@\\^]["']|[\\^]\s*$|--%|[\u2018-\u201f]""", part)
                or not re.fullmatch(r"""(?:[^"']|"[^"]*"|'[^']*')*""", part)):
            return [command]
    return [part.strip(" \t") for part in parts if part.strip(" \t")] or [command]


def _input_line(command: str) -> tuple[str, str | None] | None:
    line = command.strip(" \t")
    data = None
    if match := _HERE.fullmatch(line):
        data, line = match[2], match[3]
        if re.search(r"""(?m)^\s*['"]@""", data):
            return None
    elif match := _DOC.fullmatch(line):
        line, data = (match[1], match[2]) if match[1] else (match[3], match[6])
        if match[5] and match[5] in data.splitlines():
            return None
    if _NON_HORIZONTAL.search(line):
        return None
    if data is None and (match := _DATA_PIPE.fullmatch(line)):
        data, line = match.groups()
    if data is not None:
        if re.search(r"[`$\u2018-\u201f]", data):
            return None
        try:
            if not isinstance(json.loads(data), dict):
                return None
        except ValueError:
            return None
    return line, data


def _session_read(command: str, adapter: Adapter, state: dict | None, *, cleanup: bool = False) -> bool:
    parsed = _input_line(command)
    if not parsed:
        return False
    line, data = parsed
    words = _literal_words(line.strip().removeprefix("& "))
    if not words or (not _PYTHON.fullmatch(words[0])
                     and os.path.normcase(words[0]) != os.path.normcase(sys.executable)):
        return False
    words.pop(0)
    while words and words[0] in ("-I", "-B"):
        words.pop(0)
    if words[:2] == ["-m", adapter.module]:
        return data is None and words[2:] in (["--help"], ["-h"])
    if words[:2] != ["-m", "pipeline.session_hook"]:
        return False
    words = words[2:]
    options = {"--org": adapter.org, "--data-dir": adapter.data_dir, "--knowledge-dir": adapter.knowledge_dir,
               "--session": (state or {}).get("harness_session")}
    own = True
    session = False
    rest = []
    while words:
        word = words.pop(0)
        option, sep, value = word.partition("=")
        if option in options:
            if not sep and words:
                value = words.pop(0)
            expected = options[option]
            own &= bool(expected and (Path(value) == Path(expected) if option.endswith("-dir") else value == expected))
            session |= option == "--session"
        else:
            rest.append(word)
    words = rest
    if words and (words[0] in ("show", "suggest-role", "features") or "--help" in words or "-h" in words
                  or words[:2] in (["workflow", "preview"], ["workflow", "inspect"])
                  or words[0] in ("admit", "assign", "switch") and "--check-only" in words):
        return data is None
    if words[:1] == ["record"]:
        safe = {"--actions", "--outcome", "--shell-ran", "--pack-unavailable", "--expected-turn", "--tokens"}
        return data is None and own and session and all(
            not word.startswith("-") or word.partition("=")[0] in safe for word in words[1:])
    if len(words) > 1 and words[1] in ("stage", "prefer") and not (not cleanup and own and session and all(
            not word.startswith("-") or word == "-" or word.partition("=")[0] == "--request-json"
            for word in words[2:])):
        return False
    return (len(words) >= 2 and words[0] == "org-edit"
            and words[1] in {"list", "get", "preview", "status", "stage", "prefer"}
            and (data is None or "--request-json=-" in words or any(
                pair == ("--request-json", "-") for pair in zip(words, words[1:]))))


def _only_reads(command: str, additional_read: Callable[[str], bool] | None = None, *,
                verbose_git_remote: bool = True) -> bool:
    if _NON_HORIZONTAL.search(command):
        return False
    command = re.sub(r" 2>(&1| ?/dev/null)(?= |$)", "", command)  # Joins or drops error output only.
    command = re.sub(r"\u201c([^;\u201d|&<>]+)\u201d", r'"\1"', command)
    # Only a home directory prefix, never arbitrary variable or command expansion.
    command = re.sub(r"(?i)(?<=[\s\x22])\$(?:home|env:userprofile)(?=[\\/])", "home", command)
    if re.search(r"[#`\u2018-\u201f]|--%|\\[\s\x22\x27]|(?:^|\s)@\w", command):
        return False
    if not re.fullmatch(r"""(?:[^"']|"[^"]*"|'[^']*')*""", command):
        return False
    # Mask literal shell characters so they don't split stages or look like expansions.
    # Keep the mask distinct from an underscore for provider-specific argument checks.
    command = re.sub(r"""("[^"]*"|'[^']*')""", lambda m: m[0].replace("$", "\0") if m[0][0] == "'" else m[0], command)
    command = re.sub(r"""("[^"]*"|'[^']*')""", lambda quoted: re.sub(r"[|;&<>(){}]", "\0", quoted[0]), command)
    command = re.sub(r"(?i)(?<!\|)\|(?!\|)[ \t]*ForEach-Object[ \t]*\{[ \t]*\$_\.([a-z_]\w*)[ \t]*\}"
                     r"(?=[ \t]*(?:[|;]|$))", r"| Select-Object \1", command)
    if _UNUSUAL.search(command):
        return False
    for part in re.split(r"&&|[|]{1,2}|;", command):
        literal_part = part.strip() if "\0" not in part else ""
        part = part.replace("\0", "_")
        # Quotes and backslashes can hide an option from this check, but not from the shell.
        words = re.sub(r"[\"'\\]", "", part).split()
        if not words or any(_ACTING_OPTION.match(word) or _HIDDEN_OPTION.search(word) for word in words):
            return False
        if additional_read and literal_part and additional_read(literal_part):
            continue
        if words[0] in ("sed", "find") and "^" in part:
            return False
        if words[0] in ("git", "rg", "diff"):
            plain = re.sub(r"""("[^"]*"|'[^']*')""", "", part)
            if re.search(r"(?:^|\s)[*?\[]", plain):
                return False
        if words[0] == "git":
            if words[1:2] == ["--no-pager"]:
                del words[1]
            if words[1:2] == ["-C"]:
                literal = _literal_words(part.strip())
                if literal[:2] != ["git", "-C"] or len(literal) < 4:
                    return False
                words = ["git", *literal[3:]]
            if words[1:3] == ["branch", "--list"] and all(not w.startswith("-") for w in words[3:]):
                continue
            if words[1:] in (["remote", "-v"], ["remote", "--verbose"]) and not verbose_git_remote:
                return False
            if _LISTING_GIT.fullmatch(" ".join(words[1:])):
                continue
            if len(words) < 2 or words[1] not in _READING_GIT:
                return False
        elif words[0] == "sed":
            if not _prints_lines(words):
                return False
        elif words[0] == "find":
            if not _only_finds(words, part):
                return False
        elif words[0].lower() not in _READING_COMMANDS:
            return False
    return True


def _prints_lines(words: list[str]) -> bool:
    """Accept `sed -n 1,80p file`. GNU sed takes options anywhere, also from a file name that a pattern matches."""
    return (words[1:2] == ["-n"] and len(words) > 2 and _LINES.fullmatch(words[2]) is not None
            and not any(word.startswith("-") or re.search(r"[*?\[]", word) for word in words[3:]))


def _only_finds(words: list[str], part: str) -> bool:
    """Accept a search by name or type. An unquoted pattern could become an option such as `-delete`."""
    unquoted = re.sub(r"\"[^\"]*\"|'[^']*'", "", part)
    return (not re.search(r"[*?\[\\]", unquoted)
            and all(word in _FIND_TESTS for word in words[1:] if word.startswith("-")))


def _assignable(scope: dict[str, Any]) -> bool:
    """Only suggest adding paths when the saved role can use them."""
    watchdog = scope.get("watchdog") or {}
    return bool(scope.get("studio_project") and scope.get("studio_mode") == "ticket" and scope.get("role_id")
                and not scope.get("completed") and not scope.get("cancelled") and not scope.get("docs_only")
                and not watchdog.get("reset_required") and not (watchdog.get("intervention") or {}).get("acknowledged")
                and not refusal(scope.get("provider_preference"))
                and "edit-code" not in (str(item).strip().lower() for item in scope.get("forbidden") or []))


def _assigned(path: str, event: dict[str, Any], state: dict[str, Any], limits: dict[str, Any]) -> bool:
    """Compare the file that would really change with the assigned paths, as the Git check does."""
    from .git_enforcement import path_allowed

    if not path:
        return False
    project = state["project"]
    root = Path(os.path.realpath(
        limits.get("studio_worktree") or limits.get("studio_project") or (limits.get("git_baseline") or {}).get("worktree_root") or project))
    try:
        relative = Path(os.path.realpath(Path(event.get("cwd") or project) / path)).relative_to(root).as_posix()
    except ValueError:
        return False
    # A colon names a hidden stream of another file on Windows.
    if (os.name == "nt" and ":" in relative) or not path_allowed(relative, limits["assigned_paths"], literal=True):
        return False
    if limits.get("docs_only") is True:
        from .edit_scope import is_document_claim

        return is_document_claim(root, relative)
    return True


def _decision(decision: str, reason: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                   "permissionDecisionReason": f"RealityRode: {reason}"}}


def _require_version() -> None:
    """Older versions let a call through when its policy hook crashes."""
    # Claude Code names itself to the programs it starts. Without that, the version is unknown.
    found = re.match(r"claude-code_(\d+)-(\d+)-(\d+)", os.environ.get("AI_AGENT", ""))
    if found and tuple(map(int, found.groups())) < MIN_VERSION:
        raise HookError(f"Claude Code {'.'.join(map(str, MIN_VERSION))} or later is required. Update it and start again")


def _identifier(event: dict[str, Any], name: str) -> str:
    value = event.get(name)
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise HookError(f"The hook input has no usable {name}")
    return value


def _actor(event: dict[str, Any]) -> str:
    """Subagents share the main session's ID. Their agent ID tells them apart."""
    session = _identifier(event, "session_id")
    return f"{session}-{_identifier(event, 'agent_id')}" if event.get("agent_id") else session


def _project(event: dict[str, Any]) -> str:
    return os.environ.get("CLAUDE_PROJECT_DIR") or str(event.get("cwd") or os.getcwd())


def _relative(path: str, project: str) -> str:
    try:
        return Path(path).resolve().relative_to(Path(project).resolve()).as_posix()
    except (OSError, ValueError):
        return path


def _summary(text: str) -> str:
    words = " ".join(redact_text(text).split())
    return words if len(words) <= TASK_LIMIT else words[:TASK_LIMIT].rsplit(" ", 1)[0] + "..."


def _when_free(action, busy: type[Exception] | tuple[type[Exception], ...] = PermissionError):
    """Windows refuses to read or replace a file for the moment another process has it open."""
    deadline = time.monotonic() + FILE_WAIT_SECONDS
    while True:
        try:
            return action()
        except busy:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.02)


def _nearest_folder(project: str) -> Path:
    """The project may have been deleted since."""
    path = Path(project).absolute()
    return next((folder for folder in (path, *path.parents) if folder.is_dir()), Path.cwd())


def _snapshot(project: str) -> str | None:
    from . import git_enforcement

    # A passive snapshot accepts only the top folder, and a project can be a subfolder.
    root = git_enforcement._resolve_worktree_root(Path(project))
    current = git_enforcement.snapshot(root, passive=True) if root else None
    return hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest() if current else None


def _context_reply(event: dict[str, Any], text: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": event["hook_event_name"], "additionalContext": text}}


def _failure(adapter: Adapter | None, name: str, problem: Exception, project: str) -> dict[str, Any]:
    """Tell the user, and Claude where the event allows it, that RealityRode is not working."""
    from .redaction import redact_text

    reason = (redact_text(str(problem)) if isinstance(problem, HookError) else type(problem).__name__)[:500]
    check = f" Check it with: {adapter.command('check')}" if adapter else ""
    if adapter:
        try:
            path = adapter.last_problem(project)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{time.strftime('%Y-%m-%d %H:%M')} {name}: {reason}", encoding="utf-8")
        except OSError:
            pass  # The reply below still reports it.
    if name == "PreToolUse":
        return _decision("deny", f"The role limits could not be checked: {reason}. Tell the user.{check}")
    if name in ("SessionStart", "UserPromptSubmit", "SubagentStart"):
        notice = f"RealityRode is not active for this session: {reason.removesuffix('.')}. No role or policies were added.{check}"
        return {"systemMessage": notice, **_context_reply({"hook_event_name": name}, notice)}
    return {"systemMessage": f"RealityRode could not save this session's progress: {reason}.{check}"}


def _run_event(args: argparse.Namespace) -> int:
    # Claude Code ignores a reply with other text around it, and the call would go through.
    with redirect_stdout(sys.stderr):
        reply = _reply(args)
    print(json.dumps(reply))
    return 0


def _reply(args: argparse.Namespace) -> dict[str, Any]:
    adapter, project = None, _project({})
    try:
        adapter = args.adapter(args)
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(event, dict) or event.get("hook_event_name") != args.event:
            raise HookError(f"The input is not a {args.event} event")
        event = adapter.prepare(event)
        if args.event in adapter.notices:
            _signal(adapter, event)
            return {}
        adapter.note(event)
        project = _project(event)
        if Path(project).is_dir():
            os.chdir(project)  # The harness finds the project's team from here.
        reply = {
            "SessionStart": adapter.session_start, "UserPromptSubmit": adapter.prompt,
            "PreToolUse": adapter.policy, "PostToolUse": adapter.tool, "PostToolUseFailure": adapter.tool,
            "SubagentStart": adapter.subagent_start, "SubagentStop": adapter.subagent_stop,
            "PostCompact": adapter.compacted, "Stop": adapter.stop, "StopCancelled": lambda _event: {}, "SessionEnd": adapter.session_end,
        }[args.event](event)
        _signal(adapter, event)
        adapter.recovered(event)
    except Exception as exc:  # A silent failure would look like a working session.
        if args.event in args.adapter.notices:
            return {}  # Only the dashboard misses something.
        reply = _failure(adapter, args.event, exc, project)
    if adapter:
        reply.update(adapter.extra)
    if adapter and adapter.damaged:
        notice = f"RealityRode set aside {adapter.damaged} damaged session file(s). That work was not recorded."
        reply["systemMessage"] = " ".join(filter(None, (reply.get("systemMessage"), notice)))
    return reply


def _parser(adapter_type: type[Adapter]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f"python -m {adapter_type.module}")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--knowledge-dir", type=Path)
    adapter_type.add_arguments(parser)
    commands = parser.add_subparsers(dest="event", required=True)
    for name in (*adapter_type.events, *adapter_type.notices):
        commands.add_parser(name, help=f"{adapter_type.app} hook event. Reads JSON on stdin")
    complete = commands.add_parser("complete", help="Record the current task")
    complete.add_argument("--outcome", choices=("passed", "failed", "unknown"), required=True)
    new_task = commands.add_parser("new-task", help="Record the current task and admit another")
    new_task.add_argument("--task", required=True)
    role = commands.add_parser("role", help="Record the work so far and change role")
    role.add_argument("--role", required=True)
    assign = commands.add_parser("assign", help="Add files or folders to a Studio ticket")
    assign.add_argument("--paths", required=True)
    handoff = commands.add_parser("handoff", help="Record the work so far and hand off to the next role")
    handoff.add_argument("--outcome", choices=("passed", "unknown"), required=True)
    handoff.add_argument("--text", help="Notes for the next role. Omit to reuse pending notes.")
    handoff.add_argument("--acceptance")
    handoff.add_argument("--assigned-paths")
    for command in (new_task, role, handoff):
        command.add_argument("--provider-exception", metavar="REASON", help="Why the owner allowed this application for a role that requires another provider")
    from .manager_session import OPERATIONS

    org_edit = commands.add_parser("org-edit", help="Inspect organization definitions and propose changes")
    org_edit.add_argument("operation", choices=OPERATIONS)
    org_edit.add_argument("--request-json", choices=["-"], help="Read a JSON object from stdin")
    feature = commands.add_parser("feature", help="Name the feature this chat belongs to")
    feature.add_argument("--name", required=True)
    feature.add_argument("--new", action="store_true")
    waiting = commands.add_parser("waiting", help="Show that the chat waits for an answer")
    for command in (complete, waiting):
        command.add_argument("--name", help="A few words for the work, joined with dashes")
    share = commands.add_parser("share", help="Show a picture, video or HTML page on the Projects page")
    share.add_argument("--file", required=True)
    share.add_argument("--caption", default="")
    chat = commands.add_parser("save-chat", help="Save this conversation as a Markdown log")
    for command in (complete, new_task, role, assign, handoff, waiting, feature, share, chat, org_edit):
        command.add_argument("--session", required=True)
    if adapter_type.app_id == "codex":
        workflow_start = commands.add_parser("workflow-start", help="Start a fresh run of an explicit local workflow")
        workflow_start.add_argument("--session", required=True)
        workflow_start.add_argument("--workflow", required=True)
        workflow_start.add_argument("--task", required=True)
        workflow_start.add_argument("--check-only", action="store_true", help="Check admission without recording or starting a run")
    commands.add_parser("check", help="Check that the harness answers")
    return parser


def main(argv: list[str] | None = None, launcher: list[str] | None = None, adapter_type: type[Adapter] = Adapter) -> int:
    args = _parser(adapter_type).parse_args(argv)
    args.launcher, args.adapter = launcher, adapter_type
    if args.event in (*adapter_type.events, *adapter_type.notices):
        return _run_event(args)
    try:
        adapter = args.adapter(args)
        # An agent key joins two identifiers and can exceed the length of a single one.
        adapter._for_chat(args)
        if args.event != "check" and not (args.event in ("assign", "role")
                                         and re.fullmatch(f"{_ID.pattern}-{_ID.pattern}", args.session)):
            _identifier({"session": args.session}, "session")
        print({"complete": adapter.complete, "new-task": adapter.new_task, "waiting": adapter.waiting, "share": adapter.share,
               "org-edit": adapter.org_edit, "feature": adapter.feature, "role": adapter.role, "assign": adapter.assign,
               "handoff": adapter.handoff, "check": adapter.check, "save-chat": adapter.save_chat,
               "workflow-start": adapter.workflow_start}[args.event](args))
    except (HookError, OSError, ValueError) as exc:
        from .redaction import redact_text

        print(f"RealityRode: {redact_text(str(exc))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
