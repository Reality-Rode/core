from dataclasses import replace
import json
from pathlib import Path
import shutil

import pytest
import yaml

from pipeline import session_hook, team_directories
from test_git_enforcement import _init_git_repo


ROOT = Path(__file__).resolve().parents[3]


def _document(knowledge, doc_id, doc_type, **fields):
    folder = knowledge / {"workflow": "workflows", "role": "roles", "policy": "policies"}[doc_type]
    folder.mkdir(parents=True, exist_ok=True)
    frontmatter = {"id": doc_id, "type": doc_type, "effective_from": "2026-01-01", **fields}
    (folder / f"{doc_id}.md").write_text(
        f"---\n{yaml.safe_dump(frontmatter)}---\n{doc_id}\n", encoding="utf-8",
    )


def _assign(harness, org_id, team_id, directory):
    version = team_directories.list_directories(harness, org_id)["version"]
    team_directories.save_directories(harness, org_id, {
        "team_id": team_id, "directories": [str(directory)], "version": version,
    })


@pytest.fixture
def harness(tmp_path, monkeypatch, capsys):
    harness = tmp_path / "harness"
    harness.mkdir()
    (harness / "pyproject.toml").touch()
    (harness / "packages" / "pipeline" / "src" / "pipeline").mkdir(parents=True)
    shutil.copytree(ROOT / "shared" / "policies", harness / "shared" / "policies")
    (harness / "knowledge").mkdir()
    for policy in (harness / "shared" / "policies").iterdir():
        shutil.copyfile(policy / "1.0.0.md", harness / "knowledge" / f"{policy.name}.md")
    monkeypatch.setattr(session_hook, "find_core_root", lambda: harness)
    monkeypatch.setattr(team_directories, "_registry_path", lambda _root: tmp_path / "profile" / "team-directories" / "test.json")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("RR_ORG", raising=False)
    monkeypatch.chdir(harness)

    def cli(*args, ok=True):
        status = session_hook.main(list(args))
        result = json.loads(capsys.readouterr().out)
        assert status == (0 if ok else 1), result
        return result

    return harness, cli


