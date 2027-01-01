"""Local, path-indexed evidence of writes recorded by sessions with assigned paths."""

from __future__ import annotations

import json
import posixpath
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from .git_enforcement import broker_relative_path, inspect_broker_path, path_allowed, same_file_name


_DATABASE = "git-writer-receipts.sqlite3"
_RECEIPT_LIMIT = 16
_TOTAL_RECEIPT_LIMIT = 16_384
_WRITE_ACTIONS = {"apply_patch", "create_file", "edit-code", "edit_file", "write_file"}
_HASH = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_REGULAR_INDEX_ENTRY = re.compile(r"100(?:644|755) (?:[0-9a-f]{40}|[0-9a-f]{64}) 0")


def _path(value: str, *, allow_directory: bool = False) -> str | None:
    try:
        return broker_relative_path(value, allow_directory=allow_directory)
    except ValueError:
        return None


def start_step(state: dict[str, Any], assigned: list[str] | None = None) -> None:
    """Pin the assignment to a new Git baseline, independently of later action reports."""
    state["git_attribution_started_at"] = time.time()
    state.pop("git_writer", None)
    state.pop("git_writer_attribution_blocked", None)
    state.pop("git_declared_writes", None)
    state.pop("git_unclear_write", None)
    state.pop("git_disputed", None)
    if (
        not state.get("role_id")
        or not state.get("org_id")
        or _snapshot_key(state.get("git_baseline")) is None
    ):
        return
    scope = [_path(path, allow_directory=True) for path in assigned or []]
    if scope and all(scope) and ("edit-code" not in (state.get("forbidden") or []) or state.get("docs_only")):
        state["git_writer"] = {"paths": scope}


def _index(snapshot: dict[str, Any]) -> object:
    # Studio's passive snapshots name this field differently.
    return snapshot.get("worktree_index", snapshot.get("index"))


def _snapshot_key(snapshot: dict[str, Any] | None) -> tuple[str, str, str] | None:
    if not isinstance(snapshot, dict):
        return None
    root, head, branch = (snapshot.get(field) for field in ("worktree_root", "head_sha", "branch"))
    if (
        isinstance(root, str) and root and isinstance(head, str) and _HASH.fullmatch(head)
        and (branch is None or isinstance(branch, str))
        and isinstance(snapshot.get("dirty"), dict) and isinstance(_index(snapshot), dict)
    ):
        return root, head, branch or ""
    return None


def _file_state(snapshot: dict[str, Any], path: str) -> str | None:
    return _checked_file_state(snapshot["dirty"].get(path), _index(snapshot).get(path))


def _checked_file_state(digest: object, index: object) -> str | None:
    if digest is None and index is None:
        return "[null,null]"
    if (
        isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
        and isinstance(index, list)
        and (
            index == ["??"]
            or (
                len(index) == 2 and isinstance(index[1], str) and _REGULAR_INDEX_ENTRY.fullmatch(index[1])
                and isinstance(index[0], str) and re.fullmatch(r"[ MA]{2}", index[0])
            )
        )
    ):
        return json.dumps((digest, index), separators=(",", ":"))
    return None


def _valid_receipt_state(raw: object) -> bool:
    if not isinstance(raw, str) or len(raw) > 256:
        return False
    try:
        fields = json.loads(raw)
    except ValueError:
        return False
    return isinstance(fields, list) and len(fields) == 2 and _checked_file_state(*fields) == raw


def _regular_path(root: str, path: str) -> bool:
    try:
        return inspect_broker_path(Path(root), path)
    except (OSError, ValueError):
        return False


def explicit_writes(actions: list[str]) -> list[str]:
    """Return only resources from explicitly named write actions."""
    resources = []
    for action in actions:
        verb, *resource = action.split(maxsplit=1)
        path = resource[0] if resource else ""
        verb = verb.lower()
        if verb in _WRITE_ACTIONS or (verb in {"edit", "write"} and len(path.split()) <= 1):
            resources.append(path)
    return resources


def has_unclear_write(resources: list[str], root: object, listed: list[str]) -> bool:
    """Return True if a session reports a write, but not a file or folder that can be found.

    Listed files are those that the project's tools write. Another path to one of them can't be told apart by its text.
    """
    top = Path(str(root or ""))
    names = {part for path in listed for part in same_file_name(path).split("/")} | {same_file_name(top.name)}

    def clear(name: str) -> bool:
        if re.search(r"~\d", name):
            return False  # A short Windows name can stand for any file.
        declared = declared_paths([name], root)
        name = _clean(name)
        if re.match(r"/|\\|[A-Za-z]:|\.\.[/\\]", name):
            return bool(declared) or same_file_name(name).rsplit("/", 1)[-1] not in names
        for path in declared:
            target = top / path
            try:
                if path == _WHOLE_PROJECT or target.exists() or ("/" in path and target.parent.is_dir()):
                    return True
            except (OSError, ValueError):
                continue
        return False

    def found(part: str) -> bool:
        # A report can name several files. One that can be found says nothing about the others.
        try:
            if len(part.split()) < 2 or (top / _clean(part)).exists() and clear(part):
                return clear(part)
        except (OSError, ValueError):
            return False
        named = [word for word in part.split() if re.search(r"[/\\.]", word)]
        return bool(named) and all(map(clear, named))

    return not all(
        any(parts := [part for part in re.split(r"[,;]", resource) if part.strip()]) and all(map(found, parts))
        for resource in resources
    )


