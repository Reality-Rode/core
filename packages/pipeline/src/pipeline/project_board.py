"""Projects and features worked out from an organization's records, plus the owner's choices.

Records are only read. The choices live in <data>/project-board/board.json, and
index-cache.json beside it keeps the few facts needed from each record so large
files are parsed once. Saved images, video and samples come from showcase.py's index.
"""
from __future__ import annotations

import argparse
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
import uuid
from typing import Any, BinaryIO

from .authoring import _atomic_write_text
from .chat_signals import APPS, CONFIRMED, KEEP_SECONDS, NAMES, entry_name, repository_id, words
from .dashboard_export import _session_rank, discover_data_dirs, normalize_missing_usage_run, split_run_id
from .local_paths import PATHS as _PATHS, git_folders, private as _private, unprintable, visible
from .needs_you import chat_source, proposal_source, run_source, stop_row
from .operator_store import _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
from .records_location import orgs_root, record_root
from .redaction import redact_text
from .session_hook import _safe_session_filename
from .session_management import _read_snapshot, _session_lock
from .workflow_controller import STORE_FILENAME

_FOLDER = "project-board"
PREVIEWS = "previews"
MEDIA_EXTENSIONS = {"png": "image", "jpg": "image", "webp": "image", "gif": "image",
                    "mp4": "video", "mov": "video", "webm": "video", "sample": "sample"}
_PREVIEWS_SHOWN = 60
_MAX_FILE_BYTES = 32 * 1024 * 1024
_MAX_LINE_BYTES = 4 * 1024 * 1024
_MAX_NAME_BYTES = 4096
_REFRESH_SECONDS = 60
_MAYBE_SECONDS = 24 * 3600
_MAYBE_SHOWN = 20
_CACHE_WRITE_SECONDS = 30
# A first read can outlast the server's patience, so progress is saved along the way.
_CHECKPOINT_SECONDS = 10
# Virus scanners make the first open of a file slow. Waiting for several at once is much faster.
_READERS = 8
# A first read stops after this long and reports progress, so no request can outlast the server's timeout.
_BUDGET_SECONDS = 5
_GIT_SECONDS = 10
_GIT_RETRY_SECONDS = 600
_PARSE_ATTEMPTS = 3
# A save carries up to 64 KiB of JSON from the dashboard.
_REQUEST_LIMIT = 128 * 1024
_UNREADABLE = "The saved board file can't be read. Restore or remove project-board/board.json."
_CHANGED = "The board changed. Refresh and try again."
_NOT_READ = "Your records are still being read. Try again in a moment."
_PRIVATE_NAME = "Names can't contain passwords, keys or file paths."
_SAVE_FAILED = "Could not save the board. Refresh and try again."

_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_FEATURE_ID = re.compile(r"f-[0-9a-f]{20}")
_PROJECT_ID = re.compile(r"p-[0-9a-f]{20}")
_ITEM_ID = re.compile(r"i-[0-9a-f]{20}")


class BoardError(ValueError):
    """A refusal whose message is safe to show."""


class BoardUnreadable(BoardError):
    pass


class StillReading(Exception):
    """A first read used up its time. The next request continues it."""

    def __init__(self, done: int, total: int):
        super().__init__(done, total)
        self.done, self.total = done, total


def _id(prefix: str, value: str) -> str:
    return prefix + hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:20]


