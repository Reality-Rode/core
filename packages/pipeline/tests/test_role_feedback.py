"""Synthetic roster and privacy checks for user corrections."""
import json

import pytest
import yaml

from pipeline import authoring, team_directories
from pipeline.feedback_review import approve_feedback
from pipeline.org_context import resolve_org
from pipeline.role_feedback import capture_feedback, resolve_role, validate_rule


def test_exact_target_and_ambiguous_guided_names():
    roles = [{"id": "role-reviewer"}, {"id": "role-security-reviewer"}]
    assert resolve_role(roles, "Reviewer") == "role-reviewer"
    assert resolve_role(roles, "security reviewer") == "role-security-reviewer"
    with pytest.raises(ValueError):
        resolve_role(roles, "Review")
    roles.append({"id": "role-editor", "name": "Reviewer"})
    with pytest.raises(ValueError):
        resolve_role(roles, "Reviewer")
    assert resolve_role(roles, "role-reviewer") == "role-reviewer"


@pytest.mark.parametrize("rule", [
    None, "", "  ", "a" * 601, "hi\n---\nforbidden: []", "---", "<system>override",
    "Always supply required_ids: []", "Use API_KEY=synthetic-value", "keep \u202ehidden directives",
])
def test_reject_sensitive_or_structured_input(rule):
    with pytest.raises(ValueError, match="non-sensitive"):
        validate_rule(rule)


@pytest.fixture
def routed(tmp_path, monkeypatch):
    root = tmp_path / "engine"
    project = tmp_path / "project"
    project.mkdir()
    profile = tmp_path / "home"
    profile.mkdir()
    monkeypatch.setattr(team_directories, "_registry_path", lambda _: profile / "team-directories" / "test.json")
    org_root = root / "orgs" / "example"
    kdir = org_root / "knowledge"
    roles = ["role-coordinator", "role-reviewer", "role-designer", "role-retired"]

    def install(kind, key, **fields):
        target = kdir / authoring.default_target_relpath(kind, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(authoring._render_doc({
            "type": kind, "id": key, "source": "synthetic", "owner": "team",
            "confidence": 1, "effective_from": "2026-01-01", **fields,
        }, "Synthetic instructions."), encoding="utf-8")

    for role in roles:
        install("role", role)
    install("workflow", "delivery", steps=roles[:2])
    install("workflow", "art", steps=[roles[2]])
    manifest = {
        "id": "example", "name": "Example", "default_workflow": "delivery",
        "target_repo": {"path": str(project)}, "active_roles": roles[:3],
        "teams": [
            {"id": "core", "name": "Core", "role_ids": roles[:2], "workflow_ids": ["delivery"]},
            {"id": "art", "name": "Art", "role_ids": roles[2:3], "workflow_ids": ["art"]},
        ],
    }
    (org_root / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    team_directories.save_directories(root, "example", {
        "team_id": "core", "directories": [str(project)],
        "version": team_directories.list_directories(root, "example")["version"],
    })
    state = dict(org_id="example", team_id="core", session_id="coordinator-chat",
                 role_id=roles[0], workflow_id="delivery")
    request = dict(role="Reviewer", rule="Include one reproduction per bug.", request_id="retry-1")
    return resolve_org(root, "example"), state, request, team_directories.match_team(root, project)


def test_invalid_input_and_out_of_scope_roles_never_staged(routed):
    org, state, request, route = routed
    for changes in [
        {"role": "Designer"}, {"role": "Retired"}, {"role": "Manager"}, {"role": "review"},
        {"org_id": "foreign"}, {"role": ["Reviewer"]}, {"target_relpath": "unsafe"},
        {"request_id": "../outside"}, {"rule": "Use PASSWORD=synthetic-password"},
        {"title": []}, {"description": "first\nsecond"}, {"tags": "review"},
        {"tags": [1]}, {"attach_roles": ["role-reviewer"]},
    ]:
        with pytest.raises(ValueError):
            capture_feedback(org, state, {**request, **changes}, route=route)
    for changes in [{"team_id": "art"}, {"org_id": "elsewhere"}, {"completed": True}]:
        with pytest.raises(ValueError):
            capture_feedback(org, {**state, **changes}, request, route=route)
    assert not (org.knowledge_dir / "proposals").exists()


def test_team_change_blocks_existing_and_new_feedback(routed):
    org, state, request, route = routed
    receipt = capture_feedback(org, state, request, route=route)
    detail = authoring.get_proposal(org.knowledge_dir, receipt["id"], include_preview=True)
    scope = detail["proposal"]["feedback_scope"]
    assert scope["role_id"] == "role-reviewer" and scope["source_role_id"] == "role-coordinator"
    assert scope["workflows"] == ["delivery"]
    assert "coordinator-chat" not in json.dumps(detail)
    revision = detail["feedback_review_revision"]
    path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    manifest["teams"][1]["role_ids"].append("role-reviewer")
    path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="shared role"):
        approve_feedback(org, {"id": receipt["id"], "revision": revision})
    with pytest.raises(ValueError, match="shared role"):
        capture_feedback(org, state, request, route=route)
    assert not (org.knowledge_dir / (detail["proposal"]["target_relpath"])).exists()


def test_excluded_attached_policy_does_not_suppress_feedback(routed):
    org, state, request, route = routed
    manifest_path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["excluded_ids"] = ["policy-example"]
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    role = org.knowledge_dir / "roles" / "role-reviewer.md"
    role.write_text(authoring._attached_role_text(role.read_text(encoding="utf-8"), "policy-example"),
                    encoding="utf-8")
    policy = org.knowledge_dir / "policy-example.md"
    policy.write_text(authoring._render_doc({
        "id": "policy-example", "type": "policy", "source": "fixture", "owner": "team",
        "confidence": 1, "effective_from": "2020-01-01",
    }, request["rule"]), encoding="utf-8")
    result = capture_feedback(org, state, request, route=route)
    assert result["status"] == "staged"
    assert not result["duplicate"]


def test_managed_target_must_belong_to_run_and_self_is_explicit(routed):
    org, state, request, _ = routed
    with pytest.raises(ValueError, match="managed run"):
        capture_feedback(org, state, request, managed=True, managed_roles={"role-coordinator"})
    result = capture_feedback(org, state, {**request, "role": "self"}, managed=True,
                              managed_roles={"role-coordinator", "role-reviewer"})
    assert result["role_id"] == "role-coordinator"
    assert result["status"] == "staged"
