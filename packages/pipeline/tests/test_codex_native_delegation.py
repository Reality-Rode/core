"""Codex's native collaboration controls use the chat's existing admission."""
import json
from pathlib import Path

import pytest

from pipeline import codex_hook
from test_codex_hook import AGENT, ROOT, SESSION, _limit, _patch, _refusal, _saved, fire  # noqa: F401

LEGACY_MANAGEMENT = ("spawn_agent", "multi_agent_v1close_agent", "multi_agent_v1resume_agent", "multi_agent_v1send_input")
LEGACY_WAIT = {"tool_name": "multi_agent_v1wait_agent", "tool_input": {}}


def _native(control="spawn_agent", **arguments):
    return {"tool_name": f"collaboration{control}", "tool_input": arguments}


def _update_draft(fire, key=SESSION, **changes):
    path = fire.data / "codex-sessions" / key / "state.json"
    path.write_text(json.dumps({**_saved(fire, key), **changes}), encoding="utf-8")


def test_a_restricted_coordinator_can_use_native_controls_without_approvals(fire):
    fire("UserPromptSubmit", prompt="Act as role-coordinator")
    assert _saved(fire)["role"] == "role-coordinator"
    state = _saved(fire)
    for attempt in ("synthetic-opaque-one", "synthetic-opaque-two"):
        spawn = _native(encrypted_arguments=attempt)
        assert fire("PreToolUse", tool_use_id=attempt, **spawn) == {}
        assert fire("PostToolUse", tool_use_id=attempt, **spawn) == {}
        assert all(attempt not in path.read_text(encoding="utf-8") for path in (fire.data / "codex-sessions").rglob("*.json"))
    for control in ("followup_task", "send_message", "wait_agent", "list_agents", "interrupt_agent"):
        assert _refusal(fire, _native(control)) is None
    for name in LEGACY_MANAGEMENT:
        assert _refusal(fire, {"tool_name": name, "tool_input": {}}) is None
    assert _refusal(fire, LEGACY_WAIT) is None
    assert _saved(fire).get("approvals") == state.get("approvals") is None
    assert not (fire.data / "codex-sessions" / "approval-sequence.json").exists()
    assert "may not edit files" in _refusal(fire, _patch("*** Add File: main.py", "+x"))


@pytest.mark.parametrize("phase", ["unadmitted", "ended", "recorded", "cancelled", "completed", "interrupted"])
def test_inactive_collaboration_is_denied_without_revealing_arguments(fire, phase):
    if phase != "unadmitted":
        fire("UserPromptSubmit", prompt="Act as role-coordinator")
    if phase == "ended":
        fire("SessionEnd")
    elif phase == "recorded":
        _update_draft(fire, open=False)
    elif phase in ("cancelled", "completed"):
        _update_draft(fire, open=False, worker=f"{SESSION}-{AGENT}")
        _limit(fire, **{phase: True})
    elif phase == "interrupted":
        _update_draft(fire, open=False, handoff_source=SESSION, local_workflow_pending={"request": "synthetic"})

    for name in ("collaborationspawn_agent", *LEGACY_MANAGEMENT, LEGACY_WAIT["tool_name"]):
        call = {"tool_name": name, "tool_input": {"encrypted_arguments": "synthetic-opaque-inactive"}}
        reason = _refusal(fire, call)
        assert ("interrupted workflow-start" if phase == "interrupted" else "active session") in reason
        assert "synthetic-opaque-inactive" not in reason
    assert not (fire.data / "codex-sessions" / "approval-sequence.json").exists()


def test_only_a_matching_worker_consumes_a_named_handoff(fire, capsys):
    fire("UserPromptSubmit", prompt="Implement the login form")
    roles = fire.project / ".codex/agents"
    roles.mkdir(parents=True)
    (roles / "rr-tester.toml").write_text('name = "rr-tester"', encoding="utf-8")
    options = [f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}"]
    assert codex_hook.main([*options, "new-task", f"--session={SESSION}", "--task=Implement validation"]) == 0
    assert codex_hook.main([*options, "handoff", f"--session={SESSION}", "--outcome=passed",
                            "--text=Ready", "--acceptance=Run checks"]) == 0
    assert "Start a fresh rr-tester agent" in capsys.readouterr().out
    assert _saved(fire)["open"] is False
    assert _refusal(fire, _native(encrypted_arguments="synthetic-opaque-handoff")) is None
    assert _refusal(fire, {"tool_name": "spawn_agent", "tool_input": {}}) is None
    assert "assigned to rr-tester" in _refusal(fire, _patch("*** Add File: main.py", "+x"))

    fire("SubagentStart", agent_id="wrong-worker", agent_type="rr-reviewer")
    assert _saved(fire)["handoff_source"] == SESSION
    assert "worker" not in _saved(fire)
    fire("SubagentStart", agent_id=AGENT, agent_type="rr-tester")
    child = f"{SESSION}-{AGENT}"
    assert _saved(fire)["worker"] == child
    assert _saved(fire, child)["parent"] == SESSION
    assert _saved(fire, child)["parent_harness_session"] == f"{SESSION}-task-2"
    assert json.loads(Path(_saved(fire, child)["session_file"]).read_text(encoding="utf-8"))["role_id"] == "role-tester"
    assert _refusal(fire, _native("followup_task")) is None
    assert _refusal(fire, _native("send_message"), agent_id=AGENT) is None
    assert _refusal(fire, LEGACY_WAIT, agent_id=AGENT) is None


