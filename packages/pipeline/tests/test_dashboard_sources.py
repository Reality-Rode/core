import json

import pytest

from harness import studio_evaluation
from pipeline import action_checks, creative_memory_checks, export_ui, independent_trials, shadow_scenarios
from pipeline import startup_benchmark, studio_playtest, workflow_recovery_checks
from pipeline import portability_checks


def _eval(task, agent, passed=True, **extra):
    return {
        "task_id": task, "agent_id": agent, "passed": passed, "score": float(passed),
        "faults": [], "timestamp": "2026-12-28T09:00:00Z", **extra,
    }


def _trace(trace_id, task, agent="role-reviewer", passed=True):
    return {"id": trace_id, "task_id": task, "agent_id": agent, "passed": passed}


def _read(out, name):
    return json.loads((out / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(("override", "startup"), [(False, False), (False, True), (True, False)])
def test_eval_sources_preserve_counts_and_require_exact_public_evidence(tmp_path, monkeypatch, override, startup):
    root = tmp_path / "checkout"
    data = root / "data"
    data.mkdir(parents=True)
    kdir = root / "knowledge"
    kdir.mkdir()
    traces = root / "traces"
    traces.mkdir()
    (traces / "policy-spans.jsonl").write_text(
        json.dumps({"trace_id": "injector-collision", "name": "runtime trace", "event": "trace_start"}) + "\n",
        encoding="utf-8",
    )
    role = "role-reviewer"
    repeated = "Repeated check"
    private_task = "Part of the task stays private. API_KEY=artificial-private-value"
    role_checks = [
        _eval(repeated, role, _trace_candidate="injector-role-reviewer-first", score=0.8),
        _eval(repeated, role, False, _trace_candidate="injector-role-reviewer-second", score=0.3),
        _eval(repeated, role, _trace_candidate="injector-absent"),
        _eval(repeated, role, _trace_candidate="injector-duplicate"),
        _eval(repeated, role, _trace_candidate="injector-duplicate"),
        _eval(repeated, role, _trace_candidate="injector-mismatch"),
        _eval(repeated, role, _trace_candidate="injector-collision"),
        _eval(repeated, role, _trace_candidate="injector-stale"),
        _eval("secret check API_KEY=fixture-secret-one", role, _trace_candidate="injector-redaction-collision"),
    ]
    role_traces = [
        _trace("injector-role-reviewer-second", repeated, passed=False),
        _trace("injector-role-reviewer-first", repeated),
        _trace("injector-duplicate", repeated),
        _trace("injector-mismatch", "Different task"),
        _trace("injector-collision", repeated),
        {**_trace("injector-stale", repeated), "timestamp": "2026-12-27T00:00:00Z"},
        _trace("injector-redaction-collision", "secret check API_KEY=fixture-secret-two"),
    ]
    recorded = [
        _eval(private_task, role, id="run-local-1", outcome="unknown"),
        _eval(private_task, role, False, id="run-local-2"),
        _eval("workflow-complete", role, id="run-local-3"),
        _eval("A record in another organization", role, id="run-foreign-1", org_id="other"),
    ]
    (data / "role-runs.jsonl").write_text("".join(json.dumps(row) + "\n" for row in recorded), encoding="utf-8")
    monkeypatch.setattr(export_ui, "_find_core_root", lambda: root)
    monkeypatch.setattr("pipeline.flow.find_knowledge_dir", lambda: kdir)
    monkeypatch.setattr(export_ui, "discover_data_dirs", lambda root, data_dir: [data_dir or data])

    def records(*, include_trace_candidate, **kw):
        assert include_trace_candidate
        return role_checks

    monkeypatch.setattr(export_ui, "role_injection_records", records)
    monkeypatch.setattr(export_ui, "role_injection_traces", lambda **kw: role_traces)

    def controls(source):
        return [_eval(f"{source} test", source, timestamp=None)]

    for module, method, source in [
        (studio_playtest, "eval_rows", "playtest"),
        (studio_evaluation, "controls", "studio"),
        (workflow_recovery_checks, "controls", "recovery"),
        (creative_memory_checks, "controls", "memory"),
        (action_checks, "controls", "approval"),
        (shadow_scenarios, "controls", "shadowing"),
        (portability_checks, "controls", "portability"),
        (startup_benchmark, "eval_rows", "startup"),
    ]:
        monkeypatch.setattr(module, method, lambda *a, source=source, **kw: controls(source))
    monkeypatch.setattr(independent_trials, "controls", lambda: [
        _eval("trial-binding", "trial", True), _eval("trial-independence", "trial", True),
    ])
    monkeypatch.setattr(startup_benchmark, "run_suite", lambda: {})
    report = {
        "gate": {"passed": True},
        "tiers": {str(tier): {"pass_rate": 1} for tier in (1, 2, 3)},
        "splits": {"holdout": {"pass_rate": 1}},
        "injection": {"micro_f1": 1},
        "routing": {"top1_accuracy": 1, "ece": 0},
        "boundary": {"violation_catch_rate": 1},
        "metamorphic": {"overall_pass_rate": 1},
        "cases": [{"id": "benchmark-only"}],
    }
    monkeypatch.setattr(export_ui, "run_injection_benchmark", lambda **kw: report)

    output = tmp_path / "out"
    export_ui.export_ui(output, data_dir=data if override else None, startup=startup)
    evals = _read(output, "evals")
    metrics = _read(output, "metrics")
    trace_rows = _read(output, "traces")
    agents = _read(output, "agents")
    assert _read(output, "injection_benchmark")["cases"] == [{"id": "benchmark-only"}]
    assert "benchmark-only" not in json.dumps(evals)
    assert "_trace_candidate" not in json.dumps(evals)
    assert "artificial-private-value" not in json.dumps(evals)
    assert "fixture-secret-one" not in json.dumps(evals)
    assert "A record in another organization" not in json.dumps(evals)
    assert len([row for row in evals if row["source"] == "live_run"]) == metrics["recorded_pass_rate"]["n"] == 2
    assert len([row for row in evals if row["source"] == "role_check"]) == metrics["role_eval_pass_rate"]["n"] == 9
    assert len([row for row in evals if row["source"] == "completion"]) == 1
    assert len([row for row in evals if row["source"] == "verification"]) == 4
    expected_sources = {"role_check", "live_run", "completion", "verification"}
    if not override:
        expected_sources.add("review-replay")
        checks = [row for row in evals if row["source"] == "review-replay"]
        assert checks and all(row["passed"] for row in checks)
        expected_sources.update({"playtest", "studio", "recovery", "memory", "approval", "shadowing", "portability", "trial"})
    if startup:
        expected_sources.add("startup")
    assert {row["source"] for row in evals} == expected_sources
    assert [row["id"] for row in agents] == [role]
    assert agents[0]["live_counts"] == {"passed": 1, "total": 2}

    assert evals[0]["trace_ref"] == "injector-role-reviewer-first"
    assert evals[1]["trace_ref"] == "injector-role-reviewer-second"
    assert {row["id"]: row["score"] for row in trace_rows if row["id"].startswith("injector-role-reviewer-")} == {
        "injector-role-reviewer-first": 0.8, "injector-role-reviewer-second": 0.3,
    }
    assert all("trace_ref" not in row for row in evals[2:9])
    assert all("record_ref" not in row for row in evals[3:5])
    assert all("display_title" in row for row in evals)
    live_refs = {row["trace_ref"] for row in evals if row["source"] == "live_run"}
    assert live_refs == {"run-local-1", "run-local-2"}
