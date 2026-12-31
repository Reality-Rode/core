"""Policy packs, isolated broker checks, and result-envelope validation."""

from __future__ import annotations

import hashlib
import json
import ntpath
import os
import re
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from typing import NoReturn

from .git_enforcement import RUNTIME_PREFIXES, broker_changes, broker_relative_path, inspect_broker_path
from .folder_access import MANAGED_POLICY
from .injector import build_pack
from .workflow_spec import WorkflowContractError

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_PROTECTED_FILES = {
    "packages/pipeline/src/pipeline/claude_provider.py",
    "packages/pipeline/src/pipeline/codex_provider.py",
    "packages/pipeline/src/pipeline/injector.py",
    "packages/pipeline/src/pipeline/folder_access.py",
    "packages/pipeline/src/pipeline/git_enforcement.py",
    "packages/pipeline/src/pipeline/managed_providers.py",
    "packages/pipeline/src/pipeline/session_hook.py",
    "packages/pipeline/src/pipeline/studio_providers/claude_cli.py",
}
_CONTROLLER_PREFIX = "packages/pipeline/src/pipeline/workflow_"


def _refuse(code: str, detail: str) -> NoReturn:
    raise WorkflowContractError(f"{code}: {detail}")


def _strings(raw: object, label: str, *, code: str = "REFUSE_POLICY") -> list[str]:
    if not isinstance(raw, list) or any(not isinstance(item, str) or not item.strip() for item in raw):
        _refuse(code, f"{label} must be a list of non-empty strings")
    return raw


def _scopes(raw: object, label: str) -> list[str]:
    try:
        return [broker_relative_path(item, allow_directory=True) for item in _strings(raw, label)]
    except ValueError as exc:
        _refuse("REFUSE_POLICY", f"{label}: {exc}")


def _contains(scope: str, path: str, *, fold: bool) -> bool:
    if fold:
        scope, path = scope.casefold(), path.casefold()
    return path.startswith(scope) if scope.endswith("/") else path == scope


def _path_key(path: str) -> str:
    return ntpath.normcase(path).replace("\\", "/") if os.name == "nt" else path


def _overlap(first: str, second: str) -> bool:
    first, second = first.casefold().rstrip("/"), second.casefold().rstrip("/")
    return first == second or first.startswith(second + "/") or second.startswith(first + "/")


def _grants(
    assignment: Mapping[str, object], restrictions: Sequence[Mapping[str, object]],
) -> tuple[list[str], list[str], list[str], list[str]]:
    actions = set(_strings(assignment.get("allowed_actions"), "allowed_actions"))
    paths = _scopes(assignment.get("exclusive_paths"), "exclusive_paths")
    denied_paths: list[str] = []
    required = _strings(assignment.get("required_policy_ids", []), "required_policy_ids").copy()
    for layer in restrictions:
        if "allowed_actions" in layer:
            actions.intersection_update(_strings(layer["allowed_actions"], "allowed_actions"))
        denies = _strings(layer.get("denied_actions", []), "denied_actions")
        actions.difference_update(denies)
        if "edit-code" in denies:
            actions.discard("propose_patch")
        if "allowed_paths" in layer:
            permitted = _scopes(layer["allowed_paths"], "allowed_paths")
            paths = list(dict.fromkeys(
                narrower
                for left in paths
                for right in permitted
                for broader, narrower in ((left, right), (right, left))
                if _contains(_path_key(broader), _path_key(narrower), fold=False)
            ))
        denied_paths.extend(_scopes(layer.get("denied_paths", []), "denied_paths"))
        required.extend(_strings(layer.get("required_policy_ids", []), "required_policy_ids"))
    return sorted(actions), paths, list(dict.fromkeys(denied_paths)), list(dict.fromkeys(required))


