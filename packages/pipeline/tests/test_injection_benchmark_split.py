"""Unit tests for injection_benchmark --split flag (T1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline import injection_benchmark


def _write_synthetic_suite(root: Path) -> Path:
    cases_dir = root / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    yaml_content = """cases:
  - id: syn-dev-t1
    kind: routing
    tier: 1
    split: dev
    tags: [synthetic]
    task: "Implement the new feature in packages/pipeline/src/pipeline/foo.py"
    expected_role: role-implementer
    acceptable_roles: [role-implementer]
  - id: syn-dev-t2
    kind: routing
    tier: 2
    split: dev
    tags: [synthetic]
    task: "Review the pull request diff and check code quality"
    expected_role: role-reviewer
    acceptable_roles: [role-reviewer]
  - id: syn-holdout-t1
    kind: routing
    tier: 1
    split: holdout
    tags: [synthetic]
    task: "Write unit tests and verify test coverage for the pipeline"
    expected_role: role-tester
    acceptable_roles: [role-tester]
  - id: syn-holdout-t2
    kind: routing
    tier: 2
    split: holdout
    tags: [synthetic]
    task: "Audit authentication secrets and security vulnerabilities"
    expected_role: role-security-reviewer
    acceptable_roles: [role-security-reviewer]
"""
    (cases_dir / "synthetic.yaml").write_text(yaml_content, encoding="utf-8")
    return root


def test_run_benchmark_split_dev(tmp_path: Path) -> None:
    suite = _write_synthetic_suite(tmp_path / "suite")
    report = injection_benchmark.run_benchmark(suite_dir=suite, split="dev")
    assert report["total_cases"] == 2
    assert report["splits"]["dev"]["total"] == 2
    assert report["splits"]["holdout"]["total"] == 0
    assert all(c["split"] == "dev" for c in report["cases"])


def test_run_benchmark_split_holdout(tmp_path: Path) -> None:
    suite = _write_synthetic_suite(tmp_path / "suite")
    report = injection_benchmark.run_benchmark(suite_dir=suite, split="holdout")
    assert report["total_cases"] == 2
    assert report["splits"]["dev"]["total"] == 0
    assert report["splits"]["holdout"]["total"] == 2
    assert all(c["split"] == "holdout" for c in report["cases"])


def test_run_benchmark_split_all_default(tmp_path: Path) -> None:
    suite = _write_synthetic_suite(tmp_path / "suite")
    report = injection_benchmark.run_benchmark(suite_dir=suite)
    assert report["total_cases"] == 4
    assert report["splits"]["dev"]["total"] == 2
    assert report["splits"]["holdout"]["total"] == 2


def test_run_benchmark_invalid_split_raises(tmp_path: Path) -> None:
    suite = _write_synthetic_suite(tmp_path / "suite")
    with pytest.raises(ValueError, match="Invalid split"):
        injection_benchmark.run_benchmark(suite_dir=suite, split="validation")


def test_cli_split_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    suite = _write_synthetic_suite(tmp_path / "suite")
    rc = injection_benchmark.main(["--suite", str(suite), "--split", "dev", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total_cases"] == 2
    assert out["splits"]["holdout"]["total"] == 0

    rc2 = injection_benchmark.main(["--suite", str(suite), "--split", "holdout", "--json"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["total_cases"] == 2
    assert out2["splits"]["dev"]["total"] == 0
