"""Projects and features worked out from an organization's records, plus the owner's choices.

Records are only read. The choices live in <data>/project-board/board.json, and
index-cache.json beside it keeps the few facts needed from each record so large
files are parsed once.
"""
from __future__ import annotations

import argparse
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
from .dashboard_export import _session_rank, discover_data_dirs, normalize_missing_usage_run, split_run_id
from .operator_store import _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
from .redaction import redact_text
from .session_hook import _safe_session_filename
from .session_management import _read_snapshot, _session_lock
from .workflow_controller import STORE_FILENAME

_FOLDER = "project-board"
_MAX_FILE_BYTES = 32 * 1024 * 1024
_MAX_LINE_BYTES = 4 * 1024 * 1024
_REFRESH_SECONDS = 60
_CACHE_WRITE_SECONDS = 30
_GIT_SECONDS = 10
_REQUEST_LIMIT = 4096
_UNREADABLE = "The saved board file can't be read. Restore or remove project-board/board.json."
_CHANGED = "The board changed. Refresh and try again."

_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# Task text and names can quote local files. Folder names may contain spaces.
_PATHS = re.compile(
    r"(?:file:///?|(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\|~[\\/]"
    r"|(?<![\w.:/\\-])/(?=(?:home|Users|root|tmp|var|opt|mnt|srv|etc|usr|private|Volumes|workspace|data|media)/))"
    r"(?:[^\s\\/\"'<>|]*(?: [^\s\\/\"'<>|]+){0,3}[\\/])*[^\s\\/\"'<>|]*"
)


class BoardError(ValueError):
    """A refusal whose message is safe to show."""


class BoardUnreadable(BoardError):
    pass


def _id(prefix: str, value: str) -> str:
    return prefix + hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:20]


def _text(value: object, limit: int = 160) -> str:
    if not isinstance(value, str):
        return ""
    text = value[:4000].encode("utf-8", "replace").decode("utf-8")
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


def _session_facts(raw: object, stem: str, org_id: str, mtime_ns: int) -> dict | None:
    if not isinstance(raw, dict) or raw.get("org_id", "default") != org_id:
        return None
    sid = _raw(raw.get("session_id") or stem)
    if sid is None:
        return None
    baseline = raw.get("git_baseline") if isinstance(raw.get("git_baseline"), dict) else {}
    history = raw.get("rework_history") if isinstance(raw.get("rework_history"), list) else []
    title = _text(raw.get("task"), 90)
    if title.casefold() == "claude code session":
        title = ""
    updated = _time(raw.get("updated_at")) or _time(mtime_ns / 1e9)
    sha = baseline.get("head_sha")
    return {
        "sid": sid, "experiment": bool(raw.get("experiment_id")), "title": title,
        "run": _raw(raw.get("workflow_run_id")), "role": _raw(raw.get("role_id")),
        "workflow": _raw(raw.get("workflow_id")), "provider": _raw(raw.get("provider")),
        "updated": updated, "created": _earliest(_time(raw.get("admitted_at")), updated),
        "sent_back": _latest(*(_time(entry.get("ts")) for entry in history if isinstance(entry, dict))),
        "root": _raw(baseline.get("worktree_root")),
        "sha": sha if isinstance(sha, str) and _SHA.fullmatch(sha) else None,
        "turn": raw.get("turn") if type(raw.get("turn")) is int else 0,
        "step": raw.get("step") if type(raw.get("step")) is int else -1,
    }


_SESSION_KEYS = frozenset(_session_facts({}, "shape", "default", 1))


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


# Git repositories


def _network_path(path: str) -> bool:
    # Opening a share named by a record would contact another machine.
    return path.startswith(("\\\\", "//"))


def _common_dir(root: str) -> Path | None:
    """Find a checkout's Git common directory by reading files only."""
    if _network_path(root) or "\0" in root or not Path(root).is_absolute():
        return None

    def pointer(path: Path, prefix: str = "") -> str:
        with path.open("rb") as source:
            text = source.read(4096).decode("utf-8").strip()
        if not text.startswith(prefix) or _network_path(target := text[len(prefix):].strip()):
            raise ValueError("Unsupported Git pointer")
        return target

    try:
        git = Path(root) / ".git"
        if git.is_file():
            git = Path(root) / pointer(git, "gitdir:")
        if (git / "commondir").is_file():
            git = git / pointer(git / "commondir")
        common = git.resolve()
        return common if (common / "HEAD").is_file() and (common / "objects").is_dir() else None
    except (OSError, ValueError, RuntimeError):
        return None


