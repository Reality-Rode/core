import copy
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from pipeline import drafter
from pipeline.drafter import StudioProvider
from pipeline.wizard_plan import MAX_DESCRIPTION_LENGTH, GeneratedWizardPlan, WizardPlan

from test_shadow_interview import _FakeConnection


MODEL = "fixture-model"
COMMAND = "project/plan"
PLAN = {
    "team_name": "Garden Study",
    "workflow": {"id": "workflow-observations", "name": "Observations", "steps": ["role-observer"], "channels": []},
    "roles": [{
        "id": "role-observer",
        "name": "Observer",
        "instructions": "Count flowering plants from the marked trail.",
        "output_contract": "A table of plant counts by trail segment.",
        "required_ids": ["policy-trail-access"],
        "tags": ["botany", "field-observation"],
        "allowed_tags": ["botany", "trail-safety"],
    }],
    "policies": [{
        "id": "policy-trail-access",
        "name": "Trail Access",
        "body": "Stay on marked trails.",
        "tags": ["trail-safety"],
    }],
}


def test_project_plan_uses_a_probed_connection_and_only_sends_description(tmp_path):
    connection = _FakeConnection(PLAN)
    service = StudioProvider(tmp_path, connection_factory=lambda _: connection)
    description = " Organize a garden observation study. "
    payload = {"description": description, "model": MODEL}

    assert service.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_MODEL"}
    assert service.request("default", "provider/configure", {"model": MODEL})["ok"]
    assert service.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_PROVIDER"}
    assert service.request("default", "provider/test", {})["ok"]
    assert service.request("default", COMMAND, {**payload, "model": "other-model"}) == {
        "ok": False, "error": "REFUSE_MODEL_CHANGED",
    }
    assert connection.calls == []
    assert service.request("default", COMMAND, payload) == {"ok": True, "plan": PLAN}
    call, = connection.calls
    assert json.loads(call["task_input"]) == {"description": description.strip()}
    schema = call["output_schema"]
    for obj in [schema, *schema["$defs"].values()]:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    assert list(tmp_path.iterdir()) == []


def test_project_plan_redacts_credentials_from_the_description(tmp_path):
    connection = _FakeConnection(PLAN)
    service = StudioProvider(tmp_path, connection_factory=lambda _: connection)
    assert service.request("default", "provider/configure", {"model": MODEL})["ok"]
    assert service.request("default", "provider/test", {})["ok"]
    payload = {"description": "Design a garden study.\nAPI_KEY=example-value-123", "model": MODEL}

    assert service.request("default", COMMAND, payload)["ok"]
    call, = connection.calls
    assert json.loads(call["task_input"]) == {"description": "Design a garden study.\nAPI_KEY=[REDACTED]"}


@pytest.mark.parametrize("payload", [
    {"description": " ", "model": MODEL},
    {"description": "a" * (MAX_DESCRIPTION_LENGTH + 1), "model": MODEL},
    {"description": 5, "model": MODEL},
    {"description": "Garden\x00study", "model": MODEL},
    {"description": "Garden \ud800 study", "model": MODEL},
    {"description": "Garden study", "model": MODEL, "folder": "local-only"},
    {"description": "Garden study"},
])
def test_request_validation_precedes_provider(tmp_path, payload):
    service = StudioProvider(tmp_path, connection_factory=pytest.fail)
    assert service.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_REQUEST"}


def test_other_org_cannot_generate_a_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(drafter, "resolve_org", lambda root, org: SimpleNamespace(org_id=org))
    service = StudioProvider(tmp_path, connection_factory=pytest.fail)
    assert service.request("other", COMMAND, {"description": "Garden study", "model": MODEL}) == {
        "ok": False, "error": "REFUSE_ORGANIZATION",
    }


@pytest.mark.parametrize("field,expected", [
    ("steps", ["role-observer", "role-observer"]),
    ("steps", ["role-missing"]),
    ("steps", [" role-observer"]),
    ("policies", []),
    ("policies", [*PLAN["policies"], *PLAN["policies"]]),
    ("policies", [{**PLAN["policies"][0], "id": "policy-unreferenced"}]),
    ("role", {**PLAN["roles"][0], "name": 10}),
    ("role", {**PLAN["roles"][0], "extra": "Unexpected"}),
    ("role", {**PLAN["roles"][0], "required_ids": ["policy-trail-access", "policy-trail-access"]}),
    ("team_name", " "),
])
def test_invalid_plan_references_and_content(field, expected):
    plan = copy.deepcopy(PLAN)
    if field == "steps":
        plan["workflow"]["steps"] = expected
    elif field == "role":
        plan["roles"] = [expected]
    else:
        plan[field] = expected
    with pytest.raises(ValidationError):
        WizardPlan.model_validate(plan)


