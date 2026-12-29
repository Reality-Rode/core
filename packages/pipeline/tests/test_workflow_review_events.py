from pathlib import Path

import pytest

from pipeline import workflow_engine as engine
from pipeline.injector import _parse_frontmatter
from pipeline.role_injection_export import managed_workflow_trace
from pipeline.workflow_controller import STORE_FILENAME, provider_binding
from pipeline.workflow_review_events import load_managed_reviews
from pipeline.workflow_spec import WorkflowContractError, parse_workflow_spec
from pipeline.workflow_store import WorkflowStore, write_run
from test_workflow_engine import rejection, result

ORG = "default"


def start(store, run_id, *, org=ORG, **budgets):
    path = Path(__file__).resolve().parents[3] / "knowledge" / "workflows" / "feature-delivery-v2.md"
    spec = parse_workflow_spec(_parse_frontmatter(path.read_text(encoding="utf-8")), organization_id=org)
    spec["budgets"].update(budgets)
    engine.create_run(
        store, organization_id=org, repository_id="fixture", root_session_id=run_id,
        spec=spec, baseline_digest="sha256:" + "a" * 64, team_id="pilot",
    )
    return run_id


def assign(store, run_id, *, mock=False):
    run = store.get_run(run_id)
    step_id = run["active_step_id"]
    steps = [step["step_id"] for step in run["spec"]["steps"]]
    index = steps.index(step_id)
    predecessors = run["accepted"].get(steps[index - 1], {}).values() if index else []
    return engine.create_assignment(
        store, run_id=run_id, expected_version=run["version"], step_id=step_id, agent_id=step_id,
        provider=provider_binding(run["organization_id"], "mock" if mock else "codex-local", "fixture"),
        input_artifact_ids=[artifact["artifact_id"] for pred in predecessors for artifact in pred["artifacts"]],
    )


def submit(store, assignment, label, *, observations=None, repairs=(), **kwargs):
    payload = result(assignment, label, **kwargs)
    payload["result_id"] = f"{assignment['run_id']}:{label}"
    payload["submission_id"] = label
    if repairs:
        payload["finding_dispositions"] = {finding_id: "fixed" for finding_id in repairs}
    if assignment["step_id"] in {"test", "review", "security-review"}:
        payload["gate_verdict"] = {
            "kind": assignment["output_contract"], "verdict": "pass", "revision": assignment["revision"],
            "input_artifact_digests": assignment["input_artifact_digests"],
        }
    if observations is not None:
        payload["review_observations"] = observations
    return engine.submit_result(store, assignment_id=assignment["assignment_id"], result=payload)


def reach_test(store, run_id, *, mock=False):
    for step in ("plan", "coordinate", "implement"):
        assignment = assign(store, run_id, mock=mock)
        assert assignment["step_id"] == step
        submit(store, assignment, step)


def finding(finding_id, severity, *, caused_return):
    return {
        "finding_id": finding_id, "criterion_id": "save-repeat" if caused_return else None,
        "severity": severity, "caused_return": caused_return, "category": "fixture",
        "expected": "expected bytes", "observed": "actual bytes",
    }


def send_return(store, assignment, target, packet):
    return engine.reject_submission(
        store, reviewer_assignment_id=assignment["assignment_id"], submission_id=target, rejection=packet,
    )


