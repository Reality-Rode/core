import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline import session_hook as hook, watchdog, watchdog_profiles as profiles
from pipeline.org_context import resolve_org
from test_studio_docs import routed_studio
from test_team_admission import harness


ROOT = Path(__file__).resolve().parents[3]
SCOPE = {"workflow_id": "feature-delivery", "role_id": "role-planner"}
LIMITS = {"token_warn": 180_000, "token_limit": 240_000, "cadence_turns": 8}


@pytest.fixture
def org(tmp_path, monkeypatch):
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    from dataclasses import replace
    return replace(resolve_org(ROOT), data_dir=tmp_path)


def test_profile_isolation_latched_stop_and_recovery(org, tmp_path):
    options = dict(knowledge_dir=org.knowledge_dir, data_dir=tmp_path)
    assert hook.admit_session("job", "plan an asset", **options)["ok"]
    row = hook.record_session("job", ["read"], tokens=205_000, no_git_check=True, **options)
    assert row["watchdog"]["verdict"] == "reset_or_compact"
    assert "ack-reset" in row["watchdog"]["action"]
    view = profiles.panel(org, {**SCOPE, **LIMITS})
    assert view["sessions"][0]["token_limit"] == 150000
    assert view["sessions"][0]["context_tokens"] == 205_000
    assert not hook.admit_session("job", "resume", **options)["ok"]
    assert all(p["overridden"] == (p["role_id"] == "role-planner") for p in view["profiles"])
    assert profiles.effective_config(tmp_path / "other", "feature-delivery", "role-planner", None)["token_limit"] == 150000
    assert profiles.effective_config(tmp_path, "other", "role-planner", None)["token_limit"] == 150000
    note = {"revision": "06", "remaining": "shoulder", "next_action": "check sleeve"}
    hook.watchdog_session("job", telemetry={"checkpoint": note, "context_tokens": 250}, **options)
    assert profiles.panel(org)["sessions"][0]["context_tokens"] == 205_000
    ack = hook.watchdog_session("job", ack_reset=True, **options)
    assert ack["checkpoint"]["remaining"] == "shoulder"
    assert ack["compact_payload"]["thresholds"] == LIMITS
    assert "shoulder" not in json.dumps(ack["compact_payload"])
    view = profiles.panel(org)
    assert view["sessions"][0]["acknowledged"] and view["sessions"][0]["verdict"] == "ok"
    assert "shoulder" not in json.dumps(view)
    resumed = hook.admit_session("job", "resume", **options)
    assert resumed["watchdog_checkpoint"]["revision"] == "06"
    assert resumed["role_id"] == "role-planner"
    status = profiles.panel(org)["sessions"][0]
    assert not status["acknowledged"] and "Re-admit" not in status["action"]
    warning = hook.watchdog_session("job", telemetry={"context_tokens": 205_000}, **options)
    assert warning["verdict"] == "warn"
    assert profiles.panel(org)["sessions"][0]["token_limit"] == 240000
    profiles.panel(org, {**SCOPE, "reset": True})
    assert hook.watchdog_session("job", telemetry={"context_tokens": 205_000}, **options)["verdict"] == "reset_or_compact"


@pytest.mark.parametrize("invalid", [
    {"role_id": "../outside"}, {"role_id": "missing"}, {"workflow_id": "feature-delivery-v2"},
    {"token_warn": True}, {"token_limit": 0}, {"token_warn": 240000}, {"token_limit": 1000001},
    {"cadence_turns": 3}, {"reset": 1}, {"ack_reset": True},
])
def test_invalid_edits_rejected(org, invalid):
    with pytest.raises(ValueError):
        profiles.panel(org, {**SCOPE, **LIMITS, **invalid})
    assert not (org.data_dir / "watchdog-profiles").exists()