def _commits_in(common: Path, shas: list[str]) -> set[str] | None:
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    try:
        done = subprocess.run(
            ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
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
    return _id("p-", "git:" + os.path.normcase(str(common))), _text(name, 90) or "Unknown project"


def _folder_project(root: str | None) -> tuple[str, str]:
    if not root:
        return _id("p-", "unknown"), "Unknown project"
    windows = bool(re.match(r"[A-Za-z]:|\\\\", root))
    pure = PureWindowsPath(root) if windows else PurePosixPath(root)
    key = pure.as_posix().casefold() if windows else pure.as_posix()
    return _id("p-", "dir:" + key), _text(pure.name, 90) or "Unknown project"


# Owner choices


_BOARD_MAPS = ("names", "projects", "moves", "merged", "done")


def _board_path(data: Path, name: str) -> Path:
    folder = data / _FOLDER
    if os.path.lexists(folder):
        _stat(folder, directory=True)
    if folder.resolve() != data.resolve() / _FOLDER:
        raise ValueError("Invalid project board location")
    return folder / name


def _load_board(data: Path) -> dict:
    try:
        path = _board_path(data, "board.json")
        if not os.path.lexists(path):
            return {"schema": 1, "revision": 0, **{key: {} for key in _BOARD_MAPS}}
        snapshot = _read_snapshot(path)
        if snapshot is None:
            raise ValueError("Not a regular file")
        board = json.loads(snapshot[1].decode("utf-8"))
        if (board["schema"] != 1 or type(board["revision"]) is not int or set(board) != {
                "schema", "revision", *_BOARD_MAPS}):
            raise ValueError("Unknown board format")
        for key in _BOARD_MAPS:
            allowed = (str, type(None)) if key == "moves" else (str,)
            if not all(isinstance(value, allowed) for value in board[key].values()):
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


def _feature_of_run(run: str) -> str:
    return _id("f-", "run:" + run)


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
        self.built: tuple[tuple, float, dict] | None = None
        self.unsaved = False
        self.saved_at: float | None = None

    def data_dirs(self) -> list[Path]:
        if self.dirs and time.monotonic() - self.dirs[0] < _REFRESH_SECONDS:
            return self.dirs[1]
        if self.org.org_id != "default":
            found = [self.org.data_dir]
        else:
            named = self.org.code_root / "orgs"
            found = [d for d in discover_data_dirs(self.org.code_root)
                     if d.parts[-2:] != ("experiments", "sessions") and not d.resolve().is_relative_to(named)]
        self.dirs = (time.monotonic(), found)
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
            if cache["schema"] != 1 or cache["org"] != self.org.org_id:
                return {}
            files = {}
            for path, (mtime, size, facts) in cache["files"].items():
                if path.endswith(".jsonl"):
                    valid = all(set(v) == {"passed", "failed", "first", "last"}
                                and all(x is None or isinstance(x, str) for x in v.values()) for v in facts.values())
                else:
                    valid = facts is None or (set(facts) == _SESSION_KEYS and isinstance(facts["sid"], str)
                                              and all(v is None or isinstance(v, (str, int)) for v in facts.values()))
                if not valid:
                    return {}
                files[path] = (mtime, size, facts)
            return files
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return {}

    def _save_cache(self) -> None:
        if not (self.write_cache and self.unsaved and self.org.data_dir.is_dir()):
            return
        if self.saved_at is not None and time.monotonic() - self.saved_at < _CACHE_WRITE_SECONDS:
            return
        self.saved_at = time.monotonic()
        try:
            _atomic_write_text(_board_path(self.org.data_dir, "index-cache.json"), json.dumps(
                {"schema": 1, "org": self.org.org_id, "files": self.files}, separators=(",", ":")))
            self.unsaved = False
        except (OSError, ValueError):
            pass  # The cache only saves time.

    def refresh(self, files: list, stores: list) -> None:
        if self.files is None:
            self.files = self._load_cache()
        current = {}
        for kind, path, mtime, size in files:
            old = self.files.get(path)
            if old and old[:2] == (mtime, size):
                current[path] = old
                continue
            limit = _MAX_FILE_BYTES if kind == "session" else 16 * _MAX_FILE_BYTES
            try:
                snapshot = _read_snapshot(Path(path)) if size <= limit else None
            except (OSError, ValueError):
                if old:
                    current[path] = old  # Still being written. Read it on a later poll.
                continue
            facts: Any = {} if kind == "runs" else None
            if snapshot is not None:
                if kind == "runs":
                    facts = _run_log_facts(snapshot[1], self.org.org_id)
                else:
                    try:
                        facts = _session_facts(json.loads(snapshot[1].decode("utf-8-sig")),
                                               Path(path).stem, self.org.org_id, mtime)
                    except (ValueError, RecursionError):
                        pass
            current[path] = (mtime, size, facts)
            self.unsaved = True
        self.unsaved = self.unsaved or current.keys() != self.files.keys()
        self.files = current
        managed = {}
        for path, signature in stores:
            old = self.stores.get(path)
            if old and old[0] == signature:
                managed[path] = old
                continue
            try:
                managed[path] = (signature, _store_facts(Path(path), self.org.org_id))
            except (OSError, ValueError, TypeError, AttributeError, RecursionError, sqlite3.Error):
                if old:
                    managed[path] = old
        self.stores = managed

    def _projects_for(self, records: list[dict]) -> None:
        """Set each record's (project id, default name)."""
        commons = {root: _common_dir(root) for root in {r["root"] for r in records if r["root"]}}
        known = sorted({common for common in commons.values() if common}, key=str)
        missing = sorted({r["sha"] for r in records if r["sha"] and r["root"] and not commons[r["root"]]})
        for common in known:
            unchecked = [sha for sha in missing if (common, sha) not in self.contains]
            if unchecked and (found := _commits_in(common, unchecked)) is not None:
                self.contains.update({(common, sha): sha in found for sha in unchecked})
        for record in records:
            common = commons.get(record["root"])
            if common is None and record["root"] and record["sha"]:
                holders = [c for c in known if self.contains.get((c, record["sha"]))]
                common = holders[0] if len(holders) == 1 else None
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
                    sessions[facts["sid"]] = facts

        records = []
        for sid, facts in sessions.items():
            if sid in experiments or sid in compatibility or facts["run"] in compatibility:
                continue
            seen = runs.get(_safe_session_filename(sid), {})
            records.append({
                **facts, "key": _id("i-", "session:" + sid), "kind": "session",
                "updated": _latest(facts["updated"], seen.get("last")),
                "created": _earliest(facts["created"], seen.get("first")),
                "passed": seen.get("passed"), "failed": seen.get("failed"),
            })
        for run_id, run in managed.items():
            if not run["experiment"]:
                records.append({
                    **run, "key": _id("i-", "run:" + run_id), "kind": "managed_run", "sid": None, "sha": None,
                    "title": _text(run["workflow"], 90), "role": None, "provider": None,
                })
        return records

    def index(self, board: dict) -> dict:
        """Return {reply, records} for the current files and choices."""
        files, stores = self.scan()
        signature = (tuple(sorted(files)), tuple(sorted(stores)), json.dumps(board, sort_keys=True))
        if self.built and self.built[0] == signature and time.monotonic() - self.built[1] < _REFRESH_SECONDS:
            self._save_cache()
            return self.built[2]
        self.refresh(files, stores)
        records = self._records()
        self._projects_for(records)
        result = _assemble(records, board)
        self.built = (signature, time.monotonic(), result)
        self._save_cache()
        return result

    def reply(self, request: dict) -> dict:
        result = self.index(_load_board(self.org.data_dir))
        version = result["reply"]["version"]
        if request["kind"] == "index":
            return {"unchanged": True} if request.get("version") == version else result["reply"]
        if "feature" in request:
            wanted = request["feature"]
            if not any(row["id"] == wanted for row in result["reply"]["features"]):
                return {"notFound": True}
            chosen = [r for r in result["records"] if r["feature"] == wanted]
        else:
            wanted = request["unsorted"]
            if not any(row["id"] == wanted for row in result["reply"]["projects"]):
                return {"notFound": True}
            chosen = [r for r in result["records"] if r["feature"] is None and r["project"][0] == wanted]
        chosen.sort(key=lambda r: (r["updated"] or "", r["key"]), reverse=True)
        return {"version": version, "items": [_item(r) for r in chosen]}


def _item(record: dict) -> dict:
    session = record["kind"] == "session"
    return {
        "key": record["key"], "kind": record["kind"],
        "session_id": _text(record["sid"]) if session else None,
        "run_id": _text(record["run"]) or None,
        "title": record["title"] or ("Unnamed session" if session else "Managed run"),
        "role_id": _text(record["role"]) or None, "workflow_id": _text(record["workflow"]) or None,
        "provider": _text(record["provider"]) or None, "updated_at": record["updated"],
        "last_result": _result(record["passed"], record["failed"]),
        "sent_back_at": record["sent_back"], "moved": record["moved"],
    }


def _default_name(records: list[dict]) -> str:
    named = sorted((r for r in records if r["title"]),
                   key=lambda r: (r["kind"] != "session", r["created"] or "", r["key"]))
    return named[0]["title"] if named else "Unnamed feature"


def _assemble(records: list[dict], board: dict) -> dict:
    groups: dict[str, list[dict]] = {}
    direct: dict[str, list[dict]] = {}
    projects: dict[str, dict] = {}
    activity: dict[str, str] = {}

    def project(record: dict) -> dict:
        pid, default = record["project"]
        name = _text(board["projects"].get(pid), 120)
        return projects.setdefault(pid, {
            "id": pid, "name": name or default, "named": bool(name), "unsorted": 0, "unsorted_last_activity": None,
        })

    for record in records:
        key, run = record["key"], record["run"]
        record["moved"] = key in board["moves"]
        own = board["moves"][key] if record["moved"] else _feature_of_run(run) if run else None
        record["feature"] = _merge_root(board["merged"], own)
        if own is None:
            row = project(record)
            row["unsorted"] += 1
            row["unsorted_last_activity"] = _latest(row["unsorted_last_activity"], record["updated"])
            activity[row["id"]] = _latest(activity.get(row["id"]), record["updated"]) or ""
        else:
            direct.setdefault(own, []).append(record)
            groups.setdefault(record["feature"], []).append(record)

    features = []
    for fid, members in groups.items():
        first = min(members, key=lambda r: (r["created"] or "~", r["key"]))
        newest = max(members, key=lambda r: (r["updated"] or "", r["key"]))
        passed = _latest(*(r["passed"] for r in members))
        result = _result(passed, _latest(*(r["failed"] for r in members)))
        sent_back = _latest(*(r["sent_back"] for r in members))
        name = _text(board["names"].get(fid), 120)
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
                {"id": source, "name": _text(board["names"].get(source), 120)
                 or _default_name(direct.get(source, []))}
                for source in sorted(board["merged"]) if _merge_root(board["merged"], source) == fid
            ],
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
    version = hashlib.sha256(json.dumps([reply, items], sort_keys=True).encode()).hexdigest()[:32]
    return {"reply": {"version": version, **reply}, "records": records}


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
    if len(value.strip()) > 120:
        raise BoardError("A name can have at most 120 characters.")
    return redact_text(value.strip())


