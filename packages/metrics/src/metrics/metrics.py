"""Core metric computation and dashboard export.

Input records (dataclasses) and JSON/JSONL loaders.
All computation is pure Python (no external paid APIs).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class EvalRun:
    task_id: str
    agent_id: str
    passed: bool
    score: float  # 0-1
    faults: list[str]
    timestamp: str


@dataclass
class ProductionOutcome:
    task_id: str
    agent_id: str
    verified_success: bool
    silent_failure: bool
    timestamp: str


@dataclass
class KnowledgeConsult:
    run_id: str
    doc_id: str
    used: bool


@dataclass
class JudgeLabel:
    run_id: str
    judge_score: float
    ground_truth: float  # 0 or 1


def _pearson(x: list[float], y: list[float]) -> float:
    """Tiny Pearson correlation (no scipy). Returns 0.0 on degenerate input."""
    n = len(x)
    if n < 2 or len(y) != n:
        return 0.0
    mx, my = sum(x) / n, sum(y) / n
    vx = sum((a - mx) ** 2 for a in x)
    vy = sum((b - my) ** 2 for b in y)
    if vx == 0 or vy == 0:
        return 0.0
    cov = sum((a - mx) * (b - my) for a, b in zip(x, y))
    return cov / (vx * vy) ** 0.5


def _spearman(x: list[float], y: list[float]) -> float:
    """Spearman rank correlation with average ranks for ties. 0.0 on n<2 or zero variance."""
    n = len(x)
    if n < 2 or len(y) != n:
        return 0.0
    # average ranks
    def avg_ranks(vals):
        sorted_vals = sorted(enumerate(vals), key=lambda t: t[1])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j < n and sorted_vals[j][1] == sorted_vals[i][1]:
                j += 1
            rank = (i + j) / 2.0 + 0.5  # 1-based average
            for k in range(i, j):
                ranks[sorted_vals[k][0]] = rank
            i = j
        return ranks

    rx = avg_ranks(x)
    ry = avg_ranks(y)
    # now pearson on ranks, but check var
    mx, my = sum(rx) / n, sum(ry) / n
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    if vx == 0 or vy == 0:
        return 0.0
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    return cov / (vx * vy) ** 0.5


def load_jsonl(path: Path | str, cls: type) -> list[Any]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                data = json.loads(line)
                out.append(cls(**data))
    return out


def load_json(path: Path | str, cls: type) -> list[Any]:
    p = Path(path)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return [cls(**d) for d in data]


def load_harness_jsonl(path: Path | str) -> list[EvalRun]:
    """Load harness RunResult-style JSONL into EvalRun.

    Supports 'task' or 'task_id', passed required.
    score defaults to 1.0 if passed else 0.0.
    agent_id, faults, timestamp optional with sane defaults.
    """
    p = Path(path)
    if not p.exists():
        return []
    out: list[EvalRun] = []
    now = datetime.now(timezone.utc).isoformat() + "Z"
    with p.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            data = json.loads(line)
            task_id = data.get("task_id") or data.get("task", "unknown")
            passed = bool(data.get("passed", False))
            score = data.get("score", 1.0 if passed else 0.0)
            agent_id = data.get("agent_id", "unknown")
            faults = data.get("faults", [])
            timestamp = data.get("timestamp", now)
            out.append(
                EvalRun(
                    task_id=task_id,
                    agent_id=agent_id,
                    passed=passed,
                    score=float(score),
                    faults=faults,
                    timestamp=timestamp,
                )
            )
    return out


def compute_retrospective_catch_rate(
    evals: list[EvalRun], prods: list[ProductionOutcome]
) -> tuple[float, int]:
    """Fraction of production failures whose task_id had at least one eval failure."""
    prod_fails = [p for p in prods if not p.verified_success]
    if not prod_fails:
        return 0.0, 0
    caught = 0
    eval_failed_tasks = {e.task_id for e in evals if not e.passed}
    for p in prod_fails:
        if p.task_id in eval_failed_tasks:
            caught += 1
    return caught / len(prod_fails), len(prod_fails)


def compute_replay_catch_rate(
    evals: list[EvalRun], prods: list[ProductionOutcome]
) -> tuple[float, int]:
    """Fraction of production failures caught by replay (failing eval on same task_id).

    Production failures: prods with verified_success=False.
    A failure is caught if some eval has same task_id, passed=False, AND
    (if the eval has faults) the overlap with prod faults is non-empty OR
    the eval has no faults listed.
    Note: ProductionOutcome has no 'fault' field; matching any failing eval
    on task_id is sufficient, but if eval.faults non-empty we still count as
    caught (similar-condition proxy per spec).
    Does not change retrospective_catch_rate behavior.
    """
    prod_fails = [p for p in prods if not p.verified_success]
    if not prod_fails:
        return 0.0, 0
    # group failing evals by task
    failing_evals_by_task: dict[str, list[EvalRun]] = {}
    for e in evals:
        if not e.passed:
            failing_evals_by_task.setdefault(e.task_id, []).append(e)
    caught = 0
    for p in prod_fails:
        evs = failing_evals_by_task.get(p.task_id, [])
        if evs:
            # per spec, if any failing eval, count caught (proxy even if faults)
            caught += 1
    return caught / len(prod_fails), len(prod_fails)


def compute_correlation(
    evals: list[EvalRun], prods: list[ProductionOutcome]
) -> tuple[float, int, list[dict[str, Any]]]:
    """Pearson between eval score and production success (aligned by task_id)."""
    # Aggregate: latest eval score per task vs success
    eval_by_task: dict[str, float] = {}
    for e in sorted(evals, key=lambda x: x.timestamp):
        eval_by_task[e.task_id] = e.score
    pairs = []
    scatter = []
    for p in prods:
        if p.task_id in eval_by_task:
            pairs.append((eval_by_task[p.task_id], 1.0 if p.verified_success else 0.0))
            scatter.append(
                {
                    "task_id": p.task_id,
                    "eval_score": eval_by_task[p.task_id],
                    "production_success": bool(p.verified_success),
                }
            )
    if not pairs:
        return 0.0, 0, []
    xs, ys = zip(*pairs)
    r = _pearson(list(xs), list(ys))
    return r, len(pairs), scatter


def compute_spearman(
    evals: list[EvalRun], prods: list[ProductionOutcome]
) -> tuple[float, int]:
    """Spearman between eval score and production success (aligned by task_id, same as Pearson)."""
    eval_by_task: dict[str, float] = {}
    for e in sorted(evals, key=lambda x: x.timestamp):
        eval_by_task[e.task_id] = e.score
    pairs = []
    for p in prods:
        if p.task_id in eval_by_task:
            pairs.append((eval_by_task[p.task_id], 1.0 if p.verified_success else 0.0))
    if not pairs:
        return 0.0, 0
    xs, ys = zip(*pairs)
    r = _spearman(list(xs), list(ys))
    return r, len(pairs)


def compute_knowledge_consult_rate(
    cons: list[KnowledgeConsult], total_runs: int | list[str] | None = None
) -> tuple[float, int]:
    """Fraction of runs that used knowledge.

    If total_runs provided (int count or list of run_ids), use that as denominator
    instead of only runs present in the consult log.
    """
    runs = {}
    for c in cons:
        runs.setdefault(c.run_id, []).append(c.used)
    if total_runs is not None:
        if isinstance(total_runs, list):
            denom = len(total_runs)
        else:
            denom = total_runs
        if denom == 0:
            return 0.0, 0
        used = sum(1 for v in runs.values() if any(v))
        return used / denom, denom
    if not runs:
        return 0.0, 0
    used = sum(1 for v in runs.values() if any(v))
    return used / len(runs), len(runs)


def compute_verified_success_rate(prods: list[ProductionOutcome]) -> tuple[float, int]:
    if not prods:
        return 0.0, 0
    succ = sum(1 for p in prods if p.verified_success)
    return succ / len(prods), len(prods)


def compute_silent_failure_rate(prods: list[ProductionOutcome]) -> tuple[float, int]:
    if not prods:
        return 0.0, 0
    sf = sum(1 for p in prods if p.silent_failure)
    return sf / len(prods), len(prods)


def compute_judge_calibration(labels: list[JudgeLabel]) -> tuple[float, float, float, int]:
    if not labels:
        return 0.0, 0.0, 0.0, 0
    correct = 0
    bias_sum = 0.0
    diffs = []
    for l in labels:
        pred = 1 if l.judge_score >= 0.5 else 0
        truth = int(l.ground_truth)
        if pred == truth:
            correct += 1
        diff = l.judge_score - l.ground_truth
        bias_sum += diff
        diffs.append(diff)
    acc = correct / len(labels)
    mean_bias = bias_sum / len(labels)
    n = len(labels)
    var = sum(d * d for d in diffs) / n if n > 0 else 0.0
    return acc, mean_bias, var, n


def compute_fault_injection_coverage(
    evals: list[EvalRun], catalog: list[str] | None = None
) -> tuple[float, int, int]:
    """unique faults seen / catalog size.

    If catalog omitted, uses union of eval.faults.
    """
    seen = set()
    for e in evals:
        seen.update(e.faults)
    if catalog is None:
        catalog = sorted(seen)
    if not catalog:
        return 0.0, 0, 0
    covered = len(seen & set(catalog))
    return covered / len(catalog), covered, len(catalog)


def compute_knowledge_freshness_days(
    consultations: list[KnowledgeConsult],
    doc_meta: list[dict[str, Any]],
) -> tuple[float, int]:
    """Mean age (days) of consulted docs. Skip docs not in meta."""
    meta = {d["doc_id"]: d.get("effective_from") for d in doc_meta}
    ages: list[float] = []
    now = datetime.now(timezone.utc)
    for c in consultations:
        if c.doc_id in meta and meta[c.doc_id]:
            try:
                eff = datetime.fromisoformat(meta[c.doc_id].replace("Z", "+00:00"))
                delta = now - eff
                ages.append(delta.days + delta.seconds / 86400)
            except Exception:
                pass
    if not ages:
        return 0.0, 0
    return sum(ages) / len(ages), len(ages)


def compute_all_metrics(
    evals: list[EvalRun],
    prods: list[ProductionOutcome],
    knowledge: list[KnowledgeConsult],
    judges: list[JudgeLabel],
) -> dict[str, Any]:
    catch, n_catch = compute_retrospective_catch_rate(evals, prods)
    replay_catch, n_replay = compute_replay_catch_rate(evals, prods)
    corr, n_corr, scatter = compute_correlation(evals, prods)
    k_rate, n_k = compute_knowledge_consult_rate(knowledge)
    v_rate, n_v = compute_verified_success_rate(prods)
    sf_rate, n_sf = compute_silent_failure_rate(prods)
    j_acc, j_bias, j_var, n_j = compute_judge_calibration(judges)

    return {
        "retrospective_catch_rate": {"value": round(catch, 4), "n": n_catch},
        "replay_catch_rate": {"value": round(replay_catch, 4), "n": n_replay},
        "eval_to_prod_correlation": {"value": round(corr, 4), "n": n_corr},
        "knowledge_consultation_rate": {"value": round(k_rate, 4), "n": n_k},
        "verified_task_success_rate": {"value": round(v_rate, 4), "n": n_v},
        "silent_failure_rate": {"value": round(sf_rate, 4), "n": n_sf},
        "judge_calibration": {
            "accuracy": round(j_acc, 4),
            "mean_bias": round(j_bias, 4),
            "variance": round(j_var, 4),
            "n": n_j,
        },
        "correlation_scatter": scatter,
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }


def export_dashboard(metrics: dict[str, Any], path: Path | str = "dashboard.json") -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(metrics, indent=2), encoding="utf-8")


def compare_to_baselines(metrics: dict[str, Any], baselines: dict[str, float]) -> list[str]:
    """Return list of failure messages where current is worse than baseline target."""
    failures: list[str] = []
    # higher is better
    for key in ("catch_rate", "verified_success_rate", "knowledge_consultation_rate"):
        target = baselines.get(key)
        if target is None:
            continue
        actual = None
        if key == "catch_rate":
            actual = metrics.get("retrospective_catch_rate", {}).get("value")
        elif key == "verified_success_rate":
            actual = metrics.get("verified_task_success_rate", {}).get("value")
        elif key == "knowledge_consultation_rate":
            actual = metrics.get("knowledge_consultation_rate", {}).get("value")
        if actual is not None and actual < target:
            failures.append(f"{key}: {actual} < target {target}")
    # lower is better
    sf_target = baselines.get("silent_failure_rate")
    if sf_target is not None:
        sf_actual = metrics.get("silent_failure_rate", {}).get("value")
        if sf_actual is not None and sf_actual > sf_target:
            failures.append(f"silent_failure_rate: {sf_actual} > target {sf_target}")
    return failures


def mean_time_to_detect_hours(
    prod_failures: list[dict[str, str]], evals: list[EvalRun]
) -> tuple[float, int]:
    """MTTD in hours: for each prod failure, hours to first later failing eval (abs if needed?).
    If failing eval before prod: MTTD=0 (already caught). Use absolute? but spec: first later, if none or before ->0.
    Formula: min( max(0, eval_ts - prod_ts) in hours ) or 0; n= num prod_fails considered.
    """
    from datetime import datetime, timezone

    if not prod_failures:
        return 0.0, 0
    # index evals by task
    from collections import defaultdict

    eval_by_task = defaultdict(list)
    for e in evals:
        if not e.passed:
            try:
                ts = datetime.fromisoformat(e.timestamp.replace("Z", "+00:00"))
                eval_by_task[e.task_id].append(ts)
            except Exception:
                pass
    total_hours = 0.0
    n = 0
    for pf in prod_failures:
        tid = pf.get("task_id")
        try:
            p_ts = datetime.fromisoformat(pf.get("timestamp", "").replace("Z", "+00:00"))
        except Exception:
            continue
        candidates = [e_ts for e_ts in eval_by_task.get(tid, []) if e_ts >= p_ts]
        if candidates:
            first = min(candidates)
            delta = first - p_ts
            total_hours += delta.total_seconds() / 3600.0
            n += 1
        else:
            # before or none: 0
            n += 1  # still count? spec says for each, report 0
    if n == 0:
        return 0.0, 0
    return total_hours / n, n


def append_history(metrics: dict[str, Any], path: Path | str) -> None:
    """Append one JSON line to path (JSONL)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(metrics) + "\n")
