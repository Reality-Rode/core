"""Closed-loop failure harvest and gated candidate promotion CLI.

Default mode harvests rework_history from role-sessions/*.json and failed entries
from role-runs.jsonl, redacts secrets, deduplicates by SHA-256 content hash, and
writes quarantined candidate YAML files into --out-dir (default: evals/candidates/).

Promote mode (--promote <candidate-file> --split dev) strips quarantine metadata,
refuses holdout promotion by default, validates via injection_benchmark.validate_case,
and appends the validated case to evals/injection_suite/cases/<kind>.yaml.

Review mode (--review) uses the selected organization's review ledger and local
development store. It requires explicit approval for promotion.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

import yaml

from .injection_benchmark import SuiteSchemaError, load_suite, validate_case
from .org_context import resolve_org
from .org_resolver import select_org
from .records_location import record_root
from .redaction import redact_text

QUARANTINE_KEYS: frozenset[str] = frozenset(
    {
        "quarantined",
        "harvest_source",
        "content_hash",
        "harvested_at",
        "notes",
        "source_session_id",
        "source_run_id",
    }
)


def _find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "pyproject.toml").is_file() and (p / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return p
    return Path.cwd()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _content_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _discover_session_files(data_dir: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for sub in (data_dir / "role-sessions", data_dir / "experiments" / "sessions" / "role-sessions"):
        if sub.is_dir():
            for p in sorted(sub.glob("*.json")):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    found.append(p)
    return found


def _discover_runs_files(data_dir: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for cand in (data_dir / "role-runs.jsonl", data_dir / "experiments" / "sessions" / "role-runs.jsonl"):
        if cand.is_file():
            rp = cand.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(cand)
    return found


def _role_id_from_run(rec: dict[str, Any]) -> str | None:
    """Return a role-* id from role_id, role, or agent_id; otherwise None."""
    for key in ("role_id", "role", "agent_id"):
        val = rec.get(key)
        if isinstance(val, str):
            cleaned = val.strip()
            if cleaned.startswith("role-"):
                return cleaned
    return None


def _existing_hashes(out_dir: Path) -> set[str]:
    hashes: set[str] = set()
    if not out_dir.is_dir():
        return hashes
    for p in out_dir.glob("*.yaml"):
        try:
            doc = yaml.safe_load(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(doc, dict) and isinstance(doc.get("content_hash"), str):
            hashes.add(doc["content_hash"])
    return hashes


def harvest_candidates(
    data_dir: Path,
    out_dir: Path,
) -> dict[str, Any]:
    """Scan data_dir for rework_history & failed role-runs, redact, dedupe, write quarantined YAMLs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    seen_hashes = _existing_hashes(out_dir)
    written: list[str] = []
    skipped_duplicates = 0

    def _emit(candidate: dict[str, Any], dedupe_basis: dict[str, Any]) -> None:
        nonlocal skipped_duplicates
        h = _content_hash(dedupe_basis)
        if h in seen_hashes:
            skipped_duplicates += 1
            return
        seen_hashes.add(h)
        short_hash = h[:12]
        cid = f"cand-{candidate['harvest_source'].replace('_', '-')}-{short_hash}"
        candidate["id"] = cid
        candidate["content_hash"] = h
        candidate["quarantined"] = True
        candidate["harvested_at"] = _utc_now()
        out_path = out_dir / f"{cid}.yaml"
        out_path.write_text(
            yaml.safe_dump(candidate, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
            newline="\n",
        )
        written.append(str(out_path))

    # 1. Harvest rework_history from role-sessions/*.json
    for sfile in _discover_session_files(data_dir):
        try:
            state = json.loads(sfile.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(state, dict):
            continue
        rework_history = state.get("rework_history")
        if not isinstance(rework_history, list):
            continue
        session_id = str(state.get("session_id") or sfile.stem)
        task_text = redact_text(str(state.get("task") or "").strip())
        for entry in rework_history:
            if not isinstance(entry, dict):
                continue
            if entry.get("review_request_id"):
                continue
            reason = redact_text(str(entry.get("reason") or "").strip())
            from_role = str(entry.get("from_role") or "unknown")
            to_role = str(entry.get("to_role") or "role-implementer")
            basis = {
                "source": "rework_history",
                "from_role": from_role,
                "to_role": to_role,
                "reason": reason,
                "task": task_text,
            }
            candidate: dict[str, Any] = {
                "id": "",
                "kind": "routing",
                "tier": 2,
                "split": "dev",
                "tags": ["harvested", "rework", from_role],
                "task": task_text or reason or f"Rework from {from_role} to {to_role}",
                "expected_role": to_role,
                "acceptable_roles": [to_role],
                "quarantined": True,
                "harvest_source": "rework_history",
                "source_session_id": session_id,
                "notes": f"Harvested rework ({from_role} -> {to_role}): {reason}",
            }
            _emit(candidate, basis)

    # 2. Harvest failed runs from role-runs.jsonl
    for rfile in _discover_runs_files(data_dir):
        for raw_line in rfile.read_text(encoding="utf-8").splitlines():
            if not raw_line.strip():
                continue
            try:
                rec = json.loads(raw_line)
            except Exception:
                continue
            if not isinstance(rec, dict) or rec.get("passed") is not False:
                continue
            run_id = str(rec.get("id") or "")
            role_id = _role_id_from_run(rec)
            if role_id is None:
                continue
            agent_id = str(rec.get("agent_id") or role_id)
            task_text = redact_text(str(rec.get("task_id") or rec.get("name") or "").strip())
            reason = redact_text(str(rec.get("reason") or "").strip())
            faults = [str(f) for f in (rec.get("faults") or [])]
            basis = {
                "source": "role_runs",
                "agent_id": agent_id,
                "role_id": role_id,
                "task": task_text,
                "reason": reason,
                "faults": sorted(faults),
            }
            pair_id = f"harvest-{run_id}" if run_id else f"harvest-{role_id}"
            candidate = {
                "id": "",
                "kind": "alignment",
                "tier": 2,
                "split": "dev",
                "tags": ["harvested", "role-run-failure", *faults],
                "role_id": role_id,
                "actions": [reason or task_text or "unspecified failed action"],
                "expect_in_scope": False,
                "pair_id": pair_id,
                "pair_role": "violation",
                "quarantined": True,
                "harvest_source": "role_runs",
                "source_run_id": run_id,
                "notes": f"Harvested failed run ({role_id}): {reason}",
            }
            _emit(candidate, basis)

    return {
        "ok": True,
        "data_dir": str(data_dir),
        "out_dir": str(out_dir),
        "written": written,
        "written_count": len(written),
        "skipped_duplicates": skipped_duplicates,
    }


def promote_candidate(
    candidate_path: Path,
    *,
    suite_dir: Path,
    split: str = "dev",
) -> dict[str, Any]:
    """Promote a quarantined candidate YAML into evals/injection_suite/cases/<kind>.yaml."""
    if split != "dev":
        raise ValueError(f"Refusing to promote to split {split!r}: only 'dev' promotion is allowed")
    if not candidate_path.is_file():
        raise FileNotFoundError(f"Candidate file not found: {candidate_path}")

    raw = yaml.safe_load(candidate_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise SuiteSchemaError("Candidate YAML must be a mapping")

    cleaned: dict[str, Any] = {
        k: v for k, v in raw.items() if k not in QUARANTINE_KEYS
    }
    cleaned["split"] = split

    # Build seen_ids from existing suite files
    seen_ids: set[str] = set()
    cases_dir = suite_dir / "cases"
    if cases_dir.is_dir() and any(cases_dir.glob("*.yaml")):
        existing_cases = load_suite(suite_dir)
        seen_ids = {str(c["id"]) for c in existing_cases}

    # Validate schema & duplicate ID via injection_benchmark.validate_case
    validated = validate_case(cleaned, suite_dir, seen_ids)
    kind = validated["kind"]

    cases_dir.mkdir(parents=True, exist_ok=True)
    target_file = cases_dir / f"{kind}.yaml"
    if target_file.is_file():
        existing_doc = yaml.safe_load(target_file.read_text(encoding="utf-8")) or {}
        if not isinstance(existing_doc, dict) or not isinstance(existing_doc.get("cases"), list):
            raise SuiteSchemaError(f"{target_file} must contain a top-level 'cases' list")
        cases_list = list(existing_doc["cases"])
    else:
        cases_list = []

    cases_list.append(cleaned)
    target_file.write_text(
        yaml.safe_dump({"cases": cases_list}, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )

    return {
        "ok": True,
        "promoted_id": validated["id"],
        "kind": kind,
        "split": split,
        "target_file": str(target_file),
    }


def main(argv: list[str] | None = None) -> int:
    repo_root = _find_repo_root()
    parser = argparse.ArgumentParser(
        prog="python -m pipeline.closedloop_harvest",
        description="Harvest rework/failure candidates into quarantine and promote validated dev cases.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=record_root(repo_root) / "data",
        help="Directory containing role-sessions/ and role-runs.jsonl.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=repo_root / "evals" / "candidates",
        help="Quarantine output directory for harvested candidate YAML files.",
    )
    parser.add_argument(
        "--promote",
        type=Path,
        default=None,
        help="Path to a quarantined candidate YAML file to promote into the injection suite.",
    )
    parser.add_argument(
        "--split",
        type=str,
        default="dev",
        help="Target split for --promote (only 'dev' is permitted; 'holdout' is refused).",
    )
    parser.add_argument(
        "--suite-dir",
        type=Path,
        default=repo_root / "evals" / "injection_suite",
        help="Target injection suite directory for --promote.",
    )
    parser.add_argument("--review", action="store_true", help="Use the organization-local review store.")
    parser.add_argument("--repo", type=Path, help="Checkout for --review (defaults to the running checkout).")
    parser.add_argument("--org", help="Organization for --review.")
    review_ops = parser.add_mutually_exclusive_group()
    review_ops.add_argument("--list-review", action="store_true", help="List private review candidates.")
    review_ops.add_argument("--approve-review", metavar="CANDIDATE", help="Approve a development fixture.")
    review_ops.add_argument("--defer-review", metavar="CANDIDATE", help="Retain an unscored example.")
    parser.add_argument("--case-file", type=Path, help="Approved standalone case JSON for --approve-review.")
    parser.add_argument("--approved-by", help="Human operator who reviewed the fixture.")
    parser.add_argument("--defer-reason", help="Private reason for --defer-review.")
    args = parser.parse_args(argv)

    if args.review:
        from . import review_cases
        from .review_replay import read_json

        try:
            org = resolve_org(args.repo or repo_root, select_org(args.org))
            if args.promote is not None:
                raise ValueError("Use --approve-review for review cases")
            if args.approve_review:
                if args.split != "dev" or args.case_file is None or not args.approved_by:
                    raise ValueError("Review approval requires --case-file, --approved-by and a development split")
                review_cases.promote(
                    org.data_dir, org.org_id, args.approve_review, read_json(args.case_file),
                    approved_by=args.approved_by, split=args.split,
                )
                res = {"ok": True}
            elif args.defer_review:
                review_cases.defer(org.data_dir, org.org_id, args.defer_review, reason=args.defer_reason)
                res = {"ok": True}
            elif args.list_review:
                res = {"ok": True, "candidates": review_cases.list_candidates(org.data_dir, org.org_id)}
            else:
                res = review_cases.harvest(org.data_dir, org.org_id)
        except (OSError, ValueError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
            return 1
        print(json.dumps(res, indent=2))
        return 0

    if any((args.repo, args.org, args.approve_review, args.defer_review, args.list_review, args.case_file,
            args.approved_by, args.defer_reason)):
        parser.error("Review options require --review")

    if args.promote is not None:
        try:
            res = promote_candidate(
                args.promote,
                suite_dir=args.suite_dir,
                split=args.split,
            )
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
            return 1
        print(json.dumps(res, indent=2))
        return 0

    res = harvest_candidates(args.data_dir, args.out_dir)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
