"""CI gate entrypoint: run example suite, export JSONL, gate on pass^k."""
from __future__ import annotations

import sys
from pathlib import Path

from .runner import EvalRunner, _default_agent


def main() -> None:
    runner = EvalRunner(judge_threshold=0.5)
    tasks = [
        ("task1", {"status": "ok"}),
        ("task2", {"status": "ok"}),
        ("task3", {"status": "ok"}),
    ]
    all_results: list = []
    for task, exp in tasks:
        res = runner.run_n(_default_agent, task, n=3, expected=exp)
        all_results.extend(res)

    out_path = Path("results/harness.jsonl")
    runner.export_eval_jsonl(all_results, out_path)
    pk = runner.pass_k(all_results, k=3)
    baseline = 1.0
    print(f"pass^3={pk:.2f} (baseline {baseline}) | results -> {out_path}")
    if pk < baseline:
        print("CI gate FAIL")
        sys.exit(1)
    print("CI gate PASS")
    sys.exit(0)


if __name__ == "__main__":
    main()