def test_legacy_status_is_redacted_and_read_only(org):
    path = org.data_dir / "role-sessions"
    path.mkdir()
    state = {**SCOPE, "session_id": "job", "task": "private", "assigned_paths": ["private"],
             "watchdog": {"reset_required": True, "reset_reason": "repeat", "events": ["private"],
                          "context_tokens": "unknown", "pending_invoke": True}}
    original = json.dumps(state)
    (path / "job.json").write_text(original)
    (path / "other.json").write_text(json.dumps({**state, "org_id": "other"}))
    (path / "unfinished.json").write_text("{")
    rows = profiles.panel(org)["sessions"]
    assert len(rows) == 1 and rows[0]["verdict"] == "reset_or_compact"
    assert rows[0]["context_tokens"] is None and "private" not in json.dumps(rows)
    assert (path / "job.json").read_text() == original


@pytest.mark.parametrize("tool", ["bake", "render", "export", "validate"])
def test_progress_never_suppresses_stall_or_safety_limits(tool):
    def poll(done, **fields):
        return {"tool": tool, "args": {"job": "private"}, "progress": {"done": done, "total": 25}, **fields}
    events = [poll(i) for i in range(12)]
    state = {}
    assert watchdog.update_watchdog(state, {"events": events})["verdict"] == "ok"
    assert "private" not in json.dumps(state)
    assert watchdog.update_watchdog(state, {"events": [poll(11), poll(10)]})["verdict"] == "warn"
    assert watchdog.update_watchdog(state, {"events": [poll(11), poll(11)]})["verdict"] == "reset_or_compact"
    for data in ({"events": events, "api_calls": 75}, {"events": events, "tokens": 150000},
                 {"events": [poll(i, exit_code=1) for i in range(6)]},
                 {"events": [poll(i, passed=False) for i in range(6)]}):
        assert watchdog.update_watchdog({}, data)["verdict"] == "reset_or_compact"


def test_multi_request_usage_without_context_is_unknown(codex_test_home):
    log = codex_test_home
    last = json.loads(log.read_text().splitlines()[-1])
    info = last["payload"]["info"]
    info["total_token_usage"]["input_tokens"] = 555000
    with log.open("a") as fh:
        fh.write("\n" + json.dumps(last))
    state = {"meter": {"source": "codex", "id": "test-turn"}}
    assert watchdog.meter_telemetry(state)["context_tokens"] == "unknown"
    info["last_token_usage"] = {"input_tokens": 45000}
    with log.open("a") as fh:
        fh.write("\n" + json.dumps(last))
    assert watchdog.meter_telemetry(state)["context_tokens"] == 45000
    last["payload"]["info"] = None
    with log.open("a") as fh:
        fh.write("\n" + json.dumps(last))
    assert watchdog.meter_telemetry(state)["context_tokens"] == 45000


PARENT = "00000000-0000-0000-0000-0000000000aa"
# As written by Codex 0.180.0 for spawn_agent, with IDs replaced.
SPAWNED = {"parent_thread_id": PARENT, "thread_source": "subagent",
           "source": {"subagent": {"thread_spawn": {"parent_thread_id": PARENT, "depth": 1}}}}


@pytest.mark.parametrize("first,forked", [
    ({"source": "exec"}, None),
    (SPAWNED, None),
    ({"source": "cli", "forked_from_id": PARENT}, True),
    ({**SPAWNED, "forked_from_id": PARENT}, True),
    ({**SPAWNED, "forked_from_id": 7}, "unknown"),
    ({**SPAWNED, "id": None}, "unknown"),
    ("not json", "unknown"),
    (None, "unknown"),
], ids=["main", "clean-sub-agent", "fork", "forked-sub-agent", "bad-origin", "no-id", "damaged", "no-metadata"])
def test_only_recorded_codex_forks_warn_about_inherited_history(codex_test_home, first, forked):
    if isinstance(first, dict):
        first = json.dumps({"type": "session_meta", "payload": {"id": "child", **first}})
    if first is not None:
        codex_test_home.write_text(first + "\n" + codex_test_home.read_text())
    found = watchdog.meter_telemetry({"meter": {"source": "codex", "id": "test-turn"}})
    assert found == {"context_tokens": 10, **({"forked": forked} if forked else {})}
    edit = {"tool": "edit", "path": "a.py", "content_hash": "a" * 64}
    result = watchdog.update_watchdog({}, {**found, "events": [edit]})
    assert result["verdict"] == ("warn" if forked is True else "ok")
    assert result["reason"] == {
        None: "within limits", True: "session contains forked or inherited history",
        "unknown": "within limits; inherited history unknown"}[forked]


