import json
import subprocess

import pytest

from pipeline.usage import collect, counters, turns
from pipeline.session_hook import admit_session, record_session, handoff_session


def event(kind, **kw):
    return json.dumps(dict(timestamp="2026-01-01", type="event_msg", payload=dict(type=kind, **kw)))


def count(i):
    return event("token_count", info=dict(total_token_usage=dict(input_tokens=i,
        cached_input_tokens=i//2, output_tokens=i//2, reasoning_output_tokens=i//4)))


def test_deltas_and_pending():
    rows = list(turns([event("task_started",turn_id="a"), count(12), count(12),
                       event("task_complete",turn_id="a"), event("task_started",turn_id="b"),
                       count(20), event("task_complete",turn_id="b"), event("task_started",turn_id="c")]))
    assert rows[0]["calls"] == 1 and rows[0]["usage"]["total"] == 18
    assert rows[1]["usage"] == dict(input=8, cached=4, uncached=4, output=4, reasoning=2, other_output=2,total=12)
    assert rows[2]["status"]=="pending" and rows[2]["usage"] is None
    assert counters({}) is None


def test_binary_codex_envelopes_preserve_usage(monkeypatch):
    from pipeline import usage

    ignored = b'{"timestamp":"2026-01-01","type":"response_item","payload":{"type":"token_count"}}'
    lines = [event("task_started", turn_id="a").encode(), ignored, count(12).encode(),
             event("task_complete", turn_id="a").encode()]
    loads = json.loads

    def track_loads(line):
        assert line != ignored
        return loads(line)

    monkeypatch.setattr(usage.json, "loads", track_loads)
    row, = turns(lines)
    assert row["usage"]["total"] == 18
    assert row["status"] == "final"


def test_missing_usage_is_nonfatal_for_record_and_handoff(tmp_path,monkeypatch):
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    admit_session("missing", "plan", data_dir=tmp_path)
    row = record_session("missing",["read_file"], outcome="passed",data_dir=tmp_path)
    assert row["passed"] and row["score"] == 1.0
    assert "missing-usage" not in row["faults"]
    assert row["usage_status"] == "unavailable"
    assert "Token usage unavailable" in row["reason"]
    handoff = handoff_session("missing","next",data_dir=tmp_path)
    assert handoff.get("ok", True) is not False
    assert handoff.get("error") != "Token receipt required for handoff"


def test_missing_usage_still_fails_real_failures(tmp_path,monkeypatch):
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    admit_session("failed-outcome", "plan", data_dir=tmp_path)
    row = record_session("failed-outcome",["read_file"], outcome="failed",data_dir=tmp_path)
    assert not row["passed"] and row["score"] == 0.0
    assert "verification" in row["faults"]
    assert row["usage_status"] == "unavailable"


def test_metered_turn_records_available_usage(tmp_path,codex_test_home):
    run_id = "codex-economics-orchestration-20261227"
    admit_session("metered", "plan", data_dir=tmp_path/"data", workflow_run_id=run_id)
    row = record_session("metered",["read_file"], outcome="passed",data_dir=tmp_path/"data")
    assert row["meter"]["source"] == "codex"
    assert row["usage_status"] == "available"
    assert row["workflow_run_id"] == run_id
    assert row["passed"] and "Token usage unavailable" not in row["reason"]


def test_legacy_missing_usage_rows_are_rescored_on_export():
    from pipeline.dashboard_export import normalize_missing_usage_run
    clean = normalize_missing_usage_run(dict(passed=False, score=0.0, compliant=True, outcome="passed",
        faults=["missing-usage"], meter={"source": "unavailable", "id": None}))
    assert clean["passed"] and clean["score"] == 1.0 and clean["faults"] == []
    assert clean["usage_status"] == "unavailable"
    real = normalize_missing_usage_run(dict(passed=False, score=0.0, compliant=False, outcome="passed",
        faults=["missing-usage", "role-injection"], meter={"source": "unavailable", "id": None}))
    assert not real["passed"] and real["faults"] == ["role-injection"]
    failed = normalize_missing_usage_run(dict(passed=False, score=0.0, compliant=True, outcome="failed",
        faults=["missing-usage", "verification"], meter={"source": "unavailable", "id": None}))
    assert not failed["passed"] and failed["faults"] == ["verification"]


def test_collect_lists_unmeasured_worktree_sessions(tmp_path,monkeypatch):
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    root = tmp_path/"core"
    sessions = root/"data"/"experiments"/"sessions"/"role-sessions"
    sessions.mkdir(parents=True)
    (sessions/"grok-run.json").write_text(json.dumps(dict(session_id="grok-run", task="build",
        meter=dict(source="unavailable", id=None), updated_at="2026-12-27T00:00:00Z")), encoding="utf-8")
    report = collect(root)
    assert "grok-run" in report["missing"]
    row = next(r for r in report["rows"] if r["sessions"] == ["grok-run"])
    assert row["status"] == "unavailable" and row["usage"] is None and row["cost"] is None


def test_scope_finalization_and_shared_turn(codex_test_home,tmp_path):
    meta = json.dumps(dict(type="session_meta",payload=dict(cwd=str(tmp_path),id="thread")))
    codex_test_home.write_text(meta+"\n"+codex_test_home.read_text()+"\n")
    run_id = "codex-economics-orchestration-20261227"
    admit_session("one","plan",data_dir=tmp_path/"data", workflow_run_id=run_id)
    admit_session("two","plan",data_dir=tmp_path/"data")
    row, = collect(tmp_path)["rows"]
    assert row["status"]=="live" and sorted(row["sessions"])==["one","two"]
    assert row["tasks"] == ["plan", "plan"]
    assert row["workflow_run_ids"] == [run_id]
    assert row["roles"] == ["role-planner"]
    assert row["usage"]["total"] == 12
    with codex_test_home.open("a") as f:
        f.write(count(20)+"\n"+event("task_complete",turn_id="test-turn",last_agent_message="private"))
    report = collect(tmp_path)
    assert report["rows"][0]["usage"]["total"]==30
    assert report["rows"][0]["status"]=="final" and "private" not in json.dumps(report)
    assert not collect(tmp_path/"other")["rows"]


def test_collect_uses_session_turn_role_evidence_without_guessing(tmp_path, codex_test_home):
    root = tmp_path/"core"
    data = root/"data"
    sessions = data/"role-sessions"
    sessions.mkdir(parents=True)
    turns = ["turn-old", "turn-new", "turn-unknown"]
    (sessions/"legacy.json").write_text(json.dumps(dict(
        session_id="legacy", task="legacy task", workflow_run_id="codex-economics-orchestration-20261227",
        role_id="role-security-reviewer", usage_turns=turns,
        usage_turn_roles={"turn-new": ["role-coordinator"]},
        meter=dict(source="codex", id="turn-unknown"),
    )), encoding="utf-8")
    role_runs = [
        dict(id="run-legacy-1", agent_id="role-planner", meter=dict(source="codex", id="turn-old")),
        dict(id="run-legacy-2", agent_id="role-implementer", meter=dict(source="codex", id="turn-new")),
        # An identically named run for another session cannot label this session.
        dict(id="run-other-3", agent_id="role-reviewer", meter=dict(source="codex", id="turn-unknown")),
    ]
    (data/"role-runs.jsonl").write_text("\n".join(json.dumps(row) for row in role_runs)+"\n", encoding="utf-8")
    meta = json.dumps(dict(type="session_meta", payload=dict(cwd=str(root), id="role-attribution-thread")))
    events = [meta]
    for ident, total in zip(turns, (12, 20, 30)):
        events.extend([event("task_started", turn_id=ident), count(total), event("task_complete", turn_id=ident)])
    log = codex_test_home.parent/"rollout-test-role-attribution.jsonl"
    log.write_text("\n".join(events)+"\n", encoding="utf-8")

    rows = {row["id"]: row for row in collect(root)["rows"]}
    assert rows["turn-old"]["roles"] == ["role-planner"]
    assert rows["turn-new"]["roles"] == ["role-coordinator", "role-implementer"]
    assert rows["turn-unknown"]["roles"] == []
    assert all(row["sessions"] == ["legacy"] for row in rows.values())


@pytest.mark.parametrize("shared_workspace", [False, True])
def test_collect_scopes_linked_checkout_usage(tmp_path, codex_test_home, shared_workspace):
    workspace = tmp_path / "workspace"
    primary = workspace / ("core" if shared_workspace else "repo")
    primary.mkdir(parents=True)
    if shared_workspace:
        (workspace / ".opencode").mkdir()
    selected = workspace / "worktrees" / "dashboard-main"
    linked = tmp_path / "other-worktree-caf\u00e9"
    unrelated_checkout = workspace / "worktrees" / "unrelated-checkout"

    def git(*args):
        subprocess.run(["git", "-C", str(primary), *args], check=True, capture_output=True)

    git("init", "-q")
    git("-c", "user.name=Test User", "-c", "user.email=test@example.com",
        "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "init")
    git("worktree", "add", "-q", "--detach", str(selected))
    git("worktree", "add", "-q", "--detach", str(linked))
    git("init", "-q", str(unrelated_checkout))

    def write_log(name, cwd):
        path = codex_test_home.parent / f"rollout-test-{name}.jsonl"
        metadata = json.dumps(dict(type="session_meta", payload=dict(id=name, cwd=str(cwd))))
        path.write_text("\n".join([metadata, event("task_started", turn_id=name), count(12)]) + "\n",
                        encoding="utf-8")
        return path

    workspace_log = write_log("workspace", workspace)
    write_log("primary", primary)
    write_log("selected", selected)
    write_log("linked", linked)
    write_log("unrelated", tmp_path / "unrelated")
    write_log("unrelated-checkout", unrelated_checkout)

    expected = {"primary", "selected", "linked"}
    if shared_workspace:
        expected.add("workspace")
    initial = {row["id"]: row for row in collect(selected)["rows"]}
    assert initial.keys() == expected
    assert all(row["status"] == "live" and row["usage"]["total"] == 18 for row in initial.values())

    with workspace_log.open("a", encoding="utf-8") as f:
        f.write(count(20) + "\n" + event("task_complete", turn_id="workspace") + "\n")
    updated = {row["id"]: row for row in collect(selected)["rows"]}
    assert updated.keys() == expected
    if shared_workspace:
        assert updated["workspace"]["status"] == "final"
        assert updated["workspace"]["usage"]["total"] == 30
