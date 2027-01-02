from argparse import Namespace
import json
import re
import shutil

import pytest
import yaml

from pipeline import claude_hook, codex_hook, grok_hook, opencode_hook, session_hook
from test_game_studio_org import ROOT, STUDIO_ROLES, codex_ticket, ticket_project, workspace  # noqa: F401
from test_team_admission import _assign, _document


WORKFLOW = "animal-design"
MANAGED = "managed-design"


@pytest.fixture
def local_studio(ticket_project):
    data, game = ticket_project
    code = data.parents[2]
    knowledge = data.parent / "knowledge"
    shutil.copytree(ROOT / "shared/policies", code / "shared/policies")
    _document(knowledge, "game-delivery", "workflow", steps=STUDIO_ROLES, docs_editors={"art": ["role-producer"]})
    _document(knowledge, WORKFLOW, "workflow", steps=["role-producer", "role-game-designer", "role-reviewer"])
    _document(knowledge, MANAGED, "workflow", schema_version=2, active=True, default=False,
              name="Managed design", steps=[{"step_id": "design", "role_id": "role-producer",
                                             "required_policy_ids": [], "exclusive_paths": [],
                                             "output_contract": "design-v1", "required_checks": ["artifact-nonempty"],
                                             "attempt_limit": 1}],
              communication={"default": "deny", "edges": []},
              budgets={"max_corrective_retries_per_edge": 1, "max_rejection_events": 1,
                       "max_transport_retries": 1}, completion={"hook_id": "none", "require_all_steps_accepted": True})
    manifest = data.parent / "org.yaml"
    org = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    org["teams"] = [{"id": "art", "name": "Art", "role_ids": org["active_roles"],
                     "workflow_ids": ["game-delivery", WORKFLOW, MANAGED]}]
    manifest.write_text(yaml.safe_dump(org), encoding="utf-8")
    _assign(code, "studio", "art", game)
    return data


def _snapshot(data):
    root = data.parents[2]
    return {path.relative_to(root): path.read_bytes()
            for records in (data, root / "data") for path in records.rglob("*") if path.is_file()}


def _context(reply):
    return reply["hookSpecificOutput"]["additionalContext"]


def test_studio_switch_refuses_workflow_change_and_preserves_same_workflow(local_studio, codex_ticket, capsys):
    data = local_studio
    _, fire = codex_ticket
    initial = _context(fire("UserPromptSubmit", prompt="Assign role-producer"))
    assert "Workflow: game-delivery" in initial
    assert "workflow-start --session chat" in initial
    before = _snapshot(data)
    args = ["switch", "--org=studio", "--session=chat", "--role=role-producer"]
    for flags in (["--check-only"], []):
        assert session_hook.main([*args, f"--workflow={WORKFLOW}", *flags]) == 1
        refusal = json.loads(capsys.readouterr().out)
        error = refusal["error"]
        assert "REFUSE_WORKFLOW_SWITCH" in error and "start a fresh run in the assigned project" in error
        assert "link the existing feature" in error and "authorized operator" in error
        assert "Codex" not in error and "workflow-start" not in error
        assert session_hook.main([*args, "--workflow=game-delivery", *flags]) == 0
        control = json.loads(capsys.readouterr().out)
        assert control["workflow_id"] == "game-delivery" and control["switched_to"] == "role-producer"
        assert "Workflow: game-delivery | Step: 0" in control["pack_text"]
        assert _snapshot(data) == before
    for hook in (claude_hook, codex_hook, grok_hook, opencode_hook):
        adapter = hook.Adapter(Namespace(org="studio", data_dir=None, knowledge_dir=None, launcher=None))
        reply = adapter.harness("switch", "--session=chat", "--role=role-producer", f"--workflow={WORKFLOW}",
                                "--check-only")
        assert reply["error"] == error
    assert _snapshot(data) == before
    resumed = _context(fire("SessionStart", source="resume"))
    assert "Role: role-producer | Workflow: game-delivery | Step: 0" in resumed


