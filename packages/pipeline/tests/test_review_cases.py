"""Quarantine and approval checks for review findings."""

from __future__ import annotations

from copy import deepcopy
import json

import pytest

from pipeline import closedloop_harvest, review_cases, review_metrics, review_replay


def _review(request_id, run_id):
    return {
        "request_id": request_id,
        "workflow_run_id": run_id,
        "team_id": "team",
        "work_item_id": "work",
        "gate": "review",
        "status": "decided",
        "decision": "return",
        "source": "legacy",
        "findings": [{
            "finding_id": "F-1",
            "severity": "high",
            "category": "pending-write",
            "criterion_id": "save-once",
            "expected": "private brief",
            "observed": "private evidence",
            "fixture_version": "one",
            "failure_mechanism": "duplicate-write",
        }],
    }


def test_harvest_retains_scoped_occurrences_and_quarantines(tmp_path, monkeypatch):
    reround = _review("request-a2", "run-a")
    experiment = {**_review("request-e", "run-e"), "experiment_id": "campaign"}
    disputed = _review("request-d", "run-d")
    disputed["findings"][0]["disputed"] = True
    other_org = {**_review("request-x", "run-x"), "org_id": "other"}
    records = [_review("request-a", "run-a"), reround, _review("request-b", "run-b"), experiment, disputed, other_org]
    monkeypatch.setattr(review_metrics, "load_reviews", lambda data_dir, org_id: records if org_id == "default" else [])

    assert review_cases.harvest(tmp_path, "default") == {"ok": True, "new_candidates": 1, "new_occurrences": 2}
    assert review_cases.harvest(tmp_path, "default") == {"ok": True, "new_candidates": 0, "new_occurrences": 0}
    case, = review_cases.list_candidates(tmp_path, "default")
    assert case["occurrences"] == 2
    assert review_cases.list_candidates(tmp_path, "other") == []
    assert review_cases.coverage(tmp_path, "default") == {
        "high_findings": 2, "runnable": 0, "reduced": 0, "neither": 2, "unscored": 0,
    }
    raw = (tmp_path / "production/review-cases.sqlite3").read_bytes()
    assert b"private brief" not in raw and b"private evidence" not in raw

    review_cases.defer(tmp_path, "default", case["id"], reason="No suitable public fixture yet")
    assert review_cases.coverage(tmp_path, "default")["unscored"] == 1
    assert all(case["id"] != item["id"] for item in review_replay.load_dev_cases(tmp_path, "default"))

    dev = deepcopy(review_replay.load_dev_cases(tmp_path, "default")[0])
    dev["id"] = "approved-private-example"
    with pytest.raises(ValueError, match="approver"):
        review_cases.promote(tmp_path, "default", case["id"], dev, approved_by="")
    with pytest.raises(ValueError, match="only be promoted"):
        review_cases.promote(tmp_path, "default", case["id"], dev, split="holdout", approved_by="operator")
    holdout = review_replay.load_holdout_cases()[0]
    with pytest.raises(ValueError, match="split"):
        review_cases.promote(tmp_path, "default", case["id"], holdout, approved_by="operator")
    with pytest.raises(ValueError, match="Unknown candidate"):
        review_cases.promote(tmp_path, "other", case["id"], dev, approved_by="operator")
    review_cases.promote(tmp_path, "default", case["id"], dev, approved_by="operator")
    review_cases.promote(tmp_path, "default", case["id"], dev, approved_by="operator")
    assert review_cases.coverage(tmp_path, "default") == {
        "high_findings": 2, "runnable": 0, "reduced": 2, "neither": 0, "unscored": 0,
    }
    assert dev in review_replay.load_dev_cases(tmp_path, "default")
    assert dev not in review_replay.load_dev_cases(tmp_path, "other")


def test_similar_labels_cannot_share_approval_without_a_versioned_mechanism(tmp_path, monkeypatch):
    rows = [_review("req-a", "a"), _review("req-b", "b")]
    for row in rows:
        row["findings"][0].pop("fixture_version")
    monkeypatch.setattr(review_metrics, "load_reviews", lambda *_: rows)
    assert review_cases.harvest(tmp_path, "default")["new_candidates"] == 2


def test_legacy_harvest_omits_linked_review_rework(tmp_path):
    data = tmp_path / "data"
    sessions = data / "role-sessions"
    sessions.mkdir(parents=True)
    (sessions / "session.json").write_text(json.dumps({
        "rework_history": [
            {"review_request_id": "linked-review", "reason": "linked behavior"},
            {"reason": "legacy routing"},
        ],
    }), encoding="utf-8")
    legacy = closedloop_harvest.harvest_candidates(data, tmp_path / "legacy")
    assert legacy["written_count"] == 1
    assert legacy["written"][0].endswith(".yaml")
    raw, = (tmp_path / "legacy").glob("*.yaml")
    assert "linked behavior" not in raw.read_text(encoding="utf-8")
