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
