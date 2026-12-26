"""Unit tests for git-backed enforcement in pipeline.session_hook."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pipeline import session_hook
from pipeline.session_hook import (
    admit_session,
    find_core_root,
    handoff_session,
    main,
    record_session,
    run_completion_hook_session,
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
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "src" / "other.py").write_text("y = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo


def test_planner_clean_git_repo_passes_even_with_code_reference_action(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    adm = admit_session(
        "sess-planner-clean",
        "plan the dashboard fix",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
    )
    assert adm["ok"] is True
    assert adm["role_id"] == "role-planner"
    assert "edit-code" in adm["forbidden"]

    # Text mentions a filename + 'fix', which previously risked false positives from text scoring
    rec = record_session(
        "sess-planner-clean",
        ["Traces.tsx:68 fix verified"],
        worktree=repo,
    )
    assert rec["git_check"]["active"] is True
    assert rec["git_check"]["violations"] == []
    assert rec["passed"] is True
    assert rec["faults"] == []


def test_planner_modifying_py_file_fails_via_git_check(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    admit_session(
        "sess-planner-dirty",
        "plan the feature",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
    )

    (repo / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    rec = record_session(
        "sess-planner-dirty",
        ["read src/app.py"],
        worktree=repo,
    )
    assert rec["git_check"]["active"] is True
    assert rec["git_check"]["violations"] == ["edit-code"]
    assert rec["passed"] is False
    assert "role-injection" in rec["faults"]


def test_implementer_assigned_paths_enforced_and_runtime_ignored(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    admit_session("sess-impl", "implement feature", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    # Step 0 -> 1 (coordinator) -> 2 (implementer) with assigned_paths
    handoff_session("sess-impl", "plan ready", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    h2 = handoff_session(
        "sess-impl",
        "assigned to src/app.py",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
        assigned_paths=["src/app.py"],
    )
    assert h2["role_id"] == "role-implementer"
    assert h2["assigned_paths"] == ["src/app.py"]

    # Runtime-only writes pass
    (repo / "dashboard" / "public" / "data").mkdir(parents=True)
    (repo / "dashboard" / "public" / "data" / "evals.json").write_text("[]", encoding="utf-8")
    rec_rt = record_session("sess-impl", ["export evals"], worktree=repo)
    assert rec_rt["passed"] is True

    # Editing inside assigned_paths passes
    (repo / "src" / "app.py").write_text("x = 10\n", encoding="utf-8")
    rec_in = record_session("sess-impl", ["edit src/app.py"], worktree=repo)
    assert rec_in["passed"] is True
    assert rec_in["faults"] == []

    # Editing outside assigned_paths fails with assigned-paths fault
    (repo / "src" / "other.py").write_text("y = 20\n", encoding="utf-8")
    rec_out = record_session("sess-impl", ["edit src/other.py"], worktree=repo)
    assert rec_out["passed"] is False
    assert "assigned-paths" in rec_out["faults"]
    assert "src/other.py" in rec_out["reason"]


def test_handoff_check_git_blocks_on_violation_and_allows_clean(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    admit_session("sess-chk", "plan task", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)

    # Dirty code file while in role-planner (edit-code forbidden)
    (repo / "src" / "app.py").write_text("x = 99\n", encoding="utf-8")
    blocked = handoff_session(
        "sess-chk",
        "trying to handoff",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
        check_git=True,
    )
    assert blocked["ok"] is False
    assert blocked["git_check"]["violations"] == ["edit-code"]

    # Session did not advance (still step 0 / role-planner)
    shown = session_hook.show_session("sess-chk", worktree=repo)
    assert shown["step"] == 0
    assert shown["role_id"] == "role-planner"

    # Revert change -> handoff --check-git succeeds and advances to step 1
    (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    ok = handoff_session(
        "sess-chk",
        "clean handoff",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
        check_git=True,
    )
    assert ok["ok"] is True
    assert ok["step"] == 1


def test_record_no_git_check_falls_back_to_text_scoring(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = _init_git_repo(tmp_path)
    admit_session("sess-nogit", "plan task", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)

    # Even with clean git repo, --no-git-check uses text scoring (edit-code action fails, exit code stays 0)
    rc = main(
        [
            "--worktree",
            str(repo),
            "--knowledge-dir",
            str(KNOWLEDGE_DIR),
            "record",
            "--session",
            "sess-nogit",
            "--actions",
            json.dumps(["edit-code src/app.py"]),
            "--no-git-check",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["git_check"]["active"] is False
    assert out["passed"] is False


def test_base_flag_wired_to_run_on_complete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _init_git_repo(tmp_path)
    admit_session("sess-base", "ship feature", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)

    captured: list[dict[str, Any]] = []

    def fake_run_on_complete(
        config: dict[str, Any],
        *,
        repo: Path | None = None,
        mode: str = "auto",
        runner: Any = None,
        base_override: str | None = None,
    ) -> dict[str, Any]:
        captured.append({"repo": repo, "mode": mode, "base_override": base_override})
        return {"status": "dry_run", "base": base_override or "main", "base_source": "override"}

    monkeypatch.setattr(session_hook, "run_on_complete", fake_run_on_complete)

    # 1. completion-hook --base
    res_hook = run_completion_hook_session(
        "sess-base",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
        dry_run=True,
        base_override="feat/parent-base",
    )
    assert res_hook["ok"] is True
    assert captured[-1]["base_override"] == "feat/parent-base"

    # 2. Final handoff --base
    # Advance to last step (step 5 = role-coordinator in 6-step feature-delivery)
    for idx in range(5):
        handoff_session("sess-base", f"step {idx}", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    res_done = handoff_session(
        "sess-base",
        "complete",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
        dry_run=True,
        base_override="feat/stacked-base",
    )
    assert res_done["completed"] is True
    assert captured[-1]["base_override"] == "feat/stacked-base"
