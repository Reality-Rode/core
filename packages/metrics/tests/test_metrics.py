"""Tests with hand-computed expected values from fixtures."""
import json
from pathlib import Path

import pytest

from metrics.metrics import (
    EvalRun,
    ProductionOutcome,
    KnowledgeConsult,
    JudgeLabel,
    load_jsonl,
    load_json,
    load_harness_jsonl,
    compute_all_metrics,
    compute_knowledge_consult_rate,
    compute_fault_injection_coverage,
    compute_knowledge_freshness_days,
    compare_to_baselines,
    export_dashboard,
    compute_spearman,
    mean_time_to_detect_hours,
    append_history,
    compute_replay_catch_rate,
)


FIXTURES = Path(__file__).parent / "fixtures"


def test_loaders():
    evals = load_jsonl(FIXTURES / "eval.jsonl", EvalRun)
    assert len(evals) == 3
    prods = load_json(FIXTURES / "prod.json", ProductionOutcome)
    assert len(prods) == 3
    knowledge = load_jsonl(FIXTURES / "knowledge.jsonl", KnowledgeConsult)
    assert len(knowledge) == 3
    judges = load_json(FIXTURES / "judges.json", JudgeLabel)
    assert len(judges) == 3


def test_metrics_values():
    evals = load_jsonl(FIXTURES / "eval.jsonl", EvalRun)
    prods = load_json(FIXTURES / "prod.json", ProductionOutcome)
    knowledge = load_jsonl(FIXTURES / "knowledge.jsonl", KnowledgeConsult)
    judges = load_json(FIXTURES / "judges.json", JudgeLabel)

    m = compute_all_metrics(evals, prods, knowledge, judges)

    # Hand-computed:
    # Catch: prod fails = t2 (1), eval failed tasks = {t2} → 1/1 = 1.0
    assert m["retrospective_catch_rate"] == {"value": 1.0, "n": 1}
    # Correlation: t1 (0.9 vs 1), t2 (0.3 vs 0) → r = 1.0 (perfect)
    assert m["eval_to_prod_correlation"]["value"] == 1.0
    assert m["eval_to_prod_correlation"]["n"] == 2
    # Knowledge: r1 used=true (1/2 runs) → 0.5
    assert m["knowledge_consultation_rate"] == {"value": 0.5, "n": 2}
    # Verified success: 2/3 → 0.6667
    assert m["verified_task_success_rate"] == {"value": 0.6667, "n": 3}
    # Silent failure: 1/3 → 0.3333
    assert m["silent_failure_rate"] == {"value": 0.3333, "n": 3}
    # Judge: pred 1,0,1 vs truth 1,0,1 → acc=1.0; bias=(0.8-1)+(0.4-0)+(0.6-1)= -0.2 → mean=-0.0667
    assert m["judge_calibration"]["accuracy"] == 1.0
    assert m["judge_calibration"]["mean_bias"] == -0.0667
    assert m["judge_calibration"]["variance"] == 0.12  # hand-computed: mean sq diff (0.04+0.16+0.16)/3=0.12

    assert len(m["correlation_scatter"]) == 2


def test_dashboard_export(tmp_path):
    m = compute_all_metrics([], [], [], [])
    export_dashboard(m, tmp_path / "dash.json")
    data = json.loads((tmp_path / "dash.json").read_text())
    assert "generated_at" in data


def test_harness_loader():
    # minimal harness-style record
    content = '{"task":"tX","passed":true}\n{"task_id":"tY","passed":false,"faults":["timeout"]}'
    tmp = Path(__file__).parent / "fixtures" / "harness_sample.jsonl"
    tmp.write_text(content)
    runs = load_harness_jsonl(tmp)
    assert len(runs) == 2
    assert runs[0].task_id == "tX" and runs[0].score == 1.0
    assert runs[1].task_id == "tY" and runs[1].score == 0.0 and "timeout" in runs[1].faults
    tmp.unlink()


