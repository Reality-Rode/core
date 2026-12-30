"""Assignment and retry checks use only temporary organization stores."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from pipeline import export_ui, review_events, review_metrics, session_hook, workflow_engine
from pipeline.injector import _parse_frontmatter
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import STORE_FILENAME, provider_binding
from pipeline.workflow_spec import parse_workflow_spec
from pipeline.workflow_store import WorkflowStore, write_event
from test_org_runtime import org_repo
from test_review_capture import _managed_review
from test_review_events import decision, request, session
from test_workflow_engine import rejection
from test_workflow_review_events import assign, reach_test, send_return, start, submit


def submission(number, **changes):
    payload = request(number, **changes)
    del payload["request_id"], payload["gate"]
    return payload


@pytest.fixture
def delivery(org_repo, capsys):
    org = resolve_org(org_repo, "studio")

    def cli(command, *args, code=0):
        result = session_hook.main([command, "--org", org.org_id, *args])
        reply = json.loads(capsys.readouterr().out)
        assert result == code, reply
        return reply

    for name, role in (("author", "implementer"), ("reader", "reviewer"), ("lead", "coordinator")):
        cli("admit", "--session", name, "--task", "Save", "--workflow-run-id", "save")
        cli("switch", "--session", name, "--role", "role-" + role)

    def handoff(payload, *options, code=0):
        return cli("handoff", "--session", "author", "--text", "Check save",
                   "--reviewer-session", "reader", "--submission-json", json.dumps(payload), *options, code=code)

    return org, cli, handoff


def test_handoff_retries_corrections_and_dashboard(delivery, tmp_path):
    org, cli, handoff = delivery
    data = org.data_dir
    first = submission(1)
    opened = handoff(first)
    receipt = opened["review_request"]
    assert opened["handoff"] == "Check save"
    assert receipt["gate"] == "review" and receipt["status"] == "open" and receipt["round"] == 1
    assert handoff(first) == opened
    assert cli("show", "--session", "author")["role_id"] == "role-implementer"
    assert cli("show", "--session", "reader")["role_id"] == "role-reviewer"
    assert [r["request_id"] for r in cli("review-triage")["requests"]] == [receipt["request_id"]]
    turn = ["--session", "reader", "--actions", "read_file", "--outcome", "passed"]
    cli("record", *turn)
    assert handoff(first) == opened
    correction = submission(2, parent_submission_id="submission-1", work_item_id="item-1", submission_digest="2" * 64)
    handoff(correction, code=1)

    def decide(row, event, verdict, code=0, **changes):
        payload = decision(event, verdict, request_id=row["request_id"], submission_digest=row["submission_digest"])
        return cli("record", *turn, "--review-decision-json", json.dumps({**payload, **changes}), code=code)

    decide(receipt, 1, "return")
    assert decide(receipt, 1, "return")["review_receipt"]["duplicate"]
    assert handoff(first)["handoff"] is None
    handoff({**correction, "parent_submission_id": "wrong"}, code=1)
    fixed = handoff(correction)["review_request"]
    assert fixed["round"] == 2 and fixed["request_id"] != receipt["request_id"]
    decide(fixed, 2, "accept", code=1, submission_digest=first["submission_digest"])
    decide(fixed, 2, "accept")
    withdrawn = handoff(submission(3))["review_request"]
    cli("review-resolve", "--session", "lead", "--resolution-json", json.dumps({
        "request_id": withdrawn["request_id"], "event_id": "withdraw", "reason": "Withdrawn",
    }))
    assert handoff(submission(3))["review_request"]["status"] == "canceled"
    assert handoff(submission(3))["handoff"] is None
    conflict = handoff(submission(4))["review_request"]
    decide(conflict, 4, "accept")
    decide(conflict, 5, "return", code=1)
    lost = handoff(submission(5))["review_request"]
    # Worker disappears before recording any decision. The request survives.
    session_hook._session_path(data, "reader").unlink()
    rows = review_metrics.load_reviews(data, org.org_id)
    assert [(r["request_id"], r["status"]) for r in rows] == [
        (receipt["request_id"], "decided"), (fixed["request_id"], "decided"),
        (withdrawn["request_id"], "canceled"), (conflict["request_id"], "conflict"),
        (lost["request_id"], "open"),
    ]
    assert rows[1]["parent_submission_id"] == first["submission_id"]
    out = tmp_path / "dashboard"
    export_ui.export_ui(out, org=org, skip_usage=True)
    for name in ("metrics.json", "history.jsonl"):
        gate = json.loads((out / name).read_text(encoding="utf-8"))["reviews"]["all"]["review"]
        assert gate["coverage"] == {"count": 2, "n": 4, "value": 0.5}
        assert gate["first"] == {"count": 1, "n": 1, "value": 1}
        assert gate["requests"] == dict(open=1, canceled=1, conflict=1, missing=0, invalid=0)


def test_handoff_fails_closed_and_reuses_matching_manual_registration(delivery):
    org, cli, handoff = delivery
    payload = submission(1)
    for bad in ({"gate": "test"}, {"request_id": "forced"}, {"submission_digest": "bad"},
                {"parent_submission_id": "orphan"}):
        assert "handoff" not in handoff({**payload, **bad}, code=1)
    handoff(payload, "--dry-run", code=1)
    cli("handoff", "--session", "author", "--text", "Check", "--reviewer-session", "reader", code=1)
    cli("handoff", "--session", "author", "--text", "Check", "--submission-json", "{}", code=1)
    assert review_metrics.load_reviews(org.data_dir, org.org_id) == []
    manual = cli("review-request", "--session", "author", "--reviewer-session", "reader",
                 "--request-json", json.dumps(request(1)))
    auto = handoff(payload)["review_request"]
    assert {k: auto[k] for k in manual} == manual
    handoff({**payload, "submission_digest": "3" * 64}, code=1)
    handoff({**payload, "brief_revision": "plan-v2"}, code=1)
    assert len(review_metrics.load_reviews(org.data_dir, org.org_id)) == 1
    # A managed run now owns the identifier even though the session files survive.
    start(WorkflowStore(org.data_dir / STORE_FILENAME), "save", org=org.org_id)
    assert "Managed" in handoff(submission(2), code=1)["error"]
    cli("review-request", "--session", "author", "--reviewer-session", "reader",
        "--request-json", json.dumps(request(2)), code=1)
    assert len(review_events.load_reviews(org.data_dir, org.org_id)) == 1


@pytest.mark.parametrize("role, gate", [("tester", "test"), ("reviewer", "review"),
                                       ("security-reviewer", "security-review")])
def test_concurrent_registration_per_gate(tmp_path, role, gate):
    owner = session("owner", "role-implementer")
    reader = session("reader", "role-" + role)

    def register(_):
        return review_events.open_request(tmp_path, owner, reader, submission(1), automatic=True)

    with ThreadPoolExecutor(max_workers=4) as executor:
        receipts = list(executor.map(register, range(8)))
    assert receipts == [receipts[0]] * 8
    assert receipts[0]["gate"] == gate
    assert len(review_events.load_reviews(tmp_path, "default")) == 1
    for change in ({"team_id": "foreign"}, {"workflow_run_id": "other"}, {"cancelled": True},
                   {"session_id": "owner"}, {"role_id": "role-coordinator"}, {"session_id": "replacement"}):
        with pytest.raises(ValueError):
            review_events.open_request(tmp_path, owner, {**reader, **change}, submission(1), automatic=True)


def test_managed_restart_and_exact_historical_mirror(tmp_path):
    path = tmp_path / STORE_FILENAME
    store = WorkflowStore(path)
    review = _managed_review(store, "shared-run")
    owner = session("owner", "role-implementer", team="pilot")
    reader = session("reader", "role-reviewer", team="pilot")
    digest = review["input_artifact_digests"][0].removeprefix("sha256:")
    review_events.open_request(tmp_path, owner, reader, request(
        1, work_item_id="shared-run", submission_id="report", submission_digest=digest,
    ))
    review_events.append_decision(tmp_path, reader, decision(1, "accept", submission_digest=digest))
    # Same bytes and submission ID on another legacy work item remain independent.
    review_events.open_request(tmp_path, owner, reader, request(
        3, work_item_id="independent-item", submission_id="report", submission_digest=digest,
    ))
    review_events.append_decision(tmp_path, reader, decision(
        3, "return", submission_digest=digest,
        findings=[{"finding_id": "independent-finding", "criterion_id": "save-once",
                   "severity": "medium", "caused_return": True, "category": "behavior",
                   "expected": "One write", "observed": "Independent fixture finding"}],
    ))
    review_events.open_request(tmp_path, owner, reader, request(2, submission_id="report", submission_digest="a" * 64))

    def rows():
        return [r for r in review_metrics.load_reviews(tmp_path, "default") if r["gate"] == "review"]

    all_rows = rows()
    distinct = next(r for r in all_rows if r["request_id"] == "request-2")
    first = next(r for r in all_rows if r["source"] == "managed" and r["work_item_id"] == "shared-run")
    assert distinct["request_id"] == "request-2"
    independent = next(r for r in all_rows if r["request_id"] == "request-3")
    assert independent["work_item_id"] == "independent-item"
    assert independent["decision"] == "return"
    assert first["status"] == "open" and first["decision"] is None
    store = WorkflowStore(path)
    packet = {**rejection(review, "send-back", "art-report"), "failed_check": "trusted-review"}
    receipt = send_return(store, review, "report", packet)
    assert send_return(WorkflowStore(path), review, "report", packet) == receipt
    submit(store, assign(store, "shared-run"), "repair", supersedes="report", repairs=packet["finding_ids"])
    corrected = assign(store, "shared-run")
    submit(store, corrected, "approved")
    after_retry = rows()
    returned = next(r for r in after_retry if r["source"] == "managed" and r["decision"] == "return")
    accepted = next(r for r in after_retry if r["source"] == "managed" and r["round"] == 2)
    assert returned["request_id"] == first["request_id"] and returned["decision"] == "return"
    assert accepted["parent_request_id"] == first["request_id"] and accepted["round"] == 2
    assert accepted["revision"] == corrected["revision"] and accepted["decision"] == "accept"
    assert review_metrics.summarize_reviews(rows())["all"]["review"]["coverage"]["n"] == 4


@pytest.mark.parametrize("lose_canceled_dispatch", [False, True])
def test_managed_missing_registration_conflict_and_cancellation(tmp_path, lose_canceled_dispatch):
    store = WorkflowStore(tmp_path / STORE_FILENAME)
    missing = _managed_review(store, "missing")
    submit(store, missing, "pass")
    conflict = _managed_review(store, "conflict")
    submit(store, conflict, "clean")
    canceled = _managed_review(store, "withdrawn")
    workflow_engine.cancel_run(store, run_id="withdrawn", expected_version=canceled["run_version"], reason="fixture")
    # Corrupt only this disposable store to model lost and contradictory receipts.
    assignment = next(e for e in store.list_events("missing") if e["type"] == "assigned"
                      and e["data"]["assignment_id"] == missing["assignment_id"])
    withdrawn = next(e for e in store.list_events("withdrawn") if e["type"] == "assigned"
                     and e["data"]["assignment_id"] == canceled["assignment_id"])
    accepted = next(e for e in store.list_events("conflict") if e["type"] == "step_accepted"
                    and e["actor_assignment_id"] == conflict["assignment_id"])
    with store.transaction() as db:
        db.execute("DELETE FROM events WHERE event_id = ?", (assignment["event_id"],))
        if lose_canceled_dispatch:
            assert db.execute("DELETE FROM events WHERE event_id = ?", (withdrawn["event_id"],)).rowcount == 1
        write_event(db, {**accepted, "event_id": "contradiction", "type": "rejected",
                         "data": {"submission_id": "report", "target_step_id": "test", "finding_ids": ["f"]}},
                    "fixture", {})
    rows = [r for r in review_metrics.load_reviews(tmp_path, "default") if r["gate"] == "review"]
    assert [(r["status"], r["decision"]) for r in rows] == [("conflict", None), ("missing", None), ("canceled", None)]
    assert rows[1]["requested_at"] is None
    summary = review_metrics.summarize_reviews(rows)
    assert summary["all"]["review"]["coverage"] == {"count": 0, "n": 2, "value": 0}
    assert summary["last_30_days"]["review"]["requests"]["missing"] == 0


@pytest.mark.parametrize("lost, verdict", [(0, "accept"), (1, "return"), (1, "accept")])
def test_missing_dispatch_is_specific_to_its_worker(tmp_path, lost, verdict):
    store = WorkflowStore(tmp_path / STORE_FILENAME)
    path = Path(__file__).resolve().parents[3] / "knowledge/workflows/feature-delivery-v2.md"
    raw = _parse_frontmatter(path.read_text(encoding="utf-8"))
    step = next(s for s in raw["steps"] if s["step_id"] == "review")
    step["workers"] = [{"id": name, "assigned_paths": []} for name in ("left", "right")]
    workflow_engine.create_run(
        store, organization_id="default", repository_id="fixture", root_session_id="pair",
        spec=parse_workflow_spec(raw, organization_id="default"), baseline_digest="sha256:" + "a" * 64,
    )
    reach_test(store, "pair")
    submit(store, assign(store, "pair"), "report")
    workers = [
        workflow_engine.create_assignment(
            store, run_id="pair", expected_version=store.get_run("pair")["version"],
            step_id="review", agent_id=name, input_artifact_ids=["art-report"],
            provider=provider_binding("default", "codex-local", "fixture"),
        )
        for name in ("left", "right")
    ]
    if verdict == "accept":
        submit(store, workers[0], "partial")
        submit(store, workers[1], "joined")
    else:
        packet = {**rejection(workers[0], "send-back", "art-report"), "failed_check": "trusted-review"}
        send_return(store, workers[0], "report", packet)
    event = next(e for e in store.list_events("pair") if e["type"] == "assigned"
                 and e["data"]["assignment_id"] == workers[lost]["assignment_id"])
    with store.transaction() as db:
        assert db.execute("DELETE FROM events WHERE event_id = ?", (event["event_id"],)).rowcount == 1
    row, = [r for r in review_metrics.load_reviews(tmp_path, "default") if r["gate"] == "review"]
    assert row["request_id"] == "managed:" + workers[0]["assignment_id"]
    assert row["missing_dispatch"] is True
    if verdict == "accept" and lost == 1:
        assert (row["status"], row["decision"]) == ("missing", None)
    else:
        assert (row["status"], row["decision"]) == ("decided", verdict)
