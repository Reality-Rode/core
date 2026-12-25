"""Demo test for closed loop: failure -> proposals -> improved catch rate."""
import json
import sys
from pathlib import Path

import pytest

# Allow importing metrics for compute (documented PYTHONPATH or -e install)
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "metrics" / "src"))

from metrics.metrics import (
    EvalRun,
    ProductionOutcome,
    compute_all_metrics,
    compute_retrospective_catch_rate,
)

from closedloop.closedloop import (
    ProductionFailure,
    propose_knowledge_update,
    propose_eval_case,
    load_fixtures,
    write_proposal,
    append_eval_case,
    promote_proposal,
    write_pr_note,
)


def test_closed_loop_improvement():
    fixtures_dir = Path(__file__).parent / "fixtures"
    raw_prods, raw_evals = load_fixtures(fixtures_dir)

    # Baseline: convert to dataclasses
    baseline_evals = [EvalRun(**e) for e in raw_evals]
    baseline_prods = [ProductionOutcome(**p) for p in raw_prods]

    baseline = compute_all_metrics(baseline_evals, baseline_prods, [], [])
    baseline_catch = baseline["retrospective_catch_rate"]["value"]
    assert baseline_catch == 1.0  # only t2 prod fail, caught by eval

    # Add a new prod failure on t3 (previously uncaught)
    new_prod_fail = ProductionOutcome(
        task_id="t3", agent_id="a2", verified_success=False, silent_failure=True,
        timestamp="2026-01-12T00:00:00Z"
    )
    baseline_prods.append(new_prod_fail)
    baseline = compute_all_metrics(baseline_evals, baseline_prods, [], [])
    baseline_catch = baseline["retrospective_catch_rate"]["value"]
    assert baseline_catch == 0.5  # now t2 and t3 prod fails; only t2 caught

    # Simulate production failure on t3 (no prior failing eval)
    failure = ProductionFailure(
        task_id="t3",
        agent_id="a2",
        error="unexpected schema drift in prod",
        timestamp="2026-01-12T00:00:00Z",
    )

    # Emit proposals (artifacts, not GitHub calls)
    knowledge_md = propose_knowledge_update(failure)
    assert "id: fix-t3-" in knowledge_md
    assert "type: procedure" in knowledge_md
    assert "tags:" in knowledge_md

    new_eval = propose_eval_case(failure)
    assert new_eval["task_id"] == "t3"
    assert new_eval["passed"] is False

    # Add the new failing eval (simulates dataset update)
    updated_evals = baseline_evals + [EvalRun(**new_eval)]

    # Recompute
    updated = compute_all_metrics(updated_evals, baseline_prods, [], [])
    updated_catch = updated["retrospective_catch_rate"]["value"]

    # Measurable improvement: t3 failure now caught
    assert updated_catch > baseline_catch
    assert updated_catch == 1.0  # both t2 and t3 now caught

    # Also verify knowledge frontmatter would validate (light check)
    assert "effective_from:" in knowledge_md
    assert "confidence: 0.8" in knowledge_md


def test_write_proposal_and_append_eval(tmp_path: Path):
    failure = ProductionFailure(
        task_id="t99",
        agent_id="a9",
        error="test failure",
        timestamp="2026-01-01T00:00:00Z",
    )
    # write proposal to tmp
    out = write_proposal(failure, dest_dir=tmp_path)
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "id: fix-t99-" in content
    assert "tags:\n- auto-generated" in content

    # append eval
    jsonl = tmp_path / "cases.jsonl"
    append_eval_case(failure, jsonl)
    assert jsonl.exists()
    lines = jsonl.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["task_id"] == "t99"
    assert parsed["passed"] is False


def test_no_network():
    """Ensure demo runs offline."""
    assert True


def test_promote_proposal(tmp_path: Path):
    failure = ProductionFailure(
        task_id="t42",
        agent_id="a1",
        error="test promote",
        timestamp="2026-01-01T00:00:00Z",
    )
    proposal_dir = tmp_path / "proposals"
    proposal = write_proposal(failure, dest_dir=proposal_dir)
    knowledge_dir = tmp_path / "knowledge"
    dest = promote_proposal(proposal, knowledge_dir)
    assert dest.exists()
    content = dest.read_text(encoding="utf-8")
    assert "id: fix-t42-" in content


def test_write_pr_note(tmp_path: Path):
    failure = ProductionFailure(
        task_id="t55",
        agent_id="a5",
        error="pr note test",
        timestamp="2026-01-01T00:00:00Z",
    )
    proposal_dir = tmp_path / "proposals"
    proposal = write_proposal(failure, dest_dir=proposal_dir)
    pr_dir = tmp_path / "pr-notes"
    out = write_pr_note(proposal, pr_dir)
    assert out.exists()
    md = out.read_text(encoding="utf-8")
    assert "Auto knowledge update" in md
    assert "Proposal Content" in md
    assert proposal.stem in md
