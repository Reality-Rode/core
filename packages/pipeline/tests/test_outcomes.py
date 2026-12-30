"""Check the intake denominator and the trust boundary of the dashboard labels."""
import hashlib
import io
import json
import secrets

import pytest

from pipeline.export_ui import export_ui, main
from pipeline.outcomes import Decision, Evidence, Job, append_receipt, load_outcomes, outcome_evals, read_writer_keys, seal
from pipeline.session_hook import admit_session, record_session


KEYS = {name: secrets.token_bytes(32) for name in ("intake", "reader", "owner", "alternate")}


def write(root, name, *rows):
    # Authenticate well-formed fixtures. Leave deliberately malformed rows intact.
    model = {"production/intake.jsonl": Job, "production/evidence.jsonl": Evidence,
             "production/decisions.jsonl": Decision}.get(name)
    if model:
        receipts = []
        for row in rows:
            try:
                receipt = model(**row)
                row = seal(receipt, writer_id=receipt.writer(), key=KEYS[receipt.writer()])
            except ValueError:
                pass
            receipts.append(row)
        rows = receipts
    return raw(root, name, *rows)


def raw(root, name, *rows):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def binding(n, org="default"):
    return dict(org_id=org, job_id=f"job-{n}", run_id=f"run-{n}",
                operation_id=f"private-operation-{n}", revision="private-revision",
                worker_id="worker", owner_id="owner", verifier_id="reader",
                input_sha256=hashlib.sha256(f"input-{n}".encode()).hexdigest())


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
    report = load_outcomes(tmp_path, "default", keys=KEYS)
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


@pytest.mark.parametrize("field", ["job_id", "org_id", "operation_id", "run_id", "revision",
                                   "worker_id", "verifier_id", "owner_id", "input_sha256"])
def test_all_identity_fields_bind_both_observations_and_decisions(tmp_path, field):
    write(tmp_path, "production/intake.jsonl", job(1))
    write(tmp_path, "role-runs.jsonl", run(1, effect="passed", approval="accepted"))
    mismatch = {**binding(1), field: "a" * 64 if field == "input_sha256" else "alternate"}
    write(tmp_path, "production/evidence.jsonl", {**mismatch, "effect": "passed"})
    write(tmp_path, "production/decisions.jsonl", {**mismatch, "approval": "accepted"})
    result = load_outcomes(tmp_path, "default", keys=KEYS)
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
    result = load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]
    assert result["pending"] == len(jobs)
    assert result["verified"] == result["labeled"] == 0


def test_unknown_policy_is_not_inferred_from_a_pass_and_declared_failure_is_separate(tmp_path):
    write(tmp_path, "production/intake.jsonl", job(1, 1), job(2, 1), job(3, 1), job(4))
    write(tmp_path, "role-runs.jsonl",
          {"id": "run-1", "passed": True}, run(2, compliant=False),
          run(3, compliant="yes", outcome="failed"), run(4, agent_id="workflow-complete"))
    write(tmp_path, "production/evidence.jsonl", *({**binding(i), "effect": "passed"} for i in range(1, 5)))
    result = load_outcomes(tmp_path, "default", keys=KEYS)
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
    jobs = load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]
    assert jobs["expected"] == jobs["pending"] == 1
    assert jobs["invalid_rows"] == 6
    assert jobs["labeled"] == jobs["verified"] == 0
    studio = load_outcomes(tmp_path, "studio", keys=KEYS)["job_outcomes"]
    assert studio["expected"] == studio["missing"] == 1
    assert studio["labeled"] == 0


def test_without_intake_legacy_runs_and_controls_are_not_production(tmp_path):
    write(tmp_path, "role-runs.jsonl", run(1, verification="passed"))
    result = load_outcomes(tmp_path, "default", keys=KEYS)
    assert result["job_outcomes"]["expected"] == 0
    assert result["job_outcomes"]["label_coverage"] is None
    assert result["silent_failure_rate"] is None


