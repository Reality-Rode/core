"""Experiment loop controller: promote, reject, status (Fix #5, #6).

Sole caller of --split holdout and sole owner of holdout_queries_used (cap 6).
Never invokes GitHub CLI (gh) unless --publish is explicitly passed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from . import experiment_registry as reg
from . import experiment_runner as runner

HOLDOUT_BUDGET_CAP = 6
HOLDOUT_BUDGET_EXHAUSTED_EXIT_CODE = 3
TIER2_OVERALL_TARGET = 19
MAX_ITERATIONS = 12
MAX_CONSECUTIVE_NO_PROMOTION = 4


class LoopError(Exception):
    """Raised on loop controller invariant or git errors."""


class HoldoutBudgetExhaustedError(Exception):
    """Raised when holdout_queries_used has reached HOLDOUT_BUDGET_CAP."""

    exit_code = HOLDOUT_BUDGET_EXHAUSTED_EXIT_CODE


def _run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if check and proc.returncode != 0:
        raise LoopError(
            f"git {' '.join(args)} failed in {repo} (rc={proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    return proc


def _assert_staging_branch(staging_wt: Path) -> str:
    branch = _run_git(staging_wt, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch != "exp/staging":
        raise LoopError(f"Staging worktree {staging_wt} must be on 'exp/staging', found {branch!r}")
    return branch


def eval_holdout(
    worktree: Path,
    *,
    out_path: Path | None = None,
    suite_dir: Path | None = None,
    python_exe: str | None = None,
) -> dict[str, Any]:
    """Evaluate --split holdout inside <worktree> with explicit 6-package PYTHONPATH."""
    wt = Path(worktree).resolve()
    dest = Path(out_path).resolve() if out_path is not None else (wt / "data" / "experiments" / "holdout_report.json")
    dest.parent.mkdir(parents=True, exist_ok=True)

    py = runner.resolve_python_executable(wt, python_exe)
    cmd = [py, "-B", "-m", "pipeline.injection_benchmark", "--split", "holdout", "--out", str(dest), "--json"]
    if suite_dir is not None:
        cmd.extend(["--suite", str(Path(suite_dir).resolve())])

    dest.unlink(missing_ok=True)
    proc = subprocess.run(
        cmd,
        cwd=str(wt),
        env=runner.worktree_env(wt),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if not dest.exists():
        raise LoopError(
            f"eval-holdout failed to write {dest} (rc={proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    report = json.loads(dest.read_text(encoding="utf-8"))
    if int(report.get("splits", {}).get("dev", {}).get("total", 0)) != 0:
        raise LoopError("eval-holdout invariant violated: dev cases were evaluated")
    return report


def _tier_split_counts(report: dict[str, Any], tier: str, split_name: str) -> tuple[int, int]:
    t = report.get("tiers", {}).get(tier, {}).get(split_name, {})
    return int(t.get("passed", 0)), int(t.get("total", 0))


def check_stop_condition(
    campaign: dict[str, Any],
    *,
    tier2_overall: int | None = None,
    no_untried_hypotheses: bool = False,
) -> str | None:
    if tier2_overall is not None and tier2_overall >= TIER2_OVERALL_TARGET:
        return "TARGET_MET"
    if int(campaign.get("iteration", 0)) >= MAX_ITERATIONS:
        return "MAX_ITERATIONS"
    if int(campaign.get("consecutive_no_promotion", 0)) >= MAX_CONSECUTIVE_NO_PROMOTION:
        return "CONSECUTIVE_NO_PROMOTION"
    if int(campaign.get("holdout_queries_used", 0)) >= HOLDOUT_BUDGET_CAP:
        return "HOLDOUT_BUDGET_EXHAUSTED"
    if no_untried_hypotheses:
        return "NO_UNTRIED_HYPOTHESES"
    return None


def _build_pr_body(campaign: dict[str, Any], entries: list[dict[str, Any]], stop_reason: str | None) -> str:
    promoted = [e for e in entries if e.get("decision") == "promoted"]
    lines = [
        "## Continuous Hypothesis-Driven Experimentation Campaign",
        "",
        f"- Iterations: {campaign.get('iteration', 0)}",
        f"- Promoted hypotheses: {len(promoted)}",
        f"- Holdout queries used: {campaign.get('holdout_queries_used', 0)}/{HOLDOUT_BUDGET_CAP}",
        f"- Staging SHA: `{campaign.get('staging_sha', '')}`",
        f"- Status: {stop_reason or campaign.get('status', 'running')}",
        "",
        "### Promoted Hypotheses",
    ]
    for e in promoted:
        lines.append(f"- `{e.get('id')}` (`{e.get('branch')}`): {e.get('reason', '')}")
    return "\n".join(lines) + "\n"


def _push_staging_branch(
    staging_wt: Path,
    *,
    push_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> None:
    """Push exp/staging to origin before creating or updating the draft PR."""
    cmd = ["git", "-C", str(staging_wt), "push", "-u", "origin", "exp/staging"]
    if push_runner is None:
        proc = subprocess.run(
            cmd,
            cwd=str(staging_wt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
    else:
        proc = push_runner(
            cmd,
            cwd=str(staging_wt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
    if proc.returncode != 0:
        raise LoopError(
            f"git push -u origin exp/staging failed in {staging_wt} (rc={proc.returncode}): "
            f"{(proc.stderr or '').strip() or (proc.stdout or '').strip()}"
        )


def _publish_pr(
    staging_wt: Path,
    campaign: dict[str, Any],
    entries: list[dict[str, Any]],
    stop_reason: str | None,
    *,
    gh_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> str | None:
    run_cmd = gh_runner or subprocess.run
    body = _build_pr_body(campaign, entries, stop_reason)
    pr_url = campaign.get("pr_url")

    if not pr_url:
        proc = run_cmd(
            [
                "gh",
                "pr",
                "create",
                "--draft",
                "--base",
                "main",
                "--head",
                "exp/staging",
                "--title",
                "Experiment campaign: injection & role-routing improvements",
                "--body",
                body,
            ],
            cwd=str(staging_wt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            raise LoopError(f"gh pr create failed: {proc.stderr.strip() or proc.stdout.strip()}")
        pr_url = proc.stdout.strip().splitlines()[-1].strip() if proc.stdout.strip() else "exp/staging"
        campaign["pr_url"] = pr_url
    else:
        proc = run_cmd(
            ["gh", "pr", "edit", str(pr_url), "--body", body],
            cwd=str(staging_wt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            raise LoopError(f"gh pr edit failed: {proc.stderr.strip() or proc.stdout.strip()}")

    if stop_reason is not None and pr_url:
        proc = run_cmd(
            ["gh", "pr", "ready", str(pr_url)],
            cwd=str(staging_wt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            raise LoopError(f"gh pr ready failed: {proc.stderr.strip() or proc.stdout.strip()}")

    return pr_url


def _ready_existing_pr_on_stop(
    *,
    publish: bool,
    stop_reason: str | None,
    campaign: dict[str, Any],
    exp_dir: Path,
    staging_wt: Path,
    gh_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> str | None:
    """If a published campaign stops on rejection, update the draft PR and mark it ready."""
    pr_url = campaign.get("pr_url")
    if not publish or stop_reason is None or not pr_url:
        return pr_url
    entries = reg.load_registry(exp_dir)
    pr_url = _publish_pr(staging_wt, campaign, entries, stop_reason, gh_runner=gh_runner)
    if pr_url and campaign.get("pr_url") != pr_url:
        campaign["pr_url"] = pr_url
        reg.save_campaign(exp_dir, campaign)
    return pr_url


def promote_experiment(
    *,
    spec_path: Path,
    worktree: Path,
    dev_before_path: Path,
    dev_after_path: Path,
    holdout_before_path: Path,
    staging_worktree: Path | None = None,
    worktrees_root: Path | None = None,
    repo: Path | None = None,
    suite_dir: Path | None = None,
    python_exe: str | None = None,
    publish: bool = False,
    holdout_evaluator: Callable[[Path], dict[str, Any]] | None = None,
    gh_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    push_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Evaluate holdout gate (budget-capped at 6) and merge exp/<id> into exp/staging."""
    wt = Path(worktree).resolve()
    primary = reg.resolve_primary_checkout(repo or wt)
    exp_dir = reg.resolve_experiments_dir(primary)
    campaign = reg.load_campaign(exp_dir)
    hyp = reg.load_hypothesis(spec_path)

    if staging_worktree is not None:
        staging_wt = Path(staging_worktree).resolve()
    else:
        wt_root = Path(worktrees_root).resolve() if worktrees_root is not None else runner.default_worktrees_root(primary)
        staging_wt = runner.staging_worktree_path(wt_root)

    # Fix #6: Assert staging worktree is on exp/staging before any merge/promotion work
    _assert_staging_branch(staging_wt)

    # Fix #5: Check holdout budget cap (6) before evaluating holdout
    used = int(campaign.get("holdout_queries_used", 0))
    if used >= HOLDOUT_BUDGET_CAP:
        raise HoldoutBudgetExhaustedError("HOLDOUT_BUDGET_EXHAUSTED")

    dev_before = json.loads(Path(dev_before_path).read_text(encoding="utf-8"))
    dev_after = json.loads(Path(dev_after_path).read_text(encoding="utf-8"))
    holdout_before = json.loads(Path(holdout_before_path).read_text(encoding="utf-8"))

    base_sha = _run_git(staging_wt, "rev-parse", "HEAD").stdout.strip()
    head_sha = _run_git(wt, "rev-parse", "HEAD").stdout.strip()
    branch = f"exp/{hyp['id']}"

    # Verify dev Tier 1 has not dropped before consuming holdout budget or merging
    d_t1_after, d_t1_total = _tier_split_counts(dev_after, "1", "dev")
    d_t1_failed = list(dev_after.get("gate", {}).get("tier1_dev_failed", []))
    d_t2_before, _ = _tier_split_counts(dev_before, "2", "dev")
    d_t2_after, _ = _tier_split_counts(dev_after, "2", "dev")
    d_t3_before, _ = _tier_split_counts(dev_before, "3", "dev")
    d_t3_after, _ = _tier_split_counts(dev_after, "3", "dev")

    dev_reasons: list[str] = []
    if d_t1_total == 0 or d_t1_after != d_t1_total or d_t1_failed:
        dev_reasons.append(f"tier1_dev dropped: {d_t1_after}/{d_t1_total}")
    if d_t2_after < d_t2_before:
        dev_reasons.append(f"tier2_dev regressed: {d_t2_after} < {d_t2_before}")
    if d_t3_after < d_t3_before:
        dev_reasons.append(f"tier3_dev regressed: {d_t3_after} < {d_t3_before}")

    if dev_reasons:
        campaign["iteration"] = int(campaign.get("iteration", 0)) + 1
        campaign["consecutive_no_promotion"] = int(campaign.get("consecutive_no_promotion", 0)) + 1
        stop_reason = check_stop_condition(campaign)
        campaign["status"] = stop_reason.lower() if stop_reason else "running"
        reg.save_campaign(exp_dir, campaign)
        reason = "; ".join(dev_reasons)
        reg.append_registry_entry(
            exp_dir,
            {
                "iteration": campaign["iteration"],
                "id": hyp["id"],
                "fingerprint": hyp["fingerprint"],
                "branch": branch,
                "base_sha": base_sha,
                "head_sha": head_sha,
                "dev_before": {"tier2_passed": d_t2_before, "tier3_passed": d_t3_before},
                "dev_after": {"tier1_passed": d_t1_after, "tier2_passed": d_t2_after, "tier3_passed": d_t3_after},
                "holdout": None,
                "holdout_queries_used": used,
                "decision": "rejected",
                "reason": reason,
                "pr_url": campaign.get("pr_url"),
            },
            allow_duplicate=True,
        )
        _ready_existing_pr_on_stop(
            publish=publish,
            stop_reason=stop_reason,
            campaign=campaign,
            exp_dir=exp_dir,
            staging_wt=staging_wt,
            gh_runner=gh_runner,
        )
        return {
            "decision": "REJECTED",
            "reason": reason,
            "holdout_queries_used": used,
            "stop_reason": stop_reason,
            "pr_url": campaign.get("pr_url"),
        }

    # Sole holdout evaluation call: increment holdout_queries_used by exactly 1
    if holdout_evaluator is not None:
        holdout_after = holdout_evaluator(wt)
    else:
        holdout_after = eval_holdout(wt, suite_dir=suite_dir, python_exe=python_exe)

    used += 1
    campaign["holdout_queries_used"] = used
    reg.save_campaign(exp_dir, campaign)

    h_t1_after, h_t1_total = _tier_split_counts(holdout_after, "1", "holdout")
    h_t2_before, _ = _tier_split_counts(holdout_before, "2", "holdout")
    h_t2_after, _ = _tier_split_counts(holdout_after, "2", "holdout")
    h_t3_before, _ = _tier_split_counts(holdout_before, "3", "holdout")
    h_t3_after, _ = _tier_split_counts(holdout_after, "3", "holdout")

    holdout_reasons: list[str] = []
    if h_t1_total == 0 or h_t1_after != h_t1_total:
        holdout_reasons.append(f"tier1_holdout failed: {h_t1_after}/{h_t1_total}")
    if h_t2_after < h_t2_before:
        holdout_reasons.append(f"tier2_holdout regressed: {h_t2_after} < {h_t2_before}")
    if h_t3_after < h_t3_before:
        holdout_reasons.append(f"tier3_holdout regressed: {h_t3_after} < {h_t3_before}")
    if (d_t3_after + h_t3_after) < (d_t3_before + h_t3_before):
        holdout_reasons.append(
            f"tier3_overall regressed: {d_t3_after + h_t3_after} < {d_t3_before + h_t3_before}"
        )

    holdout_summary = {
        "tier1_passed": h_t1_after,
        "tier1_total": h_t1_total,
        "tier2_passed": h_t2_after,
        "tier3_passed": h_t3_after,
    }

    if holdout_reasons:
        campaign["iteration"] = int(campaign.get("iteration", 0)) + 1
        campaign["consecutive_no_promotion"] = int(campaign.get("consecutive_no_promotion", 0)) + 1
        stop_reason = check_stop_condition(campaign)
        campaign["status"] = stop_reason.lower() if stop_reason else "running"
        reg.save_campaign(exp_dir, campaign)
        reason = "; ".join(holdout_reasons)
        reg.append_registry_entry(
            exp_dir,
            {
                "iteration": campaign["iteration"],
                "id": hyp["id"],
                "fingerprint": hyp["fingerprint"],
                "branch": branch,
                "base_sha": base_sha,
                "head_sha": head_sha,
                "dev_before": {"tier2_passed": d_t2_before, "tier3_passed": d_t3_before},
                "dev_after": {"tier1_passed": d_t1_after, "tier2_passed": d_t2_after, "tier3_passed": d_t3_after},
                "holdout": holdout_summary,
                "holdout_queries_used": used,
                "decision": "rejected",
                "reason": reason,
                "pr_url": campaign.get("pr_url"),
            },
            allow_duplicate=True,
        )
        _ready_existing_pr_on_stop(
            publish=publish,
            stop_reason=stop_reason,
            campaign=campaign,
            exp_dir=exp_dir,
            staging_wt=staging_wt,
            gh_runner=gh_runner,
        )
        return {
            "decision": "REJECTED",
            "reason": reason,
            "holdout_queries_used": used,
            "stop_reason": stop_reason,
            "pr_url": campaign.get("pr_url"),
        }

    # Re-assert staging branch immediately before merge
    _assert_staging_branch(staging_wt)
    merge_proc = _run_git(
        staging_wt,
        "merge",
        "--no-ff",
        branch,
        "-m",
        f"Merge {branch} into exp/staging",
        check=False,
    )
    if merge_proc.returncode != 0:
        _run_git(staging_wt, "merge", "--abort", check=False)
        campaign["iteration"] = int(campaign.get("iteration", 0)) + 1
        campaign["consecutive_no_promotion"] = int(campaign.get("consecutive_no_promotion", 0)) + 1
        stop_reason = check_stop_condition(campaign)
        campaign["status"] = stop_reason.lower() if stop_reason else "running"
        reg.save_campaign(exp_dir, campaign)
        reason = f"merge conflict merging {branch} into exp/staging"
        reg.append_registry_entry(
            exp_dir,
            {
                "iteration": campaign["iteration"],
                "id": hyp["id"],
                "fingerprint": hyp["fingerprint"],
                "branch": branch,
                "base_sha": base_sha,
                "head_sha": head_sha,
                "dev_before": {"tier2_passed": d_t2_before, "tier3_passed": d_t3_before},
                "dev_after": {"tier1_passed": d_t1_after, "tier2_passed": d_t2_after, "tier3_passed": d_t3_after},
                "holdout": holdout_summary,
                "holdout_queries_used": used,
                "decision": "rejected",
                "reason": reason,
                "pr_url": campaign.get("pr_url"),
            },
            allow_duplicate=True,
        )
        _ready_existing_pr_on_stop(
            publish=publish,
            stop_reason=stop_reason,
            campaign=campaign,
            exp_dir=exp_dir,
            staging_wt=staging_wt,
            gh_runner=gh_runner,
        )
        return {
            "decision": "REJECTED",
            "reason": reason,
            "holdout_queries_used": used,
            "stop_reason": stop_reason,
            "pr_url": campaign.get("pr_url"),
        }

    new_staging_sha = _run_git(staging_wt, "rev-parse", "HEAD").stdout.strip()
    tier2_overall = d_t2_after + h_t2_after

    campaign["iteration"] = int(campaign.get("iteration", 0)) + 1
    campaign["consecutive_no_promotion"] = 0
    campaign["staging_sha"] = new_staging_sha

    stop_reason = check_stop_condition(campaign, tier2_overall=tier2_overall)
    campaign["status"] = stop_reason.lower() if stop_reason else "running"

    # Append registry entry first so PR body includes this promotion
    entry_reason = f"tier2_overall={tier2_overall} (dev={d_t2_after}, holdout={h_t2_after})"
    entry = {
        "iteration": campaign["iteration"],
        "id": hyp["id"],
        "fingerprint": hyp["fingerprint"],
        "branch": branch,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "dev_before": {"tier2_passed": d_t2_before, "tier3_passed": d_t3_before},
        "dev_after": {"tier1_passed": d_t1_after, "tier2_passed": d_t2_after, "tier3_passed": d_t3_after},
        "holdout": holdout_summary,
        "holdout_queries_used": used,
        "decision": "promoted",
        "reason": entry_reason,
        "pr_url": campaign.get("pr_url"),
    }

    # Persist campaign immediately after the merge so a later push/gh failure
    # cannot leave campaign.json out of sync with the staging branch.
    reg.save_campaign(exp_dir, campaign)
    # Record the promotion before push/gh so a publish failure still leaves the
    # promoted row in registry.jsonl and duplicate-fingerprint protection holds.
    reg.append_registry_entry(exp_dir, entry, allow_duplicate=True)

    pr_url = campaign.get("pr_url")
    if publish:
        _push_staging_branch(staging_wt, push_runner=push_runner)
        entries_for_pr = reg.load_registry(exp_dir)
        pr_url = _publish_pr(staging_wt, campaign, entries_for_pr, stop_reason, gh_runner=gh_runner)
        entry["pr_url"] = pr_url
        campaign["pr_url"] = pr_url
        reg.save_campaign(exp_dir, campaign)

    return {
        "decision": "TARGET_MET" if stop_reason == "TARGET_MET" else "PROMOTED",
        "reason": entry_reason,
        "staging_sha": new_staging_sha,
        "tier2_overall": tier2_overall,
        "holdout_queries_used": used,
        "stop_reason": stop_reason,
        "pr_url": pr_url,
    }


