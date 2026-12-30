import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

from pipeline import orgs
from pipeline.export_ui import export_ui
from pipeline.org_context import resolve_org
from pipeline.team_setup import SetupError, add_team_workflow, create_organization, create_team


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "engine"
    (root / "packages" / "pipeline" / "src" / "pipeline").mkdir(parents=True)
    (root / "pyproject.toml").touch()
    shutil.copyfile(ROOT / ".gitignore", root / ".gitignore")
    starter = ROOT / "templates" / orgs.DEFAULT_TEMPLATE
    shutil.copytree(starter / "knowledge", root / "knowledge")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def _run(checkout, *args, raw):
    return subprocess.run(
        [sys.executable, "-B", "-m", "pipeline.team_setup", *args],
        input=raw, capture_output=True, cwd=checkout,
    )


def test_empty_org_is_ignored_and_exports_empty_knowledge(checkout, tmp_path):
    result = _run(
        checkout, "--org", "default", "create-organization",
        raw=b'{"id":"blank","name":"Blank","template":"empty"}',
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"ok": True, "id": "blank"}
    org = resolve_org(checkout, "blank")
    assert org.manifest.active_roles == []
    assert org.manifest.shared_policies == []
    assert org.manifest.default_workflow is None
    assert org.manifest.template is None and org.manifest.target_repo is None
    assert not list(org.knowledge_dir.rglob("*.md"))
    assert not (org.data_dir / "teams.yaml").exists()
    ignored = subprocess.run(
        ["git", "-C", str(checkout), "check-ignore", "--",
         "orgs/blank/org.yaml", "orgs/blank/.gitignore", "orgs/.create/lock",
         "data/.teams.yaml.interrupted.tmp"],
        capture_output=True, text=True, check=True,
    )
    assert len(ignored.stdout.splitlines()) == 4
    dest = tmp_path / "out"
    export_ui(dest, org=org)
    snapshot = json.loads((dest / "workflow.json").read_text(encoding="utf8"))
    assert snapshot["team_maps"] == {"current": {"roles": [], "policies": [], "workflows": []}}
    assert snapshot["teams"] == snapshot["workflows"] == snapshot["sessions"] == []


def test_game_org_requires_local_git_root_and_uses_starter(checkout, tmp_path, monkeypatch):
    shutil.copytree(ROOT / "templates" / orgs.GAME_STUDIO_TEMPLATE, checkout / "templates" / orgs.GAME_STUDIO_TEMPLATE)
    request = {"id": "studio", "name": "Studio", "template": orgs.GAME_STUDIO_TEMPLATE}
    for invalid in (None, "relative/path", "//invalid.invalid/share/project", r"\\?\C:\project", str(tmp_path)):
        with pytest.raises(SetupError, match="local Git checkout"):
            create_organization(checkout, "default", {**request, "target_repo": invalid})
    assert not (checkout / "orgs").exists()
    target = tmp_path / "game"
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    pointer = tmp_path / "pointer"
    pointer.mkdir()
    pointer.joinpath(".git").write_text("gitdir: //invalid.invalid/share/project\n", encoding="utf8")
    with pytest.raises(SetupError, match="local Git checkout"):
        create_organization(checkout, "default", {**request, "target_repo": str(pointer)})

    def code_checkout_git(args, **kwargs):
        if "ls-files" in args:
            assert args[-1] == ":(icase,literal)orgs/studio"
            return subprocess.CompletedProcess(args, 0, stdout=b"")
        assert args == ["git", "-C", str(checkout), "rev-parse", "HEAD"]
        return subprocess.CompletedProcess(args, 0, stdout="example-source\n")

    monkeypatch.setattr(orgs.subprocess, "run", code_checkout_git)
    payload = {**request, "target_repo": str(target)}
    assert create_organization(checkout, "default", payload) == {"ok": True, "id": "studio"}
    org = resolve_org(checkout, "studio")
    assert org.target_repo_root == target
    assert org.manifest.active_roles
    assert org.manifest.template.id == orgs.GAME_STUDIO_TEMPLATE
    assert yaml.safe_load((org.data_dir / "teams.yaml").read_text(encoding="utf8"))["teams"] == [{
        "id": "game-dev-studio", "name": "Game Dev Studio", "derive_roles": True,
        "role_ids": org.manifest.active_roles, "workflow_ids": ["game-delivery"],
    }]
    with pytest.raises(SetupError, match="already exists"):
        create_organization(checkout, "default", payload)
    with pytest.raises(SetupError, match="from Default"):
        create_organization(checkout, "studio", {**payload, "id": "studio-copy"})