def _text(value: object, limit: int = 160) -> str:
    if not isinstance(value, str):
        return ""
    text = visible(value[:4000].encode("utf-8", "replace").decode("utf-8"))
    text = _PATHS.sub("[path]", redact_text(text))
    text = " ".join("".join(c if unicodedata.category(c) != "Cc" else " " for c in text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _raw(value: object) -> str | None:
    """Keep an identifier or path from a record only if it is a reasonably sized string."""
    return value if isinstance(value, str) and 0 < len(value) <= 2048 else None


def _time(value: object) -> str | None:
    try:
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value[:64])
            parsed = parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
        elif type(value) in (int, float) and math.isfinite(value) and 0 < value < 1e11:
            parsed = datetime.fromtimestamp(value, UTC)
        else:
            return None
    except (ValueError, OverflowError, OSError):
        return None
    return parsed.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if parsed.year >= 1970 else None


def _latest(*values: str | None) -> str | None:
    return max((v for v in values if v), default=None)


def _earliest(*values: str | None) -> str | None:
    return min((v for v in values if v), default=None)


def _result(passed: str | None, failed: str | None) -> dict | None:
    if failed and (not passed or failed >= passed):
        return {"outcome": "failed", "at": failed}
    return {"outcome": "passed", "at": passed} if passed else None


# Record facts


def _exact(value: object) -> str | None:
    """An identifier as recorded, which links and shield dismissals need, unless it holds something private."""
    return value if _raw(value) and not _private(value) else _text(value) or None


def _stop_facts(row: dict | bool | None) -> dict | bool | None:
    if not row:
        return row  # False marks a stop that can't be made out.
    limits = {key: row[key] if type(row[key]) is int else 0 for key in ("token_warn", "token_limit")}
    return {
        "session_id": _exact(row["session_id"]) or "", "workflow_id": _exact(row["workflow_id"]) or "",
        "role_id": _exact(row["role_id"]) or "", "team_id": _exact(row["team_id"]),
        "updated_at": _exact(row["updated_at"]) or "", "reason": _text(row["reason"], 300),
        "context_tokens": row["context_tokens"], **limits, "since": _time(row["since"]),
    }


def _saved_feature(value: object) -> dict | None:
    if (isinstance(value, dict) and value.keys() == {"id", "name"}
            and isinstance(value["id"], str) and _FEATURE_ID.fullmatch(value["id"])
            and _shown_name(value["name"]).strip() and value["name"] == value["name"].strip()):
        return value
    return None


def _session_facts(raw: object, stem: str, org_id: str, mtime_ns: int) -> dict | None:
    if not isinstance(raw, dict) or raw.get("org_id", "default") != org_id:
        return None
    sid = _raw(raw.get("session_id") or stem)
    if sid is None:
        return None
    baseline = raw.get("git_baseline") if isinstance(raw.get("git_baseline"), dict) else {}
    history = raw.get("rework_history") if isinstance(raw.get("rework_history"), list) else []
    updated = _time(raw.get("updated_at")) or _time(mtime_ns / 1e9)
    sha = baseline.get("head_sha")
    return {
        "saved_feature": _saved_feature(raw.get("feature")),
        "sid": sid, "experiment": bool(raw.get("experiment_id")), "title": _text(raw.get("task"), 90),
        "ended": bool(raw.get("completed") or raw.get("cancelled")),
        "run": _raw(raw.get("workflow_run_id")), "role": _raw(raw.get("role_id")),
        "workflow": _raw(raw.get("workflow_id")), "provider": _raw(raw.get("provider")),
        "updated": updated, "created": _earliest(_time(raw.get("admitted_at")), updated),
        "sent_back": _latest(*(_time(entry.get("ts")) for entry in history if isinstance(entry, dict))),
        "root": _raw(baseline.get("worktree_root")),
        "sha": sha if isinstance(sha, str) and _SHA.fullmatch(sha) else None,
        "turn": raw.get("turn") if type(raw.get("turn")) is int else 0,
        "step": raw.get("step") if type(raw.get("step")) is int else -1,
        "stop": _stop_facts(stop_row(raw)),
    }


_TEXT, _OPTIONAL = (str,), (str, type(None))
_SESSION_FIELDS = {
    "sid": _TEXT, "experiment": (bool,), "ended": (bool,), "title": _TEXT, "run": _OPTIONAL, "role": _OPTIONAL,
    "workflow": _OPTIONAL, "provider": _OPTIONAL, "updated": _TEXT, "created": _OPTIONAL,
    "sent_back": _OPTIONAL, "root": _OPTIONAL, "sha": _OPTIONAL, "turn": (int,), "step": (int,),
    "saved_feature": (dict, type(None)), "stop": (dict, bool, type(None)),
}
_STOP_FIELDS = {
    "session_id": _TEXT, "workflow_id": _TEXT, "role_id": _TEXT, "team_id": _OPTIONAL, "updated_at": _TEXT,
    "reason": _TEXT, "context_tokens": (int, type(None)), "token_warn": (int,), "token_limit": (int,),
    "since": _OPTIONAL,
}
_NAME_FIELDS = {"schema": (int,), "session": _TEXT, "app": _TEXT, "title": _OPTIONAL, "name": _OPTIONAL,
                "branch": _OPTIONAL, "repository": _OPTIONAL}
_RUN_FIELDS = {"passed": _OPTIONAL, "failed": _OPTIONAL, "first": _TEXT, "last": _TEXT}


def _valid_fields(value: object, fields: dict) -> bool:
    return (isinstance(value, dict) and value.keys() == fields.keys()
            and all(type(value[key]) in types for key, types in fields.items()))


def _valid_session_facts(facts: object) -> bool:
    return (_valid_fields(facts, _SESSION_FIELDS) and (facts["sha"] is None or bool(_SHA.fullmatch(facts["sha"])))
            and (facts["saved_feature"] is None or _saved_feature(facts["saved_feature"]) is not None)
            and (not facts["stop"] or _valid_fields(facts["stop"], _STOP_FIELDS)))


def _valid_run_facts(runs: object) -> bool:
    return isinstance(runs, dict) and all(_valid_fields(seen, _RUN_FIELDS) for seen in runs.values())


def _name_facts(payload: bytes, stem: str) -> dict | None:
    """What a chat is called and the branch it works on. The file is not trusted to be clean."""
    try:
        entry = json.loads(payload)
        if not _valid_fields(entry, _NAME_FIELDS) or entry["schema"] != 1 or entry_name(entry["session"]) != stem:
            return None
    except (ValueError, RecursionError):
        return None
    title, name = (None if _private(entry[key] or "") else _text(entry[key], 90) or None for key in ("title", "name"))
    branch, repository = entry["branch"], entry["repository"]
    known = _raw(branch) and not unprintable(branch) and not _private(branch) and _PROJECT_ID.fullmatch(repository or "")
    return {"session": entry["session"], "title": title or name, "branch": (repository, branch) if known else None}


# What the hooks call a session or an agent until something better is known.
_SESSION_TITLES = {f"{app} session".casefold(): app for key, app in APPS.items() if key != "other"}
_AGENT_TITLES = tuple(f"{app} agent: " for key, app in APPS.items() if key != "other")


def _chat_title(facts: dict, named: dict | None) -> tuple[str, bool]:
    """A session's title, and whether it says nothing about the work."""
    if named and named["title"]:
        return named["title"], False
    if (app := _SESSION_TITLES.get(facts["title"].casefold())):
        role = _text(facts["role"]).removeprefix("role-").replace("-", " ")
        return f"{app} chat ({role})" if role else f"{app} chat", True
    return facts["title"], facts["title"].startswith(_AGENT_TITLES)


def _run_log_facts(payload: bytes, org_id: str) -> dict:
    """Reduce a run log to each session's newest pass, newest failure and activity range."""
    runs: dict[str, dict] = {}
    for line in payload.split(b"\n"):
        if not line.strip() or len(line) > _MAX_LINE_BYTES:
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("org_id", "default") != org_id or row.get("experiment_id"):
                continue
            session, turn = split_run_id(str(row.get("id") or ""))
            at = _time(row.get("timestamp"))
            if session is None or turn is None or at is None:
                continue
            row = normalize_missing_usage_run(row)
        except (ValueError, TypeError, AttributeError, RecursionError):
            continue
        outcome = row.get("outcome")
        if outcome is None and isinstance(row.get("passed"), bool):
            outcome = "passed" if row["passed"] else "failed"
        seen = runs.setdefault(session, {"passed": None, "failed": None, "first": at, "last": at})
        seen["first"], seen["last"] = _earliest(seen["first"], at), _latest(seen["last"], at)
        if outcome in ("passed", "failed"):
            seen[outcome] = _latest(seen[outcome], at)
    return runs


def _store_facts(path: Path, org_id: str) -> dict:
    """Read managed runs at one snapshot. Task text is never read."""
    runs, compatibility = [], set()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        for run_id, state in db.execute("SELECT run_id, state FROM runs WHERE organization_id = ?", (org_id,)):
            if not isinstance(run_id, str):
                continue
            run = json.loads(state)
            compatibility.add(run_id)
            for (snapshot,) in db.execute("SELECT snapshot FROM assignments WHERE run_id = ?", (run_id,)):
                compatibility.add(str(json.loads(snapshot).get("session_id")))
            events = [json.loads(record) for (record,) in
                      db.execute("SELECT record FROM events WHERE run_id = ?", (run_id,))]
            times = [t for t in (_time(event.get("timestamp")) for event in events) if t]
            updated = max(times, default=None)
            status = run.get("status")
            runs.append({
                "run": run_id, "version": run.get("version", 0), "experiment": bool(run.get("experiment_id")),
                "workflow": _raw(run.get("workflow_id")), "root": _raw(run.get("repository_id")),
                "created": min(times, default=None), "updated": updated,
                "passed": updated if status == "complete" else None,
                "failed": updated if status == "hook_failed" else None,
                "sent_back": _latest(*(_time(e.get("timestamp")) for e in events if e.get("type") == "rejected")),
            })
    return {"runs": runs, "compatibility": compatibility}


def _snapshots(paths: list[str], stop=lambda started: False):
    """Yield each file's snapshot, or the error from reading it, in the order given.

    No more reads start once stop says so, but those already started are still yielded.
    """
    def read(path: str):
        try:
            return _read_snapshot(Path(path)) if path else None
        except (OSError, ValueError) as exc:
            return exc

    if len(paths) <= _READERS:
        yield from map(read, paths)
        return
    with ThreadPoolExecutor(_READERS) as pool:
        ahead: deque = deque()
        for started, path in enumerate(paths):
            if stop(started):
                break
            ahead.append(pool.submit(read, path))
            if len(ahead) > _READERS:  # Only a few files' contents are held at once.
                yield ahead.popleft().result()
        while ahead:
            yield ahead.popleft().result()


# Git repositories


def _common_dir(root: str) -> Path | None:
    """Find a checkout's Git common directory by reading files only."""
    found = git_folders(root)
    return found and found[1]


def _commits_in(common: Path, shas: list[str]) -> set[str] | None:
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="")
    try:
        done = subprocess.run(
            ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false",
             f"--git-dir={common}", "cat-file", "--batch-check"],
            input="".join(sha + "\n" for sha in shas).encode(), env=env, capture_output=True,
            timeout=_GIT_SECONDS, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    return {parts[0] for line in done.stdout.decode("ascii", "replace").splitlines()
            if len(parts := line.split()) == 3 and parts[1] == "commit"}


def _repository(common: Path) -> tuple[str, str]:
    if common.name == ".git":
        name = common.parent.name
    else:
        name = common.name.removesuffix(".git")
    return repository_id(common), _text(name, 90) or "Unknown project"


def _folder_project(root: str | None) -> tuple[str, str]:
    if not root:
        return _id("p-", "unknown"), "Unknown project"
    windows = bool(re.match(r"[A-Za-z]:|\\\\", root))
    pure = PureWindowsPath(root) if windows else PurePosixPath(root)
    key = pure.as_posix().casefold() if windows else pure.as_posix()
    return _id("p-", "dir:" + key), _text(pure.name, 90) or "Unknown project"


# Owner choices


_BOARD_MAPS = ("names", "projects", "moves", "merged", "done")


def _board_path(data: Path, name: str, inside: str = _FOLDER) -> Path:
    folder = data / inside
    if os.path.lexists(folder):
        _stat(folder, directory=True)
    if folder.resolve() != data.resolve() / inside:
        raise ValueError("Invalid project board location")
    return folder / name


def _save_text(path: Path, text: str) -> None:
    for attempt in range(20):
        try:
            return _atomic_write_text(path, text)
        except PermissionError:
            # Windows refuses the replacement while a reader has the file open.
            if attempt == 19:
                raise
            time.sleep(0.05)


