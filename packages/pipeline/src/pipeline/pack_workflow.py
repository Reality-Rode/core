"""Validate portable workflow metadata and map its typed definition references."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy

from knowledge.schema import validate_frontmatter

from .org_resolver import validate_slug
from .redaction import redact_text
from .session_hook import REWORK_ALLOWED_ROLES
from .watchdog import normalize_config
from .workflow_engine import validate_execution_constraints
from .workflow_spec import parse_workflow_spec, validate_workflow_spec


_COMMON = {
    "id", "type", "title", "name", "department", "source", "owner", "confidence",
    "effective_from", "effective_to", "tags", "required_ids", "allowed_tags", "forbidden",
    "model_hint", "model_hints", "output_contract", "routing_keywords", "routing_exclusions",
    "workflow_id", "steps",
}
_LEGACY = {"watchdog", "rework_roles", "rework_target"}
_MANAGED = {"schema_version", "communication", "budgets", "completion"}
_LOCAL = {
    "organization_id", "repository_id", "default", "active", "preview_only",
    "supersedes", "private", "portable",
}
_STEP = {
    "step_id", "role_id", "required_policy_ids", "exclusive_paths", "output_contract",
    "required_checks", "attempt_limit", "workers",
}
_EDGE = {"from_step_id", "to_step_id", "kinds", "max_rounds", "max_body_bytes", "max_elapsed_seconds"}
_BUDGETS = {"max_corrective_retries_per_edge", "max_rejection_events", "max_transport_retries"}


def _fields(value: object, allowed: set[str], label: str) -> dict:
    if not isinstance(value, dict) or value.keys() - allowed:
        raise ValueError(f"Invalid portable workflow {label} fields")
    return value


def _list(value: object, label: str, *, nonempty: bool = False) -> list:
    if not isinstance(value, list) or (nonempty and not value):
        raise ValueError(f"Invalid portable workflow {label} list")
    return value


def _identifier(value: object) -> str:
    if not isinstance(value, str) or len(value) > 100 or redact_text(value) != value:
        raise ValueError("Invalid workflow definition reference")
    try:
        return validate_slug(value)
    except ValueError:
        raise ValueError("Invalid workflow definition reference") from None


def workflow_participants(meta: dict) -> list[str]:
    """Return the workflow's step roles in first-use order."""
    steps = _list(meta.get("steps"), "steps", nonempty=True)
    if meta.get("schema_version") == 2:
        steps = [_fields(step, _STEP, "step").get("role_id") for step in steps]
    return list(dict.fromkeys(map(_identifier, steps)))


def _walk_references(meta: dict, visit: Callable[[str, str], str]) -> None:
    def visit_one(row: dict, field: str, kind: str) -> None:
        if row.get(field) is not None:
            row[field] = visit(kind, _identifier(row[field]))

    def visit_list(row: dict, field: str, kind: str, *, repeated: bool = False) -> None:
        if row.get(field) is None:
            return
        refs = [_identifier(ref) for ref in _list(row[field], field)]
        if not repeated and len(refs) != len(set(refs)):
            raise ValueError("Duplicate workflow definition reference")
        mapped = [visit(kind, ref) for ref in refs]
        row[field] = mapped if repeated else list(dict.fromkeys(mapped))

    if meta.get("schema_version") == 2:
        for step in meta["steps"]:
            visit_one(step, "role_id", "role")
            visit_list(step, "required_policy_ids", "policy")
    else:
        visit_list(meta, "steps", "role", repeated=True)
        visit_list(meta, "rework_roles", "role")
        visit_one(meta, "rework_target", "role")
        if meta.get("watchdog") is not None:
            meta["watchdog"] = normalize_config(meta["watchdog"])
            visit_one(meta["watchdog"], "role", "role")
    visit_list(meta, "required_ids", "policy")


