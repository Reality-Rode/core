"""What a chat is waiting for, and what it is called, for the dashboard's Projects page.

A wait is one small file per chat in <data>/waiting. A name is one per harness session in
<data>/chat-names. Neither ever holds a prompt, question, command, tool name or path.

Hooks import this for each tool result, so anything heavy is imported where it is needed.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
from typing import Any
import unicodedata

from .records_location import is_link, superseded

_STARTED = time.time()
WAITS, NAMES = "waiting", "chat-names"
CONFIRMED = ("permission", "form", "question")
MAYBE = ("idle", "turn_ended")
APPS = {"claude-code": "Claude Code", "codex": "Codex", "grok-build": "Grok Build", "opencode": "OpenCode",
        "other": "The app that runs it"}
KEEP_SECONDS = 7 * 24 * 3600
NAME_LIMIT = 90
_ENTRY_BYTES = 4096
_BUSY_SECONDS = 1
_NAME_SECONDS = 5  # No prompt waits for a name, and a lost one is not sent again.


# Storage


def entry_name(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:32]


def _path(data: Path, folder: str, key: str) -> Path:
    if is_link(data / folder):
        raise OSError("The folder is a link")
    return data / folder / f"{entry_name(key)}.json"


def _when_free(action: Callable, seconds: float = _BUSY_SECONDS) -> Any:
    """Windows refuses to read or replace a file for the moment another process has it open."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return action()
        except (PermissionError, BlockingIOError):
            if time.monotonic() > deadline:
                raise
            time.sleep(0.02)


def _read(path: Path) -> dict[str, Any]:
    """Return the saved entry. A missing, linked or damaged one counts as empty."""
    def content() -> bytes:
        with path.open("rb") as stream:
            return stream.read(_ENTRY_BYTES)

    try:
        value = None if is_link(path) else json.loads(_when_free(content))
    except (OSError, ValueError, RecursionError):
        value = None
    return value if isinstance(value, dict) else {}


