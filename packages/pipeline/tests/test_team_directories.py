import json
from pathlib import Path

import pytest
import yaml

from pipeline import team_directories as routing
from pipeline.injector import reuse_frontmatter


@pytest.fixture
def harness(tmp_path, monkeypatch):
    root = tmp_path / "engine"
    registry = tmp_path / "profile" / "team-directories" / "routing.json"
    monkeypatch.setattr(routing, "_registry_path", lambda root: registry)
    for org_id, team in (("first", "design"), ("second", "engineering")):
        org = root / "orgs" / org_id
        knowledge = org / "knowledge"
        knowledge.mkdir(parents=True)
        manifest = {
            "id": org_id, "name": org_id, "active_roles": ["role-owner"],
            "teams": [{"id": team, "name": team, "role_ids": ["role-owner"], "workflow_ids": ["build"]}],
        }
        (org / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf8")
        for doc in (
            {"type": "workflow", "id": "build", "steps": ["role-owner"]},
            {"type": "role", "id": "role-owner", "required_ids": ["policy-review"]},
            {"type": "policy", "id": "policy-review"},
            {"type": "policy", "id": "policy-private"},
        ):
            (knowledge / (doc["id"] + ".md")).write_text(f"---\n{yaml.safe_dump(doc)}---\n", encoding="utf8")
    return root


def save(root, *paths, org="first", team="design", version=None):
    return routing.save_directories(root, org, {
        "version": version or routing.list_directories(root, org)["version"],
        "directories": [str(path) for path in paths],
        "team_id": team,
    })


def test_matching_scope_boundaries_multiple_directories_and_clear(harness, tmp_path):
    project = tmp_path / "artifact-reimagined"
    second = tmp_path / "audio"
    nested = project / "src"
    sibling = project.with_name(project.name + "-other")
    for path in (nested, sibling, second):
        path.mkdir(parents=True)
    assert routing.match_team(harness, project) is None
    assert not routing._registry_path(harness).parent.exists()
    saved = save(harness, project, second)
    assert saved["teams"] == {"design": [str(project), str(second)]}
    assert routing.match_team(harness, nested) == routing.TeamRoute(
        "first", "design", ("build",), ("role-owner",), ("policy-review",), project,
    )
    assert routing.match_team(harness, sibling) is None
    assert routing.match_team(harness, second).directory == second
    assert routing.list_directories(harness, "second")["teams"] == {}
    save(harness, nested, org="second", team="engineering")
    assert routing.match_team(harness, nested).org_id == "second"
    assert routing.list_directories(harness, "first") == saved
    with pytest.raises(ValueError, match="only be assigned once"):
        save(harness, second, org="second", team="engineering")
    assert routing.match_team(harness, nested).team_id == "engineering"
    save(harness, org="second", team="engineering")
    assert routing.match_team(harness, nested).team_id == "design"
    save(harness)
    assert routing.match_team(harness, project) is None
    assert str(project) not in json.dumps(json.loads(routing._registry_path(harness).read_text(encoding="utf8")))


def test_a_deleted_folder_has_no_team_unless_it_was_assigned(harness, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    save(harness, project)
    assert routing.match_team(harness, tmp_path / "deleted" / "src") is None
    with pytest.raises(ValueError, match="Cannot safely resolve"):
        routing.match_team(harness, project / "deleted")
    project.rmdir()
    with pytest.raises(ValueError, match="Cannot safely resolve"):
        routing.match_team(harness, project)


def test_reject_stale_writes_bad_paths_and_missing_members(harness, tmp_path):
    before = routing.list_directories(harness, "first")
    saved = save(harness, tmp_path)
    with pytest.raises(ValueError, match="Reload"):
        save(harness, version=before["version"])
    for path in (tmp_path / "missing", "relative", tmp_path.anchor, tmp_path / "..", "//host/share", ""):
        with pytest.raises(ValueError):
            save(harness, path)
    with pytest.raises(ValueError):
        save(harness, tmp_path, tmp_path)
    with pytest.raises(ValueError):
        save(harness, tmp_path, team="engineering")
    assert routing.list_directories(harness, "first") == saved
    (harness / "orgs/first/knowledge/build.md").unlink()
    with pytest.raises(ValueError, match="Cannot safely"):
        routing.match_team(harness, tmp_path)
    assert save(harness)["teams"] == {}


def test_broken_private_registry_refuses_admission(harness, tmp_path):
    save(harness, tmp_path)
    path = routing._registry_path(harness)
    path.write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="Cannot safely"):
        routing.match_team(harness, tmp_path)
    with pytest.raises(ValueError):
        save(harness)
    assert path.read_text(encoding="utf8") == "{}"


def test_linked_directory_is_not_an_assignment(harness, tmp_path):
    link = tmp_path / "link"
    try:
        link.symlink_to(harness, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks unavailable")
    with pytest.raises(ValueError):
        save(harness, link)
    save(harness, harness)
    with pytest.raises(ValueError, match="Cannot safely"):
        routing.match_team(harness, link)
    outside = tmp_path / "outside"
    outside.mkdir()
    (harness / "alias").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="Cannot safely"):
        routing.match_team(harness, harness / "alias")


def test_session_export_keeps_team_identity(tmp_path):
    from pipeline.dashboard_export import load_sessions

    sessions = tmp_path / "role-sessions"
    sessions.mkdir()
    for team in ("first", "second", None):
        session = {"session_id": str(team), "team_id": team, "workflow_id": "build", "role_id": "role-owner"}
        (sessions / f"{team}.json").write_text(json.dumps(session), encoding="utf8")
    exported = load_sessions([tmp_path], [], ["role-owner"])
    assert {row["session_id"]: row.get("team_id") for row in exported} == {
        "first": "first", "second": "second", "None": None,
    }


def test_match_rechecks_replaced_folder(harness, tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    entries = {"first": {"design": [str(project)]}}
    monkeypatch.setattr(routing, "_prepare", lambda path: True)
    monkeypatch.setattr(routing.store, "_load", lambda path, scope: entries)
    header = "type: policy\nid: policy-recheck"
    (harness / "orgs/first/knowledge/policy-recheck.md").write_text(f"---\n{header}\n---\n")
    calls = []
    load = yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda text: calls.append(text) or load(text))
    with reuse_frontmatter():
        assert routing.match_team(harness, project)
        assert routing.match_team(harness, project)
        project.rmdir()
        project.touch()
        with pytest.raises(ValueError, match="Cannot safely resolve"):
            routing.match_team(harness, project)
    assert calls.count(header) == 1
