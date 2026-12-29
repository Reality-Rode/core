"""Round-trip the definitions Studio reads from a real team directory."""
import json
from pathlib import Path
import shutil

import pytest
import yaml

from pipeline import authoring, organization_pack
from pipeline.injector import build_pack
from pipeline.org_context import resolve_org
from pipeline.team_maps import build_team_map, export_teams, installed_teams


def call(root, organization, action, **payload):
    return organization_pack.handle_pack(root, organization, {"action": action, **payload})


def export(root, kind="team", key="art"):
    return call(root, "studio", "export", kind=kind, id=key)["pack"]


def install(root, pack):
    content = json.dumps(pack)
    preview = call(root, "dest", "preview", content=content)
    approval = {"confirm_paths": True} if preview["path_scopes"] else {}
    return call(root, "dest", "apply", content=content, token=preview["token"], **approval)


def card(folder, kind, key, **fields):
    path = folder / authoring.default_target_relpath(kind, key)
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(authoring._render_doc(dict(
        id=key, type=kind, owner="local", source="studio", confidence=1.0,
        effective_from="2025-01-01", **fields,
    ), f"Instructions for {key}."), encoding="utf-8")


def organization(root, name, roles=(), teams=()):
    folder = root / "orgs" / name
    (folder / "knowledge").mkdir(parents=True)
    (folder / "org.yaml").write_text(yaml.safe_dump(dict(
        id=name, name=name, active_roles=list(roles), teams=list(teams), default_workflow=None,
    )), encoding="utf-8")
    return folder / "knowledge"


@pytest.fixture
def project(tmp_path):
    team = dict(id="art", name="Art team", derive_roles=True,
                role_ids=["role-retired"], workflow_ids=["art", "review"])
    src = organization(tmp_path, "studio", ["role-artist", "role-reviewer", "role-extra"], [team])
    organization(tmp_path, "dest")
    card(src, "role", "role-artist", name="3D artist", required_ids=["policy-scale"], allowed_tags=["mesh"])
    card(src, "role", "role-reviewer", required_ids=["policy-scale"])
    card(src, "role", "role-extra", required_ids=["policy-extra"])
    for key in ("policy-unrelated", "policy-pivot", "policy-step", "policy-extra"):
        card(src, "policy", key)
    card(src, "policy", "policy-normals", tags=["mesh"])
    card(src, "policy", "policy-scale", required_ids=["policy-pivot"])
    card(src, "workflow", "art", steps=["role-artist", "role-reviewer"], on_complete={"hook": "local"})
    card(src, "workflow", "review", schema_version=2, steps=[dict(
        step_id="inspect", role_id="role-reviewer", required_policy_ids=["policy-step"],
        exclusive_paths=[], required_checks=["artifact-nonempty"], output_contract="mesh", attempt_limit=2,
    )], budgets=dict(max_corrective_retries_per_edge=2, max_rejection_events=4, max_transport_retries=2),
        completion=dict(hook_id="none", require_all_steps_accepted=True))
    return tmp_path


def roster(root):
    dest = resolve_org(root, "dest")
    teams, _ = installed_teams(dest.org_root, dest.manifest)
    current = build_team_map(dest.knowledge_dir, organization_id="dest", active_role_ids=dest.manifest.active_roles)
    return export_teams(teams or [], current)


def test_team_dependencies_and_reimport(project):
    pack = export(project)
    assert pack["schema_version"] == 2
    keys = [item["id"] for item in pack["items"]]
    assert keys.count("art") == 2  # Team and workflow IDs have separate namespaces.
    assert keys.count("policy-scale") == 1
    assert set(keys) == {"art", "review", "role-artist", "role-reviewer",
                         "policy-pivot", "policy-scale", "policy-normals", "policy-step"}
    assert "on_complete" not in json.dumps(pack)
    assert not roster(project)
    install(project, pack)
    assert roster(project) == [dict(id="art", name="Art team", role_ids=["role-artist", "role-reviewer"],
                                    workflow_ids=["art", "review"])]
    knowledge = resolve_org(project, "dest").knowledge_dir
    assert "policy-scale" in build_pack(knowledge, "role-artist", "crate")["injected_ids"]
    assert all(row["action"] == "reuse" for row in install(project, pack)["items"])
    assert len(roster(project)) == 1


def test_workflow_only_and_fixed_roster(project):
    install(project, export(project, "workflow", "review"))
    assert not roster(project)
    assert resolve_org(project, "dest").manifest.active_roles == ["role-reviewer"]
    local = project / "orgs/studio/data"
    local.mkdir()
    team = dict(id="manual", name="Manual", role_ids=["role-reviewer", "role-extra"], workflow_ids=["review"])
    (local / "teams.yaml").write_text(yaml.safe_dump({"teams": [team]}), encoding="utf-8")
    install(project, export(project, key="manual"))
    assert roster(project) == [team]
    assert (project / "orgs/dest/knowledge/policy-extra.md").is_file()


