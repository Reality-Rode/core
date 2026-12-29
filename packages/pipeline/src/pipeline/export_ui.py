"""UI data exporter: real pipeline outputs to dashboard JSONs."""

from __future__ import annotations

import argparse
from collections import defaultdict
import datetime
import json
from pathlib import Path
import sys
from typing import Any

from knowledge.store import KnowledgeStore
from metrics.metrics import append_history

from .alignment import score_alignment
from .dashboard_export import (
    DEMO_SPAN_NAMES,
    build_agents,
    compute_consult_counts,
    compute_dashboard_metrics,
    discover_data_dirs,
    epoch_to_iso,
    is_demo_trace,
    is_workflow_complete_run,
    load_experiments_payload,
    load_live_runs,
    load_managed_workflow_traces,
    load_sessions,
    load_workflow_steps,
    load_workflows_catalog,
    pattern_key,
    sanitize_span,
    split_run_id,
)
from .dashboard_records import display_metadata, finalize_records
from .injection_benchmark import (
    run_benchmark as run_injection_benchmark,
    write_report as write_injection_benchmark_report,
)
from .injector import build_pack, reuse_frontmatter
from .org_resolver import confined_path
from .outcomes import load_outcomes, outcome_evals
from .redaction import redact_obj, redact_text
from .role_injection_export import records as role_injection_records, traces as role_injection_traces
from .schema import AgentRow, EvalRow, KnowledgeRow, MetricsFile, TraceRow


