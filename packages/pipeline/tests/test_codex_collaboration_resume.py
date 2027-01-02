"""Native Codex controls must follow resumed turns without admitting a new task."""
import pytest

from pipeline import codex_hook
from test_codex_hook import AGENT, ROOT, SESSION, _limit, _patch, _refusal, _saved, fire  # noqa: F401
from test_codex_native_delegation import LEGACY_WAIT, _native

CHILD = f"{SESSION}-{AGENT}"


def _command(fire, name, *args):
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}",
                            name, f"--session={SESSION}", *args]) == 0


def test_parent_followup_after_record_can_delegate_again(fire):
    fire("UserPromptSubmit", prompt="Act as role-coordinator")
    _command(fire, "complete", "--outcome=passed")
    assert not _saved(fire)["open"]
    for prompt in (" ", "  <task-notification>finished", {"message": "Continue"}):
        fire("UserPromptSubmit", prompt=prompt)
        assert "active session" in _refusal(fire, _native(prompt="Continue"))

    fire("UserPromptSubmit", prompt="Continue")
    assert _saved(fire)["prompted"] and not _saved(fire)["open"]
    assert _refusal(fire, _native()) is None
    assert _refusal(fire, LEGACY_WAIT) is None
    assert "may not edit files" in _refusal(fire, _patch("*** Add File: main.py", "+x"))
    fire("PostToolUse", tool_use_id="spawn", **_native())
    _command(fire, "complete", "--outcome=passed")
    assert _saved(fire)["turn"] == 2
    assert "active session" in _refusal(fire, _native())


def _stop_child(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_id=AGENT, agent_type="rr-reviewer")
    fire("SubagentStop", agent_id=AGENT)
    assert not _saved(fire, CHILD)["open"]


def test_child_can_reply_on_a_followup_without_a_second_start(fire):
    _stop_child(fire)
    parent = _saved(fire)
    for prompt in ("", "  ", "  <task-notification>finished", {"message": "Continue"}):
        fire("UserPromptSubmit", agent_id=AGENT, prompt=prompt)
        assert "active session" in _refusal(fire, _native("send_message", prompt="Continue"), agent_id=AGENT)

    assert fire("UserPromptSubmit", agent_id=AGENT, prompt="Act as role-implementer") == {}
    assert _saved(fire) == parent
    assert _saved(fire, CHILD)["role"] == "role-reviewer"
    assert _refusal(fire, _native("send_message"), agent_id=AGENT) is None
    assert _refusal(fire, LEGACY_WAIT, agent_id=AGENT) is None
    assert "parent chat" in _refusal(fire, _native(), agent_id=AGENT)
    assert "may not edit files" in _refusal(fire, _patch("*** Add File: main.py", "+x"), agent_id=AGENT)
    fire("SubagentStop", agent_id=AGENT)
    assert "active session" in _refusal(fire, LEGACY_WAIT, agent_id=AGENT)


@pytest.mark.parametrize("phase", ["ended", "closed", "new-task", "completed", "cancelled"])
def test_child_followup_cannot_revive_an_inactive_or_superseded_parent(fire, phase):
    _stop_child(fire)
    if phase == "ended":
        fire("SessionEnd")
    elif phase == "closed":
        _command(fire, "complete", "--outcome=passed")
    elif phase == "new-task":
        _command(fire, "new-task", "--task=Implement a different form")
    else:
        _limit(fire, **{phase: True})
    fire("UserPromptSubmit", agent_id=AGENT, prompt="Continue")
    assert _refusal(fire, _native("send_message"), agent_id=AGENT)
    assert not _saved(fire, CHILD)["open"]
    if phase == "closed":
        fire("UserPromptSubmit", prompt="Continue")
        assert _refusal(fire, _native("followup_task")) is None
        assert _refusal(fire, LEGACY_WAIT, agent_id=AGENT)
        fire("UserPromptSubmit", agent_id=AGENT, prompt="Continue")
        assert _refusal(fire, LEGACY_WAIT, agent_id=AGENT) is None


def test_agent_prompt_cannot_reopen_a_parent_with_a_colliding_key(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    _command(fire, "complete", "--outcome=passed")
    before = _saved(fire)
    chat, agent = SESSION.rsplit("-", 1)
    fire("UserPromptSubmit", session_id=chat, agent_id=agent, prompt="Continue")
    assert _saved(fire) == before
    assert _refusal(fire, _native())
