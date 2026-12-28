from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from pipeline import export_ui
from pipeline.dashboard_export import load_managed_workflow_traces
from pipeline.workflow_controller import STORE_FILENAME
from pipeline.workflow_engine import create_assignment, create_run, revoke_run, submit_result
from pipeline.workflow_engine import create_message_assignment, send_message
from pipeline.role_injection_export import managed_workflow_trace
from pipeline.workflow_store import WorkflowStore
from test_workflow_engine import ORG, RUN, assign, complete_hook, fixture, reject, result, submit


def _store(data_dir: Path, *, org_id: str = ORG, run_id: str = RUN, spec: dict | None = None) -> WorkflowStore:
    store = WorkflowStore(data_dir / STORE_FILENAME)
    spec = {**(spec or fixture("workflow")), "organization_id": org_id}
    create_run(
        store, organization_id=org_id, repository_id="fixture-repo", root_session_id=run_id,
        spec=spec, baseline_digest="sha256:" + "0" * 64,
    )
    return store


def _trace(data_dir: Path, *, org_id: str = ORG) -> dict:
    runs, _ = load_managed_workflow_traces([data_dir], org_id=org_id)
    (run,) = runs
    return run


def test_trace_preserves_attempt_order_and_exact_predecessors_after_rejection(tmp_path):
    store = _store(tmp_path)
    implement = assign(store, "implement")
    first = result(implement, "i1")
    first["usage"] = {"status": "available", "input_tokens": 0, "output_tokens": 0}
    submit_result(store, assignment_id=implement["assignment_id"], result=first)
    test = assign(store, "test", artifacts=["art-i1"])
    submit(store, test, "t1")
    review = assign(store, "review", artifacts=["art-t1"])
    reject(store, review, "t1", "reject-1")

    before = _trace(tmp_path)
    assert before["active_step_id"] == "test"
    assert before["pending_checks"] == ["unit"]
    assert [step["status"] for step in before["steps"]] == ["done", "current", "pending"]
    assert [row["status"] for row in before["attempts"]] == ["accepted", "rejected", "rejected"]

    reopened = WorkflowStore(store.path)
    assert _trace(tmp_path) == before
    retry = assign(reopened, "test", artifacts=["art-i1"])
    submit(reopened, retry, "t2", supersedes="t1", finding="F-1")
    review_retry = assign(reopened, "review", artifacts=["art-t2"])
    submit(reopened, review_retry, "r2")
    complete_hook(reopened)

    after = _trace(tmp_path)
    rows = after["attempts"]
    assert [(row["step_id"], row["attempt"]) for row in rows] == [
        ("implement", 1), ("test", 1), ("review", 1), ("test", 2), ("review", 2),
    ]
    assert [row["predecessor_submission_ids"] for row in rows] == [
        [], [rows[0]["submission_id"]], [rows[1]["submission_id"]],
        [rows[0]["submission_id"]], [rows[3]["submission_id"]],
    ]
    assert rows[1]["submission_id"] != rows[3]["submission_id"]
    assert rows[2]["rejected_submission_id"] == rows[1]["submission_id"]
    assert rows[3]["supersedes_submission_id"] == rows[1]["submission_id"]
    assert rows[0]["usage_status"] == "available"
    assert rows[1]["usage_status"] == "unavailable"
    assert all(row["provider_method"] == "mock" for row in rows)
    assert after["status"] == "complete"
    assert after["active_step_id"] is None
    assert after["pending_checks"] == []


