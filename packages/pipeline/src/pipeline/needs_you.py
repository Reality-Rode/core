"""What waits for the owner: Watchdog stops, managed runs, staged proposals and chats. Only reads records."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from .authoring import list_proposals
from .chat_signals import APPS, CONFIRMED, MAYBE, WAITS
from .operator_store import _stat
from .org_resolver import OrgPaths
from .run_management import list_active
from .session_management import _read_snapshot
from .watchdog_profiles import _summary
from .workflow_controller import STORE_FILENAME
from .workflow_recovery import recovery_plan
from .workflow_store import read_assignment, read_run

# An assignment can expire, or a workflow change, without the run store changing.
_REFRESH_SECONDS = 30


def stop_row(state: dict) -> dict | bool | None:
    """The shield's row for a session that is stopped now, with the time it stopped. False if it can't be made out."""
    try:
        row = _summary(state, {})
    except (ValueError, TypeError, AttributeError):
        row = None
    if row is None:
        watchdog = state.get("watchdog")
        latched = isinstance(watchdog, dict) and watchdog.get("reset_required")
        return False if latched and not state.get("completed") and state.get("cancelled") is not True else None
    if (row["verdict"] != "reset_or_compact" or row["completed"] or row["acknowledged"]
            or row.get("cancelled")):
        return None
    # The decision keeps the time of the stop. Any other time moves with each later check.
    decision = state["watchdog"].get("intervention") or {}
    return {**row, "since": decision.get("updated_at") if decision.get("verdict") == "reset_or_compact" else None}


class Source:
    """Rows of one kind, read again when a file changed or the last read is too old."""

    def __init__(self, signature: Callable[[OrgPaths], object], read: Callable[[OrgPaths], tuple[list[dict], bool]]):
        self.signature = signature
        self.read = read
        self.kept: tuple[object, float, tuple[list[dict], bool]] | None = None

    def rows(self, org: OrgPaths) -> tuple[list[dict], bool]:
        """Return the rows, and whether everything could be checked."""
        try:
            signature = self.signature(org)
            if (self.kept is None or self.kept[0] != signature
                    or time.monotonic() - self.kept[1] >= _REFRESH_SECONDS):
                self.kept = (signature, time.monotonic(), self.read(org))
            return self.kept[2]
        except Exception:
            # One unreadable source must not hide the others. Try again on the next poll.
            self.kept = None
            return [], False


def _run_signature(org: OrgPaths) -> tuple | None:
    path = org.data_dir / STORE_FILENAME
    if not os.path.lexists(path):
        return None
    info = _stat(path)
    try:
        wal = os.stat(str(path) + "-wal")
        return info.st_mtime_ns, info.st_size, wal.st_mtime_ns, wal.st_size
    except OSError:
        return info.st_mtime_ns, info.st_size


def _paused_since(db: sqlite3.Connection, run_id: str) -> object:
    since = None
    for record, receipt in db.execute("SELECT record, receipt FROM events WHERE run_id = ? ORDER BY rowid", (run_id,)):
        paused = json.loads(receipt).get("status") == "paused"
        since = (since or json.loads(record).get("timestamp")) if paused else None
    return since


def _waiting_runs(org: OrgPaths) -> tuple[list[dict], bool]:
    rows = []
    active, checked = list_active(org)
    if not active:
        return rows, checked
    path = org.data_dir / STORE_FILENAME
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for row in active:
            paused = row["status"] == "paused"
            if row["health"] == "unknown" and not paused:
                checked = False
            if not paused and row["health"] not in ("attention", "invalid"):
                continue
            since = None
            if paused:
                since = _paused_since(db, row["run_id"])
            elif row["health"] == "attention":
                plan = recovery_plan(path, run_id=row["run_id"], organization_id=org.org_id)
                expired = "REFUSE_TIMEOUT" in plan["blocked_reasons"]
                deliveries = [a for a in plan["next_actions"] if a["action"] == "reconcile"]
                handed_out = all(a["kind"] == "dispatch" and a["status"] == "claimed" for a in deliveries)
                if deliveries and handed_out and not expired:
                    continue  # A worker has the assignment and is still in time.
                if expired and handed_out:
                    assignments = read_run(db, row["run_id"])["assignment_ids"].values()
                    # Deadlines are written in UTC, so the earliest is the first to have expired.
                    since = min((read_assignment(db, key)["deadline"] for key in assignments), default=None)
            rows.append({**row, "since": since})
    return rows, checked


def _proposal_signature(org: OrgPaths) -> list[tuple]:
    try:
        with os.scandir(org.knowledge_dir / "proposals") as entries:
            folders = [entry.path for entry in entries]
    except FileNotFoundError:
        return []
    found = []
    for folder in sorted(folders):
        try:
            info = os.stat(os.path.join(folder, "proposal.json"))
        except (FileNotFoundError, NotADirectoryError):
            continue
        found.append((folder, info.st_mtime_ns, info.st_size))
    return found


def _staged_proposals(org: OrgPaths) -> tuple[list[dict], bool]:
    # The listing leaves out proposals it can't read, so compare it with the files.
    found = list_proposals(org.knowledge_dir)
    return [meta for meta in found if meta.get("status") == "staged"], len(found) >= len(_proposal_signature(org))


def _wait_files(folders: list[Path]) -> list[tuple]:
    found = []
    for data in folders:
        folder = data / WAITS
        if not os.path.lexists(folder):
            continue
        _stat(folder, directory=True)
        with os.scandir(folder) as entries:
            for entry in entries:
                if re.fullmatch(r"[0-9a-f]{32}\.json", entry.name):
                    info = entry.stat(follow_symlinks=False)
                    found.append((entry.path, info.st_mtime_ns, info.st_size))
    return sorted(found)


def _waits(folders: list[Path]) -> tuple[list[dict], bool]:
    rows, checked = [], True
    for path, _mtime, size in _wait_files(folders):
        try:
            snapshot = _read_snapshot(Path(path)) if size <= 4096 else None
            wait = json.loads(snapshot[1]) if snapshot else {}
            if (wait.keys() != {"schema", "session", "app", "reason", "at"} or wait["schema"] != 1
                    or not isinstance(wait["session"], str) or wait["app"] not in APPS
                    or wait["reason"] not in CONFIRMED + MAYBE or type(wait["at"]) not in (int, float)
                    or not 0 < wait["at"] < 1e11):
                raise ValueError("Invalid wait")
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            checked = checked and not os.path.lexists(path)  # An answer removes the file.
            continue
        rows.append({**wait, "chat": Path(path).stem})
    return rows, checked


def run_source() -> Source:
    return Source(_run_signature, _waiting_runs)


def proposal_source() -> Source:
    return Source(_proposal_signature, _staged_proposals)


def chat_source(folders: Callable[[], list[Path]]) -> Source:
    return Source(lambda _org: _wait_files(folders()), lambda _org: _waits(folders()))
