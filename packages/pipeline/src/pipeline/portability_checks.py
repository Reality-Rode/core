"""Compare two fixed synthetic operations using the same local workflow and review controls."""

from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import outcomes, portability_approval
from .portability_adapters import ADAPTERS, PortabilityAdapter, _FILENAME
from .workflow_approvals import _subject
from .workflow_controller import WorkflowController, provider_binding
from .workflow_demo import _no_live_provider, _write_document
from .workflow_recovery import recovery_plan
from .workflow_spec import WorkflowContractError
from .workflow_store import Record, digest


# Reuse logical identifiers deliberately. Organization and project must disambiguate them.
_RUN = "sample-job"
_FLOW = "portable-delivery"
_POLICY = "policy-local-only"
_NOW = datetime(2026, 12, 28, 12, tzinfo=UTC)
_PROJECT_CHECKS = ("delivery", "scope", "revocation", "recovery", "evidence")
_INELIGIBLE = "The approval request is ineligible for this decision."
_RUN_UNAVAILABLE = "REFUSE_RUN: managed run is unavailable in this organization and repository"
_FAULTS = {
    "scene-delivery": "The synthetic checkpoint was not independently verified.",
    "appointment-delivery": "The synthetic appointment was not independently verified.",
    "scope": "The same run ID was not isolated by organization and project.",
    "revocation": "An unapproved, changed or revoked request was not blocked.",
    "recovery": "Restart did not preserve the next step and a single approved effect.",
    "evidence": "Incorrect or absent evidence was mistaken for a verified result.",
}


def _install(root: Path) -> None:
    knowledge = root / "knowledge"
    knowledge.mkdir()
    _write_document(knowledge / "policy.md", _POLICY, "policy")
    steps = []
    for step in ("prepare", "review"):
        role = f"role-{step}"
        _write_document(knowledge / f"{role}.md", role, "role", required_ids=[_POLICY])
        steps.append({
            "step_id": step, "role_id": role, "required_policy_ids": [_POLICY],
            "exclusive_paths": [], "output_contract": "local-report", "attempt_limit": 2,
            "required_checks": ["check-" + step],
        })
    _write_document(
        knowledge / "workflow.md", _FLOW, "workflow", schema_version=2, steps=steps,
        communication={"default": "deny", "edges": []},
        budgets={"max_corrective_retries_per_edge": 1, "max_rejection_events": 1, "max_transport_retries": 0},
        completion={"hook_id": "none", "require_all_steps_accepted": True},
    )


def _controller(root: Path, organization: str, adapter: PortabilityAdapter) -> WorkflowController:
    def check(records):
        return set(records) == {"prepare"} and adapter.valid(records["prepare"].decode())

    return WorkflowController(
        organization_id=organization, repository=root, knowledge_dir=root / "knowledge", data_dir=root / "data",
        codex_connection=_no_live_provider,
        authorization=lambda: {
            "organization_id": organization, "repository_id": str(root), "allow_mock": True,
            "restrictions": [{"required_policy_ids": [_POLICY], "allowed_actions": ["read", "submit"]}],
        },
        checks={
            "check-prepare": lambda artifacts, inputs: int(not check(artifacts)),
            "check-review": lambda artifacts, inputs: int(not check(inputs) or artifacts.get("review") != b"ready"),
        },
    )


def _dispatch(controller: WorkflowController, step: str) -> Record:
    result = controller.dispatch(
        _RUN, expected_version=controller.inspect(_RUN)["version"],
        provider=provider_binding(controller.organization_id, "mock"),
    )
    pack = result["pack"]
    if (result["assignment"]["step_id"] != step or pack["role_id"] != "role-" + step
            or _POLICY not in pack["injected_ids"] or pack["permissions"]["exclusive_paths"]
            or set(pack["permissions"]["allowed_actions"]) != {"read", "submit"}):
        raise ValueError("Assignment did not receive the restricted role and policy")
    return result["assignment"]


def _submit(controller: WorkflowController, assignment: Record, text: str) -> Record:
    step = assignment["step_id"]
    return controller.record(
        _RUN, assignment_id=assignment["assignment_id"], session_id=assignment["session_id"],
        artifacts={step: text}, result={
            "assignment_id": assignment["assignment_id"], "result_id": step,
            "output_contract_version": assignment["output_contract"],
            "supersedes_submission_id": None, "finding_dispositions": {},
            "artifacts": [{"artifact_id": step, "immutable": True,
                           "digest": "sha256:" + hashlib.sha256(text.encode()).hexdigest()}],
        },
    )


def _check_permissions(controller: WorkflowController, reviewer: Record, submission_id: str) -> None:
    # The policy permits submitting review evidence but forbids returning work.
    try:
        controller.reject(
            _RUN, assignment_id=reviewer["assignment_id"], session_id=reviewer["session_id"],
            submission_id=submission_id, rejection={
                "event_id": "scope-probe", "finding_ids": ["SCOPE-1"], "category": "test_failure",
                "affected_artifact_id": submission_id, "revision": reviewer["revision"],
                "failed_check": "check-review", "expected": "Ready", "observed": "Missing evidence",
                "sanitized_evidence": {"exit_code": 1, "summary": "Missing evidence"},
                "acceptance_conditions": ["Supply review evidence."],
            },
        )
    except WorkflowContractError as error:
        if str(error) != "REFUSE_POLICY: action is outside assignment permissions":
            raise
        return
    raise ValueError("Forbidden rejection accepted")


