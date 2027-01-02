"""Codex's native collaboration controls use the chat's existing admission."""
import json
from pathlib import Path

import pytest

from pipeline import codex_hook
from test_codex_hook import AGENT, ROOT, SESSION, _limit, _patch, _refusal, _saved, fire  # noqa: F401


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

    reason = _refusal(fire, _native(encrypted_arguments="synthetic-opaque-inactive"))
    assert ("interrupted workflow-start" if phase == "interrupted" else "active session") in reason
    assert "synthetic-opaque-inactive" not in reason
    assert not (fire.data / "codex-sessions" / "approval-sequence.json").exists()


def test_a_named_handoff_still_admits_only_the_matching_worker(fire, capsys):
    fire("UserPromptSubmit", prompt="Implement the login form")
    roles = fire.project / ".codex/agents"
    roles.mkdir(parents=True)
    (roles / "rr-tester.toml").write_text('name = "rr-tester"', encoding="utf-8")
    options = [f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}"]
    assert codex_hook.main([*options, "handoff", f"--session={SESSION}", "--outcome=passed",
                            "--text=Ready", "--acceptance=Run checks"]) == 0
    assert "Start a fresh rr-tester agent" in capsys.readouterr().out
    assert _saved(fire)["open"] is False
    assert _refusal(fire, _native(encrypted_arguments="synthetic-opaque-handoff")) is None
    assert "assigned to rr-tester" in _refusal(fire, _patch("*** Add File: main.py", "+x"))

    fire("SubagentStart", agent_id="wrong-worker", agent_type="rr-reviewer")
    assert _saved(fire)["handoff_source"] == SESSION
    assert "worker" not in _saved(fire)
    fire("SubagentStart", agent_id=AGENT, agent_type="rr-tester")
    child = f"{SESSION}-{AGENT}"
    assert _saved(fire)["worker"] == child
    assert _saved(fire, child)["parent"] == SESSION
    assert json.loads(Path(_saved(fire, child)["session_file"]).read_text(encoding="utf-8"))["role_id"] == "role-tester"
    assert _refusal(fire, _native("followup_task")) is None


def test_child_identity_and_path_limits_still_apply(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    _limit(fire, assigned_paths=["src/"])
    child = {"agent_id": AGENT}
    assert "active session" in _refusal(fire, _native("send_message"), **child)

    fire("SubagentStart", agent_type="rr-implementer", **child)
    assert _refusal(fire, _native("send_message"), **child) is None
    for control in ("spawn_agent", "followup_task", "interrupt_agent"):
        assert "parent chat" in _refusal(fire, _native(control), **child)
    assert _refusal(fire, _patch("*** Add File: src/main.py", "+x"), **child) is None
    assert "may edit only" in _refusal(fire, _patch("*** Add File: outside.py", "+x"), **child)
    fire("UserPromptSubmit", prompt="Act as role-coordinator", session_id="chat-agent")
    assert "another chat or agent" in _refusal(fire, _native("send_message"), session_id="chat", agent_id="agent")

    _update_draft(fire, local_workflow_pending={"request": "synthetic"})
    assert "interrupted workflow-start" in _refusal(fire, _native("send_message"), **child)
    _update_draft(fire, local_workflow_pending=None)
    _limit(fire, cancelled=True)
    assert "active session" in _refusal(fire, _native("send_message"), **child)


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
