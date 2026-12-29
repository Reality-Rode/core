"""Local Studio controls for managed runs. Never publish tasks or assignment details."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import authoring, workflow_engine
from .injector import _parse_frontmatter, _read_pack_docs, _superseded_targets
from .operator_store import _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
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

    def blocks(self, run: dict) -> bool:
        return not run.get("revoked") and run["status"] in ACTIVE and (
            self.mandatory or run["workflow_id"] in self.workflows
            or any(step["role_id"] in self.roles or self.policies.intersection(step.get("required_policy_ids", []))
                   for step in run["spec"]["steps"])
        )


def proposal_impact(org: OrgPaths, meta: dict, artifact: str = "") -> Impact:
    """Check saved steps and current membership, including replaced definitions."""
    kind, key = meta["kind"], meta["target_id"]
    relpath = meta.get("target_relpath") or authoring.default_target_relpath(kind, key)
    path = authoring._confined_path(org.knowledge_dir, relpath)
    # Activation changes the roster pinned in every managed catalog digest.
    if org.manifest and authoring._new_role_manifest_update(org, meta, path):
        return Impact(set(), set(), set(), mandatory=True)

    changed = {key}
    pending = []
    if artifact:
        candidate, _ = authoring._parse_doc(artifact)
        pending.extend(_superseded_targets(candidate.get("supersedes")))
    if path.is_file():
        _stat(path)
        old = _parse_frontmatter(path.read_text(encoding="utf-8")) or {}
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

    # IDs are shared across the library. Changes to a supersession link can
    # remove or restore a dependency even when no role was explicitly attached.
    mandatory = set(_BASE_POLICIES)
    if org.manifest:
        mandatory.update(pin.id for pin in org.manifest.shared_policies if pin.mode == "mandatory")
    if changed & mandatory:
        return Impact(set(), set(), set(), mandatory=True)
    docs = authoring.discover_active_docs(org.knowledge_dir)
    roles = changed.union(meta.get("attach_roles") or [])
    roles.update(doc["id"] for doc in docs if doc["type"] == "role"
                 and changed.intersection(doc["required_ids"]))
    flows = changed.copy()
    for doc in docs:
        if doc["type"] != "workflow":
            continue
        spec = parse_workflow_spec(doc["frontmatter"], organization_id=org.org_id)
        if any(step["role_id"] in roles or changed.intersection(step.get("required_policy_ids", []))
               for step in spec["steps"]):
            flows.add(doc["id"])
    return Impact(flows, roles, changed)


def _target(org: OrgPaths, pid: str) -> Impact:
    if not isinstance(pid, str) or not authoring.ID_RE.fullmatch(pid):
        raise RunRequestError("Select a staged proposal.")
    bundle = authoring.get_proposal(org.knowledge_dir, pid)
    meta = bundle["proposal"]
    if meta["id"] != pid or meta["status"] != "staged":
        raise RunRequestError("The proposal changed. Refresh the review.")
    return proposal_impact(org, meta, bundle["artifact_markdown"])


def check_publication(org: OrgPaths, meta: dict, artifact: str) -> None:
    """Caller holds the same authoring lock as managed run creation."""
    path = _store_path(org)
    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            impact = proposal_impact(org, meta, artifact)
            for (encoded,) in db.execute("SELECT state FROM runs WHERE organization_id=?", (org.org_id,)):
                if impact.blocks(json.loads(encoded)):
                    raise RunRequestError("Finish or cancel the affected managed runs and refresh the proposal.")
    except sqlite3.Error:
        raise RunRequestError("Unable to check managed runs. Refresh the proposal.") from None


def _store_path(org: OrgPaths) -> Path:
    path = org.data_dir / STORE_FILENAME
    if org.data_dir != org.org_root / "data" or path.resolve() != path:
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


def _health(org: OrgPaths, run: dict, saved: str | None, task: str | None, catalogs: dict) -> tuple[str, str | None, bool]:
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
                problem = restart_scope_problem(WorkflowAccess(org).controller(), run, task or "")
                if problem:
                    return "ended", problem, False
            return "ended", None, True
        if run["revoked"]:
            return "invalid", "Authorization was revoked. Resolve the policy issue or cancel before restarting.", False
        if not saved:
            return "invalid", "The saved workflow configuration is missing.", False
        controller = WorkflowAccess(org).controller()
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


def _list(org: OrgPaths, payload: dict) -> list[dict]:
    target = _target(org, payload["proposal_id"]) if "proposal_id" in payload else None
    path = _store_path(org)
    if not path.exists():
        return []
    rows = []
    catalogs = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        query = ("SELECT r.run_id, r.state, b.catalog_digest, b.task FROM runs r "
                 "LEFT JOIN broker_runs b ON b.run_id=r.run_id WHERE r.organization_id=?")
        args = [org.org_id]
        if "run_id" in payload:
            query += " AND r.run_id=?"
            args.append(resolve_reference(org, payload["run_id"]))
        for key, encoded, saved, task in db.execute(query + " ORDER BY r.rowid DESC", args).fetchall():
            run = json.loads(encoded)
            if target and not target.blocks(run):
                continue
            if (run.get("organization_id") != org.org_id or run.get("run_id") != key
                    or run.get("repository_id") != str(org.target_repo_root)):
                if target:
                    raise RunRequestError("A blocker belongs to an unavailable repository. Check the organization setup.")
                continue
            health, reason, restart = _health(org, run, saved, task, catalogs)
            reference = run_reference(key)
            if restart and not task:
                restart, reason = False, "The original task is unavailable."
            rows.append({
                **{k: run[k] for k in ("run_id", "workflow_id", "status", "active_step_id", "version")},
                "team_id": run.get("team_id"), "revoked": bool(run.get("revoked")),
                "health": health, "reason": reason,
                **({"reference": reference} if reference != key else {}),
                "can_cancel": run["status"] in ACTIVE, "can_restart": restart,
            })
    return rows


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
        return {"ok": True, "runs": _list(org, payload)}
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
