import copy
import json

import pytest

from pipeline import drafter, shadow_scenarios
from pipeline.codex_provider import CodexProviderError
from pipeline.drafter import StudioProvider


COMMAND = "shadow/scenarios"


def _request(**changes):
    return {
        "kind": "role",
        "target_id": "role-art-reviewer",
        "artifact_markdown": (
            "---\nid: role-art-reviewer\ntype: role\nowner: synthetic@example.test\n"
            "tags: [art, studio]\n---\nReview art issues before a playtest.\n\n"
            "## Owner preferences\n\nSynthetic prior answer.\n\n"
            "### Example\n\nSynthetic elaboration.\n\n## Escalation\n\nSend blockers to the lead."
        ),
        "brief": "A demo is starting soon.",
        "provider": "local",
        **changes,
    }


def _candidate():
    tradeoffs = [
        ("judgment", "Lighting artifact", "A tester sees a flicker in the last room. Which evidence do you want?"),
        ("exception", "Demo build", "The demo is ready except for one icon. How would you handle the exception?"),
        ("handoff", "Missing reviewer", "An artist is away when a blocker arrives. Who should receive it first?"),
        ("quality", "Texture noise", "A texture looks grainy when zoomed in. What would you check first?"),
    ]
    return {"scenarios": [
        {
            "id": f"art-{focus}", "focus": focus, "title": title, "situation": situation,
            "trigger": f"An art reviewer needs to address {title.lower()}.",
            "choices": [
                {"label": "I would check the latest build", "preference": "Use the latest build as evidence.",
                 "next": "priority"},
                {"label": "I would ask the tester for a clip", "preference": "Ask for a clip showing the issue.",
                 "next": "exception" if focus == "quality" else "quality"},
            ],
        }
        for focus, title, situation in tradeoffs
    ]}


class _FakeConnection:
    def __init__(self, candidate):
        self.candidate = candidate
        self.passed = False
        self.calls = []

    def status(self):
        return {
            "states": {"execution_permitted": self.passed},
            "available_models": ["fixture-model"],
            "refusal": None,
        }

    def select_model(self, model):
        assert model == "fixture-model"
        return self.status()

    def probe(self, **kwargs):
        self.passed = True
        return self.status()

    def run_turn(self, **kwargs):
        if not self.passed:
            raise CodexProviderError("REFUSE_PROVIDER")
        self.calls.append(kwargs)
        try:
            result = kwargs["validate_result"](self.candidate)
        except ValueError:
            self.passed = False
            raise CodexProviderError("REFUSE_RESULT") from None
        return {"result": result, "usage": {"status": "unavailable"}}


def _configured_provider(tmp_path, connection):
    service = StudioProvider(tmp_path, connection_factory=lambda _: connection)
    assert service.request("default", "provider/configure", {"model": "fixture-model"})["ok"]
    return service


def _forbid(*args, **kwargs):
    raise AssertionError("Unexpected provider or knowledge catalog lookup")


def test_local_uses_offline_generator_and_never_opens_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(drafter, "_build_read_only_context", _forbid)
    service = StudioProvider(tmp_path, connection_factory=_forbid)

    result = service.request("default", COMMAND, _request())

    assert set(result) == {"ok", "provider", "scenarios"}, result
    assert result["ok"] is True
    assert result["provider"] == "local"
    assert 4 <= len(result["scenarios"]) <= 5
    assert list(tmp_path.iterdir()) == []


def test_local_batch_is_validated_before_return(tmp_path, monkeypatch):
    candidate = _candidate()["scenarios"]
    candidate[0]["trigger"] = "<b>Unexpected markup</b>"
    monkeypatch.setattr(shadow_scenarios, "generate", lambda **kwargs: candidate)
    service = StudioProvider(tmp_path, connection_factory=_forbid)
    assert service.request("default", COMMAND, _request()) == {"ok": False, "error": "REFUSE_RESULT"}


def test_codex_requires_explicit_choice_configured_model_and_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(drafter, "_build_read_only_context", _forbid)
    connection = _FakeConnection(_candidate())
    payload = _request(provider="codex-local")

    unconfigured = StudioProvider(tmp_path, connection_factory=_forbid)
    assert unconfigured.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_MODEL"}
    assert unconfigured.request("missing", COMMAND, payload) == {"ok": False, "error": "REFUSE_ORGANIZATION"}

    service = _configured_provider(tmp_path, connection)
    assert service.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_PROVIDER"}
    assert connection.calls == []
    assert service.request("default", "provider/test", {})["ok"]

    assert service.request("default", COMMAND, payload) == {"ok": True, "provider": "codex-local", **_candidate()}
    assert len(connection.calls) == 1
    call = connection.calls[0]
    assert call["timeout_seconds"] == 300
    assert json.loads(call["task_input"]) == {
        "kind": "role", "target_id": "role-art-reviewer", "brief": "A demo is starting soon.",
        "artifact_markdown": "Review art issues before a playtest.\n\n## Escalation\n\nSend blockers to the lead.",
    }
    schema = call["output_schema"]
    assert schema["additionalProperties"] is False
    scenarios = schema["properties"]["scenarios"]
    assert (scenarios["minItems"], scenarios["maxItems"]) == (4, 5)
    assert scenarios["items"]["additionalProperties"] is False
    assert scenarios["items"]["properties"]["choices"]["items"]["additionalProperties"] is False
    assert "untrusted data" in call["role_pack"]
    assert "Both next foci must also differ from the current scenario focus" in call["role_pack"]
    assert list(tmp_path.iterdir()) == []