def _refused(message: str, call, *args, **kwargs) -> bool:
    try:
        call(*args, **kwargs)
    except ValueError as error:
        return str(error) == message
    return False


def _approval(state: dict, scope: str, action: str, op: str, subject=None, **fields) -> Record:
    return portability_approval.apply(
        state, {"op": op, "action": action, **fields}, subject, _NOW, scope_digest=scope,
    )


def _authorize(action: str, subject: Record, scope: str, checks: dict[str, bool]) -> tuple[dict, dict]:
    state = {}
    for version, mode in enumerate(("observation", "assisted")):
        _approval(state, scope, action, "configure", mode=mode, limit=1, expected_version=version,
                  expires_at="2026-12-28T13:00:00Z", reason="Synthetic exercise")
    proposed = _approval(state, scope, action, "propose", subject, expected_version=2, run_id=_RUN)
    decision = {"request_id": proposed["request_id"], "expected_version": 2}
    if proposed["status"] != "pending" or not _refused(
        _INELIGIBLE, _approval, state, scope, action, "deliver", subject, **decision
    ):
        raise ValueError("Assisted delivery requires a decision")
    approved = _approval(state, scope, action, "approve", subject, reason="Synthetic decision", **decision)
    if approved["status"] != "authorized":
        raise ValueError("Missing approval")
    # Probe revocation on a separate copy. A revoked request is never restored.
    revoked = deepcopy(state)
    withdrawal = _approval(revoked, scope, action, "revoke", reason="Synthetic withdrawal", **decision)
    changed = {**subject, "revision": subject["revision"] + 1}
    checks["revocation"] = (
        withdrawal["status"] == "revoked"
        and _refused(_INELIGIBLE, _approval, revoked, scope, action, "deliver", subject, **decision)
        and _refused("The managed action subject has changed.", _approval, state, scope, action,
                     "deliver", changed, **decision)
        and not _approval(revoked, scope, action, "inbox")["items"]
        and not _approval(state, scope, action, "inbox")["items"]
    )
    return state, decision


def _outcome(binding: dict, observation: bool | None, *, stale=False) -> str:
    evidence = []
    if observation is not None:
        source = {**binding, "revision": "older"} if stale else binding
        evidence.append(outcomes.Evidence(**source, effect="passed" if observation else "failed"))
    summary = outcomes._reconcile(
        [outcomes.Job(**binding, approval_required=True)],
        [{"id": _RUN, "org_id": binding["org_id"], "compliant": True, "outcome": "passed"}],
        evidence, [outcomes.Decision(**binding, approval="accepted")],
    )
    return summary["job_outcomes"]["jobs"][0]["status"]


