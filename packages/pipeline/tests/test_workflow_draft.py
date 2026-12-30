from __future__ import annotations

from copy import deepcopy

import pytest
import yaml

from pipeline.workflow_draft import validate_candidate, workflow_draft


ARTIFACT = """---
id: managed-draft
workflow_id: managed-draft
type: workflow
source: test-source  # preserve metadata text
owner: test-owner
confidence: 0.9
effective_from: 2025-01-01
schema_version: 2
active: true
steps:
- step_id: build
  role_id: role-worker
  required_policy_ids: [policy-current]
  exclusive_paths: [src/]
  output_contract: patch-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 2
  x-step: {enabled: true}
  workers:
  - id: worker-a
    assigned_paths: [src/]
    x-worker: [custom-setting]
- step_id: test
  role_id: role-worker
  required_policy_ids: []
  exclusive_paths: []
  output_contract: test-v1
  required_checks: []
  attempt_limit: 1
# Keep this comment between sections.
communication:
  default: deny
  edges:
  - from_step_id: build
    to_step_id: test
    kinds: [question]
    max_rounds: 1
    max_body_bytes: 512
    x-edge: keep
  x-communication: keep
budgets:
  max_corrective_retries_per_edge: 2
  max_rejection_events: 4
  max_transport_retries: 1
  x-budget: keep
completion: {hook_id: none, require_all_steps_accepted: true} # preserve
x-metadata:
  key: |-
    Raw
    metadata
---

  **Markdown body**

---
End with trailing spaces\x20\x20
"""


@pytest.fixture
def scoped_knowledge(tmp_path):
    organization = tmp_path / "org"
    organization.mkdir()
    (organization / "org.yaml").write_text(
        "id: studio-test\nname: Studio Test\nactive_roles: [role-worker]\n"
        "excluded_ids: [policy-excluded]\n",
        encoding="utf-8",
    )
    knowledge = organization / "knowledge"
    knowledge.mkdir()
    for doc_type, doc_id, effective in (
        ("role", "role-worker", "2025-01-01"),
        ("role", "role-disabled", "2025-01-01"),
        ("policy", "policy-current", "2025-01-01"),
        ("policy", "policy-excluded", "2025-01-01"),
        ("policy", "policy-future", "2999-01-01"),
    ):
        (knowledge / f"{doc_id}.md").write_text(
            f"---\nid: {doc_id}\ntype: {doc_type}\neffective_from: {effective}\n---\n",
            encoding="utf-8",
        )
    other = tmp_path / "sibling"
    other.mkdir()
    (other / "policy-sibling.md").write_text(
        "---\nid: policy-sibling\ntype: policy\neffective_from: 2025-01-01\n---\n",
        encoding="utf-8",
    )
    return knowledge


def _payload(markdown=ARTIFACT, **kwargs):
    return {"target_id": "managed-draft", "artifact_markdown": markdown, **kwargs}


SESSION = """---
id: settlement-local
type: workflow
source: studio  # Keep these comments
owner: team
confidence: 0.9
effective_from: 2025-01-01
steps: [role-worker]
# Keep this metadata
description: Local planning
---

Preserve the brief.
"""


def test_session_editor_round_trip_and_mode_are_independent_of_name(scoped_knowledge):
    markdown = SESSION.replace("\n", "\r\n")
    request = {"target_id": "settlement-local", "artifact_markdown": markdown}
    opened = workflow_draft(scoped_knowledge, request)
    assert opened["mode"] == "session" and opened["draft"] == {"steps": ["role-worker"]}
    assert opened["fixed_order"] is False
    assert workflow_draft(scoped_knowledge, dict(request, draft=opened["draft"])) == opened
    repeated = {"steps": ["role-worker", "role-worker"]}
    updated = workflow_draft(scoped_knowledge, dict(request, draft=repeated))["artifact_markdown"]
    assert updated == markdown.replace("steps: [role-worker]", "steps:\r\n- role-worker\r\n- role-worker")
    managed = dict(request, artifact_markdown=ARTIFACT.replace("managed-draft", "settlement-local"))
    assert workflow_draft(scoped_knowledge, managed)["draft"]["steps"][0]["role_id"] == "role-worker"
    with pytest.raises(ValueError, match="require schema_version 2"):
        validate_candidate(scoped_knowledge, _frontmatter(SESSION))


@pytest.mark.parametrize("draft", [
    {"steps": []}, {"steps": [""]}, {"steps": ["role-disabled"]}, {"steps": ["role-unknown"]},
    {"steps": [{"role_id": "role-worker"}]}, {"steps": ["role-worker"], "budgets": {}},
])
def test_session_editor_requires_active_ordered_roles(scoped_knowledge, draft):
    request = {"target_id": "settlement-local", "artifact_markdown": SESSION.replace("[role-worker]", "[]")}
    assert workflow_draft(scoped_knowledge, request)["draft"] == {"steps": []}
    with pytest.raises(ValueError):
        workflow_draft(scoped_knowledge, dict(request, draft=draft))