def test_graph_conflicts_are_rewritten_at_every_level(project):
    dest = project / "orgs/dest"
    card(dest / "knowledge", "policy", "policy-step", tags=["different"])
    card(dest / "knowledge", "role", "role-reviewer", required_ids=[])
    card(dest / "knowledge", "workflow", "review", steps=["role-reviewer"])
    (dest / "data").mkdir()
    path = dest / "data/teams.yaml"
    path.write_text("teams: [{id: art, name: Original, role_ids: [], workflow_ids: []}]", encoding="utf-8")
    pack = export(project)
    install(project, pack)
    assert roster(project)[0]["name"] == "Original"
    assert roster(project)[1] == dict(id="art-imported", name="Art team",
                                      role_ids=["role-artist", "role-reviewer-imported"],
                                      workflow_ids=["art", "review-imported"])
    metadata = next(yaml.safe_load_all((dest / "knowledge/workflows/review-imported.md").read_text()))
    assert metadata["steps"][0]["required_policy_ids"] == ["policy-step-imported"]
    assert metadata["steps"][0]["role_id"] == "role-reviewer-imported"
    assert all(item["action"] == "reuse" for item in install(project, pack)["items"])


def test_incomplete_or_stale_team_is_rejected(project):
    pack = export(project)
    content = json.dumps(pack)
    preview = call(project, "dest", "preview", content=content)
    dest = project / "orgs/dest"
    (dest / "data").mkdir()
    (dest / "data/teams.yaml").write_text("teams: [{id: art, name: Changed, role_ids: [], workflow_ids: []}]")
    with pytest.raises(ValueError, match="stale"):
        call(project, "dest", "apply", content=content, token=preview["token"])
    pack["items"] = [item for item in pack["items"] if item["id"] != "policy-step"]
    with pytest.raises(ValueError, match="policy-step"):
        install(project, pack)
    assert not list((dest / "knowledge").rglob("*.md"))


def test_team_write_failure_restores_all_files(project, monkeypatch):
    dest = project / "orgs/dest"
    (dest / "data").mkdir()
    teams = dest / "data/teams.yaml"
    teams.write_bytes(b"teams: []\n")
    original_manifest = (dest / "org.yaml").read_bytes()
    write = authoring._atomic_write_bytes

    def fail(path, data):
        write(path, data)
        if path == teams and data != b"teams: []\n":
            raise OSError("simulated interruption")

    monkeypatch.setattr(authoring, "_atomic_write_bytes", fail)
    with pytest.raises(ValueError, match="storage"):
        install(project, export(project))
    assert teams.read_bytes() == b"teams: []\n"
    assert (dest / "org.yaml").read_bytes() == original_manifest
    assert not list((dest / "knowledge").iterdir())


@pytest.mark.parametrize("template,flow", [
    ("game-dev-studio", "game-delivery"), ("base-software-dev", "feature-delivery"),
    ("base-software-dev", "feature-delivery-v2"),
])
def test_product_workflows_into_empty_library(tmp_path, template, flow):
    root = Path(__file__).resolve().parents[3]
    shutil.copytree(root / "shared/policies", tmp_path / "shared/policies")
    shutil.copytree(root / "templates/game-dev-studio/knowledge", tmp_path / "templates/game-dev-studio/knowledge")
    knowledge = root / "templates" / template / "knowledge"
    roles = [p.stem for p in (knowledge / "roles").glob("*.md")]
    src = organization(tmp_path, "studio", roles)
    shutil.copytree(knowledge, src, dirs_exist_ok=True)
    dest = organization(tmp_path, "dest")
    pack = export(tmp_path, "workflow", flow)
    assert any(item["kind"] == "procedure" for item in pack["items"])
    install(tmp_path, pack)
    current = build_team_map(dest, organization_id="dest", active_role_ids=resolve_org(tmp_path, "dest").manifest.active_roles)
    assert [row["id"] for row in current["workflows"]] == [flow]
    assert all(row["action"] == "reuse" for row in install(tmp_path, pack)["items"])