def test_invalid_model_output_keeps_the_provider_ready(tmp_path):
    invalid = copy.deepcopy(PLAN)
    invalid["policies"][0]["id"] = "policy-secrets"
    invalid["roles"][0]["required_ids"] = ["policy-secrets"]
    connection = _FakeConnection(invalid)
    service = StudioProvider(tmp_path, connection_factory=lambda _: connection)
    assert service.request("default", "provider/configure", {"model": MODEL})["ok"]
    assert service.request("default", "provider/test", {})["ok"]
    payload = {"description": "Garden study", "model": MODEL}
    assert service.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_RESULT"}
    connection.candidate = PLAN
    assert service.request("default", COMMAND, payload) == {"ok": True, "plan": PLAN}


def test_serialized_plan_cannot_exceed_size_limit():
    plan = copy.deepcopy(PLAN)
    plan["roles"] *= 5
    plan["roles"] = [
        {**role, "id": f"role-observer-{index}", "instructions": "\U0001F33B" * 4000}
        for index, role in enumerate(plan["roles"])
    ]
    plan["workflow"]["steps"] = [role["id"] for role in plan["roles"]]
    with pytest.raises(ValidationError, match="serialized plan is too large"):
        WizardPlan.model_validate(plan)


@pytest.mark.parametrize(("section", "field"), [
    ("workflow", "channels"), ("roles", "tags"), ("roles", "allowed_tags"), ("policies", "tags"),
])
def test_model_output_requires_enrichment(section, field):
    plan = copy.deepcopy(PLAN)
    metadata = plan[section] if section == "workflow" else plan[section][0]
    del metadata[field]
    assert WizardPlan.model_validate(plan).model_dump() == plan
    with pytest.raises(ValidationError, match="Field required"):
        GeneratedWizardPlan.model_validate(plan)


@pytest.mark.parametrize("tags", [
    ["UPPERCASE"], ["bad--tag"], ["../path"], [True], ["a" * 65], ["botany", "botany"],
    [f"domain-{i}" for i in range(13)],
])
def test_plan_tag_lists_are_bounded_and_unique(tags):
    for section, field in (("roles", "tags"), ("roles", "allowed_tags"), ("policies", "tags")):
        plan = copy.deepcopy(PLAN)
        plan[section][0][field] = tags
        with pytest.raises(ValidationError):
            WizardPlan.model_validate(plan)


def test_present_role_and_policy_tags_cannot_be_empty():
    for section in ("roles", "policies"):
        plan = copy.deepcopy(PLAN)
        plan[section][0]["tags"] = []
        with pytest.raises(ValidationError):
            WizardPlan.model_validate(plan)


def test_plan_channels_use_only_explicit_directed_grants():
    plan = copy.deepcopy(PLAN)
    plan["roles"].append({**plan["roles"][0], "id": "role-cataloger", "name": "Cataloger"})
    plan["workflow"]["steps"].append("role-cataloger")
    question = {"from_step_id": "role-cataloger", "to_step_id": "role-observer", "kinds": ["question"]}
    answer = {"from_step_id": "role-observer", "to_step_id": "role-cataloger", "kinds": ["answer"]}
    feedback = {**question, "kinds": ["feedback"]}
    for channels in ([question], [feedback], [question, answer], [answer, question]):
        plan["workflow"]["channels"] = channels
        assert GeneratedWizardPlan.model_validate(plan).model_dump() == plan
    for channels in (
        [question, question], [{**question, "to_step_id": "role-missing"}],
        [{**question, "to_step_id": "role-cataloger"}],
        [{**question, "kinds": ["feedback", "feedback"]}],
        [{**question, "kinds": ["execute"]}], [{**question, "kinds": []}],
    ):
        plan["workflow"]["channels"] = channels
        with pytest.raises(ValidationError):
            GeneratedWizardPlan.model_validate(plan)
    for channels in ([answer], [feedback, answer], [{**answer, "kinds": ["question", "answer"]}]):
        plan["workflow"]["channels"] = channels
        with pytest.raises(ValidationError, match="question channel in the reverse direction"):
            GeneratedWizardPlan.model_validate(plan)