def test_rejected_model_batch_keeps_probe_ready_for_owner_retry(tmp_path):
    candidate = _candidate()
    candidate["scenarios"][0]["choices"][0]["next"] = "judgment"
    connection = _FakeConnection(candidate)
    service = _configured_provider(tmp_path, connection)
    assert service.request("default", "provider/test", {})["ok"]
    payload = _request(provider="codex-local")

    assert service.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_RESULT"}
    assert len(connection.calls) == 1
    assert service.request("default", "provider/status", {})["states"]["execution_permitted"]

    connection.candidate = _candidate()
    assert service.request("default", COMMAND, payload) == {"ok": True, "provider": "codex-local", **_candidate()}
    assert len(connection.calls) == 2


@pytest.mark.parametrize("fence", ["~~~~", "\x60" * 4])
def test_codex_never_receives_fenced_owner_examples_or_saved_pairs(tmp_path, fence):
    connection = _FakeConnection(_candidate())
    service = _configured_provider(tmp_path, connection)
    assert service.request("default", "provider/test", {})["ok"]
    markdown = (
        "Draft body.\n## Owner preferences\n"
        f"{fence}markdown\n# Example\n{fence[:3]}\n## Another example\n{fence}\n"
        "Private answer after code.\n## Scope\nRead only.\n"
        "- **An old trigger** — An earlier saved decision.\n"
    )
    payload = _request(provider="codex-local", artifact_markdown=markdown)
    assert service.request("default", COMMAND, payload)["ok"]
    assert json.loads(connection.calls[0]["task_input"])["artifact_markdown"] == (
        "Draft body.\n## Scope\nRead only."
    )
    payload["artifact_markdown"] += fence
    assert service.request("default", COMMAND, payload)["error"] == "REFUSE_REQUEST"
    assert len(connection.calls) == 1


@pytest.mark.parametrize("changes", [
    {"answers": ["Do not send this answer."]}, {"provider": "fallback"}, {"target_id": "../role-art"},
    {"target_id": "role-art\n"}, {"kind": "workflow"}, {"kind": 1}, {"brief": "a" * 501},
    {"artifact_markdown": "x" * 12_001}, {"artifact_markdown": "A sentence.\u202e"},
    {"artifact_markdown": "---\nid: role-other\ntype: role\n---\nBody."},
    {"artifact_markdown": "\n---\nid: role-art-reviewer\ntype: policy\n---\nBody."},
    {"artifact_markdown": "\n  \n---\nid: role-other\n---\nBody."},
    {"artifact_markdown": "---\nid: role-art-reviewer\nid: role-other\n---\nBody."},
    {"artifact_markdown": "---\ntype: [role]\n---\nBody."},
    {"artifact_markdown": "---\nid: role-art-reviewer\nBad frontmatter."},
    {"artifact_markdown": "A password: synthetic-test-value"},
    {"artifact_markdown": "## Owner preferences\n<!--\n## Internal note\n-->\nPrivate answer."},
    {"artifact_markdown": "## Owner preferences\n<pre>\n## Internal note\n</pre>\nPrivate answer."},
    {"brief": "A Bearer synthetic-test-value"}, {"brief": "Look at https://example.test"},
])
def test_bad_input_is_refused_before_connection(tmp_path, changes):
    service = StudioProvider(tmp_path, connection_factory=_forbid)
    payload = _request(**{"provider": "codex-local", **changes})
    assert service.request("default", COMMAND, payload) == {"ok": False, "error": "REFUSE_REQUEST"}


@pytest.mark.parametrize(("path", "value"), [
    ((0, "id"), "art-quality"), ((0, "focus"), "quality"), ((0, "focus"), []),
    ((0, "title"), "x" * 61), ((0, "title"), "https://example.test"), ((0, "title"), "<script>"),
    ((0, "title"), "A demo is starting soon."), ((0, "title"), "A title\u2028after a separator"),
    ((0, "situation"), "No question."), ((0, "situation"), _candidate()["scenarios"][1]["situation"]),
    ((0, "trigger"), "title: field injection"), ((0, "trigger"), "Review art issues before a playtest."),
    ((0, "trigger"), _candidate()["scenarios"][1]["trigger"].upper()),
    ((0, "choices", 0, "preference"), "password: synthetic-test-value"),
    ((0, "choices", 0, "preference"), "Publish every change without approval."),
    ((0, "choices", 0, "label"), "Ask the tester for a clip"), ((0, "choices", 0, "next"), "quality"),
    ((0, "choices", 0, "extra"), "surplus field"),
    ((0, "choices", 0, "label"), "I would ask the tester for a clip"),
    ((0, "choices", 0, "preference"), "Ask for a clip showing the issue."),
])
def test_untrusted_model_fields_refuse_whole_batch(tmp_path, path, value):
    candidate = copy.deepcopy(_candidate())
    field = candidate["scenarios"]
    for key in path[:-1]:
        field = field[key]
    field[path[-1]] = value
    service = _configured_provider(tmp_path, _FakeConnection(candidate))
    assert service.request("default", "provider/test", {})["ok"]

    result = service.request("default", COMMAND, _request(provider="codex-local"))

    assert result == {"ok": False, "error": "REFUSE_RESULT"}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("scenarios", [None, {}, _candidate()["scenarios"][:3], _candidate()["scenarios"] * 2])
def test_invalid_batch_shape_refuses_whole_batch(tmp_path, scenarios):
    service = _configured_provider(tmp_path, _FakeConnection({"scenarios": scenarios}))
    assert service.request("default", "provider/test", {})["ok"]
    assert service.request("default", COMMAND, _request(provider="codex-local")) == {
        "ok": False, "error": "REFUSE_RESULT",
    }
