"""Exercise the full Studio request and preview path without opening a Codex transport."""

import json
from pathlib import Path
import shutil

import pytest
import yaml

from pipeline.authoring import preview_proposal
from pipeline.drafter import StudioProvider
from pipeline.workflow_draft import workflow_draft
from test_workflow_provider_api import FakeConnection, add_org, document


class SuggestionConnection(FakeConnection):
    def run_turn(self, *, task_input, validate_result, output_schema, **kwargs):
        assert self.passed
        self.calls.append(("draft", json.loads(task_input), output_schema))
        return {"result": validate_result(self.suggestion), "usage": {"status": "unavailable"}}


REQUEST = {
    "provider": "codex-local", "model": "configured-model", "kind": "workflow",
    "target_id": "studio-collaboration", "prompt": "Let the team discuss the design.",
}


def suggestion(roles):
    ids = [f"step-{i}" for i in range(len(roles))]
    return {
        "summary": "Review the design", "guidance": "Review the draft and record decisions.",
        "steps": [
            {"step_id": sid, "role_id": role, "required_policy_ids": [], "output_contract": "Design: complete"}
            for sid, role in zip(ids, roles)
        ],
        "channels": [{"senders": ids, "recipients": ids, "kinds": ["question", "answer", "feedback"]}]
        if len(ids) > 1 else [],
    }


@pytest.fixture
def studio(tmp_path):
    knowledge = add_org(tmp_path, "alpha")
    add_org(tmp_path, "beta")
    service = StudioProvider(tmp_path, connection_factory=SuggestionConnection)
    service.request("alpha", "provider/status", {})
    connection = service.connections["alpha"]
    connection.signed_in = True
    assert service.request("alpha", "provider/configure", {"model": REQUEST["model"]})["ok"]
    assert service.request("alpha", "provider/test", {})["states"]["execution_permitted"]
    try:
        yield service, connection, knowledge
    finally:
        service.close()


def test_game_studio_all_to_all_round_trips_through_editor_and_preview(studio):
    service, connection, knowledge = studio
    source = Path(__file__).resolve().parents[3] / "templates/game-dev-studio"
    shutil.copytree(source / "knowledge", knowledge, dirs_exist_ok=True)
    roles = yaml.safe_load((source / "template.yaml").read_text(encoding="utf-8"))["active_roles"]
    assert len(roles) == 7
    (knowledge.parent / "org.yaml").write_text(
        yaml.safe_dump({"id": "alpha", "name": "Studio", "active_roles": roles}), encoding="utf-8",
    )
    connection.suggestion = suggestion(roles)
    connection.suggestion["steps"][0]["required_policy_ids"] = ["policy-secrets"]
    response = service.request("alpha", "draft", REQUEST)
    assert response["ok"], response
    _, inputs, schema = connection.calls[-1]
    assert set(inputs["knowledge_ids"]) == {"roles", "policies"}
    assert set(inputs["knowledge_ids"]["roles"]) == set(roles)
    assert set(schema["required"]) == {"summary", "guidance", "steps", "channels"}
    assert "artifact_markdown" not in schema["properties"]
    assert set(schema["$defs"]["Step"]["properties"]["role_id"]["enum"]) == set(roles)
    assert not schema["additionalProperties"]
    assert all(not section["additionalProperties"] for section in schema["$defs"].values())
    draft = response["draft"]
    fields = {k: draft[k] for k in ("target_id", "artifact_markdown")}
    assert fields["target_id"] == REQUEST["target_id"]
    editor = workflow_draft(knowledge, fields)
    assert workflow_draft(knowledge, {**fields, "draft": editor["draft"]})["ok"]
    checked = preview_proposal(kind="workflow", knowledge_dir=knowledge, **fields)["workflow"]
    assert checked["organization_id"] == "alpha"
    assert checked["workflow_id"] == REQUEST["target_id"]
    assert checked["completion"] == {"hook_id": "none", "require_all_steps_accepted": True}
    assert [step["role_id"] for step in checked["steps"]] == roles
    assert all(step["exclusive_paths"] == [] for step in checked["steps"])
    assert checked["steps"][0]["required_policy_ids"] == ["policy-secrets"]
    assert checked["communication"]["default"] == "deny"
    edges = checked["communication"]["edges"]
    assert len(edges) == 42
    assert all(edge["from_step_id"] != edge["to_step_id"] for edge in edges)
    assert not (knowledge / "workflows" / "studio-collaboration.md").exists()


