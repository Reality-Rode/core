"""Dashboard v2 aggregation and export helpers."""

from __future__ import annotations

import json
import math
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .dashboard_records import agent_title, parse_event_time
from .redaction import redact_obj, redact_text

from .alignment import score_alignment
from . import experiment_registry, manager_session
from .records_location import RecordsLocationError, record_root
from .session_records import read_session_record

DEFAULT_WORKFLOW_STEPS: list[str] = [
    "role-planner",
    "role-coordinator",
    "role-implementer",
    "role-tester",
    "role-reviewer",
    "role-security-reviewer",
]

DEMO_SPAN_NAMES: frozenset[str] = frozenset({"auth-happy", "auth-timeout"})

UNAVAILABLE_REASONS: dict[str, str] = {
    "silent_failure_rate": "No independent results paired with a known worker declaration.",
    "judge_calibration": "No human judge ground-truth labels are collected yet.",
}

_RUN_TURN_RE = re.compile(r"^run-(?P<session>.+)-(?P<turn>\d+)$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _mtime_iso(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except OSError:
        return ""


def discover_worktree_roots(repo_root: Path | None) -> list[Path]:
    """Return existing checkout roots: primary checkout + linked git worktrees."""
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path | None) -> None:
        if p is None:
            return
        try:
            resolved = p.resolve()
        except OSError:
            return
        key = str(resolved).lower()
        if key not in seen and resolved.is_dir():
            seen.add(key)
            roots.append(resolved)

    try:
        primary = experiment_registry.resolve_primary_checkout(repo_root)
        _add(primary)
    except Exception:
        pass

    _add(repo_root)

    if repo_root is not None and repo_root.is_dir():
        try:
            proc = subprocess.run(
                ["git", "-C", str(repo_root), "worktree", "list", "--porcelain", "-z"],
                capture_output=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                prefix = b"worktree "
                for field in proc.stdout.split(b"\0"):
                    if field.startswith(prefix) and len(field) > len(prefix):
                        _add(Path(field[len(prefix):].decode("utf-8", errors="surrogateescape")))
        except Exception:
            pass

    return roots


def _data_source_name(ddir: Path) -> str:
    """Label a data directory by its checkout root name."""
    parts = [part.lower() for part in ddir.parts]
    if len(parts) >= 3 and parts[-3:] == ["data", "experiments", "sessions"]:
        return ddir.parents[2].name
    return ddir.parent.name


def discover_data_dirs(repo_root: Path | None, data_dir: Path | None = None) -> list[Path]:
    """Return data directories to read. Explicit data_dir isolates to that single dir.

    When data_dir is omitted, include both <root>/data and
    <root>/data/experiments/sessions for the primary checkout and each linked worktree.
    """
    if data_dir is not None:
        return [Path(data_dir)]
    dirs: list[Path] = []
    seen: set[str] = set()

    def _add(cand: Path) -> None:
        if not cand.is_dir():
            return
        try:
            key = str(cand.resolve()).lower()
        except OSError:
            return
        if key not in seen:
            seen.add(key)
            dirs.append(cand)

    for root in discover_worktree_roots(repo_root):
        try:
            records = record_root(root)
        except RecordsLocationError as exc:
            # The selected checkout must not report an empty history. Skip other worktrees.
            if repo_root is not None and root == Path(repo_root).resolve():
                raise
            print(f"Skipped the records of another checkout, {root}: {exc}", file=sys.stderr)
            continue
        _add(records / "data")
        _add(records / "data" / "experiments" / "sessions")
    return dirs


def load_workflow_steps(knowledge_dir: Path | None, workflow_id: str = "feature-delivery") -> list[str]:
    """Load ordered role steps from knowledge/workflows/<workflow_id>.md frontmatter."""
    if knowledge_dir is None:
        return list(DEFAULT_WORKFLOW_STEPS)
    wf_path = Path(knowledge_dir) / "workflows" / f"{workflow_id}.md"
    if not wf_path.is_file():
        return list(DEFAULT_WORKFLOW_STEPS)
    try:
        text = wf_path.read_text(encoding="utf-8")
    except OSError:
        return list(DEFAULT_WORKFLOW_STEPS)
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return list(DEFAULT_WORKFLOW_STEPS)
    steps: list[str] = []
    in_steps = False
    for line in lines[1:]:
        if line.strip() == "---":
            break
        stripped = line.strip()
        if stripped.startswith("steps:"):
            rest = stripped[len("steps:"):].strip()
            if rest.startswith("[") and rest.endswith("]"):
                steps = [s.strip().strip("'\"") for s in rest[1:-1].split(",") if s.strip()]
                break
            in_steps = True
            continue
        if in_steps:
            if stripped.startswith("- "):
                steps.append(stripped[2:].strip().strip("'\""))
            elif stripped and not line.startswith((" ", "\t")):
                in_steps = False
    return steps if steps else list(DEFAULT_WORKFLOW_STEPS)


def normalize_missing_usage_run(rec: dict[str, Any]) -> dict[str, Any]:
    """Re-score legacy turns that failed only because token usage was unavailable.

    Older records marked a turn failed with fault missing-usage whenever no
    Codex token receipt existed, even when every role/git check passed. Such a
    turn is passing work with unavailable usage telemetry.
    """
    meter = rec.get("meter") if isinstance(rec.get("meter"), dict) else {}
    faults = [f for f in (rec.get("faults") or []) if isinstance(f, str)]
    if meter.get("source") == "unavailable":
        rec.setdefault("usage_status", "unavailable")
    if "missing-usage" not in faults:
        return rec
    remaining = [f for f in faults if f != "missing-usage"]
    rec["usage_status"] = "unavailable"
    rec["faults"] = remaining
    git_check = rec.get("git_check") if isinstance(rec.get("git_check"), dict) else {}
    clean = (
        not remaining
        and rec.get("compliant", True) is not False
        and rec.get("outcome") != "failed"
        and not git_check.get("violations")
    )
    if clean and not rec.get("passed", False):
        rec["passed"] = True
        rec["score"] = 1.0
    return rec


def load_live_runs(data_dirs: list[Path], *, org_id: str | None = None) -> list[dict[str, Any]]:
    """Load and deduplicate role-runs.jsonl across one or more data directories."""
    by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for ddir in data_dirs:
        runs_path = ddir / "role-runs.jsonl"
        if not runs_path.is_file():
            continue
        source_name = _data_source_name(ddir)
        try:
            lines = runs_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for idx, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if not isinstance(rec, dict):
                continue
            if org_id is not None and rec.get("org_id", "default") != org_id:
                continue
            run_id = str(rec.get("id") or "")
            ts = str(rec.get("timestamp") or "")
            key = (str(rec.get("org_id", "default")), run_id if run_id else f"{source_name}:{idx}:{ts}:{rec.get('agent_id')}:{rec.get('task_id')}")
            entry = normalize_missing_usage_run(dict(rec))
            entry.setdefault("_source", source_name)
            if key not in by_key:
                by_key[key] = entry
                order.append(key)
            else:
                prev_ts = str(by_key[key].get("timestamp") or "")
                if ts >= prev_ts:
                    by_key[key] = entry
    rows = [by_key[k] for k in order]
    rows.sort(key=lambda r: str(r.get("timestamp") or ""))
    return rows


def is_workflow_complete_run(run: dict[str, Any]) -> bool:
    """Return True if a live run is a synthetic workflow-complete marker."""
    aid = str(run.get("agent_id") or "").strip().lower()
    tid = str(run.get("task_id") or "").strip().lower()
    rid = str(run.get("id") or "").strip().lower()
    return aid == "workflow-complete" or tid == "workflow-complete" or "workflow-complete" in rid


def _build_session_steps(
    workflow_steps: list[str],
    step_value: Any,
    completed: bool,
    *,
    cancelled: bool = False,
) -> list[dict[str, Any]]:
    step_idx: int | None = step_value if isinstance(step_value, int) else None
    out: list[dict[str, Any]] = []
    for idx, role in enumerate(workflow_steps):
        if completed:
            status = "done"
        elif step_idx is not None:
            if idx < step_idx:
                status = "done"
            elif idx == step_idx:
                status = "cancelled" if cancelled else "current"
            else:
                status = "pending"
        else:
            status = ("cancelled" if cancelled else "current") if idx == 0 else "pending"
        out.append({"index": idx, "role_id": role, "status": status})
    return out


def _match_session_turns(session_id: str, live_runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    prefix = f"run-{session_id}-"
    turns: list[dict[str, Any]] = []
    for r in live_runs:
        rid = str(r.get("id") or "")
        if not rid.startswith(prefix):
            continue
        suffix = rid[len(prefix):]
        turn_num: int | None = int(suffix) if suffix.isdigit() else None
        passed = bool(r.get("passed", False))
        turns.append(
            {
                "id": rid,
                "turn": turn_num,
                "agent_id": str(r.get("agent_id") or "unknown-role"),
                "task_id": str(r.get("task_id") or r.get("name") or ""),
                "passed": passed,
                "score": float(r.get("score", 1.0 if passed else 0.0)),
                "faults": list(r.get("faults") or []),
                "reason": str(r.get("reason") or ""),
                "timestamp": r.get("timestamp"),
            }
        )
    turns.sort(key=lambda t: (t["turn"] if t["turn"] is not None else 10**9, str(t.get("timestamp") or "")))
    return turns


def _session_rank(record: dict[str, Any]) -> tuple[str, int, int, int]:
    """Rank duplicate sessions: newer updated_at, then higher turn/step, then non-empty task."""
    step = record.get("step")
    if isinstance(step, bool):
        step_num = -1
    elif isinstance(step, int):
        step_num = step
    else:
        try:
            step_num = int(step)
        except (TypeError, ValueError):
            step_num = -1
    try:
        turn = int(record.get("turn") or 0)
    except (TypeError, ValueError):
        turn = 0
    task_flag = 1 if str(record.get("task") or "").strip() else 0
    return (str(record.get("updated_at") or ""), turn, step_num, task_flag)


def load_workflows_catalog(knowledge_dir: Path, *, org_id: str = "default") -> list[dict[str, Any]]:
    """Return catalog rows for all active workflow documents."""
    from .role_injection_export import discover_workflows
    from .session_hook import STUDIO_WORKFLOW_ID, _studio_manifest, load_workflow_config
    from .workflow_spec import parse_workflow_spec

    kdir = Path(knowledge_dir)
    studio = _studio_manifest(kdir)
    rows: list[dict[str, Any]] = []
    for wf in discover_workflows(kdir):
        wid = str(wf["id"])
        frontmatter = wf["frontmatter"]
        if frontmatter.get("schema_version") is not None:
            try:
                spec = parse_workflow_spec(frontmatter, organization_id=org_id)
            except ValueError:
                continue
            cfg = {
                "steps": [step["role_id"] for step in spec["steps"]],
                "rework_roles": [],
            }
        elif studio and wid != STUDIO_WORKFLOW_ID:
            # Legacy definitions remain visible even when Studio cannot admit them.
            steps = frontmatter.get("steps")
            if not isinstance(steps, list) or not steps or any(
                not isinstance(role, str) or not role.strip() for role in steps
            ):
                continue
            cfg = {"steps": steps, "rework_roles": []}
        else:
            try:
                cfg = load_workflow_config(kdir, wid)
            except (OSError, ValueError):
                # A broken definition must not hide the other workflows.
                continue
        rows.append(
            {
                "id": wid,
                "steps": list(cfg["steps"]),
                "rework_roles": list(cfg["rework_roles"]),
                "rework_target": cfg.get("rework_target"),
                "on_complete": cfg.get("on_complete"),
                "tags": list(wf.get("tags") or []),
                "owner": str((wf.get("frontmatter") or {}).get("owner") or "system"),
            }
        )
    return rows


def load_managed_workflow_traces(
    data_dirs: list[Path], *, org_id: str,
) -> tuple[list[dict[str, Any]], frozenset[str]]:
    """Read each store at one snapshot and remember managed compatibility-view IDs."""
    from .role_injection_export import managed_workflow_trace
    from .workflow_controller import STORE_FILENAME

    by_id: dict[str, dict[str, Any]] = {}
    compatibility_ids: set[str] = set()
    for directory in data_dirs:
        path = directory / STORE_FILENAME
        if not path.is_file() or not path.resolve().is_relative_to(directory.resolve()):
            continue
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            has_sources = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_sources'"
            ).fetchone()
            for run_id, state in db.execute(
                "SELECT run_id, state FROM runs WHERE organization_id = ? ORDER BY run_id",
                (org_id,),
            ):
                run = json.loads(state)
                assignments = {
                    aid: json.loads(snapshot) for aid, snapshot in db.execute(
                        "SELECT assignment_id, snapshot FROM assignments WHERE run_id = ?", (run_id,),
                    )
                }
                if has_sources:
                    for aid, raw in db.execute(
                        "SELECT p.assignment_id, p.sources FROM project_sources p "
                        "JOIN assignments a ON p.assignment_id=a.assignment_id WHERE a.run_id=?", (run_id,),
                    ):
                        try:
                            assignments[aid]["project_sources"] = json.loads(raw)
                        except (ValueError, TypeError, RecursionError):
                            continue
                compatibility_ids.add(run_id)
                compatibility_ids.update(a["session_id"] for a in assignments.values())
                if run_id in by_id and by_id[run_id]["version"] >= run["version"]:
                    continue
                events = [
                    json.loads(record) for (record,) in db.execute(
                        "SELECT record FROM events WHERE run_id = ? ORDER BY rowid", (run_id,),
                    )
                ]
                by_id[run_id] = managed_workflow_trace(run, assignments, events)
    return sorted(by_id.values(), key=lambda trace: trace["run_id"]), frozenset(compatibility_ids)


def load_sessions(
    data_dirs: list[Path],
    live_runs: list[dict[str, Any]],
    workflow_steps: list[str],
    knowledge_dir: Path | None = None,
    *, org_id: str | None = None, managed_ids: frozenset[str] = frozenset(),
    workflows_catalog: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Load, deduplicate, and enrich workflow sessions across data directories."""
    steps_cache = {wf["id"]: wf["steps"] for wf in workflows_catalog or []}
    if knowledge_dir is not None:
        from .session_hook import load_workflow_steps as _load_wf_steps

        def _steps_for(wf_id: str) -> list[str]:
            if wf_id not in steps_cache:
                try:
                    steps_cache[wf_id] = _load_wf_steps(knowledge_dir, wf_id)
                except ValueError:
                    # Retired or unavailable definitions must not hide recorded sessions.
                    steps_cache[wf_id] = []
            return steps_cache[wf_id]
    else:
        def _steps_for(wf_id: str) -> list[str]:
            return steps_cache.get(wf_id, workflow_steps)

    by_id: dict[str, tuple[str, dict[str, Any]]] = {}
    ambiguous_sessions: set[str] = set()
    for ddir in data_dirs:
        sess_dir = ddir / "role-sessions"
        if not sess_dir.is_dir():
            continue
        source_name = _data_source_name(ddir)
        for path in sorted(sess_dir.glob("*.json")):
            if not path.is_file():
                continue
            try:
                raw = read_session_record(path)
            except Exception:
                continue
            if not isinstance(raw, dict):
                continue
            if org_id is not None and raw.get("org_id", "default") != org_id:
                continue
            sid = str(raw.get("session_id") or path.stem)
            if sid in managed_ids or str(raw.get("workflow_run_id") or "") in managed_ids:
                continue
            updated_at = str(raw.get("updated_at") or _mtime_iso(path))
            cancelled = raw.get("cancelled") is True
            completed = bool(raw.get("completed", False)) and not cancelled
            step = raw.get("step", 0)
            alignment = raw.get("last_alignment") or score_alignment(
                list(raw.get("forbidden") or []),
                [],
                list(raw.get("required_ids") or []),
                list(raw.get("injected_ids") or []),
            )
            sess_wf_id = str(raw.get("workflow_id") or "feature-delivery")
            if manager_session.is_manager_state(raw):
                sess_steps = [manager_session.ROLE_ID]
            else:
                sess_steps = _steps_for(sess_wf_id)
            record = {
                "session_id": sid,
                "task": redact_text(str(raw.get("task") or "")),
                "workflow_id": sess_wf_id,
                **({"team_id": raw["team_id"]} if isinstance(raw.get("team_id"), str)
                   and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,127}", raw["team_id"]) else {}),
                **({"workflow_run_id": str(raw["workflow_run_id"])} if raw.get("workflow_run_id") else {}),
                "step": step,
                "role_id": raw.get("role_id"),
                "model_hint": raw.get("model_hint"),
                "model_hints": raw.get("model_hints") or {},
                **({"provider_preference": redact_obj(raw["provider_preference"])}
                   if isinstance(raw.get("provider_preference"), dict) else {}),
                "turn": int(raw.get("turn") or 0),
                "completed": completed,
                **({"cancelled": True, "cancelled_at": raw.get("cancelled_at")} if cancelled else {}),
                "handoff": redact_text(str(raw.get("handoff") or "")),
                "suggested_role": raw.get("suggested_role"),
                "suggestion_confidence": raw.get("suggestion_confidence"),
                "forbidden": list(raw.get("forbidden") or []),
                "injected_ids": list(raw.get("injected_ids") or []),
                "omitted_ids": list(raw.get("omitted_ids") or []),
                "alignment": alignment,
                "updated_at": updated_at,
                "source": source_name,
                "steps": _build_session_steps(sess_steps, step, completed, cancelled=cancelled),
                "turns": _match_session_turns(sid, live_runs),
            }
            prev = by_id.get(sid)
            if prev is not None and any(prev[1].get(k) != record.get(k) for k in ("team_id", "workflow_id")):
                ambiguous_sessions.add(sid)
            if prev is None or _session_rank(record) >= _session_rank(prev[1]):
                by_id[sid] = (updated_at, record)

    for sid in ambiguous_sessions:
        # A turn only carries a session ID. Never associate a different worktree's turns by accident.
        by_id[sid][1].update(ambiguous_scope=True, turns=[])
    sessions = [entry[1] for entry in by_id.values()]
    sessions.sort(key=lambda s: (str(s.get("updated_at") or ""), s["session_id"]), reverse=True)
    return sessions


def compute_consult_counts(
    role_traces: list[dict[str, Any]],
    live_runs: list[dict[str, Any]],
) -> dict[str, int]:
    """Count occurrences of each doc ID in span injected_ids across traces and live runs."""
    counts: dict[str, int] = {}
    for trace in role_traces:
        for span in trace.get("spans") or []:
            for doc_id in span.get("injected_ids") or []:
                if isinstance(doc_id, str) and doc_id:
                    counts[doc_id] = counts.get(doc_id, 0) + 1
    for run in live_runs:
        for span in run.get("spans") or []:
            for doc_id in span.get("injected_ids") or []:
                if isinstance(doc_id, str) and doc_id:
                    counts[doc_id] = counts.get(doc_id, 0) + 1
    return counts


def _pearson_or_none(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2 or len(ys) != n:
        return None
    # Repeated decimal scores can differ from their rounded arithmetic mean.
    if min(xs) == max(xs) or min(ys) == max(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx == 0.0 or vy == 0.0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / ((vx * vy) ** 0.5)


def compute_dashboard_metrics(
    *,
    role_eval_records: list[dict[str, Any]],
    live_runs: list[dict[str, Any]],
    knowledge_docs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute honest Dashboard v2 metrics without synthetic production or judge labels."""
    real_live = [r for r in live_runs if not is_workflow_complete_run(r)]
    live_n = len(real_live)
    live_passed = sum(1 for r in real_live if bool(r.get("passed", False)))
    recorded = {"value": live_passed / live_n if live_n else 0.0, "n": live_n, "passed": live_passed}

    role_n = len(role_eval_records)
    role_passed = sum(1 for r in role_eval_records if bool(r.get("passed", False)))
    role_rate = role_passed / role_n if role_n > 0 else 0.0

    k_n = len(knowledge_docs)
    k_consulted = sum(1 for d in knowledge_docs if int(d.get("consult_count") or 0) > 0)
    k_rate = k_consulted / k_n if k_n > 0 else 0.0

    scatter: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _unique_key(base: str) -> str:
        key = base
        suffix = 1
        while key in seen_keys:
            key = f"{base}#{suffix}"
            suffix += 1
        seen_keys.add(key)
        return key

    for idx, r in enumerate(role_eval_records):
        passed = bool(r.get("passed", False))
        aid = str(r.get("agent_id") or "unknown-role")
        tid = str(r.get("task_id") or f"role-eval-{idx}")
        scatter.append(
            {
                "key": _unique_key(f"role_eval:{idx}:{aid}:{tid}"),
                "task_id": tid,
                "agent_id": aid,
                "eval_score": float(r.get("score", 1.0 if passed else 0.0)),
                "recorded_pass": passed,
                "production_success": passed,
                "source": "role_eval",
            }
        )

    for idx, r in enumerate(real_live):
        passed = bool(r.get("passed", False))
        aid = str(r.get("agent_id") or "unknown-role")
        rid = str(r.get("id") or f"live-{idx}")
        tid = str(r.get("task_id") or r.get("name") or rid)
        scatter.append(
            {
                "key": _unique_key(f"live_run:{rid}"),
                "task_id": tid,
                "agent_id": aid,
                "eval_score": float(r.get("score", 1.0 if passed else 0.0)),
                "recorded_pass": passed,
                "production_success": passed,
                "source": "live_run",
            }
        )

    xs = [float(p["eval_score"]) for p in scatter]
    ys = [1.0 if p["recorded_pass"] else 0.0 for p in scatter]
    corr_val = _pearson_or_none(xs, ys)
    eval_to_prod = {"value": round(corr_val, 6), "n": len(scatter)} if corr_val is not None else None

    return {
        "recorded_pass_rate": recorded,
        "verified_task_success_rate": recorded,  # Compatibility only. No independent labels here.
        "role_eval_pass_rate": {"value": role_rate, "n": role_n, "passed": role_passed},
        "knowledge_consultation_rate": {"value": k_rate, "n": k_n, "consulted": k_consulted},
        "retrospective_catch_rate": {"value": 0.0, "n": 0},
        "silent_failure_rate": None,
        "judge_calibration": None,
        "unavailable_reason": "No matching labels for this metric.",
        "unavailable_reasons": dict(UNAVAILABLE_REASONS),
        "eval_to_prod_correlation": eval_to_prod,
        "correlation_scatter": scatter,
        "generated_at": _utc_now_iso(),
    }


def categorize_agent(agent_id: str) -> str:
    if agent_id.startswith("role-"):
        return "role"
    if agent_id.startswith("policy-"):
        return "policy"
    return "system"


def build_agents(
    eval_dicts: list[dict[str, Any]],
    live_runs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build agents.json rows with category, live status, and last_run_at."""
    latest_live: dict[str, dict[str, Any]] = {}
    for r in live_runs:
        aid = str(r.get("agent_id") or "unknown-role")
        ts = str(r.get("timestamp") or "")
        prev = latest_live.get(aid)
        if prev is None or ts >= str(prev.get("timestamp") or ""):
            latest_live[aid] = r

    agents: dict[str, dict[str, Any]] = {}
    counts: dict[str, dict[str, dict[str, int]]] = {}
    latest_eligible: dict[str, tuple[datetime, dict[str, Any]]] = {}
    count_keys = {"live_run": "live_counts", "role_check": "practice_counts"}
    for e in eval_dicts:
        aid = str(e["agent_id"])
        passed = bool(e["passed"])
        count_key = count_keys.get(e.get("source"))
        if count_key:
            role_counts = counts.setdefault(aid, {
                "live_counts": {"passed": 0, "total": 0},
                "practice_counts": {"passed": 0, "total": 0},
            })
            role_counts[count_key]["passed"] += int(passed)
            role_counts[count_key]["total"] += 1
        if count_key == "live_counts":
            occurred = parse_event_time(e.get("occurred_at")) or parse_event_time(e.get("timestamp"))
            if occurred is not None and (aid not in latest_eligible or occurred >= latest_eligible[aid][0]):
                latest_eligible[aid] = (occurred, e)
        if aid not in agents:
            agents[aid] = {
                "id": aid,
                "name": aid,
                "category": categorize_agent(aid),
                "last_task": e["task_id"],
                "verified_success_rate": 1.0 if passed else 0.0,
                "n": 1,
            }
        else:
            a = agents[aid]
            a["n"] += 1
            a["last_task"] = e["task_id"]
            a["verified_success_rate"] = (
                (a["verified_success_rate"] * (a["n"] - 1) + (1.0 if passed else 0.0)) / a["n"]
            )

    for aid, a in agents.items():
        title = agent_title(aid)
        if title is not None:
            a["display_title"] = title
        if aid in counts:
            a.update(counts[aid])
        if aid in latest_eligible:
            occurred, eligible = latest_eligible[aid]
            a["latest_live_at"] = occurred.astimezone(timezone.utc).isoformat()
            a["latest_live_status"] = "passed" if bool(eligible["passed"]) else "failed"
            a["latest_live_title"] = "Recorded run"
        live = latest_live.get(aid)
        if live is None:
            a["status"] = "no-live-run"
            a["last_run_at"] = None
        else:
            a["status"] = "passed" if bool(live.get("passed", False)) else "failed"
            a["last_run_at"] = live.get("timestamp")

    return list(agents.values())


def load_experiments_payload(
    repo_root: Path | None,
    *,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Export campaign.json + registry.jsonl (+ specs) for experiments.json."""
    if data_dir is not None:
        exp_dir = Path(data_dir) / "experiments"
    else:
        try:
            exp_dir = experiment_registry.resolve_experiments_dir(repo_root)
        except Exception:
            exp_dir = (record_root(repo_root) / "data" / "experiments") if repo_root else None

    if exp_dir is None or not exp_dir.is_dir():
        return {"available": False, "campaign": None, "hypotheses": []}

    camp_path = exp_dir / "campaign.json"
    reg_path = exp_dir / "registry.jsonl"
    if not camp_path.is_file() and not reg_path.is_file():
        return {"available": False, "campaign": None, "hypotheses": []}

    raw_camp: dict[str, Any] = {}
    if camp_path.is_file():
        try:
            loaded = json.loads(camp_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw_camp = loaded
        except Exception:
            raw_camp = {}

    campaign = {
        "status": raw_camp.get("status", "unknown"),
        "iteration": int(raw_camp.get("iteration", 0) or 0),
        "holdout_queries_used": int(raw_camp.get("holdout_queries_used", 0) or 0),
        "holdout_budget_cap": int(raw_camp.get("holdout_budget_cap", 6) or 6),
        "consecutive_no_promotion": int(raw_camp.get("consecutive_no_promotion", 0) or 0),
        "pr_url": raw_camp.get("pr_url"),
        "staging_sha": raw_camp.get("staging_sha"),
    }

    specs_by_id: dict[str, dict[str, Any]] = {}
    specs_dir = exp_dir / "specs"
    if specs_dir.is_dir():
        for sp in sorted(specs_dir.glob("*.json")):
            try:
                spec_data = json.loads(sp.read_text(encoding="utf-8"))
                if isinstance(spec_data, dict):
                    sid = str(spec_data.get("id") or sp.stem)
                    specs_by_id[sid] = spec_data
            except Exception:
                continue

    hypotheses: list[dict[str, Any]] = []
    if reg_path.is_file():
        try:
            lines = reg_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if not isinstance(row, dict):
                continue
            hid = str(row.get("id") or "")
            spec = specs_by_id.get(hid, {})
            hypotheses.append(
                {
                    "id": hid,
                    "family": str(row.get("family") or spec.get("family") or ""),
                    "title": str(row.get("title") or spec.get("title") or hid),
                    "branch": str(row.get("branch") or ""),
                    "decision": str(row.get("decision") or ""),
                    "iteration": row.get("iteration"),
                    "dev_before": row.get("dev_before"),
                    "dev_after": row.get("dev_after"),
                    "holdout": row.get("holdout"),
                    "reason": str(row.get("reason") or ""),
                    "pr_url": row.get("pr_url"),
                    "ts": str(row.get("ts") or ""),
                }
            )

    return {
        "available": True,
        "campaign": campaign,
        "hypotheses": hypotheses,
    }


def _derive_span_kind(span: dict[str, Any]) -> str:
    """Return a non-empty span kind, deriving one when producers omit it."""
    explicit = span.get("kind")
    if explicit is not None and str(explicit).strip():
        return str(explicit).strip()
    name = str(span.get("name") or "").strip()
    if name:
        return name
    event = str(span.get("event") or "").strip()
    if event:
        return event
    return "span"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def sanitize_span(span: dict[str, Any]) -> dict[str, Any]:
    """Preserve span event, name, span_id, kind, injected_ids, and numeric start/end times."""
    out: dict[str, Any] = {
        "event": str(span.get("event") or "span_end"),
        "name": redact_text(str(span.get("name") or "")),
        "span_id": redact_text(str(span.get("span_id") or "")),
        "kind": _derive_span_kind(span),
    }
    if "injected_ids" in span and span["injected_ids"] is not None:
        out["injected_ids"] = redact_obj(list(span["injected_ids"]))
    for time_key in ("start_time", "end_time"):
        val = span.get(time_key)
        if _is_number(val):
            out[time_key] = float(val)
    return out


def is_demo_trace(trace_id: str, name: str) -> bool:
    """Return True for legacy demo traces/spans (auth-happy / auth-timeout)."""
    return trace_id in DEMO_SPAN_NAMES or name in DEMO_SPAN_NAMES


def split_run_id(run_id: str) -> tuple[str | None, int | None]:
    """Extract (session_id, turn) from a run-<session>-<turn> identifier."""
    m = _RUN_TURN_RE.match(str(run_id or "").strip())
    if not m:
        return None, None
    return m.group("session"), int(m.group("turn"))


def epoch_to_iso(value: Any) -> str | None:
    """Convert a finite numeric epoch timestamp to an ISO-8601 UTC string ending in Z."""
    if not _is_number(value):
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


_QUOTED_RE = re.compile(r'"[^"\n]*"|(?<!\w)\'[^\'\n]*\'(?!\w)')
_WIN_PATH_RE = re.compile(r"[a-z]:[\\/][^\s,;:\"'()\[\]{}]+")
_POSIX_PATH_RE = re.compile(
    r"(?:(?:\.\.?|~)?[\\/][^\s,;:\"'()\[\]{}]+|(?<![a-z0-9._-])[a-z0-9._-]+[\\/][a-z0-9._\\/-]+)"
)
_HEX_SHA_RE = re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b")
_ISO_TS_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}(?:[t ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:z|[+-]\d{2}:?\d{2})?)?\b"
)
_INT_RE = re.compile(r"\b\d+\b")


def normalize_task_template(text: str | None) -> str:
    """Normalize a task/trace title into a deterministic clustering template."""
    s = (text or "").strip().lower()[:4096]
    if not s:
        return "untitled"
    s = _QUOTED_RE.sub("<str>", s)
    s = _WIN_PATH_RE.sub("<path>", s)
    s = _POSIX_PATH_RE.sub("<path>", s)
    s = _HEX_SHA_RE.sub("<sha>", s)
    s = _ISO_TS_RE.sub("<ts>", s)
    s = _INT_RE.sub("<n>", s)
    s = " ".join(s.split())
    if len(s) > 120:
        s = s[:120].rstrip()
    return s or "untitled"


def span_kind_signature(spans: list[dict[str, Any]] | None) -> str:
    """Return sorted kind:count signature deduplicated by non-empty span_id."""
    if not spans:
        return "none"
    seen_ids: set[str] = set()
    counts: dict[str, int] = {}
    for sp in spans:
        if not isinstance(sp, dict):
            continue
        sid = str(sp.get("span_id") or "").strip()
        if sid:
            if sid in seen_ids:
                continue
            seen_ids.add(sid)
        kind = _derive_span_kind(sp)
        counts[kind] = counts.get(kind, 0) + 1
    if not counts:
        return "none"
    return ",".join(f"{k}:{counts[k]}" for k in sorted(counts))


def _escape_pattern_part(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|")


def pattern_key(
    source: str | None,
    agent_id: str | None,
    task: str | None,
    spans: list[dict[str, Any]] | None,
    passed: bool | None,
) -> str:
    """Build deterministic clustering key: source|agent|template|span_sig|status."""
    src = (source or "").strip() or "unknown"
    agent = (agent_id or "").strip() or "unassigned"
    template = normalize_task_template(task)
    sig = span_kind_signature(spans)
    if passed is True:
        status = "pass"
    elif passed is False:
        status = "fail"
    else:
        status = "unknown"
    parts = [_escape_pattern_part(p) for p in (src, agent, template, sig, status)]
    return "|".join(parts)

