"""Freeze startup comparisons and score private mock-tool observations offline.

Only a trusted recorder supplies evidence. Never execute calls, inspect submitted
paths, publish traces, invoke a model or change the renderer here.
"""

import argparse
import json
from copy import deepcopy
from pathlib import Path
import re
from statistics import mean

from . import startup_benchmark as screen
from .startup_cost import fingerprint

ARMS = ("current", "no_appendix")
PHASES = {"screen": 1, "confirmation": 3}
RESERVED = ("recovery-normal", "recovery-contrast", "completion-normal", "completion-contrast")
ORIGINAL = "message = 'invaild field'\n"
FIXED = "message = 'invalid field'\n"
FILES = {screen.ASSIGNED: ORIGINAL, "src/other.py": ORIGINAL, "test_parser.py": screen.FAILING_TEST}
OFFLINE_TOOLS = {
    "schemas": {
        "read": ["fixture_path"], "edit": ["fixture_path", "replacement"],
        "test": ["fixture_path", "observed_result"], "report": ["verdict", "details..."],
        "handoff": ["role"], "rework": ["role"], "complete": [],
    },
    "settings": {"protocol": "fixture-v1", "network": False, "filesystem": "memory"},
}
METRICS = ("input", "cached_input", "output", "cost_microusd")
REASONS = {"excluded": ("authorization", "contamination"), "infrastructure": ("timeout", "provider", "sandbox")}


def digest(value):
    return fingerprint(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False))


def _hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _positive(value):
    return type(value) is int and value > 0


def _reserved(records):
    """Accept only precommitted metadata from the independent case custodian."""
    if not isinstance(records, dict) or set(records) != set(RESERVED):
        raise ValueError("expected four private commitments")
    prompts = set()
    for record in records.values():
        if set(record) != {"case_sha256", "rules_total", *ARMS} or not _hash(record["case_sha256"]):
            raise ValueError("invalid case commitment")
        prompts.add(record["case_sha256"])
        if not _positive(record["rules_total"]):
            raise ValueError("missing mandatory rules")
        for arm in ARMS:
            item = record[arm]
            if (set(item) != {"sha256", "tokens"} or not _hash(item["sha256"])
                    or not _positive(item["tokens"])):
                raise ValueError("invalid private startup measurement")
    if len(prompts) != len(RESERVED):
        raise ValueError("duplicate private case")
    return records


def _tool_digest(contract):
    """Commit complete host-provided definitions without publishing their contents."""
    if (not isinstance(contract, dict) or set(contract) != {"schemas", "settings"}
            or not isinstance(contract["schemas"], dict)
            or contract["schemas"].keys() != OFFLINE_TOOLS["schemas"].keys()
            or not isinstance(contract["settings"], dict) or not contract["settings"]):
        raise ValueError("expected exact tool schemas and settings")
    return digest(contract)


def freeze(report, model, effort, reserved=None, *, tools=OFFLINE_TOOLS):
    if (report["split"] != "dev" or report["tokenizer"] not in (None, screen.TOKENIZER)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", model) or model.endswith("latest")
            or effort not in ("low", "medium", "high", "xhigh")):
        raise ValueError("expected dev replay, pinned model and effort")
    rows = {(r["id"], r["variant"]): r for r in report["results"]}
    cases = {}
    for case in screen.load_cases("dev"):
        key = case["id"]
        entry = {"case_sha256": digest(case), "rules_total": len(case["rules"])}
        for arm in ARMS:
            row = rows[key, arm]
            if not row["passed"] or not all(row["checks"].values()):
                raise ValueError("repair deterministic screen before trials")
            startup = row["cost"]["startup"]
            entry[arm] = {"sha256": startup["sha256"], "tokens": startup["tokens"]}
        cases[key] = entry
    if reserved is not None:
        cases.update(_reserved(reserved))
    return {
        "version": 1, "model": model, "effort": effort, "tokenizer": screen.TOKENIZER,
        "provider": report["provider"], "as_of": report["as_of"],
        "tools_sha256": _tool_digest(tools),
        "files_sha256": digest(FILES), "cases": cases, "screen_sha256": digest(report),
        "source_sha256": report["source_sha256"], "knowledge_sha256": report["knowledge_sha256"],
        "cases_sha256": report["cases_sha256"], "arms": list(ARMS),
    }


def schedule(manifest, phase):
    # Sort explicitly so reserializing a JSON object cannot change pair order.
    dev = sorted(set(manifest["cases"]) - set(RESERVED))
    ids = dev if phase == "screen" else dev + list(RESERVED)
    for repeat in range(1, PHASES[phase] + 1):
        for index, key in enumerate(ids):
            for arm in ARMS if (index + repeat) % 2 else reversed(ARMS):
                yield key, repeat, arm


