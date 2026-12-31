"""Reconcile an operator's intake with local turns and independent observations.

Only fixed labels, counts and intake ordinals leave this module. The operator
must protect the input files from workers. This is not an authorization gate.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import hmac
import json
import secrets
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from .dashboard_export import _pearson_or_none, is_workflow_complete_run
from .org_resolver import confined_path
from .records_location import refuse_superseded


Identifier = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S+$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
WriterKeys = Mapping[str, bytes]


class _Binding(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    org_id: Identifier
    job_id: Identifier
    run_id: Identifier
    operation_id: Identifier
    revision: Identifier
    # Legacy intake still contributes to the denominator, never to verified credit.
    input_sha256: Digest | None = None
    worker_id: Identifier | None = None
    verifier_id: Identifier | None = None
    owner_id: Identifier | None = None
    mac: Digest | None = None

    def writer(self) -> str:
        participants = {"intake", self.worker_id, self.verifier_id, self.owner_id}
        if not (self.worker_id and self.verifier_id and self.owner_id and self.input_sha256) or len(participants) != 4:
            raise ValueError("Require exact input and distinct intake, worker, verifier and owner")
        if isinstance(self, Evidence):
            return self.verifier_id
        if isinstance(self, Decision):
            return self.owner_id
        return "intake"

    def matches(self, job: Job) -> bool:
        return all(getattr(self, name) == getattr(job, name) for name in _Binding.model_fields if name != "mac")


class Job(_Binding):
    approval_required: bool
    eval_score: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class Evidence(_Binding):
    effect: Literal["passed", "failed", "unverified"]


class Decision(_Binding):
    approval: Literal["accepted", "rejected"]


_FILES = {Job: "production/intake.jsonl", Evidence: "production/evidence.jsonl",
          Decision: "production/decisions.jsonl"}


def _mac(row: _Binding, key: bytes) -> str:
    if not isinstance(key, bytes) or len(key) != 32:
        raise ValueError("A separate 32-byte writer key is required")
    message = json.dumps(
        ["outcome-v1", _FILES[type(row)], row.model_dump(exclude={"mac"})],
        sort_keys=True, separators=(",", ":"),
    ).encode("ascii")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def seal(row: Job | Evidence | Decision, *, writer_id: str, key: bytes) -> dict[str, Any]:
    """Create a receipt with the caller's own key. The reader pins trusted keys separately."""
    if row.mac is not None or row.writer() != writer_id:
        raise ValueError("Unexpected writer or already sealed receipt")
    return {**row.model_dump(), "mac": _mac(row, key)}


def append_receipt(data_dir: Path, row: Job | Evidence | Decision, *, writer_id: str, key: bytes) -> None:
    """Append only. A repeated job or attempt makes the corresponding result ambiguous."""
    refuse_superseded(data_dir)
    receipt = seal(row, writer_id=writer_id, key=key)
    path = confined_path(data_dir, _FILES[type(row)])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as stream:
        stream.write(json.dumps(receipt).encode("ascii") + b"\n")


def _authenticated(row: _Binding, keys: WriterKeys) -> bool:
    try:
        key = keys.get(row.writer())
        if key is None:
            return False
        return row.mac is not None and hmac.compare_digest(row.mac, _mac(row, key))
    except ValueError:
        return False


_Label = TypeVar("_Label", Evidence, Decision)


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Ambiguous JSON object")
    return obj


def read_writer_keys(source: str, org_id: str) -> dict[str, bytes]:
    """Decode one trusted organization key map from a dedicated input stream."""
    try:
        config = json.loads(source, object_pairs_hook=_unique_keys)
        if not isinstance(config, dict) or set(config) != {org_id} or not isinstance(config[org_id], dict):
            raise ValueError
        keys = {name: bytes.fromhex(value) for name, value in config[org_id].items()}
        if ("intake" not in keys or any(len(key) != 32 for key in keys.values())
                or len(set(keys.values())) != len(keys)):
            raise ValueError
        return keys
    except (TypeError, ValueError, RecursionError):
        raise ValueError("Invalid outcome writer configuration for selected organization") from None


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


def _unique_receipts(rows: list[_Label]) -> dict[str, _Label]:
    jobs = Counter(row.job_id for row in rows)
    runs = Counter(row.run_id for row in rows)
    return {
        row.job_id: row for row in rows
        if jobs[row.job_id] == runs[row.run_id] == 1
    }


def _from_receipts(
    jobs: list[Job],
    runs: list[dict[str, Any]],
    evidence: list[Evidence],
    decisions: list[Decision],
    *,
    keys: WriterKeys,
    invalid_rows: int = 0,
) -> dict[str, Any]:
    # The trust map comes from the operator, never from a receipt or a worker run.
    if any(not isinstance(key, bytes) for key in keys.values()) or len(set(keys.values())) != len(keys):
        keys = {}
    # Authenticate before joining, but count duplicates before discarding bad signatures.
    rejected = {row.job_id for row in jobs if not _authenticated(row, keys)}
    observations = [r for r in _unique_receipts(evidence).values() if _authenticated(r, keys)]
    approvals = [r for r in _unique_receipts(decisions).values() if _authenticated(r, keys)]
    return _reconcile(jobs, runs, observations, approvals, rejected=rejected, invalid_rows=invalid_rows)