def test_managed_projection_counts_exact_predecessor_once_and_keeps_advisories_private(tmp_path):
    path = tmp_path / STORE_FILENAME
    store = WorkflowStore(path)
    run_id = start(store, "project")
    reach_test(store, run_id)
    test = assign(store, run_id)
    advisory = finding("text-suggestion", "low", caused_return=False)
    submit(store, test, "test-report", observations=[advisory])
    review = assign(store, run_id)
    packet = {
        **rejection(review, "review-return", "art-test-report"), "failed_check": "trusted-review",
        "finding_ids": ["required-check", "helper-text"],
        "finding_ratings": [
            finding("required-check", "critical", caused_return=True),
            finding("helper-text", "low", caused_return=True),
        ],
    }
    with pytest.raises(WorkflowContractError, match="REFUSE_NOT_PREDECESSOR"):
        send_return(store, review, "implement", packet)
    with pytest.raises(WorkflowContractError, match="ratings must match"):
        send_return(store, review, "test-report", {**packet, "finding_ratings": packet["finding_ratings"][:1]})
    before = load_managed_reviews(tmp_path, ORG)
    assert [(row["gate"], row["decision"]) for row in before] == [("test", "accept"), ("review", None)]
    assert before[0]["findings"] == [advisory]
    receipt = send_return(store, review, "test-report", packet)
    assert "private_data" not in receipt
    assert send_return(WorkflowStore(path), review, "test-report", packet) == receipt
    before_read = path.read_bytes()
    rows = load_managed_reviews(tmp_path, ORG)
    assert path.read_bytes() == before_read
    _, returned = rows
    assert returned["team_id"] == "pilot"
    assert returned["decision"] == "return" and returned["status"] == "decided"
    assert returned["predecessor_submission_ids"] == ["test-report"]
    assert returned["returned_submission_id"] == "test-report" and returned["repair_step_id"] == "test"
    assert [(entry["finding_id"], entry["severity"]) for entry in returned["findings"]] == [
        ("required-check", "high"), ("helper-text", "low"),
    ]
    assert returned["findings"][0]["source_severity"] == "critical"
    for entry in returned["findings"]:
        assert all(entry[key] == packet[key] for key in ("category", "expected", "observed"))
    assert load_managed_reviews(tmp_path, "another-org") == []
    run = store.get_run(run_id)
    state = managed_workflow_trace(run, {
        record["assignment_id"]: store.get_assignment(record["assignment_id"])
        for record in (test, review)
    } | {
        entry["assignment_id"]: store.get_assignment(entry["assignment_id"])
        for entry in run["submissions"].values()
    }, store.list_events(run_id))
    assert sum(attempt["status"] == "rejected" for attempt in state["attempts"]) == 2
    assert "text-suggestion" not in str(state)
    correction = assign(store, run_id)
    assert all("finding_ratings" not in str(entry) for entry in correction["rejection_findings"])
    submit(store, correction, "corrected-report", supersedes="test-report", repairs=packet["finding_ids"])
    submit(store, assign(store, run_id), "review-approved")
    rows = load_managed_reviews(tmp_path, ORG)
    assert [(row["round"], row["decision"]) for row in rows if row["gate"] == "review"] == [
        (1, "return"), (2, "accept"),
    ]


def test_legacy_packet_with_paused_retry_is_one_return_and_refusal_is_no_decision(tmp_path):
    store = WorkflowStore(tmp_path / STORE_FILENAME)
    bounded = start(store, "bounded", max_corrective_retries_per_edge=0)
    reach_test(store, bounded)
    test = assign(store, bounded)
    packet = {
        **rejection(test, "bounded-return", "art-implement"), "failed_check": "trusted-test",
    }
    assert send_return(store, test, "implement", packet)["refusal"] == "REFUSE_BUDGET"

    refused = start(store, "refused")
    reach_test(store, refused)
    # Force the engine's no-predecessor path using a fixture state the broker would refuse to dispatch.
    state = store.get_run(refused)
    state["accepted"].pop("implement")
    with store.transaction() as db:
        write_run(db, state)
    test = assign(store, refused)
    packet = {**rejection(test, "refused-return", "missing"), "failed_check": "trusted-test"}
    assert send_return(store, test, "missing", packet)["refusal"] == "REFUSE_NO_PREDECESSOR"
    returned, invalid = load_managed_reviews(tmp_path, ORG)
    assert returned["retry_refusal"] == "REFUSE_BUDGET"
    assert returned["decision"] == "return" and returned["findings"][0]["severity"] == "unknown"
    assert invalid["status"] == "invalid" and invalid["decision"] is None


def test_transport_reassignments_do_not_create_rounds_and_mock_inputs_are_excluded(tmp_path):
    store = WorkflowStore(tmp_path / STORE_FILENAME)
    run_id = start(store, "retry")
    reach_test(store, run_id)
    test = assign(store, run_id)
    request, = load_managed_reviews(tmp_path, ORG)
    effect_id = next(effect["effect_id"] for effect in store.list_outbox(run_id)
                     if effect["payload"]["assignment_id"] == test["assignment_id"])
    engine.claim_outbox(store, effect_id=effect_id, expected_version=store.get_run(run_id)["version"])
    engine.reconcile_outbox(store, effect_id=effect_id, outcome="not_delivered")
    assert load_managed_reviews(tmp_path, ORG) == [request]

    mock_run = start(store, "mock")
    reach_test(store, mock_run, mock=True)
    submit(store, assign(store, mock_run), "mock-test")
    assert load_managed_reviews(tmp_path, ORG) == [request]

    other_run = start(store, "other", org="other-org")
    reach_test(store, other_run)
    assign(store, other_run)
    assert load_managed_reviews(tmp_path, ORG) == [request]
    other_request, = load_managed_reviews(tmp_path, "other-org")
    assert other_request["workflow_run_id"] == "other"

    engine.cancel_run(store, run_id=run_id, expected_version=store.get_run(run_id)["version"], reason="fixture")
    assert load_managed_reviews(tmp_path, ORG) == [{**request, "status": "canceled"}]
