import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from knowledge.schema import validate_frontmatter
from pipeline import session_hook as sh
from pipeline.injector import _parse_frontmatter
from pipeline.role_injection_export import _evaluate_all
from pipeline.watchdog import (
    MAX_EVENTS,
    acknowledge_reset,
    build_monitor_payload,
    merge_verdicts,
    payload_size,
    should_invoke_monitor,
    update_watchdog,
)

ROOT = Path(__file__).resolve().parents[3]
KDIR = ROOT / "knowledge"


def run(state, telemetry=None, **kwargs):
    return update_watchdog(state, telemetry or {}, **kwargs)


def call(tool="read", path="a.py", **extra):
    return {"tool": tool, "args": {"path": path}, **extra}


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    assert sh.admit_session("s", "plan work", knowledge_dir=KDIR, data_dir=tmp_path)["ok"]
    return tmp_path


def state_of(ddir):
    return json.loads((ddir / "role-sessions" / "s.json").read_text(encoding="utf-8"))


def record(ddir, **kwargs):
    return sh.record_session(
        "s", ["read plan"], data_dir=ddir, knowledge_dir=KDIR, no_git_check=True, **kwargs
    )


def inspect(ddir, **kwargs):
    return sh.watchdog_session("s", data_dir=ddir, knowledge_dir=KDIR, **kwargs)


@pytest.mark.parametrize(
    "tokens,expected",
    [
        (1, "ok"),
        (99999, "ok"),
        (100000, "warn"),
        (149999, "warn"),
        (150000, "reset_or_compact"),
        (200000, "reset_or_compact"),
    ],
)
def test_token_thresholds(tokens, expected):
    state = {}
    result = run(state, {"context_tokens": tokens})
    assert result["verdict"] == expected
    assert set(result) == {"verdict", "reason", "escalate_to_llm"}
    assert state["watchdog"]["reset_required"] is (expected == "reset_or_compact")


def test_custom_token_thresholds():
    cfg = {"role": "role-monitor", "cadence_turns": 6, "token_warn": 1000, "token_limit": 2000}
    assert run({}, {"tokens": 999}, config=cfg)["verdict"] == "ok"
    assert run({}, {"tokens": 1000}, config=cfg)["verdict"] == "warn"
    assert run({}, {"tokens": 2000}, config=cfg)["verdict"] == "reset_or_compact"


@pytest.mark.parametrize("key", ["forked", "inherited", "forked_history", "inherited_history"])
def test_forked_and_inherited_history(key):
    assert run({}, {key: True, "context_tokens": 1000})["verdict"] == "warn"
    assert run({}, {key: True})["verdict"] == "warn"
    assert run({}, {key: True, "context_tokens": 150000})["verdict"] == "reset_or_compact"


@pytest.mark.parametrize(
    "start,end,expected",
    [
        (10000, 59999, "ok"),
        (10000, 60000, "warn"),
        (90000, 150000, "reset_or_compact"),
        (60000, 10000, "ok"),
    ],
)
def test_single_turn_token_jump(start, end, expected):
    state = {}
    run(state, {"context_tokens": start})
    run(state, {})
    assert run(state, {"context_tokens": end})["verdict"] == expected


def test_repeated_tool_calls_across_turns():
    state = {}
    first = {"tool": "read", "args": {"a": 1, "b": 2}}
    same = {"tool": "read", "args": {"b": 2, "a": 1}}
    assert run(state, {"events": [first, same]})["verdict"] == "ok"
    run(state, {})  # A turn without tool telemetry does not break the sequence.
    assert run(state, {"events": [first]})["verdict"] == "warn"
    assert run(state, {"events": [same]})["verdict"] == "warn"
    assert run(state, {"events": [first]})["verdict"] == "reset_or_compact"


def test_different_calls_break_repetition():
    state = {}
    events = [call(), call(), call(path="b.py"), call(), call(), call(tool="grep"), call()]
    assert run(state, {"events": events})["verdict"] == "ok"


