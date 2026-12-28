"""Run YAML-lite eval cases with the policy agent."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness.faults import TimeoutFault
from harness.runner import EvalRunner, to_eval_record
from realityrode_runtime.policy_agent import policy_agent
from realityrode_runtime.tracing import emit_case_spans

CASES: list[dict[str, Any]] = [
    {
        "id": "auth-happy",
        "task": "external API auth",
        "expected": {"auth_policy": "oauth2"},
        "faults": [],
    },
    {
        "id": "auth-timeout",
        "task": "external API auth",
        "expected": {"auth_policy": "oauth2"},
        "faults": ["timeout"],
    },
]


def _faults(names: list[str]):
    out = []
    for name in names:
        if name == "timeout":
            out.append(TimeoutFault(delay=0.01, prob=1.0))
    return out


def run_cases(cases: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    runner = EvalRunner()
    records = []
    # traces path: find the checkout and write /traces/policy-spans.jsonl
    here = Path(__file__).resolve()
    traces_dir = None
    for parent in here.parents:
        if (parent / "pyproject.toml").is_file() and (parent / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            traces_dir = parent / "traces"
            break
    if traces_dir is None:
        traces_dir = Path("traces")
    traces_path = traces_dir / "policy-spans.jsonl"
    for case in cases or CASES:
        res = runner.run_single(
            policy_agent,
            case["task"],
            expected=case["expected"],
            faults=_faults(case.get("faults") or []),
        )
        rec = to_eval_record(res, agent_id="policy", faults=case.get("faults") or [])
        rec["case_id"] = case["id"]
        rec["passed"] = res.passed
        rec["reason"] = res.reason
        if isinstance(res.output, dict) and "used" in res.output:
            rec["knowledge_used"] = bool(res.output["used"])
        rec["spans"] = [
            {"event": "span_start", "name": "agent_run", "span_id": f"{case['id']}-agent", "kind": "agent"},
            {
                "event": "span_end",
                "name": "knowledge_consult",
                "span_id": f"{case['id']}-knowledge",
                "kind": "knowledge",
            },
        ]
        emit_case_spans(case["id"], case["task"], traces_path)
        records.append(rec)
    return records


def cases_dir() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "evals" / "cases"
        if cand.is_dir():
            return cand
    return Path("evals/cases")
