from copy import deepcopy

import pytest

from pipeline.pack_workflow import portable_workflow, remap_workflow, workflow_participants, workflow_refs


def _legacy(**fields):
    return {
        "id": "sample-delivery",
        "type": "workflow",
        "source": "team",
        "owner": "team",
        "confidence": 0.9,
        "effective_from": "2026-01-01",
        "steps": ["role-planner", "role-implementer", "role-reviewer", "role-reviewer"],
        **fields,
    }


def _managed():
    meta = _legacy(workflow_id="sample-delivery", schema_version=2, name="Sample delivery")
    meta["steps"] = [
        {
            "step_id": step,
            "role_id": role,
            "required_policy_ids": ["policy-review"],
            "exclusive_paths": ["src/"] if step == "write" else [],
            "output_contract": "report",
            "required_checks": ["artifact-nonempty", "local-review"],
            "attempt_limit": 3,
        }
        for step, role in (("write", "role-planner"), ("review", "role-reviewer"))
    ]
    meta["steps"][0]["workers"] = [{"id": "role-reviewer", "assigned_paths": ["src/library.py"]}]
    meta["communication"] = {
        "default": "deny",
        "edges": [{
            "from_step_id": "write", "to_step_id": "review", "kinds": ["question"],
            "max_rounds": 3, "max_body_bytes": 1024, "max_elapsed_seconds": 60,
        }],
    }
    meta["budgets"] = {"max_corrective_retries_per_edge": 2, "max_rejection_events": 4, "max_transport_retries": 1}
    meta["completion"] = {"hook_id": "local-complete", "require_all_steps_accepted": True}
    return meta


def test_legacy_workflow_localizes_and_preserves_typed_routing():
    source = _legacy(
        organization_id="source", repository_id="source-repo", default=True, active=True,
        on_complete={"hook": "pr-changelist", "changelist": "CHANGELIST.md"},
        watchdog={"cadence_turns": 6}, rework_roles=["role-reviewer"],
        rework_target="role-implementer", required_ids=["policy-review"],
        routing_keywords=["delivery", "release"], routing_exclusions=["planning"],
    )
    original = deepcopy(source)
    portable = portable_workflow(source)
    assert original == source
    assert portable_workflow(portable) == portable
    assert workflow_refs(source) == workflow_refs(portable)
    assert not {"organization_id", "repository_id", "default", "active", "on_complete"} & portable.keys()
    assert portable["source"] == "organization-pack"
    assert portable["owner"] == "organization"
    assert portable["routing_keywords"] == source["routing_keywords"]
    assert portable["routing_exclusions"] == source["routing_exclusions"]
    assert workflow_participants(portable) == ["role-planner", "role-implementer", "role-reviewer"]
    assert workflow_refs(portable) == [
        ("role", "role-planner"), ("role", "role-implementer"), ("role", "role-reviewer"),
        ("role", "role-monitor"), ("policy", "policy-review"),
    ]

    mapped = remap_workflow(portable, {
        "sample-delivery": "sample-delivery-imported",
        "sample-delivery-imported": "another-id",
        "role-reviewer": "role-reviewer-imported",
        "role-implementer": "role-implementer-imported",
        "role-monitor": "role-monitor-imported",
        "policy-review": "policy-review-imported",
    })
    assert mapped["id"] == "sample-delivery-imported"
    assert mapped["steps"] == [
        "role-planner", "role-implementer-imported", "role-reviewer-imported", "role-reviewer-imported",
    ]
    assert mapped["rework_roles"] == ["role-reviewer-imported"]
    assert mapped["rework_target"] == "role-implementer-imported"
    assert mapped["watchdog"]["role"] == "role-monitor-imported"
    assert mapped["required_ids"] == ["policy-review-imported"]
    assert portable["watchdog"]["role"] == "role-monitor"


def test_legacy_implicit_rework_survives_role_collision():
    portable = portable_workflow(_legacy())
    mapped = remap_workflow(portable, {
        "role-reviewer": "role-reviewer-imported",
        "role-implementer": "role-implementer-imported",
    })
    assert mapped["rework_roles"] == ["role-reviewer-imported"]
    assert mapped["rework_target"] == "role-implementer-imported"


def test_managed_workflow_maps_only_definition_ids():
    source = _managed()
    source["required_ids"] = ["policy-library"]
    portable = portable_workflow(source)
    assert portable_workflow(portable) == portable
    assert portable["completion"] == {"hook_id": "none", "require_all_steps_accepted": True}
    assert source["completion"]["hook_id"] == "local-complete"
    assert workflow_refs(portable) == [
        ("role", "role-planner"), ("policy", "policy-review"), ("role", "role-reviewer"),
        ("policy", "policy-library"),
    ]

    mapped = remap_workflow(portable, {
        "sample-delivery": "sample-delivery-imported",
        "role-reviewer": "role-reviewer-imported",
        "policy-review": "policy-review-imported",
        "policy-library": "policy-library-imported",
        "review": "review-is-a-step",
        "local-review": "local-review-is-a-check",
    })
    assert mapped["id"] == mapped["workflow_id"] == "sample-delivery-imported"
    assert mapped["required_ids"] == ["policy-library-imported"]
    assert mapped["communication"] == source["communication"]
    assert mapped["budgets"] == source["budgets"]
    assert mapped["steps"][0]["workers"] == source["steps"][0]["workers"]
    assert mapped["steps"][1] == {
        **source["steps"][1], "role_id": "role-reviewer-imported",
        "required_policy_ids": ["policy-review-imported"],
    }


@pytest.mark.parametrize(
    ("section", "value"),
    [
        ("schema_version", 2.0),
        ("workflow_id", "different"),
        ("steps", []),
        ("steps", ["role-planner"]),
        ("completion", {"hook_id": "none", "require_all_steps_accepted": False}),
        ("completion", {"hook_id": "none", "require_all_steps_accepted": True, "command": "local-action"}),
        ("communication", {"default": "allow", "edges": []}),
        ("project_inputs", []),
        ("supersedes", "other-workflow"),
    ],
)
def test_managed_workflow_refuses_unsafe_or_invalid_fields(section, value):
    meta = _managed()
    meta[section] = value
    with pytest.raises(ValueError):
        portable_workflow(meta)


def test_managed_workflow_refuses_invalid_paths_or_grants():
    meta = _managed()
    meta["steps"][0]["workers"][0]["assigned_paths"] = ["outside/library.py"]
    with pytest.raises(ValueError):
        portable_workflow(meta)
    meta = _managed()
    meta["steps"][0]["workers"][0]["live_reads"] = []
    with pytest.raises(ValueError):
        portable_workflow(meta)


def test_legacy_workflow_refuses_rework_outside_steps():
    with pytest.raises(ValueError):
        portable_workflow(_legacy(rework_target="role-other"))
