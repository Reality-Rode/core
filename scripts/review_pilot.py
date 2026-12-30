"""Compare an independent, private assignment log with production review receipts."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from pipeline import review_events, review_metrics
from pipeline.org_context import resolve_org


def utc(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("Missing offset for UTC conversion")
    return instant.astimezone(timezone.utc)


def assignments(directory: Path, org: str, start: datetime) -> list[dict]:
    paths = sorted(directory.glob("issue-*.jsonl"))
    if not paths:
        raise ValueError("No assignment files")
    rows = []
    for path in paths:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row["org"] != org or row["gate"] != "review":
                continue
            environment = row.get("environment", "production")
            if row.get("experiment_id") or environment in ("drill", "synthetic", "experiment", "control", "mock"):
                continue
            if environment != "production" or row["source"] not in ("legacy", "managed"):
                raise ValueError("Unknown assignment scope")
            if row.get("request_id") is not None and not isinstance(row["request_id"], str):
                raise ValueError("Invalid request ID")
            if row["source"] == "managed" and not isinstance(row.get("predecessor_submission_ids"), list):
                raise ValueError("Expected managed inputs")
            if not row["work_item_id"] or type(row["round"]) is not int or row["round"] < 1:
                raise ValueError("Invalid item or round")
            if row.get("request_id") == "":
                row["request_id"] = None
            row["requested_at"] = utc(row["requested_at"])
            if row["requested_at"] >= start:
                rows.append(row)
    # Stable sort preserves file and line order for ties.
    return sorted(rows, key=lambda r: r["requested_at"])


def legacy_submissions(data: Path, org: str) -> dict:
    # Metrics intentionally omit the legacy submission identity. Read it privately.
    path = review_events._path(data, org)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return {
            r["request_id"]: (r["submission_id"], r["submission_digest"])
            for r in review_events._rows(db, org)
            if r["environment"] == "production" and r["gate"] == "review"
        }


def identity(row: dict) -> tuple:
    return row["source"], row.get("request_id")


def submission(row: dict) -> tuple:
    if row["source"] == "managed":
        return tuple(row["predecessor_submission_ids"])
    return row["submission_id"], row["submission_digest"]


def reconcile(log: list[dict], reviews: list[dict], legacy: dict, start: datetime) -> dict:
    receipts = defaultdict(list)
    for row in reviews:
        if (row["gate"] == "review" and not row.get("experiment_id")
                and row.get("environment", "production") == "production"
                and utc(row["requested_at"]) >= start):
            receipts[identity(row)].append(row)

    # An unregistered assignment has no reliable retry key. Retain each such line.
    groups = {}
    for index, row in enumerate(log):
        key = identity(row) if row.get("request_id") else index
        groups.setdefault(key, []).append(row)
    sample = list(groups.values())[:20]
    matched = []
    gaps = Counter()
    retries = 0
    for group in sample:
        row = group[0]
        key = identity(row)
        candidates = receipts.get(key, [])
        if any(copy != row for copy in group) or len(candidates) > 1:
            gaps["ambiguous"] += 1
            continue
        retries += len(group) - 1
        if not row.get("request_id") or not candidates:
            gaps["unregistered"] += 1
            continue
        receipt, = candidates
        expected = legacy.get(key[1]) if key[0] == "legacy" else submission(receipt)
        if (row["work_item_id"] != receipt["work_item_id"]
                or row["round"] != receipt["round"]
                or row["requested_at"] != utc(receipt["requested_at"])
                or not expected or submission(row) != expected):
            gaps["mismatch"] += 1
            continue
        matched.append(receipt)

    # A receipt alone cannot supply an assignment. Flag potential omissions separately.
    cutoff = sample[-1][0]["requested_at"] if len(sample) == 20 else None
    unlogged = sum(
        key not in groups and (cutoff is None or utc(row["requested_at"]) <= cutoff)
        for key, rows in receipts.items() for row in rows
    )
    return {
        "target": 20, "assigned": len(sample), "matched": len(matched),
        "retries": retries, "unlogged_receipts": unlogged,
        "gaps": {name: gaps[name] for name in ("unregistered", "ambiguous", "mismatch")},
        "registered": review_metrics.summarize_reviews(matched)["all"]["review"],
    }


def report(directory: Path) -> dict:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8-sig"))
    if (manifest["gate"] != "review" or manifest["limit"] != 20
            or manifest["logs"] != "issue-*.jsonl"):
        raise ValueError("Unexpected pilot definition")
    start = utc(manifest["start"])
    if utc(manifest["declared_at"]) > start:
        raise ValueError("Late declaration")
    repo = Path(manifest["repo"])
    if not repo.is_absolute() or not repo.is_dir():
        raise ValueError("Expected an absolute checkout path")
    org = resolve_org(repo, manifest["org"])
    log = assignments(directory, org.org_id, start)
    reviews = review_metrics.load_reviews(org.data_dir, org.org_id)
    return reconcile(log, reviews, legacy_submissions(org.data_dir, org.org_id), start)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Private directory containing manifest.json and logs")
    try:
        result = report(parser.parse_args().directory)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        raise SystemExit("Cannot reconcile. Check the private manifest, log rows and selected store.") from None
    print(json.dumps(result, indent=2))
