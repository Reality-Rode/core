"""Run the fixed Studio demonstration through an isolated mock controller."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
import hashlib
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from .workflow_controller import WorkflowController, provider_binding
from .workflow_spec import WorkflowContractError
from .workflow_store import Record

_WORKFLOW = "studio-mock-demo"
_EVIDENCE_CHECK = "demo-review-evidence"
_REPAIRED_REPORT = "Check: fixture-test. Observed exit code: 0."


def _write_document(path: Path, doc_id: str, doc_type: str, **fields: object) -> None:
    frontmatter = {
        "id": doc_id, "type": doc_type, "source": "studio-demo", "owner": "system",
        "confidence": 1, "effective_from": "2025-01-01", **fields,
    }
    path.write_text(f"---\n{json.dumps(frontmatter)}\n---\nSynthetic demonstration.\n", encoding="utf-8")


def _install(knowledge: Path, shared_policies: Mapping[str, Path], *, collaborative: bool) -> None:
    knowledge.mkdir()
    for policy_id, source in shared_policies.items():
        copyfile(source, knowledge / f"{policy_id}.md")
    steps = []
    for step in ("implement", "test", "review"):
        role = f"role-demo-{step}"
        _write_document(knowledge / f"{role}.md", role, "role")
        steps.append({
            "step_id": step, "role_id": role, "required_policy_ids": sorted(shared_policies),
            "exclusive_paths": [], "output_contract": "demo-report",
            "required_checks": [_EVIDENCE_CHECK if step == "review" else "artifact-nonempty"],
            "attempt_limit": 2,
        })
    _write_document(
        knowledge / f"{_WORKFLOW}.md", _WORKFLOW, "workflow", schema_version=2,
        steps=steps,
        communication={"default": "deny", "edges": [
            {"from_step_id": sender, "to_step_id": recipient, "kinds": [kind],
             "max_rounds": 1, "max_body_bytes": 512}
            for sender, recipient, kind in (("test", "review", "question"), ("review", "test", "answer"))
        ] if collaborative else []},
        budgets={"max_corrective_retries_per_edge": 1, "max_rejection_events": 1, "max_transport_retries": 0},
        completion={"hook_id": "none", "require_all_steps_accepted": True},
    )


def _review_evidence(artifacts: Mapping[str, bytes], inputs: Mapping[str, bytes]) -> int:
    return int(list(inputs.values()) != [_REPAIRED_REPORT.encode()])


def _no_live_provider(binding: Record) -> None:
    raise WorkflowContractError("REFUSE_PROVIDER: the Studio demonstration uses only mock assignments")


def _actor(assignment: Record) -> Record:
    return {key: assignment[key] for key in ("assignment_id", "session_id")}


def _reject_mismatch() -> None:
    raise WorkflowContractError("REFUSE_RESULT: the mock workflow did not produce the expected demonstration")


def run_demo(organization_id: str, *, shared_policies: Mapping[str, Path], authorize: Callable[[], None]) -> Record:
    """Return the linear and collaborative demo receipts."""
    return {
        mode: _run_scenario(organization_id, shared_policies, authorize, collaborative=mode == "collaborative")
        for mode in ("linear", "collaborative")
    }


def _run_scenario(
    organization_id: str, shared_policies: Mapping[str, Path], authorize: Callable[[], None], *, collaborative: bool,
) -> Record:
    with TemporaryDirectory(prefix="rr-studio-demo-") as disposable:
        repo = Path(disposable).resolve()
        knowledge = repo / "knowledge"
        _install(knowledge, shared_policies, collaborative=collaborative)

        def authorization() -> Record:
            authorize()
            return {
                "organization_id": organization_id, "repository_id": str(repo), "allow_mock": True,
                "restrictions": [{"required_policy_ids": sorted(shared_policies)}],
            }

        controller = WorkflowController(
            organization_id=organization_id, repository=repo, knowledge_dir=knowledge, data_dir=repo / "data",
            authorization=authorization, checks={_EVIDENCE_CHECK: _review_evidence},
            codex_connection=_no_live_provider,
        )
        return _execute(controller, organization_id, collaborative=collaborative)


def _execute(controller: WorkflowController, organization_id: str, *, collaborative: bool) -> Record:
    run_id = f"studio-demo-{uuid4().hex}"
    controller.start(run_id, "Implement the offline Studio workflow demo", _WORKFLOW)
    mock = provider_binding(organization_id, "mock")
    events: list[Record] = []

    def dispatch() -> Record:
        run = controller.inspect(run_id)
        return controller.dispatch(run_id, expected_version=run["version"], provider=mock)["assignment"]

    def record(assignment: Record, content: str) -> Record:
        submission = f'{assignment["step_id"]}-{assignment["attempt"]}'
        rejected_submissions = assignment["rejected_submissions"]
        receipt = controller.record(
            run_id, **_actor(assignment), artifacts={submission: content},
            result={
                "assignment_id": assignment["assignment_id"], "result_id": submission,
                "output_contract_version": assignment["output_contract"],
                "supersedes_submission_id": rejected_submissions[0]["submission_id"] if rejected_submissions else None,
                "finding_dispositions": {
                    finding["finding_id"]: "fixed" for finding in assignment["rejection_findings"]
                },
                "artifacts": [{"artifact_id": submission, "immutable": True,
                               "digest": f"sha256:{hashlib.sha256(content.encode()).hexdigest()}"}],
            },
        )
        events.append({
            "kind": "accepted", "step_id": receipt["step_id"], "attempt": assignment["attempt"],
            "submission_id": receipt["submission_id"],
        })
        return receipt

    def message(assignment: Record, recipient: str, kind: str, body: str) -> None:
        now = datetime.now(UTC)
        reply = controller.message(
            run_id, **_actor(assignment), recipient_step_id=recipient,
            message={
                "message_id": f"demo-{kind}", "correlation_id": "demo-evidence", "kind": kind, "body": body,
                "created_at": now.isoformat(), "expires_at": (now + timedelta(minutes=2)).isoformat(),
            },
        )
        saved = next(msg for msg in controller.inspect(run_id)["messages"] if msg["message_id"] == reply["message_id"])
        events.append({
            "kind": saved["kind"], "from_step_id": saved["sender_step_id"],
            "to_step_id": saved["recipient_step_id"], "body": saved["body"],
            "correlation_id": saved["correlation_id"],
        })

    record(dispatch(), "Prepared the synthetic work item.")
    tester = dispatch()
    if collaborative:
        review_peer = controller.assign_peer(
            run_id, expected_version=controller.inspect(run_id)["version"], step_id="review", provider=mock,
        )
        message(tester, "review", "question", "What evidence should the test report include?")
        message(review_peer, "test", "answer", "Include the check name and observed exit code.")

    initial_report = record(tester, "Synthetic test ran.")
    reviewer = dispatch()
    try:
        record(reviewer, "Reviewed the synthetic test report.")
    except WorkflowContractError as exc:
        if str(exc) != f"REFUSE_RESULT: required server check did not pass: {_EVIDENCE_CHECK}":
            raise
    else:
        _reject_mismatch()

    rejected = controller.reject(
        run_id, **_actor(reviewer), submission_id=initial_report["submission_id"],
        rejection={
            "event_id": "demo-rejection", "finding_ids": ["DEMO-1"], "category": "test_failure",
            "affected_artifact_id": initial_report["submission_id"], "revision": reviewer["revision"],
            "failed_check": _EVIDENCE_CHECK, "expected": _REPAIRED_REPORT,
            "observed": "The check name and exit code are missing.",
            "sanitized_evidence": {"exit_code": 1, "summary": "Test report lacks review evidence."},
            "acceptance_conditions": ["Add the synthetic check name and observed exit code."],
        },
    )
    events.append({
        "kind": "rejected", "step_id": reviewer["step_id"], "target_step_id": rejected["target_step_id"],
        "submission_id": rejected["submission_id"],
    })
    retry = dispatch()
    if retry["step_id"] != tester["step_id"] or retry["attempt"] != 2 or retry["session_id"] == tester["session_id"]:
        _reject_mismatch()
    events.append({"kind": "retry", "step_id": retry["step_id"], "attempt": retry["attempt"]})
    record(retry, _REPAIRED_REPORT)
    record(dispatch(), "Reviewed the corrected synthetic test report.")
    complete = controller.complete(run_id)
    events.append({"kind": "completed"})
    return {"run_id": complete["run_id"], "status": complete["status"], "events": events}
