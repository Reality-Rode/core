import json
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from pipeline import session_hook
from pipeline.orgs import create


ROOT = Path(__file__).resolve().parents[3]
STAGES = [
    "role-producer", "role-game-designer", "role-gameplay-engineer",
    "role-ui-effects-artist", "role-qa-tester", "role-reviewer", "role-security-reviewer",
]


def git_project(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=Studio Test", "-c", "user.email=test@example.test",
         "commit", "--no-gpg-sign", "--allow-empty", "-qm", "Initial candidate"],
        check=True,
    )
    return path


@pytest.fixture
def studio(tmp_path, monkeypatch, capsys):
    project = git_project(tmp_path / "game")
    harness = git_project(tmp_path / "harness")
    shutil.copytree(ROOT / "templates" / "game-dev-studio", harness / "templates" / "game-dev-studio")
    create(harness, "test-studio", "Test Studio", template="game-dev-studio", target_repo=str(project))
    monkeypatch.setattr(session_hook, "find_core_root", lambda: harness)
    monkeypatch.setattr(session_hook, "run_on_complete", lambda *a, **k: pytest.fail("Studio invoked a PR hook"))

    def cli(command, *args, session="build", ok=True):
        argv = [command, "--org", "test-studio", *args]
        if command != "suggest-role":
            argv.extend(("--session", session))
        status = session_hook.main(argv)
        out = json.loads(capsys.readouterr().out)
        assert status == (0 if ok else 1), out
        assert out.get("ok", True) is ok, out
        return out

    return cli, project, harness / "orgs" / "test-studio"


def test_supervised_handoffs_rework_from_qa_and_code_review_and_complete(studio):
    cli, project, org = studio
    admitted = cli("admit", "--task", "Director's approved dash brief", "--provider", "openai")
    assert admitted["studio_mode"] == "workflow"
    assert admitted["role_id"] == STAGES[0]
    assert admitted["step"] == 0
    assert admitted["model_hint"] == admitted["model_hints"]["openai"]
    cli("completion-hook", ok=False)

    def advance_through(last):
        for step in range(1, last + 1):
            provider = "xai" if step == 1 else "openai"
            result = cli("handoff", "--text", f"Director-approved stage {step} evidence", "--provider", provider)
            assert (result["role_id"], result["step"]) == (STAGES[step], step)
            assert result["model_hint"].startswith(provider + "/")
            assert result["model_hints"]["openai"]
            assert "policy-pr-changelist" not in result["injected_ids"]
            assert "approve-release" in result["forbidden"]
            assert not result["completed"]

    advance_through(4)
    failed = cli("record", "--actions", "Read the replay trace", "--outcome", "failed")
    assert failed["passed"] is False
    assert "passing rerun" in cli("handoff", "--text", "Advance", ok=False)["error"]
    assert "producer" in cli("rework", "--reason", "Stale indicator", "--target-role", STAGES[-1], ok=False)["error"]
    unauthorized = project / "unauthorized-edit.txt"
    unauthorized.write_text("Candidate changed under review", encoding="utf-8")
    denied = cli("rework", "--reason", "Stale indicator", ok=False)
    assert "edit-code" in denied["git_check"]["violations"]
    unauthorized.unlink()
    rework = cli("rework", "--reason", "Stale indicator after pause")
    assert (rework["role_id"], rework["step"], rework["rework_count"]) == (STAGES[0], 0, 1)
    assert rework["rework_history"][0]["from_role"] == STAGES[4]
    assert "Stale indicator after pause" in rework["pack_text"]
    advance_through(5)
    rework = cli("rework", "--reason", "Handle scene transition cleanup", "--target-role", STAGES[0])
    assert (rework["role_id"], rework["rework_count"]) == (STAGES[0], 2)
    assert rework["rework_history"][1]["from_role"] == STAGES[5]
    advance_through(6)

    # Even a locally added completion hook must not grant publication authority.
    workflow = org / "knowledge" / "workflows" / "game-delivery.md"
    body = workflow.read_text(encoding="utf-8")
    workflow.write_text(body.replace("\n---\n", "\non_complete: {type: pr_changelist}\n---\n", 1), encoding="utf-8")
    final = cli("handoff", "--text", "Send the candidate and review evidence to the director")
    assert final["completed"] and final["step"] == len(STAGES) and final["role_id"] is None
    assert "completion_hook" not in final
    assert cli("completion-hook")["completion_hook"]["status"] == "skipped"
    cli("handoff", "--text", "Try to restart", ok=False)
    renewed = cli("admit", "--task", "role-gameplay-engineer", "--auto-role")
    assert renewed["completed"] and renewed["role_id"] is None
    assert renewed["suggested_role"] == STAGES[2]