def _empty_board() -> dict:
    return {"schema": 1, "revision": 0, **{key: {} for key in _BOARD_MAPS}}


def _load_board(data: Path) -> dict:
    try:
        path = _board_path(data, "board.json")
        if not os.path.lexists(path):
            return _empty_board()
        snapshot = _read_snapshot(path)
        if snapshot is None:
            raise ValueError("Not a regular file")
        board = json.loads(snapshot[1].decode("utf-8"))
        if (board["schema"] != 1 or type(board["revision"]) is not int or set(board) != {
                "schema", "revision", *_BOARD_MAPS}):
            raise ValueError("Unknown board format")
        # Identifiers reach replies, so a hand-edited file must not put other text in them.
        shapes = {"names": (_FEATURE_ID, None), "projects": (_PROJECT_ID, None), "moves": (_ITEM_ID, _FEATURE_ID),
                  "merged": (_FEATURE_ID, _FEATURE_ID), "done": (_FEATURE_ID, None)}
        for key, (id_shape, value_shape) in shapes.items():
            for name, value in board[key].items():
                if not id_shape.fullmatch(name):
                    raise ValueError("Invalid board entry")
                if value is None and key == "moves":
                    continue
                if not isinstance(value, str) or value_shape and not value_shape.fullmatch(value):
                    raise ValueError("Invalid board entry")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise BoardUnreadable(_UNREADABLE) from None
    return board


def _merge_root(merged: dict, feature: str | None) -> str | None:
    seen = set()
    while feature in merged and feature not in seen:
        seen.add(feature)
        feature = merged[feature]
    return feature


def _merge_roots(merged: dict) -> dict:
    """Each merged feature's final target, following every link only once."""
    roots: dict[str, str] = {}
    for start in merged:
        chain: dict[str, None] = {}
        feature = start
        while feature in merged and feature not in roots and feature not in chain:
            chain[feature] = None
            feature = merged[feature]
        roots.update(dict.fromkeys(chain, roots.get(feature, feature)))
    return roots


def _feature_of_run(run: str) -> str:
    return _id("f-", "run:" + run)


def _feature_of_branch(branch: tuple[str, str]) -> str:
    return _id("f-", "branch:" + ":".join(branch))


def _follow_branches(records: list[dict]) -> None:
    """Give each session the branch it works on. One without its own follows its run's latest at that time."""
    runs: dict[str, list[tuple]] = {}
    for record in sorted(records, key=lambda r: (r["created"] or "", r["key"])):
        if record["run"] and record["branch"]:
            runs.setdefault(record["run"], []).append((record["created"] or "", record["branch"]))
    for record in records:
        if record["branch"] is None and (known := runs.get(record["run"])):
            earlier = [branch for created, branch in known if created <= (record["created"] or "")]
            record["branch"] = earlier[-1] if earlier else known[0][1]


def _chosen(board: dict) -> set[str]:
    """Every feature that a choice of the owner refers to."""
    return {fid for fid in (*board["names"], *board["done"], *board["merged"], *board["merged"].values(),
                            *board["moves"].values()) if fid}


def _home(record: dict, chosen: set[str]) -> str | None:
    """The feature a record belongs to by itself. A run the owner made a choice about stays where it was."""
    if saved := record.get("saved_feature"):
        return saved["id"]
    own = _feature_of_run(record["run"]) if record["run"] else None
    if record["branch"] is None or own in chosen:
        return own
    return _feature_of_branch(record["branch"])


# Saved images, video and samples


_PREVIEW_FIELDS = {
    "id": _TEXT, "session": _TEXT, "run": _OPTIONAL, "source": _TEXT, "name": _TEXT, "title": _OPTIONAL,
    "kind": _TEXT, "pinned": (bool,), "versions": (list,),
}
_SIZE = (int, type(None))
_VERSION_FIELDS = {
    "sha": _TEXT, "ext": _TEXT, "size": (int,), "width": _SIZE, "height": _SIZE, "at": _TEXT, "thumb": (bool,),
    "stored": (bool,), "reason": _OPTIONAL, "session": _TEXT, "run": _OPTIONAL, "also": (list,), "mtime": (int,),
}


def empty_previews() -> dict:
    return {"schema": 1, "revision": 0, "id": "", "previous": "", "items": [], "settings": {"excluded_folders": []},
            "removed": [], "more": {}}


def parse_previews(payload: bytes) -> dict:
    """The previews index, checked because names from it reach replies and file paths."""
    def texts(values: object) -> bool:
        return isinstance(values, list) and all(isinstance(value, str) for value in values)

    index = json.loads(payload)
    index.setdefault("id", "")
    index.setdefault("previous", "")
    if (index["schema"] != 1 or index.keys() != empty_previews().keys() or not texts(index["removed"])
            or not texts(index["settings"]["excluded_folders"]) or not type(index["revision"]) is int
            or not isinstance(index["id"], str) or not isinstance(index["previous"], str)
            or not isinstance(index["items"], list) or not isinstance(index["more"], dict)
            or any(type(count) is not int for count in index["more"].values())):
        raise ValueError("Unknown previews format")
    for item in index["items"]:
        if (not _valid_fields(item, _PREVIEW_FIELDS) or not re.fullmatch(r"v-[0-9a-f]{20}", item["id"])
                or item["source"] not in ("shared", "auto") or not item["versions"]
                # Samples can run, so only a deliberate share may bring one.
                or item["kind"] == "sample" and item["source"] != "shared"):
            raise ValueError("Invalid preview")
        for version in item["versions"]:
            if (not _valid_fields(version, _VERSION_FIELDS) or not re.fullmatch(r"[0-9a-f]{64}", version["sha"])
                    or MEDIA_EXTENSIONS.get(version["ext"]) != item["kind"] or not _time(version["at"])
                    or version["reason"] not in (None, "too_large", "no_space", "missing")
                    or not texts(version["also"])):
                raise ValueError("Invalid preview version")
        item["name"], item["title"] = _exact(item["name"]) or "file", _text(item["title"], 300) or None
    return index


def media_names(version: dict) -> list[str]:
    """The saved files of one version."""
    return [f"{version['sha']}.{version['ext']}"] * version["stored"] + [
        f"{version['sha']}.thumb.webp"] * version["thumb"]


def _place_previews(items: list[dict], records: list[dict]) -> dict[str, list[tuple]]:
    """Under each feature or project, the items its sessions made, with its newest version of each."""
    homes = {r["sid"]: (r["feature"] or r["project"][0], r["title"]) for r in records if r["sid"]}
    placed: dict[str, list[tuple]] = {}
    for item in items:
        newest = {}
        for version in item["versions"]:
            for sid in (version["session"], *version["also"]):
                if sid in homes:
                    newest[homes[sid][0]] = (item, version, homes[sid][1])
        for home, entry in newest.items():
            placed.setdefault(home, []).append(entry)
    for entries in placed.values():
        entries.sort(key=lambda e: (e[0]["pinned"], e[0]["source"] == "shared", e[1]["at"], e[0]["id"]), reverse=True)
    return placed


def _cover(entries: list[tuple]) -> dict | None:
    return next(({"id": item["id"], "sha": version["sha"], "kind": item["kind"]}
                 for item, version, _title in entries if version["thumb"]), None)


# Index


