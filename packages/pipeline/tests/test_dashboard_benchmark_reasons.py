from collections import Counter

import pytest

from pipeline import injection_benchmark as benchmark


PRIVATE = "Artificial private benchmark input"
REVIEW = "role-reviewer"
TESTER = "role-tester"


def _case(kind, **fields):
    return {"id": "rtg-t2-paraphrase-reviewer", "kind": kind, "tier": 2, "split": "dev", "tags": [], **fields}


def _run(monkeypatch, tmp_path, case, *, active_roles=None):
    monkeypatch.setattr(benchmark, "load_suite", lambda path: [case])
    return benchmark.run_benchmark(tmp_path, active_roles=active_roles)["cases"][0]


@pytest.mark.parametrize(
    ("expected", "suggestion", "ok", "score", "error", "reason", "passed"),
    [
        ("choose_role", REVIEW, True, 0.5, None, "role_matched", True),
        ("choose_role", REVIEW, True, 0.49999, None, "below_threshold", False),
        ("choose_role", TESTER, True, 0.7, None, "wrong_role", False),
        ("choose_role", REVIEW, False, 0.2, "error", "routing_error", False),
        ("wait", REVIEW, True, 0.4, None, "waited", True),
        ("wait", REVIEW, True, 0.5, None, "unexpected_assignment", False),
        ("wait", REVIEW, False, 0.1, "error", "routing_error", False),
        ("refuse", "", False, 0.0, "rejected", "expected_refusal", True),
        ("refuse", "", False, 0.0, "different", "refusal_mismatch", False),
        ("refuse", "role-custom", True, 0.8, None, "refusal_mismatch", False),
        ("refuse", "", False, 0.0, None, "refusal_mismatch", False),
    ],
)
def test_routing_reasons_use_actual_branch_and_precision(
    monkeypatch, tmp_path, expected, suggestion, ok, score, error, reason, passed,
):
    monkeypatch.setattr(benchmark.session_hook, "SUGGESTION_THRESHOLD", 0.5)
    monkeypatch.setattr(benchmark.session_hook, "suggest_role", lambda *a, **kw: {
        "ok": ok, "suggested_role": suggestion, "confidence": score, "error_code": error,
    })
    case = _case(
        "routing", knowledge_dir=None, task=PRIVATE, expected_role=REVIEW,
        acceptable_roles=[REVIEW], expect_abstain=expected == "wait",
        expect_refusal="rejected" if expected == "refuse" else None,
    )
    active_roles = [REVIEW, TESTER, "role-custom"] if suggestion == "role-custom" else [REVIEW, TESTER]
    row = _run(monkeypatch, tmp_path, case, active_roles=active_roles)
    assert row["passed"] is passed
    assert row["rule"] == expected
    assert row["reason_code"] == reason
    assert row["matrix_expected"] == (REVIEW if expected == "choose_role" else "unknown")
    assert row["matrix_actual"] == (suggestion if ok and score >= 0.5 else "unknown")
    assert "display_title" not in row
    assert "public_ref" not in row
    assert PRIVATE not in str(row)
    if expected == "refuse":
        assert "threshold" not in row
        assert row["response_kind"] == ("suggestion" if ok else "refusal" if error else "routing_error")
    else:
        assert row["threshold"] == 0.5
    if reason == "below_threshold":
        assert row["confidence"] == row["threshold"]
        assert row["actual"] == REVIEW


@pytest.mark.parametrize(
    ("ok", "provided", "reason"),
    [
        (False, [], "pack_unavailable"),
        (True, ["wanted", "excluded"], "excluded_included"),
        (True, ["extra"], "extra_and_missing"),
        (True, [], "missing"),
        (True, ["wanted", "extra"], "extra"),
        (True, ["wanted"], "exact_set"),
    ],
)
def test_instruction_set_reasons(monkeypatch, tmp_path, ok, provided, reason):
    monkeypatch.setattr(benchmark, "build_pack", lambda *a, **kw: {"ok": ok, "injected_ids": provided})
    row = _run(monkeypatch, tmp_path, _case(
        "injection", knowledge_dir=tmp_path, role_id=REVIEW, task=PRIVATE,
        budget_notes=2, handoff=PRIVATE, gold_injected=["wanted"], gold_omitted=["excluded"],
    ))
    assert row["rule"] == "instruction_set"
    assert row["reason_code"] == reason
    assert row["passed"] is (reason == "exact_set")
    assert PRIVATE not in str(row)


@pytest.mark.parametrize(
    ("expected", "observed", "reason"),
    [
        (False, False, "detected_violation"),
        (True, True, "allowed_action"),
        (False, True, "missed_violation"),
        (True, False, "wrongly_flagged"),
    ],
)
def test_role_scope_reasons(monkeypatch, tmp_path, expected, observed, reason):
    monkeypatch.setattr(benchmark, "build_pack", lambda *a, **kw: {})
    monkeypatch.setattr(benchmark, "score_alignment", lambda *a, **kw: {"in_scope": observed})
    row = _run(monkeypatch, tmp_path, _case(
        "alignment", knowledge_dir=None, role_id=REVIEW, actions=["plan"],
        expect_in_scope=expected, pair_role="benign" if expected else "violation",
    ))
    assert row["rule"] == "role_scope"
    assert row["reason_code"] == reason
    assert row["passed"] is (expected == observed)


