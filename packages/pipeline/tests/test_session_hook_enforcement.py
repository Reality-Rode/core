"""Unit tests for git-backed enforcement in pipeline.session_hook."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pipeline import git_enforcement, session_hook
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


def _session_baseline(session_id: str, repo: Path) -> dict[str, Any] | None:
    state = session_hook._load_state(
        session_hook._resolve_session_data_dir(worktree=repo),
        session_id,
    )
    assert state is not None
    baseline = state.get("git_baseline")
    return baseline if isinstance(baseline, dict) else None


def _advance_to_role(session_id: str, target_role: str, repo: Path, *, assigned_paths: list[str] | None = None) -> None:
    admit_session(session_id, "build feature", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    for _ in range(10):
        cur = session_hook.show_session(session_id, worktree=repo)
        if cur.get("role_id") == target_role:
            return
        kwargs: dict[str, Any] = {}
        # Apply assigned_paths on the handoff that enters the implementer step.
        if assigned_paths is not None and cur.get("role_id") == "role-coordinator":
            kwargs["assigned_paths"] = assigned_paths
        handoff_session(
            session_id,
            f"handoff past {cur.get('role_id')}",
            knowledge_dir=KNOWLEDGE_DIR,
            worktree=repo,
            **kwargs,
        )
    raise AssertionError(f"Never reached {target_role}")


def test_readmit_does_not_launder_forbidden_edit_code(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    sid = "sess-readmit-edit"
    adm = admit_session(sid, "plan the feature", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    assert adm["role_id"] == "role-planner"
    assert "edit-code" in adm["forbidden"]
    baseline_before = _session_baseline(sid, repo)
    assert baseline_before is not None

    (repo / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    again = admit_session(sid, "plan the feature again", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    assert again["ok"] is True
    assert again["role_id"] == "role-planner"
    assert _session_baseline(sid, repo) == baseline_before

    rec = record_session(sid, ["read src/app.py"], worktree=repo)
    assert rec["git_check"]["active"] is True
    assert rec["git_check"]["violations"] == ["edit-code"]
    assert rec["passed"] is False


def test_reswitch_does_not_launder_forbidden_edit_code(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    sid = "sess-reswitch-edit"
    _advance_to_role(sid, "role-reviewer", repo)
    shown = session_hook.show_session(sid, worktree=repo)
    assert shown["role_id"] == "role-reviewer"
    assert "edit-code" in shown["forbidden"]
    baseline_before = _session_baseline(sid, repo)
    assert baseline_before is not None

    (repo / "src" / "app.py").write_text("x = 3\n", encoding="utf-8")
    switched = session_hook.switch_session(
        sid,
        "role-reviewer",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
    )
    assert switched["ok"] is True
    assert switched["role_id"] == "role-reviewer"
    assert _session_baseline(sid, repo) == baseline_before

    rec = record_session(sid, ["review src/app.py"], worktree=repo)
    assert rec["git_check"]["active"] is True
    assert rec["git_check"]["violations"] == ["edit-code"]
    assert rec["passed"] is False


def test_readmit_does_not_launder_out_of_scope_assigned_paths(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    sid = "sess-readmit-assigned"
    _advance_to_role(sid, "role-implementer", repo, assigned_paths=["src/app.py"])
    shown = session_hook.show_session(sid, worktree=repo)
    assert shown["role_id"] == "role-implementer"
    assert shown["assigned_paths"] == ["src/app.py"]
    baseline_before = _session_baseline(sid, repo)
    assert baseline_before is not None

    (repo / "src" / "other.py").write_text("y = 9\n", encoding="utf-8")
    again = admit_session(sid, "implement feature again", knowledge_dir=KNOWLEDGE_DIR, worktree=repo)
    assert again["ok"] is True
    assert again["role_id"] == "role-implementer"
    assert _session_baseline(sid, repo) == baseline_before

    rec = record_session(sid, ["edit src/other.py"], worktree=repo)
    assert rec["passed"] is False
    assert "assigned-paths" in rec["faults"]
    assert "src/other.py" in rec["reason"]


def test_reswitch_does_not_launder_out_of_scope_assigned_paths(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    sid = "sess-reswitch-assigned"
    _advance_to_role(sid, "role-implementer", repo, assigned_paths=["src/app.py"])
    shown = session_hook.show_session(sid, worktree=repo)
    assert shown["role_id"] == "role-implementer"
    assert shown["assigned_paths"] == ["src/app.py"]
    baseline_before = _session_baseline(sid, repo)
    assert baseline_before is not None

    (repo / "src" / "other.py").write_text("y = 11\n", encoding="utf-8")
    switched = session_hook.switch_session(
        sid,
        "role-implementer",
        knowledge_dir=KNOWLEDGE_DIR,
        worktree=repo,
    )
    assert switched["ok"] is True
    assert switched["role_id"] == "role-implementer"
    assert _session_baseline(sid, repo) == baseline_before

    rec = record_session(sid, ["edit src/other.py"], worktree=repo)
    assert rec["passed"] is False
    assert "assigned-paths" in rec["faults"]
    assert "src/other.py" in rec["reason"]


@pytest.mark.parametrize("change", ["switch", "admit"])
def test_a_role_change_first_records_what_the_old_role_forbids(tmp_path: Path, change: str) -> None:
    repo, data = _init_git_repo(tmp_path), tmp_path / "data"
    paths = {"knowledge_dir": KNOWLEDGE_DIR, "data_dir": data, "repo": repo}

    def rows() -> list[dict[str, Any]]:
        log = data / "role-runs.jsonl"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def to_writer() -> dict[str, Any]:
        reply = (session_hook.switch_session("open", "role-implementer", **paths) if change == "switch"
                 else admit_session("open", "Assign role-implementer to fix the app", auto_role=True, **paths))
        assert reply["ok"] and reply["role_id"] == "role-implementer"
        return reply

    admit_session("open", "Look at the app", **paths)
    session_hook.switch_session("open", "role-reviewer", **paths)
    assert "previous_role_record" not in to_writer() and rows() == []  # Nothing changed.

    session_hook.switch_session("open", "role-reviewer", **paths)
    (repo / "src" / "app.py").write_text("x = 5\n", encoding="utf-8")
    earlier = to_writer()["previous_role_record"]
    row, = rows()
    assert earlier["id"] == row["id"] and row["role_id"] == "role-reviewer"
    assert not row["compliant"] and row["git_check"]["violations"] == ["edit-code"]

    # The record stays after a change back, and a violation that is already recorded is not recorded again.
    session_hook.switch_session("open", "role-reviewer", **paths)
    assert rows() == [row]
    (repo / "src" / "app.py").write_text("x = 6\n", encoding="utf-8")
    assert not record_session("open", ["read_file"], **paths)["compliant"]
    assert "previous_role_record" not in to_writer()
    assert [found["role_id"] for found in rows()] == ["role-reviewer"] * 2

    # The same violation in a later step is a new one.
    session_hook.switch_session("open", "role-reviewer", **paths)
    (repo / "src" / "app.py").write_text("x = 7\n", encoding="utf-8")
    assert to_writer()["previous_role_record"]["id"] == rows()[-1]["id"]
    assert len(rows()) == 3


def test_admitting_another_role_starts_a_new_step(tmp_path: Path) -> None:
    repo, data = _init_git_repo(tmp_path), tmp_path / "data"
    paths = {"knowledge_dir": KNOWLEDGE_DIR, "data_dir": data, "repo": repo}
    log = data / "role-runs.jsonl"

    def admit(role: str) -> dict[str, Any]:
        reply = admit_session("open", f"Assign {role} to the app", auto_role=True, **paths)
        assert reply["ok"] and reply["role_id"] == role
        return reply

    # Edits that the writer may make don't count against the reviewer who follows.
    admit("role-implementer")
    (repo / "src" / "app.py").write_text("x = 5\n", encoding="utf-8")
    assert record_session("open", ["edit-code src/app.py"], outcome="passed", **paths)["compliant"]
    admit("role-reviewer")
    assert "previous_role_record" not in session_hook.switch_session("open", "role-implementer", **paths)

    # Each time as reviewer is a step of its own.
    for number in (6, 7):
        admit("role-reviewer")
        (repo / "src" / "app.py").write_text(f"x = {number}\n", encoding="utf-8")
        assert admit("role-implementer")["previous_role_record"]["role_id"] == "role-reviewer"
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [row["compliant"] for row in rows] == [True, False, False]


@pytest.mark.parametrize("problem", ["other checkout", "no Git check", "no log"])
@pytest.mark.parametrize("change", ["switch", "admit"])
def test_a_role_change_is_refused_if_the_old_work_cannot_be_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str, problem: str,
) -> None:
    repo, data = _init_git_repo(tmp_path), tmp_path / "data"
    paths = {"knowledge_dir": KNOWLEDGE_DIR, "data_dir": data, "repo": repo}

    def to_writer(**other: Any) -> dict[str, Any]:
        if change == "switch":
            return session_hook.switch_session("open", "role-implementer", **paths | other)
        return admit_session("open", "Assign role-implementer to fix the app", auto_role=True, **paths | other)

    admit_session("open", "Look at the app", **paths)
    session_hook.switch_session("open", "role-reviewer", **paths)
    (repo / "src" / "app.py").write_text("x = 5\n", encoding="utf-8")

    def fail(*_: Any, **__: Any) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as broken:
        if problem == "no Git check":
            broken.setattr(git_enforcement, "_compare_snapshot", lambda *_, **__: (_ for _ in ()).throw(
                git_enforcement._GitInspectionError("git-failed", "Git did not answer")))
        elif problem == "no log":
            broken.setattr(session_hook, "_append_run", fail)
        refused = to_writer(**{"repo": tmp_path} if problem == "other checkout" else {})
    assert refused["ok"] is False and refused["error"]
    assert session_hook.show_session("open", data_dir=data)["role_id"] == "role-reviewer"
    assert not (data / "role-runs.jsonl").exists()

    # The retry still finds the edit.
    earlier = to_writer()["previous_role_record"]
    assert earlier["role_id"] == "role-reviewer" and not earlier["compliant"]


@pytest.mark.parametrize("change", ["handoff", "rework"])
def test_a_new_step_first_records_what_the_old_role_forbids(tmp_path: Path, change: str) -> None:
    repo, data = _init_git_repo(tmp_path), tmp_path / "data"
    paths = {"knowledge_dir": KNOWLEDGE_DIR, "data_dir": data, "repo": repo}

    def leave_review() -> dict[str, Any]:
        reply = (handoff_session("open", "Done", dry_run=True, **paths) if change == "handoff"
                 else session_hook.rework_session("open", "Fix it", **paths))
        assert reply["ok"], reply
        return reply

    admit_session("open", "Look at the app", **paths)
    for number in (5, 6):
        session_hook.switch_session("open", "role-reviewer", **paths)
        (repo / "src" / "app.py").write_text(f"x = {number}\n", encoding="utf-8")
        earlier = leave_review()["previous_role_record"]
        assert earlier["role_id"] == "role-reviewer" and not earlier["compliant"]
    session_hook.switch_session("open", "role-reviewer", **paths)
    assert "previous_role_record" not in leave_review()
    log = (data / "role-runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["git_check"]["violations"] for line in log] == [["edit-code"]] * 2