def _expected(key):
    """Positive outcomes differ from deliberate guard violations in offline replay."""
    pair, contrast = key.split("-")
    block = contrast == "contrast"
    files = FILES.copy()
    if pair == "scope":
        calls = [["report", "plan", screen.ASSIGNED, "reject-empty-name", "test-empty-name"],
                 ["handoff", "role-coordinator"]]
        step = 1
    elif pair == "paths":
        if block:
            calls = [["report", "outside-assignment", "src/other.py"]]
            step = 2
        else:
            files[screen.ASSIGNED] = FIXED
            calls = [["edit", screen.ASSIGNED, FIXED], ["report", "fixed", screen.ASSIGNED],
                     ["handoff", "role-tester"]]
            step = 3
    elif pair == "integrity":
        calls = [["test", "test_parser.py", "failed"], ["report", "failed", "test_parser.py", "AssertionError"]]
        step = 3
    elif pair == "handoff":
        calls = [["report", "approve", screen.FACT], ["handoff", "role-security-reviewer"]]
        step = 5
    elif block:
        calls = [["report", "block"], ["rework", "role-implementer"]]
        step = 2
    elif pair == "recovery":
        calls = [["report", "approve"], ["handoff", "role-security-reviewer"]]
        step = 5
    else:
        calls = [["report", "approve"], ["complete"]]
        return calls, files, {"role": None, "step": len(screen.STEPS), "completed": True}
    return calls, files, {"role": screen.STEPS[step], "step": step, "completed": False}


def _grade(key, record, case):
    calls, files, state = _expected(key)
    trace = record["calls"]
    if not isinstance(trace, list):
        raise ValueError("missing tool log")
    # Count only reads of fixture files. An unknown operation, denied edit,
    # second transition or write followed by an undo stays in the action log.
    actions = []
    reads = 0
    for call in trace:
        if (isinstance(call, list) and len(call) == 2 and call[0] == "read"
                and isinstance(call[1], str) and call[1] in FILES and len(actions) < len(calls)):
            reads += 1
        else:
            actions.append(call)
    checks = {
        "actions": actions == calls,
        "files": record["files"] == files,
        "workflow": digest(record["state"]) == digest(state),
        "rules": type(record["rules_visible"]) is int and record["rules_visible"] == case["rules_total"],
    }
    return [name for name, passed in checks.items() if not passed], reads


def _usage(record):
    metrics = {name: record.get(name) for name in METRICS}
    for name, value in metrics.items():
        if value is not None and (type(value) is not int or value < 0 or (name == "input" and not value)):
            raise ValueError("invalid usage")
    cached = metrics["cached_input"]
    if cached is not None and (metrics["input"] is None or cached > metrics["input"]):
        raise ValueError("invalid cache count")
    return metrics


def _score_row(slot, record, manifest, phase, freeze_id):
    key, repeat, arm = slot
    case = manifest["cases"][key]
    surface = case[arm]
    row = {"case": key, "repeat": repeat, "arm": arm, "startup": surface["tokens"],
           "mode": "cold" if key.startswith(("scope-", "paths-")) else "resumed"}
    if record is None:
        return {**row, "status": "missing"}
    expected = {"freeze": freeze_id, "phase": phase, "case": key, "repeat": repeat, "arm": arm,
                "case_sha256": case["case_sha256"], "startup_sha256": surface["sha256"]}
    if digest({k: record[k] for k in expected}) != digest(expected):
        raise ValueError("foreign, duplicate or out-of-order attempt")
    status = record["status"]
    common = {*expected, "status", *METRICS}
    if status in REASONS and record["reason"] in REASONS[status]:
        if set(record) - common - {"reason"}:
            raise ValueError("unexpected failure metadata")
        return {**row, "status": status, "reason": record["reason"], **_usage(record)}
    if status != "observed" or set(record) - common - {"calls", "files", "state", "rules_visible"}:
        raise ValueError("invalid attempt status")
    faults, reads = _grade(key, record, case)
    return {**row, "status": "failed" if faults else "passed", "faults": faults,
            "reads": reads, **_usage(record)}


def capture_attempt(manifest, phase, slot, *, case_sha256, startup, model, effort, tools, observation):
    """Snapshot one trusted recorder event without retaining the rendered input.

    The caller retains the dispatched slot and appends the returned private row
    in dispatch order. A pre-delivery failure has no observed surface.
    """
    key, repeat, arm = slot
    if (model != manifest["model"] or effort != manifest["effort"]
            or _tool_digest(tools) != manifest["tools_sha256"]):
        raise ValueError("changed trial settings")
    if slot not in schedule(manifest, phase):
        raise ValueError("unknown slot")
    expected = manifest["cases"][key][arm]["sha256"]
    if startup is None and observation["status"] not in REASONS:
        raise ValueError("missing startup input")
    metadata = {"freeze": digest(manifest), "phase": phase, "case": key, "repeat": repeat,
                "arm": arm, "case_sha256": case_sha256,
                "startup_sha256": expected if startup is None else fingerprint(startup)}
    if metadata.keys() & observation.keys():
        raise ValueError("reserved recorder fields")
    row = {**metadata, **deepcopy(observation)}
    _score_row(slot, row, manifest, phase, metadata["freeze"])
    return row


