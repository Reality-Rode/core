"""Unit tests for dev-only experiment_runner (T3)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline import experiment_registry as reg
from pipeline import experiment_runner as runner


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_synthetic_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "core"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / ".gitignore").write_text("data/experiments/\n", encoding="utf-8")
    (repo / "README.md").write_text("synthetic core\n", encoding="utf-8")

    # Create minimal package test structure for dev-gate pytest verification
    for pkg in ("pipeline", "knowledge"):
        tdir = repo / "packages" / pkg / "tests"
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "test_smoke.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    # Allowed target file
    src_file = repo / "packages" / "pipeline" / "src" / "pipeline" / "target.py"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_text("VALUE = 1\n", encoding="utf-8")

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial commit")
    wt_root = tmp_path / "worktrees"
    return repo, wt_root


def _make_dev_report(t1_passed: int, t1_total: int, t2_passed: int, t3_passed: int) -> dict:
    return {
        "total_cases": t1_total + 10,
        "splits": {
            "dev": {"total": t1_total + 10, "passed": t1_passed + t2_passed + t3_passed},
            "holdout": {"total": 0, "passed": 0},
        },
        "gate": {
            "passed": t1_passed == t1_total,
            "tier1_dev_failed": [] if t1_passed == t1_total else ["t1-fail"],
        },
        "tiers": {
            "1": {"dev": {"passed": t1_passed, "total": t1_total}},
            "2": {"dev": {"passed": t2_passed, "total": 5}},
            "3": {"dev": {"passed": t3_passed, "total": 5}},
        },
    }


def test_build_worktree_pythonpath_has_all_six_packages(tmp_path: Path) -> None:
    wt = tmp_path / "wt-1"
    pp = runner.build_worktree_pythonpath(wt)
    parts = pp.split(os.pathsep)
    assert len(parts) == 6
    for pkg in runner.PACKAGE_NAMES:
        assert any(p.endswith(str(Path("packages") / pkg / "src")) for p in parts)


def test_init_and_start_worktrees_keep_primary_on_main(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, wt_root = _init_synthetic_repo(tmp_path)
    init_res = runner.init_staging(repo, worktrees_root=wt_root, base_ref="main")
    assert Path(init_res["staging_worktree"]).exists()
    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(Path(init_res["staging_worktree"]), "rev-parse", "--abbrev-ref", "HEAD") == "exp/staging"

    # Campaign holdout_queries_used must remain 0
    exp_dir = reg.resolve_experiments_dir(repo)
    assert reg.load_campaign(exp_dir)["holdout_queries_used"] == 0

    spec_path = tmp_path / "hyp.json"
    hyp = {
        "id": "exp-001",
        "family": "routing",
        "title": "Test hyp",
        "rationale": "Improve routing",
        "target_case_ids": ["c1"],
        "approach": "Tune phrase weight",
        "write_paths": ["packages/pipeline/src/pipeline/target.py"],
        "parent_staging_sha": init_res["staging_sha"],
    }
    reg.save_hypothesis(spec_path, hyp)

    started = runner.start_experiment(spec_path, repo=repo, worktrees_root=wt_root)
    assert started["branch"] == "exp/exp-001"
    assert Path(started["worktree"]).exists()

    # Register fingerprint, then verify duplicate start exits 2 with DUPLICATE
    reg.append_registry_entry(
        exp_dir,
        {
            "iteration": 1,
            "id": "exp-001",
            "fingerprint": started["fingerprint"],
            "branch": "exp/exp-001",
            "base_sha": started["base_sha"],
            "head_sha": started["base_sha"],
            "dev_before": {},
            "dev_after": {},
            "holdout": None,
            "holdout_queries_used": 0,
            "decision": "rejected",
            "reason": "prior run",
            "pr_url": None,
        },
    )
    spec2 = tmp_path / "hyp2.json"
    hyp2 = dict(hyp, id="exp-002")
    reg.save_hypothesis(spec2, hyp2)
    rc = runner.main(["--repo", str(repo), "--worktrees-root", str(wt_root), "start", "--spec", str(spec2)])
    assert rc == 2
    assert capsys.readouterr().out.strip() == "DUPLICATE"


def test_gate_dev_enforces_metrics_write_paths_and_pytest(tmp_path: Path) -> None:
    repo, wt_root = _init_synthetic_repo(tmp_path)
    init_res = runner.init_staging(repo, worktrees_root=wt_root, base_ref="main")

    spec_path = tmp_path / "hyp.json"
    reg.save_hypothesis(
        spec_path,
        {
            "id": "exp-gate",
            "family": "routing",
            "title": "Gate test",
            "rationale": "Raise tier 2 dev",
            "target_case_ids": ["c1"],
            "approach": "Update target.py",
            "write_paths": ["packages/pipeline/src/pipeline/target.py"],
            "parent_staging_sha": init_res["staging_sha"],
        },
    )
    started = runner.start_experiment(spec_path, repo=repo, worktrees_root=wt_root)
    wt = Path(started["worktree"])

    # Edit allowed path and commit
    (wt / "packages" / "pipeline" / "src" / "pipeline" / "target.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(wt, "add", "packages/pipeline/src/pipeline/target.py")
    _git(wt, "commit", "-m", "allowed change")

    base_rep = tmp_path / "base.json"
    cand_rep = tmp_path / "cand.json"
    base_rep.write_text(json.dumps(_make_dev_report(13, 13, 2, 1)), encoding="utf-8")
    cand_rep.write_text(json.dumps(_make_dev_report(13, 13, 3, 1)), encoding="utf-8")

    # Passing gate
    res_ok = runner.gate_dev(
        wt,
        spec_path=spec_path,
        baseline_report_path=base_rep,
        candidate_report_path=cand_rep,
        python_exe=sys.executable,
    )
    assert res_ok["passed"] is True
    assert res_ok["outside_write_paths"] == []
    assert res_ok["pytest_results"]["pipeline"]["passed"] is True
    assert res_ok["pytest_results"]["knowledge"]["passed"] is True

    # Failing gate: Tier 1 dev drop
    cand_drop = tmp_path / "cand_drop.json"
    cand_drop.write_text(json.dumps(_make_dev_report(12, 13, 4, 1)), encoding="utf-8")
    res_t1 = runner.gate_dev(
        wt,
        spec_path=spec_path,
        baseline_report_path=base_rep,
        candidate_report_path=cand_drop,
        python_exe=sys.executable,
    )
    assert res_t1["passed"] is False
    assert any("tier1_dev" in r for r in res_t1["reasons"])

    # Failing gate: change outside write_paths
    (wt / "README.md").write_text("unauthorized edit\n", encoding="utf-8")
    res_oob = runner.gate_dev(
        wt,
        spec_path=spec_path,
        baseline_report_path=base_rep,
        candidate_report_path=cand_rep,
        python_exe=sys.executable,
    )
    assert res_oob["passed"] is False
    assert "README.md" in res_oob["outside_write_paths"]


def test_stale_dev_report_is_removed_when_benchmark_crashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    dest = wt / "data" / "experiments" / "dev_report.json"
    dest.parent.mkdir(parents=True)
    dest.write_text(json.dumps({"stale": True, "splits": {"holdout": {"total": 0}}}), encoding="utf-8")

    def crash_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0] if args else [], 1, stdout="", stderr="ImportError: boom")

    monkeypatch.setattr(runner.subprocess, "run", crash_run)
    with pytest.raises(runner.RunnerError, match="eval-dev failed to write"):
        runner.eval_dev(wt, out_path=dest)
    assert not dest.exists()


def test_dev_report_written_before_nonzero_exit_is_still_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    dest = wt / "dev_report.json"
    dest.write_text(json.dumps({"stale": True}), encoding="utf-8")
    fresh = {
        "splits": {"dev": {"total": 46}, "holdout": {"total": 0}},
        "gate": {"passed": False, "tier1_dev_failed": ["t1"]},
    }

    def write_then_fail(cmd, *args, **kwargs):
        dest.write_text(json.dumps(fresh), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="tier1 failed")

    monkeypatch.setattr(runner.subprocess, "run", write_then_fail)
    report = runner.eval_dev(wt, out_path=dest)
    assert report["gate"]["passed"] is False
    assert "stale" not in report


def test_collect_changed_files_catches_git_mv_from_outside_write_paths(tmp_path: Path) -> None:
    from pipeline.experiment_runner import _path_allowed, collect_changed_files

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)

    protected = repo / "protected" / "injector.py"
    protected.parent.mkdir(parents=True)
    protected.write_text("def build_pack():\n    return {}\n" * 10, encoding="utf-8")
    (repo / "allowed").mkdir()
    (repo / "allowed" / "keep.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "branch", "exp/staging"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "checkout", "-b", "exp/rename-test"], cwd=repo, check=True, capture_output=True)

    # Staged rename from out-of-scope path into allowed write_path must report both paths.
    subprocess.run(["git", "mv", "protected/injector.py", "allowed/injector.py"], cwd=repo, check=True, capture_output=True)
    staged_changed = collect_changed_files(repo, base_ref="exp/staging")
    assert "protected/injector.py" in staged_changed
    assert "allowed/injector.py" in staged_changed
    assert [p for p in staged_changed if not _path_allowed(p, ["allowed/"])] == ["protected/injector.py"]

    # Committed rename must also report both paths against exp/staging.
    subprocess.run(["git", "commit", "-m", "rename protected into allowed"], cwd=repo, check=True, capture_output=True)
    committed_changed = collect_changed_files(repo, base_ref="exp/staging")
    assert "protected/injector.py" in committed_changed
    assert "allowed/injector.py" in committed_changed
    assert [p for p in committed_changed if not _path_allowed(p, ["allowed/"])] == ["protected/injector.py"]