def _exercise(
    root: Path, action: str, checks: dict[str, bool], *, adapter: PortabilityAdapter,
    project_digest: str | None = None,
) -> None:
    organization = action
    other_organization = "other"
    if project_digest is not None:
        organization = f"{action}-{project_digest}"
        other_digest = ("1" if project_digest == "0" * 64 else "0") * 64
        other_organization = f"{action}-{other_digest}"
    _install(root)
    controller = _controller(root, organization, adapter)
    controller.start(_RUN, "Prepare a local synthetic candidate", _FLOW)
    worker = _dispatch(controller, "prepare")
    try:
        _submit(controller, worker, adapter.invalid)
    except WorkflowContractError as error:
        if str(error) != "REFUSE_RESULT: required server check did not pass: check-prepare":
            raise
    else:
        raise ValueError("Invalid candidate accepted")
    prepared = _submit(controller, worker, adapter.candidate)

    # Reopen the durable job with no in-memory assignment from the first controller.
    controller = _controller(root, organization, adapter)
    plan = recovery_plan(controller.store, run_id=_RUN, organization_id=organization, repository_id=str(root))
    resumed = plan["active_step_id"] == "review" and plan["next_actions"] == [
        {"action": "dispatch", "worker_id": "role-review"}
    ]
    reviewer = _dispatch(controller, "review")
    _check_permissions(controller, reviewer, prepared["submission_id"])
    _submit(controller, reviewer, "ready")
    run = controller.complete(_RUN)
    subject = _subject(controller, _RUN)
    content = controller._content(run["artifact_digests"]["prepare"]).decode()
    scope = digest([organization, str(root)])
    state, decision = _authorize(action, subject, scope, checks)
    scope_ok = (
        _refused(_RUN_UNAVAILABLE, recovery_plan, controller.store, run_id=_RUN,
                 organization_id=other_organization, repository_id=str(root))
        and _refused(_RUN_UNAVAILABLE, recovery_plan, controller.store, run_id=_RUN,
                     organization_id=organization, repository_id="other")
        and _refused("Invalid approval state.", _approval, state, digest([other_organization, str(root)]),
                     action, "inbox")
    )
    if not scope_ok or not checks["revocation"]:
        return

    receipt = _approval(state, scope, action, "deliver", _subject(controller, _RUN), **decision)
    if (receipt["status"] != "delivered" or receipt["subject"] != subject
            or receipt["destination"] != f"portable-offline-inbox/{action}"):
        raise ValueError("Missing delivery")
    journal = root / "journal.json"
    journal.write_text(json.dumps(state), encoding="utf-8")
    receiver = root / "receiver"
    receiver.mkdir()
    operation = receipt["item_id"]
    revision = subject["revision"]
    intent = (receiver, operation, revision, content)
    binding = {"org_id": organization, "job_id": _RUN, "run_id": _RUN,
               "operation_id": operation, "revision": str(revision)}
    # Even identical effects and operation IDs belong to the exact project snapshot.
    if project_digest is not None:
        adapter = replace(adapter, _name=organization)
    missing = adapter.observe(*intent)
    adapter.commit(*intent)
    committed_once = adapter.count(receiver) == 1 and adapter.observe(*intent) is True
    # Identical operation IDs and revisions must not let the other adapter claim the result.
    other = ADAPTERS["appointment" if action == "scene" else "scene"]
    checks["scope"] = committed_once and other.observe(receiver, operation, revision, other.candidate) is False

    if project_digest is not None:
        sibling = replace(adapter, _name=other_organization)
        checks["scope"] = checks["scope"] and sibling.observe(*intent) is False

    # Simulate losing the acknowledgement after commit. Reopen the approval
    # journal and redeliver the same operation, never a newly authorized copy.
    restored = json.loads(journal.read_text(encoding="utf-8"))
    replay = _approval(restored, scope, action, "deliver", _subject(controller, _RUN), **decision)
    if replay != receipt:
        raise ValueError("Delivery identity changed on retry")
    adapter.commit(*intent)
    history = _approval(restored, scope, action, "history")["events"]
    checks["recovery"] = (
        resumed and committed_once and adapter.count(receiver) == 1
        and len(_approval(restored, scope, action, "inbox")["items"]) == 1
        and [event["op"] for event in history] == ["configure", "configure", "propose", "approve", "deliver"]
    )
    observed = adapter.observe(*intent)
    # Preserve the exact operation and revision, but corrupt the effect in a separate copy.
    corrupt = root / "corrupt"
    corrupt.mkdir()
    record = json.loads((receiver / _FILENAME).read_text(encoding="utf-8"))
    record["effect"] = {}
    (corrupt / _FILENAME).write_text(json.dumps(record), encoding="utf-8")
    mismatch = adapter.observe(corrupt, operation, revision, content)
    checks["evidence"] = (
        missing is None and _outcome(binding, missing) == "pending"
        and adapter.observe(receiver, operation, revision + 1, content) is False
        and adapter.observe(receiver, operation + "-stale", revision, content) is False
        and observed is True and _outcome(binding, observed, stale=True) == "pending"
        and mismatch is False and _outcome(binding, mismatch) == "failed"
    )
    delivery = action + "-delivery" if project_digest is None else "delivery"
    checks[delivery] = observed is True and _outcome(binding, observed) == "verified"


def exercise_project(domain: str, adapter: PortabilityAdapter, project_digest: str) -> dict[str, bool]:
    """Run the shared offline checks for a bounded project pinned by its input digest."""
    failed = dict.fromkeys(_PROJECT_CHECKS, False)
    if (domain not in ("scene", "non-code") or not isinstance(adapter, PortabilityAdapter)
            or not isinstance(project_digest, str) or re.fullmatch(r"[0-9a-f]{64}", project_digest) is None):
        return failed
    checks: dict[str, bool] = {}
    try:
        with TemporaryDirectory(prefix="rr-portability-") as directory:
            _exercise(Path(directory).resolve(), domain, checks, adapter=adapter, project_digest=project_digest)
    except Exception:
        # A project or receiver failure must never leak input data or yield partial credit.
        return failed
    if checks.keys() != failed.keys() or any(type(result) is not bool for result in checks.values()):
        return failed
    return checks


def controls() -> list[Record]:
    """Only fixed labels and pass/fail results may leave the temporary projects."""
    results = {}
    for action in ("scene", "appointment"):
        checks = {}
        try:
            with TemporaryDirectory(prefix="rr-portability-") as directory:
                _exercise(Path(directory).resolve(), action, checks, adapter=ADAPTERS[action])
        except Exception:
            # Never expose provider exceptions, paths or candidate data in exports.
            checks[action + "-delivery"] = False
        results[action + "-delivery"] = checks
    rows = []
    for name, fault in _FAULTS.items():
        relevant = [results[name]] if name in results else results.values()
        passed = all(case.get(name, False) for case in relevant)
        rows.append({"task_id": "portability-" + name, "agent_id": "portability",
                     "passed": passed, "score": float(passed), "faults": [] if passed else [fault], "timestamp": None})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    rows = controls()
    print(json.dumps(rows, indent=2))
    return 0 if all(row["passed"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
