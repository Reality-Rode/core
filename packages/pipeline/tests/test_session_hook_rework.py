"""Unit tests for the bounded rework subcommand in pipeline.session_hook."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from pipeline.session_hook import (
    admit_session,
    find_core_root,
    handoff_session,
    main,
    record_session,
    rework_session,
)

KNOWLEDGE_DIR = find_core_root() / "knowledge"


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "wt"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@realityrode.dev")
    _git(repo, "config", "user.name", "Test")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo


def _advance_to_role(session_id: str, target_role: str, repo: Path) -> None:
    admit_session(session_id, "build feature", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    for _ in range(10):
        from pipeline.session_hook import show_session

        cur = show_session(session_id, worktree=repo)
        if cur.get("role_id") == target_role:
            return
        handoff_session(session_id, f"handoff past {cur.get('role_id')}", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    raise AssertionError(f"Never reached {target_role}")


@pytest.mark.parametrize(
    "from_role,expected_from_step",
    [
        ("role-tester", 3),
        ("role-reviewer", 4),
        ("role-security-reviewer", 5),
    ],
)
def test_rework_allowed_from_verification_and_review_roles(
    tmp_path: Path, from_role: str, expected_from_step: int
) -> None:
    repo = _init_git_repo(tmp_path)
    sid = f"sess-rework-{from_role}"
    _advance_to_role(sid, from_role, repo)

    res = rework_session(
        sid,
        "fix failing edge case",
        target_role="role-implementer",
        assigned_paths=["app.py"],
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
    )
    assert res["ok"] is True
    assert res["step"] == 2
    assert res["role_id"] == "role-implementer"
    assert res["completed"] is False
    assert res["rework_count"] == 1
    assert res["assigned_paths"] == ["app.py"]
    assert res["handoff"] == f"Rework #1 from {from_role} (step {expected_from_step}): fix failing edge case"
    assert len(res["rework_history"]) == 1
    entry = res["rework_history"][0]
    assert entry["from_role"] == from_role
    assert entry["from_step"] == expected_from_step
    assert entry["to_role"] == "role-implementer"
    assert entry["to_step"] == 2
    assert entry["reason"] == "fix failing edge case"


@pytest.mark.parametrize("disallowed_role", ["role-planner", "role-coordinator", "role-implementer"])
def test_rework_rejected_from_non_review_roles_with_exit_1(
    tmp_path: Path, disallowed_role: str, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _init_git_repo(tmp_path)
    sid = f"sess-deny-{disallowed_role}"
    _advance_to_role(sid, disallowed_role, repo)

    rc = main(
        [
            "--worktree",
            str(repo),
            "--knowledge-dir",
            str(KNOWLEDGE_DIR),
            "rework",
            "--session",
            sid,
            "--reason",
            "should fail",
        ]
    )
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert "only allowed" in out["error"]


def test_full_rework_to_forward_progression_and_git_baseline_reset(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    sid = "sess-full-loop"
    _advance_to_role(sid, "role-reviewer", repo)

    # Simulate an existing edit before rework; rework resets git_baseline
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    rw = rework_session(
        sid,
        "fix search input bug",
        assigned_paths=["app.py"],
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
    )
    assert rw["ok"] is True
    assert rw["step"] == 2
    assert rw["role_id"] == "role-implementer"

    # Implementer makes a targeted fix inside assigned_paths, records, and hands off forward
    (repo / "app.py").write_text("x = 3\n", encoding="utf-8")
    rec = record_session(sid, ["edit app.py"], worktree=repo)
    assert rec["passed"] is True

    h_tester = handoff_session(sid, "fix applied", knowledge_dir=KNOWLEDGE_DIR, worktree=repo, check_git=True)
    assert h_tester["ok"] is True
    assert h_tester["role_id"] == "role-tester"
    assert h_tester["step"] == 3

    h_rev = handoff_session(sid, "tests pass", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    assert h_rev["role_id"] == "role-reviewer"
    assert h_rev["step"] == 4

    h_sec = handoff_session(sid, "review ok", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    assert h_sec["role_id"] == "role-security-reviewer"
    assert h_sec["step"] == 5


def _review_assignment(tmp_path: Path, *, request_id: str = "request-1", **places) -> tuple[dict, str]:
    from pipeline.review_events import open_request
    from pipeline.session_hook import _load_state, switch_session

    options = {"knowledge_dir": KNOWLEDGE_DIR, "data_dir": tmp_path, **places}
    for session_id, role in (("author", "role-implementer"), ("reviewer", "role-reviewer")):
        assert admit_session(session_id, "Build feature", workflow_run_id="pilot-run", **options)["ok"]
        assert switch_session(session_id, role, **options)["ok"]
    digest = "a" * 64
    payload = {
        "request_id": request_id, "work_item_id": "save", "gate": "review",
        "submission_id": "save-v1", "submission_digest": digest, "brief_revision": "plan-v1",
    }
    open_request(tmp_path, _load_state(tmp_path, "author"), _load_state(tmp_path, "reviewer"), payload)
    return options, digest


def test_structured_record_and_rework_share_one_return(tmp_path: Path) -> None:
    from pipeline.review_events import load_reviews, triage

    options, digest = _review_assignment(tmp_path)
    decision = {
        "request_id": "request-1", "submission_digest": digest, "event_id": "review-1", "decision": "return",
        "findings": [{
            "finding_id": "copy-1", "optional_item": "Helper text", "severity": "low",
            "caused_return": True, "category": "copy", "expected": "Show helper text", "observed": "Missing",
        }],
    }
    after_record = record_session("reviewer", ["read_file"], review_decision=decision, **options)
    assert after_record["review_receipt"]["status"] == "decided"
    assert record_session("reviewer", ["read_file"], review_decision=decision, **options)["review_receipt"]["duplicate"]
    rw = rework_session(
        "reviewer", "Please add helper text", review_request_id="request-1", submission_digest=digest, **options,
    )
    assert rw["ok"]
    assert rw["rework_history"][0]["review_request_id"] == "request-1"
    row, = load_reviews(tmp_path, "default")
    assert row["decision"] == "return"
    assert row["findings"][0]["severity"] == "low"
    assert row["repair_destination"] == "role-implementer"
    assert triage(tmp_path, "default")["legacy_unlinked"] == []
    assert len((tmp_path / "role-runs.jsonl").read_text(encoding="utf-8").splitlines()) == 1


def test_review_rework_first_records_what_the_reviewer_may_not_edit(tmp_path: Path) -> None:
    from pipeline.review_events import load_reviews

    repo = _init_git_repo(tmp_path)
    options, digest = _review_assignment(tmp_path, repo=repo)
    (repo / "app.py").write_text("x = 9\n", encoding="utf-8")
    command = {"review_request_id": "request-1", "submission_digest": digest, **options}
    returned = rework_session("reviewer", "Retry save", **command)
    assert returned["ok"], returned
    earlier = returned["previous_role_record"]
    assert earlier["role_id"] == "role-reviewer" and not earlier["compliant"]
    assert rework_session("reviewer", "Retry save", **command)["review_retry"]
    assert load_reviews(tmp_path, "default")[0]["decision"] == "return"
    assert len((tmp_path / "role-runs.jsonl").read_text(encoding="utf-8").splitlines()) == 1


def test_refusal_stale_digest_and_rework_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from pipeline import session_hook
    from pipeline.review_events import load_reviews

    options, digest = _review_assignment(tmp_path)
    command = {"review_request_id": "request-1", "submission_digest": digest, **options}
    refused = rework_session("reviewer", "Retry save", target_role="role-unknown", **command)
    assert not refused["ok"]
    stale = rework_session("reviewer", "Retry save", **{**command, "submission_digest": "b" * 64})
    assert not stale["ok"]
    assert load_reviews(tmp_path, "default")[0]["status"] == "open"

    save = session_hook._save_state

    def interrupt(*args, **kwargs):
        save(*args, **kwargs)
        raise OSError("Interrupted after atomic state write")

    with monkeypatch.context() as patch:
        patch.setattr(session_hook, "_save_state", interrupt)
        assert not rework_session("reviewer", "Retry save", **command)["ok"]
    assert load_reviews(tmp_path, "default")[0]["status"] == "open"
    assert not rework_session("reviewer", "Different reason", **command)["ok"]
    for _ in range(2):
        assert rework_session("reviewer", "Retry save", **command)["review_retry"]
    row, = load_reviews(tmp_path, "default")
    assert row["decision"] == "return"
    assert session_hook.show_session("reviewer", data_dir=tmp_path)["rework_count"] == 1


def test_cli_assignment_record_and_triage(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    options, digest = _review_assignment(tmp_path)
    common = ["--data-dir", str(tmp_path), "--knowledge-dir", str(options["knowledge_dir"])]
    req = {
        "request_id": "request-2", "work_item_id": "other", "gate": "review",
        "submission_id": "other-v1", "submission_digest": digest, "brief_revision": "plan-v1",
    }
    assert main([
        *common, "review-request", "--org", "default", "--session", "author",
        "--reviewer-session", "reviewer", "--request-json", json.dumps(req),
    ]) == 0
    assert json.loads(capsys.readouterr().out)["request_id"] == "request-2"
    decision = {
        "request_id": "request-2", "submission_digest": digest, "event_id": "review-2", "decision": "accept",
    }
    assert main([
        *common, "record", "--org", "default", "--session", "reviewer", "--actions", "read_file",
        "--review-decision-json", json.dumps(decision),
    ]) == 0
    assert json.loads(capsys.readouterr().out)["review_receipt"]["status"] == "decided"
    assert main([*common, "review-triage", "--org", "default"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["org_id"] == "default"
    assert [row["request_id"] for row in output["requests"]] == ["request-1"]


@pytest.mark.parametrize("interruption", ["before_state", "before_log", "after_log"])
def test_structured_record_retry_repairs_turn_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interruption: str,
) -> None:
    from pipeline import session_hook
    from pipeline.review_events import load_reviews

    options, digest = _review_assignment(tmp_path)
    decision = {
        "request_id": "request-1", "submission_digest": digest, "event_id": "review-1", "decision": "accept",
    }
    append = session_hook._append_run

    def refuse_write(*args, **kwargs):
        raise OSError("Interrupted before write")

    def interrupt_after_log(*args, **kwargs):
        append(*args, **kwargs)
        raise OSError("Interrupted after append")

    with monkeypatch.context() as patch:
        if interruption == "before_state":
            patch.setattr(session_hook, "_save_state", refuse_write)
        elif interruption == "before_log":
            patch.setattr(session_hook, "_append_run", refuse_write)
        else:
            patch.setattr(session_hook, "_append_run", interrupt_after_log)
        assert not record_session("reviewer", ["read_file"], review_decision=decision, **options)["ok"]

    row, = load_reviews(tmp_path, "default")
    assert row["decision"] == "accept"
    for _ in range(2):
        result = record_session("reviewer", ["read_file"], review_decision=decision, **options)
        assert result["review_receipt"]["duplicate"]
        assert result["id"] == "run-reviewer-1"
    state = session_hook._load_state(tmp_path, "reviewer")
    assert state["turn"] == 1
    records = (tmp_path / "role-runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["id"] for line in records] == ["run-reviewer-1"]