@pytest.mark.parametrize("source, ident", [("claude-code", "a"), ("claude-code", ""), ("grok-build", "a"), ("unavailable", "a")])
def test_a_hook_can_report_inherited_history(tmp_path, source, ident):
    state = {"meter": {"source": source, "id": ident}, "claude_usage": {"session": "a", "agent": None, "since": 0}}
    assert "forked" not in watchdog.meter_telemetry(state, tmp_path)
    state["claude_usage"]["inherited"] = True
    found = watchdog.meter_telemetry(state, tmp_path)
    assert watchdog.update_watchdog({}, found)["reason"].startswith("session contains forked or inherited history")


def test_snapshot_motion_is_retryable_not_role_fault(org, monkeypatch):
    options = dict(knowledge_dir=org.knowledge_dir, data_dir=org.data_dir)
    assert hook.admit_session("job", "plan an asset", **options)["ok"]
    monkeypatch.setattr(hook, "_studio_project", lambda *args: org.data_dir)
    result = {"active": True, "changed": [], "reasons": [], "violations": []}
    monkeypatch.setattr(hook.git_enforcement, "check_turn_with_snapshot",
                        lambda *args, **kwargs: (result, {"head_sha": "a", "dirty": {}}))
    monkeypatch.setattr(hook.git_enforcement, "snapshot", lambda *args, **kwargs: {"head_sha": "a", "dirty": {"a": "b"}})
    row = hook.record_session("job", ["read"], outcome="passed", **options)
    assert not row["passed"] and row["faults"] == ["git-verification"]
    assert row["git_check"]["diagnostic"] == "snapshot-changed"
    assert "retry record" in row["reason"] and "All checks passed" not in row["reason"]


def test_ticket_recovery_rechecks_ownership(tmp_path, monkeypatch):
    team = SimpleNamespace(route=SimpleNamespace(role_ids=["role-artist"]), excluded_ids=set())
    monkeypatch.setattr(hook, "_studio_manifest", lambda _: True)
    monkeypatch.setattr(hook, "_org_active_roles", lambda _: {"role-artist"})
    path = tmp_path / "workflows" / "game-delivery.md"
    path.parent.mkdir()
    path.write_text("---\nticket_roles:\n  role-artist:\n    - Art/Hero/\n---\n")
    state = {"workflow_id": "game-delivery", "role_id": "role-artist", "studio_mode": "ticket",
             "assigned_paths": ["Art/Hero/"]}
    assert hook._existing_ticket_allowed(tmp_path, state, team)
    for claim in ("Art/", "Art/Heroes/", "Other/"):
        assert not hook._existing_ticket_allowed(tmp_path, {**state, "assigned_paths": [claim]}, team)
    team.excluded_ids.add("role-artist")
    assert not hook._existing_ticket_allowed(tmp_path, state, team)

def test_corrupt_profile_can_be_reset_without_hiding_interventions(org):
    profiles.panel(org, {**SCOPE, **LIMITS})
    options = dict(knowledge_dir=org.knowledge_dir, data_dir=org.data_dir)
    assert hook.admit_session("job", "plan the asset", **options)["ok"]
    hook.watchdog_session("job", telemetry={"events": [{"tool": "render", "context_tokens": 270000}]}, **options)
    next((org.data_dir / "watchdog-profiles").glob("*.json")).write_text("{")
    view = profiles.panel(org)
    assert view["sessions"][0]["context_tokens"] == 270000
    assert view["sessions"][0]["verdict"] == "reset_or_compact"
    assert [p["role_id"] for p in view["profiles"] if p["invalid"]] == ["role-planner"]
    with pytest.raises(ValueError, match="Watchdog settings"):
        hook.watchdog_session("job", telemetry={"context_tokens": 100}, **options)
    fixed = profiles.panel(org, {**SCOPE, "reset": True})
    assert not any(p["invalid"] or p["overridden"] for p in fixed["profiles"])
    assert fixed["sessions"][0]["verdict"] == "reset_or_compact"


