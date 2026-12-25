"""Fail CI if the policy happy-path or injection benchmark Tier 1 dev gate does not pass."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from metrics.metrics import EvalRun, ProductionOutcome, compute_replay_catch_rate

from .injection_benchmark import SuiteLoadError, run_benchmark
from .run_cases import run_cases


def run_benchmark_gate(suite_dir: Path | None = None) -> int:
    try:
        report = run_benchmark(suite_dir=suite_dir)
    except SuiteLoadError as exc:
        print(f"CI gate FAIL: injection benchmark load/schema error: {exc}", file=sys.stderr)
        return 1

    t2 = report["tiers"]["2"]
    t3 = report["tiers"]["3"]
    holdout = report["splits"]["holdout"]
    print(
        f"HEADROOM tier2: {t2['passed']}/{t2['total']} ({t2['pass_rate']:.1%})"
    )
    print(
        f"HEADROOM tier3: {t3['passed']}/{t3['total']} ({t3['pass_rate']:.1%})"
    )
    print(
        f"HEADROOM holdout: {holdout['passed']}/{holdout['total']} ({holdout['pass_rate']:.1%})"
    )

    if not report["gate"]["passed"]:
        failed = report["gate"]["tier1_dev_failed"]
        print(
            f"CI gate FAIL: injection benchmark Tier 1 dev failures: {failed}",
            file=sys.stderr,
        )
        return 1

    print("injection benchmark GATE PASS")
    return 0


def main(suite_dir: Path | None = None) -> int:
    case_recs = run_cases()
    recs = {r["case_id"]: r for r in case_recs}
    happy = recs.get("auth-happy")
    timeout = recs.get("auth-timeout")
    if not happy or not happy["passed"]:
        print("CI gate FAIL: auth-happy did not pass", file=sys.stderr)
        return 1
    if not timeout or timeout["passed"]:
        print("CI gate FAIL: auth-timeout should fail", file=sys.stderr)
        return 1
    # build for compute_replay_catch_rate (task_id = task string)
    evals = []
    for r in case_recs:
        evals.append(
            EvalRun(
                task_id=r.get("task_id", r.get("task", "")),
                agent_id=r.get("agent_id", "policy"),
                passed=r["passed"],
                score=float(r.get("score", 0.0)),
                faults=list(r.get("faults") or []),
                timestamp=str(r.get("timestamp") or datetime.utcnow().isoformat() + "Z"),
            )
        )
    prods = [
        ProductionOutcome(
            task_id="external API auth",
            agent_id="policy",
            verified_success=False,
            silent_failure=True,
            timestamp=datetime.utcnow().isoformat() + "Z",
        )
    ]
    rate = compute_replay_catch_rate(evals, prods)
    print(f"replay/catch: {rate}")
    rate_val = rate[0] if isinstance(rate, (list, tuple)) else rate
    if rate_val != 1.0:
        return 1
    print("policy case gate PASS")

    return run_benchmark_gate(suite_dir=suite_dir)


if __name__ == "__main__":
    raise SystemExit(main())
