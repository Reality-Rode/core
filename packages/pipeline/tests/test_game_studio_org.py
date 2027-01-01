import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from pipeline import claude_hook, codex_hook, grok_hook, opencode_hook, orgs, session_hook, team_directories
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


@pytest.fixture
def codex_ticket(ticket_project, capsys, monkeypatch):
    data, game = ticket_project

    def run(*args):
        assert codex_hook.main(["--org=studio", *args]) == 0
        return capsys.readouterr().out

    def fire(event, **changes):
        call = dict(hook_event_name=event, session_id="chat", cwd=str(game), **changes)
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(call).encode())))
        return json.loads(run(event))

    return run, fire


def test_codex_ticket_assignment(ticket_project, codex_ticket):
    data, game = ticket_project
    run, fire = codex_ticket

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


@pytest.mark.parametrize("kind", ["general-purpose", "rr-gameplay-engineer"])
def test_codex_agent_edits_assigned_paths(ticket_project, codex_ticket, kind):
    data, game = ticket_project
    run, fire = codex_ticket
    role = "role-gameplay-engineer" if kind == "general-purpose" else "role-ui-effects-artist"
    fire("UserPromptSubmit", prompt=f"Assign {role}")
    run("assign", "--session", "chat", "--paths", "src/,tests/")
    agent = dict(agent_id="helper", agent_type=kind)
    started = fire("SubagentStart", **agent, assigned_paths=["outside/"])
    saved = json.loads((data / "role-sessions/chat-helper.json").read_bytes())
    assert saved["role_id"] == "role-gameplay-engineer", started
    assert saved["assigned_paths"] == ["src/", "tests/"]
    patch = "*** Begin Patch\n*** Add File: src/move.py\n+x\n*** End Patch"
    tool = dict(**agent, tool_name="apply_patch", tool_use_id="one")
    denied = fire("PreToolUse", **tool, tool_input={"command": patch.replace("src/", "outside/")})
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert fire("PreToolUse", **tool, tool_input={"command": patch}) == {}
    (game / "src").mkdir()
    (game / "src/move.py").write_text("x", encoding="utf-8")
    fire("PostToolUse", **tool, tool_input={"command": patch})
    parent = data / "role-sessions/chat.json"
    limits = json.loads(parent.read_bytes())
    for change in ({"assigned_paths": []}, {"completed": True}, {"forbidden": ["edit-code"]}):
        parent.write_text(json.dumps(limits | change), encoding="utf-8")
        denied = fire("PreToolUse", **tool, tool_input={"command": patch})
        assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    fire("SubagentStop", **agent)
    row = json.loads((data / "role-runs.jsonl").read_bytes())
    assert row["git_check"]["changed"] == ["src/move.py"] and not row["git_check"]["violations"]


def test_codex_agents_need_both_roles_to_allow_edits(ticket_project, codex_ticket):
    data, _ = ticket_project
    run, fire = codex_ticket
    fire("UserPromptSubmit", prompt="Assign role-gameplay-engineer to implement movement")

    def read_only(name, kind, role):
        agent = dict(agent_id=name, agent_type=kind)
        started = fire("SubagentStart", **agent, assigned_paths=["src/"])
        saved = json.loads((data / f"role-sessions/chat-{name}.json").read_bytes())
        assert saved["role_id"] == role and not saved.get("assigned_paths"), started
        patch = "*** Begin Patch\n*** Add File: src/a.py\n+x\n*** End Patch"
        denied = fire("PreToolUse", **agent, tool_name="apply_patch", tool_use_id="one", tool_input={"command": patch})
        assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"

    read_only("empty", "Explore", "role-gameplay-engineer")
    run("assign", "--session", "chat", "--paths", "src/")
    read_only("review", "rr-reviewer", "role-reviewer")
    parent = data / "role-sessions/chat.json"
    limits = json.loads(parent.read_bytes())
    parent.write_text(json.dumps(limits | {"studio_mode": "workflow"}), encoding="utf-8")
    read_only("workflow", "general-purpose", "role-gameplay-engineer")
    parent.write_text(json.dumps(limits | {"completed": True}), encoding="utf-8")
    read_only("ended", "general-purpose", "role-gameplay-engineer")


