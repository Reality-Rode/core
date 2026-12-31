"""Regression checks for the dashboard's organization-scoped team map."""

import json
from pathlib import Path
import shutil

import pytest

from pipeline.team_maps import build_team_map, build_template_map


ROOT = Path(__file__).resolve().parents[3]


def _knowledge_doc(root: Path, path: str, metadata: str, body: str = "Example responsibility.") -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"---\n{metadata}\n---\n\n{body}\n", encoding="utf-8")


def test_base_template_workflows_project_legacy_and_managed_contracts():
    team = build_team_map(ROOT / "templates" / "base-software-dev" / "knowledge")
    assert set(team) == {"roles", "policies", "workflows"}
    legacy, managed = team["workflows"]
    assert legacy["id"] == "feature-delivery"
    assert [step["role"] for step in legacy["steps"]] == [
        "role-planner", "role-coordinator", "role-implementer", "role-tester", "role-reviewer", "role-security-reviewer",
    ]
    assert all(step["id"] == step["role"] and step["attempts"] is None for step in legacy["steps"])
    assert legacy["returns"] == [
        {"from": "role-tester", "to": "role-implementer"},
        {"from": "role-reviewer", "to": "role-implementer"},
        {"from": "role-security-reviewer", "to": "role-implementer"},
    ]
    assert "pr-changelist" in legacy["completion"]
    assert legacy["monitor"] == ""
    assert legacy["communication"] is None
    assert managed["id"] == "feature-delivery-v2"
    assert managed["returns"] == []
    assert managed["communication"] == [
        {"from": "implement", "to": "test", "kinds": ["question", "answer", "feedback"],
         "max_rounds": 4, "max_body_bytes": 4096},
        {"from": "test", "to": "implement", "kinds": ["question", "answer", "feedback"],
         "max_rounds": 4, "max_body_bytes": 4096},
        {"from": "implement", "to": "review", "kinds": ["question", "answer", "feedback"],
         "max_rounds": 4, "max_body_bytes": 4096},
        {"from": "review", "to": "implement", "kinds": ["question", "answer", "feedback"],
         "max_rounds": 4, "max_body_bytes": 4096},
    ]
    assert "exact submission" in managed["recovery"] and "its author" in managed["recovery"]
    assert "2 corrective retries" in managed["recovery"] and "6 rejection events" in managed["recovery"]
    assert "acceptance of every step" in managed["completion"]
    assert managed["steps"][-1] == {
        "id": "security-review", "role": "role-security-reviewer", "checks": ["trusted-security"],
        "policies": ["policy-auth", "policy-secrets", "policy-destructive-ops"],
        "output": "security-review-v1", "attempts": 3,
    }
    implementer = next(role for role in team["roles"] if role["id"] == "role-implementer")
    assert "policy-auth" in implementer["policies"]
    assert "note-eval-on-dashboard" not in implementer["policies"]
    assert "exclusive_paths" not in json.dumps(team)


@pytest.mark.parametrize("edges, expected", [
    (None, []),
    ("", []),
    ("  - from_step_id: implement\n    to_step_id: test\n    kinds: [question]\n    max_rounds: 2\n    max_body_bytes: 128\n",
     [{"from": "implement", "to": "test", "kinds": ["question"], "max_rounds": 2, "max_body_bytes": 128}]),
])
def test_managed_communication_projection_preserves_direction_and_deny_default(tmp_path, edges, expected):
    kdir = tmp_path / "knowledge"
    shutil.copytree(ROOT / "templates" / "base-software-dev" / "knowledge", kdir)
    workflow = kdir / "workflows" / "feature-delivery-v2.md"
    text = workflow.read_text(encoding="utf-8")
    start = text.index("communication:\n")
    end = text.index("budgets:\n", start)
    edge_yaml = "communication:\n  default: deny\n  edges: []\n" if not edges else (
        "communication:\n  default: deny\n  edges:\n" + edges
    )
    if edges is None:
        edge_yaml = "communication:\n  default: deny\n"
    workflow.write_text(text[:start] + edge_yaml + text[end:], encoding="utf-8")
    managed = next(flow for flow in build_team_map(kdir)["workflows"] if flow["id"] == "feature-delivery-v2")
    assert managed["communication"] == expected


