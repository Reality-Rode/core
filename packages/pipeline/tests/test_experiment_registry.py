"""Unit tests for experiment_registry and primary-checkout path resolution (T2)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from pipeline import experiment_registry as reg


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_repo_with_worktree(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "primary"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "init")

    wt = tmp_path / "wt-exp1"
    _git(repo, "worktree", "add", "-b", "exp/e1", str(wt), "main")
    return repo, wt


def test_resolve_experiments_dir_from_linked_worktree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, wt = _init_repo_with_worktree(tmp_path)
    expected = (repo / "data" / "experiments").resolve()

    assert reg.resolve_experiments_dir(repo) == expected
    assert reg.resolve_experiments_dir(wt) == expected

    monkeypatch.chdir(wt)
    assert reg.resolve_experiments_dir() == expected


def test_fingerprint_normalization() -> None:
    fp1 = reg.compute_fingerprint("Routing", "  Add   keyword  weights  for tester ")
    fp2 = reg.compute_fingerprint("routing", "add keyword weights for tester")
    fp3 = reg.compute_fingerprint("routing", "different approach")
    assert fp1 == fp2
    assert fp1 != fp3
    assert len(fp1) == 40


def test_campaign_and_hypothesis_roundtrip(tmp_path: Path) -> None:
    exp_dir = tmp_path / "experiments"
    camp = reg.load_campaign(exp_dir)
    assert camp["iteration"] == 0
    assert camp["holdout_queries_used"] == 0

    camp["iteration"] = 2
    camp["staging_sha"] = "abc123"
    saved = reg.save_campaign(exp_dir, camp)
    raw = saved.read_text(encoding="utf-8")
    assert list(json.loads(raw).keys()) == sorted(json.loads(raw).keys())
    assert reg.load_campaign(exp_dir)["iteration"] == 2

    hyp = {
        "id": "exp-001",
        "family": "routing",
        "title": "Improve tester routing",
        "rationale": "Test cases miss tester role",
        "target_case_ids": ["rtg-01"],
        "approach": "Add test-suite signal phrase",
        "write_paths": ["packages/pipeline/src/pipeline/session_hook.py"],
        "parent_staging_sha": "abc123",
    }
    spec_path = tmp_path / "hypothesis.json"
    reg.save_hypothesis(spec_path, hyp)
    loaded = reg.load_hypothesis(spec_path)
    assert loaded["fingerprint"] == reg.compute_fingerprint("routing", "Add test-suite signal phrase")


def test_duplicate_fingerprint_rejected_with_exit_code_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, wt = _init_repo_with_worktree(tmp_path)
    exp_dir = reg.resolve_experiments_dir(wt)
    fp = reg.compute_fingerprint("routing", "add signal phrase")

    entry = {
        "iteration": 1,
        "id": "exp-001",
        "fingerprint": fp,
        "branch": "exp/exp-001",
        "base_sha": "aaa",
        "head_sha": "bbb",
        "dev_before": {"tier2_passed": 7},
        "dev_after": {"tier2_passed": 8},
        "holdout": None,
        "holdout_queries_used": 0,
        "decision": "rejected",
        "reason": "test",
        "pr_url": None,
    }
    reg.append_registry_entry(exp_dir, entry)

    with pytest.raises(reg.DuplicateFingerprintError):
        reg.append_registry_entry(exp_dir, entry)

    rc = reg.main(["--repo", str(wt), "check-duplicate", "--fingerprint", fp])
    out = capsys.readouterr().out.strip()
    assert rc == 2
    assert out == "DUPLICATE"