@pytest.mark.parametrize("field", ["schema_version: null", "schema_version: 1", "communication: {}",
                                   "budgets: {}", "completion: {}", "organization_id: different"])
def test_session_draft_rejects_mixed_modes_and_wrong_org(scoped_knowledge, field):
    with pytest.raises(ValueError):
        workflow_draft(scoped_knowledge, {"target_id": "settlement-local",
                                          "artifact_markdown": SESSION.replace("steps:", field + "\nsteps:")})


def test_game_delivery_checks_fixed_order_and_optional_specialist_grants(scoped_knowledge):
    from pipeline.session_hook import STUDIO_STEPS

    manifest = scoped_knowledge.parent / "org.yaml"
    manifest.write_text(yaml.safe_dump({
        "id": "studio-test", "name": "Games", "default_workflow": "game-delivery",
        "template": {"id": "game-dev-studio", "version": "1", "git_sha": "a" * 40},
        "active_roles": [*STUDIO_STEPS, "role-worker", "role-disabled"],
        "teams": [{"id": "games", "name": "Games", "workflow_ids": ["game-delivery"],
                   "role_ids": [*STUDIO_STEPS, "role-worker"]}],
    }), encoding="utf-8")
    for role in STUDIO_STEPS:
        (scoped_knowledge / f"{role}.md").write_text(
            f"---\nid: {role}\ntype: role\neffective_from: 2025-01-01\n---\n", encoding="utf-8")

    def apply(steps, **fields):
        source = dict(_frontmatter(SESSION), id="game-delivery", steps=steps, **fields)
        return workflow_draft(scoped_knowledge, {
            "target_id": "game-delivery", "artifact_markdown": "---\n" + yaml.safe_dump(source) + "---\n",
            "draft": {"steps": steps},
        })

    assert apply(STUDIO_STEPS)["fixed_order"] is True
    assert apply(STUDIO_STEPS, ticket_roles={"role-worker": ["Art/Models/"]})["ok"]
    with pytest.raises(ValueError, match="seven steps"):
        apply(STUDIO_STEPS[::-1])
    for tickets in ([], {"role-worker": []}, {"role-disabled": ["Art/"]},
                    {"role-worker": ["Art/model.blend"]}, {"role-worker": ["../Art/"]}):
        with pytest.raises(ValueError):
            apply(STUDIO_STEPS, ticket_roles=tickets)


def _frontmatter(markdown):
    return yaml.safe_load(markdown.split("---", 2)[1])


def test_round_trip_preserves_raw_fields_body_and_files(scoped_knowledge):
    markdown = ARTIFACT.replace("\n", "\r\n")
    root = scoped_knowledge.parent.parent
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    opened = workflow_draft(scoped_knowledge, _payload(markdown))
    assert opened["ok"] is True
    assert opened["artifact_markdown"] == markdown
    assert opened["roles"] == ["role-worker"]
    assert opened["policies"] == ["policy-current"]
    assert workflow_draft(scoped_knowledge, _payload(markdown, draft=opened["draft"])) == opened

    draft = deepcopy(opened["draft"])
    draft["steps"][0]["attempt_limit"] = 3
    updated = workflow_draft(scoped_knowledge, _payload(markdown, draft=draft))
    serialized = updated["artifact_markdown"]
    assert updated["draft"] == draft
    assert serialized.split("steps:", 1)[0] == markdown.split("steps:", 1)[0]
    assert serialized.split("# Keep this comment", 1)[1] == markdown.split("# Keep this comment", 1)[1]
    expected = _frontmatter(markdown)
    expected["steps"][0]["attempt_limit"] = 3
    assert _frontmatter(serialized) == expected
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_repairs_semantic_errors_and_inserts_missing_section(scoped_knowledge):
    markdown = ARTIFACT.replace("role_id: role-worker", "role_id: role-disabled", 1)
    markdown = markdown.replace("  max_rounds: 1", "  max_rounds: 0")
    start = markdown.index("budgets:")
    end = markdown.index("completion:")
    markdown = markdown[:start] + markdown[end:]
    opened = workflow_draft(scoped_knowledge, _payload(markdown))
    draft = opened["draft"]
    assert draft["steps"][0]["role_id"] == "role-disabled"
    assert draft["communication"]["edges"][0]["max_rounds"] == 0
    assert draft["budgets"] == {}
    with pytest.raises(ValueError, match="active role in this organization"):
        workflow_draft(scoped_knowledge, _payload(markdown, draft=draft))
    draft["steps"][0]["role_id"] = "role-worker"
    draft["communication"]["edges"][0]["max_rounds"] = 1
    draft["budgets"] = _frontmatter(ARTIFACT)["budgets"]
    updated = workflow_draft(scoped_knowledge, _payload(markdown, draft=draft))
    assert _frontmatter(updated["artifact_markdown"]) == _frontmatter(ARTIFACT)