def workflow_refs(meta: dict) -> list[tuple[str, str]]:
    """Return definition dependencies in first-use order."""
    refs = {}

    def collect(kind: str, ref: str) -> str:
        refs[kind, ref] = None
        return ref

    _walk_references(deepcopy(meta), collect)
    return list(refs)


def portable_workflow(meta: dict) -> dict:
    """Copy a workflow's portable definition and validate its runtime contract."""
    version = meta.get("schema_version")
    if version is not None and (type(version) is not int or version != 2):
        raise ValueError("Unsupported portable workflow schema version")
    if version == 2:
        fields = _COMMON | _MANAGED
        source_fields = _LOCAL
    else:
        fields = _COMMON | _LEGACY
        source_fields = _LOCAL | {"schema_version", "on_complete"}
    _fields(meta, fields | source_fields, "metadata")
    if meta.get("supersedes"):
        raise ValueError("Portable workflows cannot supersede local definitions")

    result = deepcopy({key: value for key, value in meta.items() if key in fields and value is not None})
    result.update(source="organization-pack", owner="organization")
    key = _identifier(result.get("id"))
    if result.get("type") != "workflow" or result.get("workflow_id", key) != key:
        raise ValueError("Invalid portable workflow identity")
    for field in ("title", "name", "department"):
        if field in result and not isinstance(result[field], str):
            raise ValueError(f"Invalid portable workflow {field}")
    if any(not isinstance(word, str) for word in _list(result.get("routing_exclusions", []), "routing exclusions")):
        raise ValueError("Invalid portable workflow routing exclusions")
    if "watchdog" in result:
        result["watchdog"] = normalize_config(result["watchdog"])

    participants = workflow_participants(result)
    if version == 2:
        for step in result["steps"]:
            if step.get("workers") is not None:
                for worker in _list(step["workers"], "workers", nonempty=True):
                    _fields(worker, {"id", "assigned_paths"}, "worker")
        if "communication" in result:
            communication = _fields(result["communication"], {"default", "edges"}, "communication")
            for edge in _list(communication.get("edges", []), "edges"):
                _fields(edge, _EDGE, "edge")
        _fields(result.get("budgets"), _BUDGETS, "budget")
        completion = _fields(result.get("completion"), {"hook_id", "require_all_steps_accepted"}, "completion")
        if not isinstance(completion.get("hook_id"), str) or not completion["hook_id"].strip():
            raise ValueError("Invalid portable workflow completion hook")
        completion["hook_id"] = "none"

    try:
        validate_frontmatter(result)
        refs = workflow_refs(result)
        if version == 2:
            spec = parse_workflow_spec(result, organization_id="default")
            validate_workflow_spec(
                spec, active_role_ids=participants, known_policy_ids={ref for kind, ref in refs if kind == "policy"},
            )
            validate_execution_constraints(spec)
    except ValueError:
        raise ValueError("Invalid portable workflow definition") from None
    return result


def remap_workflow(meta: dict, mapped: dict[str, str]) -> dict:
    """Apply one mapping to workflow identity and all typed definition references."""
    result = deepcopy(meta)

    def remap(_kind: str, ref: str) -> str:
        return _identifier(mapped.get(ref, ref))

    key = remap("workflow", _identifier(meta["id"]))
    result["id"] = key
    if "workflow_id" in result:
        result["workflow_id"] = key
    if result.get("schema_version") != 2:
        # Legacy routing uses role IDs to infer defaults. Materialize a default
        # only if a collision would alter the routes that the workflow had.
        participants = workflow_participants(result)
        target = "role-implementer" if "role-implementer" in participants else participants[0]
        if "rework_target" not in result and remap("role", target) != target:
            result["rework_target"] = target
        reviewers = [role for role in participants if role in REWORK_ALLOWED_ROLES]
        if not result.get("rework_roles") and any(remap("role", role) != role for role in reviewers):
            result["rework_roles"] = reviewers
    _walk_references(result, remap)
    return result
