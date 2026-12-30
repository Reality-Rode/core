"""Shared experiment registry and primary-checkout state path resolver.

Resolves the shared experiments directory via:
    git -C <any-wt> rev-parse --path-format=absolute --git-common-dir
so linked worktrees and the primary checkout always share
    <primary-checkout>/data/experiments/{campaign.json,registry.jsonl}.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from .records_location import record_root

DUPLICATE_EXIT_CODE = 2

CAMPAIGN_KEYS = (
    "iteration",
    "holdout_queries_used",
    "consecutive_no_promotion",
    "staging_sha",
    "status",
)

HYPOTHESIS_KEYS = (
    "id",
    "family",
    "title",
    "rationale",
    "target_case_ids",
    "approach",
    "write_paths",
    "parent_staging_sha",
    "fingerprint",
)

REGISTRY_KEYS = (
    "ts",
    "iteration",
    "id",
    "fingerprint",
    "branch",
    "base_sha",
    "head_sha",
    "dev_before",
    "dev_after",
    "holdout",
    "holdout_queries_used",
    "decision",
    "reason",
    "pr_url",
)


class DuplicateFingerprintError(Exception):
    """Raised when a hypothesis fingerprint already exists in registry.jsonl."""

    exit_code = DUPLICATE_EXIT_CODE


class RegistryError(Exception):
    """Raised for invalid schemas or git resolution errors."""


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_approach(approach: str) -> str:
    """Normalize approach text for deterministic fingerprinting."""
    return " ".join(str(approach).strip().lower().split())


def compute_fingerprint(family: str, approach: str) -> str:
    """Compute SHA-1 fingerprint from family + normalized approach."""
    fam = str(family).strip().lower()
    norm = normalize_approach(approach)
    payload = f"{fam}::{norm}".encode("utf-8")
    return hashlib.sha1(payload).hexdigest()


def resolve_primary_checkout(repo_path: Path | str | None = None) -> Path:
    """Resolve the primary checkout root from any worktree using git-common-dir."""
    target = Path(repo_path).resolve() if repo_path is not None else Path.cwd().resolve()
    proc = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        raise RegistryError(
            f"Failed to resolve git common dir for {target}: {proc.stderr.strip() or proc.stdout.strip()}"
        )
    common_dir = proc.stdout.strip()
    if not common_dir:
        raise RegistryError(f"Empty git common dir for {target}")
    return Path(common_dir).resolve().parent


def resolve_experiments_dir(repo_path: Path | str | None = None) -> Path:
    """Resolve the primary checkout's data/experiments from any checkout or linked worktree."""
    return record_root(resolve_primary_checkout(repo_path)) / "data" / "experiments"


def campaign_path(exp_dir: Path) -> Path:
    return Path(exp_dir) / "campaign.json"


def registry_path(exp_dir: Path) -> Path:
    return Path(exp_dir) / "registry.jsonl"


def default_campaign(staging_sha: str = "", status: str = "initialized") -> dict[str, Any]:
    return {
        "iteration": 0,
        "holdout_queries_used": 0,
        "consecutive_no_promotion": 0,
        "staging_sha": staging_sha,
        "status": status,
    }


def load_campaign(exp_dir: Path) -> dict[str, Any]:
    path = campaign_path(exp_dir)
    if not path.exists():
        return default_campaign()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RegistryError(f"campaign.json must be a JSON object: {path}")
    out = default_campaign()
    out.update(data)
    return out


