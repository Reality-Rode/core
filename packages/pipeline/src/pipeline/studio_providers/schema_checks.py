"""Check each structured response format with synthetic data before user content."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy

from .base import GenerationProvider, ModelChoice


def _sample(schema: dict) -> tuple[dict, dict]:
    fields = schema["properties"].keys()
    if fields == {"summary", "artifact_markdown"}:
        return schema, {"summary": "Test", "artifact_markdown": "Sample document."}
    if fields == {"team_name", "workflow", "roles", "policies"}:
        return schema, {
            "team_name": "Sample",
            "workflow": {"id": "workflow-test", "name": "Test", "steps": ["role-test"], "channels": []},
            "roles": [{"id": "role-test", "name": "Test", "instructions": "Review.",
                       "output_contract": "Report.", "required_ids": ["policy-test"],
                       "tags": ["test"], "allowed_tags": []}],
            "policies": [{"id": "policy-test", "name": "Test", "body": "Check.", "tags": ["test"]}],
        }
    if fields == {"scenarios"}:
        return schema, {"scenarios": [
            {"id": focus, "focus": focus, "title": focus, "situation": "Test", "trigger": "Check",
             "choices": [{"label": "Yes", "preference": "Confirm", "next": "quality"},
                         {"label": "No", "preference": "Review", "next": "priority"}]}
            for focus in ("judgment", "exception", "handoff", "quality")
        ]}
    if fields == {"steps", "channels", "guidance", "summary"}:
        # Organization IDs can occur in the enum constraints, even with a synthetic prompt.
        safe = deepcopy(schema)
        step = safe["$defs"]["Step"]["properties"]
        for part, prefix in ((step["role_id"], "role"), (step["required_policy_ids"]["items"], "policy")):
            if "enum" in part:
                part["enum"] = [f"{prefix}-test-{index}" for index in range(len(part["enum"]))]
        return safe, {
            "steps": [{"step_id": "check", "role_id": "role-test-0",
                       "required_policy_ids": [], "output_contract": "Report."}],
            "channels": [], "guidance": "Check.", "summary": "Test",
        }
    raise ValueError("REFUSE_TURN_INPUT")


def check_schema(client: GenerationProvider, item: ModelChoice, schema: dict) -> None:
    key = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).digest()
    if key in item.checked_schemas:
        return
    sample_schema, sample = _sample(schema)

    def validate(candidate: dict) -> dict:
        if candidate != sample:
            raise ValueError("REFUSE_RESULT")
        return {"ok": True}

    client.run_turn(
        model=item.model, expected_revision=item.revision,
        role_pack="Return the supplied sample JSON object exactly as given. Do not use tools.",
        task_input=json.dumps(sample, separators=(",", ":")), output_schema=sample_schema,
        validate_result=validate, timeout_seconds=60,
    )
    if client.revision != item.revision:
        raise ValueError("REFUSE_ACCOUNT_CHANGED")
    item.checked_schemas.add(key)
