"""The runner verifies each trial against its own recorded side effects."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from harness.judges import StubLLMJudge
from harness.runner import EvalRunner, to_eval_record
from harness.verifier import FileSystemOfRecord, OutcomeVerifier, SystemOfRecord


@pytest.fixture(params=["memory", "file"])
def runner(request, tmp_path):
    sor = (
        FileSystemOfRecord(tmp_path / "sor.json")
        if request.param == "file"
        else SystemOfRecord()
    )
    return EvalRunner(verifier=OutcomeVerifier(sor))


def test_each_trial_requires_an_explicit_write(runner):
    sor = runner.verifier.sor
    sor.record("status", "ok")
    sor.record("unrelated", "preserve")
    expected = {"status": "ok"}
    attempt = iter([False, True, False, True])

    def agent(task, store):
        if next(attempt):
            store.record("status", "ok")
        return {"status": "ok"}

    results = runner.run_n(agent, "task", n=4, expected=expected)

    assert [result.passed for result in results] == [False, True, False, True]
    assert [result.verification for result in results] == [
        "failed", "passed", "failed", "passed"
    ]
    assert all("status" in result.reason for result in results if not result.passed)
    assert sor.read_state() == {"status": "ok", "unrelated": "preserve"}


def test_worker_thread_write_counts_only_for_the_owning_trial(runner):
    expected = {"status": "ready"}
    no_op_started = Event()
    write_finished = Event()

    def no_op(task, store):
        no_op_started.set()
        assert write_finished.wait(timeout=5)
        return expected

    def threaded_write(task, store):
        assert no_op_started.wait(timeout=5)
        with ThreadPoolExecutor(max_workers=1) as worker:
            worker.submit(store.record, "status", "ready").result(timeout=5)
        write_finished.set()
        return expected

    with ThreadPoolExecutor(max_workers=2) as trials:
        other = trials.submit(runner.run_single, no_op, "no write", expected)
        writer = trials.submit(runner.run_single, threaded_write, "write", expected)
        written_result = writer.result(timeout=10)
        other_result = other.result(timeout=10)

    assert written_result.passed
    assert written_result.verification == "passed"
    assert not other_result.passed
    assert other_result.verification == "failed"
    assert "not recorded in this trial" in other_result.reason
    assert runner.verifier.sor.read_state() == expected


@pytest.mark.parametrize(
    ("written", "expected", "matches"),
    [
        (1, True, False),
        (False, 0.0, False),
        ({"items": [False, {"nested": True}]}, {"items": [0, {"nested": 1}]}, False),
        ({"items": [True, {"nested": 1}]}, {"items": [True, {"nested": 1.0}]}, True),
    ],
)
def test_json_verification_distinguishes_numbers_and_booleans(
    runner, written, expected, matches
):
    def agent(task, store):
        store.record("value", written)
        return {"value": expected}

    result = runner.run_single(agent, "task", {"value": expected})

    assert result.passed is matches
    assert result.verification == ("passed" if matches else "failed")
    assert runner.verifier.verify({"value": expected})[0] is matches


def test_all_expected_keys_require_writes_in_the_same_trial(runner):
    expected = {"status": "ok", "value": None}

    def full_write(task, store):
        for key, value in expected.items():
            store.record(key, value)
        return expected

    def partial_write(task, store):
        store.record("status", "ok")
        return expected

    assert runner.run_single(full_write, "first", expected).verification == "passed"
    result = runner.run_single(partial_write, "second", expected)
    assert not result.passed
    assert result.verification == "failed"
    assert "value" in result.reason


def test_missing_null_is_distinct_from_recorded_null(runner):
    expected = {"value": None}
    assert not runner.verifier.verify(expected)[0]

    def no_write(task, store):
        return expected

    def null_write(task, store):
        store.record("value", None)
        return expected

    assert runner.run_single(no_write, "missing", expected).verification == "failed"
    assert runner.run_single(null_write, "present", expected).verification == "passed"
    assert runner.verifier.verify(expected)[0]


def test_mutation_does_not_supply_valid_write_evidence(runner):
    expected = {"value": {"done": True}}

    def mutate_only(task, store):
        store.state["value"] = {"done": True}
        return expected

    def mutate_after_write(task, store):
        value = {"done": False}
        store.record("value", value)
        value["done"] = True
        return expected

    for agent in [mutate_only, mutate_after_write]:
        result = runner.run_single(agent, "task", expected)
        assert not result.passed
        assert result.verification == "failed"


def test_a_wrong_agent_claim_and_a_judge_failure_have_separate_effect_verdicts(runner):
    expected = {"status": "ok"}

    def schema_failure(task, store):
        store.record("status", "ok")
        return {"claim": "ok"}

    def judge_failure(task, store):
        store.record("status", "ok")
        return expected

    result = runner.run_single(schema_failure, "schema", expected)
    assert not result.passed
    assert result.verification == "passed"
    assert "missing keys" in result.reason

    runner.judge = StubLLMJudge(fixed_score=0.0)
    result = runner.run_single(judge_failure, "judge", expected)
    assert not result.passed
    assert result.verification == "passed"
    assert "judge score" in result.reason

    record = to_eval_record(result)
    assert record["passed"] is False
    assert "verification" not in record


def test_trials_without_expectations_or_with_agent_exceptions_are_unverified(runner):
    def completes(task, store):
        return {"status": "ok"}

    def raises_after_write(task, store):
        store.record("status", "ok")
        raise RuntimeError("agent failed")

    result = runner.run_single(completes, "no expected effect")
    assert result.passed
    assert result.verification == "unverified"

    result = runner.run_single(raises_after_write, "exception", {"status": "ok"})
    assert not result.passed
    assert result.verification == "unverified"
    assert runner.verifier.sor.get("status") == "ok"
    assert runner.run_single(completes, "next", {"status": "ok"}).verification == "failed"


def test_file_verification_reads_persistence_and_preserves_unrelated_keys(tmp_path):
    path = tmp_path / "sor.json"
    sor = FileSystemOfRecord(path)
    runner = EvalRunner(verifier=OutcomeVerifier(sor))
    path.write_text(json.dumps({"other": "on disk"}), encoding="utf-8")

    def write_without_persisted_effect(task, store):
        store.record("value", None)
        path.write_text(json.dumps({"other": "on disk"}), encoding="utf-8")
        return {"value": None}

    def write(task, store):
        store.record("value", None)
        return {"value": None}

    expected = {"value": None}
    result = runner.run_single(write_without_persisted_effect, "missing", expected)
    assert not result.passed
    assert result.verification == "failed"
    assert "missing from system of record" in result.reason
    assert not runner.verifier.verify(expected)[0]

    assert runner.run_single(write, "present", expected).verification == "passed"
    assert json.loads(path.read_text(encoding="utf-8")) == {"other": "on disk", "value": None}


def test_unreadable_persistence_is_unverified(tmp_path):
    path = tmp_path / "sor.json"
    runner = EvalRunner(verifier=OutcomeVerifier(FileSystemOfRecord(path)))

    def agent(task, store):
        store.record("status", "ok")
        path.write_text("{", encoding="utf-8")
        return {"status": "ok"}

    result = runner.run_single(agent, "task", {"status": "ok"})
    assert not result.passed
    assert result.verification == "unverified"


def test_worker_cannot_supply_its_own_write_log_or_reuse_closed_handle(runner):
    expected = {"status": "ok"}
    runner.verifier.sor.record("status", "ok")
    handles = []

    def spoof(task, store):
        handles.append(store)
        store._writes = expected
        store.finish = lambda: expected
        return expected

    result = runner.run_single(spoof, "spoof", expected)
    assert not result.passed and result.verification == "failed"
    with pytest.raises(RuntimeError, match="closed"):
        handles[0].record("status", "late")
    assert runner.verifier.sor.read_state() == expected


def test_jsonl_separates_verification_from_pass_and_attempt(runner, tmp_path):
    def write(task, store):
        store.record("status", "ok")
        return {"wrong": "schema"}

    expected = {"status": "ok"}
    results = [
        runner.run_single(write, "task", expected),
        runner.run_single(lambda *_: expected, "task", expected),
        runner.run_single(lambda *_: expected, "task"),
    ]
    path = tmp_path / "eval.jsonl"
    runner.export_eval_jsonl(results, path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [row["verification"] for row in rows] == ["passed", "failed", "unverified"]
    assert [row["passed"] for row in rows] == [False, False, True]
    assert [row["run_id"] for row in rows] == [r.run_id for r in results]
    assert len({row["run_id"] for row in rows}) == 3


def test_unacknowledged_store_write_cannot_reuse_stale_value(runner, monkeypatch):
    runner.verifier.sor.record("status", "ok")
    monkeypatch.setattr(runner.verifier.sor, "record", lambda *_: None)

    def write(task, store):
        store.record("status", "ok")
        return {"status": "ok"}

    result = runner.run_single(write, "task", {"status": "ok"})
    assert not result.passed
    assert result.verification == "unverified"
    assert "acknowledge" in result.reason


@pytest.mark.parametrize("prior, retry", [(False, False), (True, False), (False, True)])
def test_caught_acknowledgement_loss_stays_unknown_until_confirmed_retry(runner, monkeypatch, prior, retry):
    store = runner.verifier.sor
    persist = store.record
    acknowledgments = iter([True, None, True] if prior else [None, True])

    def intermittent(key, value):
        persist(key, value)
        return next(acknowledgments)

    monkeypatch.setattr(store, "record", intermittent)

    def worker(task, handle):
        if prior:
            handle.record("value", "done")
        try:
            handle.record("value", "done")
        except RuntimeError:
            if retry:
                handle.record("value", "done")
        return {"value": "done"}

    result = runner.run_single(worker, "task", {"value": "done"})
    assert store.read_state() == {"value": "done"}
    assert result.passed is retry
    assert result.verification == ("passed" if retry else "unverified")