def test_knowledge_consult_with_total_runs():
    cons = [KnowledgeConsult("r1", "d1", True), KnowledgeConsult("r2", "d2", False)]
    rate, n = compute_knowledge_consult_rate(cons)
    assert rate == 0.5 and n == 2
    rate2, n2 = compute_knowledge_consult_rate(cons, total_runs=5)
    assert rate2 == 0.2 and n2 == 5  # 1 used / 5
    rate3, n3 = compute_knowledge_consult_rate(cons, total_runs=["r1", "r2", "r3"])
    assert rate3 == 1 / 3 and n3 == 3


def test_secondary_metrics():
    evals = [
        EvalRun("t1", "a1", True, 0.9, ["timeout"], "2026-01-01"),
        EvalRun("t2", "a1", False, 0.3, ["partial"], "2026-01-01"),
    ]
    cov, covered, total = compute_fault_injection_coverage(
        evals, ["timeout", "partial", "schema_drift", "rate_limit", "tool_unavailable"]
    )
    assert cov == 0.4 and covered == 2 and total == 5

    # freshness hand-computed: assume two docs, one missing
    cons = [KnowledgeConsult("r1", "d1", True), KnowledgeConsult("r1", "d_missing", True)]
    meta = [{"doc_id": "d1", "effective_from": "2026-12-01T00:00:00Z"}]
    mean_days, n = compute_knowledge_freshness_days(cons, meta)
    assert n == 1 and mean_days > 20  # rough, within Dec 2026


def test_compare_baselines():
    m = {
        "retrospective_catch_rate": {"value": 0.7},
        "verified_task_success_rate": {"value": 0.75},
        "silent_failure_rate": {"value": 0.25},
        "knowledge_consultation_rate": {"value": 0.5},
    }
    bl = {
        "catch_rate": 0.8,
        "verified_success_rate": 0.7,
        "silent_failure_rate": 0.2,
        "knowledge_consultation_rate": 0.6,
    }
    fails = compare_to_baselines(m, bl)
    assert len(fails) == 3  # catch, silent, knowledge


def test_spearman_and_compute_spearman():
    # hand-computed perfect rank corr
    evals = [EvalRun("t1", "a", True, 0.9, [], "2026"), EvalRun("t2", "a", False, 0.3, [], "2026")]
    prods = [ProductionOutcome("t1", "a", True, False, "2026"), ProductionOutcome("t2", "a", False, True, "2026")]
    r, n = compute_spearman(evals, prods)
    assert r == 1.0 and n == 2


def test_mean_time_to_detect_hours():
    evals = [EvalRun("t1", "a", False, 0.0, [], "2026-01-01T02:00:00Z")]
    prods = [{"task_id": "t1", "timestamp": "2026-01-01T01:00:00Z"}]
    hours, n = mean_time_to_detect_hours(prods, evals)
    assert hours == 1.0 and n == 1


def test_append_history(tmp_path):
    m = {"foo": 1}
    p = tmp_path / "hist.jsonl"
    append_history(m, p)
    append_history({"bar": 2}, p)
    lines = p.read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0]) == {"foo": 1}


def test_replay_catch_rate_hand_computed():
    # one prod fail on t2, one failing eval on t2 with faults -> replay catch 1.0
    # one prod fail on t9 with no failing eval -> 0.5 when both prods
    evals = [
        EvalRun("t2", "a1", False, 0.0, ["timeout"], "2026-01-01"),
    ]
    prods = [
        ProductionOutcome("t2", "a1", False, False, "2026-01-01"),
        ProductionOutcome("t9", "a1", False, False, "2026-01-01"),
    ]
    rate, n = compute_replay_catch_rate(evals, prods)
    assert rate == 0.5 and n == 2
    # also check in all_metrics
    m = compute_all_metrics(evals, prods, [], [])
    assert m["replay_catch_rate"] == {"value": 0.5, "n": 2}