def test_no_studio_role_or_assignment_shortcuts(studio):
    cli, project, _ = studio
    cli("switch", "--role", STAGES[-1], ok=False)
    cli("admit", "--task", "Review dash brief", "--assigned-paths", "design/dash.md")
    retried = cli("admit", "--task", "role-security-reviewer", "--auto-role")
    assert retried["suggested_role"] == STAGES[-1]
    assert retried["role_id"] == STAGES[0] and retried["step"] == 0
    assert retried["assigned_paths"] == ["design/dash.md"]
    cli("admit", "--task", "Substitute a different brief", "--workflow", "feature-delivery", ok=False)
    cli("admit", "--task", "Substitute ownership", "--assigned-paths", "gameplay/", ok=False)
    cli("admit", "--task", "Substitute workflow run", "--workflow-run-id", "other", ok=False)
    cli("switch", "--role", STAGES[-1], ok=False)
    cli("switch", "--role", "auto", ok=False)
    cli("rework", "--reason", "Skip design", "--target-role", STAGES[-1], ok=False)
    assert cli("handoff", "--text", "Approved brief")["role_id"] == STAGES[1]
    assert cli("handoff", "--text", "Measurable dash timings", "--assigned-paths", "gameplay/")["role_id"] == STAGES[2]
    (project / "outside.txt").write_text("out of scope", encoding="utf-8")
    assert cli("switch", "--role", STAGES[2])["role_id"] == STAGES[2]
    cli("admit", "--task", "Retry the current role")
    cli("record", "--actions", "Edit assigned gameplay", "--assigned-paths", "presentation/", ok=False)
    cli("record", "--actions", "Edit assigned gameplay", "--no-git-check", ok=False)
    result = cli("handoff", "--text", "Skip Git validation", ok=False)
    assert "assigned-paths" in result["git_check"]["violations"]
    assert cli("show")["role_id"] == STAGES[2]


def test_studio_tickets_route_without_advancing_or_triggering_completion(studio):
    cli, _, _ = studio
    natural = cli("suggest-role", "--task", "Adjust the cooldown indicator and improve HUD readability in a busy fight")
    assert natural["suggested_role"] == STAGES[3]
    exact = cli("suggest-role", "--task", "Give role-gameplay-engineer the cooldown indicator and HUD readability ticket")
    assert exact["suggested_role"] == STAGES[2] and exact["confidence"] == 1.0
    out = cli("admit", "--task", "role-reviewer", "--auto-role")
    assert out["studio_mode"] == "ticket" and out["role_id"] == STAGES[5]
    assert cli("record", "--actions", "Read the candidate diff", "--outcome", "passed")["passed"]
    cli("handoff", "--text", "Jump to security review", ok=False)
    cli("rework", "--reason", "Start a workflow from this ticket", ok=False)
    cli("completion-hook", ok=False)
    cli("switch", "--role", STAGES[-1], ok=False)
    assert cli("admit", "--task", "role-security-reviewer", "--auto-role")["role_id"] == STAGES[5]


def test_studio_rejects_excluded_and_missing_roles(studio):
    cli, _, org = studio
    assert cli("suggest-role", "--task", "Assign role-implementer", ok=False)["error_code"] == "REFUSE_ROLE"
    cli("admit", "--task", "Assign role-implementer", "--auto-role", ok=False)
    cli("admit", "--task", "Director's approved dash brief")
    role = org / "knowledge" / "roles" / "role-security-reviewer.md"
    role.unlink()
    assert "missing or inactive" in cli("handoff", "--text", "Proceed anyway", ok=False)["error"]
    assert "missing or inactive" in cli("admit", "--task", "New brief", session="another", ok=False)["error"]


def test_studio_rejects_wrong_missing_and_changed_project(studio, tmp_path):
    cli, project, org = studio
    wrong = git_project(tmp_path / "wrong")
    cli("admit", "--task", "Dash brief", "--repo", str(wrong), ok=False)
    cli("admit", "--task", "Dash brief", "--repo", str(project))
    cli("handoff", "--text", "Wrong checkout", "--repo", str(wrong), ok=False)
    manifest_path = org / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["target_repo"]["path"] = str(wrong)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    assert "changed" in cli("handoff", "--text", "Advance in another project", ok=False)["error"]
    manifest["target_repo"]["path"] = str(tmp_path / "missing")
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    cli("admit", "--task", "Dash brief", session="new", ok=False)
    del manifest["target_repo"]
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    cli("admit", "--task", "Dash brief", session="new", ok=False)


@pytest.mark.parametrize("escape", ["../outside.txt", "src/../../outside.txt", "src\\..\\outside.txt", "C:\\outside.txt"])
def test_studio_rejects_project_escaping_assignment(studio, escape):
    cli, _, _ = studio
    assert "relative" in cli("admit", "--task", "Dash brief", "--assigned-paths", escape, ok=False)["error"]
    cli("admit", "--task", "Dash brief")
    cli("handoff", "--text", "Assign outside", "--assigned-paths", escape, ok=False)
    cli("record", "--actions", "Read ticket", "--assigned-paths", escape, ok=False)
    assert cli("show")["role_id"] == STAGES[0]
