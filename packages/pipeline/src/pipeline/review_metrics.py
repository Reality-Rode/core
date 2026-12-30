"""Review request cohorts. Only fixed labels and counts leave the store."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

GATES = ("test", "review", "security-review")
SEVERITIES = ("unknown", "low", "medium", "high")


def load_reviews(data_dir: Path, org_id: str) -> list[dict]:
    from .review_events import load_reviews as legacy_reviews

    from .workflow_review_events import load_managed_reviews

    legacy = legacy_reviews(data_dir, org_id)
    managed = load_managed_reviews(data_dir, org_id)
    # A legacy receipt can describe a single immutable input only. Match
    # historical mirrors on the exact work item and scoped revision.
    authoritative = {
        (r["team_id"] or "default", r["workflow_run_id"], r["work_item_id"], r["gate"],
         r["predecessor_submission_ids"][0], r["input_artifact_digests"][0].removeprefix("sha256:"))
        for r in managed
        if len(r["predecessor_submission_ids"]) == len(r["input_artifact_digests"]) == 1
    }
    return [
        r for r in legacy
        if (r["team_id"], r["workflow_run_id"], r["work_item_id"], r["gate"],
            r["submission_id"], r["submission_digest"])
        not in authoritative
    ] + managed


def _ratio(count: int, n: int) -> dict:
    return {"count": count, "n": n, "value": count / n if n else None}


def _severity(finding: dict) -> str:
    if finding.get("disputed") or finding.get("confirmed") is False:
        return "unknown"
    level = finding.get("severity")
    if level == "critical":
        return "high"
    return level if level in SEVERITIES else "unknown"


def _gate(rows: list[dict]) -> dict:
    states = Counter()
    findings = {}
    returns = Counter()
    high = first = first_returns = unclassified = 0
    for row in rows:
        status = row["status"]
        if status != "decided" or row.get("decision") not in ("accept", "return"):
            states[status if status in ("open", "canceled", "conflict", "missing") else "invalid"] += 1
            continue
        states["decided"] += 1
        item = (row.get("source"), row.get("team_id"), row["workflow_run_id"], row["work_item_id"])
        causes = set()
        for finding in row["findings"]:
            key = (*item, finding["finding_id"])
            level = _severity(finding)
            findings[key] = max(level, findings.get(key, "unknown"), key=SEVERITIES.index)
            if finding.get("caused_return"):
                causes.add(level)
        returned = row["decision"] == "return"
        if returned:
            returns[item] += 1
        if row["round"] == 1:
            first += 1
            if returned:
                first_returns += 1
                high += "high" in causes
                unclassified += not causes or "unknown" in causes

    totals = Counter(findings.values())
    n = states["decided"]
    return {
        "first": _ratio(first_returns, first),
        "high": _ratio(high, first),
        "unclassified_returns": unclassified,
        "all_rounds": _ratio(sum(returns.values()), n),
        "repeat_items": sum(count > 1 for count in returns.values()),
        "coverage": _ratio(n, len(rows) - states["canceled"]),
        "requests": {key: states[key] for key in ("open", "canceled", "missing", "conflict", "invalid")},
        "findings": {key: totals[key] for key in SEVERITIES},
    }


def summarize_reviews(rows: list[dict], now: datetime | None = None) -> dict:
    """Cohort by request time, preserving first-round identity across window boundaries."""
    end = now or datetime.now(timezone.utc)
    start = end - timedelta(days=30)
    unique = {}
    for row in rows:
        if row.get("gate") not in GATES or row.get("experiment_id"):
            continue
        key = (row.get("source"), row["request_id"])
        if key in unique and unique[key] != row:
            unique[key] = {**unique[key], "status": "conflict"}
        else:
            unique[key] = row
    recent = []
    for row in unique.values():
        try:
            timestamp = datetime.fromisoformat(row["requested_at"].replace("Z", "+00:00"))
            if start <= timestamp <= end:
                recent.append(row)
        except (TypeError, ValueError, AttributeError, KeyError):
            continue
    return {
        "all": {gate: _gate([r for r in unique.values() if r["gate"] == gate]) for gate in GATES},
        "last_30_days": {gate: _gate([r for r in recent if r["gate"] == gate]) for gate in GATES},
    }
