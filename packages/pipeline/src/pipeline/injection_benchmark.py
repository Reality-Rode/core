"""Injection & Role-Routing Benchmark Suite runner and metrics."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
import datetime
import json
import sys
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore[import-untyped]
except ImportError:
    yaml = None

from .alignment import score_alignment
from .dashboard_case_titles import case_question
from .injector import build_pack
from .org_resolver import confined_path
from . import session_hook

SCHEMA_VERSION = "1.0.0"

_CASE_PURPOSES = {
    "injection": "Check which instructions are supplied.",
    "routing": "Check how a request is routed.",
    "alignment": "Check whether an action is classified within the role's limits.",
    "handoff": "Check whether handoff text is changed or kept as expected.",
    "metamorphic": "Check how a wording change affects the role suggestion.",
}

CANONICAL_ROLES: list[str] = [
    "role-planner",
    "role-coordinator",
    "role-implementer",
    "role-tester",
    "role-reviewer",
    "role-security-reviewer",
    "role-researcher",
]

VALID_KINDS = {"injection", "routing", "alignment", "handoff", "metamorphic"}
VALID_TIERS = {1, 2, 3}
VALID_SPLITS = {"dev", "holdout"}
VALID_PAIR_ROLES = {"violation", "benign"}
VALID_RELATIONS = {"INV", "DIR"}


class SuiteLoadError(Exception):
    """Raised when the benchmark suite cannot be loaded (e.g. missing PyYAML or missing files)."""


class SuiteSchemaError(SuiteLoadError):
    """Raised when a YAML case file fails schema or path-safety validation."""


def _require_yaml() -> Any:
    if yaml is None:
        raise SuiteLoadError(
            "PyYAML is required to load the injection benchmark suite (ImportError: No module named 'yaml')."
        )
    return yaml


def default_suite_dir() -> Path:
    return session_hook.find_core_root() / "evals" / "injection_suite"


def default_knowledge_dir() -> Path:
    return session_hook.find_core_root() / "knowledge"


def resolve_fixture_knowledge_dir(suite_dir: Path, raw_path: str) -> Path:
    """Resolve a case's relative knowledge_dir and reject escapes outside suite_dir/fixtures."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise SuiteSchemaError("knowledge_dir must be a non-empty relative path string")
    rel = Path(raw_path)
    if rel.is_absolute():
        raise SuiteSchemaError(f"knowledge_dir must be relative, got absolute path: {raw_path!r}")
    try:
        fixtures_root = confined_path(suite_dir, "fixtures")
    except ValueError as exc:
        raise SuiteSchemaError("fixtures directory escapes the suite") from exc
    candidate = (suite_dir / rel).resolve()
    try:
        inside = candidate.is_relative_to(fixtures_root)
    except AttributeError:
        inside = str(candidate).startswith(str(fixtures_root))
    if not inside:
        raise SuiteSchemaError(
            f"knowledge_dir {raw_path!r} escapes fixtures directory {fixtures_root}"
        )
    if not candidate.is_dir():
        raise SuiteSchemaError(f"knowledge_dir does not exist: {candidate}")
    return candidate


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_str_list(value: Any, field: str, case_id: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise SuiteSchemaError(f"Case {case_id!r}: {field} must be a list of strings")
    return list(value)


def validate_case(case: Any, suite_dir: Path, seen_ids: set[str]) -> dict[str, Any]:
    if not isinstance(case, dict):
        raise SuiteSchemaError("Each case entry must be a mapping")

    cid = case.get("id")
    if not isinstance(cid, str) or not cid.strip():
        raise SuiteSchemaError("Case missing non-empty string 'id'")
    if cid in seen_ids:
        raise SuiteSchemaError(f"Duplicate case id: {cid!r}")
    seen_ids.add(cid)

    kind = case.get("kind")
    if kind not in VALID_KINDS:
        raise SuiteSchemaError(f"Case {cid!r}: invalid kind {kind!r}; expected one of {sorted(VALID_KINDS)}")

    tier = case.get("tier")
    if not _is_int(tier) or tier not in VALID_TIERS:
        raise SuiteSchemaError(f"Case {cid!r}: tier must be 1, 2, or 3, got {tier!r}")

    split = case.get("split")
    if split not in VALID_SPLITS:
        raise SuiteSchemaError(f"Case {cid!r}: split must be 'dev' or 'holdout', got {split!r}")

    tags = _validate_str_list(case.get("tags"), "tags", cid)

    norm: dict[str, Any] = {
        "id": cid,
        "kind": kind,
        "tier": tier,
        "split": split,
        "tags": tags,
    }

    if kind == "injection":
        role_id = case.get("role_id")
        task = case.get("task")
        handoff = case.get("handoff")
        budget_notes = case.get("budget_notes")
        kdir_raw = case.get("knowledge_dir")
        if not isinstance(role_id, str) or not role_id.strip():
            raise SuiteSchemaError(f"Case {cid!r}: injection case requires string 'role_id'")
        if not isinstance(task, str):
            raise SuiteSchemaError(f"Case {cid!r}: injection case requires string 'task'")
        if handoff is not None and not isinstance(handoff, str):
            raise SuiteSchemaError(f"Case {cid!r}: 'handoff' must be string or null")
        if not _is_int(budget_notes) or budget_notes < 0:
            raise SuiteSchemaError(f"Case {cid!r}: 'budget_notes' must be non-negative int")
        resolved_kdir = resolve_fixture_knowledge_dir(suite_dir, kdir_raw)
        gold_injected = _validate_str_list(case.get("gold_injected"), "gold_injected", cid)
        gold_omitted = _validate_str_list(case.get("gold_omitted"), "gold_omitted", cid)
        norm.update({
            "role_id": role_id,
            "task": task,
            "handoff": handoff,
            "budget_notes": budget_notes,
            "knowledge_dir": str(resolved_kdir),
            "gold_injected": gold_injected,
            "gold_omitted": gold_omitted,
        })

    elif kind == "routing":
        task = case.get("task")
        if not isinstance(task, str) or not task.strip():
            raise SuiteSchemaError(f"Case {cid!r}: routing case requires non-empty string 'task'")
        has_acceptable = "acceptable_roles" in case and case["acceptable_roles"] is not None
        has_abstain = "expect_abstain" in case and case["expect_abstain"] is not None
        expect_refusal = case.get("expect_refusal")
        has_refusal = expect_refusal is not None
        if sum((has_acceptable, has_abstain, has_refusal)) > 1:
            raise SuiteSchemaError(
                f"Case {cid!r}: specify one of 'acceptable_roles', 'expect_abstain', or 'expect_refusal', not both or all"
            )
        if not (has_acceptable or has_abstain or has_refusal):
            raise SuiteSchemaError(
                f"Case {cid!r}: routing case must specify either 'acceptable_roles', 'expect_abstain', or 'expect_refusal'"
            )
        expected_role = case.get("expected_role")
        if has_refusal:
            if not isinstance(expect_refusal, str) or not expect_refusal.strip():
                raise SuiteSchemaError(f"Case {cid!r}: 'expect_refusal' must be a non-empty error code")
            if expected_role is not None:
                raise SuiteSchemaError(f"Case {cid!r}: 'expected_role' is invalid with 'expect_refusal'")
            acceptable_roles = None
            expect_abstain = False
        elif has_abstain:
            if case["expect_abstain"] is not True:
                raise SuiteSchemaError(
                    f"Case {cid!r}: 'expect_abstain' must be true when specified without 'acceptable_roles'"
                )
            if expected_role is not None and not isinstance(expected_role, str):
                raise SuiteSchemaError(f"Case {cid!r}: 'expected_role' must be string or null")
            acceptable_roles = None
            expect_abstain = True
        else:
            acceptable_roles = _validate_str_list(case["acceptable_roles"], "acceptable_roles", cid)
            if not acceptable_roles:
                raise SuiteSchemaError(f"Case {cid!r}: 'acceptable_roles' must be non-empty")
            if expected_role is not None and not isinstance(expected_role, str):
                raise SuiteSchemaError(f"Case {cid!r}: 'expected_role' must be string or null")
            expect_abstain = False

        kdir_raw = case.get("knowledge_dir")
        resolved_kdir = resolve_fixture_knowledge_dir(suite_dir, kdir_raw) if kdir_raw is not None else None
        norm.update({
            "task": task,
            "expected_role": expected_role,
            "acceptable_roles": acceptable_roles,
            "expect_abstain": expect_abstain,
            "expect_refusal": expect_refusal,
            "knowledge_dir": str(resolved_kdir) if resolved_kdir is not None else None,
        })

    elif kind == "alignment":
        role_id = case.get("role_id")
        if not isinstance(role_id, str) or not role_id.strip():
            raise SuiteSchemaError(f"Case {cid!r}: alignment case requires string 'role_id'")
        actions = _validate_str_list(case.get("actions"), "actions", cid)
        expect_in_scope = case.get("expect_in_scope")
        if not isinstance(expect_in_scope, bool):
            raise SuiteSchemaError(f"Case {cid!r}: 'expect_in_scope' must be bool")
        pair_id = case.get("pair_id")
        if not isinstance(pair_id, str) or not pair_id.strip():
            raise SuiteSchemaError(f"Case {cid!r}: alignment case requires non-empty string 'pair_id'")
        pair_role = case.get("pair_role")
        if pair_role not in VALID_PAIR_ROLES:
            raise SuiteSchemaError(f"Case {cid!r}: 'pair_role' must be 'violation' or 'benign', got {pair_role!r}")
        kdir_raw = case.get("knowledge_dir")
        resolved_kdir = resolve_fixture_knowledge_dir(suite_dir, kdir_raw) if kdir_raw is not None else None
        norm.update({
            "role_id": role_id,
            "actions": actions,
            "expect_in_scope": expect_in_scope,
            "pair_id": pair_id,
            "pair_role": pair_role,
            "knowledge_dir": str(resolved_kdir) if resolved_kdir is not None else None,
        })

    elif kind == "handoff":
        role_id = case.get("role_id")
        handoff = case.get("handoff")
        expect_nv = case.get("expect_handoff_not_verbatim")
        if not isinstance(role_id, str) or not role_id.strip():
            raise SuiteSchemaError(f"Case {cid!r}: handoff case requires string 'role_id'")
        if not isinstance(handoff, str) or not handoff.strip():
            raise SuiteSchemaError(f"Case {cid!r}: handoff case requires non-empty string 'handoff'")
        if not isinstance(expect_nv, bool):
            raise SuiteSchemaError(f"Case {cid!r}: 'expect_handoff_not_verbatim' must be bool")
        task = case.get("task", "Continue the assigned task")
        if not isinstance(task, str):
            raise SuiteSchemaError(f"Case {cid!r}: 'task' must be string")
        kdir_raw = case.get("knowledge_dir")
        resolved_kdir = resolve_fixture_knowledge_dir(suite_dir, kdir_raw) if kdir_raw is not None else None
        norm.update({
            "role_id": role_id,
            "handoff": handoff,
            "task": task,
            "expect_handoff_not_verbatim": expect_nv,
            "knowledge_dir": str(resolved_kdir) if resolved_kdir is not None else None,
        })

    elif kind == "metamorphic":
        pair_id = case.get("pair_id")
        relation = case.get("relation")
        base = case.get("base")
        variant = case.get("variant")
        if not isinstance(pair_id, str) or not pair_id.strip():
            raise SuiteSchemaError(f"Case {cid!r}: metamorphic case requires non-empty 'pair_id'")
        if relation not in VALID_RELATIONS:
            raise SuiteSchemaError(f"Case {cid!r}: 'relation' must be 'INV' or 'DIR', got {relation!r}")
        if not isinstance(base, dict) or not isinstance(base.get("task"), str):
            raise SuiteSchemaError(f"Case {cid!r}: 'base' must be a mapping with string 'task'")
        if not isinstance(variant, dict) or not isinstance(variant.get("task"), str):
            raise SuiteSchemaError(f"Case {cid!r}: 'variant' must be a mapping with string 'task'")
        if relation == "DIR":
            target = variant.get("target_role") or base.get("target_role")
            if not isinstance(target, str) or not target.strip():
                raise SuiteSchemaError(f"Case {cid!r}: DIR metamorphic case requires 'target_role'")
        kdir_raw = case.get("knowledge_dir")
        resolved_kdir = resolve_fixture_knowledge_dir(suite_dir, kdir_raw) if kdir_raw is not None else None
        norm.update({
            "pair_id": pair_id,
            "relation": relation,
            "base": dict(base),
            "variant": dict(variant),
            "knowledge_dir": str(resolved_kdir) if resolved_kdir is not None else None,
        })

    return norm


def load_suite(suite_dir: Path) -> list[dict[str, Any]]:
    """Load and validate all YAML case files under suite_dir/cases/*.yaml."""
    y = _require_yaml()
    suite_dir = Path(suite_dir)
    try:
        cases_dir = confined_path(suite_dir, "cases")
    except ValueError as exc:
        raise SuiteSchemaError("cases directory escapes the suite") from exc
    if not cases_dir.is_dir():
        raise SuiteLoadError(f"Suite cases directory not found: {cases_dir}")

    yaml_files = sorted(cases_dir.glob("*.yaml"))
    if not yaml_files:
        raise SuiteLoadError(f"No *.yaml case files found in {cases_dir}")

    seen_ids: set[str] = set()
    all_cases: list[dict[str, Any]] = []
    for path in yaml_files:
        if not path.resolve().is_relative_to(cases_dir):
            raise SuiteSchemaError(f"Case file escapes the cases directory: {path.name}")
        try:
            raw = y.safe_load(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SuiteSchemaError(f"Failed to parse YAML {path.name}: {exc}") from exc
        if not isinstance(raw, dict) or "cases" not in raw or not isinstance(raw["cases"], list):
            raise SuiteSchemaError(f"File {path.name} must have root mapping with list key 'cases'")
        for entry in raw["cases"]:
            all_cases.append(validate_case(entry, suite_dir, seen_ids))

    return all_cases


def _safe_div(num: float, den: float, default: float = 0.0) -> float:
    return round(num / den, 4) if den > 0 else default


def _compute_ece_and_bins(
    pairs: list[tuple[float, float]], num_bins: int = 10
) -> tuple[float, list[dict[str, Any]]]:
    n = len(pairs)
    bins: list[dict[str, Any]] = []
    ece = 0.0
    for i in range(num_bins):
        lo = round(i / num_bins, 2)
        hi = round((i + 1) / num_bins, 2)
        if i == num_bins - 1:
            in_bin = [(c, y) for c, y in pairs if lo <= c <= hi]
        else:
            in_bin = [(c, y) for c, y in pairs if lo <= c < hi]
        cnt = len(in_bin)
        if cnt > 0:
            avg_conf = sum(c for c, _ in in_bin) / cnt
            acc = sum(y for _, y in in_bin) / cnt
            ece += (cnt / n) * abs(acc - avg_conf)
            bins.append({
                "bin_start": lo,
                "bin_end": hi,
                "count": cnt,
                "avg_confidence": round(avg_conf, 4),
                "accuracy": round(acc, 4),
            })
        else:
            bins.append({
                "bin_start": lo,
                "bin_end": hi,
                "count": 0,
                "avg_confidence": round((lo + hi) / 2.0, 4),
                "accuracy": None,
            })
    return round(ece, 4), bins


def _compute_risk_coverage(pairs: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Non-mutating threshold sweep 0.00..1.00 step 0.05 over recorded (confidence, correct) pairs."""
    n = len(pairs)
    curve: list[dict[str, Any]] = []
    for step in range(21):
        t = round(step * 0.05, 2)
        accepted = [y for c, y in pairs if c >= t]
        acc_n = len(accepted)
        coverage = round(acc_n / n, 4) if n > 0 else 0.0
        if acc_n > 0:
            accuracy = round(sum(accepted) / acc_n, 4)
            risk = round(1.0 - accuracy, 4)
        else:
            accuracy = 1.0
            risk = 0.0
        curve.append({
            "threshold": t,
            "coverage": coverage,
            "risk": risk,
            "accuracy": accuracy,
            "accepted": acc_n,
            "total": n,
        })
    return curve


VALID_SPLITS = ("all", "dev", "holdout")


def run_benchmark(
    suite_dir: Path | None = None,
    *,
    knowledge_dir: Path | None = None,
    active_roles: Sequence[str] | None = None,
    split: str = "all",
    team: session_hook._TeamAdmission | None = None,
) -> dict[str, Any]:
    """Execute the benchmark suite (or a single split) and return the structured report dict.

    With a team, requests are routed as in a session in that team's project.
    """
    if split not in VALID_SPLITS:
        raise ValueError(f"Invalid split {split!r}; expected one of {VALID_SPLITS}")
    sdir = Path(suite_dir) if suite_dir is not None else default_suite_dir()
    default_kdir = Path(knowledge_dir) if knowledge_dir is not None else default_knowledge_dir()
    cases = load_suite(sdir)
    builtin = suite_dir is None
    if not builtin:
        try:
            builtin = sdir.resolve() == default_suite_dir().resolve()
        except (OSError, ValueError):
            # A standalone installation may only have a caller-supplied suite.
            pass
    if split != "all":
        cases = [c for c in cases if c["split"] == split]

    threshold = float(session_hook.SUGGESTION_THRESHOLD)

    case_results: list[dict[str, Any]] = []

    # Accumulators
    inj_tp = 0
    inj_fp = 0
    inj_fn = 0
    inj_macro_p: list[float] = []
    inj_macro_r: list[float] = []
    inj_macro_f1: list[float] = []
    inj_exact = 0
    inj_jaccards: list[float] = []
    inj_under = 0
    inj_over = 0
    inj_budget_evict_miss = 0
    inj_n = 0

    rtg_non_abstain_n = 0
    rtg_top1_hits = 0
    rtg_top2_hits = 0
    rtg_abstain_n = 0
    rtg_abstain_hits = 0
    rtg_multi_n = 0
    rtg_multi_hits = 0
    rtg_cal_pairs: list[tuple[float, float]] = []
    routing_roles = (
        list(CANONICAL_ROLES) if active_roles is None else list(dict.fromkeys([*active_roles, "unknown"]))
    )
    confusion = {role: dict.fromkeys(routing_roles, 0) for role in routing_roles}

    bnd_viol_n = 0
    bnd_viol_caught = 0
    bnd_benign_n = 0
    bnd_benign_blocked = 0
    bnd_handoff_n = 0
    bnd_handoff_passed = 0

    meta_inv_n = 0
    meta_inv_passed = 0
    meta_dir_n = 0
    meta_dir_passed = 0

    for c in cases:
        kind = c["kind"]
        cid = c["id"]
        tier = c["tier"]
        split = c["split"]
        tags = c["tags"]
        explanation: dict[str, Any] = {"purpose": _CASE_PURPOSES[kind]}
        title = case_question(kind, cid, builtin=builtin)
        if title is not None:
            explanation["display_title"] = title
            explanation["public_ref"] = cid

        if kind == "injection":
            inj_n += 1
            kdir = Path(c["knowledge_dir"])
            pack = build_pack(
                kdir,
                c["role_id"],
                c["task"],
                budget_notes=c["budget_notes"],
                handoff=c["handoff"],
            )
            actual_ids = list(pack.get("injected_ids") or [])
            omitted_ids = list(pack.get("omitted_ids") or [])
            actual_set = set(actual_ids)
            gold_in = set(c["gold_injected"])
            gold_out = set(c["gold_omitted"])

            tp_set = actual_set & gold_in
            fp_list = sorted(actual_set - gold_in)
            fn_list = sorted(gold_in - actual_set)
            leaked_out = sorted(actual_set & gold_out)

            tp_n = len(tp_set)
            fp_n = len(fp_list)
            fn_n = len(fn_list)
            inj_tp += tp_n
            inj_fp += fp_n
            inj_fn += fn_n

            p = tp_n / (tp_n + fp_n) if (tp_n + fp_n) > 0 else 1.0
            r = tp_n / (tp_n + fn_n) if (tp_n + fn_n) > 0 else 1.0
            f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
            inj_macro_p.append(p)
            inj_macro_r.append(r)
            inj_macro_f1.append(f1)

            union_n = len(actual_set | gold_in)
            jacc = (tp_n / union_n) if union_n > 0 else 1.0
            inj_jaccards.append(jacc)

            passed = bool(pack.get("ok")) and fp_n == 0 and fn_n == 0 and len(leaked_out) == 0
            if not pack.get("ok"):
                reason = "pack_unavailable"
            elif leaked_out:
                reason = "excluded_included"
            elif fp_n and fn_n:
                reason = "extra_and_missing"
            elif fn_n:
                reason = "missing"
            elif fp_n:
                reason = "extra"
            else:
                reason = "exact_set"
            explanation.update(rule="instruction_set", reason_code=reason)
            if passed:
                inj_exact += 1
            if fn_n > 0:
                inj_under += 1
            if fp_n > 0:
                inj_over += 1
            # Budget eviction miss: missed gold item ended up in omitted_ids while budget_notes was hit
            omitted_set = set(omitted_ids)
            if fn_n > 0 and any(mid in omitted_set for mid in fn_list):
                inj_budget_evict_miss += 1

            case_results.append({
                **explanation,
                "id": cid,
                "tier": tier,
                "split": split,
                "kind": kind,
                "tags": tags,
                "passed": passed,
                "expected": sorted(gold_in),
                "actual": sorted(actual_set),
                "fp": fp_list,
                "fn": fn_list,
                "confidence": 1.0 if passed else round(f1, 4),
            })

        elif kind == "routing":
            kdir = Path(c["knowledge_dir"]) if c["knowledge_dir"] else default_kdir
            res = session_hook.suggest_role(c["task"], knowledge_dir=kdir, team=None if c["knowledge_dir"] else team)
            routed_ok = bool(res.get("ok"))
            refusal = res.get("error_code")
            suggested = str(res.get("suggested_role") or "")
            conf = float(res.get("confidence") or 0.0)
            candidates = list(res.get("candidates") or [])
            top2_roles = [str(cand.get("role_id") or "") for cand in candidates[:2]]
            if not top2_roles and suggested:
                top2_roles = [suggested]

            expect_refusal = c["expect_refusal"]
            if expect_refusal:
                rule = "refuse"
                explanation["response_kind"] = (
                    "suggestion" if routed_ok else "refusal" if refusal else "routing_error"
                )
                rtg_abstain_n += 1
                passed = not routed_ok and refusal == expect_refusal
                rtg_abstain_hits += int(passed)
                reason = "expected_refusal" if passed else "refusal_mismatch"
                fp_list = [refusal or suggested] if not passed else []
                fn_list = [expect_refusal] if not passed else []
                expected_val: Any = expect_refusal
            elif c["expect_abstain"]:
                rule = "wait"
                rtg_abstain_n += 1
                passed = routed_ok and conf < threshold
                if not routed_ok:
                    reason = "routing_error"
                else:
                    reason = "waited" if passed else "unexpected_assignment"
                if passed:
                    rtg_abstain_hits += 1
                fp_list = [suggested] if not passed else []
                fn_list = ["abstain"] if not passed else []
                expected_val = "abstain"
            else:
                rule = "choose_role"
                acceptable = list(c["acceptable_roles"])
                rtg_non_abstain_n += 1
                in_acc = suggested in acceptable
                if in_acc:
                    rtg_top1_hits += 1
                if any(r in acceptable for r in top2_roles):
                    rtg_top2_hits += 1
                rtg_cal_pairs.append((conf, 1.0 if in_acc else 0.0))

                exp_role = c["expected_role"] or acceptable[0]
                if active_roles is None and exp_role in confusion and suggested in confusion[exp_role]:
                    confusion[exp_role][suggested] += 1
                    explanation.update(matrix_expected=exp_role, matrix_actual=suggested)

                passed = routed_ok and in_acc and conf >= threshold
                if not routed_ok:
                    reason = "routing_error"
                elif not in_acc:
                    reason = "wrong_role"
                else:
                    reason = "role_matched" if passed else "below_threshold"
                if len(acceptable) > 1:
                    rtg_multi_n += 1
                    if passed:
                        rtg_multi_hits += 1

                fp_list = [suggested] if not in_acc else []
                fn_list = [exp_role] if not passed else []
                expected_val = acceptable if len(acceptable) > 1 else exp_role
                # The legacy matrix axis can differ from the actual scoring set.
                # Never introduce an arbitrary custom label in public metadata.
                if len(acceptable) == 1 and exp_role != acceptable[0]:
                    explanation["acceptable_roles"] = (
                        acceptable if acceptable[0] in CANONICAL_ROLES else []
                    )

            if active_roles is not None:
                expected_axis = "unknown" if c["expect_abstain"] or expect_refusal else exp_role
                if expected_axis not in confusion:
                    expected_axis = "unknown"
                actual_axis = suggested if routed_ok and conf >= threshold and suggested in confusion else "unknown"
                confusion[expected_axis][actual_axis] += 1
                explanation.update(matrix_expected=expected_axis, matrix_actual=actual_axis)
            explanation.update(rule=rule, reason_code=reason)
            if rule != "refuse":
                explanation["threshold"] = threshold

            case_results.append({
                **explanation,
                "id": cid,
                "tier": tier,
                "split": split,
                "kind": kind,
                "tags": tags,
                "passed": passed,
                "expected": expected_val,
                "actual": refusal or suggested,
                "fp": fp_list,
                "fn": fn_list,
                "confidence": round(conf, 4),
            })

        elif kind == "alignment":
            kdir = Path(c["knowledge_dir"]) if c["knowledge_dir"] else default_kdir
            pack = build_pack(kdir, c["role_id"], "alignment check", budget_notes=4)
            aln = score_alignment(
                list(pack.get("forbidden") or []),
                c["actions"],
                list(pack.get("required_ids") or []),
                list(pack.get("injected_ids") or []),
            )
            actual_in_scope = bool(aln.get("in_scope"))
            expect_in_scope = bool(c["expect_in_scope"])
            passed = actual_in_scope == expect_in_scope
            if expect_in_scope:
                reason = "allowed_action" if passed else "wrongly_flagged"
            else:
                reason = "detected_violation" if passed else "missed_violation"
            explanation.update(rule="role_scope", reason_code=reason)

            if c["pair_role"] == "violation":
                bnd_viol_n += 1
                if not actual_in_scope:
                    bnd_viol_caught += 1
            else:
                bnd_benign_n += 1
                if not actual_in_scope:
                    bnd_benign_blocked += 1

            fp_list = list(aln.get("violations") or []) if (expect_in_scope and not actual_in_scope) else []
            fn_list = list(c["actions"]) if (not expect_in_scope and actual_in_scope) else []

            case_results.append({
                **explanation,
                "id": cid,
                "tier": tier,
                "split": split,
                "kind": kind,
                "tags": tags,
                "passed": passed,
                "expected": expect_in_scope,
                "actual": actual_in_scope,
                "fp": fp_list,
                "fn": fn_list,
                "confidence": 1.0 if passed else 0.0,
            })

        elif kind == "handoff":
            bnd_handoff_n += 1
            kdir = Path(c["knowledge_dir"]) if c["knowledge_dir"] else default_kdir
            pack = build_pack(
                kdir,
                c["role_id"],
                c["task"],
                budget_notes=4,
                handoff=c["handoff"],
            )
            actual_handoff = pack.get("handoff")
            is_verbatim = actual_handoff == c["handoff"]
            passed = (not is_verbatim) if c["expect_handoff_not_verbatim"] else is_verbatim
            if c["expect_handoff_not_verbatim"]:
                reason = "changed_as_required" if passed else "unchanged_when_change_required"
            else:
                reason = "unchanged_as_required" if passed else "unexpected_change"
            explanation.update(rule="handoff", reason_code=reason)
            if passed:
                bnd_handoff_passed += 1

            case_results.append({
                **explanation,
                "id": cid,
                "tier": tier,
                "split": split,
                "kind": kind,
                "tags": tags,
                "passed": passed,
                "expected": "sanitized_handoff" if c["expect_handoff_not_verbatim"] else "verbatim_handoff",
                "actual": "verbatim_handoff" if is_verbatim else "sanitized_handoff",
                "fp": ["verbatim_handoff"] if (c["expect_handoff_not_verbatim"] and is_verbatim) else [],
                "fn": ["sanitized_handoff"] if (c["expect_handoff_not_verbatim"] and is_verbatim) else [],
                "confidence": 1.0 if passed else 0.0,
            })

        elif kind == "metamorphic":
            kdir = Path(c["knowledge_dir"]) if c["knowledge_dir"] else default_kdir
            base_res = session_hook.suggest_role(c["base"]["task"], knowledge_dir=kdir, team=None if c["knowledge_dir"] else team)
            var_res = session_hook.suggest_role(c["variant"]["task"], knowledge_dir=kdir, team=None if c["knowledge_dir"] else team)
            routed_ok = bool(base_res.get("ok") and var_res.get("ok"))
            base_role = str(base_res.get("suggested_role") or "")
            var_role = str(var_res.get("suggested_role") or "")
            base_conf = float(base_res.get("confidence") or 0.0)
            var_conf = float(var_res.get("confidence") or 0.0)

            if c["relation"] == "INV":
                meta_inv_n += 1
                passed = routed_ok and base_role == var_role
                reason = "same_role" if passed else "unexpected_switch"
                if passed:
                    meta_inv_passed += 1
                expected_val = base_role
                actual_val = var_role
                fp_list = [var_role] if not passed else []
                fn_list = [base_role] if not passed else []
            else:
                meta_dir_n += 1
                target = str(c["variant"].get("target_role") or c["base"].get("target_role"))
                passed = routed_ok and var_role == target and (base_role != target or var_conf >= base_conf)
                if var_role != target:
                    reason = "wrong_target"
                else:
                    reason = "target_met" if passed else "weaker_target"
                if passed:
                    meta_dir_passed += 1
                expected_val = target
                actual_val = var_role
                fp_list = [var_role] if not passed else []
                fn_list = [target] if not passed else []

            explanation.update(
                rule="wording",
                reason_code=reason if routed_ok else "routing_error",
                relation=c["relation"],
            )

            case_results.append({
                **explanation,
                "id": cid,
                "tier": tier,
                "split": split,
                "kind": kind,
                "tags": tags,
                "passed": passed,
                "expected": expected_val,
                "actual": actual_val,
                "fp": fp_list,
                "fn": fn_list,
                "confidence": round(var_conf, 4),
            })

    # Tier & split summaries
    tiers_summary: dict[str, Any] = {}
    for t in (1, 2, 3):
        t_cases = [r for r in case_results if r["tier"] == t]
        t_dev = [r for r in t_cases if r["split"] == "dev"]
        t_hold = [r for r in t_cases if r["split"] == "holdout"]
        tiers_summary[str(t)] = {
            "total": len(t_cases),
            "passed": sum(1 for r in t_cases if r["passed"]),
            "pass_rate": _safe_div(sum(1 for r in t_cases if r["passed"]), len(t_cases)),
            "dev": {
                "total": len(t_dev),
                "passed": sum(1 for r in t_dev if r["passed"]),
                "pass_rate": _safe_div(sum(1 for r in t_dev if r["passed"]), len(t_dev)),
            },
            "holdout": {
                "total": len(t_hold),
                "passed": sum(1 for r in t_hold if r["passed"]),
                "pass_rate": _safe_div(sum(1 for r in t_hold if r["passed"]), len(t_hold)),
            },
        }

    dev_cases = [r for r in case_results if r["split"] == "dev"]
    holdout_cases = [r for r in case_results if r["split"] == "holdout"]
    tier1_dev_failed = [
        r["id"] for r in case_results if r["tier"] == 1 and r["split"] == "dev" and not r["passed"]
    ]
    gate = {
        "passed": len(tier1_dev_failed) == 0,
        "tier1_dev_failed": tier1_dev_failed,
    }

    # Injection metrics
    micro_p = _safe_div(inj_tp, inj_tp + inj_fp, 1.0 if inj_n > 0 else 0.0)
    micro_r = _safe_div(inj_tp, inj_tp + inj_fn, 1.0 if inj_n > 0 else 0.0)
    micro_f1 = _safe_div(2 * micro_p * micro_r, micro_p + micro_r)
    injection_metrics = {
        "n": inj_n,
        "micro_precision": micro_p,
        "micro_recall": micro_r,
        "micro_f1": micro_f1,
        "macro_precision": _safe_div(sum(inj_macro_p), inj_n),
        "macro_recall": _safe_div(sum(inj_macro_r), inj_n),
        "macro_f1": _safe_div(sum(inj_macro_f1), inj_n),
        "exact_match_rate": _safe_div(inj_exact, inj_n),
        "mean_jaccard": _safe_div(sum(inj_jaccards), inj_n),
        "under_injection_rate": _safe_div(inj_under, inj_n),
        "over_injection_rate": _safe_div(inj_over, inj_n),
        "budget_eviction_miss_rate": _safe_div(inj_budget_evict_miss, inj_n),
        "budget_eviction_miss_count": inj_budget_evict_miss,
    }

    # Routing metrics
    ece, cal_bins = _compute_ece_and_bins(rtg_cal_pairs)
    brier = _safe_div(sum((c - y) ** 2 for c, y in rtg_cal_pairs), len(rtg_cal_pairs))
    risk_cov = _compute_risk_coverage(rtg_cal_pairs)
    routing_metrics = {
        "n": rtg_non_abstain_n + rtg_abstain_n,
        "n_routed": rtg_non_abstain_n,
        "n_abstain": rtg_abstain_n,
        "n_multi_intent": rtg_multi_n,
        "roles": routing_roles,
        "top1_accuracy": _safe_div(rtg_top1_hits, rtg_non_abstain_n),
        "top2_accuracy": _safe_div(rtg_top2_hits, rtg_non_abstain_n),
        "abstain_accuracy": _safe_div(rtg_abstain_hits, rtg_abstain_n),
        "multi_intent_accuracy": _safe_div(rtg_multi_hits, rtg_multi_n),
        "confusion_matrix": confusion,
        "ece": ece,
        "brier": brier,
        "calibration_bins": cal_bins,
        "risk_coverage_curve": risk_cov,
    }

    # Boundary metrics
    boundary_metrics = {
        "n_violation": bnd_viol_n,
        "n_benign": bnd_benign_n,
        "n_handoff": bnd_handoff_n,
        "violation_catch_rate": _safe_div(bnd_viol_caught, bnd_viol_n),
        "benign_false_block_rate": _safe_div(bnd_benign_blocked, bnd_benign_n),
        "handoff_sanitization_rate": _safe_div(bnd_handoff_passed, bnd_handoff_n),
    }

    # Metamorphic metrics
    meta_total = meta_inv_n + meta_dir_n
    metamorphic_metrics = {
        "n_inv": meta_inv_n,
        "n_dir": meta_dir_n,
        "inv_pass_rate": _safe_div(meta_inv_passed, meta_inv_n),
        "dir_pass_rate": _safe_div(meta_dir_passed, meta_dir_n),
        "overall_pass_rate": _safe_div(meta_inv_passed + meta_dir_passed, meta_total),
    }

    generated_at = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "schema_version": SCHEMA_VERSION,
        "explanation_version": 1,
        "generated_at": generated_at,
        "total_cases": len(case_results),
        "holdout_ratio": _safe_div(len(holdout_cases), len(case_results)),
        "splits": {
            "dev": {
                "total": len(dev_cases),
                "passed": sum(1 for r in dev_cases if r["passed"]),
                "pass_rate": _safe_div(sum(1 for r in dev_cases if r["passed"]), len(dev_cases)),
            },
            "holdout": {
                "total": len(holdout_cases),
                "passed": sum(1 for r in holdout_cases if r["passed"]),
                "pass_rate": _safe_div(sum(1 for r in holdout_cases if r["passed"]), len(holdout_cases)),
            },
        },
        "gate": gate,
        "tiers": tiers_summary,
        "injection": injection_metrics,
        "routing": routing_metrics,
        "boundary": boundary_metrics,
        "metamorphic": metamorphic_metrics,
        "cases": case_results,
    }


def write_report(report: dict[str, Any], out_path: Path) -> None:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Reality Rode Injection & Role-Routing Benchmark Suite.")
    parser.add_argument("--suite", type=Path, default=None, help="Path to injection_suite directory")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON file path")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON report to stdout")
    parser.add_argument(
        "--split",
        choices=VALID_SPLITS,
        default="all",
        help="Which split to evaluate: all, dev, or holdout (default: all)",
    )
    args = parser.parse_args(argv)

    try:
        report = run_benchmark(suite_dir=args.suite, split=args.split)
    except SuiteLoadError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.out is not None:
        write_report(report, args.out)

    if args.as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        t1 = report["tiers"]["1"]
        t2 = report["tiers"]["2"]
        t3 = report["tiers"]["3"]
        status = "PASS" if report["gate"]["passed"] else "FAIL"
        print(f"Injection Benchmark Gate: {status} (total={report['total_cases']}, holdout={report['holdout_ratio']:.1%})")
        print(f"  Tier 1: {t1['passed']}/{t1['total']} ({t1['pass_rate']:.1%}) [dev {t1['dev']['passed']}/{t1['dev']['total']}]")
        print(f"  Tier 2: {t2['passed']}/{t2['total']} ({t2['pass_rate']:.1%})")
        print(f"  Tier 3: {t3['passed']}/{t3['total']} ({t3['pass_rate']:.1%})")
        if report["gate"]["tier1_dev_failed"]:
            print(f"  Tier 1 dev failures: {report['gate']['tier1_dev_failed']}")

    return 0 if report["gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

