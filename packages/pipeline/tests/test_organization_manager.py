"""Synthetic project and owner approval tests for organization manager authoring."""

import json
import subprocess

import pytest
import yaml

from pipeline import authoring, manager_session, session_hook, workflow_access
from pipeline.live_catalog import project_team_catalog
from pipeline.org_context import resolve_org
from pipeline.organization_manager import approve_manager_proposal, manager_request
from pipeline.session_hook import STUDIO_STEPS, STUDIO_TEMPLATE, STUDIO_WORKFLOW_ID
from pipeline.team_directories import list_directories, match_team, save_directories
from pipeline.team_setup import add_team_workflow, create_team


def markdown(kind, identifier, body="Guidance.", **fields):
    data = {
        "id": identifier, "type": kind, "source": "synthetic", "owner": "test",
        "confidence": 0.9, "effective_from": "2026-01-01",
        **({} if kind == "workflow" else {"title": f"Test {kind}"}), **fields,
    }
    return "---\n" + yaml.safe_dump(data, sort_keys=False) + "---\n\n" + body + "\n"


def install(knowledge, kind, identifier, **fields):
    path = knowledge / authoring.default_target_relpath(kind, identifier)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown(kind, identifier, **fields), encoding="utf-8")
    return path


@pytest.fixture
def scope(tmp_path, monkeypatch):
    root = tmp_path / "engine"
    project = tmp_path / "app"
    primary = project / "core"
    secondary = project / "client"
    primary.mkdir(parents=True)
    secondary.mkdir()
    profile = tmp_path / "home" / ".reality-rode"
    profile.parent.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)

    org_root = root / "orgs" / "sample"
    knowledge = org_root / "knowledge"
    app_role = "role-engineer"
    watcher = "role-private"
    manifest = dict(
        id="sample", name="Sample", target_repo={"path": str(project)}, default_workflow="delivery",
        active_roles=[app_role, watcher], teams=[
            {"id": "core", "name": "Core", "role_ids": [app_role], "workflow_ids": ["delivery"]},
            {"id": "client", "name": "Client", "role_ids": [watcher], "workflow_ids": ["client-flow"]},
        ],
        shared_policies=[{"id": "policy-pinned", "version": "1", "mode": "mandatory"}],
    )
    install(knowledge, "policy", "policy-pinned")
    install(knowledge, "policy", "policy-client", body="Private client guidance.")
    install(knowledge, "role", app_role, required_ids=["policy-pinned"], forbidden=["send-release"])
    install(knowledge, "role", watcher, required_ids=["policy-client"])
    install(knowledge, "workflow", "delivery", steps=[app_role])
    install(knowledge, "workflow", "client-flow", steps=[watcher])
    (org_root / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")

    for team, directory in (("core", primary), ("client", secondary)):
        save_directories(root, "sample", {
            "team_id": team, "directories": [str(directory)],
            "version": list_directories(root, "sample")["version"],
        })
    org = resolve_org(root, "sample")
    route = match_team(root, primary)
    return org, route, secondary


def issue(scope, operation, **payload):
    org, route, _ = scope
    return manager_request(org, route, "sample-session", operation, payload)


def stage(scope, kind, identifier, **frontmatter):
    return issue(scope, "stage", kind=kind, target_id=identifier, artifact_markdown=markdown(
        kind, identifier, **frontmatter
    ))["proposal"]["id"]


def approve(org, proposal):
    detail = authoring.get_proposal(org.knowledge_dir, proposal, include_preview=True)
    assert detail["diffs"]
    return approve_manager_proposal(org, {"id": proposal, "revision": detail["manager_review_revision"]})


@pytest.fixture
def local_team_scope(scope):
    org, route, secondary = scope
    manifest_path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_bytes())
    team = manifest["teams"].pop(0)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    assert create_team(org.code_root, org.org_id, team)["ok"]
    org = resolve_org(org.code_root, org.org_id)
    return org, match_team(org.code_root, route.directory), secondary


def catalog_workflows(org):
    fresh = resolve_org(org.code_root, org.org_id)
    catalog, _ = project_team_catalog(fresh.knowledge_dir, fresh.code_root, fresh, use_default_settings=False)
    return {team["id"]: team["workflow_ids"] for team in catalog["teams"]}


def workflow_fields(target, **frontmatter):
    return {
        "kind": "workflow", "target_id": target,
        "artifact_markdown": markdown("workflow", target, steps=["role-engineer"], **frontmatter),
    }


