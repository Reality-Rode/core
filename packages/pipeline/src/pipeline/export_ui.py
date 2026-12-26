"""UI data exporter: real pipeline outputs to dashboard JSONs."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import Any

from knowledge.store import KnowledgeStore
from metrics.metrics import append_history

from .alignment import score_alignment
from .dashboard_export import (
    build_agents,
    compute_consult_counts,
    compute_dashboard_metrics,
    discover_data_dirs,
    is_demo_trace,
    load_experiments_payload,
    load_live_runs,
    load_sessions,
    load_workflow_steps,
    sanitize_span,
)
from .injection_benchmark import (
    run_benchmark as run_injection_benchmark,
    write_report as write_injection_benchmark_report,
)
from .injector import build_pack
from .role_injection_export import records as role_injection_records, traces as role_injection_traces
from .schema import AgentRow, EvalRow, KnowledgeRow, MetricsFile, TraceRow


def _find_core_root() -> Path | None:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "knowledge" / "policy-auth.md").exists():
            return p
    return None


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def export_ui(
    dest: Path,
    *,
    data_dir: Path | None = None,
    knowledge_dir: Path | None = None,
) -> dict[str, Any]:
    """Write Dashboard v2 JSON files under dest."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    repo_root = _find_core_root()
    data_dirs = discover_data_dirs(repo_root, data_dir=data_dir)

    from .flow import find_knowledge_dir

    kdir = Path(knowledge_dir) if knowledge_dir is not None else find_knowledge_dir()

    # Load role-injection evals/traces and live runs across worktrees (or explicit data_dir)
    role_evals = role_injection_records(knowledge_dir=kdir)
    role_traces = role_injection_traces(knowledge_dir=kdir)
    live_runs = load_live_runs(data_dirs)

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
    _write_json(dest / "metrics.json", dashboard)
    MetricsFile.model_validate(dashboard)

    history_entry = dict(dashboard)
    try:
        bench_report = run_injection_benchmark(knowledge_dir=kdir)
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

    # Keep production.jsonl present (empty when no verified production outcomes exist)
    (dest / "production.jsonl").write_text("", encoding="utf-8")

    # 3. evals.json from role-injection suite + live role-runs
    eval_dicts: list[dict[str, Any]] = list(role_evals)
    for r in live_runs:
        passed = bool(r.get("passed", False))
        eval_dicts.append(
            {
                "task_id": str(r.get("task_id") or ""),
                "agent_id": str(r.get("agent_id") or "unknown-role"),
                "passed": passed,
                "score": float(r.get("score", 1.0 if passed else 0.0)),
                "faults": list(r.get("faults") or ([] if passed else ["role-injection"])),
                "timestamp": r.get("timestamp"),
            }
        )
    _write_json(dest / "evals.json", eval_dicts)
    for e in eval_dicts:
        EvalRow.model_validate(e)

    # 4. agents.json derived from evals + live run status/timestamps
    agents_list = build_agents(eval_dicts, live_runs)
    _write_json(dest / "agents.json", agents_list)
    for a in agents_list:
        AgentRow.model_validate(a)

    # 5. traces.json (skip legacy auth-happy/auth-timeout demo spans; preserve kind and injected_ids)
    traces_out: list[dict[str, Any]] = []
    traces_path: Path | None = None
    if repo_root:
        cand = repo_root / "traces" / "policy-spans.jsonl"
        if cand.exists():
            traces_path = cand
    if not traces_path:
        for cand in [
            Path("packages/runtime/traces/spans.jsonl"),
            Path("core/traces/spans.jsonl"),
            Path(__file__).resolve().parents[4] / "traces" / "policy-spans.jsonl",
        ]:
            if cand.exists():
                traces_path = cand
                break
    if traces_path:
        by_trace: dict[str, dict[str, Any]] = defaultdict(lambda: {"id": "", "name": "", "spans": []})
        for line in traces_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            tid = str(rec.get("trace_id") or "")
            tname = str(rec.get("name") or "")
            if not tid or is_demo_trace(tid, tname):
                continue
            if tid not in by_trace:
                by_trace[tid]["id"] = tid
                by_trace[tid]["name"] = tname
            if rec.get("event") in ("span_start", "span_end"):
                by_trace[tid]["spans"].append(sanitize_span(rec))
        traces_out.extend(by_trace.values())

    for tr in role_traces:
        if is_demo_trace(str(tr.get("id") or ""), str(tr.get("name") or "")):
            continue
        traces_out.append(
            {
                "id": str(tr.get("id") or ""),
                "name": str(tr.get("name") or ""),
                "agent_id": tr.get("agent_id"),
                "task_id": tr.get("task_id"),
                "passed": tr.get("passed"),
                "reason": tr.get("reason"),
                "spans": [sanitize_span(s) for s in (tr.get("spans") or []) if not is_demo_trace("", str(s.get("name") or ""))],
            }
        )

    for r in live_runs:
        rid = str(r.get("id") or "")
        rname = str(r.get("name") or r.get("task_id") or "")
        if is_demo_trace(rid, rname):
            continue
        traces_out.append(
            {
                "id": rid,
                "name": rname,
                "agent_id": str(r.get("agent_id") or "unknown-role"),
                "task_id": str(r.get("task_id") or ""),
                "passed": bool(r.get("passed", False)),
                "reason": r.get("reason"),
                "spans": [sanitize_span(s) for s in (r.get("spans") or []) if not is_demo_trace("", str(s.get("name") or ""))],
            }
        )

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

    # 6. workflow.json: backward-compatible top-level fields + sessions[]
    try:
        workflow_steps = load_workflow_steps(kdir, "feature-delivery")
        sessions = load_sessions(data_dirs, live_runs, workflow_steps)
        if sessions:
            newest = sessions[0]
            wf: dict[str, Any] = dict(newest)
            wf["sessions"] = sessions
        else:
            pack = build_pack(kdir, role_id="role-planner", task="plan a feature", budget_notes=4)
            forbidden = pack.get("forbidden", [])
            alignment = score_alignment(
                forbidden,
                [],
                pack.get("required_ids", []),
                pack.get("injected_ids", []),
            )
            wf = {
                "workflow_id": "feature-delivery",
                "step": "plan",
                "role_id": pack.get("role_id"),
                "model_hint": pack.get("model_hint"),
                "injected_ids": pack.get("injected_ids", []),
                "omitted_ids": pack.get("omitted_ids", []),
                "alignment": alignment,
                "steps": [
                    {"index": idx, "role_id": role, "status": "current" if idx == 0 else "pending"}
                    for idx, role in enumerate(workflow_steps)
                ],
                "turns": [],
                "sessions": [],
            }
        _write_json(dest / "workflow.json", wf)
    except Exception as exc:
        _write_json(dest / "workflow.json", {"ok": False, "error": str(exc)})

    # 7. experiments.json
    experiments_payload = load_experiments_payload(repo_root, data_dir=data_dir)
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
    args = parser.parse_args(argv)
    dest = args.out if args.out is not None else Path(__file__).resolve().parents[4] / "dashboard" / "public" / "data"
    export_ui(dest, data_dir=args.data_dir, knowledge_dir=args.knowledge_dir)
    print(f"Wrote UI data to {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
