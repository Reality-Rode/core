import itertools
from pathlib import Path
import json
from types import SimpleNamespace

import pytest

from pipeline import review_experiments as trials, review_replay as replay


def synthetic_model(cases, *, regress=False):
    threads = itertools.count()

    def invoke(prompt, tier, model):
        receipt = {"thread": str(next(threads)), "usage": {}, "tokens": 5}
        if "Independently check" in prompt:
            return json.dumps({"approved": True, "reason": "Matches"}), receipt
        task = json.loads(prompt.splitlines()[-1])
        case = next(c for c in cases if c["input"]["brief"] == task["task"] and c["input"]["fixture"] == task["input"])
        assert task["input"] == case["input"]["fixture"]
        assert "controls" not in task
        candidate = "trial-candidate" in prompt
        ok = candidate or case["clean_control"]
        if regress and candidate and case["clean_control"]:
            ok = False
        return json.dumps(case["controls"]["corrected" if ok else "broken"]), receipt

    return invoke


def test_paired_first_attempts_and_clean_controls(tmp_path):
    cases = replay.load_dev_cases(tmp_path, "default")
    arms = {"baseline": "previous", "candidate": "trial-candidate"}
    targets = {cases[0]["id"]}
    result = trials.compare(cases, arms, "test", 3, targets, synthetic_model(cases), {})
    assert result["decision"] == "eligible"
    assert result["candidate"]["passed"] == result["pairs"] == 3 * len(cases)
    assert result["baseline"]["high_misses"] > 0
    assert result["baseline"]["checker_failures"] == result["wins"] * 3
    assert result["baseline"]["cost_usd"] is None
    bad = trials.compare(cases, arms, "test", 3, targets, synthetic_model(cases, regress=True), {})
    assert bad["candidate"]["false_returns"] and bad["decision"] == "rejected"
    assert trials.compare(cases, arms, "test", 1, targets, synthetic_model(cases), {})["decision"] == "inconclusive"


def setup_trial(root, monkeypatch):
    data = root / "data"
    kdir = root / "knowledge"
    kdir.mkdir()
    monkeypatch.setattr(trials, "resolve_org", lambda *_: SimpleNamespace(
        org_id="default", knowledge_dir=kdir, data_dir=data))
    header = "---\nid: policy-private\ntype: policy\n---\n"
    (kdir / "policy-private.md").write_text(header + "Original", encoding="utf-8")
    candidate = root / "proposed.md"
    candidate.write_text(header + "trial-candidate", encoding="utf-8")
    spec = root / "hypothesis.json"
    spec.write_text(json.dumps(dict(
        id="private-name", family="acceptance", title="A trial", rationale="Test",
        target_case_ids=["save-duplicate-write"], approach="Show evidence",
        write_paths=["knowledge/policy-private.md"], parent_staging_sha="test",
    )), encoding="utf-8")
    monkeypatch.setattr(trials, "_prepare", lambda org, rel, instructions, *_: (instructions, "fixed"))
    monkeypatch.setattr(trials, "frozen_manifest", lambda: "1" * 64)
    return SimpleNamespace(repo=root, spec=spec, candidate=candidate, org="default", model="test", repeats=2,
                           workflow="feature-delivery", role="role-implementer", approved_inputs=True,
                           holdout_digest="1" * 64)


def test_holdout_pinned_to_exact_comparison_and_budget(tmp_path, monkeypatch):
    args = setup_trial(tmp_path, monkeypatch)
    data = tmp_path / "data"
    cases = replay.load_dev_cases(data, "default")
    model = synthetic_model(cases)
    monkeypatch.setattr(replay, "load_holdout_cases", lambda: pytest.fail("read holdout during development"))
    assert trials.run_comparison(args, invoke=model)["decision"] == "eligible"
    original = replay.checker_fingerprint
    with monkeypatch.context() as m:
        m.setattr(replay, "checker_fingerprint", lambda case: "changed-" + original(case))
        with pytest.raises(ValueError, match="eligible"):
            trials.run_comparison(args, invoke=model, holdout_loader=lambda: pytest.fail("read changed trial"), budget=1)
    # Use independent synthetic inputs here. Never read the actual holdout suite.
    sample = dict(cases[0], id="holdout-test", family="holdout-independent", split="holdout",
                  input=dict(cases[0]["input"], brief="A separate test brief"))
    result = trials.run_comparison(args, invoke=synthetic_model([sample]), holdout_loader=lambda: [sample], budget=1)
    assert result["decision"] == "confirmed" and "families" not in result
    with pytest.raises(ValueError, match="HOLDOUT_BUDGET_EXHAUSTED"):
        trials.run_comparison(args, invoke=model, holdout_loader=lambda: pytest.fail("exhausted"), budget=1)
    assert not trials.public_reports(data, "another")
    reports = trials.public_reports(data, "default")
    assert [r["decision"] for r in reports] == ["confirmed", "eligible"]
    assert "private" not in json.dumps(reports)
    assert "Original" in (tmp_path / "knowledge/policy-private.md").read_text()