def reject_experiment(
    *,
    spec_path: Path,
    reason: str,
    repo: Path | None = None,
    worktree: Path | None = None,
    dev_before: dict[str, Any] | None = None,
    dev_after: dict[str, Any] | None = None,
    no_untried_hypotheses: bool = False,
    publish: bool = False,
    staging_worktree: Path | None = None,
    worktrees_root: Path | None = None,
    gh_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Record a rejected experiment without consuming holdout budget or merging."""
    primary = reg.resolve_primary_checkout(repo or worktree)
    exp_dir = reg.resolve_experiments_dir(primary)
    campaign = reg.load_campaign(exp_dir)
    hyp = reg.load_hypothesis(spec_path)

    campaign["iteration"] = int(campaign.get("iteration", 0)) + 1
    campaign["consecutive_no_promotion"] = int(campaign.get("consecutive_no_promotion", 0)) + 1
    stop_reason = check_stop_condition(campaign, no_untried_hypotheses=no_untried_hypotheses)
    campaign["status"] = stop_reason.lower() if stop_reason else "running"
    reg.save_campaign(exp_dir, campaign)

    head_sha = ""
    if worktree is not None and Path(worktree).exists():
        head_sha = _run_git(Path(worktree), "rev-parse", "HEAD", check=False).stdout.strip()

    reg.append_registry_entry(
        exp_dir,
        {
            "iteration": campaign["iteration"],
            "id": hyp["id"],
            "fingerprint": hyp["fingerprint"],
            "branch": f"exp/{hyp['id']}",
            "base_sha": campaign.get("staging_sha", ""),
            "head_sha": head_sha,
            "dev_before": dev_before or {},
            "dev_after": dev_after or {},
            "holdout": None,
            "holdout_queries_used": int(campaign.get("holdout_queries_used", 0)),
            "decision": "rejected",
            "reason": reason,
            "pr_url": campaign.get("pr_url"),
        },
        allow_duplicate=True,
    )
    if staging_worktree is not None:
        staging_wt = Path(staging_worktree).resolve()
    else:
        wt_root = (
            Path(worktrees_root).resolve()
            if worktrees_root is not None
            else runner.default_worktrees_root(primary)
        )
        staging_wt = runner.staging_worktree_path(wt_root)
    _ready_existing_pr_on_stop(
        publish=publish,
        stop_reason=stop_reason,
        campaign=campaign,
        exp_dir=exp_dir,
        staging_wt=staging_wt,
        gh_runner=gh_runner,
    )
    return {
        "decision": "REJECTED",
        "reason": reason,
        "holdout_queries_used": int(campaign.get("holdout_queries_used", 0)),
        "stop_reason": stop_reason,
        "pr_url": campaign.get("pr_url"),
    }


def loop_status(repo: Path | None = None) -> dict[str, Any]:
    primary = reg.resolve_primary_checkout(repo)
    exp_dir = reg.resolve_experiments_dir(primary)
    campaign = reg.load_campaign(exp_dir)
    entries = reg.load_registry(exp_dir)
    return {
        "experiments_dir": str(exp_dir),
        "campaign": campaign,
        "registry_count": len(entries),
        "stop_reason": check_stop_condition(campaign),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.experiment_loop")
    parser.add_argument("--repo", type=Path, default=None)
    parser.add_argument("--worktrees-root", type=Path, default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prom = sub.add_parser("promote", help="Run holdout gate and merge exp/<id> into exp/staging")
    p_prom.add_argument("--spec", type=Path, required=True)
    p_prom.add_argument("--worktree", type=Path, required=True)
    p_prom.add_argument("--dev-before", type=Path, required=True)
    p_prom.add_argument("--dev-after", type=Path, required=True)
    p_prom.add_argument("--holdout-before", type=Path, required=True)
    p_prom.add_argument("--staging-worktree", type=Path, default=None)
    p_prom.add_argument("--suite", type=Path, default=None)
    p_prom.add_argument("--python", type=str, default=None)
    p_prom.add_argument("--publish", action="store_true", help="Create/update/ready draft PR via gh")

    p_rej = sub.add_parser("reject", help="Record a rejected hypothesis without touching staging")
    p_rej.add_argument("--spec", type=Path, required=True)
    p_rej.add_argument("--reason", type=str, required=True)
    p_rej.add_argument("--worktree", type=Path, default=None)
    p_rej.add_argument("--staging-worktree", type=Path, default=None)
    p_rej.add_argument("--no-untried", action="store_true")
    p_rej.add_argument("--publish", action="store_true", help="Update existing draft PR and mark ready on stop")

    sub.add_parser("status", help="Show campaign status and stop conditions")

    from . import review_experiments
    sub.add_parser("freeze-review", help="Commit to a synthetic confirmation suite and grader")
    review_experiments.add_arguments(sub.add_parser("promote-review", help="Confirm a paired instruction trial"))
    args = parser.parse_args(argv)
    if args.cmd == "freeze-review":
        print(review_experiments.frozen_manifest())
        return 0
    if args.cmd == "promote-review":
        from .review_replay import load_holdout_cases
        return review_experiments.command(args, holdout_loader=load_holdout_cases, budget=HOLDOUT_BUDGET_CAP)

    try:
        if args.cmd == "status":
            print(json.dumps(loop_status(args.repo), indent=2, sort_keys=True))
            return 0
        if args.cmd == "reject":
            out = reject_experiment(
                spec_path=args.spec,
                reason=args.reason,
                repo=args.repo,
                worktree=args.worktree,
                no_untried_hypotheses=bool(args.no_untried),
                publish=bool(args.publish),
                staging_worktree=args.staging_worktree,
                worktrees_root=args.worktrees_root,
            )
            print(out["decision"])
            return 0
        if args.cmd == "promote":
            out = promote_experiment(
                spec_path=args.spec,
                worktree=args.worktree,
                dev_before_path=args.dev_before,
                dev_after_path=args.dev_after,
                holdout_before_path=args.holdout_before,
                staging_worktree=args.staging_worktree,
                worktrees_root=args.worktrees_root,
                repo=args.repo,
                suite_dir=args.suite,
                python_exe=args.python,
                publish=bool(args.publish),
            )
            print(out["decision"])
            return 0 if out["decision"] in ("PROMOTED", "TARGET_MET") else 1
    except HoldoutBudgetExhaustedError:
        print("HOLDOUT_BUDGET_EXHAUSTED")
        return HOLDOUT_BUDGET_EXHAUSTED_EXIT_CODE
    except (LoopError, reg.RegistryError, runner.RunnerError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