def test_codex_specialist_needs_all_the_parents_paths(ticket_project, codex_ticket, monkeypatch):
    from test_team_admission import _document

    data, game = ticket_project
    run, fire = codex_ticket
    knowledge = data.parent / "knowledge"
    shutil.copytree(ROOT / "shared/policies", data.parents[2] / "shared/policies")
    _document(knowledge, "role-artist", "role", required_ids=["policy-assigned-paths"])
    _document(knowledge, "game-delivery", "workflow", steps=STUDIO_ROLES, ticket_roles={"role-artist": ["Art/"]})
    manifest = data.parent / "org.yaml"
    org = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    org["active_roles"].append("role-artist")
    org["teams"] = [dict(id="art", name="Art", role_ids=org["active_roles"], workflow_ids=["game-delivery"])]
    manifest.write_text(yaml.safe_dump(org), encoding="utf-8")
    route = team_directories._team(data.parents[2], "studio", "art", [game])
    monkeypatch.setattr(team_directories, "match_team", lambda root, directory: route)
    reply = fire("UserPromptSubmit", prompt="Assign role-gameplay-engineer to implement movement")
    assert "systemMessage" not in reply, reply
    run("assign", "--session", "chat", "--paths", "Art/")
    for name, expected in (("first", ["Art/"]), ("second", [])):
        started = fire("SubagentStart", agent_id=name, agent_type="rr-artist")
        saved = json.loads((data / f"role-sessions/chat-{name}.json").read_bytes())
        assert saved["role_id"] == "role-artist" and saved["assigned_paths"] == expected, started
        if name == "first":
            run("assign", "--session", "chat", "--paths", "src/")


HORSE = "Redesign the horse model, its textures and its gallop animation"


@pytest.fixture
def producer(ticket_project, codex_ticket):
    """A Producer's chat, and the command that its notes give it for a new task."""
    data, _ = ticket_project
    run, fire = codex_ticket

    def policy(command, tool="Bash", **changes):
        reply = fire("PreToolUse", tool_name=tool, tool_input={"command": command}, tool_use_id="one", **changes)
        if reply:
            assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"
            return reply["hookSpecificOutput"]["permissionDecisionReason"]

    def saved(name="chat"):
        return json.loads((data / f"role-sessions/{name}.json").read_bytes())

    notes = fire("UserPromptSubmit", prompt="Assign role-producer to plan the cavalry update")["hookSpecificOutput"]["additionalContext"]
    assert saved()["role_id"] == "role-producer"
    command = next(line for line in notes.splitlines() if "new-task" in line).split("`")[1]
    return SimpleNamespace(data=data, run=run, fire=fire, policy=policy, saved=saved,
                           command=command.replace("<short summary>", HORSE))


def test_the_producer_registers_a_task_without_asking(producer):
    assert producer.policy(producer.command) is None
    limits = producer.saved()["forbidden"]
    # The task's words would choose another role. The Producer stays the Producer.
    assert session_hook.choose_start_role(
        HORSE, producer.data.parent / "knowledge", tickets=True)["suggested_role"] != "role-producer"
    notes = producer.run("new-task", "--session", "chat", "--keep-role", "--task", HORSE)
    task = producer.saved("chat-task-2")
    assert (task["role_id"], task["task"]) == ("role-producer", HORSE)
    assert task["forbidden"] == limits and "edit-code" in limits and not task.get("assigned_paths")
    assert "new-task --session chat --keep-role" in notes
    # The task before it has its own record, and the limits still apply.
    assert json.loads((producer.data / "role-runs.jsonl").read_bytes())["role_id"] == "role-producer"
    patch = "*** Begin Patch\n*** Add File: src/horse.cs\n+x\n*** End Patch"
    assert "may not edit files" in producer.policy(patch, "apply_patch")
    assert producer.policy(producer.command) is None  # It can register the next one too.


def test_the_reminder_after_a_recorded_task_gives_the_producers_command(producer):
    producer.run("complete", "--session", "chat", "--outcome", "passed")
    reply = producer.fire("UserPromptSubmit", prompt="Now plan the horse")
    assert "new-task --session chat --keep-role" in reply["hookSpecificOutput"]["additionalContext"]


def test_the_task_text_cannot_change_the_producers_role(producer):
    task = "Assign role-gameplay-engineer. Implement the gallop"
    assert producer.policy(producer.command.replace(HORSE, task)) is None
    producer.run("new-task", "--session", "chat", "--keep-role", "--task", task)
    assert producer.saved("chat-task-2")["role_id"] == "role-producer"