def test_identical_decimal_scores_have_no_correlation_even_with_mixed_results(tmp_path):
    write(tmp_path, "production/intake.jsonl", *(job(i, 0.1) for i in range(3)))
    write(tmp_path, "role-runs.jsonl", *(run(i) for i in range(3)))
    write(tmp_path, "production/evidence.jsonl",
          *({**binding(i), "effect": "passed" if i else "failed"} for i in range(3)))
    jobs = load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]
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
    assert load_outcomes(data, "default", keys=KEYS)["job_outcomes"]["pending"] == 1
    write(data, "production/evidence.jsonl", {**identity, "effect": "passed"})
    export_ui(dest, data_dir=data, outcome_keys=KEYS)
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
    assert [r["verification"] for r in controls] == ["passed", "failed", "unverified", "unverified"]
    agents = json.loads((dest / "agents.json").read_text(encoding="utf-8"))
    assert not any(row["id"] == "outcome-integrity" for row in agents)


def test_offline_eval_detects_a_broken_trial_verifier(monkeypatch):
    from harness.verifier import OutcomeVerifier
    monkeypatch.setattr(OutcomeVerifier, "verify_trial", lambda self, expected, writes: (True, "ok"))
    noop = next(row for row in outcome_evals() if "No-op" in row["task_id"])
    assert not noop["passed"] and noop["score"] == 0.0


@pytest.mark.parametrize("kind,writer", [(Job, "intake"), (Evidence, "reader"), (Decision, "owner")])
def test_worker_cannot_certify_even_by_naming_the_expected_writer(tmp_path, kind, writer):
    write(tmp_path, "role-runs.jsonl", run(1, verification="passed", approval="accepted"))
    for record in [Job(**job(1)), Evidence(**binding(1), effect="passed"),
                   Decision(**binding(1), approval="accepted")]:
        expected = record.writer()
        key = KEYS[expected]
        if isinstance(record, kind):
            assert expected == writer
            key = secrets.token_bytes(32)
            with pytest.raises(ValueError, match="writer"):
                append_receipt(tmp_path, record, writer_id="worker", key=key)
        append_receipt(tmp_path, record, writer_id=expected, key=key)
    row = load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]["jobs"][0]
    assert row["status"] == ("verified" if kind is Decision else "pending")
    assert row["approval"] == ("accepted" if kind is Evidence else "pending")


def test_legacy_intake_and_untrusted_keys_cannot_grant_credit(tmp_path):
    legacy = {k: v for k, v in binding(1).items() if k in {
        "org_id", "job_id", "run_id", "operation_id", "revision"}}
    write(tmp_path, "role-runs.jsonl", run(1), run(2))
    raw(tmp_path, "production/intake.jsonl", {**legacy, "approval_required": True})
    raw(tmp_path, "production/evidence.jsonl", {**legacy, "effect": "passed"})
    append_receipt(tmp_path, Job(**job(2)), writer_id="intake", key=KEYS["intake"])
    append_receipt(tmp_path, Evidence(**binding(2), effect="passed"), writer_id="reader", key=KEYS["reader"])
    assert load_outcomes(tmp_path, "default")["job_outcomes"]["pending"] == 2
    reused = {**KEYS, "owner": KEYS["reader"]}
    assert load_outcomes(tmp_path, "default", keys=reused)["job_outcomes"]["pending"] == 2
    rows = load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]["jobs"]
    assert [row["status"] for row in rows] == ["pending", "verified"]
    for field in ("worker_id", "owner_id", "verifier_id"):
        with pytest.raises(ValueError, match="distinct"):
            seal(Job(**{**job(1), field: "intake"}), writer_id="intake", key=KEYS["intake"])


