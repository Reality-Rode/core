"""Reconcile synthetic assignments with the two private readers and dashboard."""
import hashlib
import json
from pathlib import Path

import pytest

from pipeline import export_ui, review_events, review_metrics, session_hook, workflow_engine
from pipeline.injector import _parse_frontmatter
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import STORE_FILENAME, provider_binding
from pipeline.workflow_spec import parse_workflow_spec
from pipeline.workflow_store import WorkflowStore
from test_org_runtime import org_repo
from test_review_events import decision, finding, request, session
from test_workflow_engine import rejection
from test_workflow_review_events import assign, reach_test, send_return, start, submit


def _managed_review(store, run_id, *, org="default", mock=False):
    start(store, run_id, org=org)
    reach_test(store, run_id)
    submit(store, assign(store, run_id), "report")
    return assign(store, run_id, mock=mock)


@pytest.mark.parametrize("verdict", ["accept", "return"])
def test_lost_managed_decision_is_neither_pending_nor_canceled(tmp_path, verdict):
    store = WorkflowStore(tmp_path / STORE_FILENAME)
    review = _managed_review(store, "loss")
    if verdict == "accept":
        receipt = submit(store, review, "approved")
    else:
        packet = {**rejection(review, "send-back", "art-report"), "failed_check": "trusted-review"}
        receipt = send_return(store, review, "report", packet)
    rows = review_metrics.load_reviews(tmp_path, "default")
    assert [r["decision"] for r in rows if r["gate"] == "review"] == [verdict]
    # Simulate incomplete history only in this disposable store.
    with store.transaction() as db:
        assert db.execute("DELETE FROM events WHERE event_id = ?", (receipt["event_id"],)).rowcount == 1
    rows = review_metrics.load_reviews(tmp_path, "default")
    lost, = [row for row in rows if row["gate"] == "review"]
    assert lost["request_id"] == "managed:" + review["assignment_id"]
    assert (lost["status"], lost["decision"], lost["findings"]) == ("missing", None, [])
    gate = review_metrics.summarize_reviews(rows)["all"]["review"]
    assert gate["requests"]["missing"] == 1
    assert gate["coverage"] == {"count": 0, "n": 1, "value": 0}
    assert gate["first"] == {"count": 0, "n": 0, "value": None}


@pytest.mark.parametrize("left_provider,right_provider,partial,verdict,lost,status", [
    ("codex-local", "codex-local", "lost", None, False, "open"),
    ("codex-local", "mock", None, "return", False, "canceled"),
    ("codex-local", "mock", "lost", "return", False, "canceled"),
    ("codex-local", "codex-local", "lost", "accept", True, "missing"),
    ("codex-local", "mock", "saved", "accept", True, "open"),
    ("codex-local", "mock", "saved", "return", True, "canceled"),
    ("mock", "codex-local", "saved", "accept", True, "missing"),
    ("mock", "codex-local", "saved", "return", True, "missing"),
])
def test_partial_work_and_excluded_workers_are_not_lost_decisions(
    tmp_path, left_provider, right_provider, partial, verdict, lost, status,
):
    store = WorkflowStore(tmp_path / STORE_FILENAME)
    path = Path(__file__).resolve().parents[3] / "knowledge/workflows/feature-delivery-v2.md"
    raw = _parse_frontmatter(path.read_text(encoding="utf-8"))
    step = next(step for step in raw["steps"] if step["step_id"] == "review")
    step["workers"] = [{"id": name, "assigned_paths": []} for name in ("left", "right")]
    workflow_engine.create_run(
        store, organization_id="default", repository_id="fixture", root_session_id="pair",
        spec=parse_workflow_spec(raw, organization_id="default"), baseline_digest="sha256:" + "a" * 64,
    )
    reach_test(store, "pair")
    submit(store, assign(store, "pair"), "report")

    def worker(name, provider):
        return workflow_engine.create_assignment(
            store, run_id="pair", expected_version=store.get_run("pair")["version"],
            step_id="review", agent_id=name, input_artifact_ids=["art-report"],
            provider=provider_binding("default", provider, "fixture"),
        )

    def lose_event(receipt):
        with store.transaction() as db:
            assert db.execute("DELETE FROM events WHERE event_id = ?", (receipt["event_id"],)).rowcount == 1

    left = worker("left", left_provider)
    right = worker("right", right_provider)
    if partial:
        contribution = submit(store, left, "partial")
        if partial == "lost":
            lose_event(contribution)
    if verdict == "return":
        packet = {**rejection(right, "send-back", "art-report"), "failed_check": "trusted-review"}
        receipt = send_return(store, right, "report", packet)
    elif verdict == "accept":
        receipt = submit(store, right, "joined")
    if lost:
        lose_event(receipt)
    rows = review_metrics.load_reviews(tmp_path, "default")
    review, = [r for r in rows if r["gate"] == "review"]
    assert review["status"] == status
    assert review["decision"] is None