@pytest.mark.parametrize("owner", ["team", "core"])
def test_owner_approval_assigns_new_workflow_to_local_directory_team(local_team_scope, owner, monkeypatch, capsys):
    org, route, secondary = local_team_scope
    project = org.target_repo_root
    for policy, version in (("policy-pinned", "1"), ("policy-destructive-ops", "1.0.0"), ("policy-secrets", "1.0.0")):
        local_policy = install(org.knowledge_dir, "policy", policy)
        shared_policy = org.code_root / "shared" / "policies" / policy / f"{version}.md"
        shared_policy.parent.mkdir(parents=True)
        shared_policy.write_bytes(local_policy.read_bytes())
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    subprocess.run(
        ["git", "-C", str(project), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "Synthetic fixture"],
        check=True,
    )
    monkeypatch.setattr(session_hook, "find_core_root", lambda: org.code_root)
    monkeypatch.delenv("RR_ORG", raising=False)
    monkeypatch.chdir(route.directory)

    def invoke(*args, expected=0):
        result = session_hook.main(list(args))
        body = json.loads(capsys.readouterr().out)
        assert result == expected, body
        return body

    manager = invoke("admit", "--session", "manager", "--task",
                     "Organization Manager, create a workflow for our team", "--auto-role")
    assert (manager["role_id"], manager["team_id"]) == (manager_session.ROLE_ID, "core")
    target = "promoted-flow"
    payload = json.dumps(workflow_fields(target, source="studio", owner=owner))
    preview = invoke("org-edit", "preview", "--session", "manager", "--request-json", payload)
    staged = invoke("org-edit", "stage", "--session", "manager", "--request-json", payload)
    proposal = staged["proposal"]["id"]
    assert preview["workflow_team_ids"] == staged["workflow_team_ids"] == ["core"]
    draft = authoring.get_proposal(org.knowledge_dir, proposal)["proposal"]
    assert draft["manager_scope"]["assign_workflow"] is True

    def admit_workflow(session, *, expected=0):
        return invoke("admit", "--session", session, "--task", "Implement a feature",
                      "--workflow", target, "--auto-role", expected=expected)

    assert catalog_workflows(org) == {"core": ["delivery"], "client": ["client-flow"]}
    assert "unavailable for the directory team" in admit_workflow("before-approval", expected=1)["error"]
    assert approve(org, proposal)["ok"]
    live = (org.knowledge_dir / "workflows" / f"{target}.md").read_text(encoding="utf-8")
    assert yaml.safe_load(live.split("---", 2)[1])["owner"] == owner
    assert catalog_workflows(org) == {"core": ["delivery", target], "client": ["client-flow"]}
    assert match_team(org.code_root, route.directory).workflow_ids == ("delivery", target)
    approved = admit_workflow("approved-workflow")
    assert (approved["workflow_id"], approved["role_id"]) == (target, "role-engineer")
    monkeypatch.chdir(secondary)
    assert "unavailable for the directory team" in admit_workflow("other-team", expected=1)["error"]


def test_ordinary_studio_workflow_requires_explicit_local_team_assignment(local_team_scope):
    org, route, _ = local_team_scope
    for target in ("studio-unassigned", "studio-assigned"):
        draft = authoring.stage_proposal(knowledge_dir=org.knowledge_dir, org=org, **workflow_fields(target))
        assert authoring.promote_proposal(org.knowledge_dir, draft["proposal"]["id"], org=org)["ok"]
    assert catalog_workflows(org) == {"core": ["delivery"], "client": ["client-flow"]}
    assert add_team_workflow(org.code_root, org.org_id, {"team_id": "core", "workflow_id": "studio-assigned"})["ok"]
    assert match_team(org.code_root, route.directory).workflow_ids == ("delivery", "studio-assigned")
    assert catalog_workflows(org) == {"core": ["delivery", "studio-assigned"], "client": ["client-flow"]}


@pytest.mark.parametrize("derive_roles", [False, True])
def test_manager_workflow_on_manifest_team_stays_unassigned(scope, derive_roles):
    org, route, secondary = scope
    manifest_path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_bytes())
    manifest["teams"][0]["derive_roles"] = derive_roles
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    org = resolve_org(org.code_root, org.org_id)
    scope = org, match_team(org.code_root, route.directory), secondary
    payload = workflow_fields("fixed-roster-flow", owner="team")
    preview = issue(scope, "preview", **payload)
    staged = issue(scope, "stage", **payload)
    proposal = staged["proposal"]["id"]
    assert approve(org, proposal)["ok"]
    assert catalog_workflows(org) == {"core": ["delivery"], "client": ["client-flow"]}
    assert match_team(org.code_root, route.directory).workflow_ids == ("delivery",)
    assert preview["workflow_team_ids"] == staged["workflow_team_ids"] == []