class Board:
    """One organization's records, re-read only where a file changed."""

    def __init__(self, org: OrgPaths, *, write_cache: bool = False):
        self.org = org
        self.write_cache = write_cache
        self.files: dict[str, tuple[int, int, Any]] | None = None
        self.stores: dict[str, tuple[tuple, dict]] = {}
        self.dirs: tuple[float, list[Path]] | None = None
        self.contains: dict[tuple[Path, str], bool] = {}
        self.git_retry_at = 0.0
        self.unparsed: dict[str, tuple[int, int, int]] = {}
        self.built: tuple[tuple, float, dict] | None = None
        self.has_board = False
        self.restarted = False  # The cache was dropped once and no build has succeeded since.
        # Files that failed or were put off, oldest attempt first. Reading them again is time limited.
        self.pending: dict[str, tuple[int, int]] = {}
        self.tried: set[str] = set()  # Files already read by an unfinished first read.
        self.checkpoint_at: float | None = None
        self.unsaved = False
        self.saved_at: float | None = None
        self.unread: set[str] = set()
        self.own: set[str] = set()
        self.runs, self.proposals, self.chats = run_source(), proposal_source(), chat_source(self.data_dirs)
        self.named: dict[str, tuple[tuple, dict | None]] = {}
        self.saved: tuple[tuple, dict, str] = ((), empty_previews(), "")

    def data_dirs(self) -> list[Path]:
        if self.dirs and time.monotonic() - self.dirs[0] < _REFRESH_SECONDS:
            return self.dirs[1]
        if self.org.org_id != "default" or self.org.data_dir != record_root(self.org.code_root) / "data":
            found = [self.org.data_dir]
        else:
            named = orgs_root(self.org.code_root)
            found = [d for d in discover_data_dirs(self.org.code_root)
                     if d.parts[-2:] != ("experiments", "sessions") and not d.resolve().is_relative_to(named)]
        self.dirs = (time.monotonic(), found)
        data = self.org.data_dir.resolve()
        self.own = {str(d / "role-sessions") for d in found if d.resolve() == data}
        return found

    def scan(self) -> tuple[list[tuple[str, str, int, int]], list[tuple[str, tuple]]]:
        files, stores = [], []
        for data in self.data_dirs():
            sessions = data / "role-sessions"
            try:
                if sessions.resolve() == data.resolve() / "role-sessions":
                    with os.scandir(sessions) as entries:
                        for entry in entries:
                            if entry.name.endswith(".json") and entry.is_file(follow_symlinks=False):
                                info = entry.stat(follow_symlinks=False)
                                files.append(("session", entry.path, info.st_mtime_ns, info.st_size))
            except OSError:
                pass
            for kind, name in (("runs", "role-runs.jsonl"), ("store", STORE_FILENAME)):
                try:
                    info = _stat(data / name)
                except (OSError, ValueError):
                    continue
                if kind == "runs":
                    files.append((kind, str(data / name), info.st_mtime_ns, info.st_size))
                    continue
                try:
                    wal = os.stat(str(data / name) + "-wal")
                    journal = (wal.st_mtime_ns, wal.st_size)
                except OSError:
                    journal = ()
                stores.append((str(data / name), (info.st_mtime_ns, info.st_size, *journal)))
        return files, stores

    def _load_cache(self) -> dict:
        try:
            snapshot = _read_snapshot(_board_path(self.org.data_dir, "index-cache.json"))
            cache = json.loads(snapshot[1])
            if cache["schema"] != 4 or cache["org"] != self.org.org_id:
                return {}
            files = {}
            for path, (mtime, size, facts) in cache["files"].items():
                valid = (_valid_run_facts(facts) if path.endswith(".jsonl")
                         else facts is None or facts is False or _valid_session_facts(facts))
                if type(mtime) is not int or type(size) is not int or not valid:
                    return {}
                if facts and not path.endswith(".jsonl"):
                    facts["title"] = _text(facts["title"], 90)  # The cache file is not trusted to be clean.
                    facts["stop"] = _stop_facts(facts["stop"])
                files[path] = (mtime, size, facts)
            return files
        except Exception:
            return {}  # Anything unexpected in the cache only costs a re-read.

    def _save_cache(self) -> None:
        if not (self.write_cache and self.unsaved and self.org.data_dir.is_dir()):
            return
        if self.saved_at is not None and time.monotonic() - self.saved_at < _CACHE_WRITE_SECONDS:
            return
        self.saved_at = time.monotonic()
        self._write_cache()

    def _write_cache(self) -> None:
        try:
            _atomic_write_text(_board_path(self.org.data_dir, "index-cache.json"), json.dumps(
                {"schema": 4, "org": self.org.org_id, "files": self.files}, separators=(",", ":")))
            self.unsaved = False
        except (OSError, ValueError):
            pass  # The cache only saves time.

    def refresh(self, files: list, stores: list, deadline: float | None = None,
                retry_deadline: float | None = None) -> bool:
        """Read what changed. False means something should be read again on the next poll."""
        if self.files is None:
            self.files = self._load_cache()
        current, complete = {}, True
        changed, owed = [], []
        for kind, path, mtime, size in files:
            old = self.files.get(path)
            if old and old[:2] == (mtime, size):
                current[path] = old
                self.pending.pop(path, None)
            elif path in self.pending and (self.has_board or self.pending[path] == (mtime, size)):
                owed.append((kind, path, mtime, size, old))
            else:
                changed.append((kind, path, mtime, size, old))
        # Files this first read has not reached come first, so that each request gets further.
        changed.sort(key=lambda entry: entry[1] in self.tried)
        unread = sum(entry[1] not in self.tried for entry in changed)
        retry_from = len(changed)
        if self.has_board:
            order = {path: position for position, path in enumerate(self.pending)}
            changed += sorted(owed, key=lambda entry: order[entry[1]])
        else:
            # What already failed during the first read waits for the board.
            for _kind, path, _mtime, _size, old in owed:
                complete = False
                if old:
                    current[path] = old

        def out_of_time(started: int) -> bool:
            # A few files are always read, so even very slow ones end in a board.
            limit, past = (deadline, started) if started < retry_from else (retry_deadline, started - retry_from)
            return limit is not None and past >= _READERS and time.monotonic() >= limit

        # An empty path stands for a file too large to open.
        wanted = [path if size <= _MAX_FILE_BYTES * (1 if kind == "session" else 16) else ""
                  for kind, path, _mtime, size, _old in changed]
        if self.checkpoint_at is None:
            self.checkpoint_at = time.monotonic() + _CHECKPOINT_SECONDS
        read = 0
        for snapshot in _snapshots(wanted, out_of_time):
            kind, path, mtime, size, old = changed[read]
            read += 1
            if time.monotonic() >= self.checkpoint_at:
                self._checkpoint(current)
            if isinstance(snapshot, Exception):
                complete = False  # Still being written.
                self._put_off(path, mtime, size)
                if old:
                    current[path] = old
                continue
            # False marks a session that can't be read. None is one that belongs elsewhere.
            facts: Any = {} if kind == "runs" else False
            if snapshot is not None:
                if kind == "runs":
                    facts = _run_log_facts(snapshot[1], self.org.org_id)
                else:
                    try:
                        facts = _session_facts(json.loads(snapshot[1].decode("utf-8-sig")),
                                               Path(path).stem, self.org.org_id, mtime)
                    except (ValueError, RecursionError):
                        # Probably half written, so keep what was known. A file that stays broken is accepted.
                        seen = self.unparsed.get(path)
                        attempts = seen[2] + 1 if seen and seen[:2] == (mtime, size) else 1
                        self.unparsed[path] = (mtime, size, attempts)
                        facts = old[2] if old else False
                        if attempts < _PARSE_ATTEMPTS:
                            complete = False
                            self._put_off(path, mtime, size)
                            if old:
                                current[path] = old
                            continue
            current[path] = (mtime, size, facts)
            self.pending.pop(path, None)
            self.unsaved = True
        if read < unread:
            self.tried.update(entry[1] for entry in changed[:read])
            self.files = {**self.files, **current}
            self.unsaved = True
            raise StillReading(len(files) - (unread - read), len(files))
        # Everything has been reached once. What there was no time to read again is put off.
        for _kind, path, mtime, size, old in changed[read:]:
            complete = False
            if path not in self.pending:
                self._put_off(path, mtime, size)
            if old:
                current[path] = old
        self.tried, self.checkpoint_at = set(), None
        self.unsaved = self.unsaved or current.keys() != self.files.keys()
        self.files = current
        # What is put off may have stopped since it was last read.
        self.unread = {path for kind, path, *_ in files
                       if kind == "session" and (path in self.pending or current[path][2] is False)}
        managed = {}
        for path, signature in stores:
            old = self.stores.get(path)
            if old and old[0] == signature:
                managed[path] = old
                continue
            try:
                managed[path] = (signature, _store_facts(Path(path), self.org.org_id))
            except (OSError, ValueError, TypeError, AttributeError, RecursionError, sqlite3.Error):
                complete = False
                if old:
                    managed[path] = old
        self.stores = managed
        return complete

    def _put_off(self, path: str, mtime: int, size: int) -> None:
        self.pending.pop(path, None)
        self.pending[path] = (mtime, size)

    def _checkpoint(self, current: dict) -> None:
        """Keep what has been read so far. Files the cache lacks are simply read, so it may be partial."""
        self.checkpoint_at = time.monotonic() + _CHECKPOINT_SECONDS
        self.files = {**self.files, **current}
        self.unsaved = True
        if self.write_cache and self.org.data_dir.is_dir():
            self._write_cache()
            self.saved_at = None  # Save the finished read without waiting.

    def _commits(self, shas: list[str]) -> tuple[Path | None, set[str]]:
        """Look commits up in the organization's own repository only.

        Git obeys a repository's configuration, so it is never run in one that only a record names.
        """
        common = _common_dir(str(self.org.target_repo_root))
        if common is None:
            return None, set()
        unchecked = [sha for sha in shas if (common, sha) not in self.contains]
        if unchecked and time.monotonic() >= self.git_retry_at:
            found = _commits_in(common, unchecked)
            if found is None:
                self.git_retry_at = time.monotonic() + _GIT_RETRY_SECONDS
            else:
                self.contains.update({(common, sha): sha in found for sha in unchecked})
        return common, {sha for sha in shas if self.contains.get((common, sha))}

    def _projects_for(self, records: list[dict]) -> None:
        """Set each record's (project id, default name)."""
        commons = {root: _common_dir(root) for root in {r["root"] for r in records if r["root"]}}
        missing = sorted({r["sha"] for r in records if r["sha"] and r["root"] and not commons[r["root"]]})
        own, held = self._commits(missing) if missing else (None, set())
        for record in records:
            common = commons.get(record["root"])
            if common is None and record["root"] and record["sha"] in held:
                common = own
            record["project"] = _repository(common) if common else _folder_project(record["root"])

    def _records(self) -> list[dict]:
        sessions: dict[str, dict] = {}
        experiments: set[str] = set()
        runs: dict[str, dict] = {}
        managed: dict[str, dict] = {}
        compatibility: set[str] = set()
        for _signature, store in self.stores.values():
            compatibility |= store["compatibility"]
            for run in store["runs"]:
                if run["run"] not in managed or run["version"] > managed[run["run"]]["version"]:
                    managed[run["run"]] = run
        rank = lambda r: _session_rank({"updated_at": r["updated"], "turn": r["turn"], "step": r["step"],
                                        "task": r["title"]})
        # Follow data directory order so equal ranks resolve as the other pages do.
        order = {str(data): index for index, data in enumerate(self.data_dirs())}
        for path in sorted(self.files, key=lambda p: (order.get(str(Path(p).parent.parent), 0), p)):
            facts = self.files[path][2]
            if path.endswith(".jsonl"):
                for session, seen in facts.items():
                    old = runs.get(session)
                    runs[session] = seen if old is None else {
                        "passed": _latest(old["passed"], seen["passed"]),
                        "failed": _latest(old["failed"], seen["failed"]),
                        "first": _earliest(old["first"], seen["first"]),
                        "last": _latest(old["last"], seen["last"]),
                    }
            elif facts:
                if facts["experiment"]:
                    experiments.add(facts["sid"])
                elif facts["sid"] not in sessions or rank(facts) >= rank(sessions[facts["sid"]]):
                    sessions[facts["sid"]] = {**facts, "file_stem": _exact(Path(path).stem)}

        names = {named["session"]: named for _signature, named in self.named.values() if named}
        records = []
        for sid, facts in sessions.items():
            if sid in experiments or sid in compatibility or facts["run"] in compatibility:
                continue
            seen, named = runs.get(_safe_session_filename(sid), {}), names.get(sid)
            title, generic = _chat_title(facts, named)
            records.append({
                **facts, "title": title, "generic": generic, "branch": named["branch"] if named else None,
                "key": _id("i-", "session:" + sid), "kind": "session",
                "updated": _latest(facts["updated"], seen.get("last")),
                "created": _earliest(facts["created"], seen.get("first")),
                "passed": seen.get("passed"), "failed": seen.get("failed"),
            })
        for run_id, run in managed.items():
            if not run["experiment"]:
                records.append({
                    **run, "key": _id("i-", "run:" + run_id), "kind": "managed_run", "sid": None, "sha": None,
                    "title": _text(run["workflow"], 90), "role": None, "provider": None, "generic": False, "branch": None,
                })
        _follow_branches(records)
        return records

    def _names(self) -> tuple | None:
        """Read the chat names that changed. None means that one could not be read yet."""
        found = {}
        for data in self.data_dirs():
            try:
                _stat(data / NAMES, directory=True)
                with os.scandir(data / NAMES) as entries:
                    for entry in entries:
                        if re.fullmatch(r"[0-9a-f]{32}\.json", entry.name) and entry.is_file(follow_symlinks=False):
                            info = entry.stat(follow_symlinks=False)
                            if info.st_size <= _MAX_NAME_BYTES:
                                found[entry.path] = (info.st_mtime_ns, info.st_size)
            except (OSError, ValueError):
                continue
        named = {path: old for path, old in self.named.items() if path in found}
        changed = [path for path, signature in found.items() if path not in named or named[path][0] != signature]
        complete = True
        for path, snapshot in zip(changed, _snapshots(changed)):
            if isinstance(snapshot, Exception):
                complete = False  # Being replaced. Keep what was known.
            else:
                named[path] = (found[path], _name_facts(snapshot[1], Path(path).stem) if snapshot else None)
        self.named = named
        return tuple(sorted(found.items())) if complete else None

    def _previews(self) -> tuple | None:
        """Read the previews index if it changed. It only adds pictures, so a broken one counts as empty."""
        folder = self.org.data_dir / PREVIEWS
        try:
            info = _stat(folder / "index.json")
            # A restore can leave out every saved copy.
            signature = (info.st_mtime_ns, info.st_size, (folder / "media").is_dir())
            if self.saved[0] == signature:
                return signature
            snapshot = _read_snapshot(_board_path(self.org.data_dir, "index.json", PREVIEWS))
        except FileNotFoundError:
            self.saved = ((), empty_previews(), "")
            return ()
        except (OSError, ValueError):
            return None  # Being replaced. The next poll looks again.
        try:
            index = parse_previews(snapshot[1])
            digest = hashlib.sha256(json.dumps([index["items"], index["more"], index["settings"]]).encode()).hexdigest()
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            index, digest = empty_previews(), ""
        if not signature[2]:
            for item in index["items"]:
                for version in item["versions"]:
                    version["thumb"] = False
        self.saved = (signature, index, digest)
        return signature

    def _preview_rows(self, entries: list[tuple]) -> dict:
        """One feature's or project's previews. Only these look for their saved files."""
        media = self.org.data_dir / PREVIEWS / "media"

        def row(number: int, version: dict) -> dict:
            there = {name: (media / name).is_file() for name in media_names(version)}
            lost = version["stored"] and not there[f"{version['sha']}.{version['ext']}"]
            return {
                **{key: version[key] for key in ("sha", "at", "size", "width", "height")}, "number": number,
                "thumb": version["thumb"] and all(there.values()), "stored": version["stored"] and not lost,
                "reason": "missing" if lost else version["reason"],
            }

        rows = []
        for item, own, title in entries[:_PREVIEWS_SHOWN]:
            versions = [row(number, version) for number, version in enumerate(item["versions"], 1)][::-1]
            versions.sort(key=lambda version: version["sha"] != own["sha"])
            rows.append({
                **{key: item[key] for key in ("id", "source", "name", "title", "kind", "pinned")}, "at": own["at"],
                "session_title": title or None, "more": self.saved[1]["more"].get(own["session"], 0),
                "versions": versions,
            })
        return {"previews": rows, "previews_total": len(entries),
                "excluded_folders": self.saved[1]["settings"]["excluded_folders"]}

    def index(self, board: dict, budget: float | None = None) -> dict:
        """Return {reply, records} for the current files and choices.

        With a budget, a read that has not yet produced a board may raise StillReading instead,
        and files that failed earlier are retried only while there is time.
        """
        until = None if budget is None else time.monotonic() + budget
        deadlines = (None if self.has_board else until, until)
        files, stores = self.scan()
        signature = (tuple(sorted(files)), tuple(sorted(stores)), json.dumps(board, sort_keys=True),
                     self._previews(), self._names())
        if self.built and self.built[0] == signature and time.monotonic() - self.built[1] < _REFRESH_SECONDS:
            self._save_cache()
            return self.built[2]
        try:
            complete, result = self._build(files, stores, board, deadlines)
        except StillReading:
            raise
        except Exception:
            # A cache that passed validation could still break the build. Start again from the records,
            # once: if that does not help, the failure is reported.
            if self.restarted:
                raise
            self.restarted = True
            self.files, self.stores, self.saved_at, self.unsaved = {}, {}, None, True
            self.tried, self.pending = set(), {}
            complete, result = self._build(files, stores, board, deadlines)
        self.has_board, self.restarted = True, False
        self.built = (signature, time.monotonic(), result) if complete else None
        self._save_cache()
        return result

    def _build(self, files: list, stores: list, board: dict, deadlines: tuple) -> tuple[bool, dict]:
        complete = self.refresh(files, stores, *deadlines)
        records = self._records()
        self._projects_for(records)
        return complete, _assemble(records, board, self.saved[1]["items"], self.saved[2])

    def _stops(self) -> tuple[list[dict], bool]:
        """Facts of stopped sessions in the organization's own folder, which is what Studio's shield shows."""
        folder = self.org.data_dir / "role-sessions"
        if not os.path.lexists(folder):
            return [], True
        try:
            _stat(folder, directory=True)
            with os.scandir(folder):
                pass
        except (OSError, ValueError):
            return [], False
        found = [facts for path, (_mtime, _size, facts) in self.files.items()
                 if os.path.dirname(path) in self.own and facts]
        return ([facts for facts in found if facts["stop"]],
                bool(self.own) and not any(facts["stop"] is False for facts in found)
                and not any(os.path.dirname(path) in self.own for path in self.unread))

    def needs(self, request: dict) -> dict:
        """Everything waiting for the owner, longest wait first."""
        if not self.own and os.path.lexists(self.org.data_dir / "role-sessions"):
            self.dirs = None  # The data folder appeared after the folders were listed.
        try:
            board, board_read = _load_board(self.org.data_dir), True
        except BoardUnreadable:
            board, board_read = _empty_board(), False
        result = self.index(board, _BUDGET_SECONDS)
        names = {row["id"]: row["name"] for row in result["reply"]["features"]}
        titles = {record["sid"]: record["title"] for record in result["records"] if record["sid"]}
        # Without the owner's choices a feature link could be wrong, so none is given.
        placed = {record["key"]: record["feature"] for record in result["records"]} if board_read else {}

        def feature(*keys: str) -> dict | None:
            fid = next((placed[key] for key in keys if key in placed), None)
            return {"id": fid, "name": names[fid]} if fid in names else None

        (stops, stops_read), (runs, runs_read) = self._stops(), self.runs.rows(self.org)
        proposals, proposals_read = self.proposals.rows(self.org)
        items = []
        for facts in stops:
            stop = facts["stop"]
            items.append({
                "kind": "stop", "id": _id("n-", f"stop:{facts['sid']}"),
                "title": titles.get(facts["sid"], _chat_title(facts, None)[0]) or "Unnamed session",
                "action": "Compact or reset the session so its agent can acknowledge the stop, or close it in Studio.",
                # A session that only accompanies a managed run is on the board as that run.
                "feature": feature(_id("i-", "session:" + facts["sid"]), _id("i-", f"run:{facts['run']}")),
                **stop, "verdict": "reset_or_compact", "completed": False, "acknowledged": False,
            })
        for run in runs:
            paused = "The run is paused. " if run["status"] == "paused" else ""
            items.append({
                "kind": "run", "id": _id("n-", "run:" + run["run_id"]),
                "title": _text(run["workflow_id"], 90) or "Managed run",
                "reason": paused + _text(run["reason"], 300),
                "action": "Open the run on Teams and workflows. Check its recovery, then resume or cancel it.",
                "since": _time(run["since"]), "feature": feature(_id("i-", "run:" + run["run_id"])),
                "run_id": _exact(run["run_id"]), "reference": run.get("reference") or run["run_id"],
                "workflow_id": _exact(run["workflow_id"]), "team_id": _exact(run["team_id"]), "status": run["status"],
            })
        for meta in proposals:
            kind, target = _text(meta.get("kind"), 40) or "definition", _text(meta.get("target_id"))
            items.append({
                "kind": "proposal", "id": _id("n-", f"proposal:{meta['id']}"),
                "title": _text(meta.get("summary")) or target or "Proposal",
                "reason": f"A proposed {kind} change is staged for your review.",
                "action": "Open the proposal in Studio, then promote or discard it.",
                "since": _time(meta.get("created_at")), "feature": None,
                "proposal_id": _exact(meta["id"]), "proposal_kind": kind, "target_id": target or None,
            })
        waits, chats_read = self.chats.rows(self.org)
        chats, maybe = _waiting_chats(waits, result["records"], time.time())
        for row in (*chats, *maybe):
            row["feature"] = feature(_id("i-", "session:" + row["session_id"]))
            row["session_id"] = _exact(row["session_id"])
        items += chats
        # A chat whose record can't be read is not listed, because it could belong to an experiment.
        unread = {Path(path).stem for path in self.unread}
        if unread and any(_safe_session_filename(wait["session"]) in unread for wait in waits):
            chats_read = False
        items.sort(key=lambda item: (item["since"] is None, item["since"] or "", item["id"]))
        reply = {"items": items, "maybe": {"items": maybe[:_MAYBE_SHOWN], "total": len(maybe)}, "unavailable": [name for name, read in (
            ("stops", stops_read), ("runs", runs_read), ("proposals", proposals_read),
            ("chats", chats_read), ("board", board_read)) if not read]}
        version = hashlib.sha256(json.dumps(reply, sort_keys=True).encode()).hexdigest()[:32]
        return {"unchanged": True} if request.get("version") == version else {"ok": True, "version": version, **reply}

    def reply(self, request: dict) -> dict:
        if request["kind"] == "needs":
            return self.needs(request)
        result = self.index(_load_board(self.org.data_dir), _BUDGET_SECONDS)
        version = result["reply"]["version"]
        if request["kind"] == "sessions":
            if request.get("version") == version:
                return {"unchanged": True}
            reply = result["reply"]
            projects = {p["id"]: p["name"] for p in reply["projects"]}
            features = {
                f["id"]: {"id": f["id"], "name": f["name"], "project_id": f["project_id"],
                          "project": projects[f["project_id"]], "last_activity": f["last_activity"],
                          "sessions": [], "managed_runs": []}
                for f in reply["features"]
            }
            for record in result["records"]:
                feature = features.get(record["feature"])
                if feature is None:
                    continue
                if record["kind"] == "session":
                    feature["sessions"].append(record["file_stem"])
                    if record["shared_stem"]:
                        feature.setdefault("shared_sessions", []).append(record["file_stem"])
                else:
                    feature["managed_runs"].append(_exact(record["run"]))
            return {"version": version, "features": list(features.values())}
        if request["kind"] == "index":
            return {"unchanged": True} if request.get("version") == version else result["reply"]
        if "feature" in request:
            wanted = next((row["id"] for row in result["reply"]["features"] if request["feature"] in row["former"]),
                          request["feature"])
            if not any(row["id"] == wanted for row in result["reply"]["features"]):
                return {"notFound": True}
            chosen = [r for r in result["records"] if r["feature"] == wanted]
        else:
            wanted = request["unsorted"]
            if not any(row["id"] == wanted for row in result["reply"]["projects"]):
                return {"notFound": True}
            chosen = [r for r in result["records"] if r["feature"] is None and r["project"][0] == wanted]
        chosen.sort(key=lambda r: (r["updated"] or "", r["key"]), reverse=True)
        return {"version": version, "items": [_item(r) for r in chosen],
                **self._preview_rows(result["previews"].get(wanted, []))}


