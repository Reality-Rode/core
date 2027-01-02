import json
import shutil

import pytest
import yaml

from pipeline import codex_hook, session_hook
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
    assert "Workflow: game-delivery" in _context(fire("UserPromptSubmit", prompt="Assign role-producer"))
    before = _snapshot(data)
    args = ["switch", "--org=studio", "--session=chat", "--role=role-producer"]
    for flags in (["--check-only"], []):
        assert session_hook.main([*args, f"--workflow={WORKFLOW}", *flags]) == 1
        refusal = json.loads(capsys.readouterr().out)
        assert "REFUSE_WORKFLOW_SWITCH" in refusal["error"] and "workflow-start" in refusal["error"]
        assert session_hook.main([*args, "--workflow=game-delivery", *flags]) == 0
        control = json.loads(capsys.readouterr().out)
        assert control["workflow_id"] == "game-delivery" and control["switched_to"] == "role-producer"
        assert "Workflow: game-delivery | Step: 0" in control["pack_text"]
        assert _snapshot(data) == before
    resumed = _context(fire("SessionStart", source="resume"))
    assert "Role: role-producer | Workflow: game-delivery | Step: 0" in resumed


def test_codex_starts_a_fresh_workflow_with_the_same_feature(local_studio, codex_ticket):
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
    fire("UserPromptSubmit", prompt="allow " + refusal.split("`allow ")[1][:8])
    assert fire("PreToolUse", **shell) == {}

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