def test_legacy_staged_manager_workflow_can_publish_without_assignment(local_team_scope):
    org, route, _ = local_team_scope
    target = "legacy-staged-flow"
    proposal = stage(local_team_scope, "workflow", target, owner="team", steps=["role-engineer"])
    metadata = org.knowledge_dir / "proposals" / proposal / "proposal.json"
    reviewed = authoring.get_proposal(org.knowledge_dir, proposal, include_preview=True)
    legacy_proposal = json.loads(metadata.read_bytes())
    assert legacy_proposal["manager_scope"].pop("assign_workflow") is True
    metadata.write_text(json.dumps(legacy_proposal), encoding="utf-8")

    with pytest.raises(ValueError, match="Proposal changed"):
        approve_manager_proposal(org, {"id": proposal, "revision": reviewed["manager_review_revision"]})
    assert approve(org, proposal)["ok"]
    assert (org.knowledge_dir / "workflows" / f"{target}.md").is_file()
    assert match_team(org.code_root, route.directory).workflow_ids == ("delivery",)


def test_manager_workflow_approval_rejects_changed_team_eligibility(local_team_scope):
    org, route, _ = local_team_scope
    target = "new-flow"
    proposal = stage(local_team_scope, "workflow", target, owner="team", steps=["role-engineer"])
    reviewed = authoring.get_proposal(org.knowledge_dir, proposal, include_preview=True)
    team_file = org.data_dir / "teams.yaml"
    teams = yaml.safe_load(team_file.read_bytes())
    teams["teams"][0]["derive_roles"] = False
    team_file.write_text(yaml.safe_dump(teams), encoding="utf-8")
    changed_teams = team_file.read_bytes()

    with pytest.raises(ValueError, match="Workflow team assignment changed"):
        approve_manager_proposal(org, {"id": proposal, "revision": reviewed["manager_review_revision"]})
    assert authoring.get_proposal(org.knowledge_dir, proposal)["proposal"]["status"] == "staged"
    assert not (org.knowledge_dir / "workflows" / f"{target}.md").exists()
    assert team_file.read_bytes() == changed_teams
    assert match_team(org.code_root, route.directory).workflow_ids == ("delivery",)


def test_manager_workflow_assignment_rejects_caller_scope_overrides(local_team_scope):
    for operation in ("preview", "stage"):
        for override in ({"workflow_team_ids": ["client"]}, {"team_id": "client"},
                         {"manager_scope": {"assign_workflow": False}}):
            with pytest.raises(ValueError, match="Unexpected"):
                issue(local_team_scope, operation, **workflow_fields("scope-override", owner="team"), **override)


@pytest.mark.parametrize("failed_file", ["teams.yaml", "proposal.json"])
def test_manager_workflow_assignment_rolls_back_on_write_failure(local_team_scope, monkeypatch, failed_file):
    org, route, _ = local_team_scope
    target = "rollback-flow"
    staged = issue(local_team_scope, "stage", **workflow_fields(target, owner="team"))
    proposal = staged["proposal"]["id"]
    metadata = org.knowledge_dir / "proposals" / proposal / "proposal.json"
    workflow = org.knowledge_dir / "workflows" / f"{target}.md"
    team_file = org.data_dir / "teams.yaml"
    original_metadata, original_teams = metadata.read_bytes(), team_file.read_bytes()
    write = authoring._atomic_write_bytes

    def fail_promotion_write(path, content):
        if path.name == failed_file:
            raise OSError("Synthetic promotion write failure")
        write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(authoring, "_atomic_write_bytes", fail_promotion_write)
        with pytest.raises(OSError, match="Synthetic promotion write failure"):
            approve(org, proposal)
    assert metadata.read_bytes() == original_metadata
    assert team_file.read_bytes() == original_teams
    assert not workflow.exists()
    assert match_team(org.code_root, route.directory).workflow_ids == ("delivery",)
    assert approve(org, proposal)["ok"]
    assert match_team(org.code_root, route.directory).workflow_ids == ("delivery", target)


def test_owner_publishes_policy_role_and_workflow_in_order(scope):
    org, _, secondary = scope
    other_route = match_team(org.code_root, secondary)
    policy = stage(scope, "policy", "policy-context")
    assert not (org.knowledge_dir / "policy-context.md").exists()
    assert issue(scope, "status", id=policy)["proposal"]["owner_review_required"]
    with pytest.raises(ValueError, match="unavailable"):
        manager_request(org, other_route, "sample-session", "status", {"id": policy})
    with pytest.raises(ValueError, match="unavailable"):
        manager_request(org, scope[1], "another-session", "status", {"id": policy})
    with pytest.raises(ValueError, match="active policies"):
        stage(scope, "role", "role-builder", required_ids=["policy-unknown"])
    # All three can wait for review together, and only approval needs the right order.
    role = stage(scope, "role", "role-builder", required_ids=["policy-context"])
    flow = stage(scope, "workflow", "team-delivery", steps=["role-builder"])
    for proposal, needed in ((flow, "role role-builder"), (role, "policy policy-context")):
        with pytest.raises(ValueError, match=f"needs first: {needed}"):
            approve(org, proposal)
    assert approve(org, policy)["proposal"]["revision_history"][-1]["action"] == "owner-approved"
    assert not issue(scope, "status", id=policy)["proposal"]["owner_review_required"]

    assert approve(org, role)["ok"]
    assert "role-builder" in resolve_org(org.code_root, org.org_id).manifest.active_roles
    assert approve(org, flow)["ok"]
    assert issue(scope, "get", kind="workflow", target_id="team-delivery")["markdown"].endswith("Guidance.\n")

    visible = {item["target_id"] for item in issue(scope, "list")["documents"]}
    assert {"policy-context", "role-builder", "team-delivery", "role-engineer", "delivery"} <= visible
    other = manager_request(org, other_route, "client-session", "list", {})["documents"]
    assert not visible.intersection(item["target_id"] for item in other if item["editable"])


