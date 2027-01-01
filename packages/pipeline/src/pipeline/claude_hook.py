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
from contextlib import chdir, nullcontext, redirect_stdout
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

from . import session_end
from .claude_agents import agent_name, role_of
from .claude_usage import context_tokens
from .provider_preference import EXCEPTION_VARIABLE, refusal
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
        self.assignment = None
        self.project = None
        self.damaged = 0
        self.extra: dict[str, Any] = {}  # Added to the reply, also after a failure.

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
            return " ".join([shlex.join(part.replace(os.sep, "/") for part in self.launcher), *arguments])
        python = [Path(sys.executable).as_posix(), *(["-I"] if sys.flags.isolated else []), "-B", "-m", self.module]
        options = [f"--{name.replace('_', '-')}={Path(value).as_posix() if name != 'org' else value}"
                   for name in ("org", "data_dir", "knowledge_dir") if (value := getattr(self, name))]
        return " ".join([shlex.join([*python, *options]), *arguments])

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

            reply = self.admit(key, state, label, text, own_role or fallback_role, unsure=not own_role)
            if (not own_role and fallback_role and fallback_role != reply["role_id"]
                    and float(reply.get("suggestion_confidence") or 0) < SUGGESTION_THRESHOLD):
                reply = self.switch(key, state, fallback_role)
            if (not parent and "assigned_paths" not in reply and not limited
                    and float(reply.get("suggestion_confidence") or 0) < SUGGESTION_THRESHOLD):
                state["default_role"] = _place(reply)  # `context` saves it.
        return _context_reply(event, self.context(key, state, self.own(key, state, reply)))

    def inherits(self, event: dict[str, Any]) -> bool:
        """Return whether this new session or agent started with a copy of another conversation."""
        return event.get("source") == "fork" or event["hook_event_name"] == "SubagentStart" and event.get("agent_type") == "fork"

    def choose_later(self, key: str, state: dict[str, Any], prompt: str) -> str | None:
        """Give a chat that only has the default role the one that this message clearly asks for, once.

        The limits of the default role stay in force until then. A role that a message, the user, a workflow or a
        handoff chose is never changed here.
        """
        from .edit_requests import first_line, opens_with_a_change, rules_out_edits
        from .session_hook import SUGGESTION_THRESHOLD

        if not (default := state.get("default_role")):
            return None
        prompt = prompt.replace("\r\n", "\n")
        typed = _OWN_COMMAND.sub(". ", _without_blocks(prompt))  # A limit can follow a command.
        # Only the message's own first line chooses a role. Pasted text and notices open with something else.
        opening = first_line(_request(prompt))[:_LONGEST_OPENING]
        limited = rules_out_edits(typed)
        # Next to a request, a limit counts also in tags or quoted lines.
        if not limited and opens_with_a_change(opening) and rules_out_edits(whole := _OWN_COMMAND.sub(". ", prompt)):
            limited, typed = True, whole
        if not limited and not opening[:1].isalnum():
            return None
        shown = self.harness("show", f"--session={state['harness_session']}", f"--repo={state['project']}")
        if shown.get("ok") is not True or shown.get("cancelled"):
            return None  # The next tool call reports it.
        role = None
        if _place(shown) == default:
            def suggest(text: str) -> tuple[dict[str, Any], bool]:
                reply = self.harness("suggest-role", f"--task={redact_text(text)}", f"--repo={state['project']}")
                return reply, reply.get("ok") is True and float(reply.get("confidence") or 0) >= SUGGESTION_THRESHOLD

            found, sure = suggest(typed if limited else opening)
            if found.get("may_edit") is not False:
                # A role that may edit needs a request for a change, not only words that fit it. The lines below it can
                # hold a doubt, so they have to agree.
                sure = (sure and found.get("may_edit") is True and not limited and opens_with_a_change(opening)
                        and (typed.strip() == opening or suggest(typed)[0].get("may_edit") is True))
            elif opening.lower().startswith("thank") and not limited:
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

    def change_role(self, key: str, state: dict[str, Any], role: str) -> str:
        if state.get("delivered"):
            state.setdefault("delivered_role", state.get("role") or "unknown")
        # Work so far is judged under the role that did it.
        if self.has_work(key, state):
            self._ask_first(*self._change(state, role))
            self.finalize(key, state)
        reply = self.switch(key, state, role)
        state.pop("worker", None)
        state.pop("handoff_source", None)
        state.pop("handoff_agent", None)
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
            notes = (
                f"RealityRode admitted this session and records it. {_NO_MANUAL}\n"
                "- The first message chose this role. If it does not fit the task, change it first.\n"
                f"- When the task is finished, run `{self.command('complete', session, '--outcome <passed|failed|unknown>', '--name <short-name-with-dashes>')}`. "
                "Use passed only if you checked the result.\n"
                f"- For a new, unrelated task, run `{self.command('new-task', session, '--task \"<short summary>\"')}`.\n"
                f"- To change role, run `{self.command('role', session, '--role <role-id>')}`.\n"
                "- To hand off to a fresh agent for the next role, run "
                f"`{self.command('handoff', session, '--outcome <passed|unknown>', '--assigned-paths \"<paths>\"', '--text \"<notes>\"')}`."
            )
            if not reply.get("feature"):
                notes += ("\n- Before you start the work, name the feature it belongs to: run the first command with "
                          f"`feature {session} --name \"<name or id>\"` in place of `complete ...`. Add `--new` for a new feature.")
            ask = (f"Ask questions with {self.question_tool}. If you end a reply with a question instead,"
                   if self.question_tool else "If you end a reply with a question,")
            notes += (
                "\n- To show the user a picture, video or HTML page you made, run the first command with "
                f"`share {session} --file <path> --caption \"<text>\"` in place of `complete ...`.\n"
                f"- {ask} first run it with `waiting {session}`.")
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
        if prompt.lstrip().startswith(_FINISHED_AGENT):
            return {}
        with self.lock(key):
            state = self.load(key)
            if state is None:
                if not prompt.strip():
                    return {}  # Nothing to choose a role from yet.
                from .edit_requests import rules_out_edits

                limited = rules_out_edits(text := _OWN_COMMAND.sub(". ", prompt))
                return self.begin(event, key, None, _project(event), f"{self.app} session",
                                  redact_text(text if limited else _request(prompt)), limited=limited)
            (state.get("recording") or {}).pop("late", None)
            self.save(key, state)  # A new message is activity even if the role stays the same.
            if not event.get("agent_id") and (chosen := self.choose_later(key, state, prompt)) is not None:
                return _context_reply(event, chosen)
            if not state.get("delivered"):
                return _context_reply(event, self.context(key, state, self.show(key, state)))
            known = state["open"] or state.get("prompted")
            if not known:
                state["prompted"] = True
                self.save(key, state)
        if known:
            return self.watch(event, key)
        if worker := state.get("worker"):
            return _context_reply(event, f"Keep follow-ups with agent {worker}. Do not make its edits here.")
        return _context_reply(event, (
            "RealityRode already recorded the previous task. The role is unchanged. If this is a new task, first run "
            f"`{self.command('new-task', f'--session {key}', '--task \"<short summary>\"')}`."))

    def policy(self, event: dict[str, Any]) -> dict[str, Any]:
        """Decide one tool call from the limits that the harness saved for this session."""
        tool = str(event.get("tool_name") or "")
        if tool in self.other_tools or _READING_MCP_TOOL.fullmatch(tool):
            return {}
        arguments = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        _require_version()
        key = _actor(event)
        state = self.load(key)
        limits = self.limits(key, state) if state else {}
        scopes = [limits]
        # An agent has its own role, but it works inside the paths of the session that started it.
        parent_blocked = False
        if state and state["parent"]:
            owner = self.load(state["parent"])
            parent = self.limits(state["parent"], owner) if owner else {}
            scopes.append(parent)
            if limits.get("studio_project"):
                parent_blocked = (not parent.get("role_id") or parent.get("completed")
                                  or "edit-code" in (str(item).strip().lower() for item in parent.get("forbidden") or []))
        role = limits.get("role_id")
        lost = state and state.get("own_role") not in (None, role)
        assigned = [scope for scope in scopes if scope.get("assigned_paths")]
        unassigned = [scope for scope in scopes if scope.get("studio_project") and not scope.get("assigned_paths")]
        pending = limits.get("delegated")
        delegated = (state or {}).get("handoff_agent") or (pending and (pending.get("agent") or agent_name(pending["role"])))
        blocked = (not state or delegated or lost or parent_blocked or refusal(limits.get("provider_preference"))
                   or "edit-code" in (str(item).strip().lower() for item in limits.get("forbidden") or [])
                   or any(scope.get("cancelled") or scope.get("completed") and not scope.get("role_id")
                          for scope in scopes))
        read_only = blocked or bool(unassigned)
        command = str(arguments.get("command") or "") if tool in _SHELL_TOOLS else ""
        normalized = re.sub(r"[\"'`^\\]", "", command)
        assigning = re.search(r"\bassign\b", normalized, re.IGNORECASE) and (
            _LIMIT_CHANGE.search(normalized)
            or command.strip().removeprefix("& ").startswith(self.command("assign").removeprefix("& ")))
        if not read_only and not assigned and (not assigning or _only_reads(command)):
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
            # Changing the role, paths or task can lift the limits, so the user decides.
            if self._only_records(command) or (not assigning and (
                    _only_reads(command) if read_only else not _LIMIT_CHANGE.search(normalized))):
                return {}
            if paths := self._new_paths(command, [key, state["parent"]] if state else []):
                folders = paths[0] if len(paths) == 1 else ", ".join(paths[:-1]) + " and " + paths[-1]
                return self.ask(event, state, f"{self.app} wants to edit files in {folders} for this chat. "
                                              "Allow this only if the task needs these paths.")
            if new := self._new_role(command):
                return self.ask(event, state, f"{self.app} wants to change this chat's role to {new}. Its edit limits would "
                                              "then be those of the new role, so the user decides.")
            return self.ask(event, state, f"{who} has limits that this command could go around. Allow it only if it "
                                          "changes nothing the role may not change.")
        return self.ask(event, state, f"RealityRode does not know whether {tool} can change files, and "
                                      f"{who[0].lower()}{who[1:]} has limits on edits.")

    def ask(self, event: dict[str, Any], state: dict[str, Any] | None, reason: str) -> dict[str, Any]:
        """Let the user decide about this call."""
        return _decision("ask", reason)

    def targets(self, event: dict[str, Any]) -> list[str]:
        """Return every file that a call could change."""
        return self.edited(event)

    def _only_records(self, command: str) -> bool:
        """The session must be able to finish its own task."""
        command = command.strip().removeprefix("& ")
        feature = self.command("feature").removeprefix("& ") + " "
        if command.startswith(feature):
            return _FEATURE_ARGUMENTS.fullmatch(command[len(feature):]) is not None
        return command == self.command("check").removeprefix("& ") or any(
            command.startswith(own) and _PLAIN_ARGUMENTS.fullmatch(command.removeprefix(own)) is not None
            for own in (self.command(name).removeprefix("& ") + " "
                        for name in ("complete", "waiting")))

    def _assign_hint(self, key: str) -> str:
        call = self.command("assign", "--session", key, '--paths "<folder/>"')
        return f"Run `{call}` with the smallest folders that the task needs. The user decides."

    def _new_paths(self, command: str, keys: list[str | None]) -> list[str] | None:
        """Name the paths if this is only the adapter's own command to assign them to one of these sessions."""
        command, own = command.strip().removeprefix("& "), self.command("assign").removeprefix("& ") + " "
        if not command.startswith(own):
            return None
        found = re.fullmatch(r"""--session ([\w-]+) --paths (?:(["'])([\w., /-]+)\2|([\w.,/-]+))""", command[len(own):])
        if not found or found[1] not in keys:
            return None
        paths = [part.strip() for part in (found[3] or found[4]).split(",")]
        return paths if all(paths) else None

    def _new_role(self, command: str) -> str | None:
        """Name the role if this is only the adapter's own command to change it."""
        command, own = command.strip().removeprefix("& "), self.command("role").removeprefix("& ") + " "
        found = command.startswith(own) and re.fullmatch(r"--session [\w-]+ --role ([a-z0-9-]+)", command.removeprefix(own))
        return found[1] if found else None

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
            own = role_of(kind)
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

    def feature(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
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

    def new_task(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            # A separate harness session keeps one record and one Git baseline per task.
            task = {"tasks": state["tasks"] + 1, "harness_session": f"{args.session}-task-{state['tasks'] + 1}", "turn": 0}
            label, text = _summary(args.task), redact_text(args.task)
            if self.has_work(args.session, state):
                self._ask_first(*self._admission(args.session, {**state, **task}, label, text))
                self.finalize(args.session, state)
            state.pop("worker", None)
            state.pop("handoff_source", None)
            state.pop("handoff_agent", None)
            if state.get("delivered"):
                state.setdefault("delivered_role", state.get("role") or "unknown")
            state.update(task, cause="new-task")
            reply = self.admit(args.session, state, label, text)
            return self.context(args.session, state, reply)

    def role(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            return self.change_role(args.session, state, args.role)

    def _parent_lock(self, key: str):
        # Parent identity is fixed at admission. Re-read mutable state under both locks.
        parent = self._admitted(key)["parent"]
        return self.lock(parent) if parent else nullcontext()

    def assign(self, args: argparse.Namespace) -> str:
        with self._parent_lock(args.session), self.lock(args.session):
            state = self._admitted(args.session)
            reply = self.harness("assign", f"--session={state['harness_session']}", f"--repo={state['project']}",
                                 f"--assigned-paths={args.paths}")
            self._check(reply)
            self.save_assignment(args.session, state)
            return f"The role {reply['role_id']} may now edit {', '.join(reply['assigned_paths'])}."

    def save_assignment(self, key: str, state: dict[str, Any]) -> None:
        self.save(key, state)

    def handoff(self, args: argparse.Namespace) -> str:
        with self._parent_lock(args.session), self.lock(args.session):
            state = self._admitted(args.session)
            # SubagentStart replaces the pending sender with the worker only after admission.
            source = state.get("worker") or state.get("handoff_source")
            if source and source != args.session:
                return self.handoff(argparse.Namespace(**{**vars(args), "session": source}))
            self.project = state["project"]
            if args.text is None:
                pending = self.limits(args.session, state).get("delegated")
                if not pending:
                    raise HookError("Supply --text for the next role")
                args.text = pending.get("handoff") or ""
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


def _request(prompt: str) -> str:
    """Leave out RealityRode's own commands, which say nothing about the task."""
    first = _OWN_COMMAND.match(prompt, _NO_REQUEST.match(prompt.lower()).end())
    # The words after `check` and `start` can be a request. After the others they belong to the command.
    if first and (first["linked"] or first["plain"]).lower() not in ("check", "start"):
        return ""
    return _OWN_COMMAND.sub(" ", prompt).strip()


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
    "cat", "cd", "cut", "diff", "dir", "echo", "findstr", "format-list", "format-table", "get-childitem", "get-content",
    "get-filehash", "get-item", "get-location", "grep", "head", "ls", "measure-object", "nl", "out-string", "pwd",
    "resolve-path", "rg", "select", "select-object", "select-string", "sort-object", "stat", "tail", "test-path", "type",
    "wc", "which",
}
# `sed` and `find` can also write, so only these forms pass.
_LINES = re.compile(r"\d+(,\d+)?p")
_FIND_TESTS = {"-iname", "-ipath", "-maxdepth", "-mindepth", "-name", "-not", "-o", "-path", "-print", "-type"}
_READING_GIT = {"blame", "diff", "grep", "log", "ls-files", "ls-tree", "merge-base", "rev-parse", "show", "status"}
# These can also change branches and remotes, so only their listing forms count, without any name.
_LISTING_GIT = re.compile(r"branch(?: (?:--show-current|--all|--remotes|--list|-[arv]+))+|remote(?: -v| --verbose)?")
# Options that write a file or start another program. Git accepts shortened option names.
_ACTING_OPTION = re.compile(r"--(ou|op|ext|textc|pre$|pre=|hostname-bin)|-O")
# PowerShell passes `a,-i` to a program as two arguments, and cmd.exe drops a `^`.
_HIDDEN_OPTION = re.compile(r",-|^\^+-|^-.*\^")
_UNUSUAL = re.compile(r"[<>`$(){}\r\n]|(?<!&)&(?!&)")
_PLAIN_ARGUMENTS = re.compile(r"[A-Za-z0-9 _=-]*")
_FEATURE_ARGUMENTS = re.compile(r"""(?:[\w =.-]|"[\w .-]+"|'[\w .-]+')+""")


def _only_reads(command: str) -> bool:
    command = re.sub(r" 2>(&1| ?/dev/null)(?= |$)", "", command)  # Joins or drops error output only.
    # Operators inside quotes are text. Skip this where Bash and PowerShell could disagree about where a quote ends.
    if not re.search("[\\\\\u2018-\u201f]|--%", command):
        command = re.sub(r"\"[^\"]*\"|'[^']*'", lambda quoted: re.sub(r"[|;&<>(){}]", "_", quoted[0]), command)
    if _UNUSUAL.search(command):
        return False
    for part in re.split(r"&&|[|]{1,2}|;", command):
        # Quotes and backslashes can hide an option from this check, but not from the shell.
        words = re.sub(r"[\"'\\]", "", part).split()
        if not words or any(_ACTING_OPTION.match(word) or _HIDDEN_OPTION.search(word) for word in words):
            return False
        if words[0] in ("sed", "find") and "^" in part:
            return False
        if words[0] == "git":
            if words[1:2] == ["--no-pager"]:
                del words[1]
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


def main(argv: list[str] | None = None, launcher: list[str] | None = None, adapter_type: type[Adapter] = Adapter) -> int:
    """Run one hook or command. A launcher is the command line that started this module, if not Python itself."""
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
    feature = commands.add_parser("feature", help="Name the feature this chat belongs to")
    feature.add_argument("--name", required=True)
    feature.add_argument("--new", action="store_true")
    waiting = commands.add_parser("waiting", help="Show that the chat waits for an answer")
    for command in (complete, waiting):
        command.add_argument("--name", help="A few words for the work, joined with dashes")
    share = commands.add_parser("share", help="Show a picture, video or HTML page on the Projects page")
    share.add_argument("--file", required=True)
    share.add_argument("--caption", default="")
    for command in (complete, new_task, role, assign, handoff, waiting, feature, share):
        command.add_argument("--session", required=True)
    commands.add_parser("check", help="Check that the harness answers")
    args = parser.parse_args(argv)
    args.launcher, args.adapter = launcher, adapter_type
    if args.event in (*adapter_type.events, *adapter_type.notices):
        return _run_event(args)
    try:
        adapter = args.adapter(args)
        # An agent key joins two identifiers and can exceed the length of a single one.
        if args.event != "check" and not (args.event == "assign" and re.fullmatch(f"{_ID.pattern}-{_ID.pattern}", args.session)):
            _identifier({"session": args.session}, "session")
        if getattr(args, "provider_exception", None):
            os.environ[EXCEPTION_VARIABLE] = args.provider_exception  # For this command only. The harness reads it.
        print({"complete": adapter.complete, "new-task": adapter.new_task, "waiting": adapter.waiting, "share": adapter.share,
               "feature": adapter.feature, "role": adapter.role, "assign": adapter.assign,
               "handoff": adapter.handoff, "check": adapter.check}[args.event](args))
    except (HookError, OSError, ValueError) as exc:
        from .redaction import redact_text

        print(f"RealityRode: {redact_text(str(exc))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
