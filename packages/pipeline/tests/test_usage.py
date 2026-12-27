import json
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
    admit_session("metered", "plan", data_dir=tmp_path/"data")
    row = record_session("metered",["read_file"], outcome="passed",data_dir=tmp_path/"data")
    assert row["meter"]["source"] == "codex"
    assert row["usage_status"] == "available"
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
    for name in ["one","two"]:
        admit_session(name,"plan",data_dir=tmp_path/"data")
    row, = collect(tmp_path)["rows"]
    assert row["status"]=="live" and sorted(row["sessions"])==["one","two"]
    assert row["tasks"] == ["plan", "plan"]
    with codex_test_home.open("a") as f:
        f.write(count(20)+"\n"+event("task_complete",turn_id="test-turn",last_agent_message="private"))
    report = collect(tmp_path)
    assert report["rows"][0]["usage"]["total"]==30
    assert report["rows"][0]["status"]=="final" and "private" not in json.dumps(report)
    assert not collect(tmp_path/"other")["rows"]
