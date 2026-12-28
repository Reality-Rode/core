import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from pipeline.session_hook import admit_session, record_session, switch_session
from pipeline.workflow_controller import WorkflowController, provider_binding
from pipeline.workflow_spec import WorkflowContractError


def test_bundled_managed_workflow_requires_distinct_intent(tmp_path):
    paths = {
        "knowledge_dir": Path(__file__).resolve().parents[3] / "knowledge",
        "data_dir": tmp_path / "data",
        "repo": tmp_path,
    }
    legacy = admit_session("legacy", "plan the feature delivery", **paths)
    assert legacy["workflow_id"] == "feature-delivery"
    assert legacy["role_id"] == "role-planner"

    managed = admit_session("managed", "plan only feature delivery v2", **paths)
    assert managed["managed"] is True
    assert managed["run"]["workflow_id"] == "feature-delivery-v2"
    assert [step["step_id"] for step in managed["run"]["spec"]["steps"]] == ["plan"]


@pytest.fixture
def managed(tmp_path):
    knowledge = tmp_path / "knowledge"
    workflows = knowledge / "workflows"
    workflows.mkdir(parents=True)
    for role in ("role-first", "role-next"):
        (knowledge / f"{role}.md").write_text(f"---\nid: {role}\ntype: role\n---\nRole.", encoding="utf-8")
    spec = {
        "id": "managed", "type": "workflow", "schema_version": 2, "default": True,
        "steps": [
            {"step_id": step, "role_id": f"role-{step}", "required_policy_ids": [],
             "exclusive_paths": [], "output_contract": "report", "required_checks": ["verify"],
             "attempt_limit": 2}
            for step in ("first", "next")
        ],
        "communication": {"edges": [
            {"from_step_id": "first", "to_step_id": "next", "kinds": ["question"],
             "max_rounds": 2, "max_body_bytes": 512},
        ]},
        "budgets": {"max_corrective_retries_per_edge": 2, "max_rejection_events": 4,
                    "max_transport_retries": 2},
        "completion": {"hook_id": "fixture", "require_all_steps_accepted": True},
    }
    (workflows / "managed.md").write_text(f"---\n{json.dumps(spec)}\n---\nManaged workflow.", encoding="utf-8")
    hooks = []
    paths = {"knowledge_dir": knowledge, "data_dir": tmp_path / "data"}
    controller = WorkflowController(
        organization_id="default", repository=tmp_path, **paths,
        checks={"verify": lambda artifacts, inputs: int(list(artifacts.values()) != [b"verified"])},
        hooks={"fixture": lambda run: hooks.append(run["run_id"])},
    )
    return controller, paths, hooks


def submit(controller, assignment, text):
    artifact_id = assignment["step_id"]
    return controller.record(
        assignment["run_id"], assignment_id=assignment["assignment_id"],
        session_id=assignment["session_id"], artifacts={artifact_id: text},
        result={
            "assignment_id": assignment["assignment_id"], "result_id": artifact_id,
            "output_contract_version": "report",
            "artifacts": [{"artifact_id": artifact_id, "immutable": True,
                           "digest": "sha256:" + hashlib.sha256(text.encode()).hexdigest()}],
            "checks": [{"check_id": "verify", "observed_result": "pass", "exit_code": 0}],
        },
    )


def test_checks_scope_and_single_completion(managed):
    controller, paths, hooks = managed
    out = admit_session("run", "implement managed", workflow_id="managed", auto_role=True,
                        repo=controller.repository, **paths)
    assert out["run"]["active_step_id"] == "first"
    assert not switch_session("run", "role-next", **paths)["ok"]
    binding = provider_binding("default", "mock")
    first = controller.dispatch("run", expected_version=1, provider=binding)["assignment"]
    assert not record_session(first["session_id"], [], assigned_paths=["outside"], **paths)["ok"]
    foreign = WorkflowController(organization_id="other", repository=controller.repository, **paths)
    with pytest.raises(WorkflowContractError, match="REFUSE_RUN"):
        foreign.inspect("run")
    with pytest.raises(WorkflowContractError, match="required server check did not pass"):
        submit(controller, first, "forged")
    receipt = submit(controller, first, "verified")
    assert submit(controller, first, "verified") == receipt
    second = controller.dispatch(
        "run", expected_version=controller.inspect("run")["version"], provider=binding,
    )["assignment"]
    submit(controller, second, "verified")
    assert controller.complete("run")["status"] == "complete"
    assert controller.complete("run")["status"] == "complete"
    assert hooks == ["run"]


def test_question_keeps_active_step_and_owner(managed):
    controller, _, _ = managed
    controller.start("chat", "implement managed", "managed")
    binding = provider_binding("default", "mock")
    first = controller.dispatch("chat", expected_version=1, provider=binding)["assignment"]
    controller.assign_peer("chat", expected_version=2, step_id="next", provider=binding)
    before = controller.inspect("chat")
    now = datetime.now(timezone.utc)
    controller.message(
        "chat", assignment_id=first["assignment_id"], session_id=first["session_id"],
        recipient_step_id="next",
        message={"message_id": "question", "correlation_id": "q1", "kind": "question",
                 "body": "Can you clarify the evidence needed?", "created_at": now.isoformat(),
                 "expires_at": (now + timedelta(seconds=30)).isoformat()},
    )
    after = controller.inspect("chat")
    assert after["active_step_id"] == before["active_step_id"]
    assert after["assignment_ids"] == before["assignment_ids"]
    assert after["version"] == before["version"]
    assert after["accepted"] == {}