def test_direction_is_explicit_and_special_characters_survive_yaml(studio):
    service, connection, knowledge = studio
    plan = suggestion(["role-studio"] * 2)
    plan["steps"][0]["output_contract"] = "Design: #1\n---\nowner: draft"
    plan["channels"] = [{"senders": ["step-0"], "recipients": ["step-1"], "kinds": ["question"]}]
    connection.suggestion = plan
    draft = service.request("alpha", "draft", REQUEST)["draft"]
    result = workflow_draft(knowledge, {k: draft[k] for k in ("target_id", "artifact_markdown")})
    assert result["draft"]["steps"][0]["output_contract"] == plan["steps"][0]["output_contract"]
    assert result["draft"]["communication"]["edges"] == [{
        "from_step_id": "step-0", "to_step_id": "step-1", "kinds": ["question"],
        "max_rounds": 2, "max_body_bytes": 4096,
    }]


@pytest.mark.parametrize("bad", [
    {"role_id": "role-disabled"}, {"required_policy_ids": ["policy-unknown"]},
    {"exclusive_paths": ["*"]}, {"step_id": "step-1"}, {"role_id": 10},
])
def test_refusals_are_safe_and_preserve_probe_for_explicit_retry(studio, bad):
    service, connection, knowledge = studio
    (knowledge / "disabled.md").write_text(document({"id": "role-disabled", "type": "role"}), encoding="utf8")
    plan = suggestion(["role-studio"] * 2)
    plan["steps"][0].update(bad)
    for malformed in (
        plan, {"artifact_markdown": "arbitrary model text", "summary": "ignore"},
        {**suggestion(["role-studio"]), "organization_id": "beta"},
        {**suggestion(["role-studio"]), "channels": [
            {"senders": ["step-0"], "recipients": ["unknown"], "kinds": ["question"]},
        ]},
    ):
        connection.suggestion = malformed
        count = len(connection.calls)
        assert service.request("alpha", "draft", REQUEST) == {"ok": False, "error": "REFUSE_WORKFLOW_DRAFT"}
        assert len(connection.calls) == count + 1
        assert service.request("alpha", "provider/status", {})["states"]["execution_permitted"]
    connection.suggestion = suggestion(["role-studio"])
    assert service.request("alpha", "draft", REQUEST)["ok"]
    assert not (knowledge / "workflows").exists()


def test_empty_org_does_not_send_the_prompt(studio):
    service, connection, knowledge = studio
    (knowledge.parent / "org.yaml").write_text("id: alpha\nname: Alpha\nactive_roles: []\n", encoding="utf8")
    assert service.request("alpha", "draft", REQUEST) == {"ok": False, "error": "REFUSE_WORKFLOW_ROLES"}
    assert not any(call[0] == "draft" for call in connection.calls)


def test_future_references_stay_local_and_redaction_preserves_output_types(studio):
    service, connection, knowledge = studio
    future = {"effective_from": "2999-01-01"}
    (knowledge / "future.md").write_text(
        document({"id": "policy-future", "type": "policy", **future}), encoding="utf8",
    )
    connection.suggestion = suggestion(["role-studio"])
    secret_like = "sk-" + "x" * 20
    connection.suggestion["steps"][0]["output_contract"] = secret_like + " report"
    draft = service.request("alpha", "draft", REQUEST)["draft"]
    assert "policy-future" not in json.dumps(connection.calls[-1])
    assert secret_like not in json.dumps(draft)
    editor = workflow_draft(knowledge, {k: draft[k] for k in ("target_id", "artifact_markdown")})
    assert editor["draft"]["steps"][0]["output_contract"] == "[REDACTED] report"
    (knowledge / "role-studio.md").write_text(
        document({"id": "role-studio", "type": "role", **future}), encoding="utf8",
    )
    calls = len(connection.calls)
    assert service.request("alpha", "draft", REQUEST) == {"ok": False, "error": "REFUSE_WORKFLOW_ROLES"}
    assert len(connection.calls) == calls