def test_path_permissions_need_separate_local_approval(project):
    src = project / "orgs/studio/knowledge/workflows/review.md"
    meta, body = authoring._parse_doc(src.read_text())
    meta["steps"][0].update(exclusive_paths=["art/"], workers=[{"id": "mesh", "assigned_paths": ["art/crate.obj"]}])
    src.write_text(authoring._render_doc(meta, body), encoding="utf-8")
    content = json.dumps(export(project))
    preview = call(project, "dest", "preview", content=content)
    assert preview["path_scopes"] == [
        "review / inspect / role-reviewer → art/",
        "review / inspect / role-reviewer / mesh → art/crate.obj",
    ]
    for approval in ({}, {"confirm_paths": 1}, {"confirm_paths": "true"}):
        with pytest.raises(ValueError, match="path"):
            call(project, "dest", "apply", content=content, token=preview["token"], **approval)
    assert not list((project / "orgs/dest/knowledge").iterdir())
    call(project, "dest", "apply", content=content, token=preview["token"], confirm_paths=True)
    assert call(project, "dest", "preview", content=content)["path_scopes"] == []


def test_interrupted_team_blocks_admission_until_recovered(project, monkeypatch):
    from pipeline.live_catalog import project_request
    from pipeline.session_hook import load_workflow_config
    from pipeline.workflow_controller import WorkflowController

    dest = project / "orgs/dest"
    original = authoring._atomic_write_bytes

    def interrupt(path, data):
        original(path, data)
        if path.name == "org.yaml":
            raise OSError("interrupted before saving team")

    def crash(_org):
        raise OSError("process stopped")

    pack = export(project)
    with monkeypatch.context() as patch:
        patch.setattr(authoring, "_atomic_write_bytes", interrupt)
        patch.setattr(organization_pack, "_rollback", crash)
        with pytest.raises(ValueError, match="storage"):
            install(project, pack)
    controller = WorkflowController(organization_id="dest", repository=project,
                                    knowledge_dir=dest / "knowledge", data_dir=dest / "data")
    with pytest.raises(ValueError, match="pending"):
        controller.preview("Review the crate", "review")
    with pytest.raises(ValueError, match="pending"):
        load_workflow_config(dest / "knowledge", "art")
    with pytest.raises(ValueError, match="pending"):
        project_request(project, {"kind": "catalog", "org": "dest"})
    preview = call(project, "dest", "preview", content=json.dumps(pack))
    assert all(row["action"] == "create" for row in preview["items"])
    assert not list((dest / "knowledge").iterdir())
    install(project, pack)
    assert controller.preview("Review the crate", "review")["workflow_id"] == "review"


@pytest.mark.parametrize("bound", [True, False])
def test_destination_binding_and_retained_hook(project, bound):
    pack = export(project, "workflow", "review")
    install(project, pack)
    target = project / "orgs/dest/knowledge/workflows/review.md"
    meta, body = authoring._parse_doc(target.read_text())
    if bound:
        meta["repository_id"] = "another-project"
    meta["completion"]["hook_id"] = "local-finish"
    target.write_text(authoring._render_doc(meta, body), encoding="utf-8")
    result = install(project, pack)
    item = result["items"][-1]
    if bound:
        assert item["target_id"] == "review-imported" and item["action"] == "rename"
        assert "repository_id" not in item["markdown"]
    else:
        assert item["action"] == "reuse"
        assert "hook_id: local-finish" in item["markdown"]
        assert any("local-finish" in warning for warning in result["warnings"])
    assert "local-finish" in target.read_text()


def test_hidden_proposals_and_private_tag_matches_do_not_travel(project):
    src = project / "orgs/studio/knowledge"
    for subdir in (".archive", "proposals"):
        card(src / subdir, "policy", "policy-hidden", tags=["mesh"])
    card(src, "policy", "policy-local", private=True, tags=["mesh"])
    pack = export(project)
    ids = {item["id"] for item in pack["items"]}
    assert "policy-normals" in ids
    assert ids.isdisjoint({"policy-hidden", "policy-local", "policy-unrelated"})
    card(src, "role", "role-artist", required_ids=["policy-local"])
    with pytest.raises(ValueError, match="outside the portable library"):
        export(project)


def test_bootstrapped_policy_does_not_shift_warning_targets(project):
    source = project / "orgs/studio/knowledge"
    dest = project / "orgs/dest/knowledge"
    repo = Path(__file__).resolve().parents[3]
    shutil.copytree(repo / "shared/policies", project / "shared/policies")
    shutil.copyfile(project / "shared/policies/policy-secrets/1.0.0.md", source / "policy-secrets.md")
    card(source, "role", "role-artist", required_ids=["policy-secrets", "policy-scale"])
    card(dest, "policy", "policy-scale", tags=["different"])
    workflow = source / "workflows/art.md"
    workflow.write_text(workflow.read_text() + "Observe policy-scale.\n", encoding="utf-8")
    preview = call(project, "dest", "preview", content=json.dumps(export(project)))
    assert any("mention of policy-scale in art." in warning for warning in preview["warnings"])