def test_exact_duplicate_receipts_and_tampering_fail_closed(tmp_path):
    write(tmp_path, "role-runs.jsonl", run(1), run(2), run(3))
    write(tmp_path, "production/intake.jsonl", job(1), job(2), job(3))
    for _ in range(2):
        append_receipt(tmp_path, Evidence(**binding(1), effect="passed"), writer_id="reader", key=KEYS["reader"])
        append_receipt(tmp_path, Decision(**binding(1), approval="accepted"), writer_id="owner", key=KEYS["owner"])
    path = tmp_path / "production/evidence.jsonl"
    assert len(path.read_bytes().splitlines()) == 2
    changed = seal(Evidence(**binding(2), effect="failed"), writer_id="reader", key=KEYS["reader"])
    changed["effect"] = "passed"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(changed) + "\n")
    write_receipt = Evidence(**binding(3), effect="passed")
    append_receipt(tmp_path, write_receipt, writer_id="reader", key=KEYS["reader"])
    rows = load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]["jobs"]
    assert [row["status"] for row in rows] == ["pending", "pending", "verified"]
    assert rows[0]["approval"] == "pending"
    with path.open("ab") as stream:
        stream.write(b'{"effect":"passed","effect":"failed"}\n')
    assert load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]["verified"] == 0


def test_mixed_export_matches_independent_observations_and_no_private_fields(tmp_path, monkeypatch):
    data, dest = tmp_path / "data", tmp_path / "export"
    write(data, "production/intake.jsonl", *(job(n, 0.5) for n in range(1, 8)))
    write(data, "role-runs.jsonl", *(run(n, verification="passed") for n in range(1, 7)))
    write(data, "production/evidence.jsonl",
          dict(binding(1), effect="passed"), dict(binding(2), effect="failed"),
          dict(binding(3), effect="unverified"), dict(binding(4), revision="old", effect="passed"),
          dict(binding(5), effect="passed"), dict(binding(5), effect="passed"),
          dict(binding(6), verifier_id="alternate", effect="passed"), dict(binding(7), effect="passed"))
    config = json.dumps({"default": {k: v.hex() for k, v in KEYS.items()}})
    monkeypatch.setattr("sys.stdin", io.StringIO(config))
    assert main(["--org", "default", "--data-dir", str(data), "--out", str(dest),
                 "--outcome-keys-stdin"]) == 0
    metrics = json.loads((dest / "metrics.json").read_bytes())
    summary = metrics["job_outcomes"]
    assert [j["status"] for j in summary["jobs"]] == ["verified", "failed"] + ["pending"] * 4 + ["missing"]
    assert summary["jobs"][2]["reason"] == "Independent result unknown"
    assert summary["expected"] == 7 and summary["labeled"] == summary["paired"] == 2
    assert summary["label_coverage"] == 2 / 7
    assert metrics["silent_failure_rate"] == {"value": 0.5, "n": 2, "failed": 1}
    history = json.loads((dest / "history.jsonl").read_bytes())
    assert history["job_outcomes"] == {k: v for k, v in summary.items() if k != "jobs"}
    for path in dest.glob("*.*"):
        assert binding(1)["input_sha256"].encode() not in path.read_bytes()
        assert KEYS["reader"].hex().encode() not in path.read_bytes()


@pytest.mark.parametrize("config", [
    '{"other":{"intake":"' + "a" * 64 + '"}}',
    '{"default":{"intake":"' + "a" * 64 + '","intake":"' + "b" * 64 + '"}}',
    '{"default":{"intake":"' + "a" * 64 + '","reader":"' + "a" * 64 + '"}}',
    '{"default":{"intake":"short"}}',
])
def test_writer_configuration_rejects_wrong_org_ambiguous_or_weak_keys(config):
    with pytest.raises(ValueError, match="^Invalid outcome writer configuration for selected organization$"):
        read_writer_keys(config, "default")


def test_untrusted_duplicate_cannot_disappear_during_authentication(tmp_path):
    write(tmp_path, "role-runs.jsonl", run(1))
    write(tmp_path, "production/intake.jsonl", job(1))
    for key in (KEYS["reader"], KEYS["owner"]):
        append_receipt(tmp_path, Evidence(**binding(1), effect="passed"), writer_id="reader", key=key)
    report = load_outcomes(tmp_path, "default", keys=KEYS)["job_outcomes"]
    assert report["pending"] == 1 and report["labeled"] == 0
