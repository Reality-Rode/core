"""Tests for workflow completion hook wiring in pipeline.session_hook."""

from __future__ import annotations

import builtins
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pipeline import session_hook

VALID_CHANGELIST = """# Changelist

## Summary
Wire PR changelist completion hook into session_hook.

## Changes
- [`packages/pipeline/src/pipeline/session_hook.py:L1-L40`](https://github.com/Reality-Rode/core/blob/feat/pr-hook/packages/pipeline/src/pipeline/session_hook.py#L1-L40): load on_complete and run completion hook.

## Why
Ensure completed feature-delivery sessions validate CHANGELIST.md and prepare PR updates.

## Subsystem Impact
Pipeline session lifecycle and workflow completion.

## Verification
- `pytest -q tests`: passed.
"""


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )


def _init_pushed_repo(tmp_path: Path, *, branch: str = "feat/complete-e2e") -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial")

    bare = tmp_path / "origin.git"
    bare.mkdir()
    _git(bare, "init", "--bare")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-u", "origin", "main")

    _git(repo, "checkout", "-b", branch)
    (repo / "CHANGELIST.md").write_text(VALID_CHANGELIST, encoding="utf-8")
    _git(repo, "add", "CHANGELIST.md")
    _git(repo, "commit", "-m", "add changelist")
    _git(repo, "push", "-u", "origin", branch)
    return repo


def _knowledge_dir() -> Path:
    return session_hook.find_core_root() / "knowledge"


def test_load_workflow_on_complete_with_pyyaml() -> None:
    cfg = session_hook.load_workflow_on_complete(_knowledge_dir(), "feature-delivery")
    assert cfg is not None
    assert cfg["hook"] == "pr-changelist"
    assert cfg["changelist"] == "CHANGELIST.md"
    assert cfg["base"] == "main"
    assert cfg["protected_branches"] == ["main", "master", "exp/staging"]


def test_load_workflow_on_complete_fallback_without_pyyaml(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "yaml":
            raise ImportError("PyYAML unavailable")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    cfg = session_hook.load_workflow_on_complete(_knowledge_dir(), "feature-delivery")
    assert cfg is not None
    assert cfg["hook"] == "pr-changelist"
    assert cfg["changelist"] == "CHANGELIST.md"
    assert cfg["base"] == "main"
    assert cfg["protected_branches"] == ["main", "master", "exp/staging"]


def test_six_step_workflow_completion_saves_state_first_and_attaches_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_pushed_repo(tmp_path)
    data_dir = tmp_path / "data"
    kdir = _knowledge_dir()
    sid = "sess-6step-e2e"

    admit = session_hook.admit_session(sid, "Implement PR hook", knowledge_dir=kdir, data_dir=data_dir)
    assert admit["ok"] is True
    assert admit["step"] == 0

    # Advance through steps 1..5 (5 handoffs)
    for idx in range(5):
        res = session_hook.handoff_session(
            sid,
            f"handoff from step {idx}",
            knowledge_dir=kdir,
            data_dir=data_dir,
            repo=repo,
        )
        assert res["ok"] is True
        assert res["completed"] is False
        assert "completion_hook" not in res

    # Verify state is saved before completion hook executes
    state_saved_before_hook: dict[str, Any] = {}
    real_run = session_hook.run_on_complete

    def spy_run_on_complete(cfg: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        saved_path = data_dir / "role-sessions" / f"{sid}.json"
        assert saved_path.exists()
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
        state_saved_before_hook.update(saved)
        return real_run(cfg, **kwargs)

    monkeypatch.setattr(session_hook, "run_on_complete", spy_run_on_complete)

    # Final (6th) handoff completes the workflow
    final = session_hook.handoff_session(
        sid,
        "security review passed",
        knowledge_dir=kdir,
        data_dir=data_dir,
        repo=repo,
    )
    assert final["ok"] is True
    assert final["completed"] is True
    assert state_saved_before_hook.get("completed") is True
    assert "completion_hook" in final
    assert final["completion_hook"]["status"] == "dry_run"
    assert final["completion_hook"]["branch"] == "feat/complete-e2e"


def test_handoff_cli_dry_run_and_completion_hook_retry_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_pushed_repo(tmp_path, branch="feat/cli-retry")
    data_dir = tmp_path / "data"
    kdir = _knowledge_dir()
    sid = "sess-cli-retry"

    # Put session at final step (step 5 = role-security-reviewer)
    session_hook.admit_session(sid, "Ship PR hook", knowledge_dir=kdir, data_dir=data_dir)
    session_hook.switch_session(sid, "role-security-reviewer", knowledge_dir=kdir, data_dir=data_dir)

    monkeypatch.chdir(repo)
    rc = session_hook.main(
        [
            "--knowledge-dir",
            str(kdir),
            "--data-dir",
            str(data_dir),
            "handoff",
            "--session",
            sid,
            "--text",
            "approved",
            "--dry-run",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["completed"] is True
    assert out["completion_hook"]["status"] == "dry_run"
    assert out["completion_hook"]["branch"] == "feat/cli-retry"

    # Standalone completion-hook retry subcommand
    rc2 = session_hook.main(
        [
            "--knowledge-dir",
            str(kdir),
            "--data-dir",
            str(data_dir),
            "completion-hook",
            "--session",
            sid,
            "--repo",
            str(repo),
            "--dry-run",
        ]
    )
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["ok"] is True
    assert out2["session_id"] == sid
    assert out2["workflow_id"] == "feature-delivery"
    assert out2["completion_hook"]["status"] == "dry_run"


def test_handoff_keeps_ok_true_when_completion_hook_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_pushed_repo(tmp_path, branch="feat/blocked-hook")
    (repo / "CHANGELIST.md").unlink()
    data_dir = tmp_path / "data"
    kdir = _knowledge_dir()
    sid = "sess-blocked"

    session_hook.admit_session(sid, "Ship PR hook", knowledge_dir=kdir, data_dir=data_dir)
    session_hook.switch_session(sid, "role-security-reviewer", knowledge_dir=kdir, data_dir=data_dir)

    monkeypatch.chdir(repo)
    rc = session_hook.main(
        [
            "--knowledge-dir",
            str(kdir),
            "--data-dir",
            str(data_dir),
            "handoff",
            "--session",
            sid,
            "--text",
            "done",
            "--dry-run",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["completed"] is True
    assert out["completion_hook"]["status"] == "blocked"
