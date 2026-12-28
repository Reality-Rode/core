"""Glue: KnowledgeStore + EvalRunner + metrics, no paid APIs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from closedloop.closedloop import ProductionFailure, append_eval_case, write_proposal
from harness.runner import EvalRunner, RunResult, to_eval_record
from harness.verifier import SystemOfRecord
from knowledge.store import KnowledgeStore
from metrics.metrics import (
    EvalRun,
    KnowledgeConsult,
    ProductionOutcome,
    compute_all_metrics,
    export_dashboard,
    load_harness_jsonl,
)


def find_knowledge_dir(start: Path | None = None) -> Path:
    here = (start or Path(__file__)).resolve()
    for parent in [here, *here.parents]:
        cand = parent / "knowledge"
        if cand.is_dir() and (parent / "pyproject.toml").is_file() and (parent / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return cand
    raise RuntimeError("RealityRode knowledge corpus not found")


def knowledge_agent(
    store: KnowledgeStore,
    consults: list[KnowledgeConsult],
) -> Callable[[str, SystemOfRecord], dict[str, Any]]:
    """Harness agent: search knowledge, log consult, write SOR status=ok if any hit."""

    def agent(task: str, sor: SystemOfRecord) -> dict[str, Any]:
        run_id = task.replace(" ", "-")[:32]
        hits = store.search(query=task)
        if not hits:
            for tok in task.replace("-", " ").split():
                if len(tok) < 3:
                    continue
                hits = store.search(query=tok)
                if hits:
                    break
        if hits:
            doc = hits[0]
            consults.append(KnowledgeConsult(run_id=run_id, doc_id=doc.id, used=True))
            sor.record("status", "ok")
            return {"status": "ok", "answer": doc.id, "knowledge_id": doc.id}
        consults.append(KnowledgeConsult(run_id=run_id, doc_id="", used=False))
        sor.record("status", "miss")
        return {"status": "miss", "answer": "no knowledge"}

    return agent


def _runs_to_eval(results: list[RunResult]) -> list[EvalRun]:
    return [EvalRun(**to_eval_record(r, agent_id="pipeline")) for r in results]


def run_flow(
    *,
    knowledge_dir: Path | None = None,
    tasks: list[str] | None = None,
    dashboard_path: Path | None = None,
) -> dict[str, Any]:
    """Run knowledge-backed evals and export a dashboard dict."""
    store = KnowledgeStore(knowledge_dir or find_knowledge_dir())
    consults: list[KnowledgeConsult] = []
    runner = EvalRunner()
    agent = knowledge_agent(store, consults)
    tasks = tasks or ["oauth auth", "zzzz-unknown-topic"]
    results: list[RunResult] = []
    for task in tasks:
        expected = {"status": "ok"} if "auth" in task.lower() else {"status": "miss"}
        results.append(runner.run_single(agent, task, expected=expected))

    evals = _runs_to_eval(results)
    prods = [
        ProductionOutcome(
            task_id=r.task,
            agent_id="pipeline",
            verified_success=r.passed,
            silent_failure=not r.passed,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        for r in results
    ]
    dashboard = compute_all_metrics(evals, prods, consults, [])
    if dashboard_path:
        export_dashboard(dashboard, dashboard_path)
    return {
        "results": results,
        "consults": consults,
        "dashboard": dashboard,
        "evals": evals,
        "prods": prods,
    }


def close_loop_on_miss(
    *,
    task_id: str,
    evals: list[EvalRun],
    prods: list[ProductionOutcome],
    dest_dir: Path,
    eval_jsonl: Path,
) -> dict[str, Any]:
    """Turn a miss into a knowledge proposal + failing eval; catch rate should rise."""
    failure = ProductionFailure(
        task_id=task_id,
        agent_id="pipeline",
        error=f"no knowledge for {task_id}",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    proposal = write_proposal(failure, dest_dir=dest_dir)
    append_eval_case(failure, eval_jsonl)
    extra = load_harness_jsonl(eval_jsonl)
    updated_evals = list(evals) + extra
    updated_prods = list(prods) + [
        ProductionOutcome(
            task_id=task_id,
            agent_id="pipeline",
            verified_success=False,
            silent_failure=True,
            timestamp=failure.timestamp,
        )
    ]
    before = compute_all_metrics(evals, updated_prods, [], [])
    after = compute_all_metrics(updated_evals, updated_prods, [], [])
    return {
        "proposal": str(proposal),
        "before_catch": before["retrospective_catch_rate"]["value"],
        "after_catch": after["retrospective_catch_rate"]["value"],
    }


def main() -> None:
    pkg = Path(__file__).resolve().parents[2]
    core = Path(__file__).resolve().parents[4]
    out = pkg / "dashboard.json"
    payload = run_flow(dashboard_path=out)
    print(json.dumps(payload["dashboard"], indent=2))


if __name__ == "__main__":
    main()
