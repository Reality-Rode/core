import json
from pathlib import Path

import pytest

from pipeline import native_handoff as handoff


def setup_run(tmp_path, monkeypatch):
    monkeypatch.setattr(handoff, "current", lambda: "parent-turn")
    monkeypatch.setenv("CODEX_THREAD_ID", "parent-thread")
    monkeypatch.setattr(handoff, "admit_session", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(handoff, "switch_session", lambda *a, **k: {"ok": True, "pack_text": "Pack"})
    monkeypatch.setattr(handoff, "record_session", lambda *a, **k: {"passed": True})
    source = tmp_path / "input.json"
    source.write_text("[1, 2]")
    verifier = tmp_path / "verify.py"
    verifier.write_text("unused")
    run = handoff.start(tmp_path, "test", source, verifier)
    return run, verifier


def test_host_round_trip_and_bound_artifact(tmp_path, monkeypatch):
    run, _ = setup_run(tmp_path, monkeypatch)
    assert "Produce only" in handoff.prompt(tmp_path, run)
    monkeypatch.setattr(handoff, "verify", lambda *args: (True, "verified"))
    worker = {"thread": "worker", "agent_path": "/root/worker", "usage": {}, "tokens": 1}
    review = {"thread": "review", "agent_path": "/root/review", "usage": {}, "tokens": 1}
    monkeypatch.setattr(handoff, "child_receipt", lambda *a: ("[2]", worker))
    assert handoff.submit(tmp_path, run, "/root/worker", "worker")["events"][-1] == "AWAITING_REVIEW"
    assert "Independently review" in handoff.prompt(tmp_path, run)
    monkeypatch.setattr(handoff, "child_receipt", lambda *a: ('{"approved":true,"reason":"ok"}', review))
    assert handoff.submit(tmp_path, run, "/root/review", "review")["events"][-1] == "COMPLETED"
    path, _ = handoff.locations(tmp_path, run)
    assert handoff.accepted(json.loads(path.read_bytes()), path.with_suffix(".txt"))
    path.with_suffix(".txt").write_text("modified")
    assert not handoff.accepted(json.loads(path.read_bytes()), path.with_suffix(".txt"))


def test_bad_worker_or_reused_reviewer_is_blocked(tmp_path, monkeypatch):
    run, _ = setup_run(tmp_path, monkeypatch)
    child = {"thread": "same", "agent_path": "/root/worker", "usage": {}, "tokens": 1}
    monkeypatch.setattr(handoff, "child_receipt", lambda *a: ("[2]", child))
    monkeypatch.setattr(handoff, "verify", lambda *args: (False, "invalid"))
    assert handoff.submit(tmp_path, run, "/root/worker", "worker")["events"][-1] == "BLOCKED"
    with pytest.raises(ValueError):
        handoff.prompt(tmp_path, run)


def test_independent_reviewer_is_required(tmp_path, monkeypatch):
    run, _ = setup_run(tmp_path, monkeypatch)
    child = {"thread": "same", "agent_path": "/root/worker", "usage": {}, "tokens": 1}
    monkeypatch.setattr(handoff, "verify", lambda *args: (True, "ok"))
    monkeypatch.setattr(handoff, "child_receipt", lambda *args: ("[2]", child))
    handoff.submit(tmp_path, run, "/root/worker", "worker")
    with pytest.raises(ValueError, match="Independent"):
        handoff.submit(tmp_path, run, "/root/worker", "review")