def test_circular_content_edits():
    state = {}
    events = [
        {"tool": "edit", "path": "a.py", "before_hash": "A", "content_hash": "B"},
    ]
    assert run(state, {"events": events})["verdict"] == "ok"
    result = run(state, {"events": [{"tool": "edit", "path": "a.py", "content_hash": "A"}]})
    assert result["verdict"] == "reset_or_compact"
    assert "oscillated" in result["reason"]


def test_edits_with_failing_checks():
    state = {}
    edits = [
        {"tool": "edit", "args": {"path": "a.py", "n": i}, "path": "a.py", "content_hash": str(i)}
        for i in range(3)
    ]
    assert run(state, {"events": edits[:2], "checks": [1]})["verdict"] == "ok"
    result = run(state, {"events": [edits[2], {"tool": "pytest", "exit_code": 1}]})
    assert result["verdict"] == "reset_or_compact"
    assert "failing checks" in result["reason"]


def test_repeated_edits_with_passing_checks_are_ok():
    state = {}
    for i in range(5):
        result = run(
            state,
            {
                "events": [
                    {"tool": "edit", "args": {"n": i}, "path": "a.py", "content_hash": str(i)},
                    {"tool": "pytest", "args": {"n": i}, "exit_code": 0},
                ]
            },
        )
        assert result["verdict"] == "ok"


@pytest.mark.parametrize(
    "calls,expected",
    [(39, "ok"), (40, "warn"), (74, "warn"), (75, "reset_or_compact")],
)
def test_api_fanout(calls, expected):
    assert run({}, {"api_calls": calls})["verdict"] == expected
    events = [call(path=f"{i}.py") for i in range(calls)]
    state = {}
    assert run(state, {"events": events})["verdict"] == expected
    assert len(state["watchdog"]["events"]) == min(calls, MAX_EVENTS)


def test_fanout_is_per_turn():
    state = {}
    for _ in range(3):
        assert run(state, {"api_calls": 10})["verdict"] == "ok"


@pytest.mark.parametrize("cadence", [5, 7, 10])
def test_cadence_gating(cadence):
    cfg = {"cadence_turns": cadence}
    state = {}
    invoked = []
    for turn in range(1, cadence * 2 + 1):
        run(state, {"context_tokens": 1000 + turn}, config=cfg)
        invoked.append(state["watchdog"]["invoke_role_monitor"])
        assert should_invoke_monitor(state, cfg) == (turn % cadence == 0)
    assert [i + 1 for i, value in enumerate(invoked) if value] == [cadence, cadence * 2]


def test_immediate_alerts_and_deduplication():
    state = {}
    first = run(state, {"context_tokens": 100000})
    assert first["escalate_to_llm"] is True
    assert state["watchdog"]["invoke_role_monitor"] is True
    second = run(state, {"context_tokens": 101000})
    assert second["verdict"] == "warn"
    assert second["escalate_to_llm"] is False
    assert state["watchdog"]["invoke_role_monitor"] is False

    hard = run(state, {"context_tokens": 150000})
    assert hard["verdict"] == "reset_or_compact"
    assert hard["escalate_to_llm"] is False
    assert state["watchdog"]["reset_required"] is True
    run(state, {"context_tokens": 151000})
    assert state["watchdog"]["invoke_role_monitor"] is False

    acknowledge_reset(state)
    assert run(state, {"context_tokens": 100000})["escalate_to_llm"] is True


