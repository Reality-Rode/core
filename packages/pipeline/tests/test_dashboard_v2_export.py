"""Comprehensive tests for Dashboard v2 backend export."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from typing import Any

import pytest

from pipeline import dashboard_export as de
from pipeline import export_ui as eu


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_cli_out_and_data_dir_flags(tmp_path: Path) -> None:
    data_dir = tmp_path / "isolated-data"
    data_dir.mkdir()
    out_dir = tmp_path / "out"

    rc = eu.main(["--out", str(out_dir), "--data-dir", str(data_dir)])
    assert rc == 0
    for fname in (
        "metrics.json",
        "knowledge.json",
        "evals.json",
        "agents.json",
        "traces.json",
        "workflow.json",
        "experiments.json",
        "injection_benchmark.json",
        "history.jsonl",
    ):
        assert (out_dir / fname).exists()


def test_discover_worktree_roots_guards_stale_and_git_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary = tmp_path / "core"
    wt_valid = tmp_path / "wt-valid"
    wt_stale = tmp_path / "wt-removed"
    primary.mkdir()
    wt_valid.mkdir()
    (primary / "data").mkdir()
    (wt_valid / "data").mkdir()

    monkeypatch.setattr(de.experiment_registry, "resolve_primary_checkout", lambda repo=None: primary)

    fake_porcelain = (
        f"worktree {primary}\nHEAD aaa\nbranch refs/heads/main\n\n"
        f"worktree {wt_valid}\nHEAD bbb\nbranch refs/heads/feat/x\n\n"
        f"worktree {wt_stale}\nHEAD ccc\nbranch refs/heads/feat/stale\n"
    )
    monkeypatch.setattr(
        de.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout=fake_porcelain, stderr=""),
    )
    dirs = de.discover_data_dirs(primary)
    assert primary / "data" in dirs
    assert wt_valid / "data" in dirs
    assert all(wt_stale.name not in str(d) for d in dirs)

    # Simulate git failure
    def _boom(*a: Any, **kw: Any) -> Any:
        raise OSError("git missing")

    monkeypatch.setattr(de.subprocess, "run", _boom)
    dirs_fallback = de.discover_data_dirs(primary)
    assert dirs_fallback == [primary / "data"]


def test_metrics_excludes_workflow_complete_and_handles_correlation_edge_cases() -> None:
    live_runs = [
        {"id": "run-s1-1", "agent_id": "role-planner", "task_id": "t1", "passed": True, "score": 1.0},
        {"id": "run-s1-2", "agent_id": "role-implementer", "task_id": "t2", "passed": False, "score": 0.0},
        {"id": "run-s1-complete", "agent_id": "workflow-complete", "task_id": "workflow-complete", "passed": True, "score": 1.0},
    ]
    role_evals = [
        {"agent_id": "role-planner", "task_id": "eval-1", "passed": True, "score": 1.0},
        {"agent_id": "role-tester", "task_id": "eval-2", "passed": True, "score": 1.0},
    ]
    kdocs = [
        {"id": "role-planner", "consult_count": 3},
        {"id": "policy-auth", "consult_count": 0},
    ]

    metrics = de.compute_dashboard_metrics(
        role_eval_records=role_evals,
        live_runs=live_runs,
        knowledge_docs=kdocs,
    )
    assert metrics["verified_task_success_rate"]["n"] == 2
    assert metrics["verified_task_success_rate"]["passed"] == 1
    assert metrics["verified_task_success_rate"]["value"] == pytest.approx(0.5)
    assert metrics["role_eval_pass_rate"]["value"] == pytest.approx(1.0)
    assert metrics["knowledge_consultation_rate"]["value"] == pytest.approx(0.5)
    assert metrics["silent_failure_rate"] is None
    assert metrics["judge_calibration"] is None
    assert "unavailable_reasons" in metrics
    assert "retrospective_catch_rate" in metrics
    assert "injection_benchmark" not in metrics

    scatter = metrics["correlation_scatter"]
    assert len(scatter) == 4
    keys = [p["key"] for p in scatter]
    assert len(keys) == len(set(keys))
    assert all("recorded_pass" in p and p["production_success"] == p["recorded_pass"] for p in scatter)
    assert metrics["eval_to_prod_correlation"] is not None
    assert metrics["eval_to_prod_correlation"]["value"] == pytest.approx(1.0)

    # Degenerate (zero variance) -> None
    degenerate = de.compute_dashboard_metrics(
        role_eval_records=[{"agent_id": "role-planner", "task_id": "only-pass", "passed": True, "score": 1.0}],
        live_runs=[{"id": "run-x-1", "agent_id": "role-planner", "task_id": "only-pass-2", "passed": True, "score": 1.0}],
        knowledge_docs=[],
    )
    assert degenerate["eval_to_prod_correlation"] is None


def test_knowledge_consult_count_and_no_demo_traces(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _write_jsonl(
        data_dir / "role-runs.jsonl",
        [
            {
                "id": "run-demo-1",
                "agent_id": "role-implementer",
                "task_id": "implement feature",
                "passed": True,
                "score": 1.0,
                "timestamp": "2026-12-25T10:00:00Z",
                "spans": [
                    {
                        "event": "span_end",
                        "name": "role_pack",
                        "span_id": "s1",
                        "kind": "knowledge",
                        "injected_ids": ["policy-auth", "role-implementer"],
                    }
                ],
            },
            {
                "id": "auth-happy",
                "name": "auth-happy",
                "agent_id": "policy",
                "task_id": "external API auth",
                "passed": True,
                "score": 1.0,
                "timestamp": "2026-12-25T10:01:00Z",
                "spans": [],
            },
        ],
    )
    out_dir = tmp_path / "out"
    eu.export_ui(out_dir, data_dir=data_dir)

    knowledge = json.loads((out_dir / "knowledge.json").read_text(encoding="utf-8"))
    counts = {row["id"]: row["consult_count"] for row in knowledge}
    assert "consult" not in counts
    assert len(set(counts.values())) > 1
    assert counts["policy-auth"] >= 1

    traces = json.loads((out_dir / "traces.json").read_text(encoding="utf-8"))
    assert not any(t.get("id") in ("auth-happy", "auth-timeout") or t.get("name") in ("auth-happy", "auth-timeout") for t in traces)
    live_tr = next(t for t in traces if t["id"] == "run-demo-1")
    assert live_tr["spans"][0]["kind"] == "knowledge"
    assert live_tr["spans"][0]["injected_ids"] == ["policy-auth", "role-implementer"]


def test_workflow_sessions_dedup_steps_and_turns(tmp_path: Path) -> None:
    d1 = tmp_path / "wt1" / "data"
    d2 = tmp_path / "wt2" / "data"
    _write_json(
        d1 / "role-sessions" / "sess-a.json",
        {
            "session_id": "sess-a",
            "workflow_id": "feature-delivery",
            "step": 1,
            "role_id": "role-coordinator",
            "turn": 2,
            "completed": False,
            "task": "older version",
            "updated_at": "2026-12-25T08:00:00Z",
        },
    )
    _write_json(
        d2 / "role-sessions" / "sess-a.json",
        {
            "session_id": "sess-a",
            "workflow_id": "feature-delivery",
            "step": 2,
            "role_id": "role-implementer",
            "turn": 3,
            "completed": False,
            "task": "newer version",
            "handoff": "implement T1-T6",
            "suggested_role": "role-implementer",
            "suggestion_confidence": 0.91,
            "forbidden": ["redesign-plan"],
            "injected_ids": ["role-implementer"],
            "omitted_ids": ["policy-pr-changelist"],
            "updated_at": "2026-12-25T09:00:00Z",
        },
    )
    _write_json(
        d1 / "role-sessions" / "sess-b.json",
        {
            "session_id": "sess-b",
            "workflow_id": "feature-delivery",
            "step": 6,
            "role_id": None,
            "turn": 6,
            "completed": True,
            "task": "done session",
            "updated_at": "2026-12-25T07:00:00Z",
        },
    )
    _write_jsonl(
        d2 / "role-runs.jsonl",
        [
            {"id": "run-sess-a-1", "agent_id": "role-planner", "task_id": "plan", "passed": True, "score": 1.0, "timestamp": "2026-12-25T08:10:00Z"},
            {"id": "run-sess-a-2", "agent_id": "role-coordinator", "task_id": "coord", "passed": True, "score": 1.0, "timestamp": "2026-12-25T08:20:00Z"},
        ],
    )

    runs = de.load_live_runs([d1, d2])
    sessions = de.load_sessions([d1, d2], runs, de.DEFAULT_WORKFLOW_STEPS)
    assert [s["session_id"] for s in sessions] == ["sess-a", "sess-b"]

    sa = sessions[0]
    assert sa["task"] == "newer version"
    assert sa["source"] == "wt2"
    assert [st["status"] for st in sa["steps"]] == ["done", "done", "current", "pending", "pending", "pending"]
    assert [t["id"] for t in sa["turns"]] == ["run-sess-a-1", "run-sess-a-2"]

    sb = sessions[1]
    assert all(st["status"] == "done" for st in sb["steps"])


def test_experiments_export_present_and_absent(tmp_path: Path) -> None:
    empty = de.load_experiments_payload(tmp_path, data_dir=tmp_path / "missing")
    assert empty == {"available": False, "campaign": None, "hypotheses": []}

    data_dir = tmp_path / "data"
    exp_dir = data_dir / "experiments"
    _write_json(
        exp_dir / "campaign.json",
        {
            "status": "target_met",
            "iteration": 2,
            "holdout_queries_used": 2,
            "consecutive_no_promotion": 0,
            "pr_url": "https://github.com/Reality-Rode/core/pull/1",
            "staging_sha": "abc123",
        },
    )
    _write_json(
        exp_dir / "specs" / "h3-test.json",
        {"id": "h3-test", "family": "H3", "title": "Rank notes better"},
    )
    _write_jsonl(
        exp_dir / "registry.jsonl",
        [
            {
                "id": "h3-test",
                "branch": "exp/h3-test",
                "decision": "promoted",
                "iteration": 1,
                "dev_before": {"tier2_passed": 8},
                "dev_after": {"tier2_passed": 13},
                "holdout": {"tier2_passed": 3},
                "reason": "improved",
                "pr_url": None,
                "ts": "2026-12-25T03:27:04Z",
            }
        ],
    )

    loaded = de.load_experiments_payload(tmp_path, data_dir=data_dir)
    assert loaded["available"] is True
    assert loaded["campaign"]["holdout_budget_cap"] == 6
    assert loaded["campaign"]["status"] == "target_met"
    assert len(loaded["hypotheses"]) == 1
    assert loaded["hypotheses"][0]["family"] == "H3"
    assert loaded["hypotheses"][0]["title"] == "Rank notes better"


def test_agents_category_status_and_last_run_at() -> None:
    evals = [
        {"agent_id": "role-planner", "task_id": "t1", "passed": True, "score": 1.0},
        {"agent_id": "policy-auth", "task_id": "t2", "passed": True, "score": 1.0},
        {"agent_id": "feature-delivery", "task_id": "t3", "passed": True, "score": 1.0},
    ]
    live_runs = [
        {"id": "run-1", "agent_id": "role-planner", "task_id": "t1", "passed": False, "timestamp": "2026-12-25T10:00:00Z"},
    ]
    agents = {a["id"]: a for a in de.build_agents(evals, live_runs)}
    assert agents["role-planner"]["category"] == "role"
    assert agents["role-planner"]["status"] == "failed"
    assert agents["role-planner"]["last_run_at"] == "2026-12-25T10:00:00Z"
    assert agents["policy-auth"]["category"] == "policy"
    assert agents["policy-auth"]["status"] == "no-live-run"
    assert agents["policy-auth"]["last_run_at"] is None
    assert agents["feature-delivery"]["category"] == "system"


def test_injection_benchmark_error_writes_error_json_and_warns_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _fail(*a: Any, **kw: Any) -> Any:
        raise RuntimeError("boom benchmark")

    monkeypatch.setattr(eu, "run_injection_benchmark", _fail)
    out_dir = tmp_path / "out"
    eu.export_ui(out_dir, data_dir=tmp_path / "empty")

    payload = json.loads((out_dir / "injection_benchmark.json").read_text(encoding="utf-8"))
    assert payload == {"ok": False, "error": "boom benchmark"}
    captured = capsys.readouterr()
    assert "boom benchmark" in captured.err
