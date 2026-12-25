"""UI data exporter: real pipeline outputs to dashboard JSONs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .flow import run_flow
from .run_cases import run_cases
from knowledge.store import KnowledgeStore
from metrics.metrics import (
    EvalRun,
    KnowledgeConsult,
    ProductionOutcome,
    append_history,
    compute_all_metrics,
)
from .schema import MetricsFile, KnowledgeRow, EvalRow, AgentRow, TraceRow
from .injector import build_pack
from .alignment import score_alignment
from .role_injection_export import records
from .injection_benchmark import run_benchmark as run_injection_benchmark, write_report as write_injection_benchmark_report


def _find_core_root() -> Path | None:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "knowledge" / "policy-auth.md").exists():
            return p
    return None


def _load_role_runs(data_dir: Path | None) -> list[dict[str, Any]]:
    if not data_dir:
        return []
    runs_path = data_dir / "role-runs.jsonl"
    if not runs_path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in runs_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            if isinstance(rec, dict):
                rows.append(rec)
        except Exception:
            continue
    return rows


def _newest_session_state(data_dir: Path | None) -> dict[str, Any] | None:
    if not data_dir:
        return None
    sess_dir = data_dir / "role-sessions"
    if not sess_dir.is_dir():
        return None
    candidates = [p for p in sess_dir.glob("*.json") if p.is_file()]
    if not candidates:
        return None
    newest = max(candidates, key=lambda p: p.stat().st_mtime)
    try:
        data = json.loads(newest.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def export_ui(dest: Path, *, data_dir: Path | None = None, knowledge_dir: Path | None = None) -> dict[str, Any]:
    """Write metrics.json, knowledge.json, evals.json, agents.json, traces.json under dest."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    repo_root = _find_core_root()
    resolved_data_dir = Path(data_dir) if data_dir is not None else (repo_root / "data" if repo_root else None)

    # 1. metrics.json from policy eval cases (plus knowledge corpus)
    payload = run_flow()
    case_recs = run_cases()
    case_evals = [
        EvalRun(
            task_id=r["task_id"],
            agent_id=r["agent_id"],
            passed=r["passed"],
            score=float(r["score"]),
            faults=list(r.get("faults") or []),
            timestamp=str(r.get("timestamp") or ""),
        )
        for r in case_recs
    ]
    case_prods = [
        ProductionOutcome(
            task_id=r["task_id"],
            agent_id=r["agent_id"],
            verified_success=bool(r["passed"]),
            silent_failure=not bool(r["passed"]),
            timestamp=str(r.get("timestamp") or ""),
        )
        for r in case_recs
    ]
    consults = [
        KnowledgeConsult(
            run_id=r["task_id"],
            doc_id="consult",
            used=bool(r.get("knowledge_used")),
        )
        for r in case_recs
    ]
    dashboard = compute_all_metrics(case_evals, case_prods, consults, [])
    (dest / "metrics.json").write_text(json.dumps(dashboard, indent=2), encoding="utf-8")
    MetricsFile.model_validate(dashboard)
    history_entry = dict(dashboard)
    try:
        bench_report = run_injection_benchmark(knowledge_dir=knowledge_dir)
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
    except Exception:
        pass
    append_history(history_entry, dest / "history.jsonl")

    # Read live role-runs AFTER metrics are computed so live misses never move catch rate.
    live_runs = _load_role_runs(resolved_data_dir)

    # production.jsonl from case_prods
    prod_lines = []
    for p in case_prods:
        prod_lines.append(
            json.dumps(
                {
                    "task_id": p.task_id,
                    "agent_id": p.agent_id,
                    "verified_success": p.verified_success,
                    "silent_failure": p.silent_failure,
                    "timestamp": p.timestamp,
                }
            )
        )
    (dest / "production.jsonl").write_text("\n".join(prod_lines) + "\n", encoding="utf-8")

    # 2. knowledge.json from KnowledgeStore
    try:
        from .flow import find_knowledge_dir
        kdir = Path(knowledge_dir) if knowledge_dir is not None else find_knowledge_dir()
        store = KnowledgeStore(kdir)
        kdocs = []
        for doc in store.search():
            content = getattr(doc, "_content", "") or ""
            if len(content) > 2048:
                content = content[:2048]
            consult_count = sum(1 for r in case_recs if r.get("knowledge_used"))
            kdocs.append({
                "id": doc.id,
                "type": getattr(doc, "type", "doc"),
                "owner": getattr(doc, "owner", ""),
                "confidence": getattr(doc, "confidence", 0.0),
                "tags": getattr(doc, "tags", []),
                "source": getattr(doc, "source", ""),
                "effective_from": str(getattr(doc, "effective_from", "")),
                "content": content,
                "consult_count": consult_count,
            })
    except Exception:
        kdocs = []
    (dest / "knowledge.json").write_text(json.dumps(kdocs, indent=2), encoding="utf-8")
    for k in kdocs:
        KnowledgeRow.model_validate(k)

    # 3. evals.json from policy cases + fixed role-injection suite + live role-runs
    eval_dicts = list(case_recs) + records(knowledge_dir=knowledge_dir)
    for r in live_runs:
        passed = bool(r.get("passed", False))
        eval_dicts.append({
            "task_id": str(r.get("task_id") or ""),
            "agent_id": str(r.get("agent_id") or "unknown-role"),
            "passed": passed,
            "score": float(r.get("score", 1.0 if passed else 0.0)),
            "faults": list(r.get("faults") or ([] if passed else ["role-injection"])),
            "timestamp": r.get("timestamp"),
        })
    (dest / "evals.json").write_text(json.dumps(eval_dicts, indent=2), encoding="utf-8")
    for e in eval_dicts:
        EvalRow.model_validate(e)

    # 4. agents.json derived from evals only
    agents: dict[str, dict] = {}
    for e in eval_dicts:
        aid = e["agent_id"]
        passed = bool(e["passed"])
        if aid not in agents:
            agents[aid] = {
                "id": aid,
                "name": aid,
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
    agents_list = list(agents.values())
    (dest / "agents.json").write_text(json.dumps(agents_list, indent=2), encoding="utf-8")
    for a in agents_list:
        AgentRow.model_validate(a)

    # 5. traces.json
    traces_path = None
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
    traces_out: list[dict] = []
    if traces_path:
        from collections import defaultdict
        by_trace: dict[str, dict] = defaultdict(lambda: {"id": "", "name": "", "spans": []})
        for line in traces_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                tid = rec.get("trace_id")
                if not tid:
                    continue
                if tid not in by_trace:
                    by_trace[tid]["id"] = tid
                    by_trace[tid]["name"] = rec.get("name", "")
                if rec.get("event") in ("span_start", "span_end"):
                    by_trace[tid]["spans"].append({
                        "event": rec.get("event"),
                        "name": rec.get("name", ""),
                        "span_id": rec.get("span_id", ""),
                    })
            except Exception:
                continue
        traces_out = list(by_trace.values())
    # Policy-case spans (knowledge consult) always ship, even without a spans.jsonl file.
    for rec in case_recs:
        traces_out.append(
            {
                "id": rec.get("case_id") or rec["task_id"],
                "name": rec["task_id"],
                "agent_id": rec["agent_id"],
                "task_id": rec["task_id"],
                "passed": rec["passed"],
                "reason": rec.get("reason"),
                "spans": rec.get("spans") or [],
            }
        )
    # append role injection traces (extend only, before write)
    from .role_injection_export import traces
    traces_out.extend(traces(knowledge_dir=knowledge_dir))
    for r in live_runs:
        traces_out.append({
            "id": str(r.get("id") or ""),
            "name": str(r.get("name") or r.get("task_id") or ""),
            "agent_id": str(r.get("agent_id") or "unknown-role"),
            "task_id": str(r.get("task_id") or ""),
            "passed": bool(r.get("passed", False)),
            "reason": r.get("reason"),
            "spans": list(r.get("spans") or []),
        })

    proposals = []
    try:
        from .flow import find_knowledge_dir

        pdir = find_knowledge_dir() / "proposals"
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
    (dest / "proposals.json").write_text(json.dumps(proposals, indent=2), encoding="utf-8")
    (dest / "traces.json").write_text(json.dumps(traces_out, indent=2), encoding="utf-8")
    for t in traces_out:
        TraceRow.model_validate(t)

    # workflow.json: newest live session file if present, else planner sample
    try:
        newest = _newest_session_state(resolved_data_dir)
        if newest is not None:
            alignment = newest.get("last_alignment") or score_alignment(
                list(newest.get("forbidden") or []),
                [],
                list(newest.get("required_ids") or []),
                list(newest.get("injected_ids") or []),
            )
            wf = {
                "workflow_id": newest.get("workflow_id", "feature-delivery"),
                "step": newest.get("step", 0),
                "role_id": newest.get("role_id"),
                "model_hint": newest.get("model_hint"),
                "injected_ids": list(newest.get("injected_ids") or []),
                "omitted_ids": list(newest.get("omitted_ids") or []),
                "alignment": alignment,
            }
        else:
            from .flow import find_knowledge_dir
            kdir = Path(knowledge_dir) if knowledge_dir is not None else find_knowledge_dir()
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
            }
        (dest / "workflow.json").write_text(json.dumps(wf, indent=2), encoding="utf-8")
    except Exception as e:
        (dest / "workflow.json").write_text(json.dumps({"ok": False, "error": str(e)}, indent=2), encoding="utf-8")

    return {"metrics": dashboard, "knowledge": len(kdocs), "evals": len(eval_dicts), "agents": len(agents_list), "traces": len(traces_out)}


def main() -> None:
    dest = Path(__file__).resolve().parents[4] / "dashboard" / "public" / "data"
    export_ui(dest)
    print(f"Wrote UI data to {dest}")


if __name__ == "__main__":
    main()