def test_codex_starts_a_fresh_workflow_with_the_same_feature(local_studio, codex_ticket, capsys):
    data = local_studio
    run, fire = codex_ticket
    context = _context(fire("UserPromptSubmit", prompt="Assign role-producer"))
    assert "workflow-start" in context
    run("feature", "--session=chat", "--name=Animal design", "--new")
    saved = data / "role-sessions/chat.json"
    old = json.loads(saved.read_bytes())
    assert old["assigned_paths"] == ["docs/"]
    before = _snapshot(data)
    options = ["workflow-start", "--session=chat", f"--workflow={WORKFLOW}", "--task=Assign role-reviewer"]
    preview = run(*options, "--check-only")
    assert "Ready to start local workflow animal-design at step 0 as role-producer" in preview
    assert "Team art" in preview and old["feature"]["id"] in preview and "No assigned edit paths" in preview
    assert _snapshot(data) == before

    # The task's explicit Reviewer label never selects a later role in a workflow start.
    command = next(text for text in context.split("`") if "workflow-start --session chat" in text)
    command = command.replace("<workflow-id>", WORKFLOW).replace("<short summary>", "Assign role-reviewer")
    shell = {"tool_name": "Bash", "tool_input": {"command": command}, "tool_use_id": "workflow"}
    assert fire("PreToolUse", **shell) == {}
    shell["tool_input"]["command"] = command.removesuffix(" --check-only")
    refusal = fire("PreToolUse", **shell)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "starting at step 0 as role-producer" in refusal
    assert not re.search(r"\b[0-9a-f]{64}\b", refusal)
    offered = re.findall(r"`((?:allow [0-9a-f]{8}|Approve [^`]+ request \d+))`", refusal)
    assert len(offered) == 1
    fire("UserPromptSubmit", prompt=offered[0])
    original = saved.read_bytes()
    saved.write_text(json.dumps({**old, "feature": None}), encoding="utf-8")
    changed_scope = fire("PreToolUse", **shell)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "feature none" in changed_scope and offered[0] not in changed_scope
    saved.write_bytes(original)

    policy = next((data.parent / "knowledge").rglob("policy-studio-authorization.md"))
    original_policy = policy.read_bytes()
    policy.write_bytes(original_policy + b"\nConfirm this revised Studio policy before acting.\n")
    changed_policy = fire("PreToolUse", **shell)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "starting at step 0 as role-producer" in changed_policy and offered[0] not in changed_policy
    policy.write_bytes(original_policy)
    assert fire("PreToolUse", **shell) == {}

    saved.write_text(json.dumps({**old, "feature": None}), encoding="utf-8")
    before = _snapshot(data)
    assert codex_hook.main(["--org=studio", *options]) == 1
    assert "approved workflow assignment changed" in capsys.readouterr().err
    assert _snapshot(data) == before
    saved.write_bytes(original)

    assert "Started local workflow animal-design at step 0 as role-producer" in run(*options)
    next_session = data / "role-sessions/chat-task-2.json"
    fresh = json.loads(next_session.read_bytes())
    assert fresh["org_id"] == "studio" and fresh["team_id"] == "art"
    assert fresh["workflow_run_id"] == "chat-task-2" and fresh["workflow_id"] == WORKFLOW
    assert fresh["studio_mode"] == "workflow" and fresh["step"] == 0 and fresh["role_id"] == "role-producer"
    assert fresh["feature"] == old["feature"] and fresh["turn"] == 0
    assert "policy-studio-authorization" in fresh["required_ids"]
    assert "edit-code" in fresh["forbidden"] and not fresh.get("assigned_paths") and not fresh.get("docs_only")
    old_after = json.loads(saved.read_bytes())
    assert old_after["workflow_id"] == "game-delivery" and old_after["feature"] == old["feature"]
    assert old_after["turn"] == old["turn"] + 1 and old_after["assigned_paths"] == ["docs/"]
    draft = json.loads((data.parents[2] / "data/codex-sessions/chat/state.json").read_bytes())
    assert draft["harness_session"] == "chat-task-2" and not draft.get("allowed")
    for event, kwargs in [("UserPromptSubmit", {"prompt": "Continue"}), ("SessionStart", {"source": "resume"})]:
        assert "Role: role-producer | Workflow: animal-design | Step: 0" in _context(fire(event, **kwargs))


def test_refused_starts_make_no_changes(local_studio, codex_ticket, capsys):
    data = local_studio
    _, fire = codex_ticket
    fire("UserPromptSubmit", prompt="Assign role-producer")
    args = ["--org=studio", "workflow-start", "--session=chat", "--task=Research only"]
    before = _snapshot(data)
    for workflow, error in (("absent", "unavailable"), (MANAGED, "REFUSE_MANAGED")):
        for flags in (["--check-only"], []):
            assert codex_hook.main([*args, f"--workflow={workflow}", *flags]) == 1
            assert error in capsys.readouterr().err
            assert _snapshot(data) == before

    conflict = data / "role-sessions/chat-task-2.json"
    shutil.copyfile(data / "role-sessions/chat.json", conflict)
    before = _snapshot(data)
    assert codex_hook.main([*args, f"--workflow={WORKFLOW}"]) == 1
    assert "already in use" in capsys.readouterr().err
    assert _snapshot(data) == before

    conflict.unlink()
    source = data / "role-sessions/chat.json"
    different_team = json.loads(source.read_bytes()) | {"team_id": "other-team"}
    source.write_text(json.dumps(different_team), encoding="utf-8")
    before = _snapshot(data)
    assert codex_hook.main([*args, f"--workflow={WORKFLOW}"]) == 1
    assert "Session team does not match" in capsys.readouterr().err
    assert _snapshot(data) == before


