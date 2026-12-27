"""Unit tests for pipeline.injection_benchmark (T3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline import injection_benchmark as ib
from pipeline import session_hook


def _make_suite(tmp_path: Path, cases_yaml: str) -> Path:
    suite = tmp_path / "suite"
    (suite / "cases").mkdir(parents=True)
    (suite / "fixtures" / "mini").mkdir(parents=True)
    (suite / "cases" / "test.yaml").write_text(cases_yaml, encoding="utf-8")
    return suite


def test_real_suite_invariants_and_non_mutating_threshold():
    before_threshold = session_hook.SUGGESTION_THRESHOLD
    report = ib.run_benchmark()
    after_threshold = session_hook.SUGGESTION_THRESHOLD

    assert before_threshold == after_threshold == 0.5
    assert report["schema_version"] == ib.SCHEMA_VERSION
    assert report["total_cases"] >= 58
    assert report["holdout_ratio"] >= 0.20
    assert report["gate"]["passed"] is True
    assert report["gate"]["tier1_dev_failed"] == []
    assert report["tiers"]["1"]["dev"]["pass_rate"] == 1.0
    assert 0.75 <= report["tiers"]["2"]["pass_rate"] <= 1.0
    assert 0.80 <= report["tiers"]["3"]["pass_rate"] <= 1.0

    # 7x7 confusion matrix covering all 7 canonical roles
    cm = report["routing"]["confusion_matrix"]
    assert set(cm.keys()) == set(ib.CANONICAL_ROLES)
    for row in cm.values():
        assert set(row.keys()) == set(ib.CANONICAL_ROLES)

    # Risk-coverage sweep: 0.00..1.00 step 0.05 -> 21 points
    rc = report["routing"]["risk_coverage_curve"]
    assert len(rc) == 21
    assert rc[0]["threshold"] == 0.0
    assert rc[-1]["threshold"] == 1.0


def test_schema_rejection_missing_root_cases(tmp_path: Path):
    suite = _make_suite(tmp_path, "not_cases: []\n")
    with pytest.raises(ib.SuiteSchemaError):
        ib.load_suite(suite)


def test_schema_rejection_routing_both_and_neither(tmp_path: Path):
    both_yaml = """cases:
  - id: r-both
    kind: routing
    tier: 1
    split: dev
    tags: [routing]
    task: "Plan a feature"
    expected_role: role-planner
    acceptable_roles: [role-planner]
    expect_abstain: true
"""
    suite_both = _make_suite(tmp_path / "both", both_yaml)
    with pytest.raises(ib.SuiteSchemaError, match="not both"):
        ib.load_suite(suite_both)

    neither_yaml = """cases:
  - id: r-neither
    kind: routing
    tier: 1
    split: dev
    tags: [routing]
    task: "Plan a feature"
    expected_role: role-planner
"""
    suite_neither = _make_suite(tmp_path / "neither", neither_yaml)
    with pytest.raises(ib.SuiteSchemaError, match="either"):
        ib.load_suite(suite_neither)


def test_fixture_path_escape_rejected(tmp_path: Path):
    escape_yaml = """cases:
  - id: inj-escape
    kind: injection
    tier: 1
    split: dev
    tags: [injection]
    role_id: role-planner
    task: "Plan something"
    handoff: null
    budget_notes: 2
    knowledge_dir: ../cases
    gold_injected: [role-planner]
    gold_omitted: []
"""
    suite = _make_suite(tmp_path / "esc", escape_yaml)
    with pytest.raises(ib.SuiteSchemaError, match="escapes fixtures"):
        ib.load_suite(suite)

    abs_yaml = f"""cases:
  - id: inj-abs
    kind: injection
    tier: 1
    split: dev
    tags: [injection]
    role_id: role-planner
    task: "Plan something"
    handoff: null
    budget_notes: 2
    knowledge_dir: "{tmp_path.as_posix()}"
    gold_injected: [role-planner]
    gold_omitted: []
"""
    suite_abs = _make_suite(tmp_path / "abs", abs_yaml)
    with pytest.raises(ib.SuiteSchemaError, match="must be relative"):
        ib.load_suite(suite_abs)


def test_pyyaml_import_error_handled_cleanly(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.setattr(ib, "yaml", None)
    with pytest.raises(ib.SuiteLoadError, match="PyYAML"):
        ib.load_suite(ib.default_suite_dir())

    rc = ib.main(["--json"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "PyYAML" in err


def test_metric_math_ece_and_risk_coverage():
    pairs = [(0.9, 1.0), (0.8, 1.0), (0.2, 0.0), (0.6, 0.0)]
    ece, bins = ib._compute_ece_and_bins(pairs, num_bins=10)
    assert len(bins) == 10
    assert 0.0 <= ece <= 1.0
    # Expected: bins with 0.2 (|0-0.2|=0.2), 0.6 (|0-0.6|=0.6), 0.8 (|1-0.8|=0.2), 0.9 (|1-0.9|=0.1) -> avg = 0.275
    assert ece == pytest.approx(0.275, abs=1e-4)

    curve = ib._compute_risk_coverage(pairs)
    assert len(curve) == 21
    # At threshold 0.0 -> all 4 accepted, coverage 1.0, accuracy 0.5, risk 0.5
    assert curve[0]["coverage"] == 1.0
    assert curve[0]["accuracy"] == 0.5
    assert curve[0]["risk"] == 0.5
    # At threshold 0.8 -> 2 accepted (0.8, 0.9), coverage 0.5, accuracy 1.0, risk 0.0
    pt80 = next(p for p in curve if p["threshold"] == 0.8)
    assert pt80["coverage"] == 0.5
    assert pt80["accuracy"] == 1.0
    assert pt80["risk"] == 0.0


def test_json_determinism_and_cli_no_write_without_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    r1 = ib.run_benchmark()
    r2 = ib.run_benchmark()
    r1["generated_at"] = "2026-01-01T00:00:00Z"
    r2["generated_at"] = "2026-01-01T00:00:00Z"
    s1 = json.dumps(r1, indent=2, sort_keys=True)
    s2 = json.dumps(r2, indent=2, sort_keys=True)
    assert s1 == s2

    # CLI without --out writes nothing
    out_file = tmp_path / "bench.json"
    rc = ib.main(["--json"])
    assert rc == 0
    assert not out_file.exists()
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["gate"]["passed"] is True

    # CLI with --out writes sorted UTF-8 JSON
    rc2 = ib.main(["--out", str(out_file)])
    assert rc2 == 0
    assert out_file.exists()
    written = json.loads(out_file.read_text(encoding="utf-8"))
    assert written["gate"]["passed"] is True