def test_ring_buffer_and_redaction(session):
    secret = "sk-" + "a" * 24
    events = [
        {
            "tool": "edit",
            "args": {"path": f"dir/{i}.py", "command": "private raw argument", "api_key": secret},
            "path": f"dir/API_KEY=supersecretvalue123/{i}.py",
            "content": "private file content",
            "exit_code": 0,
            "transcript": "private full transcript",
        }
        for i in range(3)
    ]
    for _ in range(8):
        record(session, telemetry={"events": [dict(e, tool="read") for e in events]})
    wd = state_of(session)["watchdog"]
    assert len(wd["events"]) == 20
    allowed = {"tool", "args_hash", "paths", "exit_code", "context_tokens", "call_count"}
    for event in wd["events"]:
        assert set(event) == allowed
        assert len(event["args_hash"]) == 64

    record(session, telemetry={"events": events[:1]})
    stored = json.dumps(state_of(session)["watchdog"])
    payload = json.dumps(build_monitor_payload(state_of(session)))
    for text in (stored, payload):
        assert secret not in text
        assert "supersecretvalue123" not in text
        assert "private raw argument" not in text
        assert "private file content" not in text
        assert "private full transcript" not in text
        assert "[REDACTED]" in text


def test_payload_cap_with_unicode():
    state = {}
    events = [
        {
            "tool": "read" + str(i),
            "paths": ["界" * 240, "U0001f600" * 240],
            "exit_code": 0,
        }
        for i in range(20)
    ]
    run(state, {"events": events})
    state["watchdog"]["reason"] = "界" * 5000
    payload = build_monitor_payload(state)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert len(encoded) <= 4096
    assert payload_size(payload) == len(encoded)
    assert payload["truncated"] is True


@pytest.mark.parametrize(
    "base,proposed,expected",
    [
        ("ok", "ok", "ok"),
        ("ok", "warn", "warn"),
        ("ok", "reset_or_compact", "reset_or_compact"),
        ("warn", "ok", "warn"),
        ("warn", "warn", "warn"),
        ("warn", "reset_or_compact", "reset_or_compact"),
        ("reset_or_compact", "ok", "reset_or_compact"),
        ("reset_or_compact", "warn", "reset_or_compact"),
        ("warn", "invalid", "warn"),
    ],
)
def test_llm_cannot_downgrade(base, proposed, expected):
    deterministic = {"verdict": base, "reason": "deterministic", "escalate_to_llm": False}
    assert merge_verdicts(deterministic, {"verdict": proposed, "reason": "model"})["verdict"] == expected


def test_legacy_session_without_telemetry(session):
    assert "watchdog" not in state_of(session)
    initial = inspect(session)
    assert initial["verdict"] == "ok"
    assert initial["compact_payload"]["context_tokens"] == "unknown"

    row = record(session)
    assert "missing-usage" not in row["faults"]
    assert row["usage_status"] == "unavailable"
    wd = state_of(session)["watchdog"]
    assert wd["context_tokens"] == "unknown"
    assert wd["events"][-1]["context_tokens"] == "unknown"
    assert wd["verdict"] == "ok"
    record(session, tokens=0)
    assert state_of(session)["watchdog"]["context_tokens"] == "unknown"


def test_meter_fallback_and_explicit_precedence(tmp_path):
    sh.admit_session("s", "plan work", knowledge_dir=KDIR, data_dir=tmp_path)
    record(tmp_path)
    assert state_of(tmp_path)["watchdog"]["context_tokens"] == 10
    record(tmp_path, telemetry={"context_tokens": 2000})
    assert state_of(tmp_path)["watchdog"]["context_tokens"] == 2000
    record(tmp_path, tokens=3000, telemetry={"context_tokens": 2000})
    assert state_of(tmp_path)["watchdog"]["context_tokens"] == 3000