def test_confirming_snapshot_keeps_timeout_diagnostic(monkeypatch, tmp_path):
    initial = {"active": True, "changed": [], "reasons": [], "violations": []}
    monkeypatch.setattr(hook.git_enforcement, "check_turn_with_snapshot",
                        lambda *args, **kwargs: (initial, {"head_sha": "a"}))
    monkeypatch.setattr(hook.git_enforcement, "snapshot_with_diagnostic",
                        lambda *args, **kwargs: (None, {"diagnostic": "git-timeout", "reasons": ["Timed out"]}))
    check, current = hook._check_session_git({}, tmp_path, studio=True)
    assert current is None and not check["active"]
    assert check["diagnostic"] == "git-timeout" and check["reasons"] == ["Timed out"]


def test_artist_ticket_recovers_with_files_after_a_policy_change(routed_studio, harness):
    cli, project, _ = routed_studio
    root, _ = harness
    org = resolve_org(root, "example")
    (project / "unrelated.bin").write_bytes(b"old")
    task = "Assign role-ui-effects-artist to model an asset"
    args = ["--session", "artist"]
    admission = cli("admit", *args, "--task", task, "--auto-role", "--assigned-paths", "Art/")
    assert admission["studio_mode"] == "ticket"
    session = org.data_dir / "role-sessions" / "artist.json"
    original = json.loads(session.read_bytes())
    (project / "Art").mkdir()
    for n in range(81):
        (project / "Art" / f"asset{n}.glb").write_bytes(bytes([n, 0, 255]))
    milestone = {"checkpoint": {"revision": "06", "remaining": "sleeve fold"}, "context_tokens": 205_000}
    stopped = cli("watchdog", *args, "--telemetry-json", json.dumps(milestone))
    assert stopped["verdict"] == "reset_or_compact"
    assert cli("rework", *args, "--reason", "resume", ok=False)["reset_required"]
    policy = next(org.knowledge_dir.rglob("policy-studio-authorization.md"))
    policy.write_text(policy.read_text(encoding="utf-8") + "\nUpdated requirement.\n", encoding="utf-8")
    stale = cli("record", *args, "--actions", "edit_file", "--outcome", "passed", ok=False)
    assert "ack-reset" in stale["error"]
    assert cli("watchdog", *args, "--ack-reset")["checkpoint"]["remaining"] == "sleeve fold"
    refreshed = cli("admit", *args, "--task", "Resume the same ticket", "--auto-role")
    assert refreshed["watchdog_checkpoint"]["revision"] == "06"
    assert "Updated requirement." not in refreshed["pack_text"]
    current = json.loads(session.read_bytes())
    for field in ("task", "role_id", "studio_mode", "assigned_paths", "admitted_at", "git_baseline"):
        assert current[field] == original[field]
    assert not profiles.panel(org)["sessions"][0]["acknowledged"]
    row = cli("record", *args, "--actions", "edit_file", "--outcome", "passed", "--tokens", "25000")
    assert row["passed"] and len(row["git_check"]["changed"]) == 81
    assert "retry record" in cli("rework", *args, "--reason", "resume", ok=False)["error"]


def test_pending_readmission_blocks_completion_and_repeat_ack(routed_studio):
    cli, _, _ = routed_studio
    args = ["--session", "example"]
    cli("admit", *args, "--task", "Prepare a brief")
    cli("watchdog", *args, "--telemetry-json", '{"context_tokens":160000}')
    assert cli("record", *args, "--actions", "read_file", ok=False)["reset_required"]
    cli("watchdog", *args, "--ack-reset")
    for command, flags in [
        ("record", ["--actions", "read_file", "--outcome", "passed"]),
        ("handoff", ["--text", "Continue"]),
        ("watchdog", ["--ack-reset"]),
        ("watchdog", ["--telemetry-json", "{}"]),
    ]:
        assert cli(command, *args, *flags, ok=False)["readmission_required"]
    cli("admit", *args, "--task", "Resume")
    assert cli("record", *args, "--actions", "read_file", "--outcome", "passed")["passed"]