def test_stage_rejects_scope_overrides_inactive_and_weakening(scope):
    org, _, _ = scope
    install(org.knowledge_dir, "policy", "policy-retired", effective_to="2026-02-01")
    docs = {item["target_id"]: item for item in issue(scope, "list")["documents"]}
    assert not docs["policy-pinned"]["editable"]
    for identifier in ("policy-client", "policy-retired"):
        with pytest.raises(ValueError, match="unavailable"):
            issue(scope, "get", kind="policy", target_id=identifier)
        with pytest.raises(ValueError, match="unavailable"):
            stage(scope, "policy", identifier)
    with pytest.raises(ValueError, match="Mandatory"):
        stage(scope, "policy", "policy-pinned")
    with pytest.raises(ValueError, match="mandatory"):
        stage(scope, "role", "role-engineer", forbidden=["send-release"])
    with pytest.raises(ValueError, match="forbidden"):
        stage(scope, "role", "role-engineer", required_ids=["policy-pinned"])
    with pytest.raises(ValueError, match="replace other definitions"):
        stage(scope, "policy", "policy-new", supersedes="policy-pinned")
    with pytest.raises(ValueError, match="stay effective"):
        stage(scope, "policy", "policy-new", effective_from="2099-01-01")
    with pytest.raises(ValueError, match="stay effective"):
        stage(scope, "role", "role-engineer", effective_from="2020-01-01",
              required_ids=["policy-pinned"], forbidden=["send-release"])
    with pytest.raises(ValueError, match="active workflow roles"):
        stage(scope, "workflow", "delivery", steps=["role-private"])
    with pytest.raises(ValueError, match="active policies"):
        stage(scope, "role", "role-engineer", required_ids=["policy-pinned", "policy-client"], forbidden=["send-release"])
    with pytest.raises(ValueError, match="Unexpected"):
        issue(scope, "stage", kind="policy", target_id="x", artifact_markdown=markdown("policy", "x"),
              target_relpath="../org.yaml")
    with pytest.raises(ValueError, match="supported"):
        issue(scope, "promote", id="x")
    assert not (org.knowledge_dir / "proposals").exists()


def test_approval_binds_review_to_draft_and_live_base(scope):
    org, _, _ = scope
    proposal = stage(scope, "role", "role-engineer", body="New role guidance.",
                     required_ids=["policy-pinned"], forbidden=["send-release"])
    review = authoring.get_proposal(org.knowledge_dir, proposal, include_preview=True)
    payload = {"id": proposal, "revision": review["manager_review_revision"]}
    with pytest.raises(ValueError, match="local Studio"):
        authoring.promote_proposal(org.knowledge_dir, proposal, org=org, confirm_security_weakening=True)
    with pytest.raises(ValueError, match="cannot be re-staged"):
        authoring.stage_proposal(kind="role", target_id="role-engineer", knowledge_dir=org.knowledge_dir,
                                 proposal_id=proposal, artifact_markdown=review["artifact_markdown"])
    with pytest.raises(ValueError, match="Review it again"):
        approve_manager_proposal(org, {**payload, "revision": "0" * 64})
    artifact = org.knowledge_dir / "proposals" / proposal / "artifact.md"
    artifact.write_text(review["artifact_markdown"] + "Edited draft.\n", encoding="utf-8")
    assert "staged draft changed" in authoring.get_proposal(
        org.knowledge_dir, proposal, include_preview=True
    )["manager_review_error"]
    with pytest.raises(ValueError, match="staged draft changed"):
        approve_manager_proposal(org, payload)
    artifact.write_text(review["artifact_markdown"], encoding="utf-8")
    target = org.knowledge_dir / "roles" / "role-engineer.md"
    original = target.read_text(encoding="utf-8")
    target.write_text(original + "Owner edit.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="live definition changed"):
        approve_manager_proposal(org, payload)
    assert target.read_text(encoding="utf-8").endswith("Owner edit.\n")
    target.write_text(original, encoding="utf-8")
    assert approve_manager_proposal(org, payload)["ok"]
    with pytest.raises(ValueError, match="no longer staged"):
        approve_manager_proposal(org, payload)


def test_changed_route_and_shared_role_refuse_approval(scope):
    org, route, _ = scope
    proposal = stage(scope, "policy", "policy-example")
    detail = authoring.get_proposal(org.knowledge_dir, proposal, include_preview=True)
    manifest_path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["teams"][1]["role_ids"].append("role-engineer")
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="unavailable"):
        stage(scope, "role", "role-engineer", required_ids=["policy-pinned"], forbidden=["send-release"])

    save_directories(org.code_root, org.org_id, {
        "team_id": route.team_id, "directories": [],
        "version": list_directories(org.code_root, org.org_id)["version"],
    })
    with pytest.raises(ValueError, match="team assignment changed"):
        approve_manager_proposal(org, {"id": proposal, "revision": detail["manager_review_revision"]})
    with pytest.raises(ValueError, match="team assignment changed"):
        issue(scope, "list")