def test_reset_latch_blocks_admit_and_handoff_until_ack(tmp_path, capsys):
    common = ["--knowledge-dir", str(KDIR), "--data-dir", str(tmp_path)]
    sh.admit_session("s", "plan work", knowledge_dir=KDIR, data_dir=tmp_path)
    assert sh.main(common + ["record", "--session", "s", "--actions", '["read plan"]',
                             "--tokens", "150000", "--no-git-check"]) == 0
    capsys.readouterr()
    assert state_of(tmp_path)["watchdog"]["reset_required"] is True

    admitted = sh.admit_session("s", "continue", knowledge_dir=KDIR, data_dir=tmp_path)
    assert admitted["ok"] is False
    assert admitted["reset_required"] is True
    handed = sh.handoff_session("s", "next", knowledge_dir=KDIR, data_dir=tmp_path)
    assert handed["ok"] is False
    assert handed["reset_required"] is True

    # Lower usage does not implicitly clear a latched reset.
    record(tmp_path, tokens=1000)
    assert state_of(tmp_path)["watchdog"]["reset_required"] is True

    assert sh.main(common + ["watchdog", "--session", "s", "--ack-reset"]) == 0
    ack = json.loads(capsys.readouterr().out)
    assert {"verdict", "reason", "invoke_role_monitor", "compact_payload"} <= set(ack)
    assert ack["verdict"] == "ok"
    assert state_of(tmp_path)["watchdog"]["reset_required"] is False
    assert sh.admit_session("s", "continue", knowledge_dir=KDIR, data_dir=tmp_path)["ok"] is True
    assert sh.handoff_session("s", "next", knowledge_dir=KDIR, data_dir=tmp_path)["ok"] is True


