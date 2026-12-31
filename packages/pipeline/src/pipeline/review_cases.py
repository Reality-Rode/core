"""Organization-local review candidates, approved development cases and coverage."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

from .org_resolver import confined_path, validate_slug
from .records_location import refuse_superseded

_SCHEMA = """
CREATE TABLE IF NOT EXISTS candidates (
    org TEXT NOT NULL, id TEXT NOT NULL, mechanism TEXT NOT NULL,
    criterion TEXT NOT NULL, fixture_version TEXT NOT NULL,
    PRIMARY KEY (org, id)
);
CREATE TABLE IF NOT EXISTS occurrences (
    org TEXT NOT NULL, occurrence TEXT NOT NULL, finding TEXT NOT NULL,
    request TEXT NOT NULL, candidate TEXT NOT NULL,
    PRIMARY KEY (org, occurrence)
);
CREATE TABLE IF NOT EXISTS approvals (
    org TEXT NOT NULL, candidate TEXT NOT NULL, case_id TEXT NOT NULL, case_json TEXT NOT NULL,
    reviewer TEXT NOT NULL, approved_at TEXT NOT NULL,
    PRIMARY KEY (org, candidate), UNIQUE (org, case_id)
);
CREATE TABLE IF NOT EXISTS manual_examples (
    org TEXT NOT NULL, candidate TEXT NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY (org, candidate)
);
CREATE TABLE IF NOT EXISTS results (
    org TEXT NOT NULL, case_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    passed INTEGER NOT NULL, recorded_at TEXT NOT NULL,
    PRIMARY KEY (org, case_id)
);
"""


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def store(data_dir: Path, org_id: str, *, write: bool = False) -> Iterator[sqlite3.Connection | None]:
    """Open the store inside the selected data root and scope every query by org."""
    validate_slug(org_id)
    relative = "production/review-cases.sqlite3"
    path = confined_path(data_dir, relative)
    for suffix in ("", "-journal", "-wal", "-shm"):
        entry = data_dir / (relative + suffix)
        if entry.is_symlink() or getattr(os.path, "isjunction", lambda _: False)(entry):
            raise ValueError("Review case storage must use local database files")
    if write:
        refuse_superseded(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
    elif path.is_file():
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    else:
        yield None
        return
    try:
        with db:
            if write:
                db.executescript(_SCHEMA)
                db.execute("BEGIN IMMEDIATE")
            elif not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'candidates'").fetchone():
                yield None
                return
            yield db
    finally:
        db.close()


def _findings(data_dir: Path, org_id: str) -> Iterator[tuple[dict, dict]]:
    from .review_metrics import load_reviews

    validate_slug(org_id)
    for review in load_reviews(data_dir, org_id):
        if review.get("status") != "decided" or review.get("decision") not in {"accept", "return"}:
            continue
        if review.get("environment", "production") != "production" or review.get("experiment_id"):
            continue
        if review.get("source") in {"experiment", "control", "synthetic", "drill"}:
            continue
        if review.get("org_id", org_id) != org_id or not review.get("request_id"):
            continue
        for finding in review.get("findings", []):
            if finding.get("finding_id"):
                yield review, finding


def _confirmed(finding: dict) -> bool:
    return (
        finding.get("severity") in {"low", "medium", "high", "critical"}
        and not finding.get("disputed")
        and finding.get("confirmed") is not False
    )


def _occurrence(request: dict, finding: dict) -> str:
    return digest([
        request.get("team_id"), request.get("workflow_run_id"), request.get("work_item_id"),
        request.get("gate"), finding["finding_id"],
    ])


def _candidate(finding: dict, occurrence: str) -> tuple[str, str, str, str]:
    mechanism = finding.get("failure_mechanism") or finding.get("category") or ""
    criterion = finding.get("criterion_id") or finding.get("optional_item") or ""
    version = finding.get("fixture_version") or "unversioned"
    # Where a review did not identify the requirement or mechanism, keep it on
    # its own until a human can tell whether it belongs with another incident.
    unique = "" if finding.get("failure_mechanism") and criterion and version != "unversioned" else occurrence
    candidate_id = "review-candidate-" + digest([mechanism, criterion, version, unique])
    return candidate_id, mechanism, criterion, version


def harvest(data_dir: Path, org_id: str) -> dict:
    """Record confirmed findings and retain each occurrence through repeated harvests."""
    candidates = occurrences = 0
    with store(data_dir, org_id, write=True) as db:
        for request, finding in _findings(data_dir, org_id):
            if not _confirmed(finding):
                continue
            occurrence = _occurrence(request, finding)
            candidate = _candidate(finding, occurrence)
            candidates += db.execute(
                "INSERT OR IGNORE INTO candidates VALUES (?, ?, ?, ?, ?)", (org_id, *candidate),
            ).rowcount
            occurrences += db.execute(
                "INSERT OR IGNORE INTO occurrences VALUES (?, ?, ?, ?, ?)",
                (org_id, occurrence, finding["finding_id"], request["request_id"], candidate[0]),
            ).rowcount
    return {"ok": True, "new_candidates": candidates, "new_occurrences": occurrences}


def list_candidates(data_dir: Path, org_id: str) -> list[dict]:
    with store(data_dir, org_id) as db:
        if db is None:
            return []
        rows = db.execute(
            """SELECT c.id, c.mechanism, c.criterion, c.fixture_version, count(o.finding)
               FROM candidates c JOIN occurrences o ON c.org = o.org AND c.id = o.candidate
               WHERE c.org = ? GROUP BY c.id ORDER BY c.id""",
            (org_id,),
        )
        return [
            dict(zip(("id", "mechanism", "criterion", "fixture_version", "occurrences"), row))
            for row in rows
        ]


def promote(
    data_dir: Path, org_id: str, candidate_id: str, case: dict, *, approved_by: str, split: str = "dev",
) -> None:
    """Link a human-reviewed, independently authored fixture to a quarantined candidate."""
    from .review_replay import controls_pass, load_shared_dev_cases, utc_now, validate_case

    if split != "dev":
        raise ValueError("Harvested review examples can only be promoted to development")
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise ValueError("Promotion requires a human approver")
    validate_case(case, split="dev")
    if not controls_pass(case):
        raise ValueError("The checker must reject the broken output and accept the corrected output")
    if any(existing["id"] == case["id"] for existing in load_shared_dev_cases()):
        raise ValueError("The development case ID is already in use")
    with store(data_dir, org_id, write=True) as db:
        _require_candidate(db, org_id, candidate_id)
        encoded = json.dumps(case, sort_keys=True)
        prior = db.execute(
            "SELECT case_json FROM approvals WHERE org = ? AND candidate = ?", (org_id, candidate_id),
        ).fetchone()
        if prior is not None:
            if prior[0] != encoded:
                raise ValueError("This candidate already has a different approved case")
            return
        if db.execute("SELECT 1 FROM approvals WHERE org = ? AND case_id = ?", (org_id, case["id"])).fetchone():
            raise ValueError("The development case ID is already in use")
        db.execute(
            "INSERT INTO approvals VALUES (?, ?, ?, ?, ?, ?)",
            (org_id, candidate_id, case["id"], encoded, approved_by.strip(), utc_now()),
        )
        db.execute("DELETE FROM manual_examples WHERE org = ? AND candidate = ?", (org_id, candidate_id))


def _require_candidate(db: sqlite3.Connection, org_id: str, candidate_id: str) -> None:
    if db.execute("SELECT 1 FROM candidates WHERE org = ? AND id = ?", (org_id, candidate_id)).fetchone() is None:
        raise ValueError("Unknown candidate in the selected organization")


def defer(data_dir: Path, org_id: str, candidate_id: str, *, reason: str) -> None:
    """Retain a human-review example and keep its reason outside scored cases."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("An unscored example requires a reason")
    with store(data_dir, org_id, write=True) as db:
        _require_candidate(db, org_id, candidate_id)
        if db.execute("SELECT 1 FROM approvals WHERE org = ? AND candidate = ?", (org_id, candidate_id)).fetchone():
            raise ValueError("The candidate already has an approved development case")
        db.execute(
            """INSERT INTO manual_examples VALUES (?, ?, ?)
               ON CONFLICT (org, candidate) DO UPDATE SET reason = excluded.reason""",
            (org_id, candidate_id, reason.strip()),
        )


def coverage(data_dir: Path, org_id: str) -> dict[str, int]:
    """Count distinct current high findings and their case dispositions."""
    from .review_replay import controls_pass, validate_case

    high = {
        _occurrence(request, finding)
        for request, finding in _findings(data_dir, org_id)
        if _confirmed(finding) and finding.get("severity") in {"high", "critical"}
    }
    counts = {"high_findings": len(high), "runnable": 0, "reduced": 0, "neither": len(high), "unscored": 0}
    with store(data_dir, org_id) as db:
        if db is None:
            return counts
        counts["unscored"] = db.execute(
            "SELECT count(*) FROM manual_examples WHERE org = ?", (org_id,),
        ).fetchone()[0]
        for candidate, raw in db.execute("SELECT candidate, case_json FROM approvals WHERE org = ?", (org_id,)):
            case = validate_case(json.loads(raw), split="dev")
            if not controls_pass(case):
                continue
            covered = {
                occurrence for (occurrence,) in db.execute(
                    "SELECT occurrence FROM occurrences WHERE org = ? AND candidate = ?", (org_id, candidate),
                )
            } & high
            counts[case["mode"]] += len(covered)
            counts["neither"] -= len(covered)
    return counts
