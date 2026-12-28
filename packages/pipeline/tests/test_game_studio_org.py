import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from pipeline import orgs, session_hook
from pipeline.role_injection_export import records
from pipeline.session_hook import load_workflow_config


ROOT = Path(__file__).resolve().parents[3]
STUDIO_ROLES = [
    "role-producer",
    "role-game-designer",
    "role-gameplay-engineer",
    "role-ui-effects-artist",
    "role-qa-tester",
    "role-reviewer",
    "role-security-reviewer",
]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    code = tmp_path / "code"
    shutil.copytree(ROOT / "templates", code / "templates")
    game = tmp_path / "game"
    subprocess.run(["git", "init", "-q", str(game)], check=True, capture_output=True)

    def code_head(args, **kwargs):
        assert args == ["git", "-C", str(code), "rev-parse", "HEAD"]
        return SimpleNamespace(returncode=0, stdout="code-revision\n")

    monkeypatch.setattr(orgs, "find_code_root", lambda: code)
    monkeypatch.setattr(orgs, "subprocess", SimpleNamespace(run=code_head))
    return code, game


def test_studio_cli_copies_only_its_own_template(workspace, capsys):
    code, game = workspace
    relative_target = "../game"
    assert orgs.main(["create", "studio", "--name", "Studio", "--template", "game-dev-studio",
                      "--target-repo", relative_target]) == 0
    result = json.loads(capsys.readouterr().out)
    manifest = result["manifest"]
    assert result["target_repo_root"] == manifest["target_repo"]["path"] == str(game.resolve())
    assert manifest["active_roles"] == STUDIO_ROLES
    assert manifest["default_workflow"] == "game-delivery"
    assert manifest["completion"] == {"changelist": False}
    assert set(manifest["excluded_ids"]) >= {"role-implementer", "role-tester", "feature-delivery",
                                             "feature-delivery-v2", "policy-pr-changelist"}
    assert [(policy["id"], policy["mode"]) for policy in manifest["shared_policies"]] == [
        ("policy-secrets", "mandatory"), ("policy-destructive-ops", "mandatory"),
    ]

    published = Path(result["org_root"])
    knowledge = published / "knowledge"
    assert {path.stem for path in (knowledge / "roles").glob("*.md")} == set(STUDIO_ROLES)
    assert {path.stem for path in (knowledge / "workflows").glob("*.md")} == {"game-delivery"}
    assert not (published / "previews").exists()
    assert (knowledge / "policy-studio-authorization.md").is_file()
    workflow = load_workflow_config(knowledge, "game-delivery")
    assert workflow["steps"] == STUDIO_ROLES
    assert workflow["rework_roles"] == STUDIO_ROLES[-3:]
    assert workflow["rework_target"] == "role-producer"
    assert workflow["on_complete"] is None

    template = code / "templates/game-dev-studio"
    expected_hashes = {
        path.relative_to(template).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for directory in ("knowledge", "evals")
        for path in (template / directory).rglob("*") if path.is_file()
    }
    provenance = manifest["template"]
    assert provenance["id"] == "game-dev-studio"
    assert provenance["git_sha"] == "code-revision"
    assert provenance["selected_ids"] == STUDIO_ROLES
    assert provenance["file_hashes"] == expected_hashes
    assert {name: hashlib.sha256((published / name).read_bytes()).hexdigest()
            for name in expected_hashes} == expected_hashes

    base = orgs.create(code, "software", "Software")
    assert base["manifest"]["template"]["id"] == "base-software-dev"
    assert base["manifest"]["default_workflow"] == "feature-delivery"
    assert base["manifest"]["completion"] == {"changelist": True}
    assert "role-implementer" in base["manifest"]["active_roles"]
    assert "role-game-designer" not in base["manifest"]["active_roles"]
    assert orgs.describe(code, "default")["manifest"] is None
    assert orgs.describe(code, "default")["knowledge_dir"] == str(code / "knowledge")


@pytest.mark.parametrize("target", [None, "", "missing", "project-subdir", "plain-dir", "fake-git"])
def test_studio_rejects_unconfirmed_target(workspace, target):
    code, game = workspace
    if target == "project-subdir":
        subdirectory = game / "Assets"
        subdirectory.mkdir()
        target = str(subdirectory)
    elif target == "plain-dir":
        (code / target).mkdir()
    elif target == "fake-git":
        (code / target / ".git").mkdir(parents=True)
    with pytest.raises(ValueError, match="--target-repo|root of an existing Git checkout"):
        orgs.create(code, "studio", "Studio", target_repo=target, template="game-dev-studio")
    assert not (code / "orgs/studio").exists()


def test_template_allowlist_applies_to_python_and_cli(workspace):
    code, _ = workspace
    invalid_template = "../templates/game-dev-studio"
    with pytest.raises(ValueError, match="Unknown starter template"):
        orgs.create(code, "studio", "Studio", template=invalid_template)
    with pytest.raises(SystemExit) as error:
        orgs.main(["create", "studio", "--name", "Studio", "--template", invalid_template])
    assert error.value.code == 2


def test_studio_accepts_a_git_worktree(workspace):
    code, game = workspace
    subprocess.run(["git", "-C", str(game), "-c", "user.name=Test", "-c", "user.email=test@example.test",
                    "commit", "--allow-empty", "-m", "fixture"], check=True, capture_output=True)
    linked = game.parent / "linked worktree"
    subprocess.run(["git", "-C", str(game), "worktree", "add", "--detach", str(linked)],
                   check=True, capture_output=True)
    result = orgs.create(code, "studio", "Studio", target_repo=str(linked), template="game-dev-studio")
    assert result["manifest"]["target_repo"]["path"] == str(linked.resolve())


def test_studio_cli_admits_all_roles_with_openai_hints(workspace, monkeypatch, capsys):
    code, game = workspace
    subprocess.run(
        ["git", "-C", str(game), "-c", "user.name=Test", "-c", "user.email=test@example.test",
         "commit", "--no-gpg-sign", "--allow-empty", "-m", "fixture"],
        check=True, capture_output=True,
    )
    orgs.create(code, "studio", "Studio", target_repo=str(game), template="game-dev-studio")
    monkeypatch.setattr(session_hook, "find_core_root", lambda: code)
    for role in STUDIO_ROLES:
        exit_code = session_hook.main([
            "admit", "--org", "studio", "--session", f"fixture-{role}",
            "--task", f"Assign {role} to the scene ticket", "--auto-role", "--provider", "openai",
        ])
        admitted = json.loads(capsys.readouterr().out)
        assert exit_code == 0, admitted
        assert admitted["role_id"] == role
        assert admitted["workflow_id"] == "game-delivery"
        assert admitted["provider"] == "openai"
        expected = "gpt-6-luna#low" if role in {"role-producer", "role-qa-tester"} else "gpt-6.2-sol#medium"
        assert admitted["model_hint"] == f"openai/{expected}"


def test_specialist_sidecar_evals_are_executed_and_pass(workspace):
    code, game = workspace
    result = orgs.create(code, "studio", "Studio", target_repo=str(game), template="game-dev-studio")
    checks = records(Path(result["knowledge_dir"]), Path(result["evals_dir"]) / "roles")
    contract = "studio contract includes the role policy and director approval boundary"
    boundary = "rejects action outside the assigned role"
    sidecars = {(check["agent_id"], check["task_id"]): check["passed"] for check in checks}
    for role in STUDIO_ROLES:
        assert sidecars[role, f"{role}: {contract}"]
        assert sidecars[role, f"{role}: {boundary}"]