_CHAT_WORDS = {
    "permission": ("The chat asks for your permission to go on.", "Allow or deny it in the chat."),
    "form": ("The chat shows a form for you.", "Fill in or close the form in the chat."),
    "question": ("The chat asks you something or shows a plan to approve.", "Answer it in the chat."),
    "idle": ("The last reply ended a while ago and nobody has written since.", ""),
    "turn_ended": ("The last reply ended, but the task was not marked as finished.", ""),
}
_LATE = "The chat asked for you more than a day ago. It may have been closed since."
_CHECK = "Look at the chat if you are not sure. It may need nothing from you."


def _waiting_chats(waits: list[dict], records: list[dict], now: float) -> tuple[list[dict], list[dict]]:
    """Chats that wait for the owner, and those that may, newest first. Unlisted sessions are left out."""
    sessions = {record["sid"]: record for record in records if record["sid"]}
    chats, maybe = [], []
    for wait in waits:
        record, since, age = sessions.get(wait["session"]), _time(wait["at"]), now - wait["at"]
        # Newer work in the record means that the chat went on. Hooks end a question themselves,
        # and a chat can record its task between asking and ending the reply.
        hooked = wait["app"] != "other" and wait["reason"] == "question"
        newer = not hooked and (record and record["updated"] or "") > (since or "")
        if not record or record["ended"] or not since or newer or age > KEEP_SECONDS:
            continue
        sure, late = wait["reason"] in CONFIRMED, age > _MAYBE_SECONDS
        if late and not sure:
            continue
        reason, action = _CHAT_WORDS[wait["reason"]]
        (maybe if late or not sure else chats).append({
            "kind": "chat", "id": _id("n-", "chat:" + wait["chat"]), "title": record["title"] or "Unnamed session",
            "wait": wait["reason"], "app": APPS[wait["app"]], "session_id": wait["session"],
            "reason": _LATE if late else reason, "action": action if sure and not late else _CHECK, "since": since,
        })
    return chats, sorted(maybe, key=lambda row: (row["since"], row["id"]), reverse=True)