def _serialized(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def build_assignment_pack(
    knowledge_dir: Path, *, assignment: Mapping[str, object], role_id: str,
    task: str, max_pack_bytes: int, budget_notes: int = 4,
    restrictions: Sequence[Mapping[str, object]] = (), handoff: str | None = None,
    provider: str | None = None,
    guide_hints: Callable[[dict], dict | None] | None = None,
) -> dict[str, object]:
    """Build a deterministic, digest-sealed snapshot from trusted assignment inputs."""
    if type(max_pack_bytes) is not int or max_pack_bytes < 1:
        _refuse("REFUSE_POLICY", "pack size limit must be positive")
    if type(budget_notes) is not int or budget_notes < 0:
        _refuse("REFUSE_POLICY", "optional note budget must be non-negative")
    actions, paths, denied, required = _grants(assignment, restrictions)
    pack = build_pack(
        knowledge_dir, role_id, task, budget_notes=budget_notes, handoff=handoff,
        provider=provider, strict_required_ids=tuple(required),
    )
    if not pack["ok"]:
        _refuse("REFUSE_POLICY", f"{role_id}: {pack['error']}")
    pack["assignment"] = deepcopy(dict(assignment))
    pack["folder_access_policy"] = MANAGED_POLICY
    actions = sorted(set(actions) - set(pack["forbidden"]))
    if "edit-code" in pack["forbidden"]:
        actions = [action for action in actions if action != "propose_patch"]
    pack["permissions"] = {"allowed_actions": actions, "exclusive_paths": paths, "denied_paths": denied}
    if guide_hints and (guides := guide_hints(pack)):
        pack["guides"] = guides
    mandatory = {role_id, *pack["required_ids"]}
    while True:
        payload = _serialized(pack)
        sealed = {**pack, "pack_digest": "sha256:" + hashlib.sha256(payload).hexdigest()}
        if len(_serialized(sealed)) <= max_pack_bytes:
            return sealed
        if pack.pop("guides", None) is not None:
            continue
        if pack["injected_ids"][-1] in mandatory:
            _refuse("REFUSE_POLICY", "pack byte budget cannot fit required knowledge: " + ", ".join(sorted(mandatory)))
        pack["injected"].pop()
        pack["omitted_ids"].append(pack["injected_ids"].pop())


def _permitted_path(path: str, allowed: list[str], denied: list[str]) -> None:
    folded = path.casefold()
    if (
        ".git" in folded.split("/")
        or folded in _PROTECTED_FILES
        or folded.startswith(_CONTROLLER_PREFIX)
        or any(folded == prefix or folded.startswith(prefix + "/") for prefix in RUNTIME_PREFIXES)
        or any(_contains(scope, path, fold=True) for scope in denied)
        or not any(_contains(_path_key(scope), _path_key(path), fold=False) for scope in allowed)
    ):
        _refuse("REFUSE_POLICY", f"broker path outside assignment scope: {path}")


def validate_broker_operations(
    workspace: Path, *, assignment: Mapping[str, object],
    operations: Sequence[Mapping[str, object]], other_assignments: Sequence[Mapping[str, object]] = (),
    restrictions: Sequence[Mapping[str, object]] = (), applied: bool = False,
) -> list[str]:
    """Preflight the complete write set in a broker-owned workspace with no concurrent writers.

    Only the broker may write, and only the paths returned by this function. The
    broker must independently inspect the isolated Git checkout before promotion.
    Use applied=True to recheck paths and grants on an already applied candidate.
    """
    actions, allowed, denied, _ = _grants(assignment, restrictions)
    if "propose_patch" not in actions:
        _refuse("REFUSE_POLICY", "assignment may not propose workspace changes")
    for other in other_assignments:
        claims = _scopes(other.get("exclusive_paths"), "exclusive_paths")
        if any(_overlap(scope, claim) for scope in allowed for claim in claims):
            _refuse("REFUSE_POLICY", "overlapping assignment claims")

    paths: list[str] = []
    for operation in operations:
        if not isinstance(operation, Mapping):
            _refuse("REFUSE_POLICY", "broker operation must be an object")
        kind = operation.get("kind")
        if kind not in ("create", "modify", "delete", "rename"):
            _refuse("REFUSE_POLICY", "unsupported broker operation")
        fields = {"kind", "path", "to_path"} if kind == "rename" else {"kind", "path"}
        if set(operation) != fields:
            _refuse("REFUSE_POLICY", "unexpected fields in broker operation")
        endpoints = ("path", "to_path") if kind == "rename" else ("path",)
        for endpoint in endpoints:
            try:
                path = broker_relative_path(operation[endpoint])
                _permitted_path(path, allowed, denied)
                if any(_overlap(path, prior) for prior in paths):
                    _refuse("REFUSE_POLICY", "overlapping broker operations")
                exists = inspect_broker_path(workspace, path)
            except WorkflowContractError:
                raise
            except ValueError as exc:
                _refuse("REFUSE_POLICY", str(exc))
            expected = kind != "create" and endpoint == "path"
            if applied and kind != "modify":
                expected = not expected
            if exists != expected:
                _refuse("REFUSE_POLICY", f"broker operation conflicts with workspace state: {path}")
            paths.append(path)
    return sorted(paths)


def inspect_broker_changes(
    workspace: Path, *, baseline_head: str, expected_paths: Sequence[str],
    observe: Callable[..., list[str]] = broker_changes,
) -> list[str]:
    """Verify the broker produced exactly its preflighted write set before promotion."""
    try:
        observed = observe(workspace, baseline_head=baseline_head)
        expected = {_path_key(broker_relative_path(path)) for path in expected_paths}
        observed_keys = {_path_key(path) for path in observed}
        if observed_keys != expected or len(observed_keys) != len(observed):
            _refuse("REFUSE_POLICY", "workspace changes differ from the validated broker operations")
        for path in observed:
            inspect_broker_path(workspace, path)
    except WorkflowContractError:
        raise
    except ValueError as exc:
        _refuse("REFUSE_POLICY", str(exc))
    return observed


def _record(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        _refuse("REFUSE_RESULT", f"{label} must be an object")
    return value


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("REFUSE_RESULT", f"{label} must be a non-empty string")
    return value


def _digest(value: object, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        _refuse("REFUSE_RESULT", f"{label} must be a sha256 digest")
    return value


def _entries(value: object, label: str) -> list[Mapping[str, object]]:
    if not isinstance(value, list):
        _refuse("REFUSE_RESULT", f"{label} must be an array")
    return [_record(record, label) for record in value]


def _artifacts(value: object) -> list[dict[str, object]]:
    artifacts = {}
    for entry in _entries(value, "artifacts"):
        artifact_id = _text(entry.get("artifact_id"), "artifact_id")
        sha256 = entry.get("sha256")
        digest = _digest(entry.get("digest", f"sha256:{sha256}"), "artifact digest")
        if artifact_id in artifacts or entry.get("immutable") is not True:
            _refuse("REFUSE_RESULT", "artifact references must be unique and immutable")
        if "sha256" in entry and f"sha256:{sha256}" != digest:
            _refuse("REFUSE_RESULT", "inconsistent artifact digest")
        artifacts[artifact_id] = {"artifact_id": artifact_id, "digest": digest, "immutable": True}
    if not artifacts:
        _refuse("REFUSE_RESULT", "at least one immutable artifact is required")
    return list(artifacts.values())


def _checks(value: object, required: list[str]) -> list[dict[str, object]]:
    checks = {}
    for entry in _entries(value, "checks"):
        check_id = _text(entry.get("check_id"), "check_id")
        outcome, exit_code = entry.get("observed_result"), entry.get("exit_code")
        if check_id in checks:
            _refuse("REFUSE_RESULT", "duplicate observed check")
        evidence = entry.get("evidence_digest")
        if outcome == "unknown" and exit_code is None:
            if evidence is not None:
                _digest(evidence, "evidence_digest")
        elif outcome in ("pass", "fail") and type(exit_code) is int and (exit_code == 0) == (outcome == "pass"):
            _digest(evidence, "evidence_digest")
        else:
            _refuse("REFUSE_RESULT", "observed check result does not match its exit code")
        checks[check_id] = {
            "check_id": check_id, "required": check_id in required,
            "observed_result": outcome, "exit_code": exit_code, "evidence_digest": evidence,
        }
    for check_id in required:
        if checks.get(check_id, {}).get("observed_result") not in ("pass", "fail"):
            _refuse("REFUSE_RESULT", f"missing or unknown required check: {check_id}")
    return list(checks.values())


def _dispositions(value: object) -> dict[str, str]:
    if isinstance(value, Mapping):
        items = value.items()
    else:
        items = [
            (entry.get("finding_id"), entry.get("disposition"))
            for entry in _entries(value, "finding_dispositions")
        ]
    result = {}
    for finding_id, disposition in items:
        finding_id = _text(finding_id, "finding_id")
        if finding_id in result or disposition not in ("fixed", "addressed"):
            _refuse("REFUSE_RESULT", "invalid or duplicate finding disposition")
        result[finding_id] = disposition
    return result


def _usage(value: object) -> dict[str, object]:
    if value is None:
        return {"status": "unavailable", "reason": "usage was not supplied"}
    usage = _record(value, "usage")
    if usage.get("status") == "unavailable":
        return {"status": "unavailable", "reason": _text(usage.get("reason"), "usage.reason")}
    if usage.get("status") == "available":
        counters = {}
        for field in ("input_tokens", "output_tokens"):
            count = usage.get(field)
            if type(count) is not int or count < 0:
                _refuse("REFUSE_RESULT", f"usage.{field} must be a non-negative integer")
            counters[field] = count
        return {"status": "available", **counters}
    _refuse("REFUSE_RESULT", "invalid usage status")


def validate_result_envelope(
    raw: Mapping[str, object], *, assignment: Mapping[str, object],
    output_contract: str | Mapping[str, object],
) -> dict[str, object]:
    """Validate wire evidence shape. The controller verifies evidence provenance."""
    raw = _record(raw, "result")
    version = output_contract.get("version") if isinstance(output_contract, Mapping) else output_contract
    version = _text(version, "output contract version")
    assignment_id = _text(assignment.get("assignment_id"), "assignment_id")
    if (
        raw.get("assignment_id") != assignment_id
        or assignment.get("output_contract", version) != version
        or raw.get("output_contract_version") != version
    ):
        _refuse("REFUSE_RESULT", "result does not match assignment or output contract")
    required = _strings(assignment.get("required_checks"), "required_checks", code="REFUSE_RESULT")
    result = {
        "assignment_id": assignment_id,
        "result_id": _text(raw.get("result_id"), "result_id"),
        "output_contract_version": version,
        "artifacts": _artifacts(raw.get("artifacts")),
        "checks": _checks(raw.get("checks"), required),
        "finding_dispositions": _dispositions(raw.get("finding_dispositions", [])),
        "usage": _usage(raw.get("usage")),
    }
    for field, trusted_field in (("revision", "revision"), ("expected_version", "run_version")):
        if field in raw:
            value = raw[field]
            if type(value) is not int or value != assignment.get(trusted_field):
                _refuse("REFUSE_RESULT", f"result has mismatched {field}")
            result[field] = value
    for field in ("submission_id", "supersedes_submission_id"):
        if raw.get(field) is not None:
            result[field] = _text(raw[field], field)
    return result
