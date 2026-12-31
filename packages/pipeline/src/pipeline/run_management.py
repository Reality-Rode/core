"""Local Studio controls for managed runs. Never publish tasks or assignment details."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from pathlib import Path

import yaml

from . import authoring, workflow_engine
from .injector import _parse_frontmatter, _read_pack_docs, _superseded_targets
from .operator_store import _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
from .records_location import record_root
from .redaction import redact_obj
from .workflow_access import WorkflowAccess, _BASE_POLICIES
from .workflow_controller import STORE_FILENAME
from .workflow_recovery import recovery_plan
from .workflow_spec import WorkflowConflictError, WorkflowContractError, _is_plan_only, parse_workflow_spec
from .workflow_store import WorkflowStore, digest


ACTIVE = {"ready", "running", "paused", "completion_pending"}
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_REFERENCE = re.compile(r"rrref-[0-9a-f]{32}")


def run_reference(key: str) -> str:
    """Never put free-form historical IDs in a shell command or chat prompt."""
    if _ID.fullmatch(key) and not key.endswith(".") and not _REFERENCE.fullmatch(key) and redact_obj(key) == key:
        return key
    return "rrref-" + digest(key).removeprefix("sha256:")[:32]


def resolve_reference(org: OrgPaths, reference: str) -> str:
    if not _REFERENCE.fullmatch(reference):
        return reference
    path = _store_path(org)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        keys = [key for key, in db.execute("SELECT run_id FROM runs WHERE organization_id=?", (org.org_id,))
                if run_reference(key) == reference]
    if len(keys) != 1:
        raise RunRequestError("The run reference is unavailable.")
    return keys[0]


class RunRequestError(ValueError):
    """Public errors only. Never forward a broker or filesystem exception to the client."""


@dataclass
class Impact:
    workflows: set[str]
    roles: set[str]
    policies: set[str]
    mandatory: bool = False
    current_workflows: dict[str, dict] = field(default_factory=dict)
    organization_id: str = "default"
    direct_kind: str | None = None
    direct_ids: set[str] = field(default_factory=set)

    def blocks(self, run: dict) -> bool:
        return self.block_reason(run) is not None

    def _step_dependency(self, steps: list[dict]) -> bool:
        return any(step["role_id"] in self.roles or self.policies.intersection(step.get("required_policy_ids", []))
                   for step in steps)

    def block_reason(self, run: dict) -> str | None:
        if run.get("revoked") or run["status"] not in ACTIVE:
            return None
        if self.mandatory:
            return "This change affects the organization configuration pinned by this run."
        if run["workflow_id"] in self.workflows:
            return "This run uses the changed workflow."
        if self._step_dependency(run["spec"]["steps"]):
            return "This run's saved steps use an affected role or policy."
        current = self.current_workflows.get(run["workflow_id"])
        if current is not None:
            try:
                spec = parse_workflow_spec(current, organization_id=self.organization_id)
            except WorkflowContractError:
                raise RunRequestError("Could not verify the current workflow dependencies for an active managed run.") from None
            if self._step_dependency(spec["steps"]):
                return "The run's current workflow uses an affected role or policy."
        return None


def _direct_blockers(org: OrgPaths, impact: Impact) -> list[dict]:
    if not impact.direct_ids:
        return []
    from .session_management import iter_direct_sessions

    rows = []
    for row, state in iter_direct_sessions(org):
        workflow_id, role_id = state.get("workflow_id"), state.get("role_id")
        hashes = state.get("team_pack_hashes")
        if (impact.direct_kind == "workflow" and isinstance(workflow_id, str)
                and workflow_id in impact.direct_ids):
            reason = "This session uses the changed workflow."
        elif impact.direct_kind == "role" and (
            (isinstance(role_id, str) and role_id in impact.direct_ids)
            or (isinstance(hashes, dict) and impact.direct_ids.intersection(hashes))
        ):
            reason = "This session has the changed role in its assignment."
        else:
            continue
        rows.append({**row, "block_reason": reason})
    return sorted(rows, key=lambda row: (row["updated_at"] or "", row["reference"]), reverse=True)


def proposal_impact(org: OrgPaths, meta: dict, artifact: str = "") -> Impact:
    """Check saved steps and current membership, including replaced definitions."""
    kind, key = meta["kind"], meta["target_id"]
    relpath = meta.get("target_relpath") or authoring.default_target_relpath(kind, key)
    path = authoring._confined_path(org.knowledge_dir, relpath)
    changed = {key}
    replaces_target = path.is_file()
    pending = []
    if artifact:
        candidate, _ = authoring._parse_doc(artifact)
        pending.extend(_superseded_targets(candidate.get("supersedes")))
    if replaces_target:
        _stat(path)
        live = path.read_text(encoding="utf-8")
        if kind in ("workflow", "role") and live == artifact.replace("\r\n", "\n"):
            return Impact(set(), set(), set())
        old = _parse_frontmatter(live) or {}
        if old.get("id"):
            changed.add(old["id"])
        pending.extend(_superseded_targets(old.get("supersedes")))
    if pending:
        # Match the injector's traversal through inactive intermediate policies.
        library = _read_pack_docs(org.knowledge_dir)
        if isinstance(library, str):
            raise RunRequestError("Could not verify the policy dependencies.")
        links = {doc["id"]: _superseded_targets(doc["supersedes"]) for doc in library}
        while pending:
            target = pending.pop()
            if target not in changed:
                changed.add(target)
                pending.extend(links.get(target, []))

    direct = {}
    if kind in ("workflow", "role"):
        direct = {"direct_kind": kind, "direct_ids": changed if replaces_target else changed - {key}}

    # Activation changes the roster pinned in every managed catalog digest.
    if org.manifest and authoring._new_role_manifest_update(org, meta, path):
        return Impact(set(), set(), set(), mandatory=True, **direct)

    # IDs are shared across the library. Changes to a supersession link can
    # remove or restore a dependency even when no role was explicitly attached.
    mandatory = set(_BASE_POLICIES)
    if org.manifest:
        mandatory.update(pin.id for pin in org.manifest.shared_policies if pin.mode == "mandatory")
    if changed & mandatory:
        return Impact(set(), set(), set(), mandatory=True, **direct)
    # A workflow edit has no effect on another workflow's role or policy
    # membership unless it changes a supersession link.
    if kind == "workflow" and changed == {key}:
        return Impact(changed, set(), set(), **direct)

    authoring.require_complete_library(org.knowledge_dir)
    today = date.today().isoformat()
    excluded = set(org.manifest.excluded_ids) if org.manifest else set()
    docs = [doc for doc in authoring.discover_active_docs(org.knowledge_dir)
            if doc["id"] not in excluded and doc["effective_from"] <= today]
    roles = changed.union(meta.get("attach_roles") or [])
    roles.update(doc["id"] for doc in docs if doc["type"] == "role"
                 and changed.intersection(doc["required_ids"]))
    workflows = {doc["id"]: doc["frontmatter"] for doc in docs if doc["type"] == "workflow"
                 and doc["frontmatter"].get("active", True) is not False}
    return Impact(changed, roles, changed, current_workflows=workflows, organization_id=org.org_id, **direct)


def _target(org: OrgPaths, pid: str) -> Impact:
    if not isinstance(pid, str) or not authoring.ID_RE.fullmatch(pid):
        raise RunRequestError("Select a staged proposal.")
    bundle = authoring.get_proposal(org.knowledge_dir, pid)
    meta = bundle["proposal"]
    if meta["id"] != pid or meta["status"] != "staged":
        raise RunRequestError("The proposal changed. Refresh the review.")
    return proposal_impact(org, meta, bundle["artifact_markdown"])


def check_publication(org: OrgPaths, meta: dict, artifact: str) -> None:
    """Caller holds the authoring and direct session locks for the organization."""
    try:
        path = _store_path(org)
        impact = proposal_impact(org, meta, artifact)
        if _direct_blockers(org, impact):
            raise RunRequestError("Finish or close the affected sessions in Studio and refresh the proposal.")
        if not path.exists():
            return
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for (encoded,) in db.execute("SELECT state FROM runs WHERE organization_id=?", (org.org_id,)):
                if impact.blocks(json.loads(encoded)):
                    raise RunRequestError("Finish or cancel the affected managed runs and refresh the proposal.")
    except RunRequestError:
        raise
    except (KeyError, TypeError, OSError, ValueError, sqlite3.Error, yaml.YAMLError):
        raise RunRequestError("Could not verify the proposal dependencies. Refresh and check the organization setup.") from None


def _store_path(org: OrgPaths) -> Path:
    path = org.data_dir / STORE_FILENAME
    if org.data_dir != record_root(org.org_root) / "data" or path.resolve() != path:
        raise RunRequestError("The managed run store is unavailable.")
    if os.path.lexists(path):
        _stat(path)
    return path


def restart_scope_problem(controller, run: dict, task: str) -> str | None:
    """Preserve the execution boundary even if redaction changed the saved intent."""
    if _is_plan_only(task):
        return None
    if run.get("plan_only"):
        return "The saved task lost its planning-only restriction. Review a new task."

    def limited(spec):
        return (len(spec["steps"]) == 1 and spec["completion"]["hook_id"] == "none"
                and not spec["steps"][0]["exclusive_paths"] and not spec["steps"][0].get("workers"))

    # Historic runs have no explicit intent bit. Do not silently expand what
    # could have been a single planning step into delivery or a publishing hook.
    if "plan_only" not in run and limited(run["spec"]):
        specs, _, _, _ = controller._catalog()
        current = [s for s in specs if s["workflow_id"] == run["workflow_id"] and s.get("active", True)]
        if len(current) != 1 or current[0]["legacy"] or not limited(current[0]):
            return "The original run may be planning-only. Review a new task."
    return None


def _health(org: OrgPaths, run: dict, saved: str | None, task: str | None, catalogs: dict,
            shared_controller) -> tuple[str, str | None, bool]:
    # Use the controller's real catalog, including run-specific grants. Calling its
    # normal dispatch policy check here would revoke runs just by opening a page.
    try:
        plan = recovery_plan(org.data_dir / STORE_FILENAME, run_id=run["run_id"],
                             organization_id=org.org_id, repository_id=str(org.target_repo_root))
        if plan["version"] != run["version"]:
            return "unknown", "The run changed. Refresh to check it again.", False
        reasons = plan["blocked_reasons"]
        if "REFUSE_OUTBOX" in reasons:
            return "attention", "Verify the last delivery before restarting. It may already have happened.", False
        if run["status"] not in ACTIVE:
            if run["status"] != "cancelled" or not saved:
                return "ended", None, False
            if run.get("plan_only") is not False:
                problem = restart_scope_problem(shared_controller(), run, task or "")
                if problem:
                    return "ended", problem, False
            return "ended", None, True
        if run["revoked"]:
            return "invalid", "Authorization was revoked. Resolve the policy issue or cancel before restarting.", False
        if not saved:
            return "invalid", "The saved workflow configuration is missing.", False
        controller = shared_controller()
        auth = controller._authorization(run["run_id"])
        key = (run["workflow_id"], json.dumps(auth, sort_keys=True))
        if key not in catalogs:
            try:
                _, catalogs[key] = controller._resolve("", run["workflow_id"], auth)
            except WorkflowContractError:
                return "invalid", "The workflow is no longer available or its definition is invalid.", False
        if catalogs[key] != saved:
            return "invalid", "The workflow, instructions or permissions changed since this run started.", False
        if "REFUSE_TIMEOUT" in reasons:
            return "attention", "An assignment expired. Check recovery before dispatching again.", False
        if reasons or run["status"] == "paused":
            return "attention", "This run needs an operator recovery check.", False
        return "current", None, False
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error, yaml.YAMLError):
        return "unknown", "Could not verify the current workflow or permissions. Check recovery in chat.", False


def _list(org: OrgPaths, payload: dict, target: Impact | None, *, active_only: bool = False,
          skipped: list | None = None) -> list[dict]:
    path = _store_path(org)
    if not path.exists():
        return []
    rows = []
    catalogs = {}

    @cache
    def shared_controller():
        # One listing checks every run against the same organization policy.
        controller = WorkflowAccess(org).controller()
        controller.authorization = cache(controller.authorization)
        return controller

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        query = ("SELECT r.run_id, r.state, b.catalog_digest, b.task FROM runs r "
                 "LEFT JOIN broker_runs b ON b.run_id=r.run_id WHERE r.organization_id=?")
        args = [org.org_id]
        if "run_id" in payload:
            query += " AND r.run_id=?"
            args.append(resolve_reference(org, payload["run_id"]))
        for key, encoded, saved, task in db.execute(query + " ORDER BY r.rowid DESC", args).fetchall():
            run = json.loads(encoded)
            if active_only and run.get("status") not in ACTIVE:
                continue
            block_reason = target.block_reason(run) if target else None
            if target and block_reason is None:
                continue
            if (run.get("organization_id") != org.org_id or run.get("run_id") != key
                    or run.get("repository_id") != str(org.target_repo_root)):
                if target:
                    raise RunRequestError("A blocker belongs to an unavailable repository. Check the organization setup.")
                if skipped is not None:
                    skipped.append(key)
                continue
            health, reason, restart = _health(org, run, saved, task, catalogs, shared_controller)
            reference = run_reference(key)
            if restart and not task:
                restart, reason = False, "The original task is unavailable."
            rows.append({
                **{k: run[k] for k in ("run_id", "workflow_id", "status", "active_step_id", "version")},
                "team_id": run.get("team_id"), "revoked": bool(run.get("revoked")),
                "health": health, "reason": reason,
                **({"block_reason": block_reason} if block_reason else {}),
                **({"reference": reference} if reference != key else {}),
                "can_cancel": run["status"] in ACTIVE, "can_restart": restart,
            })
    return rows


def list_active(org: OrgPaths) -> tuple[list[dict], bool]:
    """Active runs with their health, and whether none was left out. Changes no run and needs no operator."""
    skipped = []
    return _list(org, {}, None, active_only=True, skipped=skipped), not skipped


def _cancel(org: OrgPaths, key: str, version: int) -> None:
    # Cancelling stale work must not require the obsolete catalog to resolve.
    _store_path(org)
    with authoring._authoring_data_lock(org.data_dir):
        current = WorkflowAccess(org)._organization()
        try:
            WorkflowAccess(current).require_operator()
        except ValueError:
            raise RunRequestError("Cancellation requires an active operator credential for this organization.") from None
        path = _store_path(current)
        if not path.exists():
            raise RunRequestError("The run is unavailable.")
        store = WorkflowStore(path)
        key = resolve_reference(current, key)
        run = store.get_run(key, organization_id=current.org_id)
        if (not run or run.get("run_id") != key or run.get("organization_id") != current.org_id
                or run.get("repository_id") != str(current.target_repo_root)):
            raise RunRequestError("The run is unavailable.")
        if run["status"] not in ACTIVE:
            raise RunRequestError("This run already ended. Refresh the list.")
        try:
            workflow_engine.cancel_run(store, run_id=key, expected_version=version,
                                       reason="Cancelled by the local Studio operator")
        except WorkflowConflictError:
            raise RunRequestError("The run changed. Refresh and review it before cancelling.") from None


def manage_runs(org: OrgPaths, payload: dict) -> dict:
    authoring._require_host_authoring()
    if org.manifest and org.manifest.status != "active":
        raise RunRequestError("This organization is inactive.")
    key = payload.get("run_id")
    if "run_id" in payload and (not isinstance(key, str) or not _ID.fullmatch(key)):
        raise RunRequestError("Invalid run reference.")
    if payload.get("action") == "list" and payload.keys() in (
        {"action"}, {"action", "run_id"}, {"action", "proposal_id"},
    ):
        target = _target(org, payload["proposal_id"]) if "proposal_id" in payload else None
        result = {"ok": True, "runs": _list(org, payload, target)}
        if target is not None:
            result["sessions"] = _direct_blockers(org, target)
        return result
    if payload.get("action") == "cancel" and payload.keys() == {"action", "run_id", "expected_version"}:
        version = payload["expected_version"]
        if type(version) is int and version > 0:
            _cancel(org, key, version)
            return {"ok": True}
    raise RunRequestError("Invalid run request.")


def studio_manage_runs() -> int:
    try:
        root = find_code_root()
        if len(sys.argv) != 2 or Path.cwd().resolve() != root:
            raise RunRequestError("Run management requires local Studio.")
        result = manage_runs(resolve_org(root, sys.argv[1]), authoring._read_stdin_json())
    except RunRequestError as exc:
        result = {"ok": False, "error": str(exc)}
    except (KeyError, TypeError, OSError, ValueError, RuntimeError, sqlite3.Error, yaml.YAMLError):
        result = {"ok": False, "error": "Could not verify managed runs. Refresh and check the organization setup."}
    print(json.dumps(redact_obj(result)))
    return 0 if result["ok"] else 1