def test_game_roles_and_policies_follow_the_assigned_directory(harness, tmp_path, monkeypatch):
    root, cli = harness
    project = tmp_path / "game"
    assigned_directory = project / "scripts"
    project_subdirectory = assigned_directory / "movement"
    project_subdirectory.mkdir(parents=True)
    (project / ".git" / "objects").mkdir(parents=True)
    (project / ".git" / "refs").mkdir()
    (project / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    org = root / "orgs" / "games"
    knowledge = org / "knowledge"
    shutil.copytree(ROOT / "templates" / "game-dev-studio" / "knowledge", knowledge)
    (org / "org.yaml").write_text(yaml.safe_dump({
        "id": "games", "name": "Games",
        "template": {"id": "game-dev-studio", "version": "1.0.0", "git_sha": "a" * 40},
        "default_workflow": "game-delivery", "active_roles": session_hook.STUDIO_STEPS,
        "target_repo": {"path": str(project), "default_branch": "main"},
        "teams": [{"id": "gameplay", "name": "Gameplay", "role_ids": session_hook.STUDIO_STEPS,
                   "workflow_ids": ["game-delivery"]}],
    }), encoding="utf-8")
    _document(knowledge, "policy-private", "policy", tags=["collision", "movement"])
    _assign(root, "games", "gameplay", assigned_directory)
    snapshots = []

    def snapshot(repo, *, passive=False):
        snapshots.append((repo, passive))
        return {"head_sha": "fixture-head"}

    monkeypatch.setattr(session_hook.git_enforcement, "snapshot", snapshot)
    monkeypatch.chdir(project_subdirectory)
    task = "Assign role-gameplay-engineer to tune dash distance and wall collision"
    suggestion = cli("suggest-role", "--task", task)
    assert suggestion["suggested_role"] == "role-gameplay-engineer"
    assert (suggestion["org_id"], suggestion["team_id"], suggestion["workflow_id"]) == (
        "games", "gameplay", "game-delivery",
    )
    out = cli("admit", "--session", "game", "--task", task, "--auto-role", "--repo", str(root))
    assert out["role_id"] == "role-gameplay-engineer"
    assert out["team_id"] == "gameplay"
    assert out["studio_mode"] == "ticket"
    assert "policy-studio-authorization" in out["injected_ids"]
    assert "policy-secrets" in out["injected_ids"]
    assert "policy-private" not in out["injected_ids"]
    assert snapshots == [(project, True)]
    state_path = org / "data" / "role-sessions" / "game.json"
    before = json.loads(state_path.read_text(encoding="utf-8"))
    policy = next(knowledge.rglob("policy-studio-authorization.md"))
    policy.write_text(policy.read_text(encoding="utf-8") + "\nRenewed policy language.\n", encoding="utf-8")
    assert "Renewed policy language." not in cli("show", "--session", "game")["pack_text"]
    refreshed = cli("admit", "--session", "game", "--task", "Assign role-producer", "--auto-role")
    assert refreshed["role_id"] == "role-gameplay-engineer"
    assert refreshed["studio_mode"] == "ticket"
    assert "Renewed policy language." not in refreshed["pack_text"]
    assert "Renewed policy language." in cli("admit", "--session", "next", "--task", task, "--auto-role")["pack_text"]
    after = json.loads(state_path.read_text(encoding="utf-8"))
    for key in ("git_baseline", "turn", "admitted_at", "step"):
        assert after[key] == before[key]
    versions = after.pop("pack_versions")
    state_path.write_text(json.dumps(after), encoding="utf-8")  # As saved by an older version.
    assert cli("record", "--session", "game", "--actions", "read_file")["pack_versions"] == versions
    assert snapshots == [(project, True)] * 2
    assert not cli("admit", "--session", "outside", "--task", task, "--assigned-paths", "../outside", ok=False)["ok"]
    assert cli("show", "--session", "game")["team_id"] == "gameplay"
    assert "require Git checks" in cli(
        "record", "--session", "game", "--actions", "read_file", "--no-git-check", ok=False,
    )["error"]
    assert "conflicts" in cli("show", "--session", "game", "--repo", str(tmp_path), ok=False)["error"]
    monkeypatch.chdir(root)
    assert cli("show", "--session", "game", "--repo", str(project_subdirectory))["team_id"] == "gameplay"
    assert "team" in cli("show", "--session", "game", "--org", "games", ok=False)["error"]


def test_team_limits_default_workflow_roles_and_lifecycle(harness, tmp_path, monkeypatch):
    root, cli = harness
    knowledge = root / "knowledge"
    roles = ["role-writer", "role-editor"]
    for role in [*roles, "role-outsider"]:
        _document(knowledge, role, "role", allowed_tags=["writing"])
    _document(knowledge, "docs-release", "workflow", steps=roles, rework_roles=[roles[1]], rework_target=roles[0])
    _document(knowledge, "feature-delivery", "workflow", steps=["role-outsider"])
    _document(knowledge, "policy-outsider", "policy", tags=["writing"])
    (root / "data").mkdir()
    (root / "data" / "teams.yaml").write_text(yaml.safe_dump({"teams": [
        {"id": "docs", "name": "Docs", "role_ids": roles, "workflow_ids": ["docs-release"]},
        {"id": "other", "name": "Other", "role_ids": ["role-outsider"], "workflow_ids": ["feature-delivery"]},
    ]}), encoding="utf-8")
    project = tmp_path / "docs"
    project.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    _assign(root, "default", "docs", project)
    _assign(root, "default", "other", other)
    monkeypatch.chdir(project)
    for args in (
        ("admit", "--task", "docs", "--workflow", "feature-delivery"),
        ("admit", "--task", "docs", "--repo", str(other)),
        ("switch", "--role", "role-outsider"),
    ):
        assert not cli(*args, "--session", "docs", ok=False)["ok"]
    assert not cli("--knowledge-dir", str(knowledge), "suggest-role", "--task", "docs", ok=False)["ok"]
    monkeypatch.setenv("RR_ORG", "other")
    assert "conflicts" in cli("suggest-role", "--org", "default", "--task", "docs", ok=False)["error"]
    monkeypatch.delenv("RR_ORG")

    out = cli("admit", "--session", "docs", "--task", "write docs")
    assert out["workflow_id"] == "docs-release"
    assert "policy-outsider" not in out["injected_ids"]
    assert cli("record", "--session", "docs", "--actions", "read_file", "--outcome", "passed")["team_id"] == "docs"
    assert cli("handoff", "--session", "docs", "--text", "Ready for editing")["role_id"] == "role-editor"
    assert cli("rework", "--session", "docs", "--reason", "Fix grammar")["role_id"] == "role-writer"
    monkeypatch.chdir(other)
    assert "team" in cli("show", "--session", "docs", ok=False)["error"]
    _document(knowledge, "docs-update", "workflow", steps=["role-outsider"])
    team_path = root / "data" / "teams.yaml"
    teams = yaml.safe_load(team_path.read_text(encoding="utf-8"))
    teams["teams"][0]["workflow_ids"].append("docs-update")
    teams["teams"][0]["role_ids"].append("role-outsider")
    team_path.write_text(yaml.safe_dump(teams), encoding="utf-8")
    monkeypatch.chdir(project)
    assert "ambiguous" in cli("suggest-role", "--task", "docs", ok=False)["error"]
    assert cli("suggest-role", "--task", "docs", "--workflow", "docs-update")["workflow_id"] == "docs-update"
    assert not cli("switch", "--session", "docs", "--role", "role-outsider", ok=False)["ok"]
    assert not cli("admit", "--session", "other-role", "--task", "Assign role-outsider", "--auto-role",
                   "--workflow", "docs-release", ok=False)["ok"]
    _document(knowledge, "policy-new-writing", "policy")
    _document(knowledge, "role-writer", "role", required_ids=["policy-new-writing"])
    assert "policy-new-writing" not in cli("show", "--session", "docs")["required_ids"]
    assert "policy-new-writing" not in cli("admit", "--session", "docs", "--task", "write docs")["required_ids"]
    updated = cli("admit", "--session", "next", "--task", "write docs", "--workflow", "docs-release")
    assert "policy-new-writing" in updated["required_ids"]
    monkeypatch.chdir(root)
    out = cli("admit", "--session", "unmatched", "--task", "write docs")
    assert out["role_id"] == "role-outsider"
    assert "team_id" not in out


def test_open_session_keeps_its_role_limits_and_step_order_until_its_next_task(tmp_path):
    knowledge, data = tmp_path / "knowledge", tmp_path / "data"
    roles = ["role-writer", "role-editor", "role-checker"]
    for role in roles:
        _document(knowledge, role, "role", forbidden=["edit-code"])
    _document(knowledge, "release", "workflow", steps=roles)
    paths = {"knowledge_dir": knowledge, "data_dir": data, "repo": tmp_path}

    def admit(session, task="Write the notes"):
        return session_hook.admit_session(session, task, workflow_id="release", **paths)

    def saved(session, **changes):
        path = data / "role-sessions" / f"{session}.json"
        state = json.loads(path.read_text(encoding="utf-8")) | changes
        path.write_text(json.dumps(state), encoding="utf-8")
        return state

    for session in ("open", "older"):
        assert admit(session)["forbidden"] == ["edit-code"]
    older = saved("older")
    del older["workflow_plan"], older["pack_versions"]
    (data / "role-sessions" / "older.json").write_text(json.dumps(older), encoding="utf-8")
    started = saved("open")["pack_versions"]

    _document(knowledge, "role-writer", "role", forbidden=[])
    _document(knowledge, "release", "workflow", steps=["role-checker", "role-writer", "role-editor"])

    # Neither a repeated admission nor a switch to the same role may allow edits that were made while forbidden.
    assert admit("open")["forbidden"] == ["edit-code"]
    assert session_hook.switch_session("open", "role-writer", **paths)["forbidden"] == ["edit-code"]
    assert session_hook.record_session("open", [{"tool": "Edit", "path": "app.py"}], no_git_check=True, **paths)["compliant"] is False
    row = session_hook.record_session("open", ["read_file"], no_git_check=True, **paths)
    assert row["compliant"] and row["pack_versions"] == started
    assert admit("next")["role_id"] == "role-checker"
    assert saved("next")["pack_versions"].keys() == {"role-checker"}

    # The next step follows the order that the session started with. One without a saved order is found by its role.
    assert session_hook.handoff_session("open", "Done", **paths)["role_id"] == "role-editor"
    assert session_hook.handoff_session("older", "Done", **paths)["role_id"] == "role-editor"
    assert session_hook.handoff_session("open", "Done", **paths)["role_id"] == "role-checker"
    assert session_hook.handoff_session("open", "Done", **paths)["completed"]

    # A different task is new work, with the current role and steps.
    admit("changed")
    session_hook.switch_session("changed", "role-writer", **paths)
    _document(knowledge, "role-writer", "role", forbidden=["push"])
    _document(knowledge, "release", "workflow", steps=["role-writer", "role-checker"])
    assert admit("changed")["forbidden"] == []
    assert admit("changed", "Write the summary")["forbidden"] == ["push"]
    assert session_hook.handoff_session("changed", "Done", **paths)["role_id"] == "role-checker"


def test_a_new_task_cannot_allow_an_edit_made_while_it_was_forbidden(tmp_path):
    knowledge, repo = tmp_path / "knowledge", _init_git_repo(tmp_path)
    _document(knowledge, "role-writer", "role", forbidden=["edit-code"])
    _document(knowledge, "role-editor", "role")
    _document(knowledge, "release", "workflow", steps=["role-writer", "role-editor"])
    paths = {"knowledge_dir": knowledge, "data_dir": tmp_path / "data", "repo": repo}

    def admit(task, **options):
        return session_hook.admit_session("open", task, workflow_id="release", **paths, **options)

    def record():
        return session_hook.record_session("open", [{"tool": "Edit", "path": "src/app.py"}], **paths)

    assert admit("Review the notes")["forbidden"] == ["edit-code"]
    (repo / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    _document(knowledge, "role-writer", "role", forbidden=["push"])
    for task, options in (("Review the notes", {}), ("Review the notes", {"label": "Review"}), ("Fix the notes", {})):
        assert "edit-code" in admit(task, **options)["forbidden"]
        row = record()
        assert not row["compliant"] and "edit-code" in row["git_check"]["violations"]
    # A new session starts from the current files with the current rules.
    fresh = session_hook.admit_session("fresh", "Fix the notes", workflow_id="release", **paths)
    assert fresh["forbidden"] == ["push"]


def test_kept_rules_name_a_model_for_the_provider_in_use(tmp_path):
    knowledge = tmp_path / "knowledge"
    _document(knowledge, "role-writer", "role", model_hints={"xai": "xai/m1", "openai": "openai/m2"})
    _document(knowledge, "release", "workflow", steps=["role-writer"])

    def admit(provider):
        reply = session_hook.admit_session("open", "Write", workflow_id="release", provider=provider,
                                           knowledge_dir=knowledge, data_dir=tmp_path / "data", repo=tmp_path)
        return reply["model_hint"], reply["model_hint_source"]

    assert admit("xai") == ("xai/m1", "exact")
    assert admit("openai") == ("openai/m2", "exact")
    assert admit("gemini") == (None, "none")
    assert admit("xai") == ("xai/m1", "exact")


def test_managed_workflow_keeps_its_authoritative_entry_point(harness, tmp_path, monkeypatch):
    root, cli = harness
    knowledge = root / "knowledge"
    workflow = "feature-delivery-v2"
    (knowledge / "workflows").mkdir()
    shutil.copyfile(ROOT / "knowledge" / "workflows" / f"{workflow}.md", knowledge / "workflows" / f"{workflow}.md")
    for role in session_hook.DEFAULT_STEPS:
        _document(knowledge, role, "role")
    for policy in ("policy-auth", "policy-test-integrity", "policy-assigned-paths", "policy-dependency-verification"):
        _document(knowledge, policy, "policy")
    (root / "data").mkdir()
    (root / "data" / "teams.yaml").write_text(yaml.safe_dump({"teams": [{
        "id": "build", "name": "Build", "role_ids": session_hook.DEFAULT_STEPS, "workflow_ids": [workflow],
    }]}), encoding="utf-8")
    project = tmp_path / "build"
    project.mkdir()
    with pytest.raises(team_directories.SetupError, match="Managed workflows require the workflow controller"):
        _assign(root, "default", "build", project)
    _document(knowledge, "feature-delivery", "workflow", steps=session_hook.DEFAULT_STEPS)
    teams_path = root / "data" / "teams.yaml"
    teams = yaml.safe_load(teams_path.read_text(encoding="utf-8"))
    teams["teams"][0]["workflow_ids"].append("feature-delivery")
    teams_path.write_text(yaml.safe_dump(teams), encoding="utf-8")
    _assign(root, "default", "build", project)
    monkeypatch.chdir(project)
    error = cli("admit", "--session", "managed", "--task", "build", "--workflow", workflow, ok=False)["error"]
    assert "unavailable" in error
    assert error.startswith("REFUSE_MANAGED") and f"workflow preview --workflow {workflow}" in error
    assert "Do not record" in error
    assert "REFUSE_MANAGED" in cli("workflow", "preview", "--task", "build", ok=False)["error"]
    assert "target repository" in cli("workflow", "preview", "--task", "build", "--workflow", workflow,
                                      ok=False)["error"]
    assert not (root / "data" / "role-sessions").exists()
    monkeypatch.chdir(root)
    assert "REFUSE_ROLLOUT" in cli(
        "workflow", "preview", "--task", "build", "--workflow", workflow, ok=False,
    )["error"]


@pytest.fixture
def managed_project(harness, tmp_path, monkeypatch):
    from test_workflow_access import _fixture, enable_rollout

    root, cli = harness
    _fixture(root, monkeypatch)
    org = root / "orgs" / "studio"
    shutil.copytree(root / "knowledge", org / "knowledge")
    _document(org / "knowledge", "local", "workflow", steps=["role-first"])
    project = tmp_path / "project"
    (project / "nested").mkdir(parents=True)
    manifest = {
        "id": "studio", "name": "Studio", "default_workflow": "local", "active_roles": ["role-first"],
        "target_repo": {"path": str(project), "default_branch": "main"},
        "teams": [{"id": name, "name": name, "role_ids": ["role-first"], "workflow_ids": ["local", "managed"]}
                  for name in ("art", "design")],
    }
    (org / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    config = enable_rollout(root, monkeypatch, "studio")
    settings = json.loads(config.read_text(encoding="utf-8"))
    settings["organizations"][0]["repository_id"] = str(project.resolve())
    config.write_text(json.dumps(settings), encoding="utf-8")
    _assign(root, "studio", "art", project)
    monkeypatch.chdir(project / "nested")
    return org, cli, config


def test_directory_controller_binds_team_for_preview_and_start(managed_project):
    org, cli, _ = managed_project
    args = ("--workflow", "managed", "--task", "Implement the fixture")
    assert cli("suggest-role", "--task", "build")["workflow_id"] == "local"
    assert cli("workflow", "preview", *args)["preview"]["team_id"] == "art"
    assert not (org / "data" / session_hook.STORE_FILENAME).exists()
    run = cli("workflow", "start", "--run", "team-run", *args)["run"]
    assert run["repository_id"] == str(Path.cwd().parent)
    assert (run["organization_id"], run["team_id"], run["workflow_id"]) == ("studio", "art", "managed")
    assert run["status"] == "ready"
    assert not (org / "data" / "role-sessions").exists()


def test_directory_controller_rejects_scope_and_authorization_changes(managed_project, monkeypatch):
    org, cli, config = managed_project
    start = ("workflow", "start", "--run", "team-run", "--task", "Implement the fixture")
    flow = ("--workflow", "managed")
    for args in ((), ("--workflow", "local"), ("--workflow", "unknown"), (*flow, "--team", "design"),
                 (*flow, "--org", "default")):
        assert not cli(*start, *args, ok=False)["ok"]
    assert "REFUSE_MANAGED" in cli("workflow", "inspect", "--run", "team-run", *flow, ok=False)["error"]
    assert "REFUSE_MANAGED" not in cli("suggest-role", "--task", "build", "--workflow", "unknown", ok=False)["error"]
    with monkeypatch.context() as patch:
        patch.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        assert "REFUSE_OPERATOR" in cli(*start, *flow, ok=False)["error"]
    route = team_directories.match_team(org.parents[1], Path.cwd())
    for changed in (None, replace(route, managed_workflow_ids=())):
        with monkeypatch.context() as patch:
            routes = iter((route, changed))
            patch.setattr(team_directories, "match_team", lambda *_: next(routes))
            assert "Directory team changed" in cli(*start, *flow, ok=False)["error"]
    settings = json.loads(config.read_text(encoding="utf-8"))
    settings["organizations"][0]["enabled"] = False
    config.write_text(json.dumps(settings), encoding="utf-8")
    assert "REFUSE_ROLLOUT" in cli(*start, *flow, ok=False)["error"]
    manifest = org / "org.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + "excluded_ids: [managed]\n", encoding="utf-8")
    assert "REFUSE_TEAM" in cli(*start, *flow, ok=False)["error"]
    assert "REFUSE_MANAGED" not in cli("suggest-role", "--task", "build", *flow, ok=False)["error"]
    assert not (org / "data" / session_hook.STORE_FILENAME).exists()
    assert not (org / "data" / "role-sessions").exists()


def _artist_org(harness, tmp_path):
    from test_studio_handoff import git_project

    root, _ = harness
    project = git_project(tmp_path / "game")
    org = root / "orgs" / "games"
    knowledge = org / "knowledge"
    shutil.copytree(ROOT / "templates" / "game-dev-studio" / "knowledge", knowledge)
    tickets = {"role-environment": ["Art/World/", "Proof/World/"], "role-character": ["Art/Cast/"]}
    for role in [*tickets, "role-extra"]:
        _document(knowledge, role, "role", required_ids=["policy-assigned-paths"])
    roles = [*session_hook.STUDIO_STEPS, *tickets, "role-extra"]
    (org / "org.yaml").write_text(yaml.safe_dump({
        "id": "games", "name": "Games", "default_workflow": "game-delivery", "active_roles": roles,
        "template": {"id": "game-dev-studio", "version": "1.0.0", "git_sha": "a" * 40},
        "target_repo": {"path": str(project), "default_branch": "main"},
        "teams": [{"id": "art", "name": "Art", "role_ids": list(roles), "workflow_ids": ["game-delivery"]}],
    }), encoding="utf-8")
    _document(knowledge, "game-delivery", "workflow", steps=session_hook.STUDIO_STEPS, ticket_roles=tickets)
    return org, team_directories.TeamRoute("games", "art", ("game-delivery",), tuple(roles), (), project)


@pytest.fixture
def artist_org(harness, tmp_path):
    return _artist_org(harness, tmp_path)


@pytest.fixture
def artist_project(harness, tmp_path, monkeypatch):
    root, cli = harness
    org, route = _artist_org(harness, tmp_path)
    project = route.directory
    _assign(root, "games", "art", project)
    monkeypatch.chdir(project)
    return cli, org, project


def test_studio_starts_plain_changes_with_an_editor(artist_org):
    org, route = artist_org
    knowledge = org / "knowledge"
    team = session_hook._TeamAdmission(route, (), frozenset())
    for role, keywords in [
        ("role-character", ["militia figure", "portrait"]),
        ("role-environment", ["walls", "gates", "landscape"]),
        ("role-extra", ["kiln branch"]),
    ]:
        _document(knowledge, role, "role", routing_keywords=keywords, required_ids=["policy-assigned-paths"])

    def choose(task):
        return session_hook.choose_start_role(task, knowledge, team=team)

    for task in [
        "Assign role-reviewer to fix the storm", "Plan the storm effects", "Review the storm",
        "Test the storm", "Run a security check", "Explain how to export the portrait",
        "Can I import the walls?", "Merge the branch or wait?", "Fix the storm. No edits.",
        "Update me on the portrait", "Improve the review of the walls", "What would improve the portrait?",
    ]:
        assert choose(task) == session_hook.suggest_role(task, knowledge, team=team)
    assert choose("Paint a portrait and a landscape")["suggested_role"] == "role-producer"
    assert choose("Import a portrait and a landscape from the branch")["suggested_role"] == "role-producer"
    requests = {
        "Model an environment": "role-gameplay-engineer",
        "Model the new militia figure in Blender and export it": "role-character",
        "Import the walls and gates from the finished branch into the main folder": "role-environment",
        "Merge the checked kiln branch into the baseline": "role-gameplay-engineer",
        "Can you make the storm look better in Unity?": "role-gameplay-engineer",
        "Export the portrait": "role-character",
        "Improve the portrait": "role-character",
        "Please polish the walls": "role-environment",
        "Update the movement logic": "role-gameplay-engineer",
        "Write a script to import the walls": "role-gameplay-engineer",
        "Fix the bug where units walk through walls": "role-gameplay-engineer",
        "Fix the dash trail": "role-ui-effects-artist",
    }
    assert {task: choose(task)["suggested_role"] for task in requests} == requests

    _document(knowledge, "game-delivery", "workflow", steps=session_hook.STUDIO_STEPS)
    assert choose("Import the walls from the branch")["suggested_role"] == "role-gameplay-engineer"


def test_studio_chooses_the_specialist_with_a_clear_lead(artist_org):
    org, route = artist_org
    knowledge = org / "knowledge"
    team = session_hook._TeamAdmission(route, (), frozenset())
    _document(knowledge, "role-character", "role", tags=["militia"], routing_keywords=["militia figure"],
              output_contract="Export the figure", required_ids=["policy-assigned-paths"])
    _document(knowledge, "role-environment", "role", tags=["blender"], routing_keywords=["export"],
              required_ids=["policy-assigned-paths"])
    task = "Model the new militia figure in Blender and export it"
    assert session_hook._SEVERAL in session_hook.suggest_role(task, knowledge, team=team)["matched_signals"]
    assert session_hook.choose_start_role(task, knowledge, team=team)["suggested_role"] == "role-character"


def test_plain_import_outside_studio_keeps_the_suggestion():
    task = "Import the walls from the branch"
    assert session_hook.choose_start_role(task, ROOT / "knowledge") == session_hook.suggest_role(task, ROOT / "knowledge")


@pytest.mark.parametrize("role,claim", [("role-environment", "Art/World/Town/"), ("role-character", "Art/Cast/a.txt")])
def test_named_specialist_ticket_lifecycle(artist_project, role, claim):
    cli, org, project = artist_project
    task = ("--task", f"Assign {role} to prepare art")
    assert cli("suggest-role", *task)["suggested_role"] == role
    args = ("--session", "artist")
    result = cli("admit", *args, *task, "--auto-role", "--assigned-paths", claim)
    assert (result["role_id"], result["studio_mode"], result["assigned_paths"]) == (role, "ticket", [claim])
    assert "policy-assigned-paths" in result["injected_ids"]
    assert cli("admit", *args, "--task", "Continue")["role_id"] == role
    assert cli("show", *args)["assigned_paths"] == [claim]
    assert not cli("admit", *args, *task, "--assigned-paths", "Art/", ok=False)["ok"]
    target = project / claim
    if claim.endswith("/"):
        target /= "model.txt"
    target.parent.mkdir(parents=True)
    target.write_text("candidate", encoding="utf-8")
    assert cli("record", *args, "--actions", "edit_file", "--shell-ran", "--outcome", "passed")["passed"]
    assert not cli("handoff", *args, "--text", "Skip review", ok=False)["ok"]
    assert not cli("rework", *args, "--reason", "Switch", ok=False)["ok"]
    assert session_hook.load_workflow_steps(org / "knowledge", "game-delivery") == session_hook.STUDIO_STEPS
    _document(org / "knowledge", "game-delivery", "workflow", steps=session_hook.STUDIO_STEPS)
    assert "unavailable" in cli("show", *args, ok=False)["error"]
    assert "unavailable" in cli("admit", *args, *task, ok=False)["error"]


def test_specialist_ticket_requires_explicit_role_and_bounded_paths(artist_project, monkeypatch):
    cli, org, project = artist_project
    args = ("admit", "--session", "check", "--task", "Assign role-environment")
    assert "--auto-role" in cli(*args, ok=False)["error"]
    for role in ("role-extra", "role-environment and role-character"):
        assert cli("suggest-role", "--task", f"Assign {role}", ok=False)["error_code"] == "REFUSE_ROLE"
    assert cli("suggest-role", "--task", "Model an environment")["suggested_role"] in session_hook.STUDIO_STEPS
    for claim in ("Art/", "Art/Worlds/", "Art/World/../Cast/a", "Art/World/*", "Art/World/,Art/Cast/"):
        assert not cli(*args, "--auto-role", "--assigned-paths", claim, ok=False)["ok"]
    with monkeypatch.context() as patch:
        def linked(*args, **kw):
            raise ValueError("linked directory")
        patch.setattr(session_hook.git_enforcement, "_broker_path_stat", linked)
        assert not cli(*args, "--auto-role", "--assigned-paths", "Art/World/a", ok=False)["ok"]
    assert not (org / "data" / "role-sessions" / "check.json").exists()
    assert cli(*args, "--auto-role")["role_id"] == "role-environment"
    assert not cli("assign", "--session", "check", "--assigned-paths", "Art/Cast/", ok=False)["ok"]
    shown = cli("show", "--session", "check")
    assert shown["assigned_paths"] == [] and "This ticket is read-only" in shown["pack_text"]
    (project / "unexpected.txt").write_text("unassigned", encoding="utf-8")
    row = cli("record", "--session", "check", "--actions", "edit_file", "--shell-ran", "--outcome", "passed")
    assert not row["passed"] and "assigned-paths" in row["git_check"]["violations"]


@pytest.mark.parametrize("claim", ["Art/World", "Art/World/Town"])
@pytest.mark.parametrize("exists", [True, False])
def test_specialist_folder_needs_no_final_slash(artist_project, claim, exists):
    cli, _, project = artist_project
    if exists:
        (project / claim).mkdir(parents=True)
    args = ("admit", "--task", "Assign role-environment", "--auto-role", "--assigned-paths")
    assert cli(*args, claim, "--session", "art")["assigned_paths"] == [claim]
    (project / claim).mkdir(parents=True, exist_ok=True)
    (project / claim / "model.txt").write_text("candidate", encoding="utf-8")
    assert cli("record", "--session", "art", "--actions", "edit_file", "--shell-ran", "--outcome", "passed")["passed"]
    for number, other in enumerate(("Art", "Art/World2", "Art/Cast")):
        assert not cli(*args, other, "--session", f"other-{number}", ok=False)["ok"]


def test_specialist_needs_active_team_membership_and_valid_roots(artist_project):
    cli, org, _ = artist_project
    manifest = org / "org.yaml"
    original = manifest.read_text(encoding="utf-8")
    role = "role-environment"
    for restriction in ("excluded", "inactive", "unassigned"):
        config = yaml.safe_load(original)
        config["teams"][0]["role_ids"].remove(role)
        if restriction != "unassigned":
            config["active_roles"].remove(role)
        if restriction == "excluded":
            config["excluded_ids"] = [role]
        manifest.write_text(yaml.safe_dump(config), encoding="utf-8")
        assert cli("suggest-role", "--task", f"Assign {role}", ok=False)["error_code"] == "REFUSE_ROLE"
    manifest.write_text(original, encoding="utf-8")
    for roots in ([], ["Art"], ["Art/../"], "Art/"):
        _document(org / "knowledge", "game-delivery", "workflow", steps=session_hook.STUDIO_STEPS,
                  ticket_roles={role: roots})
        assert cli("suggest-role", "--task", f"Assign {role}", ok=False)["error_code"] == "REFUSE_ROLE"
