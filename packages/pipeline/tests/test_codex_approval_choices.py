"""Short replies apply only to the one request displayed at the end of the preceding turn."""
import json

import pytest

from pipeline import codex_hook
from test_codex_hook import AGENT, _approval, _native_approval_event, _refusal, _saved, fire  # noqa: F401


CALL = {"tool_name": "write_example", "tool_input": {"path": "a"}}
OTHER = {**CALL, "tool_input": {"path": "b"}}


def _present(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    reason = _refusal(fire, CALL)
    message = reason.removeprefix("RealityRode: ").split("\nReply in this chat", 1)[0]
    fire("Stop", last_assistant_message=message)
    return reason, message


@pytest.mark.parametrize("decision", ["Approve", "Decline"])
def test_one_displayed_request_accepts_the_next_short_answer(fire, decision):
    reason, message = _present(fire)
    assert "Approve" in message and "Decline" in message
    fire("UserPromptSubmit", prompt=decision + "\r\n")
    request = _saved(fire)["approvals"][_approval(reason).split()[-1]]
    assert request["decision"] == decision.lower()
    assert bool(_refusal(fire, CALL)) == (decision == "Decline")
    assert _refusal(fire, OTHER)


@pytest.mark.parametrize("case", ["changed", "expired", "later", "agent", "wrapper", "ambiguous", "quoted"])
def test_short_replies_fail_closed(fire, monkeypatch, case):
    reason, message = _present(fire)
    if case == "changed":
        fire("Stop", last_assistant_message=message.replace('"a"', '"b"'))
    elif case == "expired":
        deadline = _saved(fire)["approvals"][_approval(reason).split()[-1]]["expires"]
        monkeypatch.setattr(codex_hook.time, "time", lambda: deadline)
    elif case == "later":
        fire("UserPromptSubmit", prompt="Explain this instead")
    elif case == "ambiguous":
        _refusal(fire, OTHER)
    prompt = {"quoted": "> Approve", "wrapper": json.dumps({"answer": "Approve"})}.get(case, "Approve")
    fire("UserPromptSubmit", prompt=prompt, **({"agent_id": AGENT} if case == "agent" else {}))
    assert all(not item.get("decision") for item in _saved(fire)["approvals"].values())


def test_unverifiable_async_buttons_redirect_before_the_click(fire):
    reason, _ = _present(fire)
    tool = "request_user_input_async"
    question = {"title": "Choose", "options": [_approval(reason), "Decline"]}
    assert "standalone" in _refusal(fire, {"tool_name": tool, "tool_input": {"questions": [question]}})
    ordinary = {"title": "Which color?", "options": ["Blue", "Green"]}
    assert not _refusal(fire, {"tool_name": tool, "tool_input": {"questions": [ordinary]}})
    assert _refusal(fire, CALL)


def test_verified_button_does_not_need_a_typed_answer(fire):
    reason, _ = _present(fire)
    key, event = _native_approval_event(reason)
    assert fire("PreToolUse", **event) == {}
    response = json.dumps({"answers": {key: {"answers": ["Approve"]}}})
    fire("PostToolUse", **event, tool_response=response)
    assert not _refusal(fire, CALL)
    assert _refusal(fire, OTHER)


def test_missing_final_message_shows_a_working_fallback(fire):
    reason, _ = _present(fire)
    fire("Stop")
    reply = fire("UserPromptSubmit", prompt="Approve")
    assert _approval(reason) in str(reply)
    assert _refusal(fire, CALL)
    fire("UserPromptSubmit", prompt=_approval(reason))
    assert not _refusal(fire, CALL)


@pytest.mark.parametrize("event", [{}, {"prompt": {"message": "Continue"}}])
def test_malformed_intervening_turn_consumes_the_shortcut(fire, event):
    _present(fire)
    fire("UserPromptSubmit", **event)
    fire("UserPromptSubmit", prompt="Approve")
    assert _refusal(fire, CALL)


def test_changed_path_cannot_stand_in_for_the_exact_question(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    call = {**CALL, "tool_input": {"path": "a`b"}}
    question = _refusal(fire, call).removeprefix("RealityRode: ").split("\nReply in this chat", 1)[0]
    assert r"a\u0060b" in question
    fire("Stop", last_assistant_message=question.replace(r"a\u0060b", "a'b"))
    fire("UserPromptSubmit", prompt="Approve")
    assert _refusal(fire, call)


def test_expired_question_cannot_be_presented_for_a_new_request(fire, monkeypatch):
    reason, message = _present(fire)
    deadline = _saved(fire)["approvals"][_approval(reason).split()[-1]]["expires"]
    monkeypatch.setattr(codex_hook.time, "time", lambda: deadline)
    assert _approval(_refusal(fire, CALL)) != _approval(reason)
    fire("Stop", last_assistant_message=message)
    fire("UserPromptSubmit", prompt="Approve")
    assert _refusal(fire, CALL)
