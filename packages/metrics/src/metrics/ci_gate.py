"""CI gate: exit 1 on baseline regression."""
import json
import sys
from pathlib import Path

from .metrics import (
    load_jsonl,
    load_json,
    compute_all_metrics,
    compare_to_baselines,
    EvalRun,
    ProductionOutcome,
    KnowledgeConsult,
    JudgeLabel,
)


def main() -> int:
    root = Path(__file__).parent.parent.parent
    fixtures = root / "tests" / "fixtures"
    evals = load_jsonl(fixtures / "eval.jsonl", EvalRun)
    prods = load_json(fixtures / "prod.json", ProductionOutcome)
    knowledge = load_jsonl(fixtures / "knowledge.jsonl", KnowledgeConsult)
    judges = load_json(fixtures / "judges.json", JudgeLabel)

    metrics = compute_all_metrics(evals, prods, knowledge, judges)
    baselines_path = root / "baselines.json"
    baselines = json.loads(baselines_path.read_text())
    failures = compare_to_baselines(metrics, baselines)
    if failures:
        for f in failures:
            print("BASELINE FAIL:", f, file=sys.stderr)
        return 1
    print("All baselines passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
