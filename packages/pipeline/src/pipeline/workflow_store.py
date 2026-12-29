"""SQLite persistence for a managed workflow in the organization's data directory."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

Record = dict[str, Any]


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value).encode()).hexdigest()


def snapshot_digest(spec: Record, baseline: str, team_id: str | None) -> str:
    """Bind attributed runs to their team and preserve pre-team approval subjects."""
    subject = {"workflow": spec, "baseline": baseline}
    if team_id is not None:
        subject["team_id"] = team_id
    return digest(subject)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL,
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    assignment_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    command_digest TEXT NOT NULL,
    record TEXT NOT NULL,
    receipt TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_run ON events (run_id);
CREATE TABLE IF NOT EXISTS outbox (
    effect_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    record TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS outbox_run ON outbox (run_id);
CREATE TABLE IF NOT EXISTS project_sources (
    assignment_id TEXT PRIMARY KEY REFERENCES assignments(assignment_id),
    sources TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS broker_runs (
    run_id TEXT PRIMARY KEY REFERENCES runs(run_id),
    catalog_digest TEXT,
    task TEXT
);
"""


class WorkflowStore:
    """A local SQLite file. Open a fresh connection for each read or write."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def transaction(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def get_run(self, run_id: str, *, organization_id: str | None = None) -> Record | None:
        with self.transaction(write=False) as db:
            if organization_id is None:
                return read_run(db, run_id)
            row = db.execute(
                "SELECT state FROM runs WHERE run_id = ? AND organization_id = ?",
                (run_id, organization_id),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def get_assignment(self, assignment_id: str) -> Record | None:
        with self.transaction(write=False) as db:
            return read_assignment(db, assignment_id)

    def list_events(self, run_id: str) -> list[Record]:
        with self.transaction(write=False) as db:
            return list(_records(db.execute(
                "SELECT record FROM events WHERE run_id = ? ORDER BY rowid", (run_id,)
            )))

    def list_outbox(self, run_id: str) -> list[Record]:
        with self.transaction(write=False) as db:
            return read_outbox(db, run_id)


def read_run(db: sqlite3.Connection, run_id: str) -> Record | None:
    row = db.execute("SELECT state FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    return json.loads(row[0]) if row else None


def write_run(db: sqlite3.Connection, run: Record) -> None:
    db.execute("UPDATE runs SET state = ? WHERE run_id = ?", (canonical_json(run), run["run_id"]))


def read_assignment(db: sqlite3.Connection, assignment_id: str) -> Record | None:
    row = db.execute(
        "SELECT snapshot FROM assignments WHERE assignment_id = ?", (assignment_id,)
    ).fetchone()
    return json.loads(row[0]) if row else None


def write_assignment(db: sqlite3.Connection, assignment: Record) -> None:
    db.execute(
        "INSERT INTO assignments VALUES (?, ?, ?)",
        (assignment["assignment_id"], assignment["run_id"], canonical_json(assignment)),
    )


def read_event(db: sqlite3.Connection, event_id: str) -> tuple[str, Record] | None:
    row = db.execute(
        "SELECT command_digest, receipt FROM events WHERE event_id = ?", (event_id,)
    ).fetchone()
    return (row[0], json.loads(row[1])) if row else None


def write_event(db: sqlite3.Connection, event: Record, command_digest: str, receipt: Record) -> None:
    db.execute(
        "INSERT INTO events VALUES (?, ?, ?, ?, ?)",
        (event["event_id"], event["run_id"], command_digest, canonical_json(event), canonical_json(receipt)),
    )


def _records(rows: sqlite3.Cursor) -> Iterator[Record]:
    for (record,) in rows:
        yield json.loads(record)


def read_outbox(db: sqlite3.Connection, run_id: str) -> list[Record]:
    return list(_records(db.execute(
        "SELECT record FROM outbox WHERE run_id = ? ORDER BY rowid", (run_id,)
    )))


def read_effect(db: sqlite3.Connection, effect_id: str) -> Record | None:
    row = db.execute("SELECT record FROM outbox WHERE effect_id = ?", (effect_id,)).fetchone()
    return json.loads(row[0]) if row else None


def enqueue(db: sqlite3.Connection, effect: Record) -> None:
    db.execute(
        "INSERT INTO outbox VALUES (?, ?, ?)",
        (effect["effect_id"], effect["run_id"], canonical_json(effect)),
    )


def write_effect(db: sqlite3.Connection, effect: Record) -> None:
    db.execute(
        "UPDATE outbox SET record = ? WHERE effect_id = ?",
        (canonical_json(effect), effect["effect_id"]),
    )