def _apply(board: dict, index: dict, request: dict) -> str | None:
    """Change the board in place and return the feature concerned."""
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
            run = records[key]["run"]
            # Going back to where the record belongs by itself removes the override.
            if target == (_feature_of_run(run) if run else None):
                board["moves"].pop(key, None)
            else:
                board["moves"][key] = target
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


def save(org: OrgPaths, request: object) -> dict:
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
        fid = _apply(board, Board(org).index(board), request)
        board["revision"] += 1
        text = json.dumps(board, indent=2, sort_keys=True)
        path = _board_path(org.data_dir, "board.json")
        for attempt in range(20):
            try:
                _atomic_write_text(path, text)
                break
            except PermissionError:
                # Windows refuses the replacement while a reader has the file open.
                if attempt == 19:
                    raise
                time.sleep(0.05)
    return {"ok": True, "revision": board["revision"], **({"feature_id": fid} if fid else {})}


# Processes


def _request(root: Path, boards: dict[str, Board], request: object) -> dict:
    if not isinstance(request, dict) or not isinstance(request.get("org"), str):
        raise ValueError("Invalid request")
    kind = request.get("kind")
    selectors = request.keys() - {"kind", "org"}
    if not (kind == "index" and selectors <= {"version"}
            or kind == "items" and selectors in ({"feature"}, {"unsorted"})):
        raise ValueError("Invalid request")
    org = resolve_org(root, request["org"])
    board = boards.get(org.org_id)
    if board is None or board.org.data_dir != org.data_dir:
        board = boards[org.org_id] = Board(org, write_cache=True)
    try:
        return board.reply(request)
    except BoardUnreadable:
        return {"error": "board_unreadable"}


def serve(code_root: Path, source: BinaryIO, sink: BinaryIO) -> None:
    """Answer one JSON request per line with exactly one ASCII JSON line."""
    boards: dict[str, Board] = {}
    while line := source.readline(_REQUEST_LIMIT + 1):
        response = b'{"ok":false,"error":"unavailable"}'
        if len(line) > _REQUEST_LIMIT:
            while line and not line.endswith(b"\n"):
                line = source.readline(_REQUEST_LIMIT + 1)
        else:
            try:
                data = _request(code_root, boards, json.loads(line))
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
    parser.add_argument("--org", default="default")
    parser.add_argument("command", choices=["serve", "save"])
    args = parser.parse_args(argv)
    if args.command == "serve":
        serve(args.repo.resolve() if args.repo else find_code_root(), sys.stdin.buffer, sys.stdout.buffer)
        return 0
    try:
        if args.repo is None:
            raise BoardError("Invalid project board request.")
        result = save(resolve_org(args.repo, args.org), json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except BoardError as exc:
        result = {"ok": False, "error": str(exc)}
    except Exception:
        result = {"ok": False, "error": "Could not save the board. Refresh and try again."}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
