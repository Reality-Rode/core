import json
from pathlib import Path

import pytest

from pipeline.workflow_spec import (
    WorkflowConflictError,
    WorkflowContractError,
    parse_workflow_spec,
    resolve_workflow,
    validate_workflow_spec,
)


FIXTURES = Path(__file__).parent / "fixtures" / "workflow_v2"


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parse_v2_fixture_and_validate():
    spec = parse_workflow_spec(fixture("workflow.json"), organization_id="org-fixture")
    assert spec["schema_version"] == 2
    assert [step["step_id"] for step in spec["steps"]] == ["implement", "test", "review"]
    validate_workflow_spec(spec, active_role_ids={"implementer", "tester", "reviewer"},
                           known_policy_ids={"policy-auth", "policy-secrets", "policy-test-integrity"})


def test_parse_legacy_and_keep_repeated_roles_as_separate_steps():
    raw = {"id": "legacy", "steps": ["role-implementer", "role-tester", "role-reviewer"]}
    spec = parse_workflow_spec(raw, organization_id="org-fixture")
    assert spec["legacy"] is True
    assert [step["step_id"] for step in spec["steps"]] == ["step-1", "step-2", "step-3"]
    repeated = {"schema_version": 2, "workflow_id": "repeat", "steps": [
        {"step_id": "fix1", "role_id": "implementer", "required_policy_ids": [], "exclusive_paths": [], "output_contract": "patch", "required_checks": [], "attempt_limit": 1},
        {"step_id": "fix2", "role_id": "implementer", "required_policy_ids": [], "exclusive_paths": [], "output_contract": "patch", "required_checks": [], "attempt_limit": 1},
    ]}
    assert len(parse_workflow_spec(repeated, organization_id="org-fixture")["steps"]) == 2


@pytest.mark.parametrize("mutate", [
    lambda raw: raw.update(schema_version=3),
    lambda raw: raw["steps"][1].update(step_id="implement"),
    lambda raw: raw["steps"][0].update(role_id="disabled-role"),
    lambda raw: raw["steps"][0].update(required_policy_ids=["missing-policy"]),
    lambda raw: raw.update(communication={"default": "allow", "edges": []}),
    lambda raw: raw.update(communication={"default": "deny", "edges": [
        {"from_step_id": "implement", "to_step_id": "absent", "kinds": ["question"], "max_rounds": 1, "max_body_bytes": 100}]}),
])
def test_rejects_invalid_specs(mutate):
    raw = fixture("workflow.json")
    mutate(raw)
    with pytest.raises(WorkflowContractError):
        spec = parse_workflow_spec(raw, organization_id="org-fixture")
        validate_workflow_spec(spec, active_role_ids={"implementer", "tester", "reviewer"},
                               known_policy_ids={"policy-auth", "policy-secrets", "policy-test-integrity"})


def test_disabled_role_is_refused():
    spec = parse_workflow_spec(fixture("workflow.json"), organization_id="org-fixture")
    with pytest.raises(WorkflowContractError, match="missing or disabled"):
        validate_workflow_spec(spec, active_role_ids={"implementer", "reviewer"},
                               known_policy_ids={"policy-auth", "policy-secrets", "policy-test-integrity"})


def test_worker_scopes_must_not_overlap():
    raw = fixture("workflow.json")
    raw["steps"][0]["workers"] = [
        {"id": "one", "assigned_paths": ["src/"]},
        {"id": "two", "assigned_paths": ["src/lib.py"]},
    ]
    with pytest.raises(WorkflowContractError, match="conflicting worker path"):
        parse_workflow_spec(raw, organization_id="org-fixture")


def test_resolve_scopes_org_repo_explicit_and_marks_plan_only():
    first = parse_workflow_spec(fixture("workflow.json"), organization_id="org-fixture")
    first["repository_id"] = "repo-a"
    other = dict(first, workflow_id="other", name="Research")
    with pytest.raises(WorkflowContractError):
        resolve_workflow(organization_id="other-org", repository_id="repo-a", request_text="build", explicit_workflow_id=None, active_specs=[first])
    result = resolve_workflow(organization_id="org-fixture", repository_id="repo-a", request_text="plan only feature delivery", explicit_workflow_id="fixture.feature-delivery.v2", active_specs=[first, other])
    assert result["workflow_id"] == first["workflow_id"]
    assert result["plan_only"] is True


def test_resolve_tie_requires_selection_and_returns_candidates():
    a = parse_workflow_spec(fixture("workflow.json"), organization_id="org-fixture")
    a["workflow_id"] = "a"
    b = dict(a, workflow_id="b", name="Different")
    with pytest.raises(WorkflowConflictError, match="ambiguous"):
        resolve_workflow(organization_id="org-fixture", repository_id="repo", request_text="do work", explicit_workflow_id=None, active_specs=[a, b])


def test_distinct_workflow_matches_remain_ambiguous_with_a_legacy_default():
    legacy = parse_workflow_spec(
        {"id": "legacy", "steps": ["role-implementer"]},
        organization_id="org-fixture",
    )
    managed = parse_workflow_spec(
        {**fixture("workflow.json"), "workflow_id": "managed", "name": "Managed"},
        organization_id="org-fixture",
    )
    legacy["default"] = True
    managed["default"] = False
    with pytest.raises(WorkflowConflictError) as exc:
        resolve_workflow(organization_id="org-fixture", repository_id="repo", request_text="legacy managed",
                         explicit_workflow_id=None, active_specs=[legacy, managed])
    assert [candidate["workflow_id"] for candidate in exc.value.candidates] == ["legacy", "managed"]


def test_bidirectional_communication_requires_both_edges():
    raw = fixture("workflow.json")
    raw["communication"] = {"default": "deny", "edges": [
        {"from_step_id": "test", "to_step_id": "review", "kinds": ["question", "answer"], "max_rounds": 2, "max_body_bytes": 2048},
    ]}
    spec = parse_workflow_spec(raw, organization_id="org-fixture")
    validate_workflow_spec(spec, active_role_ids={"implementer", "tester", "reviewer"},
                           known_policy_ids={"policy-auth", "policy-secrets", "policy-test-integrity"})
    assert len(spec["communication"]["edges"]) == 1