def test_workflow_steps_preserve_fixed_roster_at_preview_stage_and_approval(scope):
    org, route, _ = scope
    assert approve(org, stage(scope, "role", "role-builder"))["ok"]
    payload = {
        "kind": "workflow", "target_id": "delivery",
        "artifact_markdown": markdown("workflow", "delivery", steps=["role-engineer", "role-builder"]),
    }
    live_path = org.knowledge_dir / "workflows" / "delivery.md"
    original = live_path.read_bytes()
    for operation in ("preview", "stage"):
        with pytest.raises(ValueError, match="fixed roster"):
            issue(scope, operation, **payload)

    manifest_path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["teams"][0]["derive_roles"] = True
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    assert match_team(org.code_root, route.directory) == route
    assert issue(scope, "preview", **payload)["diffs"]
    proposal = issue(scope, "stage", **payload)["proposal"]["id"]
    detail = authoring.get_proposal(org.knowledge_dir, proposal, include_preview=True)
    approval = {"id": proposal, "revision": detail["manager_review_revision"]}

    manifest["teams"][0]["derive_roles"] = False
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    assert match_team(org.code_root, route.directory) == route
    with pytest.raises(ValueError, match="fixed roster"):
        approve_manager_proposal(org, approval)
    assert live_path.read_bytes() == original
    assert issue(scope, "status", id=proposal)["proposal"]["status"] == "staged"

    manifest["teams"][0]["derive_roles"] = True
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    assert approve_manager_proposal(org, approval)["ok"]
    assert "role-builder" in match_team(org.code_root, route.directory).role_ids


def test_previously_published_workflow_leaves_manager_scope_after_conversion(scope):
    org, _, _ = scope
    target = "team-workflow"
    assert approve(org, stage(scope, "workflow", target, steps=["role-engineer"]))["ok"]
    staged = stage(scope, "workflow", target, body="Revised workflow guidance.", steps=["role-engineer"])
    detail = authoring.get_proposal(org.knowledge_dir, staged, include_preview=True)
    approval = {"id": staged, "revision": detail["manager_review_revision"]}
    managed = markdown("workflow", target, schema_version=2, steps=[{
        "step_id": "build", "role_id": "role-engineer", "required_policy_ids": ["policy-pinned"],
        "exclusive_paths": ["assigned/"], "workers": [{"id": "worker", "assigned_paths": ["assigned/"]}],
        "output_contract": "build", "required_checks": ["artifact-nonempty"], "attempt_limit": 1,
    }])
    with pytest.raises(ValueError, match="Use Studio"):
        issue(scope, "preview", kind="workflow", target_id=target, artifact_markdown=managed)

    # Simulate an owner changing the definition through the host authoring channel.
    live = org.knowledge_dir / "workflows" / f"{target}.md"
    live.write_text(managed, encoding="utf-8")
    assert target not in {doc["target_id"] for doc in issue(scope, "list")["documents"]}
    with pytest.raises(ValueError, match="unavailable"):
        issue(scope, "get", kind="workflow", target_id=target)
    for operation in ("preview", "stage"):
        with pytest.raises(ValueError, match="unavailable"):
            issue(scope, operation, kind="workflow", target_id=target,
                  artifact_markdown=managed.replace("assigned/", "other/"))
    with pytest.raises(ValueError, match="unavailable"):
        approve_manager_proposal(org, approval)
    assert live.read_text(encoding="utf-8") == managed