def remember_writes(state: dict[str, Any], resources: list[str]) -> dict[str, Any]:
    """Keep what a session reports writing until its next step. Return the fields that changed."""
    root = (state.get("git_baseline") or {}).get("worktree_root")
    earlier = state.get("git_declared_writes") or []
    found = {}
    if (writes := sorted({*earlier, *declared_paths(resources, root)})) != earlier:
        found["git_declared_writes"] = writes
    if not state.get("git_unclear_write") and has_unclear_write(resources, root, state.get("tool_written_files") or []):
        found["git_unclear_write"] = True
    state.update(found)
    return found


_WHOLE_PROJECT = "*"


def _clean(name: str) -> str:
    quotes = " ,;`'\""
    return re.sub(r"^(?:file://|path=)|(?::\d+)+$", "", name.strip(quotes)).strip(quotes)


def declared_paths(resources: list[str], root: object) -> list[str]:
    """Return the project paths and folders that a session reports writing, however it writes them.

    A path too many only keeps this session responsible for it. A path that can't be placed covers the whole project.
    """
    top = str(root or "").replace("\\", "/").rstrip("/")
    found = set()
    for resource in filter(None, (item.strip() for item in resources)):
        names = {resource, *re.split(r"[,;]\s*", resource), *(part for part in resource.split() if re.search(r"[/\\.]", part))}
        for name in names:
            name = _clean(name).replace("\\", "/")
            if not name:
                continue
            absolute = name.startswith("/") or re.match(r"[A-Za-z]:", name) is not None
            path = posixpath.normpath(name)
            if path.startswith("../") and top:
                absolute, path = True, posixpath.normpath(f"{top}/{name}")
                name = path
            if absolute:
                if top and (path + "/").casefold().startswith(top.casefold() + "/"):
                    path = path[len(top):].lstrip("/") or "."
                elif name.startswith("/") == top.startswith("/"):
                    continue  # Another folder on this computer.
                else:
                    path = "."
            if path == ".." or path.startswith("../"):
                continue
            found.add(_WHOLE_PROJECT if path == "." else path)
    return sorted(found)


def _claimed_paths(resources: list[str], root: str, scope: list[str], changed: list[str]) -> set[str]:
    if not resources:
        return set()
    claimed = set()
    for resource in resources:
        if not resource:
            if len(changed) == len(scope) == 1 and changed[0] == scope[0]:
                claimed.add(changed[0])
            continue
        target = Path(resource)
        if target.is_absolute():
            try:
                resource = target.relative_to(root).as_posix()
            except ValueError:
                continue
        if path := _path(resource):
            claimed.add(path)
    return claimed


def writer_receipts(
    state: dict[str, Any], current: dict[str, Any] | None, changed: list[str],
    resources: list[str], *, verified: bool,
) -> list[tuple[str, str, str, str, str, str, str]]:
    """Advance the writer's private checkpoint and return newly witnessed path changes."""
    writer = state.get("git_writer")
    if not writer:
        return []
    before = writer.get("checkpoint", state.get("git_baseline"))
    initial, latest = _snapshot_key(before), _snapshot_key(current)
    # A worktree report cannot establish which session created a commit.
    if initial is None or latest is None or initial != latest:
        state.pop("git_writer", None)
        return []
    if verified and current != before:
        writer["checkpoint"] = current
    if not verified or state.get("completed") or not state.get("role_id"):
        return []

    root, head, branch = latest
    scope = writer["paths"]
    changed = [path for path in changed if _path(path) == path and path_allowed(path, scope, literal=True)]
    claimed = _claimed_paths(resources, root, scope, changed)
    receipts = []
    for path in changed:
        if path not in claimed:
            continue
        before_file, after_file = _file_state(before, path), _file_state(current, path)
        if before_file is None or after_file is None or before_file == after_file:
            continue
        if not _regular_path(root, path):
            continue
        receipts.append((root, branch, path, head, head, before_file, after_file))
    return receipts