def test_studio_template_workflow_uses_only_its_own_roles_and_returns():
    template = ROOT / "templates" / "game-dev-studio"
    team = build_template_map(template)
    studio, collaborative = team["workflows"]
    assert build_team_map(template / "knowledge")["workflows"] == [studio]
    assert collaborative["preview_only"] is True
    assert studio["id"] == "game-delivery"
    assert [step["id"] for step in studio["steps"]] == [
        "role-producer", "role-game-designer", "role-gameplay-engineer", "role-ui-effects-artist",
        "role-qa-tester", "role-reviewer", "role-security-reviewer",
    ]
    assert studio["returns"] == [
        {"from": "role-qa-tester", "to": "role-producer"},
        {"from": "role-reviewer", "to": "role-producer"},
        {"from": "role-security-reviewer", "to": "role-producer"},
    ]
    assert "human director's playtest and decision" in studio["guidance"]
    assert collaborative["id"] == "game-delivery-collaborative"
    assert [step["id"] for step in collaborative["steps"]] == [
        "producer", "game-designer", "gameplay-engineer", "ui-effects-artist",
        "qa-tester", "reviewer", "security-reviewer",
    ]
    assert [step["role"] for step in collaborative["steps"]] == [
        "role-producer", "role-game-designer", "role-gameplay-engineer", "role-ui-effects-artist",
        "role-qa-tester", "role-reviewer", "role-security-reviewer",
    ]
    assert collaborative["returns"] == []
    assert len(collaborative["communication"]) == 42
    expected_edges = {
        (source, target)
        for source in [step["id"] for step in collaborative["steps"]]
        for target in [step["id"] for step in collaborative["steps"]]
        if source != target
    }
    assert {(edge["from"], edge["to"]) for edge in collaborative["communication"]} == expected_edges
    assert all(edge["kinds"] == ["question", "answer", "feedback"]
               and edge["max_rounds"] == 4 and edge["max_body_bytes"] == 4096
               for edge in collaborative["communication"])
    assert {role["id"] for role in team["roles"]} == {step["role"] for step in studio["steps"]}
    assert "policy-studio-authorization" in {policy["id"] for policy in team["policies"]}


def test_named_team_uses_organization_and_active_role_scope(tmp_path):
    kdir = tmp_path / "knowledge"
    shutil.copytree(ROOT / "templates" / "base-software-dev" / "knowledge", kdir)
    managed = kdir / "workflows" / "feature-delivery-v2.md"
    managed.write_text(managed.read_text(encoding="utf-8").replace(
        "type: workflow\n", "type: workflow\norganization_id: local-team\n", 1,
    ), encoding="utf-8")
    _knowledge_doc(kdir, "policy-foreign.md", "id: policy-foreign\ntype: policy\norganization_id: another-team")

    team = build_team_map(kdir, organization_id="local-team")
    assert [flow["id"] for flow in team["workflows"]] == ["feature-delivery", "feature-delivery-v2"]
    assert "policy-foreign" not in {policy["id"] for policy in team["policies"]}
    assert [flow["id"] for flow in build_team_map(kdir)["workflows"]] == ["feature-delivery"]

    narrowed = build_team_map(kdir, organization_id="local-team", active_role_ids={"role-planner"})
    assert [role["id"] for role in narrowed["roles"]] == ["role-planner"]
    assert narrowed["workflows"] == []


