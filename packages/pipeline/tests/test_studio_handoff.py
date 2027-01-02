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


def git_project(path, *, commit=True):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    if not commit:
        return path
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


def record_pass(cli):
    result = cli("record", "--actions", "Check candidate against current stage acceptance criteria", "--outcome", "passed")
    assert result["passed"] and result["compliant"] and result["git_check"]["active"]


def stage_candidate(project, file, staged, working):
    file.write_text(staged, encoding="utf-8")
    subprocess.run(["git", "-C", str(project), "add", "--", file.name], check=True)
    file.write_text(working, encoding="utf-8")


def commit_candidate(project):
    subprocess.run(
        ["git", "-C", str(project), "-c", "user.name=Test", "-c", "user.email=test@example.test",
         "commit", "--no-gpg-sign", "-qm", "Candidate fixture"],
        check=True,
    )


def test_studio_detects_staged_scope_changes_with_identical_dirty_working_bytes(studio):
    cli, project, _ = studio
    file = project / "dash.txt"
    stage_candidate(project, file, "Initial\n", "Initial\n")
    commit_candidate(project)
    stage_candidate(project, file, "Approved stage\n", "Working draft\n")
    cli("admit", "--task", "Dash brief")
    record_pass(cli)
    cli("handoff", "--text", "Producer checks")
    record_pass(cli)
    assert cli("handoff", "--text", "Design checks")["role_id"] == STAGES[2]
    # Gameplay keeps the pre-existing stage and working bytes with an empty grant.
    record_pass(cli)
    stage_candidate(project, file, "Unauthorized stage\n", "Working draft\n")
    rejected = cli("record", "--actions", "Check candidate", "--outcome", "passed")
    assert not rejected["passed"]
    assert rejected["git_check"]["changed"] == [file.name]
    assert "assigned-paths" in rejected["git_check"]["violations"]


def test_studio_detects_stale_staged_snapshot_and_committed_dirty_file(studio):
    cli, project, _ = studio
    file = project / "dash.txt"
    stage_candidate(project, file, "Initial\n", "Initial\n")
    commit_candidate(project)
    stage_candidate(project, file, "Approved stage\n", "Working draft\n")
    cli("admit", "--task", "Dash brief")
    record_pass(cli)
    cli("handoff", "--text", "Producer checks")
    record_pass(cli)
    cli("handoff", "--text", "Design checks", "--assigned-paths", file.name)
    record_pass(cli)
    stage_candidate(project, file, "Changed stage\n", "Working draft\n")
    refused = cli("handoff", "--text", "Try older evidence", ok=False)
    assert "changed after the passing record" in refused["error"]
    record_pass(cli)
    cli("handoff", "--text", "Gameplay checks")
    record_pass(cli)
    commit_candidate(project)
    refused = cli("handoff", "--text", "Try committing pre-existing dirt", ok=False)
    assert "assigned-paths" in refused["git_check"]["violations"]


def test_supervised_handoffs_rework_from_qa_and_code_review_and_complete(studio):
    cli, project, org = studio
    admitted = cli("admit", "--task", "Director's approved dash brief", "--provider", "openai")
    assert admitted["studio_mode"] == "workflow"
    assert "--to-role" in cli("handoff", "--text", "Next", "--to-role", STAGES[1], ok=False)["error"]
    assert admitted["role_id"] == STAGES[0]
    assert admitted["step"] == 0
    assert admitted["model_hint"] == admitted["model_hints"]["openai"]
    cli("completion-hook", ok=False)

    def advance_through(last):
        for step in range(1, last + 1):
            provider = "xai" if step == 1 else "openai"
            blocked = cli("handoff", "--text", "Try advancing before recording", ok=False)
            assert "current stage" in blocked["error"]
            record_pass(cli)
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
    assert "current stage" in cli("handoff", "--text", "Skip security evidence", ok=False)["error"]
    record_pass(cli)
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
    record_pass(cli)
    assert cli("handoff", "--text", "Approved brief")["role_id"] == STAGES[1]
    record_pass(cli)
    assert cli("handoff", "--text", "Measurable dash timings", "--assigned-paths", "gameplay/")["role_id"] == STAGES[2]
    (project / "outside.txt").write_text("out of scope", encoding="utf-8")
    assert cli("switch", "--role", STAGES[2])["role_id"] == STAGES[2]
    cli("admit", "--task", "Retry the current role")
    cli("record", "--actions", "Edit assigned gameplay", "--assigned-paths", "presentation/", ok=False)
    cli("record", "--actions", "Edit assigned gameplay", "--no-git-check", ok=False)
    result = cli("handoff", "--text", "Skip Git validation", ok=False)
    assert "assigned-paths" in result["git_check"]["violations"]
    assert cli("show")["role_id"] == STAGES[2]