def test_assignment_to_dashboard_in_selected_organization(org_repo, capsys):
    org = resolve_org(org_repo, "studio")
    data = org.data_dir

    def cli(command, *args, code=0):
        result = session_hook.main([command, "--org", org.org_id, *args])
        reply = json.loads(capsys.readouterr().out)
        assert result == code, reply.get("error")
        return reply

    for name, role in (("author", "implementer"), ("reader", "reviewer"), ("lead", "coordinator")):
        cli("admit", "--session", name, "--task", "Check save", "--workflow-run-id", "save")
        cli("switch", "--session", name, "--role", "role-" + role)

    def register(payload):
        return cli("review-request", "--session", "author", "--reviewer-session", "reader",
                   "--request-json", json.dumps(payload))

    turn = ["--session", "reader", "--actions", "read_file", "--outcome", "passed"]

    def record(payload, code=0):
        return cli("record", *turn, "--review-decision-json", json.dumps(payload), code=code)

    # A passing turn is neither registration nor a verdict.
    assert cli("record", *turn)["passed"]
    assert review_metrics.load_reviews(data, org.org_id) == []
    empty = review_metrics.summarize_reviews([])["all"]["review"]
    assert empty["coverage"] == {"count": 0, "n": 0, "value": None}

    first = hashlib.sha256(b"first patch").hexdigest()
    fixed = hashlib.sha256(b"fixed patch").hexdigest()
    assignment = request(1, submission_digest=first)
    opened = register(assignment)
    assert register(assignment) == opened
    assert opened["request_id"] == "request-1" and opened["round"] == 1
    assert cli("record", *turn)["passed"]
    assert [row["request_id"] for row in cli("review-triage")["requests"]] == ["request-1"]
    returned = decision(1, "return", submission_digest=first, findings=[finding(1, severity="high")])
    assert record(returned)["review_receipt"]["status"] == "decided"
    assert record(returned)["review_receipt"]["duplicate"]
    correction = request(2, work_item_id="item-1", parent_submission_id="submission-1",
                         submission_digest=fixed)
    assert register(correction)["round"] == 2
    assert "does not match" in record(decision(2, "accept", submission_digest=first), code=1)["error"]
    record(decision(2, "accept", submission_digest=fixed))

    for number in range(3, 7):
        register(request(number))
    record(decision(3, "accept"))
    cli("review-resolve", "--session", "lead", "--resolution-json", json.dumps({
        "request_id": "request-4", "event_id": "withdraw", "reason": "Withdrawn",
    }))
    record(decision(5, "accept"))
    conflict = record(decision(5, "return", event_id="contradiction"), code=1)
    assert conflict["review_receipt"]["status"] == "conflict"
    register(request(7, environment="drill"))
    record(decision(7, "accept"))

    # Foreign requests can have identical IDs. No cross-org or cross-checkout fallback.
    author = session("a", "role-implementer")
    reader = session("b", "role-reviewer")
    review_events.open_request(data, author, reader, request(1))
    review_events.open_request(org_repo / "data", author, reader, request(8))
    store = WorkflowStore(data / STORE_FILENAME)
    submit(store, _managed_review(store, "practice", org=org.org_id, mock=True), "practice-pass")
    submit(store, _managed_review(store, "foreign"), "foreign-pass")
    review = _managed_review(store, "eligible", org=org.org_id)
    packet = {**rejection(review, "unrated", "art-report"), "failed_check": "trusted-review"}
    send_return(store, review, "report", packet)
    send_return(store, review, "report", packet)
    submit(store, assign(store, "eligible"), "repair", supersedes="report", repairs=packet["finding_ids"])
    corrected = assign(store, "eligible")
    submit(store, corrected, "approved")

    rows = review_metrics.load_reviews(data, org.org_id)
    code = [row for row in rows if row["gate"] == "review"]
    expected = {
        ("legacy", "request-1"): (1, "decided", "return"),
        ("legacy", "request-2"): (2, "decided", "accept"),
        ("legacy", "request-3"): (1, "decided", "accept"),
        ("legacy", "request-4"): (1, "canceled", None),
        ("legacy", "request-5"): (1, "conflict", None),
        ("legacy", "request-6"): (1, "open", None),
        ("managed", "managed:" + review["assignment_id"]): (1, "decided", "return"),
        ("managed", "managed:" + corrected["assignment_id"]): (2, "decided", "accept"),
    }
    assert len(code) == len(expected)
    assert {(r["source"], r["request_id"]): (r["round"], r["status"], r["decision"])
            for r in code} == expected
    assert [r["predecessor_submission_ids"] for r in code if r["source"] == "managed"] == [
        ["report"], ["repair"],
    ]
    summary = review_metrics.summarize_reviews(rows)
    gate = summary["all"]["review"]
    assert summary["last_30_days"]["review"] == gate
    assert gate["coverage"] == {"count": 5, "n": 7, "value": 5 / 7}
    assert gate["first"] == {"count": 2, "n": 3, "value": 2 / 3}
    assert gate["high"] == {"count": 1, "n": 3, "value": 1 / 3}
    assert gate["all_rounds"] == {"count": 2, "n": 5, "value": 2 / 5}
    assert gate["requests"] == dict(open=1, canceled=1, conflict=1, invalid=0, missing=0)
    assert gate["findings"] == dict(high=1, medium=0, low=0, unknown=1)
    assert gate["unclassified_returns"] == 1 and gate["repeat_items"] == 0
    assert summary["all"]["test"]["coverage"]["n"] > 0
    assert summary["all"]["security-review"]["first"]["value"] is None

    out = org_repo / "dashboard-output"
    export_ui.export_ui(out, org=org, skip_usage=True)
    for filename in ("metrics.json", "history.jsonl"):
        exported = json.loads((out / filename).read_text(encoding="utf-8"))["reviews"]
        assert exported == {**summary, "unlinked": 0}
        for private in ("request-1", first, "No helper text", "fixture mismatch", review["assignment_id"]):
            assert private not in json.dumps(exported)
