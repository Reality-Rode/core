"""Tests for export_ui using tmp_path."""

import json
from pathlib import Path

from pipeline.export_ui import export_ui
from pipeline.schema import MetricsFile, KnowledgeRow, EvalRow, AgentRow, TraceRow


def test_export_ui_writes_all_files(tmp_path: Path) -> None:
    result = export_ui(tmp_path, data_dir=tmp_path / "empty-data")
    assert (tmp_path / "metrics.json").exists()
    assert (tmp_path / "knowledge.json").exists()
    assert (tmp_path / "evals.json").exists()
    assert (tmp_path / "agents.json").exists()
    assert (tmp_path / "traces.json").exists()
    assert (tmp_path / "workflow.json").exists()
    assert (tmp_path / "experiments.json").exists()
    assert (tmp_path / "history.jsonl").exists()
    assert (tmp_path / "production.jsonl").exists()

    metrics = json.loads((tmp_path / "metrics.json").read_text(encoding="utf-8"))
    assert "retrospective_catch_rate" in metrics
    assert metrics["silent_failure_rate"] is None
    assert metrics["judge_calibration"] is None

    knowledge = json.loads((tmp_path / "knowledge.json").read_text(encoding="utf-8"))
    assert isinstance(knowledge, list)

    evals = json.loads((tmp_path / "evals.json").read_text(encoding="utf-8"))
    assert isinstance(evals, list)

    agents = json.loads((tmp_path / "agents.json").read_text(encoding="utf-8"))
    assert isinstance(agents, list)

    traces = json.loads((tmp_path / "traces.json").read_text(encoding="utf-8"))
    assert isinstance(traces, list)

    assert result["evals"] >= 0


def test_schema_validates_export_ui_output(tmp_path: Path) -> None:
    export_ui(tmp_path, data_dir=tmp_path / "empty-data")
    metrics = json.loads((tmp_path / "metrics.json").read_text(encoding="utf-8"))
    MetricsFile.model_validate(metrics)
    for k in json.loads((tmp_path / "knowledge.json").read_text(encoding="utf-8")):
        KnowledgeRow.model_validate(k)
    for e in json.loads((tmp_path / "evals.json").read_text(encoding="utf-8")):
        EvalRow.model_validate(e)
    for a in json.loads((tmp_path / "agents.json").read_text(encoding="utf-8")):
        AgentRow.model_validate(a)
    for t in json.loads((tmp_path / "traces.json").read_text(encoding="utf-8")):
        TraceRow.model_validate(t)


def test_live_role_runs_reflected_in_verified_metrics_evals_traces_workflow(tmp_path: Path) -> None:
    baseline_dir = tmp_path / "baseline"
    export_ui(baseline_dir, data_dir=tmp_path / "no-data")
    baseline_metrics = json.loads((baseline_dir / "metrics.json").read_text(encoding="utf-8"))
    assert baseline_metrics["verified_task_success_rate"]["n"] == 0

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    fixture_row = {
        "id": "run-fixture-1",
        "name": "plan auth rollout",
        "agent_id": "role-planner",
        "task_id": "plan auth rollout",
        "passed": False,
        "score": 0.0,
        "faults": ["role-injection"],
        "reason": "Violations found: ['edit-code src/app.py']",
        "timestamp": "2026-12-24T22:00:00Z",
        "spans": [
            {
                "event": "span_end",
                "name": "role_pack",
                "span_id": "run-fixture-1-pack",
                "kind": "knowledge",
                "injected_ids": ["role-planner"],
            },
            {
                "event": "span_end",
                "name": "scope_check",
                "span_id": "run-fixture-1-scope",
                "kind": "agent",
            },
        ],
    }
    (data_dir / "role-runs.jsonl").write_text(json.dumps(fixture_row) + "\n", encoding="utf-8")

    sess_dir = data_dir / "role-sessions"
    sess_dir.mkdir(parents=True)
    (sess_dir / "fixture.json").write_text(
        json.dumps(
            {
                "session_id": "fixture",
                "workflow_id": "feature-delivery",
                "step": 1,
                "role_id": "role-coordinator",
                "model_hint": "xai/grok-4.3#low",
                "injected_ids": ["role-coordinator", "note-eval-on-dashboard"],
                "omitted_ids": ["policy-auth"],
                "forbidden": ["redesign-plan", "edit-code"],
                "required_ids": ["note-eval-on-dashboard"],
                "last_alignment": {"in_scope": True, "reasons": ["All checks passed"]},
            }
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "with-live"
    export_ui(out_dir, data_dir=data_dir)

    live_metrics = json.loads((out_dir / "metrics.json").read_text(encoding="utf-8"))
    assert live_metrics["retrospective_catch_rate"] == baseline_metrics["retrospective_catch_rate"]
    assert live_metrics["verified_task_success_rate"]["n"] == 1
    assert live_metrics["verified_task_success_rate"]["value"] == 0.0
    assert live_metrics["silent_failure_rate"] is None
    assert live_metrics["judge_calibration"] is None

    evals = json.loads((out_dir / "evals.json").read_text(encoding="utf-8"))
    live_evals = [e for e in evals if e["agent_id"] == "role-planner" and e["task_id"] == "plan auth rollout"]
    assert len(live_evals) == 1
    assert live_evals[0]["passed"] is False
    assert live_evals[0]["faults"] == ["role-injection"]

    traces = json.loads((out_dir / "traces.json").read_text(encoding="utf-8"))
    live_traces = [t for t in traces if t["id"] == "run-fixture-1"]
    assert len(live_traces) == 1
    assert live_traces[0]["agent_id"] == "role-planner"
    assert live_traces[0]["spans"][0]["injected_ids"] == ["role-planner"]
    assert live_traces[0]["spans"][0]["kind"] == "knowledge"

    wf = json.loads((out_dir / "workflow.json").read_text(encoding="utf-8"))
    assert wf["role_id"] == "role-coordinator"
    assert wf["step"] == 1
    assert wf["alignment"]["in_scope"] is True
    assert len(wf["sessions"]) == 1
    assert len(wf["sessions"][0]["turns"]) == 1


def test_live_role_run_missing_agent_id_falls_back_to_unknown_role(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    row = {
        "id": "run-missing-agent",
        "name": "unattributed turn",
        "task_id": "unattributed turn",
        "passed": False,
        "score": 0.0,
        "faults": ["role-injection"],
        "timestamp": "2026-12-24T22:05:00Z",
        "spans": [],
    }
    (data_dir / "role-runs.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")

    out_dir = tmp_path / "out"
    export_ui(out_dir, data_dir=data_dir)

    evals = json.loads((out_dir / "evals.json").read_text(encoding="utf-8"))
    traces = json.loads((out_dir / "traces.json").read_text(encoding="utf-8"))
    ev = next(e for e in evals if e["task_id"] == "unattributed turn")
    tr = next(t for t in traces if t["id"] == "run-missing-agent")
    assert ev["agent_id"] == "unknown-role"
    assert tr["agent_id"] == "unknown-role"
