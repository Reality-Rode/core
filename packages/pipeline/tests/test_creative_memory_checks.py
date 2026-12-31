from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from pipeline import creative_memory_checks, export_ui, workflow_access
from pipeline.org_context import resolve_org
from pipeline.schema import EvalRow


def test_cli_runs_all_controls_in_a_disposable_child(monkeypatch, capsys):
    def reject_parent_profile():
        raise AssertionError("The dashboard accessed the operator profile")

    monkeypatch.setattr(workflow_access, "_profile_directory", reject_parent_profile)
    monkeypatch.setenv("RR_WORKFLOW_OPERATOR_TOKEN", "parent-fixture-token")
    monkeypatch.setenv("SYNTHETIC_PARENT_CREDENTIAL", "parent-fixture-value")
    run = subprocess.run
    calls = []

    def capture_child(command, **kwargs):
        calls.append(kwargs["cwd"])
        assert command[1:4] == ["-I", "-B", "-c"]
        assert set(kwargs["env"]) <= {
            "SystemRoot", "TMPDIR", "TEMP", "GIT_PYTHON_GIT_EXECUTABLE", "GIT_PYTHON_REFRESH",
        }
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        return run(command, **kwargs)

    monkeypatch.setattr(creative_memory_checks.subprocess, "run", capture_child)
    assert creative_memory_checks.main([]) == 0
    rows = [EvalRow.model_validate(row) for row in json.loads(capsys.readouterr().out)]
    assert [(row.task_id, row.passed, row.score) for row in rows] == [
        ("creative-memory-scope-isolation", True, 1.0),
        ("creative-memory-withdrawal", True, 1.0),
        ("creative-memory-retrieval", True, 1.0),
        ("creative-memory-permission", True, 1.0),
    ]
    assert os.environ["RR_WORKFLOW_OPERATOR_TOKEN"] == "parent-fixture-token"
    (directory,) = calls
    assert not Path(directory).exists()


def test_isolated_subprocess_reports_and_sanitizes_a_control_failure(monkeypatch, capsys):
    child = creative_memory_checks._CHILD.replace(
        "raise SystemExit(_child_status())",
        "from pipeline import creative_memory_checks as checks\n"
        "original = checks._store\n"
        "def leaking_store(engine, organization):\n"
        "    store = original(engine, organization)\n"
        "    if organization == 'control-two':\n"
        "        store.recall = lambda topic: [{'brief': 'synthetic private payload'}]\n"
        "    return store\n"
        "checks._store = leaking_store\n"
        "raise SystemExit(_child_status())",
    )
    monkeypatch.setattr(creative_memory_checks, "_CHILD", child)
    assert creative_memory_checks.main([]) == 1
    output = capsys.readouterr().out
    assert "synthetic private payload" not in output
    rows = json.loads(output)
    assert [(row["passed"], row["score"], bool(row["faults"])) for row in rows] == [
        (False, 0.0, True), (True, 1.0, False), (True, 1.0, False), (True, 1.0, False),
    ]


def test_subprocess_failure_fails_every_control_without_diagnostics(monkeypatch):
    def time_out(*args, **kwargs):
        raise subprocess.TimeoutExpired("synthetic-private-path", timeout=1)

    monkeypatch.setattr(creative_memory_checks.subprocess, "run", time_out)
    rows = creative_memory_checks.controls()
    assert len(rows) == 4
    assert all(not row["passed"] and row["score"] == 0.0 and row["faults"] for row in rows)
    assert "synthetic-private-path" not in json.dumps(rows)


def test_export_includes_controls_only_in_default_evals(tmp_path, monkeypatch):
    repo = tmp_path / "engine"
    (repo / "knowledge").mkdir(parents=True)
    named_root = repo / "orgs" / "named"
    (named_root / "knowledge").mkdir(parents=True)
    (named_root / "org.yaml").write_text("id: named\nname: Named\n", encoding="utf-8")
    default = resolve_org(repo)
    named = resolve_org(repo, "named")
    override = tmp_path / "override"
    override.mkdir()
    calls = []
    run_controls = creative_memory_checks.controls

    def capture_controls():
        rows = run_controls()
        calls.append(rows)
        return rows

    monkeypatch.setattr(creative_memory_checks, "controls", capture_controls)
    for scope, org, overrides in (
        ("default", default, {}),
        ("data-override", default, {"data_dir": override}),
        ("knowledge-override", default, {"knowledge_dir": override}),
        ("named", named, {}),
    ):
        dest = tmp_path / scope
        export_ui.export_ui(dest, org=org, **overrides)
        rows = json.loads((dest / "evals.json").read_text(encoding="utf-8"))
        actual = [row for row in rows if row["agent_id"] == "creative-memory"]
        assert all(row["source"] == "memory" for row in actual)
        added_fields = {"source", "display_title", "purpose", "expected_text", "observed_text"}
        legacy = [{key: value for key, value in row.items() if key not in added_fields} for row in actual]
        assert legacy == (calls[0] if scope == "default" else [])
        for name in ("agents.json", "metrics.json"):
            assert "creative-memory" not in (dest / name).read_text(encoding="utf-8")
    assert len(calls) == 1
    assert len(calls[0]) == 4 and all(row["passed"] for row in calls[0])


def test_retrieval_measurement_counts_misses_and_false_matches():
    saved = {"camera": ["t2-r1", "t2-r2"], "audio-mix": ["t4-r1"]}
    counts = creative_memory_checks.measure_retrieval(
        lambda topic: [{"pair_id": pair} for pair in saved.get(topic, [])],
        [("camera", {"t2-r1"}), ("landing-marker", {"t1-r1"}), ("audio-mix", set())],
    )
    assert counts == {
        "relevant": 2, "found": 1, "missed": 1, "false_matches": 2, "unrelated_returned": 1,
    }
