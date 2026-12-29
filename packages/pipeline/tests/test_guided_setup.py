"""Guided creation and admission in disposable projects and operator profiles."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

from pipeline import guided_setup, project_onboarding, project_runtime, workflow_access
from pipeline.org_context import resolve_org
from pipeline.team_directories import match_team
from pipeline.team_maps import build_team_map, local_team_directory
from pipeline.team_setup import SetupError, create_guided_project
from pipeline.wizard_plan import WizardPlan
from pipeline.workflow_draft import workflow_draft
from pipeline.workflow_spec import WorkflowContractError


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def guided(tmp_path, monkeypatch):
    root = tmp_path / "engine"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    shutil.copytree(ROOT / "shared", root / "shared")
    profile = tmp_path / "home" / ".reality-rode"
    profile.parent.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    project = tmp_path / "New garden"
    request = {
        "id": "garden",
        "name": "Garden",
        "target_repo": str(project),
        "plan": {
            "team_name": "Garden team",
            "workflow": {"id": "workflow-garden", "name": "Garden delivery",
                         "steps": ["role-plot-planner", "role-cataloger"]},
            "roles": [
                {"id": "role-plot-planner", "name": "Plot planner", "instructions": "Plan the garden plots.",
                 "output_contract": "A plot checklist", "required_ids": ["policy-plot-size"]},
                {"id": "role-cataloger", "name": "Cataloger", "instructions": "Catalog the beds.",
                 "output_contract": "A garden catalog", "required_ids": []},
            ],
            "policies": [{"id": "policy-plot-size", "name": "Plot size",
                          "body": "Record the dimensions of each plot."}],
        },
    }
    return root, profile, project, request


def test_guided_project_first_chat(guided, monkeypatch):
    root, profile, project, request = guided
    shutil.copyfile(ROOT / "pyproject.toml", root / "pyproject.toml")
    for package in project_runtime._PACKAGES:
        source = Path("packages") / package / "src"
        shutil.copytree(ROOT / source, root / source, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(project_runtime, "find_code_root", lambda: root)
    shared = {path.relative_to(root): path.read_bytes() for path in (root / "shared").rglob("*.md")}
    result = create_guided_project(root, "default", request)
    assert result == {"ok": True, "id": "garden", "onboarding": {"ready": True}}
    assert {path.relative_to(root): path.read_bytes() for path in (root / "shared").rglob("*.md")} == shared
    assert subprocess.run(["git", "status", "--porcelain"], cwd=project, check=True, capture_output=True).stdout == b""
    org = resolve_org(root, "garden")
    assert org.manifest.template is None and org.manifest.default_workflow == "workflow-garden"
    saved = build_team_map(org.knowledge_dir, organization_id="garden")
    assert saved["workflows"][0]["name"] == "Garden delivery"
    assert {role["name"] for role in saved["roles"]} == {"Plot planner", "Cataloger"}
    assert {role["responsibility"] for role in saved["roles"]} == {"Plan the garden plots.", "Catalog the beds."}
    assert any(policy.get("name") == "Plot size" for policy in saved["policies"])
    route = match_team(root, project)
    assert route is not None and (route.org_id, route.team_id) == ("garden", "garden")
    assert route.workflow_ids == ("workflow-garden",)
    directory = local_team_directory(org.knowledge_dir.parent, require_valid=True)
    assert directory.teams[0].workflow_ids == ["workflow-garden", "workflow-garden-v2"]
    assert route.role_ids == ("role-plot-planner", "role-cataloger")
    assert set(route.policy_ids) == {"policy-secrets", "policy-destructive-ops", "policy-plot-size"}
    preview = project_onboarding.studio_instructions(org, {"action": "preview"})["instructions"]
    python = Path(preview["runtime"]["python"])
    assert preview["status"] == "current" and python.is_file() and python.is_relative_to(profile)
    assert str(profile) not in (project / "AGENTS.md").read_text(encoding="utf-8")
    script = (
        "import sys,runpy; from pathlib import Path; from pipeline import workflow_access; "
        "profile=Path(sys.argv.pop(1)); workflow_access._profile_directory=lambda:profile; "
        "runpy.run_module('pipeline.session_hook',run_name='__main__')"
    )
    process = subprocess.run(
        [str(python), "-I", "-B", "-c", script, str(profile), "admit", "--session", "first-chat",
         "--task", "Plot planner", "--auto-role", "--provider", "openai"],
        cwd=project, text=True, capture_output=True, timeout=60,
    )
    assert process.returncode == 0, (process.stdout, process.stderr)
    admitted = json.loads(process.stdout)
    assert admitted["ok"] and admitted["org_id"] == "garden" and admitted["team_id"] == "garden"
    assert admitted["workflow_id"] == "workflow-garden" and admitted["role_id"] == "role-plot-planner"
    assert set(admitted["injected_ids"]) == {"role-plot-planner", *route.policy_ids}
    assert (org.data_dir / "role-sessions" / "first-chat.json").is_file()
    assert not (project / "data").exists()
    managed = next(flow for flow in saved["workflows"] if flow["id"] == "workflow-garden-v2")
    assert managed["communication"] == []

    nested = {**request, "id": "another", "target_repo": str(project / "nested")}
    with pytest.raises(SetupError, match="outside existing team directory assignments"):
        create_guided_project(root, "default", nested)
    assert not (project / "nested").exists() and not (root / "orgs" / "another").exists()


def test_guided_project_installs_tags_and_explicit_managed_channels(guided):
    root, _, _, request = guided
    plan = request["plan"]
    plan["roles"][0].update(tags=["garden-planning"], allowed_tags=["plot-dimensions"])
    plan["roles"][1].update(tags=["cataloging"], allowed_tags=[])
    plan["policies"][0]["tags"] = ["plot-dimensions"]
    plan["workflow"]["channels"] = [
        {"from_step_id": "role-cataloger", "to_step_id": "role-plot-planner", "kinds": ["question"]},
        {"from_step_id": "role-plot-planner", "to_step_id": "role-cataloger", "kinds": ["answer"]},
    ]
    assert create_guided_project(root, "default", request)["ok"]
    knowledge = resolve_org(root, "garden").knowledge_dir

    def metadata(path):
        return yaml.safe_load((knowledge / path).read_text(encoding="utf-8").split("---", 2)[1])

    planner = metadata("roles/role-plot-planner.md")
    assert planner["tags"] == ["garden-planning"] and planner["allowed_tags"] == ["plot-dimensions"]
    assert metadata("policy-plot-size.md")["tags"] == ["plot-dimensions"]
    assert metadata("workflows/workflow-garden.md")["steps"] == plan["workflow"]["steps"]
    markdown = (knowledge / "workflows" / "workflow-garden-v2.md").read_text(encoding="utf-8")
    editor_input = {"target_id": "workflow-garden-v2", "artifact_markdown": markdown}
    draft = workflow_draft(knowledge, editor_input)["draft"]
    assert workflow_draft(knowledge, {**editor_input, "draft": draft})["ok"]
    assert draft["communication"] == {"default": "deny", "edges": [
        {**edge, "max_rounds": 2, "max_body_bytes": 4096} for edge in plan["workflow"]["channels"]
    ]}
    assert [step["step_id"] for step in draft["steps"]] == plan["workflow"]["steps"]
    for role, step in zip(plan["roles"], draft["steps"]):
        assert step["role_id"] == role["id"] and step["output_contract"] == role["output_contract"]
        assert step["required_checks"] == ["artifact-nonempty"] and step["exclusive_paths"] == []
        assert step["required_policy_ids"] == [*workflow_access._BASE_POLICIES, *role["required_ids"]]


@pytest.mark.parametrize("problem", ["organization", "extra-field", "existing", "role", "safeguard", "missing-source"])
def test_guided_refusals_leave_project_unpublished(guided, problem):
    root, _, project, request = guided
    selected_org = "default"
    expected_error = SetupError
    if problem == "organization":
        selected_org = "other"
    if problem == "extra-field":
        request["create_project"] = False
    if problem == "existing":
        project.mkdir()
        (project / "notes.txt").write_text("existing")
    if problem == "role":
        request["plan"]["workflow"]["steps"][0] = "role-undefined"
    if problem == "safeguard":
        request["plan"]["policies"][0]["id"] = "policy-secrets"
        request["plan"]["roles"][0]["required_ids"] = ["policy-secrets"]
    if problem == "missing-source":
        (root / "shared" / "policies" / "policy-secrets" / "1.0.0.md").unlink()
        expected_error = FileNotFoundError

    with pytest.raises(expected_error):
        create_guided_project(root, selected_org, request)
    assert not (root / "orgs" / "garden").exists()
    if problem == "existing":
        assert list(project.iterdir()) == [project / "notes.txt"]
    else:
        assert not project.exists()


def test_guided_project_refuses_required_knowledge_over_assignment_budget(guided):
    root, _, project, request = guided
    plan = request["plan"]
    plan["policies"] = [
        {"id": f"policy-plot-{index}", "name": f"Plot {index}", "body": "Record soil quality. " * 180}
        for index in range(10)
    ]
    plan["roles"][0]["required_ids"] = [policy["id"] for policy in plan["policies"]]
    assert WizardPlan.model_validate(plan).model_dump() == plan

    with pytest.raises(WorkflowContractError, match="pack byte budget cannot fit required knowledge"):
        create_guided_project(root, "default", request)
    assert not project.exists() and not (root / "orgs" / "garden").exists()


def test_guided_project_checks_dispatch_envelope_near_pack_limit(guided, monkeypatch):
    root, _, project, request = guided
    plan = request["plan"]
    plan["policies"] = [
        {"id": f"policy-plot-{index}", "name": f"Plot {index}", "body": "Record soil quality. " * 173}
        for index in range(8)
    ]
    plan["roles"][0]["required_ids"] = [policy["id"] for policy in plan["policies"]]
    plan["roles"][0]["output_contract"] = "Record measurements. " * 45
    validate_dispatch = guided_setup.validate_managed_packs

    def compare_packs(knowledge, managed):
        step = managed["steps"][0]
        probe = guided_setup.build_assignment_pack(
            knowledge, role_id=step["role_id"], task="", max_pack_bytes=guided_setup.PACK_BYTES,
            budget_notes=0, provider="openai",
            assignment={"allowed_actions": ["read"], "exclusive_paths": [],
                        "required_policy_ids": step["required_policy_ids"]},
        )
        assert probe["pack_digest"]
        validate_dispatch(knowledge, managed)

    monkeypatch.setattr(guided_setup, "validate_managed_packs", compare_packs)
    with pytest.raises(WorkflowContractError, match="pack byte budget cannot fit required knowledge"):
        create_guided_project(root, "default", request)
    assert not project.exists() and not (root / "orgs" / "garden").exists()


def test_guided_command_has_a_separate_size_limit(guided):
    root, _, _, _ = guided
    (root / "packages" / "pipeline" / "src" / "pipeline").mkdir(parents=True)
    (root / "pyproject.toml").touch()
    padded = json.dumps({"unused": "x" * 17000}).encode()
    for command, raw, expected in (
        ("create-organization", padded, "Setup request exceeds the size limit"),
        ("create-guided-project", padded, "Invalid guided project setup fields"),
        ("create-guided-project", padded * 10, "Setup request exceeds the size limit"),
    ):
        process = subprocess.run(
            [sys.executable, "-B", "-m", "pipeline.team_setup", "--org", "default", command],
            input=raw, cwd=root, capture_output=True, timeout=60,
        )
        assert process.returncode == 1, process.stderr
        assert json.loads(process.stdout) == {"ok": False, "error": expected}