def test_implicit_communication_defaults_are_available_without_rewriting_yaml(scoped_knowledge):
    start = ARTIFACT.index("communication:")
    end = ARTIFACT.index("budgets:")
    markdown = ARTIFACT[:start] + "communication: {x-communication: keep}\n" + ARTIFACT[end:]
    opened = workflow_draft(scoped_knowledge, _payload(markdown))
    assert opened["draft"]["communication"] == {"default": "deny", "edges": [], "x-communication": "keep"}
    applied = workflow_draft(scoped_knowledge, _payload(markdown, draft=opened["draft"]))
    assert applied["artifact_markdown"] == markdown


@pytest.mark.parametrize("policy_id", ["policy-excluded", "policy-future", "policy-sibling"])
def test_rejects_policy_outside_current_org_catalog(scoped_knowledge, policy_id):
    draft = workflow_draft(scoped_knowledge, _payload())["draft"]
    draft["steps"][0]["required_policy_ids"] = [policy_id]
    with pytest.raises(ValueError, match="active policies in this organization"):
        workflow_draft(scoped_knowledge, _payload(draft=draft))


@pytest.mark.parametrize(
    ("artifact", "error"),
    [
        (ARTIFACT.replace("workflow_id: managed-draft", "workflow_id: other"), "must match target_id"),
        (ARTIFACT.replace("schema_version: 2", "schema_version: 2.0"), "require schema_version 2"),
        (ARTIFACT.replace("schema_version: 2", "schema_version: 2\norganization_id: default"), "selected organization"),
        (ARTIFACT.replace("type: workflow", "type: workflow\ntype: workflow"), "Duplicate YAML key"),
        (ARTIFACT.replace("attempt_limit: 2", "attempt_limit: 2\n  attempt_limit: 3"), "Duplicate YAML key"),
        (ARTIFACT.replace("x-worker: [custom-setting]", "x-worker: &setting [custom-setting]"), "anchors and aliases"),
        (ARTIFACT.replace("default: deny", "default: allow"), "Set communication.default to deny"),
        (ARTIFACT.replace("kinds: [question]", "kinds: question"), r"edges\[0\]\.kinds"),
        (ARTIFACT.replace("x-step: {enabled: true}", "x-step: {enabled: 9007199254740993}"), "JSON-compatible"),
        (ARTIFACT.replace("x-step: {enabled: true}", "x-step: {enabled: 1.0}"), "JSON-compatible"),
    ],
)
def test_rejects_unsupported_or_mismatched_draft(scoped_knowledge, artifact, error):
    with pytest.raises(ValueError, match=error):
        workflow_draft(scoped_knowledge, _payload(artifact))


def test_draft_and_shared_validator_refuse_runtime_invalid_feature_gates(scoped_knowledge):
    workflow_id = "feature-delivery-v2"
    markdown = ARTIFACT.replace("managed-draft", workflow_id)
    payload = {"artifact_markdown": markdown, "target_id": workflow_id}
    loaded = workflow_draft(scoped_knowledge, payload)
    with pytest.raises(ValueError, match="ordered planning, implementation and gate stages"):
        workflow_draft(scoped_knowledge, dict(payload, draft=loaded["draft"]))
    with pytest.raises(ValueError, match="ordered planning, implementation and gate stages"):
        validate_candidate(scoped_knowledge, _frontmatter(markdown))


def test_shared_validator_keeps_raw_frontmatter_and_returns_normalized_spec(scoped_knowledge):
    frontmatter = _frontmatter(ARTIFACT)
    original = deepcopy(frontmatter)
    spec = validate_candidate(scoped_knowledge, frontmatter)
    assert spec["workflow_id"] == "managed-draft"
    assert spec["organization_id"] == "studio-test"
    assert "x-step" not in spec["steps"][0]
    assert frontmatter == original


@pytest.mark.parametrize("failure, expected", [
    ("unassigned", "outside the step"),
    ("elapsed", "message time limit"),
])
def test_draft_reuses_engine_execution_constraints(scoped_knowledge, failure, expected):
    payload = _payload()
    draft = workflow_draft(scoped_knowledge, payload)["draft"]
    if failure == "unassigned":
        draft["steps"][0]["exclusive_paths"] = []
    else:
        draft["communication"]["edges"][0]["max_elapsed_seconds"] = 0
    with pytest.raises(ValueError, match=expected):
        workflow_draft(scoped_knowledge, {**payload, "draft": draft})