def _write(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(exist_ok=True)
    # On Windows `tempfile` tries without end in a folder that this user can't write to.
    new = path.with_name(f".{secrets.token_hex(8)}.tmp")
    try:
        with new.open("x", encoding="utf-8") as stream:
            json.dump(entry, stream)
        _when_free(lambda: os.replace(new, path))
    except OSError:
        new.unlink(missing_ok=True)
        raise


@contextmanager
def _alone(path: Path, seconds: float = _BUSY_SECONDS) -> Iterator[None]:
    """Keep two hooks from changing an entry at the same moment. Each keeps part of what it read."""
    from .orgs import _TRY
    from .session_management import session_file_lock

    def take() -> Any:
        lock = session_file_lock(path.parent.parent, path.parent.name)  # One for all entries, so none are left behind.
        _TRY.once = True  # An application can show its prompt only after the hook.
        try:
            lock.__enter__()
        finally:
            _TRY.once = False
        return lock

    lock = _when_free(take, seconds)
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def put_wait(data: Path, chat: str, session: str, app: str, reason: str) -> None:
    """Save what a chat waits for. A less certain reason never replaces a confirmed one."""
    path = _path(data, WAITS, chat)
    with _alone(path):
        old = _read(path)
        if old.get("session") == session:
            known = old.get("reason")
            # Claude Code also reports a permission prompt for a question that stays open, and Grok Build a form.
            if known == reason or known in CONFIRMED and reason in MAYBE or known == "question" and reason in _PROMPTS:
                return
        _write(path, {"schema": 1, "session": session, "app": app, "reason": reason, "at": time.time()})
    for item in path.parent.iterdir():
        try:
            if time.time() - item.lstat().st_mtime > KEEP_SECONDS:
                item.unlink()
        except OSError:
            pass  # Another hook removed it first.


def clear_wait(data: Path, chat: str, reasons: tuple[str, ...] | None = None) -> None:
    path = _path(data, WAITS, chat)
    if os.path.lexists(path) and (reasons is None or _read(path).get("reason") in reasons):
        _when_free(lambda: path.unlink(missing_ok=True))


def clean_name(value: object) -> str | None:
    """Return a short plain name, or None if it is empty or holds something private."""
    from .local_paths import private, visible

    if not isinstance(value, str):
        return None
    text = visible(value[:4000].encode("utf-8", "replace").decode("utf-8"))
    text = " ".join("".join(c if unicodedata.category(c) != "Cc" else " " for c in text).split())
    if not text or private(text):
        return None
    return text if len(text) <= NAME_LIMIT else text[:NAME_LIMIT - 1].rstrip() + "\u2026"


def words(name: str) -> str:
    """Turn `fix-login-page` into "Fix login page"."""
    text = " ".join(re.split(r"[-_\s]+", name)).strip()
    return text[:1].upper() + text[1:]


def save_names(data: Path, session: str, app: str, *, title: object = None, name: str | None = None,
               place: tuple[str, str] | None = None) -> bool:
    """Save what is new about a session. Say whether the agent's name could be used.

    The place is the chat's folder and its project. The first branch found there is kept.
    """
    path = _path(data, NAMES, session)
    short, title = clean_name(name) and clean_name(words(name or "")), clean_name(title)

    def changed() -> dict[str, Any] | None:
        old = _read(path)
        entry = {"schema": 1, "session": session, "app": app, "title": title or old.get("title"),
                 "name": short or old.get("name"), "branch": old.get("branch"), "repository": old.get("repository")}
        if place and not entry["branch"] and (found := branch_of(*place)):
            entry["branch"], entry["repository"] = found
        return entry if entry != old and any(entry[key] for key in ("title", "name", "branch")) else None

    if changed():  # Most replies add nothing.
        with _alone(path, _NAME_SECONDS):
            if entry := changed():
                _write(path, entry)
    return bool(short)


# Branches

# Work of many features ends up on these.
_LONG_LIVED = re.compile(r"main|master|trunk|dev|develop|development|staging|production|releases?(/.*|[-_]?v?\d.*)?",
                         re.IGNORECASE)


def repository_id(common: Path) -> str:
    """The Projects page's ID for a repository, which does not reveal where it is."""
    return "p-" + hashlib.sha256(f"git:{os.path.normcase(str(common))}".encode("utf-8", "surrogatepass")).hexdigest()[:20]


def branch_of(folder: str, project: str) -> tuple[str, str] | None:
    """Return the feature branch checked out in a folder and its repository, if that is the project's own."""
    from .local_paths import git_folders, network_path, private, unprintable

    def checkout(start: str) -> tuple[Path, Path] | None:
        if network_path(start) or not Path(start).is_absolute():
            return None
        top = next((place for place in (Path(start), *Path(start).parents) if (place / ".git").exists()), None)
        return git_folders(str(top)) if top else None

    def target(head: Path, prefix: str) -> str | None:
        if not head.is_file():
            return None
        with head.open("rb") as source:
            text = source.read(_ENTRY_BYTES).decode("utf-8").strip()
        return text.removeprefix(prefix) if text.startswith(prefix) else None

    try:
        here, home = checkout(folder), checkout(project)
        if not here or not home or here[1] != home[1]:
            return None
        branch = target(here[0] / "HEAD", "ref: refs/heads/")
        # Git names this one in repositories whose branches another tool must read.
        if (not branch or branch == ".invalid" or len(branch) > NAME_LIMIT or unprintable(branch) or private(branch)
                or _LONG_LIVED.fullmatch(branch)):
            return None
        default = here[1] / "refs" / "remotes" / "origin" / "HEAD"
        if target(default, "ref: refs/remotes/origin/") == branch:
            return None
        return branch, repository_id(here[1])
    except (OSError, ValueError):
        return None


# Hook events

_NOTICES = {"permission_prompt": "permission", "elicitation_dialog": "form", "elicitation_url_dialog": "form",
            "idle_prompt": "idle", "question_asked": "question"}
# The last two come from the OpenCode plugin, which also reports the answer.
_CLOSED = {"elicitation_complete": "form", "elicitation_response": "form", "permission_closed": "permission",
           "question_closed": "question"}
QUESTION_TOOLS = ("AskUserQuestion", "ExitPlanMode",  # Claude Code
                  "request_user_input",  # Codex
                  "ask_user_question", "exit_plan_mode")  # Grok Build
_PROMPTS = ("permission", "form")
# Touched when the user or a tool answers. An agent's work says nothing about the chat's own question.
_ANSWERED, _AGENT_WORKED = "answered", "agent-worked"


def data_of(state: dict[str, Any]) -> Path | None:
    """Return the data folder of the organization that holds a draft's session."""
    file = state.get("session_file")
    return Path(file).parent.parent if file and not superseded(Path(file)) else None


def _draft(folder: Path) -> tuple[dict[str, Any], Path] | None:
    try:
        state = json.loads(_when_free(lambda: (folder / "state.json").read_text(encoding="utf-8")))
        data = data_of(state)
        return (state, data) if data and state["harness_session"] else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _agent_working(folder: Path) -> bool:
    return any((agent := _draft(path.parent)) and agent[0].get("open") and agent[0].get("parent") == folder.name
               for path in folder.parent.glob(f"{folder.name}-*/state.json"))


def left_out(state: dict[str, Any]) -> bool:
    """An experiment's sessions can be blind comparisons, so nothing is said about them."""
    return bool(json.loads(_when_free(lambda: Path(state["session_file"]).read_text(encoding="utf-8"))).get("experiment_id"))


def _asks_to_wait(command: str, chat: str) -> bool:
    """Whether a shell command runs `waiting` for this chat, whatever surrounds it."""
    session = re.compile(rf"--session[ =][\"']?{re.escape(chat)}\b")
    # One look at each part, because a command can be very long.
    return any((found := re.search(r"\bwaiting\b", part)) and session.search(part, found.end())
               for part in re.split(r"[;&|\n]", command))


def signal(folder: Path, event: dict[str, Any], started: float, app: str = "claude-code") -> None:
    """Save what one notification or question says that the chat waits for."""
    if not (found := _draft(folder)):
        return
    state, data = found
    notice, chat = event.get("notification_type"), folder.name
    if notice in _CLOSED:
        left = event.get("still_open")  # Another prompt, or one of an agent.
        if left != _CLOSED[notice]:
            clear_wait(data, chat, (_CLOSED[notice],))
        if left in CONFIRMED and not left_out(state):
            put_wait(data, chat, state["harness_session"], app, left)
        return
    if event.get("hook_event_name") == "PermissionRequest":
        reason = "permission"
    else:
        reason = "question" if event.get("tool_name") in QUESTION_TOOLS else _NOTICES.get(notice)
    # A finished task waits for nothing.
    if not reason or reason == "idle" and not state.get("open") or left_out(state):
        return
    put_wait(data, chat, state["harness_session"], app, reason)
    # The answer can arrive while this process is still starting.
    for mark in (_ANSWERED, *([_AGENT_WORKED] if reason in _PROMPTS else [])):
        if (folder / mark).exists() and (folder / mark).stat().st_mtime >= started:
            clear_wait(data, chat, (reason,))


def after(adapter: Any, event: dict[str, Any]) -> None:
    """Update a chat's wait and names once the adapter has handled an event."""
    name, tool, agent = event["hook_event_name"], event.get("tool_name"), event.get("agent_id")
    if name == "Stop" and event.get("reason") == "shutdown":
        return  # Grok Build sends this one while it closes. SessionEnd says the same.
    folder = adapter.folder(event["session_id"])
    # A finished background agent also arrives as a prompt. Nobody typed it.
    if (agent and not tool or str(event.get("prompt") or "").lstrip().startswith("<task-notification>")
            or not (found := _draft(folder))):
        return
    state, data = found
    if tool:
        if adapter.reports_answers:
            return  # Another call can finish while a prompt is open.
        arguments = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        command = str(arguments.get("command") or "")
        # RealityRode's own commands can record a question, so their result must not clear it.
        own = (agent and tool not in QUESTION_TOOLS or adapter._own_call(command)
               or _asks_to_wait(command, folder.name))
        (folder / (_AGENT_WORKED if own else _ANSWERED)).touch()
        return clear_wait(data, folder.name, _PROMPTS if own else None)
    if name == "Stop":
        # A background agent can still have a prompt open after the chat's own reply.
        if not _agent_working(folder):
            clear_wait(data, folder.name, _PROMPTS)
    else:
        (folder / _ANSWERED).touch()
        clear_wait(data, folder.name)
    if name != "SessionEnd" and not left_out(state):
        try:
            if name == "Stop" and state.get("open"):
                put_wait(data, folder.name, state["harness_session"], adapter.app_id, "turn_ended")
        finally:
            save_names(data, state["harness_session"], adapter.app_id, title=adapter.title(event),
                       place=(str(event.get("call_folder") or event.get("cwd") or ""), state["project"]))


def wait_file(folder: Path) -> Path | None:
    """Return where a chat's wait is saved, or None if it can't be."""
    try:
        found = _draft(folder)
        return _path(found[1], WAITS, folder.name) if found else None
    except OSError:
        return None


def closed(folder: Path) -> None:
    """End a chat's wait when the application closes, for a hook that has no time to load its adapter."""
    if found := _draft(folder):
        clear_wait(found[1], folder.name)


# Commands


def _hook(args: argparse.Namespace) -> None:
    from . import claude_hook

    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    adapter = claude_hook.Adapter(argparse.Namespace(org=args.org, data_dir=args.data_dir, knowledge_dir=None, launcher=None))
    signal(adapter.folder(claude_hook._identifier(event, "session_id")), event, _STARTED)


def _by_hand(args: argparse.Namespace) -> dict[str, Any]:
    """Record a wait, or its end, for a session that was admitted by hand."""
    from .project_board import BoardError
    from .showcase import _resolve, find_session

    try:
        data, state, hidden = find_session(_resolve(args.repo, args.org), args.session)
        if hidden:
            raise BoardError("Sessions of experiments and managed runs are not listed.")
        if args.command == "waiting":
            put_wait(data, state["session_id"], state["session_id"], "other", "question")
        else:
            clear_wait(data, state["session_id"])
        return {"ok": True}
    except BoardError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception:  # Its message can name a local folder.
        return {"ok": False, "error": "This could not be saved. Check --org and --repo, then try again."}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.chat_signals",
                                     description="Show on the dashboard that a session waits for you.")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True, metavar="{waiting,done}")
    commands.add_parser("signal")  # The plugin's hooks use this one.
    for name, purpose in (("waiting", "The session asked you a question"), ("done", "The question was answered")):
        command = commands.add_parser(name, help=purpose)
        command.add_argument("--session", required=True)
        command.add_argument("--org", default=argparse.SUPPRESS)
        command.add_argument("--repo", type=Path)
    args = parser.parse_args(argv)
    if args.command == "signal":
        _hook(args)
        return 0
    reply = _by_hand(args)
    print(json.dumps(reply))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
