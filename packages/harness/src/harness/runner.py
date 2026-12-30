"""Multi-run eval runner with fault injection, pass^k, and judge."""
from __future__ import annotations

import datetime
import json
import uuid
from copy import deepcopy
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Callable, Literal

from .faults import apply_faults, FaultInjector
from .judges import DeterministicChecker, StubLLMJudge
from .verifier import OutcomeVerifier, SystemOfRecord, start_trial


def to_eval_record(run: RunResult, *, agent_id: str = "harness", faults: list[str] | None = None) -> dict:
    """Map RunResult to EvalRun shape for metrics ingestion."""
    score = 1.0 if run.passed else 0.0
    return {
        "task_id": run.task,
        "agent_id": agent_id,
        "passed": run.passed,
        "score": score,
        "faults": faults or [],
        "timestamp": datetime.datetime.utcnow().isoformat(),
    }


@dataclass
class RunResult:
    run_id: str
    task: str
    passed: bool
    reason: str
    output: Any = None
    exception: str | None = None
    verification: Literal["passed", "failed", "unverified"] = "unverified"


def _default_agent(task: str, sor: SystemOfRecord) -> dict[str, Any]:
    """Stub agent that correctly records its side-effect to SOR."""
    payload = {"status": "ok", "answer": f"response to {task}"}
    sor.record("status", "ok")
    return payload


class EvalRunner:
    """Run N times; deterministic + SOR verifier + LLM judge (threshold)."""

    def __init__(self, verifier: OutcomeVerifier | None = None, judge_threshold: float = 0.5) -> None:
        self.verifier = verifier or OutcomeVerifier()
        self.checker = DeterministicChecker()
        self.judge = StubLLMJudge()
        self.judge_threshold = judge_threshold

    def run_single(
        self,
        agent_fn: Callable[[str, SystemOfRecord], Any],
        task: str,
        expected: dict[str, Any] | None = None,
        faults: list[FaultInjector] | None = None,
    ) -> RunResult:
        run_id = str(uuid.uuid4())
        verification: Literal["passed", "failed", "unverified"] = "unverified"
        try:
            expected = deepcopy(expected or {})
            fn = apply_faults(agent_fn, faults or [])
            sor, finish = start_trial(self.verifier.sor, expected)
            try:
                output = fn(task, sor)
            finally:
                writes = finish()
            if writes is None:
                raise RuntimeError("Backing store did not acknowledge the write")
            passed = True
            reason = "completed"

            # 1. Deterministic checks
            if isinstance(output, dict) and expected:
                ok, msg = self.checker.schema_check(output, list(expected.keys()))
                if not ok:
                    passed, reason = False, msg

            # 2. Check the side-effect independently of the payload verdict.
            if expected:
                ok, msg = self.verifier.verify_trial(expected, writes)
                verification = "passed" if ok else "failed"
                if passed and not ok:
                    passed, reason = False, msg

            # 3. LLM judge (if output; fail below threshold)
            if passed and output:
                score, jreason = self.judge.judge(task, str(output), "task success")
                if score < self.judge_threshold:
                    passed, reason = False, f"judge score {score} < {self.judge_threshold}: {jreason}"

        except Exception as e:
            output = None
            passed = False
            reason = str(e)
        return RunResult(
            run_id=run_id,
            task=task,
            passed=passed,
            reason=reason,
            output=output,
            exception=reason if not passed else None,
            verification=verification,
        )

    def run_n(
        self,
        agent_fn: Callable[[str, SystemOfRecord], Any],
        task: str,
        n: int = 5,
        expected: dict[str, Any] | None = None,
        faults: list[FaultInjector] | None = None,
    ) -> list[RunResult]:
        return [self.run_single(agent_fn, task, expected, faults) for _ in range(n)]

    def pass_k(self, results: list[RunResult], k: int = 3) -> float:
        """Fraction of non-overlapping k-groups where ALL passed."""
        if k <= 0 or len(results) < k:
            return 0.0
        groups = [results[i : i + k] for i in range(0, len(results) - k + 1, k)]
        all_pass = sum(1 for g in groups if all(r.passed for r in g))
        return all_pass / len(groups) if groups else 0.0

    def export_jsonl(self, results: list[RunResult], path: Path | str = "results/eval.jsonl") -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            for r in results:
                f.write(json.dumps(asdict(r)) + "\n")

    def export_eval_jsonl(self, results: list[RunResult], path: Path | str = "results/eval.jsonl") -> None:
        """Include the independent effect in JSONL. Keep to_eval_record compatible with EvalRun."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            for r in results:
                rec = {**to_eval_record(r), "run_id": r.run_id, "verification": r.verification}
                f.write(json.dumps(rec) + "\n")