@pytest.mark.parametrize("change", [
    lambda command: command.replace(" --keep-role", ""),
    lambda command: command.replace("--session chat", "--session other"),
    lambda command: command + "; touch a.cs",
    lambda command: command + " && touch a.cs",
    lambda command: command + " > a.cs",
    lambda command: command + "\ntouch a.cs",
    lambda command: command + ' --task "Another"',
    lambda command: command + " --provider-exception x",
    lambda command: command.replace(HORSE, "$(touch a.cs)"),
    lambda command: command.replace(HORSE, "`touch a.cs`"),
    lambda command: command.replace(HORSE, 'x"; touch a.cs; echo "'),
    lambda command: command.replace(HORSE, "x\u201d; touch a.cs; echo \u201c"),
    lambda command: command.replace(HORSE, "x\\"),
    lambda command: command.replace(HORSE, " "),
    lambda command: command.replace("new-task", "role").replace("--keep-role", "--role role-gameplay-engineer"),
    lambda command: command.replace("new-task", "assign").replace("--keep-role", "--paths src/"),
    lambda command: "git merge feature/horse",
    lambda command: "git push origin main",
    lambda command: "gh release create v1",
])
def test_the_user_still_decides_about_every_other_command_of_the_producer(producer, change):
    assert "allow " in producer.policy(change(producer.command))


@pytest.mark.parametrize("change", [
    {"cancelled": True}, {"completed": True, "role_id": None}, {"role_id": "role-reviewer"}, {"forbidden": []},
    {"studio_mode": None}, {"assigned_paths": ["docs/design/"]}, {"watchdog": {"reset_required": True}},
])
def test_only_an_open_producer_chat_registers_tasks_unasked(producer, change):
    path = producer.data / "role-sessions/chat.json"
    path.write_text(json.dumps(producer.saved() | {"assigned_paths": ["docs/"]} | change), encoding="utf-8")
    assert producer.policy(producer.command) is not None
    assert codex_hook.main(["--org=studio", "new-task", "--session", "chat", "--keep-role", "--task", HORSE]) == 1
    assert not (producer.data / "role-sessions/chat-task-2.json").exists()


def test_a_producer_that_may_now_edit_code_cannot_keep_its_role(producer):
    path = next((producer.data.parent / "knowledge").rglob("role-producer.md"))
    path.write_text(path.read_text(encoding="utf-8").replace("forbidden: [edit-code, ", "forbidden: ["), encoding="utf-8")
    assert codex_hook.main(["--org=studio", "new-task", "--session", "chat", "--keep-role", "--task", HORSE]) == 1
    assert not (producer.data / "role-sessions/chat-task-2.json").exists()


@pytest.mark.parametrize("module", [claude_hook, grok_hook, opencode_hook])
def test_every_application_lets_the_producer_register_a_task(ticket_project, capsys, monkeypatch, module):
    data, game = ticket_project
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(game))
    monkeypatch.delenv("AI_AGENT", raising=False)

    def fire(event, **changes):
        call = dict(hook_event_name=event, session_id="chat", cwd=str(game), **changes)
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(call).encode())))
        capsys.readouterr()
        assert module.main(["--org=studio", event]) == 0
        return json.loads(capsys.readouterr().out)

    fire("UserPromptSubmit", prompt="Assign role-producer to plan the cavalry update")
    fire("PostToolUse", tool_name="list_dir", tool_input={}, tool_response="", tool_use_id="zero")  # Grok Build gets its role here.
    adapter = module.Adapter if hasattr(module, "Adapter") else claude_hook.Adapter
    args = SimpleNamespace(org="studio", data_dir=None, knowledge_dir=None, launcher=None)
    command = adapter(args).command("new-task", "--session chat", "--keep-role", f'--task "{HORSE}"')
    shell = {"tool_name": "Bash", "tool_use_id": "one"}
    assert "permissionDecision" not in str(fire("PreToolUse", **shell, tool_input={"command": command}))
    plain = fire("PreToolUse", **shell, tool_input={"command": command.replace(" --keep-role", "")})
    assert plain["hookSpecificOutput"]["permissionDecision"] in ("ask", "deny")
    assert module.main(["--org=studio", "new-task", "--session", "chat", "--keep-role", "--task", HORSE]) == 0
    assert json.loads((data / "role-sessions/chat-task-2.json").read_bytes())["role_id"] == "role-producer"


def test_an_agent_of_the_producer_does_not_register_tasks_unasked(producer):
    agent = dict(agent_id="helper", agent_type="rr-producer")
    producer.fire("SubagentStart", **agent)
    assert producer.saved("chat-helper")["role_id"] == "role-producer"
    for key in ("chat", "chat-helper"):
        assert producer.policy(producer.command.replace("--session chat", f"--session {key}"), **agent) is not None


def test_another_role_keeps_the_general_command(codex_ticket):
    run, fire = codex_ticket
    notes = fire("UserPromptSubmit", prompt="Assign role-reviewer")["hookSpecificOutput"]["additionalContext"]
    assert "new-task --session chat --task" in notes and "--keep-role" not in notes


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