def test_preapproval_and_manifest_are_mandatory(tmp_path, monkeypatch):
    args = setup_trial(tmp_path, monkeypatch)
    args.approved_inputs = False
    with pytest.raises(ValueError, match="approved"):
        trials.run_comparison(args, invoke=lambda *_: pytest.fail("No provider call"))
    args.approved_inputs = True
    model = synthetic_model(replay.load_dev_cases(tmp_path, "default"))
    assert trials.run_comparison(args, invoke=model)["decision"] == "eligible"
    monkeypatch.setattr(trials, "frozen_manifest", lambda: "2" * 64)
    with pytest.raises(ValueError, match="Frozen"):
        trials.run_comparison(args, holdout_loader=lambda: pytest.fail("must refuse"), budget=1)
    assert trials.public_reports(tmp_path / "data", "default")[0]["decision"] == "interrupted"


def test_real_handoffs_reach_the_evaluated_role_and_enforce_injection(monkeypatch):
    from pipeline import injection_benchmark
    org = trials.resolve_org(trials.find_code_root(), "default")
    rel = Path("roles/role-implementer.md")
    original = (org.knowledge_dir / rel).read_text(encoding="utf-8")
    arms = dict(baseline=original, candidate=original + "\\nCheck pending writes before handoff.")
    packs, _ = trials._prepare(org, rel, arms, "role-implementer", "feature-delivery")
    assert "Step: 2" in packs["baseline"] and "Handoff from Previous Step" in packs["baseline"]
    assert "Check pending writes" in packs["candidate"] and "Check pending writes" not in packs["baseline"]
    monkeypatch.setattr(injection_benchmark, "run_benchmark", lambda **kw: {"gate": {"passed": False}})
    with pytest.raises(ValueError, match="Injection safeguard failed"):
        trials._prepare(org, rel, arms, "role-implementer", "feature-delivery")


def test_no_eligibility_after_denied_or_malformed_independent_reviews(tmp_path):
    cases = replay.load_dev_cases(tmp_path, "default")
    model = synthetic_model(cases)
    arms = dict(baseline="old", candidate="trial-candidate")
    for bad in ({"approved": False, "reason": "rejected"}, {"reason": "incomplete"}):
        def refuse(prompt, tier, name):
            answer, usage = model(prompt, tier, name)
            return (json.dumps(bad) if "Independently check" in prompt else answer), usage
        result = trials.compare(cases, arms, "test", 2, {cases[0]["id"]}, refuse, {})
        assert result["candidate"]["eventual"] == 0
        assert result["decision"] == "inconclusive"


def test_workflow_hands_off_verified_case_and_stops_on_missing_criterion(tmp_path):
    case = replay.load_dev_cases(tmp_path, "default")[0]
    threads = itertools.count()
    applied = []
    def worker(prompt, tier, model):
        thread = next(threads)
        if "Independently check" in prompt:
            output = {"approved": True, "reason": "checked"}
        else:
            task = json.loads(prompt.splitlines()[-1])
            if "Hand off the input" in prompt:
                assert task["input"] == replay.worker_input(case)
                output = task["input"] if "drop-criterion" not in prompt else {"fixture": task["input"]["fixture"]}
            else:
                applied.append(task)
                output = case["controls"]["corrected"]
        return json.dumps(output), {"thread": str(thread), "tokens": 1, "usage": {}}

    bad = trials._attempt(case, ["plan", "drop-criterion", "implement"], "mock", worker, {})
    assert bad["high_misses"] == 1 and bad["retries"] == 2 and not applied
    good = trials._attempt(case, ["plan", "coordinate", "implement"], "mock", worker, {})
    assert good["passed"] and good["eventual"] and good["tokens"] == 6
    assert applied == [{"task": case["input"]["brief"], "input": case["input"]["fixture"]}]


def test_directory_route_bound_to_host_before_opening_trial(tmp_path, monkeypatch):
    from pipeline import session_hook
    args = setup_trial(tmp_path, monkeypatch)
    def route(host, requested):
        assert host == trials.find_code_root() and requested == args.repo
        return SimpleNamespace(org_id="default", directory=tmp_path / "assigned")
    monkeypatch.setattr(session_hook, "_directory_route", route)
    monkeypatch.setattr(trials, "resolve_org", lambda *_: pytest.fail("must refuse before reading trial"))
    with pytest.raises(ValueError, match="directory team"):
        trials.run_comparison(args)
    args.repo = tmp_path / "assigned"
    args.org = "other"
    with pytest.raises(ValueError, match="directory team"):
        trials.run_comparison(args)


def test_reject_changed_authority_and_unverified_controls(tmp_path, monkeypatch):
    args = setup_trial(tmp_path, monkeypatch)
    args.candidate.write_text("---\nid: policy-private\ntype: policy\nforbidden: []\n---\nnew")
    with pytest.raises(ValueError, match="authority"):
        trials.run_comparison(args, invoke=lambda *_: pytest.fail("must refuse"))
    case = replay.load_dev_cases(tmp_path, "default")[0]
    case["controls"]["corrected"] = case["controls"]["broken"]
    with pytest.raises(ValueError, match="control"):
        trials.compare([case], {}, "test", 3, set(), lambda *_: pytest.fail("must refuse"), {})