def test_game_delivery_keeps_seven_steps_and_rework(scope):
    org, route, secondary = scope
    manifest_path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["template"] = {"id": STUDIO_TEMPLATE, "version": "1", "git_sha": "synthetic"}
    manifest["active_roles"] += STUDIO_STEPS
    manifest["teams"][0].update(role_ids=STUDIO_STEPS, workflow_ids=[STUDIO_WORKFLOW_ID])
    for role in STUDIO_STEPS:
        install(org.knowledge_dir, "role", role)
    rework = {"rework_roles": STUDIO_STEPS[4:], "rework_target": STUDIO_STEPS[0]}
    install(org.knowledge_dir, "workflow", STUDIO_WORKFLOW_ID, steps=STUDIO_STEPS, **rework)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    refreshed = resolve_org(org.code_root, org.org_id)
    game = refreshed, match_team(org.code_root, route.directory), secondary
    with pytest.raises(ValueError, match="seven steps"):
        stage(game, "workflow", STUDIO_WORKFLOW_ID, steps=STUDIO_STEPS[1:])
    with pytest.raises(ValueError, match="review routing"):
        stage(game, "workflow", STUDIO_WORKFLOW_ID, steps=STUDIO_STEPS, rework_target=STUDIO_STEPS[1])
    with pytest.raises(ValueError, match="runtime extensions"):
        stage(game, "workflow", STUDIO_WORKFLOW_ID, steps=STUDIO_STEPS,
              ticket_roles={"role-specialist": "new-directory"}, **rework)
    proposal = stage(game, "workflow", STUDIO_WORKFLOW_ID, body="Revised QA instructions.",
                     steps=STUDIO_STEPS, **rework)
    assert approve(refreshed, proposal)["ok"]


def test_ordinary_proposal_retains_normal_promotion(scope):
    org, _, _ = scope
    draft = authoring.stage_proposal(kind="policy", target_id="policy-ordinary", knowledge_dir=org.knowledge_dir,
                                     artifact_markdown=markdown("policy", "policy-ordinary"))
    assert authoring.promote_proposal(org.knowledge_dir, draft["proposal"]["id"], org=org)["ok"]


def test_project_runtime_cannot_enter_owner_authoring(scope, monkeypatch, capsys):
    org, _, _ = scope
    profile = workflow_access._profile_directory()
    monkeypatch.setattr(authoring.sys, "prefix", str(profile / "project-runtimes" / "sample"))
    assert authoring.main(["--repo", str(org.code_root), "--org", org.org_id, "list"]) == 1
    assert "local Studio host" in json.loads(capsys.readouterr().out)["error"]
    assert authoring.studio_approve_manager() == 1
    assert "local Studio host" in json.loads(capsys.readouterr().out)["error"]
    with pytest.raises(ValueError, match="local Studio host"):
        approve_manager_proposal(org, {"id": "manager-proposal", "revision": "0" * 64})



def test_manager_approves_one_policy_with_multiple_required_roles(scope, monkeypatch):
    from pipeline import policy_injection

    org, route, secondary = scope
    role_ids = ["role-engineer", "role-reviewer"]
    knowledge = org.knowledge_dir
    review_role = install(knowledge, "role", role_ids[1])
    manifest_path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["active_roles"].append(role_ids[1])
    manifest["teams"][0]["role_ids"].append(role_ids[1])
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    org = resolve_org(org.code_root, org.org_id)
    scope = org, match_team(org.code_root, route.directory), secondary
    policy_id = "policy-shared-review"
    fields = {
        "kind": "policy", "target_id": policy_id, "attach_roles": role_ids,
        "artifact_markdown": markdown("policy", policy_id, title="Review protocol", tags=["reviews"]),
    }
    with pytest.raises(ValueError, match="selected team"):
        issue(scope, "stage", **{**fields, "attach_roles": [*role_ids, "role-private"]})
    preview = issue(scope, "preview", **fields)
    assert set(preview["diffs"]) == {
        f"{policy_id}.md", *(f"roles/{role}.md" for role in role_ids),
    }
    assert not preview["warnings"]
    staged = issue(scope, "stage", **fields)
    pid = staged["proposal"]["id"]
    detail = authoring.get_proposal(knowledge, pid, include_preview=True, org=org)
    assert detail["diffs"] == preview["diffs"]
    approval = {"id": pid, "revision": detail["manager_review_revision"]}
    original_review_role = review_role.read_bytes()
    review_role.write_bytes(original_review_role + b"New guidance.\n")
    with pytest.raises(ValueError, match="role definitions changed"):
        approve_manager_proposal(org, approval)
    review_role.write_bytes(original_review_role)
    engineer = knowledge / "roles" / "role-engineer.md"
    original_engineer = engineer.read_bytes()

    def reject_injection(kdir, candidate, roles, *, org):
        assert org.org_id == "sample"
        assert kdir == knowledge and candidate == policy_id and roles == role_ids
        assert policy_id in engineer.read_text(encoding="utf-8")
        assert policy_id in review_role.read_text(encoding="utf-8")
        raise ValueError("Synthetic injection failure")

    with monkeypatch.context() as patch:
        patch.setattr(policy_injection, "verify_policy", reject_injection)
        with pytest.raises(ValueError, match="Synthetic injection failure"):
            approve_manager_proposal(org, approval)
    assert not (knowledge / f"{policy_id}.md").exists()
    assert engineer.read_bytes() == original_engineer
    assert review_role.read_bytes() == original_review_role
    assert authoring.get_proposal(knowledge, pid)["proposal"]["status"] == "staged"
    assert approve_manager_proposal(org, approval)["attached_role_files"] == sorted(
        f"roles/{role}.md" for role in role_ids
    )