def test_workflow_start_recovers_an_interrupted_draft_write(local_studio, codex_ticket, capsys, monkeypatch):
    data = local_studio
    run, fire = codex_ticket
    fire("UserPromptSubmit", prompt="Assign role-producer")
    run("feature", "--session=chat", "--name=Animal design", "--new")
    args = ["--org=studio", "workflow-start", "--session=chat", f"--workflow={WORKFLOW}", "--task=Research only"]
    original_save = codex_hook.Adapter.save

    def interrupt(adapter, key, state):
        if state.get("cause") == "workflow-start":
            raise OSError("Interrupted draft write")
        original_save(adapter, key, state)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(codex_hook.Adapter, "save", interrupt)
        assert codex_hook.main(args) == 1
        assert "Interrupted draft write" in capsys.readouterr().err

    target = data / "role-sessions/chat-task-2.json"
    admitted = json.loads(target.read_bytes())
    assert admitted["studio_mode"] == "workflow"
    assert "interrupted" in _context(fire("UserPromptSubmit", prompt="Continue"))
    read = {"tool_name": "Bash", "tool_input": {"command": "git status"}, "tool_use_id": "read"}
    assert fire("PreToolUse", **read) == {}
    fire("PostToolUse", **read)
    blocked = fire("PreToolUse", tool_name="Bash", tool_input={"command": "echo test > file"}, tool_use_id="write")
    assert blocked["hookSpecificOutput"]["permissionDecision"] == "deny"
    before = _snapshot(data)
    for change in (["new-task", "--task=Unrelated work"], ["feature", "--name=Something else"],
                   ["role", "--role=role-reviewer"], ["handoff", "--outcome=unknown", "--text=Advance"],
                   ["assign", "--paths=docs/"]):
        assert codex_hook.main(["--org=studio", *change, "--session=chat"]) == 1
        assert "exact pending workflow start" in capsys.readouterr().err
        assert _snapshot(data) == before
    assert codex_hook.main([*args[:-1], "--task=Different task"]) == 1
    assert "exact pending workflow" in capsys.readouterr().err
    assert _snapshot(data) == before

    for field, wrong in (("assigned_paths", ["src/"]), ("role_id", "role-reviewer"),
                         ("feature", None), ("studio_project", str(data))):
        target.write_text(json.dumps({**admitted, field: wrong}), encoding="utf-8")
        before = _snapshot(data)
        assert codex_hook.main(args) == 1
        assert "changed" in capsys.readouterr().err
        assert _snapshot(data) == before
    target.write_text(json.dumps(admitted), encoding="utf-8")
    before = _snapshot(data)
    assert codex_hook.main([*args, "--check-only"]) == 0
    assert "Ready to start" in capsys.readouterr().out
    assert _snapshot(data) == before
    assert codex_hook.main(args) == 0
    assert "chat-task-2" in capsys.readouterr().out
    assert json.loads(target.read_bytes()) == admitted
    assert "Workflow: animal-design" in _context(fire("UserPromptSubmit", prompt="Continue"))


def test_workflow_start_rechecks_scope_at_admission(local_studio, codex_ticket, capsys, monkeypatch):
    data = local_studio
    run, fire = codex_ticket
    fire("UserPromptSubmit", prompt="Assign role-producer")
    run("feature", "--session=chat", "--name=Animal design", "--new")
    source = data / "role-sessions/chat.json"
    original_harness = codex_hook.Adapter.harness

    def relink(adapter, *command):
        if command[0] == "admit" and any(arg.startswith("--local-workflow-digest=") for arg in command):
            state = json.loads(source.read_bytes())
            source.write_text(json.dumps({**state, "feature": None}), encoding="utf-8")
        return original_harness(adapter, *command)

    monkeypatch.setattr(codex_hook.Adapter, "harness", relink)
    args = ["--org=studio", "workflow-start", "--session=chat", f"--workflow={WORKFLOW}", "--task=Research only"]
    assert codex_hook.main(args) == 1
    assert "assignment changed after preview" in capsys.readouterr().err
    assert not (data / "role-sessions/chat-task-2.json").exists()
    draft_path = data.parents[2] / "data/codex-sessions/chat/state.json"
    draft = json.loads(draft_path.read_bytes())
    assert draft["harness_session"] == "chat" and "local_workflow_pending" not in draft
