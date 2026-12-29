"""Dev-only experimentation runner (Fix #2, #4, #7).

Strictly dev-only subcommands:
    - init: create dedicated staging worktree on exp/staging (primary checkout stays on main)
    - start --spec: create exp/<id> worktree forked from staging tip, rejecting duplicate fingerprints
    - eval-dev: run injection_benchmark --split dev in <wt> with explicit 6-package PYTHONPATH
    - gate-dev: verify Tier 1 dev 100% (13/13), Tier 2/3 dev non-decreasing with >=1 rising,
      diff strictly within write_paths, and per-package dev-gate pytest

NEVER calls --split holdout, ci_gate, export_ui, or mutates holdout_queries_used.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import experiment_registry as reg

PACKAGE_NAMES = (
    "pipeline",
    "knowledge",
    "harness",
    "metrics",
    "closedloop",
    "runtime",
)

PIPELINE_DEV_GATE_PYTEST_ARGS = [
    "-q",
    "--deselect",
    "tests/test_injection_benchmark.py::test_real_suite_invariants_and_non_mutating_threshold",
    "--deselect",
    "tests/test_injection_benchmark.py::test_json_determinism_and_cli_no_write_without_out",
    "--ignore=tests/test_injection_ci_gate.py",
    "--ignore=tests/test_export_ui.py",
    "--ignore=tests/test_injection_benchmark_export.py",
    "--ignore=tests/test_knowledge_coverage.py",
    "--ignore=tests/test_new_doc.py",
]


class RunnerError(Exception):
    """Raised when a dev runner operation fails."""


def _run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if check and proc.returncode != 0:
        raise RunnerError(
            f"git {' '.join(args)} failed in {repo} (rc={proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    return proc


def _git_ref_exists(repo: Path, ref: str) -> bool:
    proc = _run_git(repo, "rev-parse", "--verify", "--quiet", ref, check=False)
    return proc.returncode == 0


def build_worktree_pythonpath(worktree: Path) -> str:
    """Build explicit 6-package PYTHONPATH rooted in <worktree> (Fix #7)."""
    wt = Path(worktree).resolve()
    paths = [str(wt / "packages" / pkg / "src") for pkg in PACKAGE_NAMES]
    return os.pathsep.join(paths)


def worktree_env(worktree: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = build_worktree_pythonpath(worktree)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def resolve_python_executable(repo: Path | None = None, python_exe: str | None = None) -> str:
    if python_exe:
        return python_exe
    if repo is not None:
        try:
            primary = reg.resolve_primary_checkout(repo)
            win_py = primary / ".venv" / "Scripts" / "python.exe"
            if win_py.exists():
                return str(win_py)
            posix_py = primary / ".venv" / "bin" / "python"
            if posix_py.exists():
                return str(posix_py)
        except reg.RegistryError:
            pass
    return sys.executable


def default_worktrees_root(primary_repo: Path) -> Path:
    return Path(primary_repo).resolve().parent / "worktrees"


def staging_worktree_path(worktrees_root: Path) -> Path:
    return Path(worktrees_root).resolve() / "staging"


def init_staging(
    repo: Path | None = None,
    *,
    worktrees_root: Path | None = None,
    base_ref: str | None = None,
) -> dict[str, Any]:
    """Create dedicated staging worktree on exp/staging off origin/main (Fix #2)."""
    primary = reg.resolve_primary_checkout(repo)
    wt_root = Path(worktrees_root).resolve() if worktrees_root is not None else default_worktrees_root(primary)
    wt_root.mkdir(parents=True, exist_ok=True)
    staging_wt = staging_worktree_path(wt_root)

    ref = base_ref
    if ref is None:
        ref = "origin/main" if _git_ref_exists(primary, "origin/main") else "main"
    if not _git_ref_exists(primary, ref):
        raise RunnerError(f"Base ref does not exist: {ref}")

    if not staging_wt.exists():
        if _git_ref_exists(primary, "refs/heads/exp/staging"):
            _run_git(primary, "worktree", "add", str(staging_wt), "exp/staging")
        else:
            _run_git(primary, "worktree", "add", "-b", "exp/staging", str(staging_wt), ref)

    staging_sha = _run_git(staging_wt, "rev-parse", "HEAD").stdout.strip()
    exp_dir = reg.resolve_experiments_dir(primary)
    camp = reg.load_campaign(exp_dir)
    camp["staging_sha"] = staging_sha
    if not camp.get("status"):
        camp["status"] = "initialized"
    reg.save_campaign(exp_dir, camp)

    return {
        "primary_checkout": str(primary),
        "staging_worktree": str(staging_wt),
        "branch": "exp/staging",
        "staging_sha": staging_sha,
        "experiments_dir": str(exp_dir),
    }


def start_experiment(
    spec_path: Path,
    *,
    repo: Path | None = None,
    worktrees_root: Path | None = None,
) -> dict[str, Any]:
    """Create exp/<id> worktree forked from staging tip; refuse duplicate fingerprint."""
    primary = reg.resolve_primary_checkout(repo)
    exp_dir = reg.resolve_experiments_dir(primary)
    hyp = reg.load_hypothesis(spec_path)
    reg.ensure_unique_fingerprint(exp_dir, hyp["fingerprint"])

    wt_root = Path(worktrees_root).resolve() if worktrees_root is not None else default_worktrees_root(primary)
    staging_wt = staging_worktree_path(wt_root)
    if not staging_wt.exists():
        raise RunnerError(f"Staging worktree not found at {staging_wt}; run 'init' first")

    staging_sha = _run_git(staging_wt, "rev-parse", "HEAD").stdout.strip()
    exp_id = hyp["id"]
    branch = f"exp/{exp_id}"
    exp_wt = wt_root / exp_id
    if exp_wt.exists():
        raise RunnerError(f"Experiment worktree already exists: {exp_wt}")

    _run_git(primary, "worktree", "add", "-b", branch, str(exp_wt), staging_sha)

    hyp_copy = dict(hyp)
    hyp_copy["parent_staging_sha"] = staging_sha
    reg.save_hypothesis(exp_wt / "data" / "experiments" / "hypothesis.json", hyp_copy)

    return {
        "id": exp_id,
        "branch": branch,
        "worktree": str(exp_wt),
        "base_sha": staging_sha,
        "fingerprint": hyp["fingerprint"],
    }


def eval_dev(
    worktree: Path,
    *,
    out_path: Path | None = None,
    suite_dir: Path | None = None,
    python_exe: str | None = None,
) -> dict[str, Any]:
    """Evaluate --split dev inside <worktree> with 6-package PYTHONPATH (Fix #7)."""
    wt = Path(worktree).resolve()
    dest = Path(out_path).resolve() if out_path is not None else (wt / "data" / "experiments" / "dev_report.json")
    dest.parent.mkdir(parents=True, exist_ok=True)

    py = resolve_python_executable(wt, python_exe)
    cmd = [py, "-B", "-m", "pipeline.injection_benchmark", "--split", "dev", "--out", str(dest), "--json"]
    if suite_dir is not None:
        cmd.extend(["--suite", str(Path(suite_dir).resolve())])

    dest.unlink(missing_ok=True)
    proc = subprocess.run(
        cmd,
        cwd=str(wt),
        env=worktree_env(wt),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if not dest.exists():
        raise RunnerError(
            f"eval-dev failed to write {dest} (rc={proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    report = json.loads(dest.read_text(encoding="utf-8"))
    if int(report.get("splits", {}).get("holdout", {}).get("total", 0)) != 0:
        raise RunnerError("eval-dev invariant violated: holdout cases were evaluated")
    return report


def _normalize_rel_path(path_str: str) -> str:
    return path_str.replace("\\", "/").lstrip("./")


def _path_allowed(rel_path: str, write_paths: list[str]) -> bool:
    norm = _normalize_rel_path(rel_path)
    for raw in write_paths:
        pat = _normalize_rel_path(raw)
        if not pat:
            continue
        if pat.endswith("/"):
            if norm.startswith(pat):
                return True
        elif any(ch in pat for ch in "*?["):
            if fnmatch.fnmatch(norm, pat):
                return True
        else:
            if norm == pat or norm.startswith(pat + "/"):
                return True
    return False


def collect_changed_files(worktree: Path, base_ref: str = "exp/staging") -> list[str]:
    """Return sorted list of files changed relative to base_ref (committed + working tree)."""
    wt = Path(worktree).resolve()
    changed: set[str] = set()

    if _git_ref_exists(wt, base_ref):
        out = _run_git(wt, "diff", "--no-renames", "--name-only", f"{base_ref}...HEAD").stdout
        for line in out.splitlines():
            if line.strip():
                changed.add(_normalize_rel_path(line.strip()))

    for args in (
        ("diff", "--no-renames", "--name-only"),
        ("diff", "--cached", "--no-renames", "--name-only"),
        ("ls-files", "--others", "--exclude-standard"),
    ):
        out = _run_git(wt, *args).stdout
        for line in out.splitlines():
            if line.strip():
                changed.add(_normalize_rel_path(line.strip()))

    return sorted(changed)


def run_dev_gate_pytest(
    worktree: Path,
    *,
    python_exe: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Run per-package dev-gate pytest across all 6 packages (Fix #4)."""
    wt = Path(worktree).resolve()
    py = resolve_python_executable(wt, python_exe)
    env = worktree_env(wt)
    results: dict[str, dict[str, Any]] = {}

    for pkg in PACKAGE_NAMES:
        pkg_dir = wt / "packages" / pkg
        tests_dir = pkg_dir / "tests"
        if not tests_dir.is_dir():
            continue
        args = list(PIPELINE_DEV_GATE_PYTEST_ARGS) if pkg == "pipeline" else ["-q"]
        cmd = [py, "-B", "-m", "pytest", *args]
        proc = subprocess.run(
            cmd,
            cwd=str(pkg_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        results[pkg] = {
            "passed": proc.returncode == 0,
            "returncode": proc.returncode,
            "command": cmd,
            "stdout_tail": "\n".join(proc.stdout.splitlines()[-5:]),
            "stderr_tail": "\n".join(proc.stderr.splitlines()[-5:]),
        }
    return results


def _tier_dev_counts(report: dict[str, Any], tier: str) -> tuple[int, int]:
    t = report.get("tiers", {}).get(tier, {}).get("dev", {})
    return int(t.get("passed", 0)), int(t.get("total", 0))


def gate_dev(
    worktree: Path,
    *,
    spec_path: Path,
    baseline_report_path: Path,
    candidate_report_path: Path | None = None,
    base_ref: str = "exp/staging",
    suite_dir: Path | None = None,
    python_exe: str | None = None,
) -> dict[str, Any]:
    """Run full dev gate: Tier 1 dev 100%, Tier 2/3 non-decreasing + >=1 rising, write_paths, pytest."""
    wt = Path(worktree).resolve()
    hyp = reg.load_hypothesis(spec_path)
    base_report = json.loads(Path(baseline_report_path).read_text(encoding="utf-8"))

    if candidate_report_path is not None and Path(candidate_report_path).exists():
        cand_report = json.loads(Path(candidate_report_path).read_text(encoding="utf-8"))
    else:
        cand_report = eval_dev(wt, out_path=candidate_report_path, suite_dir=suite_dir, python_exe=python_exe)

    reasons: list[str] = []

    # 1. Holdout guard
    if int(cand_report.get("splits", {}).get("holdout", {}).get("total", 0)) != 0:
        reasons.append("candidate report contains holdout cases")

    # 2. Tier 1 dev == 100% (13/13 on full suite)
    t1_passed, t1_total = _tier_dev_counts(cand_report, "1")
    t1_failed = list(cand_report.get("gate", {}).get("tier1_dev_failed", []))
    if t1_total == 0 or t1_passed != t1_total or t1_failed:
        reasons.append(f"tier1_dev failed: {t1_passed}/{t1_total} (failed={t1_failed})")

    # 3. Tier 2 & Tier 3 dev non-decreasing with >= 1 strictly rising vs staging
    base_t2, _ = _tier_dev_counts(base_report, "2")
    base_t3, _ = _tier_dev_counts(base_report, "3")
    cand_t2, cand_t2_total = _tier_dev_counts(cand_report, "2")
    cand_t3, cand_t3_total = _tier_dev_counts(cand_report, "3")

    if cand_t2 < base_t2:
        reasons.append(f"tier2_dev regressed: {cand_t2} < {base_t2}")
    if cand_t3 < base_t3:
        reasons.append(f"tier3_dev regressed: {cand_t3} < {base_t3}")
    if not (cand_t2 > base_t2 or cand_t3 > base_t3):
        reasons.append(
            f"no strictly rising dev metric: tier2 {base_t2}->{cand_t2}, tier3 {base_t3}->{cand_t3}"
        )

    # 4. Write paths check
    changed_files = collect_changed_files(wt, base_ref=base_ref)
    outside = [p for p in changed_files if not _path_allowed(p, hyp["write_paths"])]
    if outside:
        reasons.append(f"changes outside write_paths: {outside}")

    # 5. Per-package dev-gate pytest
    pytest_results = run_dev_gate_pytest(wt, python_exe=python_exe)
    failed_pkgs = [pkg for pkg, info in pytest_results.items() if not info["passed"]]
    if failed_pkgs:
        reasons.append(f"dev-gate pytest failed for packages: {failed_pkgs}")

    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "tier1_dev": {"passed": t1_passed, "total": t1_total},
        "tier2_dev": {"before": base_t2, "after": cand_t2, "total": cand_t2_total},
        "tier3_dev": {"before": base_t3, "after": cand_t3, "total": cand_t3_total},
        "changed_files": changed_files,
        "outside_write_paths": outside,
        "pytest_results": pytest_results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.experiment_runner")
    parser.add_argument("--repo", type=Path, default=None, help="Path to repo or worktree")
    parser.add_argument("--worktrees-root", type=Path, default=None, help="Root directory for experiment worktrees")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Create dedicated staging worktree on exp/staging")
    p_init.add_argument("--base-ref", type=str, default=None)

    p_start = sub.add_parser("start", help="Start new experiment worktree from hypothesis spec")
    p_start.add_argument("--spec", type=Path, required=True)

    p_eval = sub.add_parser("eval-dev", help="Run dev-only benchmark inside worktree")
    p_eval.add_argument("--worktree", type=Path, required=True)
    p_eval.add_argument("--out", type=Path, default=None)
    p_eval.add_argument("--suite", type=Path, default=None)
    p_eval.add_argument("--python", type=str, default=None)

    p_gate = sub.add_parser("gate-dev", help="Run dev gate checks on experiment worktree")
    p_gate.add_argument("--worktree", type=Path, required=True)
    p_gate.add_argument("--spec", type=Path, required=True)
    p_gate.add_argument("--baseline", type=Path, required=True)
    p_gate.add_argument("--candidate", type=Path, default=None)
    p_gate.add_argument("--base-ref", type=str, default="exp/staging")
    p_gate.add_argument("--suite", type=Path, default=None)
    p_gate.add_argument("--python", type=str, default=None)

    from . import review_experiments
    review_experiments.add_arguments(sub.add_parser("review-dev", help="Compare wording on approved review cases"))
    args = parser.parse_args(argv)
    if args.cmd == "review-dev":
        return review_experiments.command(args)

    try:
        if args.cmd == "init":
            out = init_staging(args.repo, worktrees_root=args.worktrees_root, base_ref=args.base_ref)
            print(json.dumps(out, indent=2, sort_keys=True))
            return 0
        if args.cmd == "start":
            out = start_experiment(args.spec, repo=args.repo, worktrees_root=args.worktrees_root)
            print(json.dumps(out, indent=2, sort_keys=True))
            return 0
        if args.cmd == "eval-dev":
            report = eval_dev(
                args.worktree,
                out_path=args.out,
                suite_dir=args.suite,
                python_exe=args.python,
            )
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        if args.cmd == "gate-dev":
            result = gate_dev(
                args.worktree,
                spec_path=args.spec,
                baseline_report_path=args.baseline,
                candidate_report_path=args.candidate,
                base_ref=args.base_ref,
                suite_dir=args.suite,
                python_exe=args.python,
            )
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["passed"] else 1
    except reg.DuplicateFingerprintError:
        print("DUPLICATE")
        return reg.DUPLICATE_EXIT_CODE
    except (RunnerError, reg.RegistryError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
