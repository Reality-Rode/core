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


def test_missing_usage_blocks_record_and_handoff(tmp_path,monkeypatch):
    monkeypatch.delenv("CODEX_THREAD_ID")
    admit_session("missing", "plan", data_dir=tmp_path)
    row = record_session("missing",["read_file"], outcome="passed",data_dir=tmp_path)
    assert not row["passed"] and "missing-usage" in row["faults"]
    assert not handoff_session("missing","next",data_dir=tmp_path)["ok"]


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