def _reconcile(
    jobs: list[Job],
    runs: list[dict[str, Any]],
    evidence: list[Evidence],
    decisions: list[Decision],
    *,
    rejected: set[str] | None = None,
    invalid_rows: int = 0,
) -> dict[str, Any]:
    """Join trusted in-memory fixtures or prechecked receipts. Never ingest files here."""
    rejected = rejected or set()
    attempts = defaultdict(list)
    for run in runs:
        attempts[(run.get("org_id", "default"), run["id"])].append(run)
    job_counts = Counter(job.job_id for job in jobs)
    run_counts = Counter(job.run_id for job in jobs)
    observations = _unique_receipts(evidence)
    approvals = _unique_receipts(decisions)
    observed = {row.job_id for row in evidence}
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
        trusted = job.job_id not in rejected
        observation = observations.get(job.job_id)
        decision = approvals.get(job.job_id)
        if not (run and trusted and observation and observation.matches(job)):
            observation = None
        if not (run and trusted and decision and decision.matches(job)):
            decision = None
        approval = "not_required"
        if job.approval_required or not trusted:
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
        elif not trusted:
            status, reason = "pending", "Intake not authenticated"
        elif not observation:
            reason = "Stale or conflicting evidence" if job.job_id in observed else "Awaiting independent check"
            status = "pending"
        elif effect == "unverified":
            status, reason = "pending", "Independent result unknown"
        elif policy == "unknown":
            status, reason = "pending", "Policy result unknown"
        else:
            status, reason = "verified", "Policy and independent check passed"

        details.append({
            "number": number, "status": status, "policy": policy, "declared": declared,
            "effect": effect, "approval": approval, "reason": reason,
        })
        if effect in ("passed", "failed"):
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


def load_outcomes(data_dir: Path, org_id: str, *, keys: WriterKeys | None = None) -> dict[str, Any]:
    jobs, invalid = _rows(data_dir, "production/intake.jsonl", org_id, Job)
    if not jobs:
        return _reconcile([], [], [], [], invalid_rows=invalid)
    runs, bad_runs = _rows(data_dir, "role-runs.jsonl", org_id, None)
    evidence, bad_evidence = _rows(data_dir, "production/evidence.jsonl", org_id, Evidence)
    decisions, bad_decisions = _rows(data_dir, "production/decisions.jsonl", org_id, Decision)
    return _from_receipts(
        jobs, runs, evidence if not bad_evidence else [], decisions if not bad_decisions else [],
        keys={} if invalid or bad_runs else keys or {},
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
    # Require the positive and negative paths to pass the same authentication checks.
    keys = {name: secrets.token_bytes(32) for name in ("intake", "reader", "owner")}
    binding = dict(org_id="default", operation_id="o1", revision="current",
                   input_sha256=hashlib.sha256(b"build").hexdigest(),
                   worker_id="worker", verifier_id="reader", owner_id="owner")

    attempts = {1: first.run_id, 2: repeat.run_id}

    def signed(model, n, **fields):
        row = model(**{**binding, "job_id": f"j{n}", "run_id": attempts.get(n, f"r{n}"), **fields})
        return model(**seal(row, writer_id=row.writer(), key=keys[row.writer()]))

    jobs = [signed(Job, n, approval_required=False) for n in range(1, 7)]
    runs = [dict(id=attempts.get(n, f"r{n}"), outcome="passed", compliant=True) for n in range(1, 6)]
    duplicate = signed(Evidence, 4, effect="passed")
    forged = Evidence(**seal(Evidence(**binding, job_id="j5", run_id="r5", effect="passed"),
                             writer_id="reader", key=keys["owner"]))
    evidence = [
        signed(Evidence, 1, effect=first.verification),
        signed(Evidence, 2, effect=repeat.verification),
        signed(Evidence, 3, revision="old", effect="passed"),
        duplicate, duplicate, forged, signed(Evidence, 6, effect="passed"),
    ]
    rows = _from_receipts(jobs, runs, evidence, [], keys=keys)["job_outcomes"]["jobs"]
    checks = {
        "Fresh write verifies": (first.passed and rows[0]["status"] == "verified", rows[0]),
        "No-op cannot reuse a prior write": (not repeat.passed and rows[1]["status"] == "failed", rows[1]),
        "Stale revision stays unverified": (
            all(r["status"] == "pending" and r["effect"] == "unverified" for r in rows[2:5]), rows[2]),
        "Intake without a run stays visible": (rows[5]["status"] == "missing", rows[5]),
    }
    now = datetime.now(timezone.utc).isoformat()
    return [
        dict(task_id=name, agent_id="outcome-integrity", passed=passed, verification=row["effect"],
             score=float(passed), faults=[] if passed else ["outcome-integrity"], timestamp=now)
        for name, (passed, row) in checks.items()
    ]
