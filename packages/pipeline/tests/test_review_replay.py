"""Contract and receipt tests for isolated review-case replay."""

from __future__ import annotations

from copy import deepcopy
import json

import pytest

from pipeline import review_cases, review_replay


def test_controls_and_worker_input_are_independent_of_expected_answer(tmp_path):
    cases = review_replay.load_dev_cases(tmp_path, "default")
    assert len(cases) >= 3
    for case in cases:
        assert review_replay.controls_pass(case)
        assert not review_replay.grade_output(case, case["controls"]["broken"])
        assert review_replay.grade_output(case, case["controls"]["corrected"])
        isolated = review_replay.worker_input(case)
        assert set(isolated) == {"brief", "fixture"}
        isolated["fixture"].clear()
        assert case["input"]["fixture"]
    save = next(case for case in cases if case["id"] == "save-duplicate-write")
    assert not review_replay.grade_output(save, [1, 1, 1, 1])
    assert not review_replay.grade_output(save, [True, 1, 1, 2])
    assert not review_replay.grade_output(save, "print([1, 1, 1, 2])")
    runnable = next(case for case in cases if case["id"] == "save-transition-table")
    assert not review_replay.grade_output(runnable, dict.fromkeys(runnable["controls"]["corrected"], "ignore"))


def test_development_and_public_rows_never_open_holdout(tmp_path, monkeypatch):
    read_json = review_replay.read_json

    def read_dev_only(path):
        assert path.name != "holdout.json"
        return read_json(path)

    monkeypatch.setattr(review_replay, "read_json", read_dev_only)
    cases = review_replay.load_dev_cases(tmp_path, "default")
    assert len(review_replay.eval_rows(tmp_path, "default")) == len(cases)


def test_replay_saves_failure_and_correction_and_refuses_stale_result(tmp_path, monkeypatch):
    case_id = "save-duplicate-write"
    assert not review_replay.replay(tmp_path, "default", case_id, [1, 2, 2, 3])["passed"]
    failed, = [row for row in review_replay.eval_rows(tmp_path, "default") if not row["passed"]]
    assert failed["task_id"] == "Saved review replay"
    assert "save-duplicate-write" not in json.dumps(failed)
    assert all(row["passed"] for row in review_replay.eval_rows(tmp_path, "other"))
    assert review_replay.replay(tmp_path, "default", case_id, [1, 1, 1, 2])["passed"]
    assert all(row["passed"] for row in review_replay.eval_rows(tmp_path, "default"))

    cases = review_replay.load_dev_cases(tmp_path, "default")
    revised = deepcopy(cases)
    revised[0]["input"]["brief"] += " Use integer counts."
    assert review_replay.checker_fingerprint(revised[0]) != review_replay.checker_fingerprint(cases[0])
    monkeypatch.setattr(review_replay, "load_dev_cases", lambda *args: revised)
    assert not any(row["task_id"] == "Saved review replay" for row in review_replay.eval_rows(tmp_path, "default"))


def test_malformed_timestamp_does_not_publish_saved_data(tmp_path):
    review_replay.replay(tmp_path, "default", "save-duplicate-write", [1, 1, 1, 2])
    with review_cases.store(tmp_path, "default", write=True) as db:
        db.execute("UPDATE results SET recorded_at = ?", ("/private/build/notes.txt",))
    rows = review_replay.eval_rows(tmp_path, "default")
    assert all(row["task_id"] == "Review checker control" for row in rows)
    assert "/private/build/notes.txt" not in json.dumps(rows)


def test_bad_checker_and_nonisolated_fixture_are_rejected(tmp_path):
    case = review_replay.load_dev_cases(tmp_path, "default")[0]
    untrusted = {**case, "checker": "local/reviewer.py"}
    with pytest.raises(ValueError, match="checker"):
        review_replay.grade_output(untrusted, [])
    leaked = deepcopy(case)
    leaked["input"]["expected"] = leaked["controls"]["corrected"]
    with pytest.raises(ValueError, match="only a brief and fixture"):
        review_replay.worker_input(leaked)
