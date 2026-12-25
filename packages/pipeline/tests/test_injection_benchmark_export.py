"""Tests for UI export of injection_benchmark.json without mutating metrics.json/evals.json (T5)."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.export_ui import export_ui
from pipeline.schema import EvalRow, MetricsFile


def test_export_ui_writes_injection_benchmark_and_keeps_metrics_evals_clean(tmp_path: Path):
    export_ui(tmp_path)

    bench_path = tmp_path / "injection_benchmark.json"
    metrics_path = tmp_path / "metrics.json"
    evals_path = tmp_path / "evals.json"
    history_path = tmp_path / "history.jsonl"

    assert bench_path.exists()
    bench_raw = bench_path.read_text(encoding="utf-8")
    bench = json.loads(bench_raw)
    assert bench["gate"]["passed"] is True
    assert bench["total_cases"] >= 58
    # Verify sort_keys=True determinism
    assert bench_raw == json.dumps(bench, indent=2, sort_keys=True)

    # metrics.json must NOT contain injection_benchmark
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    assert "injection_benchmark" not in metrics
    MetricsFile.model_validate(metrics)

    # evals.json must validate unchanged without benchmark cases mixed in
    evals = json.loads(evals_path.read_text(encoding="utf-8"))
    for row in evals:
        EvalRow.model_validate(row)
        assert not str(row.get("task_id", "")).startswith("inj-t")

    # history.jsonl must contain the copied injection_benchmark summary
    lines = [l for l in history_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) >= 1
    last_hist = json.loads(lines[-1])
    assert "injection_benchmark" in last_hist
    assert last_hist["injection_benchmark"]["gate_passed"] is True
