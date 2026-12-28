import json
from datetime import datetime
from pathlib import Path
import shutil

from pydantic import ValidationError
import pytest
import yaml

from knowledge.org_schema import OrgManifest
from pipeline.export_ui import export_ui
from pipeline.org_context import resolve_org
from pipeline.team_maps import default_team_directory


def test_examples_are_separate_from_the_current_team_and_absent_from_scoped_exports(tmp_path):
    repo = tmp_path / "checkout"
    root = Path(__file__).resolve().parents[3]
    shutil.copytree(root / "templates", repo / "templates")
    shutil.copytree(repo / "templates/base-software-dev/knowledge", repo / "knowledge")
    other = repo / "orgs" / "other"
    shutil.copytree(repo / "templates/game-dev-studio/knowledge", other / "knowledge")
    studio = yaml.safe_load((repo / "templates/game-dev-studio/template.yaml").read_text(encoding="utf-8"))
    manifest = {"id": "other", "name": "Other", "active_roles": studio["active_roles"]}
    (other / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")

    for name, org, kwargs in [
        ("default", resolve_org(repo), {}),
        ("other", resolve_org(repo, "other"), {}),
        ("override", resolve_org(repo), {"knowledge_dir": other / "knowledge"}),
    ]:
        dest = tmp_path / name
        export_ui(dest, org=org, **kwargs)
        payload = json.loads((dest / "workflow.json").read_text(encoding="utf-8"))
        assert datetime.fromisoformat(payload["generated_at"].replace("Z", "+00:00")).utcoffset().total_seconds() == 0
        maps = payload["team_maps"]
        if name == "default":
            assert "teams" not in payload
            assert set(maps) == {"current", "base-software-dev", "game-dev-studio"}
            assert maps["current"] == maps["base-software-dev"]
            assert "role-producer" not in json.dumps(maps["current"])
            assert {flow["id"] for flow in maps["game-dev-studio"]["workflows"]} == {
                "game-delivery", "game-delivery-collaborative",
            }
        else:
            if name == "other":
                assert payload["teams"] == []
            else:
                assert "teams" not in payload
            assert set(maps) == {"current"}
            assert [flow["id"] for flow in maps["current"]["workflows"]] == ["game-delivery"]
            assert "game-delivery-collaborative" not in json.dumps(payload)
            assert "role-planner" not in json.dumps(maps)


def test_teams_project_only_current_roles_and_complete_workflows(tmp_path):
    repo = tmp_path / "checkout"
    org_root = repo / "orgs" / "studio"
    knowledge = org_root / "knowledge"
    knowledge.mkdir(parents=True)
    for role in ["role-design", "role-audio", "role-inactive"]:
        (knowledge / f"{role}.md").write_text(f"---\nid: {role}\ntype: role\n---\nRole.\n", encoding="utf-8")
    for flow, roles in {
        "design-flow": ["role-design"],
        "audio-flow": ["role-audio"],
        "collaborative-flow": ["role-design", "role-audio"],
        "inactive-flow": ["role-design", "role-inactive"],
    }.items():
        frontmatter = yaml.safe_dump({"id": flow, "type": "workflow", "steps": roles})
        (knowledge / f"{flow}.md").write_text(f"---\n{frontmatter}---\nWorkflow.\n", encoding="utf-8")

    dummy_key = "sk-" + "a" * 20
    manifest = {
        "id": "studio",
        "name": "Studio",
        "default_workflow": "design-flow",
        "active_roles": ["role-design", "role-audio", "role-missing"],
        "teams": [
            {"id": "design", "name": "Design", "role_ids": ["role-design", "role-inactive", "role-missing"],
             "workflow_ids": ["design-flow", "collaborative-flow", "inactive-flow", "missing-flow"]},
            {"id": "audio", "name": f"Audio {dummy_key} https://private.example/?code=not-for-display", "role_ids": ["role-audio"],
             "workflow_ids": ["audio-flow", "design-flow"]},
            {"id": dummy_key, "name": "Unsafe identifier", "role_ids": [], "workflow_ids": []},
        ],
    }
    (org_root / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")

    dest = tmp_path / "out"
    export_ui(dest, org=resolve_org(repo, "studio"))
    output = (dest / "workflow.json").read_text(encoding="utf-8")
    payload = json.loads(output)
    assert payload["teams"] == [
        {"id": "design", "name": "Design", "role_ids": ["role-design"], "workflow_ids": ["design-flow"]},
        {"id": "audio", "name": "Audio [REDACTED]", "role_ids": ["role-audio"], "workflow_ids": ["audio-flow"]},
    ]
    assert set(payload["team_maps"]) == {"current"}
    assert {workflow["id"] for workflow in payload["team_maps"]["current"]["workflows"]} == {
        "design-flow", "audio-flow", "collaborative-flow",
    }
    assert dummy_key not in output
    assert "not-for-display" not in output


def test_local_default_groups_are_optional_and_excluded_from_overrides(tmp_path):
    repo = tmp_path / "repo"
    root = Path(__file__).resolve().parents[3]
    shutil.copytree(root / "templates/base-software-dev/knowledge", repo / "knowledge")
    (repo / "data").mkdir()
    settings = repo / "data/teams.yaml"
    teams = [
        {"id": "planning", "name": "Planning", "role_ids": ["role-planner"], "workflow_ids": []},
        {"id": "review", "name": "Review", "role_ids": ["role-planner", "role-reviewer"], "workflow_ids": []},
    ]
    settings.write_text(yaml.safe_dump({"teams": teams}), encoding="utf-8")
    dest = tmp_path / "out"

    def snapshot(**kwargs):
        export_ui(dest, org=resolve_org(repo), **kwargs)
        return json.loads((dest / "workflow.json").read_text(encoding="utf-8"))

    assert snapshot()["teams"] == teams
    unsafe_id = "sk-" + "b" * 20
    settings.write_text(yaml.safe_dump({"teams": [
        *teams, {"id": unsafe_id, "name": "Sensitive", "role_ids": [], "workflow_ids": [], "derive_roles": True},
    ]}), encoding="utf-8")
    protected = snapshot()
    assert protected["teams"] == teams
    assert protected["workflow_assignment_team_ids"] == []
    assert unsafe_id not in json.dumps(protected)
    settings.write_text(yaml.safe_dump({"teams": teams}), encoding="utf-8")
    assert "teams" not in snapshot(knowledge_dir=repo / "knowledge")
    assert "teams" not in snapshot(data_dir=repo / "data")
    settings.write_text("teams: [invalid", encoding="utf-8")
    invalid = snapshot()
    assert "teams" not in invalid
    assert invalid["team_maps"]["current"]["roles"]
    settings.write_text("teams: " + "[" * 2000 + "]" * 2000, encoding="utf-8")
    assert default_team_directory(repo) is None


@pytest.mark.parametrize("updates", [
    {"id": "../design"},
    {"name": "   "},
    {"role_ids": ["role-design", "role-design"]},
    {"workflow_ids": "design-flow"},
    {"required_policies": ["policy-auth"]},
])
def test_org_manifest_rejects_invalid_team_metadata(updates):
    team = {"id": "design", "name": "Design", "role_ids": ["role-design"], "workflow_ids": ["design-flow"]}
    with pytest.raises(ValidationError):
        OrgManifest.model_validate({"id": "studio", "name": "Studio", "teams": [{**team, **updates}]})


def test_org_manifest_rejects_duplicate_team_ids():
    team = {"id": "design", "name": "Design", "role_ids": [], "workflow_ids": []}
    with pytest.raises(ValidationError, match="Team IDs must be unique"):
        OrgManifest.model_validate({"id": "studio", "name": "Studio", "teams": [team, team]})
