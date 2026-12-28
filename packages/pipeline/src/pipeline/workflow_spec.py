"""Parsing, validation, and deterministic selection for workflow definitions."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from copy import deepcopy
import re


class WorkflowContractError(ValueError):
    """A workflow definition or selection request violates its contract."""


class WorkflowConflictError(WorkflowContractError):
    """A valid request has multiple equally suitable workflows."""

    def __init__(self, message: str, *, candidates: list[dict[str, object]] | None = None):
        super().__init__(message)
        self.candidates = candidates or []


WorkflowSpec = dict[str, object]
WorkflowResolution = dict[str, object]


def _fail(message: str) -> None:
    raise WorkflowContractError(message)


def _string(value: object, where: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        _fail(f"{where} must be a non-empty string")
    return value


def _strings(value: object, where: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(x, str) or not x for x in value):
        _fail(f"{where} must be a list of non-empty strings")
    if len(value) != len(set(value)):
        _fail(f"{where} must not contain duplicates")
    return list(value)


def parse_workflow_spec(raw: Mapping[str, object], *, organization_id: str) -> WorkflowSpec:
    """Copy and normalize a legacy or schema-v2 JSON workflow definition."""
    if not isinstance(raw, Mapping):
        _fail("workflow must be an object")
    org = _string(organization_id, "organization_id")
    version = raw.get("schema_version")
    if version is not None and version != 2:
        _fail(f"unsupported workflow schema version: {version}")
    legacy = version is None
    workflow_id = _string(raw.get("workflow_id", raw.get("id")), "workflow_id")
    declared_org = raw.get("organization_id", org)
    if declared_org != org:
        _fail("workflow organization does not match trusted organization")

    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        _fail("steps must be a non-empty list")
    steps: list[dict[str, object]] = []
    for index, item in enumerate(raw_steps):
        if legacy and isinstance(item, str):
            role_id = _string(item, f"steps[{index}]")
            steps.append({"step_id": f"step-{index + 1}", "role_id": role_id,
                          "required_policy_ids": [], "exclusive_paths": [],
                          "output_contract": "legacy", "required_checks": [],
                          "attempt_limit": 1})
            continue
        if not isinstance(item, Mapping):
            _fail(f"steps[{index}] must be an object")
        step_id = _string(item.get("step_id"), f"steps[{index}].step_id")
        role_id = _string(item.get("role_id"), f"steps[{index}].role_id")
        if legacy:
            steps.append({"step_id": step_id, "role_id": role_id,
                          "required_policy_ids": _strings(item.get("required_policy_ids", []), "required_policy_ids"),
                          "exclusive_paths": _strings(item.get("exclusive_paths", []), "exclusive_paths"),
                          "output_contract": item.get("output_contract", "legacy"),
                          "required_checks": _strings(item.get("required_checks", []), "required_checks"),
                          "attempt_limit": item.get("attempt_limit", 1)})
            continue
        policies = _strings(item.get("required_policy_ids"), f"steps[{index}].required_policy_ids")
        paths = _strings(item.get("exclusive_paths"), f"steps[{index}].exclusive_paths")
        checks = _strings(item.get("required_checks"), f"steps[{index}].required_checks")
        contract = _string(item.get("output_contract"), f"steps[{index}].output_contract")
        attempts = item.get("attempt_limit")
        if type(attempts) is not int or attempts < 1:
            _fail(f"steps[{index}].attempt_limit must be a positive integer")
        step: dict[str, object] = {"step_id": step_id, "role_id": role_id,
                                  "required_policy_ids": policies, "exclusive_paths": paths,
                                  "output_contract": contract, "required_checks": checks,
                                  "attempt_limit": attempts}
        workers = item.get("workers")
        if workers is not None:
            if not isinstance(workers, list) or not workers:
                _fail(f"steps[{index}].workers must be a non-empty list")
            normalized_workers = []
            seen_worker_ids: set[str] = set()
            claimed: list[str] = []
            for worker in workers:
                if not isinstance(worker, Mapping):
                    _fail("worker must be an object")
                wid = _string(worker.get("id"), "worker.id")
                if wid in seen_worker_ids:
                    _fail(f"duplicate worker id {wid}")
                seen_worker_ids.add(wid)
                assigned = _strings(worker.get("assigned_paths", []), "worker.assigned_paths")
                for path in assigned:
                    if any(_paths_overlap(path, prior) for prior in claimed):
                        _fail(f"conflicting worker path scope: {path}")
                claimed.extend(assigned)
                normalized_workers.append({"id": wid, "assigned_paths": assigned})
            step["workers"] = normalized_workers
        steps.append(step)

    ids = [s["step_id"] for s in steps]
    if len(ids) != len(set(ids)):
        _fail("step_id values must be unique")
    result: WorkflowSpec = {
        "schema_version": 1 if legacy else 2,
        "workflow_id": workflow_id,
        "organization_id": org,
        "repository_id": raw.get("repository_id"),
        "name": raw.get("name", workflow_id),
        "active": raw.get("active", True),
        "legacy": legacy,
        "steps": steps,
    }
    if not legacy:
        communication = raw.get("communication", {"default": "deny", "edges": []})
        if not isinstance(communication, Mapping):
            _fail("communication must be an object")
        result["communication"] = deepcopy(dict(communication))
        result["budgets"] = deepcopy(raw.get("budgets"))
        result["completion"] = deepcopy(raw.get("completion"))
    else:
        result["watchdog"] = deepcopy(raw.get("watchdog"))
        result["on_complete"] = deepcopy(raw.get("on_complete"))
    return result


def _paths_overlap(a: str, b: str) -> bool:
    aa, bb = a.replace("\\", "/").rstrip("/").casefold(), b.replace("\\", "/").rstrip("/").casefold()
    return aa == bb or aa.startswith(bb + "/") or bb.startswith(aa + "/")


def validate_workflow_spec(spec: WorkflowSpec, *, active_role_ids: Collection[str],
                           known_policy_ids: Collection[str]) -> None:
    """Validate role, policy, stage and communication references."""
    if not isinstance(spec, Mapping):
        _fail("workflow spec must be an object")
    if spec.get("schema_version") not in (1, 2):
        _fail("unsupported workflow schema version")
    steps = spec.get("steps")
    if not isinstance(steps, list) or not steps:
        _fail("steps must be a non-empty list")
    step_ids: list[str] = []
    for step in steps:
        if not isinstance(step, Mapping):
            _fail("each step must be an object")
        sid = _string(step.get("step_id"), "step_id")
        rid = _string(step.get("role_id"), f"step {sid} role_id")
        if rid not in active_role_ids:
            _fail(f"role is missing or disabled: {rid}")
        step_ids.append(sid)
        for policy in _strings(step.get("required_policy_ids", []), f"step {sid} policies"):
            if policy not in known_policy_ids:
                _fail(f"unknown policy reference: {policy}")
    if len(step_ids) != len(set(step_ids)):
        _fail("step_id values must be unique")
    if spec.get("schema_version") == 2:
        communication = spec.get("communication")
        if not isinstance(communication, Mapping) or communication.get("default", "deny") != "deny":
            _fail("communication default must be deny")
        edges = communication.get("edges", [])
        if not isinstance(edges, list):
            _fail("communication edges must be a list")
        known = set(step_ids)
        edge_keys: set[tuple[str, str]] = set()
        for edge in edges:
            if not isinstance(edge, Mapping):
                _fail("communication edge must be an object")
            source = _string(edge.get("from_step_id"), "edge.from_step_id")
            target = _string(edge.get("to_step_id"), "edge.to_step_id")
            if source not in known or target not in known or source == target:
                _fail("communication edge references an invalid step")
            kinds = _strings(edge.get("kinds"), "edge.kinds")
            if not kinds or any(k not in {"question", "answer", "feedback"} for k in kinds):
                _fail("communication edge contains unsupported kinds")
            if (source, target) in edge_keys:
                _fail("duplicate communication edge")
            edge_keys.add((source, target))
            for field in ("max_rounds", "max_body_bytes"):
                value = edge.get(field)
                if type(value) is not int or value < 1:
                    _fail(f"edge.{field} must be a positive integer")
        # A reverse channel is a separate grant; it is never inferred.
        budgets = spec.get("budgets")
        if not isinstance(budgets, Mapping):
            _fail("v2 workflow budgets must be an object")
        for field in ("max_corrective_retries_per_edge", "max_rejection_events", "max_transport_retries"):
            value = budgets.get(field)
            if type(value) is not int or value < 0:
                _fail(f"budgets.{field} must be a non-negative integer")
        completion = spec.get("completion")
        if not isinstance(completion, Mapping):
            _fail("v2 workflow completion must be an object")
        _string(completion.get("hook_id"), "completion.hook_id")
        if completion.get("require_all_steps_accepted") is not True:
            _fail("completion.require_all_steps_accepted must be true")


def resolve_workflow(*, organization_id: str, repository_id: str,
                     request_text: str, explicit_workflow_id: str | None,
                     active_specs: Sequence[WorkflowSpec]) -> WorkflowResolution:
    """Select a workflow by explicit ID, then deterministic intent, then safe default."""
    candidates = [s for s in active_specs if s.get("active", True)
                  and s.get("organization_id") == organization_id
                  and s.get("repository_id") in (None, repository_id)]
    summaries = [{"workflow_id": s.get("workflow_id"), "name": s.get("name"),
                  "reason": "active in organization and repository"} for s in candidates]
    if explicit_workflow_id is not None:
        matches = [s for s in candidates if s.get("workflow_id") == explicit_workflow_id]
        if len(matches) != 1:
            _fail("explicit workflow is unavailable in this organization/repository")
        return {"workflow": deepcopy(matches[0]), "workflow_id": matches[0]["workflow_id"],
                "reason": "authorized explicit selection", "candidates": summaries,
                "plan_only": _is_plan_only(request_text)}
    if not candidates:
        _fail("no active workflow is available")
    words = set(re.findall(r"[a-z0-9]+", request_text.casefold()))
    plan_only = _is_plan_only(request_text)
    scored = []
    for spec in candidates:
        name = str(spec.get("name", "")).casefold()
        wid = str(spec.get("workflow_id", "")).casefold()
        tokens = {x for x in re.findall(r"[a-z0-9]+", name + " " + wid)
                  if len(x) > 3 or re.fullmatch(r"v[0-9]+", x)}
        scored.append((words & tokens, spec))
    best_score = max(len(matches) for matches, _ in scored)
    if best_score > 0:
        best = [(matches, spec) for matches, spec in scored if len(matches) == best_score]
        winners = [spec for _, spec in best]
        reason = "deterministic intent match"
        # Require distinctive wording to select a managed sibling of the legacy default.
        for matches, spec in best:
            if (len(best) > 1 and spec.get("legacy") is True and spec.get("default") is True
                    and all(other is spec or (other.get("legacy") is False
                            and other.get("default") is False and other_matches == matches)
                            for other_matches, other in best)):
                winners = [spec]
                reason = "configured safe default"
                break
    else:
        defaults = [s for s in candidates if s.get("default") is True]
        winners = defaults if defaults else candidates
        reason = "configured safe default" if defaults else "only active workflow" if len(candidates) == 1 else "ambiguous workflow selection"
    if len(winners) != 1:
        winner_ids = {s.get("workflow_id") for s in winners}
        raise WorkflowConflictError(
            "workflow selection is ambiguous; choose one",
            candidates=[c for c in summaries if c["workflow_id"] in winner_ids],
        )
    chosen = winners[0]
    return {"workflow": deepcopy(chosen), "workflow_id": chosen["workflow_id"],
            "reason": reason, "candidates": summaries, "plan_only": plan_only}


def _is_plan_only(text: str) -> bool:
    lowered = text.casefold()
    return any(re.search(pattern, lowered) for pattern in
               (r"\bplan only\b", r"\bplanning only\b", r"\bjust plan\b", r"\bwrite a plan\b"))