def test_projection_skips_inactive_invalid_and_out_of_scope_knowledge(tmp_path):
    kdir = tmp_path / "knowledge"
    _knowledge_doc(kdir, "roles/role-worker.md", (
        "id: role-worker\ntype: role\nowner: private-owner\n"
        "required_ids: [policy-local, policy-old, note-private, policy-neighbor]\n"
        "forbidden: [edit-code]\noutput_contract: 'Report API_KEY=example-fake-private-value'"
    ), "Use **evidence** from [checks](https://internal.invalid/path).\n" + "Long detail. " * 120)
    _knowledge_doc(kdir, "policies/policy-local.md", "id: policy-local\ntype: policy\nsupersedes: policy-old", (
        "Treat inputs carefully. Bearer synthetic-private-bearer-token\n"
        "<!-- comment-marker -->\n```\nprivate-code-block\n```"
    ))
    _knowledge_doc(kdir, "policy-old.md", "id: policy-old\ntype: policy")
    _knowledge_doc(kdir, "policy-future.md", "id: policy-future\ntype: policy\neffective_from: 9999-01-01")
    _knowledge_doc(kdir, "policy-expired.md", "id: policy-expired\ntype: policy\neffective_to: 2000-01-01")
    _knowledge_doc(kdir, "policy-inactive.md", "id: policy-inactive\ntype: policy\nactive: false")
    _knowledge_doc(kdir, "note-private.md", "id: note-private\ntype: procedure", "private note body")
    _knowledge_doc(kdir, "proposals/policy-proposed.md", "id: policy-proposed\ntype: policy")
    _knowledge_doc(tmp_path / "other-org" / "knowledge", "policy-neighbor.md", "id: policy-neighbor\ntype: policy")
    _knowledge_doc(kdir, "roles/role-tester.md", "id: role-tester\ntype: role")
    _knowledge_doc(kdir, "roles/role-invalid.md", "id: role-invalid\ntype: role\nrequired_ids: invalid")
    _knowledge_doc(kdir, "roles/role-broken-yaml.md", "id: role-broken-yaml\ntype: role\nother: [unterminated")
    _knowledge_doc(kdir, "workflows/local.md", (
        "id: local\ntype: workflow\nsteps: [role-worker, role-tester, role-tester]\n"
        "watchdog: {role: role-worker, cadence_turns: 6, token_warn: 10000, token_limit: 20000}"
    ))
    _knowledge_doc(kdir, "workflows/invalid.md", "id: invalid\ntype: workflow\nsteps: [role-nonexistent]")
    _knowledge_doc(kdir, "workflows/invalid-managed.md", "id: invalid-managed\ntype: workflow\nschema_version: 2\nsteps: [role-worker]")

    team = build_team_map(kdir)
    assert [role["id"] for role in team["roles"]] == ["role-tester", "role-worker"]
    worker = team["roles"][1]
    assert worker["policies"] == ["policy-local"]
    assert worker["output"] == "Report API_KEY=[REDACTED]"
    assert worker["responsibility"].startswith("Use evidence from checks.")
    assert len(worker["responsibility"]) <= 400
    assert team["policies"] == [{"id": "policy-local", "summary": "Treat inputs carefully. Bearer [REDACTED]"}]
    local, = team["workflows"]
    assert local["id"] == "local"
    assert [step["id"] for step in local["steps"]] == ["role-worker", "role-tester", "role-tester.3"]
    assert local["returns"] == [
        {"from": "role-tester", "to": "role-worker"}, {"from": "role-tester.3", "to": "role-worker"},
    ]
    assert "every 6 turns" in local["monitor"] and "20,000 tokens" in local["monitor"]
    assert "private-owner" not in json.dumps(team)
    assert "internal.invalid" not in json.dumps(team)


def test_wrapped_synthetic_credential_is_removed_before_truncation(tmp_path):
    _knowledge_doc(tmp_path, "role.md", "id: role-local\ntype: role",
                   "Check the request with Bearer\n  synthetic-only-example and report status.")
    role = build_team_map(tmp_path)["roles"][0]
    assert "synthetic-only-example" not in role["responsibility"]
    assert "Bearer [REDACTED]" in role["responsibility"]


def test_projection_skips_linked_documents_and_directories(tmp_path):
    kdir = tmp_path / "knowledge"
    other = tmp_path / "other"
    _knowledge_doc(kdir, "policy-local.md", "id: policy-local\ntype: policy")
    _knowledge_doc(other, "policy-external.md", "id: policy-external\ntype: policy")
    try:
        (kdir / "linked-file.md").symlink_to(other / "policy-external.md")
        (kdir / "linked-dir").symlink_to(other, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Symbolic link creation is unavailable: {exc}")

    assert [policy["id"] for policy in build_team_map(kdir)["policies"]] == ["policy-local"]
    assert build_team_map(kdir / "linked-dir") == {"roles": [], "policies": [], "workflows": []}


def test_saved_titles_name_every_kind_of_definition(tmp_path):
    common = "source: studio\nowner: team\nconfidence: 0.9\neffective_from: 2026-01-01\n"
    for kind, extra in (("role", ""), ("policy", ""), ("workflow", "steps: [role-x]\n")):
        for suffix, title in (("x", f"title: My {kind}\n"), ("y", "")):
            (tmp_path / f"{kind}-{suffix}.md").write_text(
                f"---\nid: {kind}-{suffix}\ntype: {kind}\n{title}{common}{extra}---\nText.\n", encoding="utf-8")
    result = build_team_map(tmp_path)
    for kind, key in (("role", "roles"), ("policy", "policies"), ("workflow", "workflows")):
        assert {row["id"]: row.get("name") for row in result[key]} == {f"{kind}-x": f"My {kind}", f"{kind}-y": None}