def _named_org(root):
    org = root / "orgs" / "studio"
    knowledge = org / "knowledge"
    knowledge.mkdir(parents=True)
    (org / "data").mkdir()
    manifest = {
        "id": "studio", "name": "Studio", "active_roles": ["role-play", "role-review", "role-audio"],
        "teams": [{"id": "old", "name": "Old", "role_ids": ["role-review"], "workflow_ids": []}],
    }
    (org / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf8")
    for role in ("role-play", "role-review", "role-audio", "role-disabled"):
        (knowledge / f"{role}.md").write_text(f"---\nid: {role}\ntype: role\n---\n", encoding="utf8")
    for flow_id, roles in {
        "release": ["role-play", "role-review"],
        "audit": ["role-review"],
        "disabled": ["role-disabled"],
    }.items():
        frontmatter = yaml.safe_dump({"id": flow_id, "type": "workflow", "steps": roles})
        (knowledge / f"{flow_id}.md").write_text(f"---\n{frontmatter}---\n", encoding="utf8")
    return org


def test_only_dashboard_seeds_engineering_starter_team(checkout, monkeypatch):
    shutil.copytree(ROOT / "templates" / orgs.DEFAULT_TEMPLATE, checkout / "templates" / orgs.DEFAULT_TEMPLATE)

    def code_checkout_git(args, **kwargs):
        if "ls-files" in args:
            return subprocess.CompletedProcess(args, 0, stdout=b"")
        return subprocess.CompletedProcess(args, 0, stdout="example-source\n")

    monkeypatch.setattr(orgs.subprocess, "run", code_checkout_git)
    create_organization(checkout, "default", {"id": "engineering", "name": "Product", "template": orgs.DEFAULT_TEMPLATE})
    orgs.create(checkout, "legacy", "Legacy")
    team_path = checkout / "orgs/engineering/data/teams.yaml"
    teams = yaml.safe_load(team_path.read_text(encoding="utf8"))["teams"]
    assert len(teams) == 1
    assert teams[0]["id"] == "engineering" and teams[0]["derive_roles"] is True
    assert teams[0]["workflow_ids"] == ["feature-delivery"]
    assert {"role-planner", "role-tester", "role-reviewer"} <= set(teams[0]["role_ids"])
    assert not (checkout / "orgs/legacy/data/teams.yaml").exists()


def test_team_must_match_workflows_and_preserve_manifest_and_local_teams(checkout, tmp_path):
    studio = _named_org(checkout)
    manifest_bytes = (studio / "org.yaml").read_bytes()
    legacy = {"id": "saved", "name": "Saved", "role_ids": ["role-review"], "workflow_ids": []}
    team_data = studio / "data" / "teams.yaml"
    team_data.write_text(yaml.safe_dump({"teams": [legacy]}), encoding="utf8")
    original = team_data.read_bytes()
    request = {
        "id": "release-team", "name": "Release Team", "role_ids": ["role-play", "role-review"],
        "workflow_ids": ["release", "audit"],
    }
    for invalid in (
        {"role_ids": ["role-play"]}, {"role_ids": ["role-play", "role-review", "role-audio"]},
        {"workflow_ids": []}, {"role_ids": []}, {"workflow_ids": ["disabled"]},
        {"workflow_ids": ["missing"]}, {"id": "old"}, {"id": "saved"}, {"id": "../invalid"},
    ):
        with pytest.raises(SetupError):
            create_team(checkout, "studio", {**request, **invalid})
    assert team_data.read_bytes() == original
    assert create_team(checkout, "studio", request) == {"ok": True, "id": request["id"], "team": request}
    assert (studio / "org.yaml").read_bytes() == manifest_bytes
    assert yaml.safe_load(team_data.read_text(encoding="utf8")) == {
        "teams": [legacy, {**request, "derive_roles": True}],
    }
    dest = tmp_path / "out"
    export_ui(dest, org=resolve_org(checkout, "studio"))
    snapshot = json.loads((dest / "workflow.json").read_text(encoding="utf8"))
    assert [team["id"] for team in snapshot["teams"]] == ["old", "saved", "release-team"]
    assert snapshot["workflow_assignment_team_ids"] == ["release-team"]
    assert not (checkout / "data" / "teams.yaml").exists()


def test_create_empty_local_team_then_add_first_workflow(checkout, tmp_path):
    studio = _named_org(checkout)
    manifest_bytes = (studio / "org.yaml").read_bytes()
    request = {"id": "unassigned", "name": "Unassigned", "role_ids": [], "workflow_ids": []}

    assert create_team(checkout, "studio", request) == {"ok": True, "id": "unassigned", "team": request}
    team_path = studio / "data" / "teams.yaml"
    assert yaml.safe_load(team_path.read_text(encoding="utf8")) == {
        "teams": [{**request, "derive_roles": True}],
    }
    assert (studio / "org.yaml").read_bytes() == manifest_bytes
    assert not (checkout / "data" / "teams.yaml").exists()

    for index, invalid in enumerate((
        {"role_ids": ["role-review"]},
        {"workflow_ids": ["audit"]},
        {"role_ids": None},
        {"workflow_ids": None},
    )):
        with pytest.raises(SetupError):
            create_team(checkout, "studio", {**request, "id": f"invalid-{index}", **invalid})
    assert yaml.safe_load(team_path.read_text(encoding="utf8"))["teams"] == [
        {**request, "derive_roles": True},
    ]

    out = tmp_path / "out"
    export_ui(out, org=resolve_org(checkout, "studio"))
    snapshot = json.loads((out / "workflow.json").read_text(encoding="utf8"))
    assert {team["id"]: team["workflow_ids"] for team in snapshot["teams"]} == {
        "old": [], "unassigned": [],
    }

    result = add_team_workflow(
        checkout, "studio", {"team_id": "unassigned", "workflow_id": "audit"},
    )
    expected = {**request, "role_ids": ["role-review"], "workflow_ids": ["audit"]}
    assert result == {"ok": True, "team": expected}
    assert yaml.safe_load(team_path.read_text(encoding="utf8"))["teams"] == [
        {**expected, "derive_roles": True},
    ]
    assert (studio / "org.yaml").read_bytes() == manifest_bytes
    assert not (checkout / "data" / "teams.yaml").exists()

    export_ui(out, org=resolve_org(checkout, "studio"))
    snapshot = json.loads((out / "workflow.json").read_text(encoding="utf8"))
    assert {team["id"]: team["workflow_ids"] for team in snapshot["teams"]} == {
        "old": [], "unassigned": ["audit"],
    }


def test_workflow_changes_update_team_roles_and_policy_links(checkout, tmp_path):
    studio = _named_org(checkout)
    manifest_path = studio / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf8"))
    old = manifest["teams"][0]
    old.update(role_ids=["role-play", "role-review"], workflow_ids=["release"])
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf8")
    knowledge = studio / "knowledge"
    for role in ("role-play", "role-review", "role-audio"):
        policy = role.replace("role-", "policy-")
        (knowledge / f"{policy}.md").write_text(f"---\nid: {policy}\ntype: policy\n---\n", encoding="utf8")
        frontmatter = yaml.safe_dump({"id": role, "type": "role", "required_ids": [policy]})
        (knowledge / f"{role}.md").write_text(f"---\n{frontmatter}---\n", encoding="utf8")
    create_team(checkout, "studio", {**old, "id": "new", "name": "New"})
    dest = tmp_path / "out"

    def snapshot():
        export_ui(dest, org=resolve_org(checkout, "studio"))
        payload = json.loads((dest / "workflow.json").read_text(encoding="utf8"))
        policies_by_role = {role["id"]: role["policies"] for role in payload["team_maps"]["current"]["roles"]}
        old_team, new_team = payload["teams"]
        return old_team, new_team, {policy for role in new_team["role_ids"] for policy in policies_by_role[role]}

    old_team, new_team, team_policies = snapshot()
    assert old_team == old
    assert new_team["role_ids"] == ["role-play", "role-review"]
    assert team_policies == {"policy-play", "policy-review"}

    workflow = knowledge / "release.md"
    workflow.write_text("---\nid: release\ntype: workflow\nsteps: [role-audio]\n---\n", encoding="utf8")
    old_team, new_team, team_policies = snapshot()
    assert old_team == {**old, "workflow_ids": []}
    assert new_team["role_ids"] == ["role-audio"]
    assert new_team["workflow_ids"] == ["release"]
    assert team_policies == {"policy-audio"}

    workflow.unlink()
    _, new_team, team_policies = snapshot()
    assert new_team["role_ids"] == new_team["workflow_ids"] == []
    assert not team_policies


@pytest.mark.parametrize("raw", [
    b'{"id":"secret-duplicate","id":"second"}', b"[]", b'{"value":NaN}',
    b'{} trailing', b" " * (16 * 1024 + 1), b'{"id":"\xff"}',
])
def test_invalid_cli_request_is_a_safe_json_error(checkout, raw):
    process = _run(checkout, "--org", "default", "create-organization", raw=raw)
    assert process.returncode != 0
    assert not process.stderr and b"secret-duplicate" not in process.stdout
    assert json.loads(process.stdout)["ok"] is False
    assert not (checkout / "orgs").exists()


def test_invalid_or_linked_team_data_is_not_replaced(checkout, tmp_path):
    studio = _named_org(checkout)
    settings = studio / "data" / "teams.yaml"
    request = {"id": "review", "name": "Review", "role_ids": ["role-review"], "workflow_ids": ["audit"]}
    for original in (b"teams: []\nteams: []\n", b"teams: [malformed"):
        settings.write_bytes(original)
        with pytest.raises(ValueError, match="invalid or unsafe"):
            create_team(checkout, "studio", request)
        assert settings.read_bytes() == original
    outside = tmp_path / "outside.yaml"
    outside.write_bytes(b"teams: []\n")
    settings.unlink()
    os.link(outside, settings)
    with pytest.raises(ValueError, match="invalid or unsafe"):
        create_team(checkout, "studio", request)
    assert outside.read_bytes() == b"teams: []\n"


def test_setup_rejects_an_id_with_tracked_files(checkout, monkeypatch):
    def tracked_path(args, **kwargs):
        assert args[-1] == ":(icase,literal)orgs/blank"
        return subprocess.CompletedProcess(args, 0, stdout=b"orgs/blank/org.yaml\0")

    monkeypatch.setattr(orgs.subprocess, "run", tracked_path)
    with pytest.raises(orgs.TrackedSetupPathError):
        create_organization(checkout, "default", {"id": "blank", "name": "Blank", "template": "empty"})
    assert not (checkout / "orgs" / "blank").exists()


def test_concurrent_team_creators_preserve_both_updates(checkout):
    _named_org(checkout)
    requests = [
        {"id": team_id, "name": team_id, "role_ids": ["role-review"], "workflow_ids": ["audit"]}
        for team_id in ("first", "second")
    ]
    args = [sys.executable, "-B", "-m", "pipeline.team_setup", "--org", "studio", "create-team"]
    with (
        subprocess.Popen(args, cwd=checkout, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as first,
        subprocess.Popen(args, cwd=checkout, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as second,
    ):
        first.stdin.write(json.dumps(requests[0]).encode())
        first.stdin.close()
        second_result, _ = second.communicate(json.dumps(requests[1]).encode(), timeout=30)
        assert second.returncode == 0, second_result
        assert first.wait(timeout=30) == 0, first.stdout.read()
    data = yaml.safe_load((checkout / "orgs/studio/data/teams.yaml").read_text(encoding="utf8"))
    assert {team["id"] for team in data["teams"]} == {"first", "second"}


def _workflow_link_setup(checkout):
    studio = _named_org(checkout)
    team = {"id": "local", "name": "Local", "role_ids": ["role-review"], "workflow_ids": ["audit"]}
    create_team(checkout, "studio", team)
    return studio, team


def _studio_workflow(studio, workflow_id, **fields):
    metadata = {"id": workflow_id, "type": "workflow", "steps": ["role-audio"], **fields}
    (studio / "knowledge" / f"{workflow_id}.md").write_text(
        f"---\n{yaml.safe_dump(metadata)}---\n", encoding="utf8",
    )


def test_link_workflow_refreshes_participants_and_preserves_membership_order(checkout, tmp_path):
    studio, team = _workflow_link_setup(checkout)
    other = {**team, "id": "other", "name": "Other"}
    create_team(checkout, "studio", other)
    _studio_workflow(
        studio, "audio-review", schema_version=2,
        steps=[{
            "step_id": "listen", "role_id": "role-audio", "required_policy_ids": [],
            "exclusive_paths": [], "output_contract": "audio-report-v1",
            "required_checks": ["artifact-nonempty"], "attempt_limit": 1,
        }],
        budgets={"max_corrective_retries_per_edge": 1, "max_rejection_events": 2, "max_transport_retries": 1},
        completion={"hook_id": "none", "require_all_steps_accepted": True},
    )
    settings = studio / "data" / "teams.yaml"
    original_manifest = (studio / "org.yaml").read_bytes()
    original_workflow = (studio / "knowledge/audio-review.md").read_bytes()
    request = {"team_id": team["id"], "workflow_id": "audio-review"}
    expected = {**team, "role_ids": ["role-review", "role-audio"], "workflow_ids": ["audit", "audio-review"]}

    result = _run(checkout, "--org", "studio", "add-team-workflow", raw=json.dumps(request).encode())
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"ok": True, "team": expected}
    stored = settings.read_bytes()
    assert yaml.safe_load(stored)["teams"] == [{**expected, "derive_roles": True}, {**other, "derive_roles": True}]
    assert add_team_workflow(checkout, "studio", request) == {"ok": True, "team": expected}
    assert settings.read_bytes() == stored
    assert (studio / "org.yaml").read_bytes() == original_manifest
    assert (studio / "knowledge/audio-review.md").read_bytes() == original_workflow

    out = tmp_path / "out"
    org = resolve_org(checkout, "studio")
    assert org.manifest.default_workflow == "feature-delivery"
    export_ui(out, org=org)
    snapshot = json.loads((out / "workflow.json").read_text(encoding="utf8"))
    assert snapshot["teams"][1:] == [expected, other]


def test_link_workflow_rejects_unavailable_definitions_and_nonlocal_or_fixed_teams(checkout):
    studio, team = _workflow_link_setup(checkout)
    manifest_path = studio / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_bytes())
    manifest["teams"][0]["derive_roles"] = True
    manifest["excluded_ids"] = ["excluded"]
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf8")
    settings = studio / "data" / "teams.yaml"
    entries = yaml.safe_load(settings.read_bytes())
    entries["teams"] += [{**team, "id": "fixed"}, {**team, "id": "old", "derive_roles": True}]
    settings.write_text(yaml.safe_dump(entries), encoding="utf8")
    stored = settings.read_bytes()
    _studio_workflow(studio, "inactive", active=False)
    _studio_workflow(studio, "excluded")
    _studio_workflow(studio, "preview", preview_only=True)
    _studio_workflow(studio, "other-org", organization_id="other-org")
    _studio_workflow(studio, "invalid", steps=["missing-role"])
    _studio_workflow(checkout, "default-only", steps=["role-implementer"])
    for workflow in ("missing", "disabled", "inactive", "excluded", "preview", "other-org", "invalid", "default-only"):
        with pytest.raises(SetupError, match="existing workflow with active participants"):
            add_team_workflow(checkout, "studio", {"team_id": team["id"], "workflow_id": workflow})
    for team_id in ("old", "fixed", "missing"):
        with pytest.raises(SetupError, match="local team with derived roles"):
            add_team_workflow(checkout, "studio", {"team_id": team_id, "workflow_id": "release"})
    assert settings.read_bytes() == stored
    assert not (checkout / "data" / "teams.yaml").exists()


def test_link_workflow_leaves_tracked_settings_untouched(checkout, monkeypatch):
    studio, team = _workflow_link_setup(checkout)
    settings = studio / "data" / "teams.yaml"
    stored = settings.read_bytes()

    def tracked_path(args, **kwargs):
        assert args[-1] == ":(icase,literal)orgs/studio/data/teams.yaml"
        return subprocess.CompletedProcess(args, 0, stdout=b"orgs/studio/data/teams.yaml\0")

    monkeypatch.setattr(orgs.subprocess, "run", tracked_path)
    with pytest.raises(orgs.TrackedSetupPathError):
        add_team_workflow(checkout, "studio", {"team_id": team["id"], "workflow_id": "release"})
    assert settings.read_bytes() == stored


def test_concurrent_workflow_links_preserve_both_updates(checkout):
    studio, team = _workflow_link_setup(checkout)
    _studio_workflow(studio, "audio-review")
    args = [sys.executable, "-B", "-m", "pipeline.team_setup", "--org", "studio", "add-team-workflow"]
    with (
        subprocess.Popen(args, cwd=checkout, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as first,
        subprocess.Popen(args, cwd=checkout, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as second,
    ):
        first.stdin.write(json.dumps({"team_id": team["id"], "workflow_id": "release"}).encode())
        first.stdin.close()
        second_result, _ = second.communicate(
            json.dumps({"team_id": team["id"], "workflow_id": "audio-review"}).encode(), timeout=30,
        )
        assert second.returncode == 0, second_result
        assert first.wait(timeout=30) == 0, first.stdout.read()
    data = yaml.safe_load((studio / "data" / "teams.yaml").read_bytes())
    [updated] = data["teams"]
    assert updated["workflow_ids"][0] == "audit"
    assert set(updated["workflow_ids"]) == {"audit", "release", "audio-review"}
    assert set(updated["role_ids"]) == {"role-review", "role-play", "role-audio"}
