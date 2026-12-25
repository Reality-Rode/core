"""Tests for CI gate integration with injection benchmark (T4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline import ci_gate
from pipeline import injection_benchmark as ib


def _fake_report(*, tier1_dev_failed: list[str], t2_rate: float = 0.4, t3_rate: float = 0.1, holdout_rate: float = 0.5) -> dict:
    return {
        "gate": {
            "passed": len(tier1_dev_failed) == 0,
            "tier1_dev_failed": tier1_dev_failed,
        },
        "tiers": {
            "1": {"passed": 10, "total": 10, "pass_rate": 1.0},
            "2": {"passed": 4, "total": 10, "pass_rate": t2_rate},
            "3": {"passed": 1, "total": 10, "pass_rate": t3_rate},
        },
        "splits": {
            "dev": {"passed": 15, "total": 20, "pass_rate": 0.75},
            "holdout": {"passed": 5, "total": 10, "pass_rate": holdout_rate},
        },
    }


def test_ci_gate_real_run_passes_and_prints_headroom(capsys: pytest.CaptureFixture[str]):
    rc = ci_gate.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "policy case gate PASS" in out
    assert "injection benchmark GATE PASS" in out
    assert "HEADROOM tier2:" in out
    assert "HEADROOM tier3:" in out
    assert "HEADROOM holdout:" in out


def test_ci_gate_fails_on_tier1_dev_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.setattr(
        ci_gate,
        "run_benchmark",
        lambda suite_dir=None: _fake_report(tier1_dev_failed=["rtg-t1-planner"]),
    )
    rc = ci_gate.main()
    captured = capsys.readouterr()
    assert rc == 1
    assert "rtg-t1-planner" in captured.err


def test_ci_gate_fails_on_load_or_pyyaml_error(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    def _boom(suite_dir: Path | None = None):
        raise ib.SuiteLoadError("PyYAML is required")

    monkeypatch.setattr(ci_gate, "run_benchmark", _boom)
    rc = ci_gate.main()
    captured = capsys.readouterr()
    assert rc == 1
    assert "PyYAML" in captured.err


def test_ci_gate_passes_when_only_tier2_tier3_holdout_fail(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.setattr(
        ci_gate,
        "run_benchmark",
        lambda suite_dir=None: _fake_report(
            tier1_dev_failed=[],
            t2_rate=0.0,
            t3_rate=0.0,
            holdout_rate=0.0,
        ),
    )
    rc = ci_gate.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "injection benchmark GATE PASS" in out
    assert "HEADROOM tier2: 4/10 (0.0%)" in out
