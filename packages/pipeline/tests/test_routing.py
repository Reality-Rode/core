import json
import pytest
from pipeline.routing import classify, reviewed, digest, accepted
from pipeline.economics import export_economics
from pipeline.session_hook import admit_session, record_session, handoff_session


def test_failed_check_blocks_handoff(tmp_path):
    admit_session("qa", "verify records", data_dir=tmp_path)
    row = record_session("qa", ["read_file"], outcome="failed", data_dir=tmp_path)
    assert row["compliant"] and not row["passed"] and "verification" in row["faults"]
    assert not handoff_session("qa", "done", data_dir=tmp_path)["ok"]


def test_risk_precedence():
    assert classify("list auth changes")[0] == "high"
    assert classify("list rows")[0] == "low"
    assert classify("implement feature")[0] == "medium"


def exercise(replies, valid=True):
    run = dict(tier="low", attempts=[], events=[])
    calls = iter(replies)
    def invoke(prompt, tier):
        answer, thread = next(calls)
        return answer, dict(thread=thread, tier=tier)
    result = reviewed(run, "task", [], lambda *_: (valid, "check"),
                      invoke, lambda _: "pack", lambda: None)
    return run, result


def test_rework_and_binding(tmp_path):
    run, result = exercise([("a","1"), ("invalid","2"), ("b","3"),
                            ('{"approved":false,"reason":"wrong"}',"4"),
                            ("c","5"), ('{"approved":true,"reason":"correct"}',"6")])
    assert result == "c" and run["attempts"][2]["tier"] == "medium"
    assert run["attempts"][2]["reviewer"]["tier"] == "high"
    file = tmp_path / "artifact"
    file.write_text(result)
    assert accepted(run, file)
    file.write_text("changed")
    assert not accepted(run, file)


def test_never_approve_failed_checks_or_self_review():
    run, result = exercise([("bad",str(i)) for i in range(3)], False)
    assert not result and "AWAITING_REVIEW" not in run["events"]
    with pytest.raises(ValueError, match="Independent"):
        exercise([("a","1"), ('{"approved":true,"reason":"ok"}',"1")])


def test_accounting(tmp_path):
    folder = tmp_path / "experiments" / "routing"
    folder.mkdir(parents=True)
    call = dict(model="test", usage=dict(input_tokens=100, output_tokens=20,
                cached_input_tokens=80, reasoning_output_tokens=5))
    for baseline in [True, False]:
        run = dict(pair="pair", created=str(baseline), baseline=baseline,
                   attempts=[dict(worker=call,reviewer=call)] * (1 if baseline else 2),
                   events=["COMPLETED"],receipt=dict(digest=digest("ok")))
        path = folder / f"route-{baseline}.json"
        path.write_text(json.dumps(run))
        path.with_suffix(".txt").write_text("ok")
    control, routed = export_economics(tmp_path)
    assert routed["saved"] == -240 and routed["totals"]["retry"] == 240
    assert routed["cost"] is None
    path.with_suffix(".txt").write_text("changed")
    assert export_economics(tmp_path)[1]["saved"] is None

def test_compaction_preserves_contract_and_policy():
    from pipeline.routing import compact_pack
    pack = ("Forbidden actions: edit-code\n### policy\n---\nid: policy\nsource: test\n"
            "---\nNever weaken tests.\n## Not in Scope (Omitted)\n- unrelated")
    assert compact_pack(pack) == "Forbidden actions: edit-code\n### policy\nNever weaken tests."


def test_batch_checks_every_result_and_rejects_partial():
    from pipeline.routing import verify_batch
    calls = []
    def check(item, value):
        calls.append(item)
        return json.loads(value) == item, "checked"
    assert not verify_batch(check, [1, 2], "[1]")[0]
    assert not verify_batch(check, [1, 2], "invalid")[0]
    assert not verify_batch(check, [1, 2], "[2,1]")[0]
    assert calls == [1, 2]
    assert verify_batch(check, [[], [147]], "[[],[147]]")[0]


def test_batch_needs_all_distinct_approved_controls(tmp_path):
    folder = tmp_path / "experiments" / "routing"
    folder.mkdir(parents=True)
    def write(name, item):
        call = dict(model="test", usage=dict(input_tokens=10,output_tokens=1))
        run = dict(pair="s", created=name, baseline=item is not None, item=item,
                   batch_size=1 if item else 2, attempts=[dict(worker=call,reviewer=call)],
                   events=["COMPLETED"], receipt=dict(digest=digest("ok")))
        p = folder / f"route-{name}.json"
        p.write_text(json.dumps(run))
        p.with_suffix(".txt").write_text("ok")
    write("z", None)
    write("a", 1)
    assert export_economics(tmp_path)[0]["saved"] is None
    write("b", 1)
    assert export_economics(tmp_path)[0]["saved"] is None
    write("b", 2)
    assert export_economics(tmp_path)[0]["saved"] == 22
    (folder / "route-b.txt").write_text("changed")
    assert export_economics(tmp_path)[0]["saved"] is None


def test_pricing_cached_tokens_and_missing_rates(tmp_path):
    from pipeline.economics import price, summarize
    usage = dict(input_tokens=1000, cached_input_tokens=600, output_tokens=200)
    rate = dict(input=10, cached=2, output=20)
    assert price(usage, rate) == pytest.approx(0.0092)
    assert price(usage, {"input": 1}) is None
    assert price({**usage, "cached_input_tokens": 1001}, rate) is None
    run = dict(attempts=[dict(worker=dict(model="m", usage=usage)),
                         dict(reviewer=dict(model="missing", usage=usage))],
               events=["COMPLETED"])
    assert summarize(run, {"m": rate})["cost"] is None