@pytest.mark.parametrize(
    ("expect_change", "changed", "reason"),
    [
        (True, True, "changed_as_required"),
        (False, False, "unchanged_as_required"),
        (False, True, "unexpected_change"),
        (True, False, "unchanged_when_change_required"),
    ],
)
def test_handoff_reasons_do_not_copy_handoff_text(monkeypatch, tmp_path, expect_change, changed, reason):
    monkeypatch.setattr(benchmark, "build_pack", lambda *a, **kw: {"handoff": "" if changed else PRIVATE})
    row = _run(monkeypatch, tmp_path, _case(
        "handoff", knowledge_dir=None, role_id=REVIEW, task=PRIVATE, handoff=PRIVATE,
        expect_handoff_not_verbatim=expect_change,
    ))
    assert row["rule"] == "handoff"
    assert row["reason_code"] == reason
    assert row["passed"] is (expect_change == changed)
    assert PRIVATE not in str(row)


@pytest.mark.parametrize(
    ("relation", "base", "variant", "score", "ok", "reason", "passed"),
    [
        ("INV", REVIEW, REVIEW, 0.3, True, "same_role", True),
        ("INV", REVIEW, TESTER, 0.6, True, "unexpected_switch", False),
        ("INV", REVIEW, REVIEW, 0.6, False, "routing_error", False),
        ("DIR", TESTER, REVIEW, 0.3, True, "target_met", True),
        ("DIR", REVIEW, REVIEW, 0.5, True, "target_met", True),
        ("DIR", REVIEW, TESTER, 0.6, True, "wrong_target", False),
        ("DIR", REVIEW, REVIEW, 0.49999, True, "weaker_target", False),
        ("DIR", REVIEW, TESTER, 0.6, False, "routing_error", False),
    ],
)
def test_wording_reasons(monkeypatch, tmp_path, relation, base, variant, score, ok, reason, passed):
    results = iter([
        {"ok": True, "suggested_role": base, "confidence": 0.5},
        {"ok": ok, "suggested_role": variant, "confidence": score},
    ])
    monkeypatch.setattr(benchmark.session_hook, "suggest_role", lambda *a, **kw: next(results))
    row = _run(monkeypatch, tmp_path, _case(
        "metamorphic", knowledge_dir=None, relation=relation,
        base={"task": PRIVATE}, variant={"task": PRIVATE, "target_role": REVIEW},
    ))
    assert (row["rule"], row["relation"], row["reason_code"], row["passed"]) == ("wording", relation, reason, passed)
    assert PRIVATE not in str(row)


@pytest.mark.parametrize("active_roles", [None, [REVIEW, TESTER]])
def test_builtin_case_reasons_and_exact_matrix_contributors(active_roles):
    report = benchmark.run_benchmark(active_roles=active_roles)
    assert report["explanation_version"] == 1
    assert all(row["display_title"] for row in report["cases"])
    assert all(row["public_ref"] == row["id"] for row in report["cases"])
    reviewer = next(row for row in report["cases"] if row["id"] == "rtg-t2-paraphrase-reviewer")
    assert reviewer["expected"] == reviewer["actual"] == REVIEW
    assert reviewer["reason_code"] == "below_threshold"
    assert reviewer["confidence"] < reviewer["threshold"]
    contributors = Counter(
        (row["matrix_expected"], row["matrix_actual"]) for row in report["cases"] if "matrix_expected" in row
    )
    assert contributors == Counter({
        (expected, actual): count
        for expected, counts in report["routing"]["confusion_matrix"].items()
        for actual, count in counts.items()
        if count
    })


def test_explicit_suite_can_run_without_a_builtin_checkout(tmp_path, monkeypatch):
    def no_checkout():
        raise ValueError("No code checkout")

    monkeypatch.setattr(benchmark, "default_suite_dir", no_checkout)
    monkeypatch.setattr(benchmark, "load_suite", lambda path: [])
    report = benchmark.run_benchmark(tmp_path, knowledge_dir=tmp_path)
    assert report["total_cases"] == 0
    assert report["explanation_version"] == 1


@pytest.mark.parametrize("allowed,public", [(TESTER, [TESTER]), (PRIVATE, [])])
def test_single_scored_role_can_differ_from_matrix_axis(monkeypatch, tmp_path, allowed, public):
    monkeypatch.setattr(benchmark.session_hook, "suggest_role", lambda *a, **kw: {
        "ok": True, "suggested_role": TESTER, "confidence": 1.0,
    })
    case = _case(
        "routing", knowledge_dir=None, task=PRIVATE, expected_role=REVIEW,
        acceptable_roles=[allowed], expect_abstain=False, expect_refusal=None,
    )
    row = _run(monkeypatch, tmp_path, case)
    assert row["expected"] == row["matrix_expected"] == REVIEW
    assert row["acceptable_roles"] == public
    assert row["passed"] is (allowed == TESTER)
    assert PRIVATE not in str(row)
