"""Claude Code hook adapter: admit a session, add its role pack and record its work.

Claude Code runs `python -I -B -m pipeline.claude_hook <event>` with one JSON object on
stdin and reads one JSON reply from stdout. This module only translates. Roles, policies
and records are decided by `pipeline.session_hook`.

One task is one harness session and one record. Tool calls are kept in a local draft of
tool names and paths until the task is completed, replaced or abandoned. A hook never
records a task as passed: a finished reply is not evidence that the work is right.

Tool events run on every call, so the harness is imported only when it is needed.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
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
from typing import Any

from .org_resolver import find_code_root

EVENTS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure",
          "SubagentStart", "SubagentStop", "Stop", "SessionEnd")
# Claude Code replaces longer context with a file and a short preview.
CONTEXT_LIMIT = 9_000
TASK_LIMIT = 200
IDLE_SECONDS = 24 * 3600
KEEP_SECONDS = 30 * 24 * 3600
SWEEP_LIMIT = 20
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
# The harness knows these two edit tools by name.
_EDIT_TOOLS = {"Edit": "Edit", "Write": "Write", "MultiEdit": "Edit", "NotebookEdit": "Edit"}
_OWN_COMMAND = "pipeline.claude_hook"
_FINISHED_AGENT = "<task-notification>"


class HookError(Exception):
    """A failure that the user and Claude must see."""


class Adapter:
    def __init__(self, args: argparse.Namespace) -> None:
        self.org = args.org
        self.data_dir = args.data_dir
        self.knowledge_dir = args.knowledge_dir
        self.data = Path(args.data_dir or find_code_root() / "data").absolute()
        self.root = self.data / "claude-sessions"
        self.problem = self.root / "last-problem.txt"

    # Harness

    def harness(self, *command: str) -> dict[str, Any]:
        """Run one session_hook command in this process and return its reply."""
        from . import session_hook

        # A hook must never start a managed run with an operator's authority.
        os.environ.pop("RR_WORKFLOW_OPERATOR_TOKEN", None)
        options = [f"--{name.replace('_', '-')}={value}" for name in ("data_dir", "knowledge_dir")
                   if (value := getattr(self, name))]
        organization = [f"--org={self.org}"] if self.org else []
        output = io.StringIO()
        try:
            with redirect_stdout(output):
                session_hook.main([*options, *command, *organization])
        except SystemExit:
            raise HookError("The harness did not accept the request") from None
        reply = json.loads(output.getvalue())
        if not isinstance(reply, dict):
            raise HookError("The harness returned an unexpected reply")
        return reply

    def command(self, *arguments: str) -> str:
        """Return a command line for this adapter that works in the user's shell."""
        python = [Path(sys.executable).as_posix(), *(["-I"] if sys.flags.isolated else []), "-B", "-m", _OWN_COMMAND]
        options = [f"--{name.replace('_', '-')}={Path(value).as_posix() if name != 'org' else value}"
                   for name in ("org", "data_dir", "knowledge_dir") if (value := getattr(self, name))]
        return " ".join([shlex.join([*python, *options]), *arguments])

    # Local draft

    def folder(self, key: str) -> Path:
        return self.root / key

    def lock(self, key: str):
        from .session_management import session_file_lock

        return session_file_lock(self.data, f"claude-session-{key}")

    def load(self, key: str) -> dict[str, Any] | None:
        try:
            return json.loads((self.folder(key) / "state.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def save(self, key: str, state: dict[str, Any]) -> None:
        state["updated_at"] = time.time()
        folder = self.folder(key)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False, encoding="utf-8") as stream:
            json.dump(state, stream, indent=2, sort_keys=True)
        os.replace(stream.name, folder / "state.json")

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

    def finalize(self, key: str, state: dict[str, Any], outcome: str = "unknown", *, late: bool = False) -> None:
        """Write one harness record for the draft and clear it. The caller holds the lock."""
        actions = self.actions(key)
        sent: list[dict[str, str]] = []
        for item in actions.values():
            action = _harness_action(item)
            if action not in sent:
                sent.append(action)
        command = ["record", f"--session={state['harness_session']}", f"--actions={json.dumps(sent)}",
                   f"--outcome={outcome}", f"--repo={state['project']}"]
        # Later changes in the project are not evidence about an abandoned task.
        moved = late and (not state.get("snapshot") or state["snapshot"] != _snapshot(state["project"]))
        reply = self.harness(*command, *(["--no-git-check"] if moved else []))
        if moved and "require Git checks" in str(reply.get("error")):
            reply = self.harness(*command)
        if reply.get("ok") is False and not reply.get("cancelled"):
            raise HookError(f"The task could not be recorded: {reply.get('error') or 'unknown error'}")
        for path in actions:
            path.unlink(missing_ok=True)
        state.update(open=False, prompted=False, snapshot=None)
        self.save(key, state)

    # Admission

    def admit(self, key: str, state: dict[str, Any]) -> dict[str, Any]:
        reply = self.harness(
            "admit", f"--session={state['harness_session']}", f"--task={state['task']}", "--auto-role",
            "--provider=anthropic", f"--workflow-run-id={state['parent'] or key}", f"--repo={state['project']}")
        if reply.get("managed"):
            raise HookError("This session belongs to a managed workflow. Continue it in Studio")
        self._check(reply)
        state.update(open=True, delivered=False)
        self.save(key, state)
        return reply

    def _check(self, reply: dict[str, Any]) -> None:
        if reply.get("ok") is not True:
            raise HookError(str(reply.get("error") or "admission was refused"))
        if reply.get("cancelled"):
            raise HookError("This session was closed in Studio. Start a new Claude Code session")
        if not reply.get("pack_text"):
            raise HookError("The harness returned no role pack")

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        """Return the role pack and session notes, within Claude Code's limit."""
        heading = f"RealityRode is active. Session: {state['harness_session']}\n"
        if state["parent"]:
            notes = "RealityRode records this agent when it finishes. Do not run admit or record yourself."
        else:
            session = f"--session {key}"
            notes = (
                "RealityRode admitted this session and records it. Do not run admit or record yourself.\n"
                f"- When the task is finished, run `{self.command('complete', session, '--outcome <passed|failed|unknown>')}`. "
                "Use passed only if you checked the result.\n"
                f"- For a new, unrelated task, run `{self.command('new-task', session, '--task \"<short summary>\"')}`.\n"
                f"- To change role, run `{self.command('role', session, '--role <role-id>')}`."
            )
        if "assigned_paths" in reply:
            notes += f"\n- Edit only these assigned paths: {json.dumps(reply['assigned_paths'])}"
        frame = f"{heading}\n{{}}\n\n## RealityRode session\n{notes}"
        pack = reply["pack_text"]
        file = self.folder(key) / "role-pack.md"
        fitted = fit_pack(reply, CONTEXT_LIMIT - len(frame) + 2, file)
        if fitted != pack:
            file.write_text(pack, encoding="utf-8", newline="\n")
        if not state.get("delivered"):
            state["delivered"] = True
            self.save(key, state)
        self.problem.unlink(missing_ok=True)
        return frame.replace("{}", fitted, 1)

    def show(self, key: str, state: dict[str, Any]) -> dict[str, Any]:
        reply = self.harness("show", f"--session={state['harness_session']}", f"--repo={state['project']}")
        self._check(reply)
        return reply

    # Events

    def session_start(self, event: dict[str, Any]) -> dict[str, Any]:
        key = _identifier(event, "session_id")
        ended = self.folder(key) / "ended"
        ended.unlink(missing_ok=True)
        reply = {}
        with self.lock(key):
            if state := self.load(key):
                reply = _context_reply(event, self.context(key, state, self.show(key, state)))
        if problems := self.sweep(key):
            reply["systemMessage"] = f"RealityRode could not record {problems} earlier task(s). They will be retried."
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
                state = {"harness_session": key, "parent": None, "project": _project(event), "tasks": 1,
                         "task": _summary(prompt), "open": False}
                return _context_reply(event, self.context(key, state, self.admit(key, state)))
            if not state.get("delivered"):
                return _context_reply(event, self.context(key, state, self.show(key, state)))
            if state["open"] or state.get("prompted"):
                return {}
            state["prompted"] = True
            self.save(key, state)
        return _context_reply(event, (
            "RealityRode already recorded the previous task. The role is unchanged. If this is a new task, first run "
            f"`{self.command('new-task', f'--session {key}', '--task \"<short summary>\"')}`."))

    def tool(self, event: dict[str, Any]) -> dict[str, Any]:
        key = _actor(event)
        folder = self.folder(key)
        arguments = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        # Without a state file admission failed, which the prompt already reported.
        if not (folder / "state.json").is_file() or _OWN_COMMAND in str(arguments.get("command") or ""):
            return {}
        item = {"tool": str(event.get("tool_name") or "unknown"), "failed": event["hook_event_name"] == "PostToolUseFailure"}
        if path := arguments.get("file_path") or arguments.get("notebook_path"):
            item["path"] = _relative(str(path), _project(event))
        # One file per call: parallel hooks lose lines when they append to one file on Windows.
        name = hashlib.sha256(str(event["tool_use_id"]).encode()).hexdigest()[:32]
        (folder / "actions").mkdir(exist_ok=True)
        try:
            with (folder / "actions" / f"{name}.json").open("x", encoding="utf-8") as stream:
                json.dump(item, stream)
        except FileExistsError:
            pass  # The same event arrived twice.
        return {}

    def subagent_start(self, event: dict[str, Any]) -> dict[str, Any]:
        key, parent = _actor(event), _identifier(event, "session_id")
        with self.lock(key):
            if state := self.load(key):
                state["open"] = True
                self.save(key, state)
                return _context_reply(event, self.context(key, state, self.show(key, state)))
            owner = self.load(parent) or {}
            kind = str(event.get("agent_type") or "agent")
            state = {"harness_session": key, "parent": parent, "project": owner.get("project") or _project(event),
                     "task": _summary(f"{kind}: {owner.get('task') or 'delegated work'}"), "open": False}
            return _context_reply(event, self.context(key, state, self.admit(key, state)))

    def subagent_stop(self, event: dict[str, Any]) -> dict[str, Any]:
        key = _actor(event)
        with self.lock(key):
            state = self.load(key)
            if state and (state["open"] or self.actions(key)):
                self.finalize(key, state)
        return {}

    def stop(self, event: dict[str, Any]) -> dict[str, Any]:
        """Save progress only. The end of a reply is not the end of the task."""
        key = _identifier(event, "session_id")
        with self.lock(key):
            if state := self.load(key):
                state["snapshot"] = _snapshot(state["project"])
                self.save(key, state)
        return {}

    def session_end(self, event: dict[str, Any]) -> dict[str, Any]:
        """Leave a mark. Claude Code allows too little time here to record."""
        folder = self.folder(_identifier(event, "session_id"))
        if (folder / "state.json").is_file():
            (folder / "ended").touch()
        return {}

    def sweep(self, current: str) -> int:
        """Record drafts whose session ended or went quiet. Return how many failed."""
        failed = done = 0
        now = time.time()
        for folder in sorted(self.root.glob("*/state.json")) if self.root.is_dir() else []:
            key = folder.parent.name
            try:
                state = self.load(key)
                if not state or current in (key, state["parent"]):
                    continue
                idle = now - max(item.stat().st_mtime for item in (folder, folder.parent / "actions") if item.exists())
                ended = (self.folder(state["parent"] or key) / "ended").exists()
                if not ended and idle < IDLE_SECONDS:
                    continue
                with self.lock(key):
                    state = self.load(key)
                    if state and self.has_work(key, state):
                        if done >= SWEEP_LIMIT:
                            break
                        done += 1
                        self.finalize(key, state, late=True)
                    elif idle > KEEP_SECONDS:
                        shutil.rmtree(folder.parent)
            except Exception:  # One damaged draft must not block the others or this session.
                failed += 1
        return failed

    # Commands

    def complete(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            if not state["open"] and not self.actions(args.session):
                return "Nothing new to record."
            self.finalize(args.session, state, args.outcome)
        return f"Recorded with outcome {args.outcome}."

    def new_task(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            if self.has_work(args.session, state):
                self.finalize(args.session, state)
            # A separate harness session keeps one record and one Git baseline per task.
            state["tasks"] += 1
            state.update(harness_session=f"{args.session}-task-{state['tasks']}", task=_summary(args.task))
            return self.context(args.session, state, self.admit(args.session, state))

    def role(self, args: argparse.Namespace) -> str:
        with self.lock(args.session):
            state = self._admitted(args.session)
            # Work so far is judged under the role that did it.
            if self.has_work(args.session, state):
                self.finalize(args.session, state)
            reply = self.harness("switch", f"--session={state['harness_session']}", f"--role={args.role}",
                                 "--provider=anthropic", f"--repo={state['project']}")
            self._check(reply)
            state["open"] = True
            self.save(args.session, state)
            return self.context(args.session, state, reply)

    def check(self, args: argparse.Namespace) -> str:
        """Report whether the harness answers here, the last failure and the last activity."""
        reply = self.harness("suggest-role", "--task=Check the RealityRode connection", f"--repo={_project({})}")
        if not reply.get("ok"):
            raise HookError(str(reply.get("error") or "the harness refused the request"))
        if self.problem.is_file():
            raise HookError(f"The last hook that needed RealityRode failed. {self.problem.read_text(encoding='utf-8')}")
        saved = list(self.root.glob("*/state.json")) if self.root.is_dir() else []
        if not saved:
            return "The harness answers. No Claude Code session has been admitted yet."
        latest = time.localtime(max(path.stat().st_mtime for path in saved))
        return f"The harness answers. Last admitted or updated session: {time.strftime('%Y-%m-%d %H:%M', latest)}."

    def _admitted(self, key: str) -> dict[str, Any]:
        if state := self.load(key):
            return state
        raise HookError("This session is not admitted")


def fit_pack(reply: dict[str, Any], room: int, file: Path) -> str:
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
    ids = list(reply.get("injected_ids") or [])
    kept = {reply.get("role_id"), *(reply.get("required_ids") or [])}
    position = text.find("## Injected Notes\n")
    sections = []
    for item in ids:
        position = text.find(f"### {item}\n", position)
        if position < 0:
            break
        sections.append((item, position))
    end = max(text.rfind("\n## Reusable role feedback\n"), 0) or text.rfind("\n## Not in Scope (Omitted)\n")
    if handoff:
        end = min(end, text.find("\n## Handoff from Previous Step\n" + handoff))
    for index, (item, start) in enumerate(sections):
        stop = sections[index + 1][1] if index + 1 < len(sections) else end
        if item not in kept:
            heading = f"### {item}\n"
            optional.append((heading, text[start + len(heading):stop].strip()))
    for heading, body in optional:
        if len(text) <= room:
            break
        pointer = f"Moved to {file} to save space. Read it if you need this part."
        if len(body) > len(pointer):
            text = text.replace(heading + body, heading + pointer, 1)
    if len(text) > room:
        raise HookError("The role and its required policies are too long to add to Claude Code")
    return text


def _is_edit(item: dict[str, Any]) -> bool:
    return item["tool"] in _EDIT_TOOLS and not item["failed"]


def _harness_action(item: dict[str, Any]) -> dict[str, str]:
    """Name the tool as the harness does. Only an edit needs its path."""
    if item["tool"] not in _EDIT_TOOLS:
        return {"tool": item["tool"]}
    if item["failed"]:
        return {"tool": f"failed-{item['tool']}"}
    return {"tool": _EDIT_TOOLS[item["tool"]], "path": item.get("path", "")}


def _identifier(event: dict[str, Any], name: str) -> str:
    value = event.get(name)
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise HookError(f"Claude Code sent no usable {name}")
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
    from .redaction import redact_text

    words = " ".join(redact_text(text).split())
    return words if len(words) <= TASK_LIMIT else words[:TASK_LIMIT].rsplit(" ", 1)[0] + "..."


def _snapshot(project: str) -> str | None:
    from . import git_enforcement

    current = git_enforcement.snapshot(Path(project), passive=True)
    return hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest() if current else None


def _context_reply(event: dict[str, Any], text: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": event["hook_event_name"], "additionalContext": text}}


def _failure(adapter: Adapter | None, name: str, problem: Exception) -> dict[str, Any]:
    """Tell the user, and Claude where the event allows it, that RealityRode is not working."""
    from .redaction import redact_text

    reason = (redact_text(str(problem)) if isinstance(problem, HookError) else type(problem).__name__)[:500]
    check = f" Check it with: {adapter.command('check')}" if adapter else ""
    if adapter:
        try:
            adapter.root.mkdir(parents=True, exist_ok=True)
            adapter.problem.write_text(f"{time.strftime('%Y-%m-%d %H:%M')} {name}: {reason}", encoding="utf-8")
        except OSError:
            pass  # The reply below still reports it.
    if name in ("SessionStart", "UserPromptSubmit", "SubagentStart"):
        notice = f"RealityRode is not active for this session: {reason}. No role or policies were added.{check}"
        return {"systemMessage": notice, **_context_reply({"hook_event_name": name}, notice)}
    return {"systemMessage": f"RealityRode could not save this session's progress: {reason}.{check}"}


def _run_event(args: argparse.Namespace) -> int:
    adapter = None
    try:
        adapter = Adapter(args)
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(event, dict) or event.get("hook_event_name") != args.event:
            raise HookError(f"The input is not a {args.event} event")
        project = _project(event)
        if Path(project).is_dir():
            os.chdir(project)  # The harness finds the project's team from here.
        reply = {
            "SessionStart": adapter.session_start, "UserPromptSubmit": adapter.prompt,
            "PostToolUse": adapter.tool, "PostToolUseFailure": adapter.tool,
            "SubagentStart": adapter.subagent_start, "SubagentStop": adapter.subagent_stop,
            "Stop": adapter.stop, "SessionEnd": adapter.session_end,
        }[args.event](event)
    except Exception as exc:  # A silent failure would look like a working session.
        reply = _failure(adapter, args.event, exc)
    print(json.dumps(reply))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.claude_hook")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--knowledge-dir", type=Path)
    commands = parser.add_subparsers(dest="event", required=True)
    for name in EVENTS:
        commands.add_parser(name, help="Claude Code hook event. Reads JSON on stdin")
    complete = commands.add_parser("complete", help="Record the current task")
    complete.add_argument("--outcome", choices=("passed", "failed", "unknown"), required=True)
    new_task = commands.add_parser("new-task", help="Record the current task and admit another")
    new_task.add_argument("--task", required=True)
    role = commands.add_parser("role", help="Record the work so far and change role")
    role.add_argument("--role", required=True)
    for command in (complete, new_task, role):
        command.add_argument("--session", required=True)
    commands.add_parser("check", help="Check that the harness answers")
    args = parser.parse_args(argv)
    if args.event in EVENTS:
        return _run_event(args)
    try:
        adapter = Adapter(args)
        if args.event != "check":
            _identifier({"session": args.session}, "session")
        print({"complete": adapter.complete, "new-task": adapter.new_task,
               "role": adapter.role, "check": adapter.check}[args.event](args))
    except (HookError, OSError, ValueError) as exc:
        from .redaction import redact_text

        print(f"RealityRode: {redact_text(str(exc))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