def _find_core_root() -> Path | None:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "pyproject.toml").is_file() and (p / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return p
    return None


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def _dedupe_spans(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate spans per trace by (span_id, event) preserving first-seen order; keep empty span_id."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for sp in spans:
        sid = str(sp.get("span_id") or "").strip()
        ev = str(sp.get("event") or "")
        if sid:
            key = (sid, ev)
            if key in seen:
                continue
            seen.add(key)
        out.append(sp)
    return out


def _team_views(kdir: Path, examples: Path | None, active_roles, org_id: str, excluded_ids=()) -> dict:
    """Project definitions independently of run history and of other organizations."""
    from .orgs import validate_template_tree
    from .team_maps import build_team_map, build_template_map

    views = {}
    try:
        views["current"] = build_team_map(
            kdir, active_role_ids=active_roles, organization_id=org_id, excluded_ids=excluded_ids,
        )
    except (OSError, ValueError):
        pass
    if examples is not None:
        for name in ("base-software-dev", "game-dev-studio"):
            template = examples / name
            try:
                validate_template_tree(template)
                if (template / "template.yaml").is_file():
                    views[name] = build_template_map(template)
            except (OSError, ValueError):
                continue
    return views


@reuse_frontmatter()
def export_ui(
    dest: Path,
    *,
    data_dir: Path | None = None,
    knowledge_dir: Path | None = None,
    org=None,
    startup: bool = False,
) -> dict[str, Any]:
    """Write Dashboard v2 JSON files under dest."""
    data_dir_overridden = data_dir is not None
    if startup:
        from .startup_benchmark import ROOT, eval_rows, run_suite

        if (knowledge_dir is not None or
                (org is not None and (org.org_id != "default" or org.code_root.resolve() != ROOT))):
            raise ValueError("The startup suite is specific to this checkout's default organization")
        startup_evals = eval_rows(run_suite())
    if org is not None and org.org_id != "default":
        if data_dir is not None or knowledge_dir is not None:
            raise ValueError("Organization path overrides are not allowed")
        data_dir, knowledge_dir = org.data_dir, org.knowledge_dir
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    org_id = org.org_id if org is not None else "default"
    repo_root = org.code_root if org is not None else _find_core_root()
    from .economics import export_economics
    if data_dir is None or (org is not None and org.org_id != "default"):
        from .usage import atomic, collect
        payload = collect(repo_root, org_id=org_id,
                          data_dir=org.data_dir if org is not None else repo_root / "data")
        atomic(dest / "usage.json", payload)
    _write_json(dest / "economics.json", redact_obj(export_economics(data_dir or repo_root / "data")))
    data_dirs = discover_data_dirs(repo_root, data_dir=data_dir)
    managed_runs, managed_ids = load_managed_workflow_traces(
        data_dirs, org_id=org_id,
    )

    from .flow import find_knowledge_dir

    kdir = Path(knowledge_dir) if knowledge_dir is not None else (org.knowledge_dir if org is not None else find_knowledge_dir())

    # Load role-injection evals/traces and live runs across worktrees (or explicit data_dir)
    manifest = org.manifest if org is not None else None
    role_evals_dir = confined_path(org.org_root, manifest.evals.role_evals) if manifest else None
    active_roles = manifest.active_roles if manifest else None
    role_evals = role_injection_records(
        knowledge_dir=kdir, evals_dir=role_evals_dir, active_roles=active_roles,
        include_trace_candidate=True,
    )
    role_traces = role_injection_traces(knowledge_dir=kdir, evals_dir=role_evals_dir, active_roles=active_roles)
    live_runs = load_live_runs(data_dirs, org_id=org_id)
    if managed_ids:
        live_runs = [
            row for row in live_runs
            if str(row.get("workflow_run_id") or "") not in managed_ids
            and split_run_id(str(row.get("id") or ""))[0] not in managed_ids
        ]

    # 1. knowledge.json with real per-doc consult_count
    consult_counts = compute_consult_counts(role_traces, live_runs)
    kdocs: list[dict[str, Any]] = []
    try:
        store = KnowledgeStore(kdir)
        for doc in store.search():
            content = getattr(doc, "_content", "") or ""
            if len(content) > 2048:
                content = content[:2048]
            kdocs.append(
                {
                    "id": doc.id,
                    "type": getattr(doc, "type", "doc"),
                    "owner": getattr(doc, "owner", ""),
                    "confidence": getattr(doc, "confidence", 0.0),
                    "tags": getattr(doc, "tags", []),
                    "source": getattr(doc, "source", ""),
                    "effective_from": str(getattr(doc, "effective_from", "")),
                    "content": content,
                    "consult_count": int(consult_counts.get(doc.id, 0)),
                }
            )
    except Exception:
        kdocs = []
    _write_json(dest / "knowledge.json", kdocs)
    for k in kdocs:
        KnowledgeRow.model_validate(k)

    # 2. metrics.json (honest metrics; injection_benchmark stays OUT of metrics.json and IN history.jsonl)
    dashboard = compute_dashboard_metrics(
        role_eval_records=role_evals,
        live_runs=live_runs,
        knowledge_docs=kdocs,
    )
    # Independent evidence belongs only to the selected checkout and organization.
    dashboard.update(load_outcomes(data_dir or repo_root / "data", org_id))
    from .review_metrics import load_reviews, summarize_reviews
    selected_data = data_dir or repo_root / "data"
    from .review_events import triage
    dashboard["reviews"] = summarize_reviews(load_reviews(selected_data, org_id))
    dashboard["reviews"]["unlinked"] = len(triage(selected_data, org_id)["legacy_unlinked"])
    from .review_cases import coverage
    dashboard["review_case_coverage"] = coverage(selected_data, org_id)
    if dashboard["silent_failure_rate"] is not None:
        dashboard["unavailable_reasons"].pop("silent_failure_rate", None)
    _write_json(dest / "metrics.json", dashboard)
    MetricsFile.model_validate(dashboard)

    history_entry = dict(dashboard)
    history_entry["job_outcomes"] = {
        key: value for key, value in dashboard["job_outcomes"].items() if key != "jobs"
    }
    try:
        suite_dir = confined_path(org.org_root, manifest.evals.injection_suite) if manifest else None
        bench_report = run_injection_benchmark(suite_dir=suite_dir, knowledge_dir=kdir, active_roles=active_roles)
        write_injection_benchmark_report(bench_report, dest / "injection_benchmark.json")
        history_entry["injection_benchmark"] = {
            "gate_passed": bool(bench_report["gate"]["passed"]),
            "tier1_pass_rate": bench_report["tiers"]["1"]["pass_rate"],
            "tier2_pass_rate": bench_report["tiers"]["2"]["pass_rate"],
            "tier3_pass_rate": bench_report["tiers"]["3"]["pass_rate"],
            "holdout_pass_rate": bench_report["splits"]["holdout"]["pass_rate"],
            "injection_micro_f1": bench_report["injection"]["micro_f1"],
            "routing_top1": bench_report["routing"]["top1_accuracy"],
            "routing_ece": bench_report["routing"]["ece"],
            "boundary_catch_rate": bench_report["boundary"]["violation_catch_rate"],
            "metamorphic_pass_rate": bench_report["metamorphic"]["overall_pass_rate"],
        }
    except Exception as exc:
        print(f"Warning: injection_benchmark failed during export_ui: {exc}", file=sys.stderr)
        _write_json(dest / "injection_benchmark.json", {"ok": False, "error": str(exc)})
    append_history(history_entry, dest / "history.jsonl")

    # Never publish source records. Only metrics.json contains safe per-job detail.
    (dest / "production.jsonl").write_text("", encoding="utf-8")

    # 3. Keep integrity controls separate from role-eval and production denominators.
    eval_dicts: list[dict[str, Any]] = []
    eval_candidates: dict[str, str] = {}

    def add_eval(source: str, row: dict[str, Any], native_id: str | None = None) -> None:
        metadata = display_metadata(source, row, org_id=org_id, native_id=native_id)
        ref = metadata.get("record_ref")
        if ref is not None and native_id is not None:
            eval_candidates[ref] = native_id
        eval_dicts.append({**row, **metadata})

    def add_controls(source: str, rows: list[dict[str, Any]]) -> None:
        for row in rows:
            add_eval(source, row)

    role_evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in role_evals:
        row = {**e, "task_id": redact_text(str(e.get("task_id") or ""))}
        native_id = row.pop("_trace_candidate", None)
        if isinstance(native_id, str) and native_id:
            role_evidence[native_id].append(e)
        add_eval("role_check", row, native_id)
    for r in live_runs:
        passed = bool(r.get("passed", False))
        source = "completion" if is_workflow_complete_run(r) else "live_run"
        add_eval(
            source,
            {
                "task_id": redact_text(str(r.get("task_id") or "")),
                "agent_id": str(r.get("agent_id") or "unknown-role"),
                "passed": passed,
                "score": float(r.get("score", 1.0 if passed else 0.0)),
                "faults": list(r.get("faults") or ([] if passed else ["role-injection"])),
                "timestamp": r.get("timestamp"),
            },
            r.get("id"),
        )
    # An integrity control is an evaluation, never a member of the agent inventory.
    agents_list = build_agents(eval_dicts, live_runs)
    add_controls("verification", outcome_evals())
    if startup:
        add_controls("startup", startup_evals)
    if not data_dir_overridden:
        from .review_replay import eval_rows as review_evals
        add_controls("review-replay", review_evals(selected_data, org_id))
        from .studio_playtest import eval_rows as studio_playtest_evals

        add_controls("playtest", studio_playtest_evals(repo_root, org=org))
        if org_id == "default" and (org is None or org.data_dir == repo_root / "data"):
            from harness.studio_evaluation import controls as studio_evaluation_controls

            add_controls("studio", studio_evaluation_controls())
            if knowledge_dir is None:
                from .creative_memory_checks import controls as creative_memory_controls
                from .workflow_recovery_checks import controls as workflow_recovery_controls
                from .action_checks import controls as action_approval_controls
                from .shadow_scenarios import controls as shadowing_controls
                from .portability_checks import controls as portability_controls
                from .independent_trials import controls as trial_controls

                add_controls("recovery", workflow_recovery_controls())
                add_controls("memory", creative_memory_controls())
                add_controls("approval", action_approval_controls())
                add_controls("shadowing", shadowing_controls())
                add_controls("portability", portability_controls())
                add_controls("trial", trial_controls())

    # 4. agents.json derived from evals + live run status/timestamps
    _write_json(dest / "agents.json", agents_list)
    for a in agents_list:
        AgentRow.model_validate(a)

    # 5. traces.json (skip legacy auth-happy/auth-timeout demo spans; preserve kind and injected_ids)
    traces_out: list[dict[str, Any]] = []
    traces_path: Path | None = None
    if repo_root:
        cand = (org.traces_dir if org is not None and org.org_id != "default" else repo_root / "traces") / "policy-spans.jsonl"
        if cand.exists():
            traces_path = cand
    if not traces_path and (org is None or org.org_id == "default"):
        for cand in [
            Path("packages/runtime/traces/spans.jsonl"),
            Path("core/traces/spans.jsonl"),
            Path(__file__).resolve().parents[4] / "traces" / "policy-spans.jsonl",
        ]:
            if cand.exists():
                traces_path = cand
                break
    if traces_path:
        raw_records: list[dict[str, Any]] = []
        for line in traces_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if isinstance(rec, dict):
                raw_records.append(rec)

        # Pass 1: collect demo trace_ids from trace_start/trace_end or DEMO_SPAN_NAMES
        demo_trace_ids: set[str] = set()
        for rec in raw_records:
            tid = str(rec.get("trace_id") or "")
            tname = str(rec.get("name") or "")
            ev = str(rec.get("event") or "")
            if not tid:
                continue
            if ev in ("trace_start", "trace_end") and is_demo_trace(tid, tname):
                demo_trace_ids.add(tid)
            elif tid in DEMO_SPAN_NAMES or tname in DEMO_SPAN_NAMES:
                demo_trace_ids.add(tid)

        # Pass 2: group non-demo runtime traces, prefer trace_start/trace_end name, dedupe spans
        by_trace: dict[str, dict[str, Any]] = {}
        trace_order: list[str] = []
        for rec in raw_records:
            tid = str(rec.get("trace_id") or "")
            tname = str(rec.get("name") or "")
            ev = str(rec.get("event") or "")
            if not tid or tid in demo_trace_ids or is_demo_trace(tid, tname):
                continue
            if tid not in by_trace:
                by_trace[tid] = {
                    "id": tid,
                    "name": "",
                    "has_trace_name": False,
                    "trace_start_time": None,
                    "min_span_start": None,
                    "spans": [],
                }
                trace_order.append(tid)
            entry = by_trace[tid]
            if ev in ("trace_start", "trace_end") and tname:
                if not entry["has_trace_name"]:
                    entry["name"] = tname
                    entry["has_trace_name"] = True
            elif tname and not entry["name"]:
                entry["name"] = tname
            if ev == "trace_start":
                st = rec.get("start_time")
                if isinstance(st, (int, float)) and not isinstance(st, bool) and entry["trace_start_time"] is None:
                    entry["trace_start_time"] = float(st)
            if ev in ("span_start", "span_end"):
                sp = sanitize_span(rec)
                entry["spans"].append(sp)
                st = sp.get("start_time")
                if isinstance(st, (int, float)) and not isinstance(st, bool):
                    if entry["min_span_start"] is None or float(st) < entry["min_span_start"]:
                        entry["min_span_start"] = float(st)

        for tid in trace_order:
            entry = by_trace[tid]
            deduped = _dedupe_spans(entry["spans"])
            ts_val = entry["trace_start_time"] if entry["trace_start_time"] is not None else entry["min_span_start"]
            row: dict[str, Any] = {
                "id": tid,
                "name": redact_text(entry["name"]),
                "agent_id": None,
                "task_id": None,
                "passed": None,
                "reason": None,
                "spans": redact_obj(deduped),
                "source": "runtime_span",
                "session_id": None,
                "turn": None,
                "timestamp": epoch_to_iso(ts_val),
                "score": None,
            }
            row["pattern_key"] = pattern_key(
                row["source"], row["agent_id"], row["name"], row["spans"], row["passed"]
            )
            traces_out.append(row)

    linked_role_trace_ids: set[str] = set()
    for tr in role_traces:
        if is_demo_trace(str(tr.get("id") or ""), str(tr.get("name") or "")):
            continue
        agent_id = tr.get("agent_id")
        task_id = tr.get("task_id")
        passed = tr.get("passed")
        trace_id = str(tr.get("id") or "")
        candidates = role_evidence.get(trace_id, [])
        ev_rec = None
        if (
            len(candidates) == 1
            and agent_id and candidates[0].get("agent_id") == agent_id
            and task_id and candidates[0].get("task_id") == task_id
            and isinstance(passed, bool) and candidates[0].get("passed") is passed
            and (tr.get("timestamp") is None or tr["timestamp"] == candidates[0].get("timestamp"))
        ):
            ev_rec = candidates[0]
            linked_role_trace_ids.add(trace_id)
        raw_score = ev_rec.get("score") if ev_rec else None
        if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
            score = float(raw_score)
        else:
            score = 1.0 if passed else 0.0
        ts = str(ev_rec.get("timestamp")) if (ev_rec and ev_rec.get("timestamp")) else None
        spans = _dedupe_spans(
            [sanitize_span(s) for s in (tr.get("spans") or []) if not is_demo_trace("", str(s.get("name") or ""))]
        )
        raw_tr_reason = tr.get("reason")
        redacted_tr_task = redact_text(str(task_id)) if task_id is not None else None
        row = {
            "id": trace_id,
            "name": redact_text(str(tr.get("name") or "")),
            "agent_id": agent_id,
            "task_id": redacted_tr_task,
            "passed": passed,
            "reason": redact_text(str(raw_tr_reason)) if raw_tr_reason is not None else None,
            "spans": redact_obj(spans),
            "source": "injector_eval",
            "session_id": None,
            "turn": None,
            "timestamp": ts,
            "score": score,
        }
        row["pattern_key"] = pattern_key(
            row["source"], agent_id, redacted_tr_task or row["name"], row["spans"], passed
        )
        traces_out.append(row)

    for r in live_runs:
        rid = str(r.get("id") or "")
        rname = str(r.get("name") or r.get("task_id") or "")
        if is_demo_trace(rid, rname):
            continue
        agent_id = str(r.get("agent_id") or "unknown-role")
        task_id = str(r.get("task_id") or "")
        passed = bool(r.get("passed", False))
        parsed_sid, parsed_turn = split_run_id(rid)
        raw_sid = r.get("session_id")
        session_id = str(raw_sid).strip() if raw_sid is not None and str(raw_sid).strip() else parsed_sid
        raw_turn = r.get("turn")
        if isinstance(raw_turn, int) and not isinstance(raw_turn, bool):
            turn = raw_turn
        else:
            turn = parsed_turn
        raw_score = r.get("score")
        if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
            score = float(raw_score)
        else:
            score = 1.0 if passed else 0.0
        ts = str(r.get("timestamp")) if r.get("timestamp") else None
        spans = _dedupe_spans(
            [sanitize_span(s) for s in (r.get("spans") or []) if not is_demo_trace("", str(s.get("name") or ""))]
        )
        raw_reason = r.get("reason")
        redacted_rname = redact_text(rname)
        redacted_task_id = redact_text(task_id)
        row = {
            "id": rid,
            "name": redacted_rname,
            "agent_id": agent_id,
            "task_id": redacted_task_id,
            "passed": passed,
            "reason": redact_text(str(raw_reason)) if raw_reason is not None else None,
            "spans": redact_obj(spans),
            "source": "live_session",
            "session_id": session_id,
            "turn": turn,
            "timestamp": ts,
            "score": score,
        }
        row["pattern_key"] = pattern_key(
            row["source"], agent_id, redacted_task_id or redacted_rname, row["spans"], passed
        )
        traces_out.append(row)

    proposals: list[dict[str, Any]] = []
    try:
        pdir = kdir / "proposals"
        if pdir.is_dir():
            for md in sorted(pdir.glob("*.md")):
                text = md.read_text(encoding="utf-8")
                doc_id = ""
                if "id: " in text:
                    doc_id = text.split("id: ")[1].split("\n")[0].strip()
                body = text[:2000] if len(text) > 2000 else text
                proposals.append({"id": doc_id or md.stem, "path": md.name, "body": body})
    except Exception:
        proposals = []
    _write_json(dest / "proposals.json", proposals)
    _write_json(dest / "traces.json", traces_out)
    for t in traces_out:
        TraceRow.model_validate(t)

    # The trace URL identifies only an ID, so reject duplicates even across sources.
    traces_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for trace in traces_out:
        traces_by_id[trace["id"]].append(trace)
    eval_trace_sources = {"role_check": "injector_eval", "live_run": "live_session", "completion": "live_session"}
    for row in eval_dicts:
        candidate = eval_candidates.get(row.get("record_ref", ""))
        matching = traces_by_id.get(candidate, []) if candidate else []
        if len(matching) != 1:
            continue
        trace = matching[0]
        source = row["source"]
        if (
            trace["source"] == eval_trace_sources.get(source)
            and trace["agent_id"] == row["agent_id"]
            and trace["task_id"] == row["task_id"]
            and trace["passed"] is row["passed"]
            and (source != "role_check" or candidate in linked_role_trace_ids)
        ):
            row["trace_ref"] = candidate

    eval_dicts = finalize_records(eval_dicts)
    _write_json(dest / "evals.json", eval_dicts)
    for e in eval_dicts:
        EvalRow.model_validate(e)

    # 6. workflow.json: managed run traces and compatibility views for legacy sessions
    try:
        workflow_id = org.manifest.default_workflow if org is not None and org.manifest else "feature-delivery"
        workflows_catalog = load_workflows_catalog(kdir, org_id=org_id)
        workflow_steps = next(
            (workflow["steps"] for workflow in workflows_catalog if workflow["id"] == workflow_id),
            [],
        )
        if not workflow_steps and workflow_id is not None:
            workflow_steps = load_workflow_steps(kdir, workflow_id)
        sessions = load_sessions(
            data_dirs, live_runs, workflow_steps, knowledge_dir=kdir,
            org_id=org_id,
            managed_ids=managed_ids, workflows_catalog=workflows_catalog,
        )
        wf: dict[str, Any] = {}
        if sessions:
            wf = dict(sessions[0])
        elif not managed_runs and workflow_steps:
            pack = build_pack(kdir, role_id=workflow_steps[0], task="plan a feature", budget_notes=4)
            forbidden = pack.get("forbidden", [])
            alignment = score_alignment(
                forbidden,
                [],
                pack.get("required_ids", []),
                pack.get("injected_ids", []),
            )
            wf = {
                "workflow_id": workflow_id,
                "step": "plan" if workflow_id == "feature-delivery" else 0,
                "role_id": pack.get("role_id"),
                "model_hint": pack.get("model_hint"),
                "model_hints": pack.get("model_hints") or {},
                "injected_ids": pack.get("injected_ids", []),
                "omitted_ids": pack.get("omitted_ids", []),
                "alignment": alignment,
                "steps": [
                    {"index": idx, "role_id": role, "status": "current" if idx == 0 else "pending"}
                    for idx, role in enumerate(workflow_steps)
                ],
                "turns": [],
            }
        wf.update(sessions=sessions, workflows=workflows_catalog, managed_runs=managed_runs,
                  default_workflow=workflow_id)
    except Exception as exc:
        wf = {"ok": False, "error": str(exc)}
    wf["generated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    wf = redact_obj(wf)
    use_default_settings = org_id == "default" and knowledge_dir is None and not data_dir_overridden
    try:
        examples = repo_root / "templates" if use_default_settings else None
        wf["team_maps"] = _team_views(kdir, examples, active_roles, org_id, manifest.excluded_ids if manifest else ())
    except Exception:
        # A malformed definition must not suppress otherwise usable run history.
        wf["team_maps"] = {}
    from .team_maps import export_teams, installed_teams, workflow_team_id

    history_teams: list[dict] = []
    current_team_map = wf["team_maps"].get("current", {})
    if wf["team_maps"] and (manifest is not None or use_default_settings):
        team_root = repo_root if use_default_settings else org.org_root
        try:
            teams, writable = installed_teams(team_root, manifest)
        except ValueError:
            # Preserve manifest teams for display, with no inferred history when
            # the local directory could contain another workflow membership.
            teams, writable = list(manifest.teams) if manifest else None, set()
            catalog_valid = False
        else:
            catalog_valid = manifest is None or manifest.status == "active"
        if teams is not None:
            wf["teams"] = export_teams(teams, current_team_map)
            if catalog_valid:
                history_teams = wf["teams"]
            # Only locally installed teams with workflow-derived membership
            # can accept an explicit assignment from Studio.
            wf["workflow_assignment_team_ids"] = [
                team["id"] for team in wf["teams"] if catalog_valid and team["id"] in writable
            ]
    managed_workflows = {
        workflow["id"] for workflow in current_team_map.get("workflows", [])
        if workflow["communication"] is not None
    }
    for run in wf.get("managed_runs", []):
        # New snapshots pin their attribution, including an explicit null.
        # Infer only for pre-attribution records, in the public projection.
        if "team_id" not in run:
            run["team_id"] = (
                workflow_team_id(history_teams, run["workflow_id"])
                if run["organization_id"] == org_id and run["workflow_id"] in managed_workflows else None
            )
    _write_json(dest / "workflow.json", wf)

    # 7. experiments.json
    experiments_payload = load_experiments_payload(repo_root, data_dir=data_dir)
    from .review_experiments import public_reports
    trials = public_reports(selected_data, org_id)
    if trials:
        experiments_payload["review_trials"] = trials
    _write_json(dest / "experiments.json", experiments_payload)

    return {
        "metrics": dashboard,
        "knowledge": len(kdocs),
        "evals": len(eval_dicts),
        "agents": len(agents_list),
        "traces": len(traces_out),
        "experiments": len(experiments_payload.get("hypotheses") or []),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export Reality Rode pipeline outputs to dashboard JSON files.")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Destination directory for exported JSON files (default: dashboard/public/data).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Read live runs and sessions only from this directory instead of aggregating worktrees.",
    )
    parser.add_argument(
        "--knowledge-dir",
        type=Path,
        default=None,
        help="Override knowledge directory path.",
    )
    parser.add_argument("--org", default=None)
    parser.add_argument("--startup", action="store_true", help="Include a fresh default-org startup dev screen")
    parser.add_argument("--repo", type=Path, default=None, help="RealityRode code root")
    args = parser.parse_args(argv)
    from .org_context import resolve_org
    from .org_resolver import select_org
    try:
        selected = select_org(args.org, pointer=Path.home() / ".reality-rode" / "active-org")
        org = resolve_org(args.repo or _find_core_root(), selected)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    dest = args.out if args.out is not None else org.code_root / "dashboard" / "public" / "data"
    if args.out is None and selected != "default":
        dest = org.code_root / "dashboard" / "public" / "data" / "orgs" / selected
    export_ui(dest, data_dir=args.data_dir, knowledge_dir=args.knowledge_dir, org=org, startup=args.startup)
    print(f"Wrote UI data to {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