def test_studio_revises_a_promoted_chat_policy_without_reopening_history(scope):
    org, _, _ = scope
    knowledge = org.knowledge_dir
    policy_id = "policy-feedback-" + "a" * 32
    initial_id = policy_id.removeprefix("policy-")
    artifact = markdown("policy", policy_id, source="role-feedback", body="Include an example.", tags=[])
    revision_artifact = markdown(
        "policy", policy_id, source="role-feedback", body="Include a minimal example.", tags=["review"],
        title="Review examples",
    )
    fields = {
        "kind": "policy", "target_id": policy_id, "knowledge_dir": knowledge, "org": org,
        "artifact_markdown": revision_artifact, "attach_roles": ["role-engineer", "role-private"],
    }
    with pytest.raises(ValueError, match="reserved"):
        authoring.stage_proposal(**fields)
    policy = knowledge / f"{policy_id}.md"
    policy.write_text(artifact, encoding="utf-8")
    initial = knowledge / "proposals" / initial_id
    initial.mkdir(parents=True)
    approval = initial / "proposal.json"
    approval.write_text(json.dumps({
        "id": initial_id, "status": "promoted", "kind": "policy", "target_id": policy_id,
        "target_relpath": policy.name, "feedback_scope": {"organization_id": org.org_id},
        "revision_history": [{"action": "owner-approved"}],
    }), encoding="utf-8")
    previous_approval = approval.read_bytes()
    with pytest.raises(ValueError, match="provenance"):
        authoring.stage_proposal(**{**fields, "artifact_markdown": revision_artifact.replace(
            "source: role-feedback", "source: synthetic",
        )})
    with pytest.raises(ValueError, match="reserved"):
        authoring.stage_proposal(
            kind="policy", target_id="policy-forged", knowledge_dir=knowledge,
            target_relpath=policy.name, artifact_markdown=markdown("policy", "policy-forged"),
        )

    pid = authoring.stage_proposal(**fields)["proposal"]["id"]
    assert pid.startswith("policy-revision-")
    review = authoring.get_proposal(knowledge, pid, include_preview=True, org=org)
    token = review["policy_review_revision"]
    with pytest.raises(ValueError, match="owner approval"):
        authoring.promote_proposal(knowledge, pid, org=org)
    with pytest.raises(ValueError, match="Review it again"):
        authoring.promote_proposal(knowledge, pid, org=org, reviewed_policy_revision="0" * 64)
    promoted = authoring.promote_proposal(knowledge, pid, org=org, reviewed_policy_revision=token)
    assert promoted["proposal"]["target_id"] == policy_id
    assert promoted["proposal"]["revision_history"][-1]["revision"] == token
    assert len(promoted["attached_role_files"]) == 2
    assert approval.read_bytes() == previous_approval
    revised_frontmatter, revised_body = authoring._parse_doc(policy.read_text(encoding="utf-8"))
    assert revised_frontmatter["injection_tags"] == []
    assert revised_frontmatter["title"] == "Review examples"
    assert revised_body == "Include a minimal example."


