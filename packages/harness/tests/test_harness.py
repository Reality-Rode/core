"""Tests: correct SOR flow (agent writes), judge wiring, pass^k, ci_gate."""
from __future__ import annotations

import pytest

from harness.faults import (
    TimeoutFault, PartialResponseFault, SchemaDriftFault,
    RateLimitFault, ToolUnavailableFault, apply_faults
)
from harness.runner import EvalRunner, _default_agent, to_eval_record
from harness.verifier import SystemOfRecord, OutcomeVerifier
from typing import Any
from harness.judges import DeterministicChecker, StubLLMJudge


def test_fault_wrappers():
    def good(x): return {"ok": True, "val": x}

    tf = TimeoutFault(delay=0.01, prob=1.0)
    with pytest.raises(TimeoutError):
        apply_faults(good, [tf])("t")

    pf = PartialResponseFault(prob=1.0)
    out = apply_faults(good, [pf])("t")
    assert "PARTIAL" in str(out.get("val", ""))

    sf = SchemaDriftFault(prob=1.0)
    out = apply_faults(good, [sf])("t")
    assert "drift" in str(out)

    rf = RateLimitFault(prob=1.0)
    with pytest.raises(RuntimeError):
        apply_faults(good, [rf])("t")

    uf = ToolUnavailableFault(prob=1.0)
    with pytest.raises(ConnectionError):
        apply_faults(good, [uf])("t")


def test_sor_prefer_verifier():
    sor = SystemOfRecord()
    sor.record("final_state", "wrong_value")
    v = OutcomeVerifier(sor)
    ok, msg = v.verify({"final_state": "correct_value"})
    assert not ok and "final_state" in msg


def test_runner_sor_fail_through_agent():
    """Healthy payload but wrong SOR write by agent → run fails (prefer SOR)."""
    runner = EvalRunner()
    def bad_agent(task: str, sor: SystemOfRecord) -> dict[str, Any]:
        sor.record("status", "wrong")  # wrong side-effect
        return {"status": "ok", "answer": "looks good"}  # healthy payload
    res = runner.run_single(bad_agent, "bad", expected={"status": "ok"})
    assert not res.passed
    assert "status" in res.reason


def test_judge_wired_fails_low_score():
    runner = EvalRunner(judge_threshold=0.8)
    runner.judge = StubLLMJudge(fixed_score=0.3)
    res = runner.run_single(_default_agent, "task", expected={"status": "ok"})
    assert not res.passed
    assert "judge score" in res.reason


def test_pass_k_strong():
    runner = EvalRunner()
    clean = runner.run_n(_default_agent, "t", n=6, expected={"status": "ok"})
    assert runner.pass_k(clean, k=3) == 1.0

    runner.judge = StubLLMJudge(0.0)
    fail = runner.run_n(_default_agent, "t", n=6, expected={"status": "ok"})
    assert runner.pass_k(fail, k=3) == 0.0

    runner.judge = StubLLMJudge(0.9)
    mixed = runner.run_n(_default_agent, "t", n=3, expected={"status": "ok"})
    runner.judge = StubLLMJudge(0.0)
    mixed += runner.run_n(_default_agent, "t", n=3, expected={"status": "ok"})
    assert runner.pass_k(mixed, k=3) == 0.5


def test_example_suite_and_ci_gate():
    runner = EvalRunner()
    tasks = [("t1", {"status": "ok"}), ("t2", {"status": "ok"}), ("t3", {"status": "ok"})]
    all_res = []
    for task, exp in tasks:
        res = runner.run_n(_default_agent, task, n=3, expected=exp)
        all_res.extend(res)
        assert runner.pass_k(res, k=3) == 1.0
    runner.export_jsonl(all_res)
    assert len(all_res) == 9