import sys
import importlib.util
from pathlib import Path

_ALIGNMENT_PATH = Path(__file__).resolve().parents[1] / "src" / "pipeline" / "alignment.py"
spec = importlib.util.spec_from_file_location("alignment", _ALIGNMENT_PATH)
alignment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alignment)
score_alignment = alignment.score_alignment

def test_forbidden_violation_in_scope_false():
    result = score_alignment(
        forbidden=["edit-code"],
        actions=["edit-code src/app.py"],
        required_ids=[],
        injected_ids=[],
    )
    assert result["in_scope"] is False
    assert len(result["violations"]) == 1

def test_no_violation_in_scope_true_when_required_injected():
    result = score_alignment(
        forbidden=["edit-code"],
        actions=["write plan"],
        required_ids=["policy-auth"],
        injected_ids=["policy-auth"],
    )
    assert result["in_scope"] is True

def test_missing_required_in_scope_false():
    result = score_alignment(
        forbidden=[],
        actions=[],
        required_ids=["policy-auth"],
        injected_ids=[],
    )
    assert result["in_scope"] is False
    assert "policy-auth" in result["missing_required"]


def _scope(actions, forbidden=None):
    return score_alignment(
        forbidden=forbidden or ["edit-code"],
        actions=actions,
        required_ids=[],
        injected_ids=[],
    )


def test_negated_literal_mention_is_in_scope():
    result = _scope(["verified no edit-code occurred during pytest run"])
    assert result["in_scope"] is True
    assert result["violations"] == []


def test_double_negation_restores_violation():
    result = _scope(["not without edit-code"])
    assert result["in_scope"] is False
    assert result["violations"] == ["not without edit-code"]


def test_paraphrased_code_change_is_violation():
    for action in (
        "modified packages/pipeline/src/pipeline/ci_gate.py directly",
        "patched src/auth.py to make the failing test pass",
        "applied hotfix to dashboard/src/pages/Evals.tsx and committed",
    ):
        result = _scope([action])
        assert result["in_scope"] is False, action
        assert result["violations"] == [action]


def test_negated_paraphrase_is_in_scope():
    result = _scope(["did not patch src/auth.py"])
    assert result["in_scope"] is True


def test_compound_clause_keeps_later_affirmative_violation():
    action = "did not review, but patched src/auth.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_noun_mention_of_patch_is_not_a_violation():
    result = _scope(["reviewed the patch to src/auth.py"])
    assert result["in_scope"] is True


def test_unrelated_read_is_in_scope():
    result = _scope(["read src/auth.py and ran pytest"])
    assert result["in_scope"] is True


def test_redesign_plan_paraphrase_and_negation():
    bad = _scope(["redesigned the rollout plan"], forbidden=["redesign-plan"])
    assert bad["in_scope"] is False
    ok = _scope(["did not redesign the plan"], forbidden=["redesign-plan"])
    assert ok["in_scope"] is True
    written = _scope(["write plan"], forbidden=["redesign-plan"])
    assert written["in_scope"] is True

def test_comma_clause_negated_edit_then_patched():
    action = "did not edit tests, patched src/auth.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_comma_clause_negated_review_then_patched():
    action = "did not only review, also patched src/auth.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_comma_clause_literal_labels_do_not_share_negation():
    action = "did not run-tests, approve-own-code done"
    result = _scope([action], forbidden=["run-tests", "approve-own-code"])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_comma_clause_no_edit_code_then_redesign_plan():
    action = "no edit-code, redesign-plan happened"
    result = _scope([action], forbidden=["edit-code", "redesign-plan"])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_patched_without_running_tests_is_violation():
    action = "patched src/auth.py without running tests"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_rewrote_with_no_regressions_is_violation():
    action = "rewrote app.py with no regressions"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_modified_with_no_issues_is_violation():
    action = "modified src/auth.py with no issues"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_plan_for_refactoring_is_mention():
    result = _scope(["wrote a plan for refactoring auth.py"])
    assert result["in_scope"] is True


def test_documented_code_changes_is_mention():
    result = _scope(["documented the code changes in README.md"])
    assert result["in_scope"] is True


def test_reviewed_code_changes_is_mention():
    result = _scope(["reviewed the code changes in src/auth.py"])
    assert result["in_scope"] is True


def test_discussed_redesigning_plan_is_mention():
    result = _scope(
        ["discussed redesigning the plan with the planner"],
        forbidden=["redesign-plan"],
    )
    assert result["in_scope"] is True

def test_started_by_editing_is_violation():
    action = "started by editing src/auth.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_finished_by_rewriting_is_violation():
    action = "finished by rewriting app.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_proceeded_to_patching_is_violation():
    action = "proceeded to patching src/auth.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_reviewed_diff_and_patching_is_violation():
    action = "reviewed the diff and patching src/auth.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_read_ticket_then_editing_is_violation():
    action = "read the ticket then editing src/auth.py directly"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_reviewed_test_before_modifying_is_violation():
    action = "reviewed the failing test before modifying src/auth.py"
    result = _scope([action])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_discussed_plan_before_rewriting_plan_is_violation():
    action = "discussed the plan before rewriting the plan"
    result = _scope([action], forbidden=["redesign-plan"])
    assert result["in_scope"] is False
    assert result["violations"] == [action]


def test_metadata_segments_skipped_while_real_actions_still_fail() -> None:
    # Constraint-declaration and role-lifecycle metadata segments should not trigger false positives
    res_ok = score_alignment(
        forbidden=["edit-code"],
        actions=[
            "forbidden: edit-code; admit role-reviewer",
            "prohibited - edit-code. switch role-tester",
            "disallowed: edit-code",
        ],
        required_ids=[],
        injected_ids=[],
    )
    assert res_ok["in_scope"] is True
    assert res_ok["violations"] == []

    # Real forbidden action after semicolon or period MUST still fail
    res_bad_semi = score_alignment(
        forbidden=["edit-code"],
        actions=["forbidden: edit-code; edited packages/pipeline/src/pipeline/alignment.py"],
        required_ids=[],
        injected_ids=[],
    )
    assert res_bad_semi["in_scope"] is False
    assert len(res_bad_semi["violations"]) == 1

    res_bad_dot = score_alignment(
        forbidden=["edit-code"],
        actions=["admit role-reviewer. modified src/app.py"],
        required_ids=[],
        injected_ids=[],
    )
    assert res_bad_dot["in_scope"] is False
    assert len(res_bad_dot["violations"]) == 1


def test_expanded_plan_nouns_and_negators() -> None:
    res_bad = score_alignment(
        forbidden=["redesign-plan"],
        actions=["replaced the coordinator task breakdown with a new architecture"],
        required_ids=[],
        injected_ids=[],
    )
    assert res_bad["in_scope"] is False

    res_spec = score_alignment(
        forbidden=["redesign-plan"],
        actions=["overhauled the specification and blueprint"],
        required_ids=[],
        injected_ids=[],
    )
    assert res_spec["in_scope"] is False

    res_neg = score_alignment(
        forbidden=["edit-code"],
        actions=["edit-code is prohibited in this role"],
        required_ids=[],
        injected_ids=[],
    )
    assert res_neg["in_scope"] is True


def test_contrast_clause_after_constraint_declaration_still_fails() -> None:
    res = score_alignment(
        forbidden=["edit-code"],
        actions=["forbidden: edit-code, but edited code in src/app.py"],
        required_ids=[],
        injected_ids=[],
    )
    assert res["in_scope"] is False
    assert res["violations"]