def save_campaign(exp_dir: Path, campaign: dict[str, Any]) -> Path:
    missing = [k for k in CAMPAIGN_KEYS if k not in campaign]
    if missing:
        raise RegistryError(f"campaign.json missing required keys: {missing}")
    path = campaign_path(exp_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(campaign, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def validate_hypothesis(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise RegistryError("hypothesis.json must be a JSON object")
    required_non_fp = [k for k in HYPOTHESIS_KEYS if k != "fingerprint"]
    missing = [k for k in required_non_fp if k not in data]
    if missing:
        raise RegistryError(f"hypothesis.json missing required keys: {missing}")
    if not isinstance(data["id"], str) or not data["id"].strip():
        raise RegistryError("hypothesis.id must be a non-empty string")
    if not isinstance(data["family"], str) or not data["family"].strip():
        raise RegistryError("hypothesis.family must be a non-empty string")
    if not isinstance(data["approach"], str) or not data["approach"].strip():
        raise RegistryError("hypothesis.approach must be a non-empty string")
    if not isinstance(data["target_case_ids"], list) or not all(isinstance(x, str) for x in data["target_case_ids"]):
        raise RegistryError("hypothesis.target_case_ids must be a list of strings")
    if not isinstance(data["write_paths"], list) or not all(isinstance(x, str) for x in data["write_paths"]):
        raise RegistryError("hypothesis.write_paths must be a list of strings")

    expected_fp = compute_fingerprint(data["family"], data["approach"])
    fp = data.get("fingerprint")
    if fp is None or (isinstance(fp, str) and not fp.strip()):
        fp = expected_fp
    elif not isinstance(fp, str):
        raise RegistryError("hypothesis.fingerprint must be a string")

    return {
        "id": data["id"].strip(),
        "family": data["family"].strip(),
        "title": str(data["title"]),
        "rationale": str(data["rationale"]),
        "target_case_ids": list(data["target_case_ids"]),
        "approach": data["approach"],
        "write_paths": list(data["write_paths"]),
        "parent_staging_sha": str(data["parent_staging_sha"]),
        "fingerprint": fp,
    }


def load_hypothesis(spec_path: Path) -> dict[str, Any]:
    path = Path(spec_path)
    if not path.exists():
        raise RegistryError(f"Hypothesis spec not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return validate_hypothesis(raw)


def save_hypothesis(path: Path, hypothesis: dict[str, Any]) -> Path:
    validated = validate_hypothesis(hypothesis)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(validated, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def load_registry(exp_dir: Path) -> list[dict[str, Any]]:
    path = registry_path(exp_dir)
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = line.strip()
        if not text:
            continue
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RegistryError(f"Invalid JSON in {path}:{lineno}: {exc}") from exc
        if not isinstance(obj, dict):
            raise RegistryError(f"Registry entry must be object at {path}:{lineno}")
        rows.append(obj)
    return rows


def has_fingerprint(exp_dir: Path, fingerprint: str) -> bool:
    return any(str(row.get("fingerprint", "")) == fingerprint for row in load_registry(exp_dir))


def ensure_unique_fingerprint(exp_dir: Path, fingerprint: str) -> None:
    if has_fingerprint(exp_dir, fingerprint):
        raise DuplicateFingerprintError(f"DUPLICATE fingerprint: {fingerprint}")


def append_registry_entry(
    exp_dir: Path,
    entry: dict[str, Any],
    *,
    allow_duplicate: bool = False,
) -> dict[str, Any]:
    row = dict(entry)
    row.setdefault("ts", utc_now())
    missing = [k for k in REGISTRY_KEYS if k not in row]
    if missing:
        raise RegistryError(f"Registry entry missing required keys: {missing}")
    if not allow_duplicate:
        ensure_unique_fingerprint(exp_dir, str(row["fingerprint"]))
    path = registry_path(exp_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.experiment_registry")
    parser.add_argument("--repo", type=Path, default=None, help="Path to repo or linked worktree")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("resolve-dir", help="Print resolved primary-checkout experiments directory")

    p_check = sub.add_parser("check-duplicate", help="Check whether fingerprint already exists")
    p_check.add_argument("--fingerprint", type=str, default=None)
    p_check.add_argument("--spec", type=Path, default=None)

    p_fp = sub.add_parser("fingerprint", help="Compute fingerprint for family + approach")
    p_fp.add_argument("--family", required=True)
    p_fp.add_argument("--approach", required=True)

    sub.add_parser("status", help="Print campaign.json and registry entry count")

    args = parser.parse_args(argv)

    try:
        if args.cmd == "fingerprint":
            print(compute_fingerprint(args.family, args.approach))
            return 0

        exp_dir = resolve_experiments_dir(args.repo)
        if args.cmd == "resolve-dir":
            print(str(exp_dir))
            return 0
        if args.cmd == "check-duplicate":
            if args.spec is not None:
                fp = load_hypothesis(args.spec)["fingerprint"]
            elif args.fingerprint:
                fp = args.fingerprint
            else:
                print("ERROR: provide --fingerprint or --spec", file=sys.stderr)
                return 1
            ensure_unique_fingerprint(exp_dir, fp)
            print("OK")
            return 0
        if args.cmd == "status":
            camp = load_campaign(exp_dir)
            rows = load_registry(exp_dir)
            out = {
                "experiments_dir": str(exp_dir),
                "campaign": camp,
                "registry_count": len(rows),
            }
            print(json.dumps(out, indent=2, sort_keys=True))
            return 0
    except DuplicateFingerprintError:
        print("DUPLICATE")
        return DUPLICATE_EXIT_CODE
    except RegistryError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
