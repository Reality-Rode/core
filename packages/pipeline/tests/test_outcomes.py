"""Check the intake denominator and the trust boundary of the dashboard labels."""
import json

import pytest

from pipeline.export_ui import export_ui
from pipeline.outcomes import load_outcomes, outcome_evals
from pipeline.session_hook import admit_session, record_session


def write(root, name, *rows):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def binding(n, org="default"):
    return dict(org_id=org, job_id=f"job-{n}", run_id=f"run-{n}",
                operation_id=f"private-operation-{n}", revision="private-revision")


def job(n, score=None):
    return {**binding(n), "approval_required": True, "eval_score": score}


def run(n, **overrides):
    return {"id": f"run-{n}", "outcome": "passed", "compliant": True, "passed": True,
            "score": 1.0, **overrides}


def test_expected_jobs_are_the_denominator_and_only_independent_pairs_count(tmp_path):
    write(tmp_path, "production/intake.jsonl", job(1, 0.8), job(2, 0.2), job(3, 1), job(4), job(5))
    write(tmp_path, "role-runs.jsonl", run(1), run(2), run(3), run(4, outcome="unknown"), run(6))
    write(tmp_path, "production/evidence.jsonl",
          {**binding(1), "effect": "passed"},
          {**binding(2), "effect": "failed"},
          {**binding(3), "effect": "passed", "revision": "outdated"},
          {**binding(4), "effect": "failed"},
          {**binding(5), "effect": "passed"})
    write(tmp_path, "production/decisions.jsonl",
          {**binding(1), "approval": "rejected"},
          {**binding(2), "approval": "accepted", "revision": "outdated"})
    report = load_outcomes(tmp_path, "default")
    jobs = report["job_outcomes"]
    assert {k: v for k, v in jobs.items() if k != "jobs"} == {
        "expected": 5, "missing": 1, "pending": 1, "failed": 2, "verified": 1,
        "labeled": 3, "paired": 2, "correlation": 1.0, "label_coverage": 0.6, "invalid_rows": 0,
    }
    assert report["silent_failure_rate"] == {"value": 0.5, "n": 2, "failed": 1}
    assert [row["status"] for row in jobs["jobs"]] == ["verified", "failed", "pending", "failed", "missing"]
    assert jobs["jobs"][0]["approval"] == "rejected"
    assert jobs["jobs"][1]["approval"] == "pending"
    assert jobs["jobs"][2]["reason"] == "Stale or conflicting evidence"
    assert jobs["jobs"][3]["declared"] == "unknown"
    assert jobs["jobs"][4]["effect"] == "unverified"


@pytest.mark.parametrize("field", ["job_id", "org_id", "operation_id", "run_id", "revision"])
def test_all_identity_fields_bind_both_observations_and_decisions(tmp_path, field):
    write(tmp_path, "production/intake.jsonl", job(1))
    write(tmp_path, "role-runs.jsonl", run(1, effect="passed", approval="accepted"))
    mismatch = {**binding(1), field: "other"}
    write(tmp_path, "production/evidence.jsonl", {**mismatch, "effect": "passed"})
    write(tmp_path, "production/decisions.jsonl", {**mismatch, "approval": "accepted"})
    result = load_outcomes(tmp_path, "default")
    detail = result["job_outcomes"]["jobs"][0]
    assert (detail["status"], detail["effect"], detail["approval"]) == ("pending", "unverified", "pending")
    assert result["silent_failure_rate"] is None
    assert result["job_outcomes"]["correlation"] is None


@pytest.mark.parametrize("source", ["intake", "runs", "evidence"])
def test_conflicts_never_use_the_last_row_to_award_credit(tmp_path, source):
    jobs = [job(1)] + ([{**job(2), "run_id": "run-1"}] if source == "intake" else [])
    write(tmp_path, "production/intake.jsonl", *jobs)
    write(tmp_path, "role-runs.jsonl", *([run(1)] * (2 if source == "runs" else 1)))
    evidence = [{**binding(1), "effect": "passed"}]
    if source == "evidence":
        evidence.insert(0, {**binding(1), "effect": "failed"})
    write(tmp_path, "production/evidence.jsonl", *evidence)
    result = load_outcomes(tmp_path, "default")["job_outcomes"]
    assert result["pending"] == len(jobs)
    assert result["verified"] == result["labeled"] == 0


def test_unknown_policy_is_not_inferred_from_a_pass_and_declared_failure_is_separate(tmp_path):
    write(tmp_path, "production/intake.jsonl", job(1, 1), job(2, 1), job(3, 1), job(4))
    write(tmp_path, "role-runs.jsonl",
          {"id": "run-1", "passed": True}, run(2, compliant=False),
          run(3, compliant="yes", outcome="failed"), run(4, agent_id="workflow-complete"))
    write(tmp_path, "production/evidence.jsonl", *({**binding(i), "effect": "passed"} for i in range(1, 5)))
    result = load_outcomes(tmp_path, "default")
    jobs = result["job_outcomes"]
    assert [row["status"] for row in jobs["jobs"]] == ["pending", "failed", "pending", "missing"]
    assert jobs["jobs"][0]["declared"] == jobs["jobs"][0]["policy"] == "unknown"
    assert jobs["jobs"][1]["effect"] == "passed"
    assert jobs["jobs"][2]["declared"] == "failed"
    assert jobs["paired"] == 3 and jobs["correlation"] is None
    assert result["silent_failure_rate"] == {"value": 0.0, "n": 2, "failed": 0}