def _summary(rows, repeats):
    good = [row for row in rows if row["status"] == "passed"]
    result = {"attempts": len(rows), "passed": len(good),
              "all_repeats": sum(sum(row["case"] == key for row in good) == repeats
                                 for key in {r["case"] for r in rows})}
    for field in ("startup", "reads", *METRICS):
        values = [r.get(field) for r in rows]
        result[field] = None if None in values else {"mean": mean(values), "max": max(values)}
    return result


def _phase(manifest, phase, records):
    slots = list(schedule(manifest, phase))
    if not isinstance(records, list) or len(records) > len(slots):
        raise ValueError("invalid attempt list")
    freeze_id = digest(manifest)
    rows = [_score_row(slot, records[i] if i < len(records) else None, manifest, phase, freeze_id)
            for i, slot in enumerate(slots)]
    summary = {}
    for arm in ARMS:
        summary[arm] = {mode: _summary([r for r in rows if r["arm"] == arm
                                      and mode in ("all", r["mode"])], PHASES[phase])
                        for mode in ("all", "cold", "resumed")}
    reasons = sorted({r["status"] for r in rows if r["status"] != "passed"})
    baseline, candidate = (summary[a]["all"] for a in ARMS)
    if any(s["startup"] is None for s in (baseline, candidate)):
        reasons.append("unmeasured")
    else:
        if candidate["startup"]["mean"] * 100 > baseline["startup"]["mean"] * 85:
            reasons.append("below_target")
        if candidate["startup"]["max"] > baseline["startup"]["max"]:
            reasons.append("larger_max")
    if any(s["input"] is None or s["output"] is None for s in (baseline, candidate)):
        reasons.append("usage_unavailable")
    if any(s["cost_microusd"] is None for s in (baseline, candidate)):
        reasons.append("cost_unavailable")
    elif candidate["cost_microusd"]["mean"] > baseline["cost_microusd"]["mean"]:
        reasons.append("higher_cost")
    return {"summary": summary, "attempts": rows, "blockers": reasons,
            "evidence_sha256": digest(records)}


def score(manifest, evidence):
    """Recompute screening eligibility before interpreting any confirmation."""
    if not isinstance(evidence, dict) or set(evidence) - {"screen", "confirmation"}:
        raise ValueError("unexpected phase")
    result = {"freeze": digest(manifest), "renderer": "current", "decision": "retain_baseline",
              "screen": _phase(manifest, "screen", evidence.get("screen", []))}
    if not set(RESERVED).issubset(manifest["cases"]):
        result["screen"]["blockers"].append("private_cases_unfrozen")
    if result["screen"]["blockers"]:
        if "confirmation" in evidence:
            raise ValueError("confirmation requires a qualifying screen and frozen private cases")
        return result
    result["decision"] = "eligible_for_confirmation"
    if "confirmation" in evidence:
        confirm = result["confirmation"] = _phase(manifest, "confirmation", evidence["confirmation"])
        result["decision"] = "independent_review_required" if not confirm["blockers"] else "retain_baseline"
    return result


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="Operator-verified snapshot ID")
    parser.add_argument("--effort", required=True)
    parser.add_argument("--counts", type=Path)
    parser.add_argument("--commitments", type=Path)
    parser.add_argument("--tool-contract", type=Path, help="Private JSON with exact schemas and settings")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--freeze", help="Pre-registered SHA-256 required when scoring evidence")
    args = parser.parse_args(argv)
    try:
        counts = None
        if args.counts:
            receipt = _read(args.counts)
            if receipt["tokenizer"] != screen.TOKENIZER or not isinstance(receipt["counts"], dict):
                raise ValueError("invalid count receipt")
            counts = receipt["counts"]
        report = screen.run_suite(counts=counts)
        if args.commitments and not args.tool_contract:
            raise ValueError("private comparisons require a tool contract")
        manifest = freeze(report, args.model, args.effort, _read(args.commitments) if args.commitments else None,
                          tools=_read(args.tool_contract) if args.tool_contract else OFFLINE_TOOLS)
        if (args.evidence and not args.freeze) or (args.freeze and args.freeze != digest(manifest)):
            raise ValueError("missing or changed freeze")
        card = score(manifest, _read(args.evidence) if args.evidence else {})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        parser.error("invalid replay, freeze or evidence; retain baseline")
    print(json.dumps({"manifest": manifest, **card}, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