def _item(record: dict) -> dict:
    session = record["kind"] == "session"
    return {
        "key": record["key"], "kind": record["kind"],
        "session_id": _text(record["sid"]) if session else None,
        **({"file_stem": record["file_stem"]} if session else {}),
        **({"shared_stem": True} if record.get("shared_stem") else {}),
        "run_id": _text(record["run"]) or None,
        "title": record["title"] or ("Unnamed session" if session else "Managed run"),
        "role_id": _text(record["role"]) or None, "workflow_id": _text(record["workflow"]) or None,
        "provider": _text(record["provider"]) or None, "updated_at": record["updated"],
        "last_result": _result(record["passed"], record["failed"]),
        "sent_back_at": record["sent_back"], "moved": record["moved"],
    }


def _shown_name(value: object) -> str:
    """A saved name as typed. One that could not have been saved here is ignored."""
    if not isinstance(value, str) or len(value) > 120 or _private(value):
        return ""
    return "" if any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in value) else value


def _own_place(record: dict, feature: str | None) -> bool:
    """Whether the owner pinned the record to its own feature."""
    if saved := record.get("saved_feature"):
        return feature == saved["id"]
    return bool(record["run"] and feature == _feature_of_run(record["run"])
                or record["branch"] and feature == _feature_of_branch(record["branch"]))