def test_public_workflow_export_excludes_managed_private_payloads(tmp_path, monkeypatch):
    data = tmp_path / "data"
    store = _store(data, org_id="default")
    spec = {**fixture("workflow"), "organization_id": "default", "id": "fixture.feature-delivery.v2", "type": "workflow"}
    knowledge = tmp_path / "knowledge"
    workflow_dir = knowledge / "workflows"
    workflow_dir.mkdir(parents=True)
    (workflow_dir / "managed.md").write_text(
        f"---\n{yaml.safe_dump(spec)}---\nManaged feature delivery.\n", encoding="utf-8",
    )

    provider = {
        "provider_id": "mock", "organization_id": "default", "transport_kind": "mock",
        "auth_mode": "offline", "requested_model": "unpublished-model",
    }
    first = create_assignment(
        store, run_id=RUN, expected_version=1, step_id="implement", agent_id="worker",
        provider=provider, input_artifact_ids=[],
    )
    first_result = result(first, "private-submission-reference")
    first_result["usage"] = {"status": "unavailable", "reason": "unpublished provider message"}
    submit_result(store, assignment_id=first["assignment_id"], result=first_result)
    second = create_assignment(
        store, run_id=RUN, expected_version=3, step_id="test", agent_id="tester",
        provider=provider, input_artifact_ids=["art-private-submission-reference"],
    )
    reject(
        store, second, "private-submission-reference", "reject-1",
        finding="unpublished-finding-id", observed="unpublished finding details",
    )
    revoke_run(
        store, run_id=RUN, expected_version=5, reason="unpublished administrative justification",
    )
    _store(data, org_id="another-org", run_id="unpublished-other-org")

    sessions = data / "role-sessions"
    sessions.mkdir()
    for sid, record in {
        first["session_id"]: {"task": "unpublished managed prompt", "handoff": "unpublished handoff"},
        "legacy": {"task": "Legacy task", "handoff": "Legacy handoff", "step": 1},
        "another-org": {"task": "unpublished foreign session", "org_id": "another-org"},
    }.items():
        (sessions / f"{sid}.json").write_text(json.dumps({"session_id": sid, **record}), encoding="utf-8")
    (data / "role-runs.jsonl").write_text(
        json.dumps({"id": f"run-{first['session_id']}-1", "task_id": "unpublished managed live prompt", "score": 1})
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(export_ui, "_find_core_root", lambda: tmp_path)
    public = tmp_path / "public"
    export_ui.export_ui(public, data_dir=data, knowledge_dir=knowledge)
    payload = json.loads((public / "workflow.json").read_text(encoding="utf-8"))
    assert [item["session_id"] for item in payload["sessions"]] == ["legacy"]
    assert payload["task"] == "Legacy task"
    assert payload["sessions"][0]["handoff"] == "Legacy handoff"
    assert [row["id"] for row in payload["workflows"]] == ["fixture.feature-delivery.v2"]
    (trace,) = payload["managed_runs"]
    assert trace["status"] == "paused"
    assert trace["pause_reason"] == "REFUSE_POLICY"
    assert trace["active_step_id"] == "implement"
    assert trace["pending_checks"] == ["unit"]
    for output in public.glob("*.json"):
        body = output.read_text(encoding="utf-8")
        assert "unpublished" not in body, output.name
        assert "private-submission-reference" not in body, output.name


def test_missing_store_keeps_export_read_only(tmp_path):
    assert load_managed_workflow_traces([tmp_path], org_id=ORG) == ([], frozenset())
    assert not (tmp_path / STORE_FILENAME).exists()


def test_managed_trace_counts_only_declared_message_metadata(tmp_path):
    spec = fixture("workflow")
    spec["communication"]["edges"] = [
        {"from_step_id": "implement", "to_step_id": "test", "kinds": ["question"],
         "max_rounds": 3, "max_body_bytes": 2048},
    ]
    store = _store(tmp_path, org_id="default", spec=spec)
    sender = create_assignment(
        store, run_id=RUN, expected_version=1, step_id="implement", agent_id="worker",
        provider={"provider_id": "mock", "organization_id": "default", "transport_kind": "mock", "auth_mode": "offline", "requested_model": "fixture"},
        input_artifact_ids=[],
    )
    create_message_assignment(
        store, run_id=RUN, expected_version=sender["run_version"], step_id="test", agent_id="peer",
        provider={"provider_id": "mock", "organization_id": "default", "transport_kind": "mock", "auth_mode": "offline", "requested_model": "fixture"},
    )
    now = datetime.now(UTC)
    send_message(store, sender_assignment_id=sender["assignment_id"], recipient_step_id="test", message={
        "message_id": "secret-message-id", "sender_assignment_id": sender["assignment_id"],
        "recipient_step_id": "test", "correlation_id": "secret-correlation", "kind": "question",
        "revision": 1, "body": "sensitive message body", "created_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=5)).isoformat(),
    })
    trace = _trace(tmp_path, org_id="default")
    assert trace["message_counts"] == [{"from": "implement", "to": "test", "kind": "question", "count": 1}]
    exported = json.dumps(trace)
    for forbidden in ("secret-message-id", "secret-correlation", "sensitive message body", "sender_assignment_id"):
        assert forbidden not in exported


def test_legacy_trace_distinguishes_unknown_message_counts():
    run = {"accepted": {}, "pending_submissions": {}, "status": "ready", "assignment_ids": {},
           "submissions": {}, "spec": {"steps": []}, "active_step_id": None, "revision": 1, "version": 1,
           "run_id": "legacy", "workflow_id": "feature-delivery"}
    assert managed_workflow_trace(run, {}, [])["message_counts"] is None

    run["messages"] = []
    assert managed_workflow_trace(run, {}, [])["message_counts"] == []


def test_counts_ignore_undeclared_directions_and_non_public_kinds():
    from pipeline.role_injection_export import _message_counts

    spec = {"steps": [{"step_id": "a"}, {"step_id": "b"}],
            "communication": {"edges": [
                {"from_step_id": "a", "to_step_id": "b", "kinds": ["feedback", "private-value"]},
            ]}}
    allowed = {"sender_assignment_id": "one", "recipient_step_id": "b", "kind": "feedback"}
    messages = [allowed, {**allowed, "kind": "private-value"}, allowed,
                {**allowed, "sender_assignment_id": "two", "recipient_step_id": "a"}]
    counts = _message_counts({"spec": spec, "messages": messages},
                             {"one": {"step_id": "a"}, "two": {"step_id": "b"}})
    assert counts == [{"from": "a", "to": "b", "kind": "feedback", "count": 2}]