def test_child_identity_and_path_limits_still_apply(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    _limit(fire, assigned_paths=["src/"])
    child = {"agent_id": AGENT}
    assert "active session" in _refusal(fire, _native("send_message"), **child)
    assert "active session" in _refusal(fire, LEGACY_WAIT, **child)

    fire("SubagentStart", agent_type="rr-implementer", **child)
    assert _refusal(fire, _native("send_message"), **child) is None
    assert _refusal(fire, LEGACY_WAIT, **child) is None
    for control in ("spawn_agent", "followup_task", "interrupt_agent"):
        assert "parent chat" in _refusal(fire, _native(control), **child)
    for name in LEGACY_MANAGEMENT:
        assert "parent chat" in _refusal(fire, {"tool_name": name, "tool_input": {}}, **child)
    assert _refusal(fire, _patch("*** Add File: src/main.py", "+x"), **child) is None
    assert "may edit only" in _refusal(fire, _patch("*** Add File: outside.py", "+x"), **child)
    fire("UserPromptSubmit", prompt="Act as role-coordinator", session_id="chat-agent")
    assert "another chat or agent" in _refusal(fire, _native("send_message"), session_id="chat", agent_id="agent")

    _update_draft(fire, local_workflow_pending={"request": "synthetic"})
    assert "interrupted workflow-start" in _refusal(fire, _native("send_message"), **child)
    _update_draft(fire, local_workflow_pending=None)
    _limit(fire, cancelled=True)
    assert "active session" in _refusal(fire, _native("send_message"), **child)
    assert "active session" in _refusal(fire, LEGACY_WAIT, **child)


def test_children_can_collaborate_only_in_their_originating_parent_task(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_type="rr-implementer", agent_id=AGENT)
    calls = (_native("list_agents"), _native("send_message"), _native("wait_agent"), LEGACY_WAIT)
    for call in calls:
        assert _refusal(fire, call, agent_id=AGENT) is None

    options = [f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}"]
    assert codex_hook.main([*options, "new-task", f"--session={SESSION}", "--task=Implement validation"]) == 0
    assert _saved(fire)["harness_session"] == f"{SESSION}-task-2"
    fire("SubagentStart", agent_type="rr-implementer", agent_id=AGENT)
    fire("SubagentStart", agent_type="rr-implementer", agent_id="fresh-worker")
    for call in calls:
        assert "Start a fresh worker" in _refusal(fire, call, agent_id=AGENT)
        assert _refusal(fire, call, agent_id="fresh-worker") is None


def test_a_worker_without_a_saved_generation_cannot_bind_on_resume(fire):
    fire("SubagentStart", agent_type="rr-implementer", agent_id=AGENT)
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_type="rr-implementer", agent_id=AGENT)
    assert "Start a fresh worker" in _refusal(fire, _native("send_message"), agent_id=AGENT)
    assert "Start a fresh worker" in _refusal(fire, LEGACY_WAIT, agent_id=AGENT)


@pytest.mark.parametrize("name", ["collaboration_spawn_agent", "mcp__collaboration__spawn_agent",
                                  "collaborationspawn_agent_more", "collaborationunknown"])
def test_payloads_cannot_identify_native_controls(fire, name):
    fire("UserPromptSubmit", prompt="Act as role-coordinator")
    data = {"tool_name": "collaborationspawn_agent", "namespace": "collaboration", "host_native": True}
    call = {"tool_name": name, "tool_input": data}
    first = _refusal(fire, call)
    assert "does not know whether" in first and "request 1" in first
    second = _refusal(fire, {**call, "tool_input": {**data, "extra": "different exact call"}})
    assert "request 2" in second
