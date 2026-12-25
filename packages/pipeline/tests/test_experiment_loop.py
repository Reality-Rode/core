"""Unit tests for experiment_loop controller (T4)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from pipeline import experiment_loop as loop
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


def _init_repo_and_staging(tmp_path: Path) -> tuple[Path, Path, Path]:
    repo = tmp_path / "core"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / ".gitignore").write_text("data/experiments/\n", encoding="utf-8")
    (repo / "app.txt").write_text("v0\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    wt_root = tmp_path / "worktrees"
    info = runner.init_staging(repo, worktrees_root=wt_root, base_ref="main")
    return repo, wt_root, Path(info["staging_worktree"])


def _write_report(path: Path, split_name: str, t1: tuple[int, int], t2: tuple[int, int], t3: tuple[int, int]) -> Path:
    data = {
        "splits": {
            "dev": {"total": t1[1] + t2[1] + t3[1] if split_name == "dev" else 0},
            "holdout": {"total": t1[1] + t2[1] + t3[1] if split_name == "holdout" else 0},
        },
        "gate": {
            "passed": t1[0] == t1[1],
            "tier1_dev_failed": [] if (split_name != "dev" or t1[0] == t1[1]) else ["t1-dev-fail"],
        },
        "tiers": {
            "1": {split_name: {"passed": t1[0], "total": t1[1]}},
            "2": {split_name: {"passed": t2[0], "total": t2[1]}},
            "3": {split_name: {"passed": t3[0], "total": t3[1]}},
        },
    }
    path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    return path


def _make_candidate(repo: Path, wt_root: Path, exp_id: str, content: str) -> tuple[Path, Path]:
    exp_dir = reg.resolve_experiments_dir(repo)
    camp = reg.load_campaign(exp_dir)
    spec_path = wt_root / f"{exp_id}.json"
    reg.save_hypothesis(
        spec_path,
        {
            "id": exp_id,
            "family": "routing",
            "title": f"Exp {exp_id}",
            "rationale": "Test promotion",
            "target_case_ids": ["c1"],
            "approach": f"Approach {exp_id}",
            "write_paths": ["app.txt"],
            "parent_staging_sha": camp["staging_sha"],
        },
    )
    started = runner.start_experiment(spec_path, repo=repo, worktrees_root=wt_root)
    wt = Path(started["worktree"])
    (wt / "app.txt").write_text(content, encoding="utf-8")
    _git(wt, "add", "app.txt")
    _git(wt, "commit", "-m", f"commit {exp_id}")
    return spec_path, wt


def test_promote_increments_holdout_by_one_and_never_calls_gh_without_publish(
    tmp_path: Path,
) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    spec, wt = _make_candidate(repo, wt_root, "exp-01", "v1\n")

    dev_before = _write_report(tmp_path / "db.json", "dev", (13, 13), (8, 19), (5, 14))
    dev_after = _write_report(tmp_path / "da.json", "dev", (13, 13), (10, 19), (5, 14))
    holdout_before = _write_report(tmp_path / "hb.json", "holdout", (6, 6), (2, 6), (2, 6))

    gh_calls: list[list[str]] = []

    def fake_gh(cmd, *args, **kwargs):
        gh_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/org/repo/pull/1\n", stderr="")

    holdout_calls = 0

    def fake_holdout(_wt: Path) -> dict:
        nonlocal holdout_calls
        holdout_calls += 1
        return {
            "splits": {"dev": {"total": 0}, "holdout": {"total": 18}},
            "tiers": {
                "1": {"holdout": {"passed": 6, "total": 6}},
                "2": {"holdout": {"passed": 2, "total": 6}},
                "3": {"holdout": {"passed": 2, "total": 6}},
            },
        }

    res = loop.promote_experiment(
        spec_path=spec,
        worktree=wt,
        dev_before_path=dev_before,
        dev_after_path=dev_after,
        holdout_before_path=holdout_before,
        staging_worktree=staging_wt,
        repo=repo,
        publish=False,
        holdout_evaluator=fake_holdout,
        gh_runner=fake_gh,
    )
    assert res["decision"] == "PROMOTED"
    assert res["holdout_queries_used"] == 1
    assert holdout_calls == 1
    assert gh_calls == []
    assert reg.load_campaign(reg.resolve_experiments_dir(repo))["holdout_queries_used"] == 1


def test_seventh_promote_exits_3_with_holdout_budget_exhausted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    exp_dir = reg.resolve_experiments_dir(repo)
    camp = reg.load_campaign(exp_dir)
    camp["holdout_queries_used"] = 6
    reg.save_campaign(exp_dir, camp)

    spec, wt = _make_candidate(repo, wt_root, "exp-07", "v7\n")
    dev_before = _write_report(tmp_path / "db.json", "dev", (13, 13), (8, 19), (5, 14))
    dev_after = _write_report(tmp_path / "da.json", "dev", (13, 13), (9, 19), (5, 14))
    holdout_before = _write_report(tmp_path / "hb.json", "holdout", (6, 6), (2, 6), (2, 6))

    rc = loop.main([
        "--repo", str(repo),
        "promote",
        "--spec", str(spec),
        "--worktree", str(wt),
        "--staging-worktree", str(staging_wt),
        "--dev-before", str(dev_before),
        "--dev-after", str(dev_after),
        "--holdout-before", str(holdout_before),
    ])
    assert rc == 3
    assert capsys.readouterr().out.strip() == "HOLDOUT_BUDGET_EXHAUSTED"


def test_target_met_from_dev_17_plus_holdout_2_with_zero_extra_queries(
    tmp_path: Path,
) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    spec, wt = _make_candidate(repo, wt_root, "exp-target", "v-target\n")

    dev_before = _write_report(tmp_path / "db.json", "dev", (13, 13), (15, 19), (5, 14))
    dev_after = _write_report(tmp_path / "da.json", "dev", (13, 13), (17, 19), (5, 14))
    holdout_before = _write_report(tmp_path / "hb.json", "holdout", (6, 6), (2, 6), (2, 6))

    holdout_calls = 0

    def fake_holdout(_wt: Path) -> dict:
        nonlocal holdout_calls
        holdout_calls += 1
        return {
            "splits": {"dev": {"total": 0}, "holdout": {"total": 18}},
            "tiers": {
                "1": {"holdout": {"passed": 6, "total": 6}},
                "2": {"holdout": {"passed": 2, "total": 6}},
                "3": {"holdout": {"passed": 2, "total": 6}},
            },
        }

    gh_calls: list[list[str]] = []

    def fake_gh(cmd, *args, **kwargs):
        gh_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/org/repo/pull/42\n", stderr="")

    res = loop.promote_experiment(
        spec_path=spec,
        worktree=wt,
        dev_before_path=dev_before,
        dev_after_path=dev_after,
        holdout_before_path=holdout_before,
        staging_worktree=staging_wt,
        repo=repo,
        publish=True,
        holdout_evaluator=fake_holdout,
        gh_runner=fake_gh,
        push_runner=lambda cmd, *args, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout="", stderr=""),
    )
    assert res["decision"] == "TARGET_MET"
    assert res["tier2_overall"] == 19
    assert holdout_calls == 1
    assert res["holdout_queries_used"] == 1
    # --publish created draft PR and called gh pr ready on TARGET_MET
    assert any(c[:3] == ["gh", "pr", "create"] and "--draft" in c for c in gh_calls)
    assert any(c[:3] == ["gh", "pr", "ready"] for c in gh_calls)


def test_non_staging_head_aborts_before_merge(tmp_path: Path) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    spec, wt = _make_candidate(repo, wt_root, "exp-badhead", "v-bad\n")

    # Checkout a different branch in staging_wt
    _git(staging_wt, "checkout", "-b", "wrong-branch")
    sha_before = _git(staging_wt, "rev-parse", "HEAD")

    dev_before = _write_report(tmp_path / "db.json", "dev", (13, 13), (8, 19), (5, 14))
    dev_after = _write_report(tmp_path / "da.json", "dev", (13, 13), (9, 19), (5, 14))
    holdout_before = _write_report(tmp_path / "hb.json", "holdout", (6, 6), (2, 6), (2, 6))

    with pytest.raises(loop.LoopError, match="exp/staging"):
        loop.promote_experiment(
            spec_path=spec,
            worktree=wt,
            dev_before_path=dev_before,
            dev_after_path=dev_after,
            holdout_before_path=holdout_before,
            staging_worktree=staging_wt,
            repo=repo,
        )
    assert _git(staging_wt, "rev-parse", "HEAD") == sha_before


def test_tier1_dev_drop_prints_rejected_and_does_not_merge(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    spec, wt = _make_candidate(repo, wt_root, "exp-drop", "v-drop\n")
    staging_sha_before = _git(staging_wt, "rev-parse", "HEAD")

    dev_before = _write_report(tmp_path / "db.json", "dev", (13, 13), (8, 19), (5, 14))
    dev_after = _write_report(tmp_path / "da.json", "dev", (12, 13), (12, 19), (5, 14))
    holdout_before = _write_report(tmp_path / "hb.json", "holdout", (6, 6), (2, 6), (2, 6))

    rc = loop.main([
        "--repo", str(repo),
        "promote",
        "--spec", str(spec),
        "--worktree", str(wt),
        "--staging-worktree", str(staging_wt),
        "--dev-before", str(dev_before),
        "--dev-after", str(dev_after),
        "--holdout-before", str(holdout_before),
    ])
    assert rc == 1
    assert capsys.readouterr().out.strip() == "REJECTED"
    assert _git(staging_wt, "rev-parse", "HEAD") == staging_sha_before
    # Did not waste holdout query on a Tier 1 dev drop
    assert reg.load_campaign(reg.resolve_experiments_dir(repo))["holdout_queries_used"] == 0


def _passing_holdout(_wt: Path) -> dict:
    return {
        "splits": {"dev": {"total": 0}, "holdout": {"total": 18}},
        "tiers": {
            "1": {"holdout": {"passed": 6, "total": 6}},
            "2": {"holdout": {"passed": 2, "total": 6}},
            "3": {"holdout": {"passed": 2, "total": 6}},
        },
    }


def test_publish_pushes_staging_before_gh_and_persists_campaign_before_publish(
    tmp_path: Path,
) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    spec, wt = _make_candidate(repo, wt_root, "exp-push", "v-push\n")
    exp_dir = reg.resolve_experiments_dir(repo)

    dev_before = _write_report(tmp_path / "db.json", "dev", (13, 13), (8, 19), (5, 14))
    dev_after = _write_report(tmp_path / "da.json", "dev", (13, 13), (10, 19), (5, 14))
    holdout_before = _write_report(tmp_path / "hb.json", "holdout", (6, 6), (2, 6), (2, 6))

    order: list[str] = []
    campaign_at_publish: dict = {}

    def fake_push(cmd, *args, **kwargs):
        order.append("push")
        assert cmd[:4] == ["git", "-C", str(staging_wt), "push"]
        assert cmd[-3:] == ["-u", "origin", "exp/staging"]
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    def fake_gh(cmd, *args, **kwargs):
        order.append(" ".join(cmd[:3]))
        campaign_at_publish.update(reg.load_campaign(exp_dir))
        return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/org/repo/pull/7\n", stderr="")

    res = loop.promote_experiment(
        spec_path=spec,
        worktree=wt,
        dev_before_path=dev_before,
        dev_after_path=dev_after,
        holdout_before_path=holdout_before,
        staging_worktree=staging_wt,
        repo=repo,
        publish=True,
        holdout_evaluator=_passing_holdout,
        gh_runner=fake_gh,
        push_runner=fake_push,
    )
    assert res["decision"] == "PROMOTED"
    assert order[0] == "push"
    assert order.index("push") < order.index("gh pr create")
    assert campaign_at_publish["iteration"] == 1
    assert campaign_at_publish["holdout_queries_used"] == 1
    assert campaign_at_publish["staging_sha"] == _git(staging_wt, "rev-parse", "HEAD")
    saved = reg.load_campaign(exp_dir)
    assert saved["pr_url"] == "https://github.com/org/repo/pull/7"

    spec2, wt2 = _make_candidate(repo, wt_root, "exp-push-fail", "v-push-fail\n")

    def boom_gh(cmd, *args, **kwargs):
        raise loop.LoopError("simulated gh failure")

    before_fail = reg.load_campaign(exp_dir)
    with pytest.raises(loop.LoopError, match="simulated gh failure"):
        loop.promote_experiment(
            spec_path=spec2,
            worktree=wt2,
            dev_before_path=dev_before,
            dev_after_path=dev_after,
            holdout_before_path=holdout_before,
            staging_worktree=staging_wt,
            repo=repo,
            publish=True,
            holdout_evaluator=_passing_holdout,
            gh_runner=boom_gh,
            push_runner=fake_push,
        )
    after_fail = reg.load_campaign(exp_dir)
    assert after_fail["iteration"] == int(before_fail["iteration"]) + 1
    assert after_fail["holdout_queries_used"] == int(before_fail["holdout_queries_used"]) + 1
    assert after_fail["staging_sha"] == _git(staging_wt, "rev-parse", "HEAD")
    promoted_after_fail = [
        row for row in reg.load_registry(exp_dir)
        if row.get("id") == "exp-push-fail" and row.get("decision") == "promoted"
    ]
    assert len(promoted_after_fail) == 1


def test_stale_holdout_report_is_removed_when_benchmark_crashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    dest = wt / "data" / "experiments" / "holdout_report.json"
    dest.parent.mkdir(parents=True)
    dest.write_text(json.dumps({"stale": True, "splits": {"dev": {"total": 0}}}), encoding="utf-8")

    def crash_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0] if args else [], 1, stdout="", stderr="SyntaxError: boom")

    monkeypatch.setattr(loop.subprocess, "run", crash_run)
    with pytest.raises(loop.LoopError, match="eval-holdout failed to write"):
        loop.eval_holdout(wt, out_path=dest)
    assert not dest.exists()


def test_holdout_report_written_before_nonzero_exit_is_still_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    dest = wt / "holdout_report.json"
    dest.write_text(json.dumps({"stale": True}), encoding="utf-8")
    fresh = {
        "splits": {"dev": {"total": 0}, "holdout": {"total": 18}},
        "tiers": {"1": {"holdout": {"passed": 5, "total": 6}}},
    }

    def write_then_fail(cmd, *args, **kwargs):
        dest.write_text(json.dumps(fresh), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="tier1 failed")

    monkeypatch.setattr(loop.subprocess, "run", write_then_fail)
    report = loop.eval_holdout(wt, out_path=dest)
    assert report["tiers"]["1"]["holdout"]["passed"] == 5
    assert "stale" not in report


def test_rejection_stop_with_publish_marks_existing_draft_pr_ready(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    exp_dir = reg.resolve_experiments_dir(repo)
    camp = reg.load_campaign(exp_dir)
    camp["consecutive_no_promotion"] = 3
    camp["pr_url"] = "https://github.com/org/repo/pull/9"
    reg.save_campaign(exp_dir, camp)

    spec, wt = _make_candidate(repo, wt_root, "exp-stop-reject", "v-stop\n")
    gh_calls: list[list[str]] = []

    def fake_gh(cmd, *args, **kwargs):
        gh_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    out = loop.reject_experiment(
        spec_path=spec,
        reason="dev gate failed",
        repo=repo,
        worktree=wt,
        publish=True,
        staging_worktree=staging_wt,
        gh_runner=fake_gh,
    )
    assert out["decision"] == "REJECTED"
    assert out["stop_reason"] == "CONSECUTIVE_NO_PROMOTION"
    assert any(c[:3] == ["gh", "pr", "edit"] for c in gh_calls)
    assert any(c[:3] == ["gh", "pr", "ready"] for c in gh_calls)

    spec2 = wt_root / "exp-cli-reject.json"
    reg.save_hypothesis(
        spec2,
        {
            "id": "exp-cli-reject",
            "family": "routing",
            "title": "cli reject",
            "rationale": "cli",
            "target_case_ids": ["c1"],
            "approach": "cli reject approach",
            "write_paths": ["app.txt"],
            "parent_staging_sha": camp["staging_sha"],
        },
    )
    rc = loop.main([
        "--repo", str(repo),
        "reject",
        "--spec", str(spec2),
        "--reason", "manual reject",
    ])
    assert rc == 0
    assert "REJECTED" in capsys.readouterr().out

    with pytest.raises(SystemExit) as help_exit:
        loop.main(["reject", "--help"])
    assert help_exit.value.code == 0
    assert "--publish" in capsys.readouterr().out

def test_reject_cli_publish_marks_pr_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, wt_root, staging_wt = _init_repo_and_staging(tmp_path)
    exp_dir = reg.resolve_experiments_dir(repo)
    camp = reg.load_campaign(exp_dir)
    camp["iteration"] = 11
    camp["pr_url"] = "https://github.com/org/repo/pull/11"
    reg.save_campaign(exp_dir, camp)

    spec = wt_root / "exp-cli-publish.json"
    reg.save_hypothesis(
        spec,
        {
            "id": "exp-cli-publish",
            "family": "routing",
            "title": "cli publish reject",
            "rationale": "cli",
            "target_case_ids": ["c1"],
            "approach": "cli publish reject approach",
            "write_paths": ["app.txt"],
            "parent_staging_sha": camp["staging_sha"],
        },
    )
    calls: list[tuple] = []

    def fake_publish(staging, campaign, entries, stop_reason, *, gh_runner=None):
        calls.append((str(staging), stop_reason, campaign.get("pr_url")))
        return campaign.get("pr_url")

    monkeypatch.setattr(loop, "_publish_pr", fake_publish)
    rc = loop.main([
        "--repo", str(repo),
        "--worktrees-root", str(wt_root),
        "reject",
        "--spec", str(spec),
        "--reason", "stop via cli",
        "--staging-worktree", str(staging_wt),
        "--publish",
    ])
    assert rc == 0
    assert len(calls) == 1
    assert calls[0][1] == "MAX_ITERATIONS"
    assert calls[0][2] == "https://github.com/org/repo/pull/11"
