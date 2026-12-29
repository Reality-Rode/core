from pathlib import Path

import pytest

from pipeline.review_events import append_decision, load_reviews, open_request, triage

DIGEST = "1" * 64


def session(sid, role, *, org="default", team="alpha"):
    return {
        "session_id": sid, "org_id": org, "team_id": team,
        "workflow_id": "feature-delivery", "workflow_run_id": "shared-run",
        "role_id": role, "pack_text": "assigned instructions",
    }


def request(number, **overrides):
    return {
        "request_id": f"request-{number}", "work_item_id": f"item-{number}",
        "gate": "review", "submission_id": f"submission-{number}", "submission_digest": DIGEST,
        "brief_revision": "plan-v1", "criteria": [
            {"criterion_id": "save-once", "importance": "critical", "expected": "One write"}
        ],
        **overrides,
    }


def finding(number, *, severity="low", caused_return=True, critical=False):
    return {
        "finding_id": f"finding-{number}", "severity": severity, "caused_return": caused_return,
        "category": "behavior", "observed": "Two writes" if critical else "No helper text",
        **({"criterion_id": "save-once"} if critical else {
            "optional_item": "Helper text", "expected": "Show helper text",
        }),
    }


def decision(number, value, **overrides):
    return {
        "event_id": f"decision-{number}", "request_id": f"request-{number}",
        "submission_digest": DIGEST, "decision": value, **overrides,
    }


def test_attribution_rounds_severity_and_advice(tmp_path: Path) -> None:
    author_one = session("engineer-one", "role-implementer")
    author_two = session("engineer-two", "role-implementer")
    reviewer = session("reviewer", "role-reviewer")
    first = open_request(tmp_path, author_one, reviewer, request(1))
    second = open_request(tmp_path, author_two, reviewer, request(2))
    assert first["author"]["session_id"] == "engineer-one"
    assert second["author"]["session_id"] == "engineer-two"
    assert first["author"]["instruction_digest"]
    assert first["round"] == second["round"] == 1
    assert open_request(tmp_path, author_one, reviewer, request(1)) == first
    with pytest.raises(ValueError, match="Conflicting review request ID"):
        open_request(tmp_path, author_two, reviewer, request(1))

    append_decision(tmp_path, reviewer, decision(1, "return", findings=[finding(1)]))
    high_finding = {**finding(2, critical=True), "failure_mechanism": "duplicate-write", "fixture_version": "save-v1"}
    with pytest.raises(ValueError, match="fixture_version"):
        append_decision(tmp_path, reviewer, decision(
            2, "return", findings=[{**high_finding, "fixture_version": "fixture path /v1"}],
        ))
    append_decision(tmp_path, reviewer, decision(2, "return", findings=[high_finding]))
    third = open_request(tmp_path, author_one, reviewer, request(
        3, work_item_id="item-1", parent_submission_id="submission-1",
    ))
    assert third["round"] == 2
    accept = decision(3, "accept", findings=[finding(3, caused_return=False)])
    append_decision(tmp_path, reviewer, accept)
    assert append_decision(tmp_path, reviewer, accept)["duplicate"]
    low, high, approved = load_reviews(tmp_path, "default")
    assert (low["decision"], low["findings"][0]["severity"]) == ("return", "low")
    assert (high["decision"], high["findings"][0]["severity"]) == ("return", "high")
    assert high["findings"][0]["expected"] == "One write"
    assert high["findings"][0]["failure_mechanism"] == "duplicate-write"
    assert high["findings"][0]["fixture_version"] == "save-v1"
    assert approved["decision"] == "accept"
    assert not approved["findings"][0]["caused_return"]