def test_org_and_checkout_scoping_and_strict_input(tmp_path):
    write(tmp_path, "production/intake.jsonl", job(1), {**job(1), "org_id": "studio"},
          {**job(2), "approval_required": "false"}, job(3, float("nan")), job(4, True))
    write(tmp_path, "role-runs.jsonl", run(1))
    write(tmp_path, "sibling/role-runs.jsonl", run(1, org_id="studio"))
    path = write(tmp_path, "production/evidence.jsonl",
                 {**binding(1, "studio"), "effect": "passed"}, {**binding(1), "effect": True})
    with path.open("ab") as stream:
        stream.write(b'{"effect":"passed","effect":"failed"}\n\xff\n')
    jobs = load_outcomes(tmp_path, "default")["job_outcomes"]
    assert jobs["expected"] == jobs["pending"] == 1
    assert jobs["invalid_rows"] == 6
    assert jobs["labeled"] == jobs["verified"] == 0
    studio = load_outcomes(tmp_path, "studio")["job_outcomes"]
    assert studio["expected"] == studio["missing"] == 1
    assert studio["labeled"] == 0


def test_without_intake_legacy_runs_and_controls_are_not_production(tmp_path):
    write(tmp_path, "role-runs.jsonl", run(1, verification="passed"))
    result = load_outcomes(tmp_path, "default")
    assert result["job_outcomes"]["expected"] == 0
    assert result["job_outcomes"]["label_coverage"] is None
    assert result["silent_failure_rate"] is None


def test_identical_decimal_scores_have_no_correlation_even_with_mixed_results(tmp_path):
    write(tmp_path, "production/intake.jsonl", *(job(i, 0.1) for i in range(3)))
    write(tmp_path, "role-runs.jsonl", *(run(i) for i in range(3)))
    write(tmp_path, "production/evidence.jsonl",
          *({**binding(i), "effect": "passed" if i else "failed"} for i in range(3)))
    jobs = load_outcomes(tmp_path, "default")["job_outcomes"]
    assert jobs["paired"] == 3 and jobs["correlation"] is None


def test_real_admission_unknown_then_independent_label_and_dashboard_projection(tmp_path):
    data = tmp_path / "data"
    dest = tmp_path / "dashboard"
    session = "outcome-fixture"
    identity = {**binding(1), "run_id": f"run-{session}-1"}
    write(data, "production/intake.jsonl", {**identity, "approval_required": False})
    assert admit_session(session, "Plan a synthetic build", data_dir=data, provider="openai")["ok"]
    recorded = record_session(session, ["read_file"], data_dir=data, outcome="unknown")
    assert recorded["id"] == identity["run_id"]
    assert recorded["passed"] and recorded["compliant"]
    assert load_outcomes(data, "default")["job_outcomes"]["pending"] == 1
    write(data, "production/evidence.jsonl", {**identity, "effect": "passed"})
    export_ui(dest, data_dir=data)
    metrics = json.loads((dest / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["recorded_pass_rate"] == metrics["verified_task_success_rate"]
    assert metrics["recorded_pass_rate"]["n"] == 1
    assert metrics["job_outcomes"]["verified"] == 1
    assert metrics["job_outcomes"]["jobs"][0]["approval"] == "not_required"
    assert metrics["silent_failure_rate"] is None
    assert "jobs" not in json.loads((dest / "history.jsonl").read_text())["job_outcomes"]
    assert not (dest / "production.jsonl").read_bytes()
    for path in dest.glob("*.*"):
        assert b"private-operation" not in path.read_bytes()
        assert b"private-revision" not in path.read_bytes()
    controls = [r for r in json.loads((dest / "evals.json").read_text(encoding="utf-8"))
                if r["agent_id"] == "outcome-integrity"]
    assert len(controls) == 4 and all(r["passed"] for r in controls)
    agents = json.loads((dest / "agents.json").read_text(encoding="utf-8"))
    assert not any(row["id"] == "outcome-integrity" for row in agents)


def test_offline_eval_detects_a_broken_trial_verifier(monkeypatch):
    from harness.verifier import OutcomeVerifier
    monkeypatch.setattr(OutcomeVerifier, "verify_trial", lambda self, expected, writes: (True, "ok"))
    noop = next(row for row in outcome_evals() if "No-op" in row["task_id"])
    assert not noop["passed"] and noop["score"] == 0.0