def test_studio_requires_latest_record_to_be_explicit_and_compliant(studio):
    cli, _, _ = studio
    cli("admit", "--task", "Dash brief")
    record_pass(cli)
    unknown = cli("record", "--actions", "Read the approved brief")
    assert unknown["compliant"] and not unknown["passed"]
    assert "current stage" in cli("handoff", "--text", "Reuse earlier pass", ok=False)["error"]
    out_of_scope = cli("record", "--actions", "approve-release", "--outcome", "passed")
    assert not out_of_scope["compliant"] and not out_of_scope["passed"]
    assert "current stage" in cli("handoff", "--text", "Ignore policy failure", ok=False)["error"]
    record_pass(cli)
    assert cli("handoff", "--text", "Approved brief")["role_id"] == STAGES[1]
    assert "current stage" in cli("handoff", "--text", "Reuse producer pass", ok=False)["error"]


def test_studio_rejects_edits_in_external_data_with_empty_grant(studio):
    cli, project, _ = studio
    cli("admit", "--task", "Dash brief")
    for stage in STAGES[1:3]:
        record_pass(cli)
        assert cli("handoff", "--text", "Checks complete")["role_id"] == stage
    record_pass(cli)
    (project / "data").mkdir()
    (project / "data" / "enemy-stats.csv").write_text("speed\n15\n", encoding="utf-8")
    blocked = cli("handoff", "--text", "Try forwarding an unassigned edit", ok=False)
    assert "assigned-paths" in blocked["git_check"]["violations"]
    recorded = cli("record", "--actions", "Check game data", "--outcome", "passed")
    assert not recorded["passed"]
    assert recorded["git_check"]["changed"] == ["data/enemy-stats.csv"]
    assert "assigned-paths" in recorded["git_check"]["violations"]


def test_studio_rechecks_candidate_after_passing_record_and_preserves_literal_paths(studio):
    cli, project, _ = studio
    unexpected = project / " movement.txt"
    # Explicit LF keeps fixture blobs consistent with passive Git on Windows.
    unexpected.write_bytes(b"original\n")
    subprocess.run(["git", "-C", str(project), "add", "--", unexpected.name], check=True)
    subprocess.run(
        ["git", "-C", str(project), "-c", "user.name=Test", "-c", "user.email=test@example.test",
         "commit", "--no-gpg-sign", "-qm", "Add fixture game data"],
        check=True,
    )
    cli("admit", "--task", "Dash brief")
    record_pass(cli)
    cli("handoff", "--text", "Approved producer plan")
    record_pass(cli)
    assert cli("handoff", "--text", "Design accepted", "--assigned-paths", "movement.txt")["role_id"] == STAGES[2]
    record_pass(cli)
    unexpected.write_bytes(b"different file\n")
    denied = cli("handoff", "--text", "Whitespace prefix is a different path", ok=False)
    assert denied["git_check"]["changed"] == [" movement.txt"]
    assert "assigned-paths" in denied["git_check"]["violations"]
    unexpected.write_bytes(b"original\n")
    (project / "movement.txt").write_text("assigned edit\n", encoding="utf-8")
    denied = cli("handoff", "--text", "Scope alone cannot validate the changed candidate", ok=False)
    assert "changed after the passing record" in denied["error"]
    record_pass(cli)
    assert cli("handoff", "--text", "Rechecked candidate")["role_id"] == STAGES[3]


def test_studio_rejects_unborn_git_checkout(studio, tmp_path):
    cli, _, org = studio
    unborn = git_project(tmp_path / "unborn", commit=False)
    manifest_path = org / "org.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["target_repo"]["path"] = str(unborn)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    assert "committed Git baseline" in cli("admit", "--task", "Dash brief", ok=False)["error"]


def test_studio_requires_active_git_at_record_handoff_and_rework(studio, monkeypatch):
    cli, _, _ = studio
    cli("admit", "--task", "Dash brief")
    for stage in STAGES[1:5]:
        record_pass(cli)
        assert cli("handoff", "--text", "Checks complete")["role_id"] == stage
    record_pass(cli)
    monkeypatch.setattr(session_hook.git_enforcement, "snapshot", lambda _, **options: None)
    for command, option in [("handoff", "--text"), ("rework", "--reason")]:
        out = cli(command, option, "Git checks unavailable", ok=False)
        assert "git-inactive" in out["git_check"]["violations"]
    report = cli("record", "--actions", "Read the failing replay", "--outcome", "passed")
    assert not report["passed"] and not report["git_check"]["active"]
    assert "git-inactive" in report["git_check"]["violations"]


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