def test_reviewed_metadata_edit_preserves_legacy_injection_and_closed_history(scope):
    org, _, _ = scope
    knowledge = org.knowledge_dir
    target_id = "policy-legacy-routing"
    target = install(knowledge, "policy", target_id, tags=["engineering"])
    artifact = markdown("policy", target_id, title="Updated title", tags=["review"])
    staged = authoring.stage_proposal(
        kind="policy", target_id=target_id, artifact_markdown=artifact, knowledge_dir=knowledge,
        org=org, review_policy=True,
    )
    pid = staged["proposal"]["id"]
    assert "No active role" in " ".join(staged["warnings"])
    review = authoring.get_proposal(knowledge, pid, include_preview=True, org=org)
    assert "injection_tags:" in review["diffs"][target.name]
    token = review["policy_review_revision"]
    before = target.read_text(encoding="utf-8")
    target.write_text(before + "An unrelated edit.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="live definition changed"):
        authoring.promote_proposal(knowledge, pid, org=org, reviewed_policy_revision=token)
    target.write_text(before, encoding="utf-8")
    authoring.promote_proposal(knowledge, pid, org=org, reviewed_policy_revision=token)
    frontmatter, _ = authoring._parse_doc(target.read_text(encoding="utf-8"))
    assert frontmatter["injection_tags"] == ["engineering"]
    assert frontmatter["tags"] == ["review"]

    generic = authoring.stage_proposal(
        kind="policy", target_id=target_id, artifact_markdown=artifact,
        knowledge_dir=knowledge, org=org,
    )["proposal"]["id"]
    authoring.promote_proposal(knowledge, generic, org=org)
    with pytest.raises(ValueError, match="cannot be re-staged"):
        authoring.stage_proposal(
            kind="policy", target_id=target_id, proposal_id=generic,
            artifact_markdown=artifact, knowledge_dir=knowledge, org=org,
        )
    with pytest.raises(ValueError, match="closed proposal"):
        authoring.promote_proposal(knowledge, generic, org=org)
    with pytest.raises(ValueError, match="no longer staged"):
        authoring.discard_proposal(knowledge, generic)


def test_manager_revises_approved_chat_in_place_with_owner_review(scope):
    from pipeline.feedback_review import approve_feedback
    from pipeline.role_feedback import capture_feedback

    org, route, _ = scope
    state = {"session_id": "feedback", "role_id": "role-engineer", "workflow_id": "delivery",
             "org_id": org.org_id, "team_id": "core", "completed": False}
    saved = capture_feedback(org, state, {"role": "self", "rule": "Include a test.", "request_id": "one"},
                             route=route)
    kdir = org.knowledge_dir
    initial = authoring.get_proposal(kdir, saved["id"], org=org, include_preview=True)
    approve_feedback(org, {"id": saved["id"], "revision": initial["feedback_review_revision"]})
    key = initial["proposal"]["target_id"]
    archived = kdir / "proposals" / saved["id"] / "proposal.json"
    history = archived.read_bytes()
    # Team routing sees the newly required policy on the next manager session.
    updated = (org, match_team(org.code_root, route.directory), scope[2])
    original = issue(updated, "get", kind="policy", target_id=key)["markdown"]
    draft = original.replace("Include a test.", "Include a regression test.").replace(
        "tags: []", "tags: [regression]", 1)
    fields = dict(kind="policy", target_id=key, artifact_markdown=draft)
    preview = issue(updated, "preview", **fields)
    staged = issue(updated, "stage", **fields)
    assert preview["diffs"] == staged["diffs"]
    assert issue(updated, "get", kind="policy", target_id=key)["markdown"] == original
    pid = staged["proposal"]["id"]
    review = authoring.get_proposal(kdir, pid, org=org, include_preview=True)
    approve_manager_proposal(org, {"id": pid, "revision": review["manager_review_revision"]})
    assert issue(updated, "get", kind="policy", target_id=key)["markdown"] == draft
    assert archived.read_bytes() == history
    assert len(list(kdir.glob("policy-feedback-*.md"))) == 1


def test_excluded_policy_cannot_be_attached_in_studio(scope):
    org, _, _ = scope
    path = org.org_root / "org.yaml"
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    manifest["excluded_ids"] = ["policy-hidden"]
    path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    org = resolve_org(org.code_root, org.org_id)
    with pytest.raises(ValueError, match="excluded"):
        authoring.stage_proposal(
            kind="policy", target_id="policy-hidden", knowledge_dir=org.knowledge_dir,
            artifact_markdown=markdown("policy", "policy-hidden"), org=org, attach_roles=["role-engineer"],
        )
    assert not authoring.list_proposals(org.knowledge_dir)


def test_unchanged_legacy_tag_is_preserved_in_bulk_review(scope):
    from pipeline.policy_metadata import edit_metadata

    org, _, _ = scope
    key = "policy-legacy"
    install(org.knowledge_dir, "policy", key, tags=["QA Review"])
    staged = edit_metadata(org, {"updates": [{"id": key, "title": "QA review"}]})
    detail = authoring.get_proposal(org.knowledge_dir, staged["proposals"][0]["id"], org=org, include_preview=True)
    assert detail["policy_review_revision"]
    fields, _ = authoring._parse_doc(detail["artifact_markdown"])
    assert fields["tags"] == fields["injection_tags"] == ["QA Review"]
    with pytest.raises(ValueError, match="lowercase"):
        edit_metadata(org, {"updates": [{"id": key, "tags": ["Changed Tag"]}]})


@pytest.mark.parametrize("key", ["policy-pinned", "policy-secrets"])
def test_bulk_and_studio_preserve_mandatory_pins(scope, key):
    from pipeline.policy_metadata import edit_metadata

    org, _, _ = scope
    kdir = org.knowledge_dir
    live = install(kdir, "policy", key)
    original = live.read_bytes()
    with pytest.raises(ValueError, match="mandatory shared policy"):
        edit_metadata(org, {"updates": [{"id": key, "title": "Change pin"}]})
    with pytest.raises(ValueError, match="Mandatory shared"):
        authoring.stage_proposal(kind="policy", target_id=key, org=org, knowledge_dir=kdir,
                                 artifact_markdown=markdown("policy", key, title="Change pin"))
    assert live.read_bytes() == original and not authoring.list_proposals(kdir)
