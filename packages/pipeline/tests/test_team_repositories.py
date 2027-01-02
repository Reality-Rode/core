"""One organization can route local development to a second checkout."""
import json
from pathlib import Path
import shutil

import pytest
import yaml

from pipeline import team_directories as dirs
from test_git_enforcement import _git, _init_git_repo
from test_team_admission import _assign, _document, harness


@pytest.fixture
def projects(harness, tmp_path, monkeypatch):
    root, cli = harness
    # Some test hosts have a Git checkout at the drive root. Only discover repositories in this fixture.
    discover = dirs.studio_worktrees.checkout_root

    def isolated_checkout(folder):
        checkout = discover(folder)
        return checkout if checkout and checkout.is_relative_to(tmp_path) else None

    monkeypatch.setattr(dirs.studio_worktrees, "checkout_root", isolated_checkout)
    web = _init_git_repo(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    core = _init_git_repo(workspace)
    org = root / "orgs" / "example"
    knowledge = org / "knowledge"
    shutil.copytree(root / "knowledge", knowledge / "policies")
    roles = ["role-builder", "role-reviewer"]
    for role in [*roles, "role-publisher"]:
        _document(knowledge, role, "role")
    _document(knowledge, "development", "workflow", steps=roles, rework_roles=roles[1:], rework_target=roles[0])
    _document(knowledge, "publish", "workflow", steps=["role-publisher"])
    (org / "org.yaml").write_text(yaml.safe_dump({
        "id": "example", "name": "Example", "active_roles": [*roles, "role-publisher"],
        "target_repo": {"path": str(web), "default_branch": "main"}, "default_workflow": "publish",
        "teams": [
            {"id": "core", "name": "Core", "role_ids": roles, "workflow_ids": ["development"]},
            {"id": "web", "name": "Web", "role_ids": ["role-publisher"], "workflow_ids": ["publish"]},
        ],
    }), encoding="utf-8")
    _assign(root, "example", "web", web)

    def save(**options):
        return dirs.save_directories(root, "example", {
            "team_id": "core", "directories": [str(workspace)], "repository": str(core),
            "version": dirs.list_directories(root, "example")["version"], **options,
        })

    return root, cli, save, web, core, org


def test_two_checkouts_keep_separate_workflows_and_baselines(projects, monkeypatch):
    root, cli, save, web, core, org = projects
    save()
    linked = core.parent / "worktree"
    _git(core, "worktree", "add", "--detach", str(linked))
    for name, folder, checkout, team, flow in (
        ("workspace", core.parent, core, "core", "development"),
        ("inside", core / "src", core, "core", "development"),
        ("linked", linked / "src", linked, "core", "development"),
        ("site", web, web, "web", "publish"),
    ):
        monkeypatch.chdir(folder)
        out = cli("admit", "--session", name, "--task", "Build change", "--auto-role", "--repo", str(folder))
        assert (out["team_id"], out["workflow_id"]) == (team, flow)
        state = json.loads((org / "data" / "role-sessions" / f"{name}.json").read_text(encoding="utf-8"))
        assert Path(state["git_baseline"]["worktree_root"]) == checkout
    monkeypatch.chdir(core.parent)
    (web / "README.md").write_text("External edit", encoding="utf-8")
    cli("record", "--session", "workspace", "--actions", "read_file", "--outcome", "passed")
    assert cli("handoff", "--session", "workspace", "--text", "Check changes")["role_id"] == "role-reviewer"
    assert cli("rework", "--session", "workspace", "--reason", "Fix issue")["role_id"] == "role-builder"
    assert (web / "README.md").read_text(encoding="utf-8") == "External edit"
    monkeypatch.chdir(linked)
    assert "checkout" in cli("show", "--session", "workspace", ok=False)["error"]
    monkeypatch.chdir(core.parent)
    save(repository="")
    assert "checkout" in cli("show", "--session", "workspace", ok=False)["error"]


def test_versioned_binding_preserves_legacy_clients_and_clears_with_folders(projects):
    root, cli, save, web, core, org = projects
    first = save()
    assert first["repositories"] == {"core": str(core)}
    assert first["teams"] == {"core": [str(core.parent)], "web": [str(web)]}
    legacy = dirs.save_directories(root, "example", {
        "team_id": "core", "directories": [str(core)], "version": first["version"],
    })
    assert legacy["repositories"] == first["repositories"]
    with pytest.raises(dirs.SetupError, match="Reload"):
        save(version=first["version"])
    cleared = save(directories=[])
    assert "repositories" not in cleared and cleared["teams"] == {"web": [str(web)]}


def test_invalid_nested_stale_and_unregistered_checkouts_fail_closed(projects, monkeypatch):
    root, cli, save, web, core, org = projects
    for invalid in (str(web), str(core / "src"), str(core.parent), "relative", None):
        with pytest.raises(dirs.SetupError):
            save(repository=invalid)
    save()
    nested = core.parent / "other"
    nested.mkdir()
    other = _init_git_repo(nested)
    with pytest.raises(ValueError):
        dirs.match_team(root, other)
    monkeypatch.chdir(core.parent)
    cli("suggest-role", "--task", "Build", "--repo", str(web), ok=False)
    cli("suggest-role", "--task", "Organization Manager", "--workflow", "organization-management", ok=False)
    cli("workflow", "preview", "--workflow", "development", "--task", "Build", ok=False)
    core.rename(core.parent / "moved")
    with pytest.raises(ValueError):
        dirs.match_team(root, core.parent)
    assert dirs.match_team(root, web).team_id == "web"
    assert save(directories=[])["teams"] == {"web": [str(web)]}


def test_existing_unassigned_session_and_host_checkout_do_not_take_over(projects, monkeypatch):
    root, cli, save, web, core, org = projects
    _document(root / "knowledge", "role-existing", "role")
    _document(root / "knowledge", "feature-delivery", "workflow", steps=["role-existing"])
    monkeypatch.chdir(core.parent)
    assert cli("admit", "--session", "old", "--task", "Existing task")["role_id"] == "role-existing"
    save()
    assert cli("show", "--session", "old")["role_id"] == "role-existing"
    assert cli("suggest-role", "--task", "Build", "--repo", str(root))["team_id"] == "core"
    assert cli("suggest-role", "--task", "Build", "--repo", str(web), ok=False)["error"]
    # The installed harness may itself live in a worktree under the broad workspace.
    _git(root, "init", "-b", "main")
    _git(root, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "--allow-empty", "-m", "Init")
    save(repository=str(root), directories=[str(root)])
    monkeypatch.chdir(root)
    assert cli("suggest-role", "--task", "Publish", "--repo", str(web))["team_id"] == "web"


def test_different_owner_and_copied_worktree_pointer_are_rejected(projects):
    root, cli, save, web, core, org = projects
    linked = core.parent / "linked"
    _git(core, "worktree", "add", "--detach", str(linked))
    copied = core.parent / "copy"
    copied.mkdir()
    shutil.copyfile(linked / ".git", copied / ".git")
    with pytest.raises(dirs.SetupError, match="registered worktree"):
        save(repository=str(copied))
    other = root / "orgs" / "second"
    other.mkdir()
    (other / "org.yaml").write_text(yaml.safe_dump({
        "id": "second", "name": "Other", "target_repo": {"path": str(core), "default_branch": "main"},
    }), encoding="utf-8")
    with pytest.raises(dirs.SetupError, match="another organization"):
        save()