def test_stale_digest_wrong_actor_conflicting_receipt_and_scope(tmp_path: Path) -> None:
    author = session("author", "role-implementer")
    reviewer = session("reviewer", "role-reviewer")
    open_request(tmp_path, author, reviewer, request(1))
    with pytest.raises(ValueError, match="does not match"):
        append_decision(tmp_path, reviewer, decision(1, "return", submission_digest="2" * 64))
    for wrong in (
        session("another-reviewer", "role-reviewer"),
        session("reviewer", "role-tester"),
        session("reviewer", "role-reviewer", team="beta"),
    ):
        with pytest.raises(ValueError, match="scope"):
            append_decision(tmp_path, wrong, decision(1, "return"))
    assert load_reviews(tmp_path, "default")[0]["status"] == "open"
    append_decision(tmp_path, reviewer, decision(1, "accept"))
    with pytest.raises(ValueError, match="Conflicting review event ID"):
        append_decision(tmp_path, reviewer, decision(1, "return"))
    assert load_reviews(tmp_path, "default")[0]["decision"] == "accept"
    append_decision(tmp_path, reviewer, decision(2, "return", request_id="request-1"))
    row = load_reviews(tmp_path, "default")[0]
    assert (row["status"], row["decision"]) == ("conflict", None)
    assert triage(tmp_path, "default")["requests"] == [row]
    assert load_reviews(tmp_path, "another") == []


def test_experiment_and_synthetic_requests_are_excluded(tmp_path: Path) -> None:
    author = session("author", "role-implementer")
    reviewer = session("reviewer", "role-reviewer")
    open_request(tmp_path, {**author, "experiment_id": "trial"}, reviewer, request(1))
    open_request(tmp_path, author, reviewer, request(2, environment="drill"))
    open_request(tmp_path, author, reviewer, request(3, environment="control"))
    open_request(tmp_path, author, reviewer, request(4, environment="synthetic"))
    assert load_reviews(tmp_path, "default") == []


def test_coordinator_resolves_conflict_or_cancels_open_request(tmp_path: Path) -> None:
    from pipeline.review_events import resolve_request

    author = session("author", "role-implementer")
    reviewer = session("reviewer", "role-reviewer")
    coordinator = session("coordinator", "role-coordinator")
    open_request(tmp_path, author, reviewer, request(1))
    open_request(tmp_path, author, reviewer, request(2))
    append_decision(tmp_path, reviewer, decision(1, "accept"))
    append_decision(tmp_path, reviewer, decision(3, "return", request_id="request-1"))
    assert triage(tmp_path, "default")["requests"][0]["conflicting_receipts"] == [
        {"event_id": "decision-1", "decision": "accept"},
        {"event_id": "decision-3", "decision": "return"},
    ]
    resolution = {
        "request_id": "request-1", "event_id": "resolved-1",
        "selected_event_id": "decision-3", "reason": "Confirmed with reviewer",
    }
    with pytest.raises(ValueError, match="coordinator"):
        resolve_request(tmp_path, reviewer, resolution)
    assert resolve_request(tmp_path, coordinator, resolution)["status"] == "resolved"
    assert resolve_request(tmp_path, coordinator, resolution)["duplicate"]
    cancellation = {"request_id": "request-2", "event_id": "canceled-2", "reason": "Work withdrawn"}
    assert resolve_request(tmp_path, coordinator, cancellation)["status"] == "canceled"
    with pytest.raises(ValueError, match="disposition"):
        append_decision(tmp_path, reviewer, decision(2, "accept"))
    resolved, canceled = load_reviews(tmp_path, "default")
    assert (resolved["status"], resolved["decision"]) == ("decided", "return")
    assert (canceled["status"], canceled["decision"]) == ("canceled", None)


def test_self_review_and_triage_isolation(tmp_path: Path) -> None:
    import json

    reviewer = session("reviewer", "role-reviewer")
    with pytest.raises(ValueError, match="separate"):
        open_request(tmp_path, reviewer, reviewer, request(1))
    for org, team, number in (("default", "alpha", 1), ("default", "beta", 2), ("other", "alpha", 3)):
        author = session(f"author-{number}", "role-implementer", org=org, team=team)
        assigned = session(f"reviewer-{number}", "role-reviewer", org=org, team=team)
        open_request(tmp_path, author, assigned, request(number))
        assigned["rework_history"] = [{"from_role": "role-reviewer", "reason": "private evidence"}]
        sessions = tmp_path / "role-sessions"
        sessions.mkdir(exist_ok=True)
        (sessions / f"legacy-{number}.json").write_text(json.dumps(assigned), encoding="utf-8")
    selected = triage(tmp_path, "default", team_id="alpha")
    assert [row["request_id"] for row in selected["requests"]] == ["request-1"]
    assert [row["session_id"] for row in selected["legacy_unlinked"]] == ["reviewer-1"]
    assert "private evidence" not in json.dumps(selected)
