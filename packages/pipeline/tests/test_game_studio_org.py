import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pipeline import claude_hook, codex_hook, orgs, session_hook, team_directories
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
    monkeypatch.setattr(team_directories, "_registry_path", lambda root: tmp_path / "profile/team-directories/test.json")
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


@pytest.fixture
def ticket_project(workspace, monkeypatch):
    code, game = workspace
    subprocess.run(["git", "-C", str(game), "-c", "user.name=Test", "-c", "user.email=test@example.test",
                    "commit", "--no-gpg-sign", "--allow-empty", "-m", "fixture"], check=True, capture_output=True)
    orgs.create(code, "studio", "Studio", target_repo=str(game), template="game-dev-studio")
    monkeypatch.setattr(session_hook, "find_core_root", lambda: code)
    monkeypatch.setattr(claude_hook, "find_code_root", lambda: code)
    monkeypatch.setenv("CODEX_HOME", str(code / ".codex"))
    monkeypatch.setenv("CODEX_THREAD_ID", "")
    monkeypatch.setattr(Path, "home", lambda: code / "home")
    monkeypatch.chdir(game)
    return code / "orgs/studio/data", game


def test_codex_ticket_assignment(ticket_project, capsys, monkeypatch):
    data, game = ticket_project

    def run(*args):
        assert codex_hook.main(["--org=studio", *args]) == 0
        return capsys.readouterr().out

    def fire(event, **changes):
        call = dict(hook_event_name=event, session_id="chat", cwd=str(game), **changes)
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(call).encode())))
        return json.loads(run(event))

    def policy(command, tool="Bash"):
        reply = fire("PreToolUse", tool_name=tool, tool_input={"command": command}, tool_use_id="one")
        if reply:
            assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"
            return reply["hookSpecificOutput"]["permissionDecisionReason"]

    started = fire("UserPromptSubmit", prompt="Assign role-gameplay-engineer to implement movement")
    patch = "*** Begin Patch\n*** Add File: src/units/move.py\n+x\n*** End Patch"
    denied = policy(patch, "apply_patch")
    assert 'assign --session chat --paths "<folder/>"' in denied, started
    notes = started["hookSpecificOutput"]["additionalContext"]
    assert 'assign --session chat --paths "<folder/>"' in notes and "Do not edit project files" not in notes
    assert "could go around" in policy(denied.split("`")[1].replace("<folder/>", "src/").replace("--session chat", "--session other"))
    command = denied.split("`")[1].replace("<folder/>", "src/units/,tests/")
    question = policy(command)
    assert "Codex wants to edit files in src/units/ and tests/ for this chat" in question
    for extra in ("; echo x", " > out", " && echo x", " | cat"):
        assert "could go around" in policy(command + extra)
    fire("UserPromptSubmit", prompt="allow " + question.split("`allow ")[1][:8])
    assert policy(command) is None
    assert run("assign", "--session", "chat", "--paths", "src/units/,tests/").strip() == (
        "The role role-gameplay-engineer may now edit src/units/, tests/.")
    assert "allow " in policy(command)
    assert "allow " in policy("python -m pipeline.session_hook assign --session chat --assigned-paths more/")
    assert policy(patch, "apply_patch") is None
    assert "assign --session chat" in policy(patch.replace("src/units/", "outside/"), "apply_patch")
    (game / "src/units").mkdir(parents=True)
    (game / "src/units/move.py").write_text("x", encoding="utf-8")
    fire("PostToolUse", tool_name="apply_patch", tool_input={"command": patch}, tool_use_id="one")
    run("complete", "--session", "chat", "--outcome", "passed")
    row = json.loads((data / "role-runs.jsonl").read_text(encoding="utf-8"))
    assert row["passed"] and not row["git_check"]["violations"]


def test_only_open_editor_tickets_can_add_paths(ticket_project, capsys, monkeypatch):
    data, game = ticket_project

    def cli(cmd, *args, key="ticket", ok=True):
        status = session_hook.main([cmd, "--org=studio", "--session", key, *args])
        result = json.loads(capsys.readouterr().out)
        assert status == (0 if ok else 1), result
        return result

    for key, role, flags in (("workflow", "role-producer", []), ("review", "role-reviewer", ["--auto-role"])):
        cli("admit", "--task", f"Assign {role}", *flags, key=key)
        cli("assign", "--assigned-paths", "src/", key=key, ok=False)
    cli("admit", "--task", "Assign role-gameplay-engineer", "--auto-role")
    path = data / "role-sessions/ticket.json"
    before = path.read_bytes()
    monkeypatch.delenv("REALITY_RODE_PROVIDER_EXCEPTION", raising=False)
    rule = dict(max_files=1, require=True, use=["anthropic"], reason="", decided="")
    for changes in ({"completed": True}, {"cancelled": True}, {"watchdog": {"reset_required": True}},
                    {"role_id": "role-missing"}, {"provider_preferences": [rule], "provider": "openai"}):
        path.write_text(json.dumps(json.loads(before) | changes), encoding="utf-8")
        saved = path.read_bytes()
        refused = cli("assign", "--assigned-paths", "a.py", ok=False)
        if "provider_preferences" in changes:
            assert refused["provider_preference"]["required"]
        assert path.read_bytes() == saved
    path.write_bytes(before)
    for claim in ("", " ", "src/,,tests/", ".", "./", "/src/", "C:/src/", "../src", ".git", ".GIT/config", "a/.git/"):
        cli("assign", "--assigned-paths", claim, ok=False)
    with monkeypatch.context() as patch:
        def linked(*args, **kw):
            raise ValueError("linked directory")
        patch.setattr(session_hook.git_enforcement, "_broker_path_stat", linked)
        assert "linked" in cli("assign", "--assigned-paths", "alias/x", ok=False)["error"]
    (game / "early.py").write_text("x", encoding="utf-8")
    assert cli("assign", "--assigned-paths", "early.py", ok=False)["git_check"]["violations"]
    assert not json.loads(path.read_bytes()).get("assigned_paths")
    (game / "early.py").unlink()
    cli("assign", "--assigned-paths", "src/")
    assert cli("assign", "--assigned-paths", "src/,b.py,b.py")["assigned_paths"] == ["src/", "b.py"]
    after = json.loads(path.read_bytes())
    for field in ("role_id", "task", "turn", "step", "pack_text"):
        assert after[field] == json.loads(before)[field]