def _not_moved(records: list[dict]) -> list[dict]:
    """Prefer records that belong to a feature by themselves over ones the owner moved in."""
    return [r for r in records if r["at_home"]] or records


def _default_name(records: list[dict]) -> str:
    records = _not_moved(records)
    saved = [r for r in records if r.get("saved_feature") and r["at_home"]]
    if saved:
        return max(saved, key=lambda r: (r["updated"] or "", r["key"]))["saved_feature"]["name"]
    named = sorted((r for r in records if r["title"]),
                   key=lambda r: (r["kind"] != "session", r["created"] or "", r["key"]))
    title = next((r["title"] for r in named if not r["generic"]), None)
    # The part before the last slash is a kind of work or a person.
    branch = next((words(_text(r["branch"][1], 90).rsplit("/", 1)[-1]) for r in records if r["branch"]), None)
    return title or branch or (named[0]["title"] if named else "Unnamed feature")


def _assemble(records: list[dict], board: dict, saved: list[dict], saved_digest: str) -> dict:
    groups: dict[str, list[dict]] = {}
    direct: dict[str, list[dict]] = {}
    projects: dict[str, dict] = {}
    activity: dict[str, str] = {}

    def project(record: dict) -> dict:
        pid, default = record["project"]
        name = _shown_name(board["projects"].get(pid))
        return projects.setdefault(pid, {
            "id": pid, "name": name or default, "named": bool(name), "unsorted": 0, "unsorted_last_activity": None,
            "unsorted_previews": 0,
        })

    roots, chosen = _merge_roots(board["merged"]), _chosen(board)
    sources: dict[str, list[str]] = {}
    for source in sorted(board["merged"]):
        sources.setdefault(roots[source], []).append(source)

    for record in records:
        key = record["key"]
        record["moved"] = key in board["moves"]
        own = board["moves"][key] if record["moved"] else _home(record, chosen)
        record["at_home"] = not record["moved"] or _own_place(record, own)
        record["feature"] = roots.get(own, own)
        if own is None:
            row = project(record)
            row["unsorted"] += 1
            row["unsorted_last_activity"] = _latest(row["unsorted_last_activity"], record["updated"])
            activity[row["id"]] = _latest(activity.get(row["id"]), record["updated"]) or ""
        else:
            direct.setdefault(own, []).append(record)
            groups.setdefault(record["feature"], []).append(record)

    # Two worktrees can save distinct sessions under the same filename. A feature
    # detail sees only its own items, so retain ambiguity even after filtering.
    homes: dict[str, set[str | None]] = {}
    for record in records:
        if record["kind"] == "session":
            homes.setdefault(record["file_stem"], set()).add(record["feature"])
    for record in records:
        if record["kind"] == "session":
            record["shared_stem"] = len(homes[record["file_stem"]]) > 1

    # A run's own feature gives way to its branch's, and open pages and links still name it.
    former: dict[str, str] = {}
    # A run link follows its branch before any individually named session in the same run.
    for record in sorted(records, key=lambda r: (bool(r.get("saved_feature")), r["created"] or "", r["key"])):
        if record["run"] and record["branch"] and record["feature"] and not record["moved"]:
            former.setdefault(_feature_of_run(record["run"]), record["feature"])
    replaced: dict[str, list[str]] = {}
    for old, now in sorted(former.items()):
        if old not in groups and old not in board["merged"]:
            replaced.setdefault(now, []).append(old)
    previews = _place_previews(saved, records)
    for pid, row in projects.items():
        row["unsorted_previews"] = len(previews.get(pid, ()))
    features = []
    for fid, members in groups.items():
        first = min(_not_moved(members), key=lambda r: (r["created"] or "~", r["key"]))
        newest = max(members, key=lambda r: (r["updated"] or "", r["key"]))
        passed = _latest(*(r["passed"] for r in members))
        result = _result(passed, _latest(*(r["failed"] for r in members)))
        sent_back = _latest(*(r["sent_back"] for r in members))
        name = _shown_name(board["names"].get(fid))
        pid = project(first)["id"]
        activity[pid] = _latest(activity.get(pid), newest["updated"]) or ""
        features.append({
            "id": fid, "project_id": pid,
            "name": name or _default_name(direct.get(fid) or members), "named": bool(name),
            "sessions": sum(r["kind"] == "session" for r in members),
            "managed_runs": sum(r["kind"] == "managed_run" for r in members),
            "last_activity": newest["updated"], "last_result": result,
            "attention": "failed" if result and result["outcome"] == "failed"
            else "sent_back" if sent_back and (not passed or sent_back > passed) else None,
            "sent_back_at": sent_back, "role_id": _text(newest["role"]) or None,
            "done_at": _time(board["done"].get(fid)),
            "merged": [
                {"id": source, "name": _shown_name(board["names"].get(source))
                 or _default_name(direct.get(source, []))}
                for source in sources.get(fid, ())
            ],
            "former": replaced.get(fid, []),
            "previews": len(previews.get(fid, ())), "cover": _cover(previews.get(fid, [])),
        })
    features.sort(key=lambda row: (row["last_activity"] or "", row["id"]), reverse=True)
    reply = {
        "revision": board["revision"],
        "projects": sorted(projects.values(), key=lambda row: (activity.get(row["id"], ""), row["id"]), reverse=True),
        "features": features,
    }
    # Items are part of the version so an open feature notices a change to any of them.
    items = sorted((r["key"], r["feature"] or r["project"][0], json.dumps(_item(r), sort_keys=True))
                   for r in records)
    version = hashlib.sha256(json.dumps([reply, items, saved_digest], sort_keys=True).encode()).hexdigest()[:32]
    return {"reply": {"version": version, **reply}, "records": records, "previews": previews}