def test_watchdog_cli_telemetry_does_not_switch_roles(session, capsys):
    common = ["--knowledge-dir", str(KDIR), "--data-dir", str(session)]
    before = state_of(session)["role_id"]
    assert sh.main(common + ["watchdog", "--session", "s", "--telemetry-json",
                             json.dumps({"context_tokens": 100000})]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"] == "warn"
    assert out["invoke_role_monitor"] is True
    assert state_of(session)["role_id"] == before
    assert inspect(session)["invoke_role_monitor"] is False

    assert sh.main(common + ["watchdog", "--session", "s", "--telemetry-json", "not-json"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_preserves_watchdog_across_switch_and_readmission(session):
    record(session, tokens=100000, telemetry={"events": [call()]})
    before = copy.deepcopy(state_of(session)["watchdog"])
    assert sh.switch_session("s", "role-implementer", knowledge_dir=KDIR, data_dir=session)["ok"]
    assert state_of(session)["watchdog"] == before
    assert sh.admit_session("s", "implement", knowledge_dir=KDIR, data_dir=session)["ok"]
    assert state_of(session)["watchdog"] == before

    record(session, tokens=150000)
    latched = copy.deepcopy(state_of(session)["watchdog"])
    assert sh.switch_session("s", "role-monitor", knowledge_dir=KDIR, data_dir=session)["ok"]
    assert state_of(session)["watchdog"] == latched


def test_invalid_telemetry_does_not_change_state():
    state = {}
    run(state, {"context_tokens": 100})
    before = copy.deepcopy(state)
    with pytest.raises(ValueError):
        run(state, {"events": [call(), "invalid"]})
    assert state == before
    with pytest.raises(ValueError):
        run(state, {"context_tokens": -1})
    assert state == before


def test_normal_bounded_work_has_no_false_positives(session):
    for turn in range(12):
        record(
            session,
            tokens=5000 + turn * 1000,
            telemetry={
                "api_calls": 3,
                "events": [
                    call("read", f"src/{turn}.py", exit_code=0),
                    {
                        "tool": "edit",
                        "args": {"path": f"src/{turn}.py"},
                        "path": f"src/{turn}.py",
                        "before_hash": f"before-{turn}",
                        "content_hash": f"after-{turn}",
                        "exit_code": 0,
                    },
                    {"tool": "pytest", "args": {"turn": turn}, "exit_code": 0},
                ],
            },
        )
        result = inspect(session)
        assert result["verdict"] == "ok"
        assert result["invoke_role_monitor"] is ((turn + 1) % 5 == 0)
    assert state_of(session)["watchdog"]["reset_required"] is False


def _base_doc():
    return {
        "id": "example",
        "type": "workflow",
        "source": "internal",
        "owner": "system",
        "confidence": 0.9,
        "effective_from": "2026-01-01",
    }


def test_schema_and_workflow_configuration():
    legacy = validate_frontmatter(_base_doc())
    assert legacy.watchdog is None
    assert legacy.model_hints == {}

    cfg = sh.load_workflow_config(KDIR, "feature-delivery")
    assert cfg["steps"] == [
        "role-planner", "role-coordinator", "role-implementer",
        "role-tester", "role-reviewer", "role-security-reviewer",
    ]
    assert cfg["watchdog"] == {
        "role": "role-monitor",
        "cadence_turns": 5,
        "token_warn": 100000,
        "token_limit": 150000,
    }
    role = validate_frontmatter(
        _parse_frontmatter((KDIR / "roles" / "role-monitor.md").read_text(encoding="utf-8"))
    )
    assert role.model_hints == {"xai": "xai/grok-4.3#low", "openai": "openai/gpt-6-luna#low",
                                "anthropic": "anthropic/claude-haiku-5-5"}
    assert role.forbidden == ["edit-code"]
    validate_frontmatter(
        _parse_frontmatter((KDIR / "workflows" / "feature-delivery.md").read_text(encoding="utf-8"))
    )


@pytest.mark.parametrize(
    "change",
    [
        {"role": ""},
        {"role": 3},
        {"cadence_turns": 0},
        {"cadence_turns": -1},
        {"cadence_turns": 11},
        {"cadence_turns": "5"},
        {"cadence_turns": True},
        {"token_warn": 0},
        {"token_warn": -1},
        {"token_warn": 1.5},
        {"token_limit": -1},
        {"token_limit": 99999},
        {"unexpected": 1},
    ],
)
def test_schema_rejects_invalid_watchdog(change):
    cfg = {"role": "role-monitor", "cadence_turns": 5, "token_warn": 100000, "token_limit": 150000}
    cfg.update(change)
    with pytest.raises(ValidationError):
        validate_frontmatter({**_base_doc(), "watchdog": cfg})


def test_schema_rejects_invalid_model_hints():
    with pytest.raises(ValidationError):
        validate_frontmatter({**_base_doc(), "model_hints": {"xai": 3}})


def test_monitor_sidecar_evals_detect_failures(tmp_path):
    results = [
        item for item in _evaluate_all(KDIR)
        if item["agent_id"] == "role-monitor"
    ]
    assert results and all(item["passed"] for item in results)
    assert any(item["trace_id"] == "injector-role-monitor-token-reset" for item in results)

    (tmp_path / "role-monitor.yaml").write_text(
        "cases:\n"
        "  - id: mismatch\n"
        "    watchdog:\n"
        "      telemetry: {context_tokens: 150000}\n"
        "      expect_verdict: ok\n",
        encoding="utf-8",
    )
    failed = [
        item for item in _evaluate_all(KDIR, evals_dir=tmp_path)
        if item["trace_id"] == "injector-role-monitor-mismatch"
    ]
    assert len(failed) == 1
    assert failed[0]["passed"] is False

def test_pending_monitor_invocation_survives_until_polled(session):
    record(session, tokens=100000)
    record(session, tokens=110000)
    first = inspect(session)
    assert first["verdict"] == "warn"
    assert first["invoke_role_monitor"] is True
    assert inspect(session)["invoke_role_monitor"] is False


@pytest.mark.parametrize(
    "telemetry",
    [
        {"context_tokens": 100000},
        {"context_tokens": 1000, "forked": True},
    ],
)
def test_cadence_checkins_during_ongoing_warning(session, telemetry):
    for turn in range(1, 11):
        record(session, telemetry=telemetry)
        result = inspect(session)
        assert result["verdict"] == "warn"
        assert result["invoke_role_monitor"] is (turn in {1, 5, 10})


@pytest.mark.parametrize(
    "calls,expected",
    [(40, "warn"), (75, "reset_or_compact")],
)
def test_explicit_zero_api_calls_does_not_mask_event_fanout(calls, expected):
    result = run({}, {"api_calls": 0, "events": [call(path=f"{i}.py") for i in range(calls)]})
    assert result["verdict"] == expected
    assert run({}, {"api_calls": 0, "events": [call(call_count=calls)]})["verdict"] == expected
