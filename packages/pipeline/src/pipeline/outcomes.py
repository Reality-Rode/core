"""Reconcile an operator's intake with local turns and independent observations.

Only fixed labels, counts and intake ordinals leave this module. The operator
must protect the input files from workers. This is not an authorization gate.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from .dashboard_export import _pearson_or_none, is_workflow_complete_run
from .org_resolver import confined_path


Identifier = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S+$")]


class _Binding(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    org_id: Identifier
    job_id: Identifier
    run_id: Identifier
    operation_id: Identifier
    revision: Identifier

    def matches(self, job: Job) -> bool:
        return all(getattr(self, name) == getattr(job, name) for name in _Binding.model_fields)


class Job(_Binding):
    approval_required: bool
    eval_score: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class Evidence(_Binding):
    effect: Literal["passed", "failed"]


class Decision(_Binding):
    approval: Literal["accepted", "rejected"]


_Label = TypeVar("_Label", Evidence, Decision)


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Ambiguous JSON object")
    return obj


def _rows(
    root: Path, name: str, org_id: str, model: type[_Binding] | None,
) -> tuple[list[Any], int]:
    """Read a single organization's snapshots. Never combine worktree histories."""
    rows = []
    invalid = 0
    try:
        path = confined_path(root, name)
        if not path.is_file():
            return [], 0
        with path.open("rb") as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line, object_pairs_hook=_unique_keys)
                    if not isinstance(row, dict):
                        raise ValueError("Expected an object")
                    if row.get("org_id", "default") != org_id:
                        continue
                    if model is not None:
                        rows.append(model.model_validate(row))
                    elif isinstance(row.get("id"), str) and row["id"] and not is_workflow_complete_run(row):
                        rows.append(row)
                except (ValueError, RecursionError):
                    invalid += 1
    except (OSError, ValueError, RuntimeError):
        # A partial read must never certify the first half of a conflicting pair.
        return [], invalid + 1
    return rows, invalid


def _by_job(rows: list[_Label]) -> dict[str, list[_Label]]:
    index = defaultdict(list)
    for row in rows:
        index[row.job_id].append(row)
    return index


def _single_match(job: Job, candidates: list[_Label]) -> _Label | None:
    if len(candidates) == 1 and candidates[0].matches(job):
        return candidates[0]
    return None


def _reconcile(
    jobs: list[Job],
    runs: list[dict[str, Any]],
    evidence: list[Evidence],
    decisions: list[Decision],
    *,
    invalid_rows: int = 0,
) -> dict[str, Any]:
    """Join one organization's snapshot by exact identity, never by task name or recency."""
    attempts = defaultdict(list)
    for run in runs:
        attempts[(run.get("org_id", "default"), run["id"])].append(run)
    job_counts = Counter(job.job_id for job in jobs)
    run_counts = Counter(job.run_id for job in jobs)
    observations = _by_job(evidence)
    approvals = _by_job(decisions)
    details = []
    scores, effects = [], []
    labeled = known_claims = silent = 0
    for number, job in enumerate(jobs, 1):
        turns = attempts[job.org_id, job.run_id]
        ambiguous = job_counts[job.job_id] > 1 or run_counts[job.run_id] > 1 or len(turns) > 1
        run = turns[0] if turns and not ambiguous else {}
        compliant = run.get("compliant")
        policy = "passed" if compliant is True else "failed" if compliant is False else "unknown"
        declared = run.get("outcome")
        if declared not in ("passed", "failed"):
            declared = "unknown"
        candidates = observations[job.job_id]
        observation = _single_match(job, candidates) if run else None
        decision = _single_match(job, approvals[job.job_id]) if run else None
        approval = "not_required"
        if job.approval_required:
            approval = decision.approval if decision else "pending"
        effect = observation.effect if observation else "unverified"
        if ambiguous:
            status, reason = "pending", "Conflicting intake or run IDs"
        elif not run:
            status, reason = "missing", "No recorded run"
        elif policy == "failed":
            status, reason = "failed", "Policy check failed"
        elif effect == "failed":
            status, reason = "failed", "Independent check failed"
        elif not observation:
            reason = "Stale or conflicting evidence" if candidates else "Awaiting independent check"
            status = "pending"
        elif policy == "unknown":
            status, reason = "pending", "Policy result unknown"
        else:
            status, reason = "verified", "Policy and independent check passed"

        details.append({
            "number": number, "status": status, "policy": policy, "declared": declared,
            "effect": effect, "approval": approval, "reason": reason,
        })
        if observation:
            labeled += 1
            if declared != "unknown":
                known_claims += 1
                silent += int(declared == "passed" and effect == "failed")
            if job.eval_score is not None:
                scores.append(job.eval_score)
                effects.append(float(effect == "passed"))

    counts = Counter(row["status"] for row in details)
    correlation = _pearson_or_none(scores, effects)
    return {
        "job_outcomes": {
            "expected": len(jobs),
            **{name: counts[name] for name in ("missing", "pending", "failed", "verified")},
            "labeled": labeled,
            "label_coverage": labeled / len(jobs) if jobs else None,
            "paired": len(scores),
            "correlation": round(correlation, 6) if correlation is not None else None,
            "invalid_rows": invalid_rows,
            "jobs": details,
        },
        "silent_failure_rate": (
            {"value": silent / known_claims, "n": known_claims, "failed": silent}
            if known_claims else None
        ),
    }


def load_outcomes(data_dir: Path, org_id: str) -> dict[str, Any]:
    jobs, invalid = _rows(data_dir, "production/intake.jsonl", org_id, Job)
    if not jobs:
        return _reconcile([], [], [], [], invalid_rows=invalid)
    runs, bad_runs = _rows(data_dir, "role-runs.jsonl", org_id, None)
    evidence, bad_evidence = _rows(data_dir, "production/evidence.jsonl", org_id, Evidence)
    decisions, bad_decisions = _rows(data_dir, "production/decisions.jsonl", org_id, Decision)
    return _reconcile(
        jobs, runs, evidence, decisions,
        invalid_rows=invalid + bad_runs + bad_evidence + bad_decisions,
    )


def outcome_evals() -> list[dict[str, Any]]:
    """Offline controls for Evals. These are never included in production labels."""
    from harness.runner import EvalRunner

    def write(task, sor):
        sor.record("build", "current")
        return {"build": "current"}

    runner = EvalRunner()
    expected = {"build": "current"}
    first = runner.run_single(write, "build", expected)
    repeat = runner.run_single(lambda task, sor: dict(expected), "build", expected)
    binding = dict(org_id="default", job_id="j1", run_id="r1", operation_id="o1", revision="current")
    jobs = [
        Job(**binding, approval_required=False),
        Job(**{**binding, "job_id": "j2", "run_id": "r2"}, approval_required=False),
    ]
    stale = Evidence(**{**binding, "revision": "old"}, effect="passed")
    report = _reconcile(jobs, [{"id": "r1", "outcome": "passed", "compliant": True}], [stale], [])
    rows = report["job_outcomes"]["jobs"]
    checks = {
        "Fresh write verifies": first.passed and first.verification == "passed",
        "No-op cannot reuse a prior write": not repeat.passed and repeat.verification == "failed",
        "Stale revision stays unverified": rows[0]["status"] == "pending" and rows[0]["effect"] == "unverified",
        "Intake without a run stays visible": rows[1]["status"] == "missing",
    }
    now = datetime.now(timezone.utc).isoformat()
    return [
        dict(task_id=name, agent_id="outcome-integrity", passed=passed,
             score=float(passed), faults=[] if passed else ["outcome-integrity"], timestamp=now)
        for name, passed in checks.items()
    ]