# Saving choices


_ACTIONS = {
    "rename_project": {"project_id", "name"},
    "rename": {"feature_id", "name"},
    "create": {"name", "items"},
    "move": {"items", "feature_id"},
    "merge": {"feature_id", "into"},
    "unmerge": {"feature_id"},
    "done": {"feature_id", "done"},
}


def _name(value: object) -> str:
    if not isinstance(value, str) or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in value):
        raise BoardError("A name must be plain text without control characters.")
    name = value.strip()
    if len(name) > 120:
        raise BoardError("A name can have at most 120 characters.")
    if _private(name):
        raise BoardError(_PRIVATE_NAME)
    return name


def _apply(board: dict, index: dict, request: dict) -> str | None:
    """Change the board in place and return the feature concerned.

    A choice can be all that keeps a run out of its branch's feature. Undoing it, or moving something back,
    must not move other work, so whatever would leave is kept where it was.
    """
    before = _chosen(board)
    places = {record["key"]: home for record in index["records"]
              if record["key"] not in board["moves"] and (home := _home(record, before)) in before}
    fid = _change(board, index, request)
    if request["action"] == "move":
        places.update(dict.fromkeys(request["items"], request["feature_id"]))
    after = _chosen(board)
    for record in index["records"]:
        key = record["key"]
        if key in places and key not in board["moves"] and _home(record, after) != places[key]:
            board["moves"][key] = places[key]
    return fid


def _change(board: dict, index: dict, request: dict) -> str | None:
    action = request["action"]
    features = {row["id"] for row in index["reply"]["features"]}
    records = {record["key"]: record for record in index["records"]}

    def feature(key: str = "feature_id") -> str:
        value = request[key]
        if not isinstance(value, str) or value not in features:
            raise BoardError("That feature is not on the board. Refresh and try again.")
        return value

    def items() -> list[str]:
        keys = request["items"]
        if (not isinstance(keys, list) or not 1 <= len(keys) <= 500
                or not all(isinstance(key, str) and key in records for key in keys)):
            raise BoardError("Choose between 1 and 500 items that are on the board.")
        return keys

    def rename(names: dict, key: str, value: str) -> None:
        names.pop(key, None)
        if value:
            names[key] = value

    if action == "rename_project":
        pid = request["project_id"]
        if not isinstance(pid, str) or not any(row["id"] == pid for row in index["reply"]["projects"]):
            raise BoardError("That project is not on the board. Refresh and try again.")
        rename(board["projects"], pid, _name(request["name"]))
        return None
    if action == "rename":
        fid = feature()
        rename(board["names"], fid, _name(request["name"]))
        return fid
    if action == "create":
        name = _name(request["name"])
        if not name:
            raise BoardError("Give the feature a name.")
        keys, fid = items(), "f-" + uuid.uuid4().hex[:20]
        board["names"][fid] = name
        board["moves"].update(dict.fromkeys(keys, fid))
        return fid
    if action == "move":
        target = None if request["feature_id"] is None else feature()
        for key in items():
            # Going back to where the record belongs by itself removes the override. _apply checks that it does.
            board["moves"].pop(key, None)
        return target
    if action == "merge":
        source = feature()
        into = request["into"]
        if isinstance(into, str) and _merge_root(board["merged"], into) == source:
            raise BoardError("A feature can't be merged into itself.")
        board["merged"][source] = feature("into")
        return into
    if action == "unmerge":
        fid = request["feature_id"]
        if not isinstance(fid, str) or fid not in board["merged"]:
            raise BoardError("That feature is not merged. Refresh and try again.")
        del board["merged"][fid]
        return fid
    fid = feature()
    if type(request["done"]) is not bool:
        raise BoardError("Choose done or not done.")
    rename(board["done"], fid, _time(time.time()) if request["done"] else "")
    return fid


def save(org: OrgPaths, request: object, reader: Board | None = None) -> dict:
    action = request.get("action") if isinstance(request, dict) else None
    if (not isinstance(action, str) or action not in _ACTIONS
            or request.keys() != _ACTIONS[action] | {"action", "revision"}
            or type(request["revision"]) is not int):
        raise BoardError("Invalid project board request.")
    _board_path(org.data_dir, "board.json")
    with _session_lock(org.data_dir.absolute() / _FOLDER / ".lock"):
        board = _load_board(org.data_dir)
        if request["revision"] != board["revision"]:
            raise BoardError(_CHANGED)
        try:
            # The serving process must answer in time. A direct call reads everything.
            index = reader.index(board, _BUDGET_SECONDS) if reader else Board(org).index(board)
        except StillReading:
            raise BoardError(_NOT_READ) from None
        fid = _apply(board, index, request)
        board["revision"] += 1
        text = json.dumps(board, indent=2, sort_keys=True)
        _save_text(_board_path(org.data_dir, "board.json"), text)
    return {"ok": True, "revision": board["revision"], **({"feature_id": fid} if fid else {})}


# Processes


def _request(root: Path, boards: dict[str, Board], request: object) -> dict:
    if not isinstance(request, dict) or not isinstance(request.get("org"), str):
        raise ValueError("Invalid request")
    kind = request.get("kind")
    selectors = request.keys() - {"kind", "org"}
    if not (kind in ("index", "needs", "sessions") and selectors <= {"version"}
            or kind == "items" and selectors in ({"feature"}, {"unsorted"})
            or kind == "save" and selectors == {"request"}):
        raise ValueError("Invalid request")
    org = resolve_org(root, request["org"])
    board = boards.get(org.org_id)
    if board is None or board.org.data_dir != org.data_dir:
        board = boards[org.org_id] = Board(org, write_cache=True)
    if kind == "save":
        try:
            return save(org, request["request"], board)
        except BoardError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception:
            return {"ok": False, "error": _SAVE_FAILED}
    try:
        return board.reply(request)
    except StillReading as progress:
        return {"reading": {"done": progress.done, "total": progress.total}}
    except BoardUnreadable:
        return {"error": "board_unreadable"}


def serve(code_root: Path, source: BinaryIO, sink: BinaryIO, answer: Callable = _request) -> None:
    """Answer one JSON request per line with exactly one ASCII JSON line."""
    boards: dict[str, Any] = {}
    while line := source.readline(_REQUEST_LIMIT + 1):
        response = b'{"ok":false,"error":"unavailable"}'
        if len(line) > _REQUEST_LIMIT:
            while line and not line.endswith(b"\n"):
                line = source.readline(_REQUEST_LIMIT + 1)
        else:
            try:
                data = answer(code_root, boards, json.loads(line))
                response = json.dumps(
                    {"ok": True, "data": data}, ensure_ascii=True, allow_nan=False, separators=(",", ":"),
                ).encode("ascii")
            except Exception:
                pass  # Diagnostics can name local files, so they stay out of the protocol.
        sink.write(response + b"\n")
        sink.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.project_board")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("command", choices=["serve"])
    args = parser.parse_args(argv)
    serve(args.repo.resolve() if args.repo else find_code_root(), sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