def test_workflow_steps_without_paths_are_told_they_are_read_only(studio):
    cli, project, _ = studio
    plain, warning = "This step is read-only", "This role normally edits files"
    admitted = cli("admit", "--task", "Dash brief", "--assigned-paths", "")
    assert admitted["assigned_paths"] == [] and plain in admitted["pack_text"] and warning not in admitted["pack_text"]
    assert plain in cli("show")["pack_text"]
    for step in range(1, 5):
        record_pass(cli)
        reply = cli("handoff", "--text", "Next")
        editor = "edit-code" not in reply["forbidden"]
        assert editor is (step in (2, 3))
        assert reply["assigned_paths"] == [] and plain in reply["pack_text"], step
        assert "--assigned-paths" in reply["pack_text"] and (warning in reply["pack_text"]) is editor
        if editor:  # The way out that the warning describes works.
            ticket = cli("admit", "--task", f"Assign {reply['role_id']} to build the dash", "--auto-role",
                         "--assigned-paths", "src/game", session=f"ticket-{step}")
            assert (ticket["role_id"], ticket["assigned_paths"]) == (reply["role_id"], ["src/game"])
            assert "read-only" not in ticket["pack_text"]
    reworked = cli("rework", "--reason", "Fix the dash")
    assert plain in reworked["pack_text"] and warning not in reworked["pack_text"]
    record_pass(cli)
    cli("handoff", "--text", "Next")
    record_pass(cli)
    assigned = cli("handoff", "--text", "Build", "--assigned-paths", "src/game")
    assert assigned["assigned_paths"] == ["src/game"] and "read-only" not in assigned["pack_text"]
    (project / "src" / "game").mkdir(parents=True)
    (project / "src" / "game" / "dash.py").write_text("speed = 1", encoding="utf-8")
    record_pass(cli)
    # The next step never inherits write access.
    assert warning in cli("handoff", "--text", "Next")["pack_text"]


def test_ticket_handoff_requires_a_different_role_and_a_chat(studio):
    cli, _, org = studio
    args = ("--task", "Act as role-producer. Plan the HUD", "--auto-role")
    cli("admit", *args, session="unlinked")
    handoff = ("handoff", "--text", "Build the HUD")
    assert "Claude" in cli(*handoff, "--to-role", STAGES[2], session="unlinked", ok=False)["error"]
    cli("admit", *args, "--claude-session", "chat")
    path = org / "data/role-sessions/build.json"
    before = path.read_bytes()
    assert "--to-role" in cli(*handoff, ok=False)["error"]
    assert "same helper" in cli(*handoff, "--to-role", STAGES[0], ok=False)["error"]
    cli(*handoff, "--to-role", STAGES[2], "--in-place", ok=False)
    cli(*handoff, "--to-role", "role-missing", ok=False)
    assert path.read_bytes() == before


def test_ticket_correction_and_claim_preflight(studio, monkeypatch):
    cli, _, org = studio
    cli("admit", "--task", "Act as role-producer. Review the design", "--auto-role", "--claude-session", "chat")
    sessions = org / "data/role-sessions"
    before = json.loads((sessions / "build.json").read_bytes())
    old = cli("handoff", "--text", "Design", "--to-role", STAGES[1])
    offer = cli("handoff", "--text", "Build", "--to-role", STAGES[2], "--assigned-paths", "src/", "--acceptance", "Runs")
    assert offer["wider_edit_rights"] and offer["brief"]["acceptance"] == "Runs"
    claim = ("admit", "--task", "handoff", "--claim-from", "build", "--claude-session", "chat/helper")
    cli(*claim, session=old["child_session"], ok=False)
    child = offer["child_session"]
    with monkeypatch.context() as patch:
        patch.setattr(session_hook, "choose_start_role", lambda *a, **k: dict(
            ok=True, suggested_role=STAGES[1], confidence=1, matched_signals=[]))
        assert STAGES[2] in cli(*claim, session=child, ok=False)["error"]
    assert not (sessions / f"{child}.json").exists()
    cli("record", "--actions", "Planned HUD")
    assert cli(*claim, session=child)["role_id"] == STAGES[2]
    after = json.loads((sessions / "build.json").read_bytes())
    for key in ("role_id", "step", "role_changes", "workflow_id", "workflow_plan", "completed"):
        assert before.get(key) == after.get(key)
    assert after["turn"] == 1
    assert "taken" in cli(*claim, session=child, ok=False)["error"]


def test_to_role_refused_outside_studio(tmp_path):
    options = dict(knowledge_dir=ROOT / "knowledge", data_dir=tmp_path)
    assert session_hook.admit_session("manual", "plan", claude_session="chat", **options)["ok"]
    result = session_hook.handoff_session("manual", "Next", to_role="role-implementer", **options)
    assert not result["ok"] and "--to-role" in result["error"]
