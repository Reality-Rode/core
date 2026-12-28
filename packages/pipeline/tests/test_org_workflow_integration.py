import pytest
from pipeline.session_hook import admit_session, load_workflow_config, suggest_role
from packages.pipeline.tests.test_workflow_dynamic import _seed_custom_workflow


def test_custom_default_workflow_and_missing_workflow_fail_closed(tmp_path):
    kdir, ddir = _seed_custom_workflow(tmp_path)
    (tmp_path / "org.yaml").write_text("id: docs\nname: Docs\ndefault_workflow: docs-release\nactive_roles: [role-drafter, role-editor]\n")
    result = admit_session("docs", "write release notes", knowledge_dir=kdir, data_dir=ddir)
    assert result["ok"] and result["workflow_id"] == "docs-release"
    assert result["role_id"] == "role-drafter"
    (kdir / "workflows" / "docs-release.md").unlink()
    assert not admit_session("missing", "task", knowledge_dir=kdir, data_dir=ddir)["ok"]
    with pytest.raises(ValueError, match="missing"):
        load_workflow_config(kdir, "docs-release")


def test_custom_missing_roles_never_invents_planner(tmp_path):
    kdir, _ = _seed_custom_workflow(tmp_path)
    (tmp_path / "org.yaml").write_text("id: docs\nname: Docs\ndefault_workflow: docs-release\nactive_roles: [role-drafter, role-editor]\n")
    (kdir / "roles" / "role-drafter.md").unlink()
    result = suggest_role("anything", kdir)
    assert result["ok"] is False
    assert "missing or inactive" in result["error"]


def test_inactive_roles_and_traversal(tmp_path):
    from pipeline.session_hook import switch_session, load_workflow_on_complete
    kdir, ddir = _seed_custom_workflow(tmp_path)
    (tmp_path / "org.yaml").write_text("id: docs\nname: Docs\ndefault_workflow: docs-release\nactive_roles: [role-drafter]\n")
    assert not admit_session("inactive", "task", knowledge_dir=kdir, data_dir=ddir)["ok"]
    assert not switch_session("inactive", "role-editor", knowledge_dir=kdir, data_dir=ddir)["ok"]
    for loader in (load_workflow_config, load_workflow_on_complete):
        with pytest.raises(ValueError):
            loader(kdir, "../../../outside")
    outside = tmp_path / "outside.md"
    outside.write_text("secret")
    try:
        (kdir / "workflows" / "escape.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    for loader in (load_workflow_config, load_workflow_on_complete):
        with pytest.raises(ValueError, match="escapes"):
            loader(kdir, "escape")


def test_handoff_rechecks_manifest_roles(tmp_path):
    from pipeline.session_hook import handoff_session
    kdir, ddir = _seed_custom_workflow(tmp_path)
    manifest = tmp_path / "org.yaml"
    manifest.write_text("id: docs\nname: Docs\ndefault_workflow: docs-release\nactive_roles: [role-drafter, role-editor]\n")
    assert admit_session("docs-handoff", "write release notes", knowledge_dir=kdir, data_dir=ddir)["ok"]
    manifest.write_text("id: docs\nname: Docs\ndefault_workflow: docs-release\nactive_roles: [role-drafter]\n")
    result = handoff_session("docs-handoff", "ready", knowledge_dir=kdir, data_dir=ddir)
    assert result["ok"] is False
    assert "inactive" in result["error"]


def test_rework_rechecks_manifest_roles(tmp_path):
    from pipeline.session_hook import rework_session, switch_session
    kdir, ddir = _seed_custom_workflow(tmp_path)
    manifest = tmp_path / "org.yaml"
    manifest.write_text("id: docs\nname: Docs\ndefault_workflow: docs-release\nactive_roles: [role-drafter, role-editor]\n")
    assert admit_session("docs-rework", "write release notes", knowledge_dir=kdir, data_dir=ddir)["ok"]
    assert switch_session("docs-rework", "role-editor", knowledge_dir=kdir, data_dir=ddir)["ok"]
    manifest.write_text("id: docs\nname: Docs\ndefault_workflow: docs-release\nactive_roles: [role-editor]\n")
    result = rework_session("docs-rework", "revise", knowledge_dir=kdir, data_dir=ddir)
    assert result["ok"] is False
    assert "inactive" in result["error"]