def publish(
    data: Path, state: dict[str, Any], observed_at: float,
    receipts: list[tuple[str, str, str, str, str, str, str]], *, session: str,
) -> bool:
    """Extend the bounded local history for these paths in one transaction."""
    if not receipts:
        return True
    try:
        data = data.resolve()
        with closing(sqlite3.connect(data / _DATABASE)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS path_writes (
                    data_dir TEXT NOT NULL, org TEXT NOT NULL, root TEXT NOT NULL,
                    branch TEXT NOT NULL, path TEXT NOT NULL, before_head TEXT NOT NULL,
                    after_head TEXT NOT NULL, before_file TEXT NOT NULL, after_file TEXT NOT NULL,
                    session TEXT NOT NULL, observed_at REAL NOT NULL,
                    PRIMARY KEY (data_dir, org, root, path, observed_at)
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS path_writes_by_time ON path_writes(observed_at)")
            write_rows = [
                {
                    "data": str(data), "org": state["org_id"], "root": root, "branch": branch,
                    "path": path, "before_head": before_head, "after_head": after_head,
                    "before_file": before_file, "after_file": after_file, "session": session,
                    "observed_at": observed_at, "offset": _RECEIPT_LIMIT - 1,
                }
                for root, branch, path, before_head, after_head, before_file, after_file in receipts
            ]
            db.executemany("""
                INSERT INTO path_writes
                SELECT :data, :org, :root, :branch, :path, :before_head, :after_head,
                    :before_file, :after_file, :session, :observed_at
                WHERE :observed_at > coalesce((
                    SELECT max(observed_at) FROM path_writes
                    WHERE data_dir = :data AND org = :org AND root = :root AND path = :path
                ), 0)
            """, write_rows)
            db.executemany("""
                DELETE FROM path_writes
                WHERE data_dir = :data AND org = :org AND root = :root AND path = :path
                    AND observed_at < (
                        SELECT observed_at FROM path_writes
                        WHERE data_dir = :data AND org = :org AND root = :root AND path = :path
                        ORDER BY observed_at DESC LIMIT 1 OFFSET :offset
                    )
            """, write_rows)
            db.execute("""
                DELETE FROM path_writes
                WHERE (observed_at, rowid) < (
                    SELECT observed_at, rowid FROM path_writes
                    ORDER BY observed_at DESC, rowid DESC LIMIT 1 OFFSET ?
                )
            """, (_TOTAL_RECEIPT_LIMIT - 1,))
        return True
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        return False


def _content(file_state: str) -> object:
    """Return the content hash of a saved file state, without its Git index entry."""
    try:
        return json.loads(file_state)[0]
    except (ValueError, TypeError, IndexError, KeyError):
        return file_state


def _matches_history(
    history: list[tuple[Any, ...]], scope: tuple[str, str, str], before: str, after: str, *,
    session: str, started: float, now: float, disputed: list[object],
) -> bool:
    previous_time = now
    for branch, before_head, after_head, before_file, after_file, writer, observed_at in history:
        if (
            (branch, before_head, after_head) != scope or after_file != after
            or _content(after_file) in disputed or before_file == after_file or not _valid_receipt_state(before_file)
            or not isinstance(writer, str) or not writer or writer == session
            or type(observed_at) not in (float, int) or not started < observed_at < previous_time
        ):
            return False
        if before_file == before:
            return True
        after = before_file
        previous_time = observed_at
    return False


def attributed_paths(
    data: Path, state: dict[str, Any], current: dict[str, Any], changed: list[str], *, session: str,
) -> set[str]:
    baseline = state.get("git_baseline")
    initial, latest = _snapshot_key(baseline), _snapshot_key(current)
    started = state.get("git_attribution_started_at")
    now = time.time()
    if (
        not changed or initial is None or latest is None or initial != latest
        or type(started) not in (float, int) or not 0 < started < now
        or not isinstance(state.get("org_id"), str)
    ):
        return set()
    root, head, branch = latest
    covered = set()
    try:
        data = data.resolve()
        path = data / _DATABASE
        if not path.is_file():
            return set()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for path in changed:
                if _path(path) != path:
                    continue
                before_file, after_file = _file_state(baseline, path), _file_state(current, path)
                if before_file is None or after_file is None:
                    continue
                history = db.execute("""
                    SELECT branch, before_head, after_head, before_file, after_file, session, observed_at
                    FROM path_writes WHERE data_dir = ? AND org = ? AND root = ? AND path = ?
                    ORDER BY observed_at DESC LIMIT ?
                """, (str(data), state["org_id"], root, path, _RECEIPT_LIMIT)).fetchall()
                if _matches_history(
                    history, (branch, head, head), before_file, after_file,
                    session=session, started=started, now=now, disputed=state.get("git_disputed", {}).get(path, []),
                ) and _regular_path(root, path):
                    covered.add(path)
                elif _content(after_file) not in (_content(history[0][4]) if history else after_file, _content(before_file)) and any(
                    row[5] != session and (row[6] > started or _content(row[4]) == _content(before_file)) for row in history
                ):
                    # Someone changed the file after its writer recorded it. If the writer now only repeats its record,
                    # that must not explain a change that this session has already been asked about.
                    seen = state.setdefault("git_disputed", {}).setdefault(path, [])
                    if _content(after_file) not in seen:
                        seen.append(_content(after_file))
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        return set()
    return covered
