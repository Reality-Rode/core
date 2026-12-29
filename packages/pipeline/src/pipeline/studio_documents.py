"""Operator approval of pinned project documents for the next Studio assignment."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from yaml import YAMLError

from . import operator_store as store, workflow_access, workflow_engine as engine
from . import workflow_project as project, workflow_references as refs
from .org_resolver import OrgPaths
from .redaction import redact_obj, redact_text
from .workflow_access import WorkflowAccess, _OPERATOR_TOKEN, _rollout_record
from .workflow_controller import STORE_FILENAME, provider_binding
from .workflow_inputs import _expiry
from .workflow_store import digest, snapshot_digest

_VERSION = re.compile(r"[0-9a-f]{32}")
_STALE = "REFUSE_STALE: preview the current document selection and assignment again"
_REFUSED = "REFUSE_INPUT: check the current assignment, committed document paths and document permissions"
_COLLISION = "REFUSE_CONFLICT: a local configuration grant already targets this assignment"
_HANDOFF = "REFUSE_HANDOFF: explicitly accept project-derived handoffs for this recipient"
_MODEL = "REFUSE_MODEL: the selected Codex model does not match the document approval"
_STORAGE = "REFUSE_INPUT: Studio document authorization is unavailable or has changed"


@dataclass(frozen=True)
class Ledger:
    root: Path
    scope: list[str]

    @classmethod
    def for_org(cls, org: OrgPaths) -> Ledger:
        scope = [str(org.code_root), org.org_id, str(org.target_repo_root)]
        root = workflow_access._profile_directory() / "studio-document-approvals" / digest(scope).removeprefix("sha256:")
        return cls(root, scope)

    @property
    def catalog(self) -> Path:
        return self.root / "catalog"

    def check(self, org: OrgPaths, *, create: bool) -> bool:
        # An absent namespace must leave existing manual and ordinary dispatch unchanged.
        if not create and not os.path.lexists(self.root):
            if os.path.lexists(self.root.parent):
                store._stat(self.root.parent, directory=True, private=True)
            return False
        profile = store._profile(org)
        if self.root.parent.parent != profile:
            project.refuse("operator storage changed")
        for directory in (self.root.parent, self.root):
            if create:
                store._private_directory(directory)
            else:
                store._stat(directory, directory=True, private=True)
            if store._checkout_or_org(directory):
                project.refuse("operator storage must be outside checkouts")
        return True

    def load(self) -> dict:
        return store._load(self.root / "ledger.json", self.scope)

    def save(self, entries: dict, before_publish) -> None:
        staged = self.root / "ledger.pending"
        store._discard_staged(staged)
        store._save(self.root / "ledger.json", staged, self.scope, entries, before_publish=before_publish)


def _slot(assignment: dict) -> str:
    return digest([assignment[field] for field in refs._BIND])


def _check_snapshot(run: dict) -> None:
    if run["snapshot_digest"] != snapshot_digest(run["spec"], run["baseline_digest"], run.get("team_id")):
        raise ValueError(_STALE)


def studio_live_read(access: WorkflowAccess, run: dict, assignment: dict) -> refs.Grant | None:
    """Return a Studio grant through the same validator used by manual live reads."""
    ledger = Ledger.for_org(access.org)
    try:
        if not ledger.check(access.org, create=False):
            return None
        if access.org.org_id != "default":
            store._canonical_org(access.org)
        saved = ledger.load().get(_slot(assignment), {}).get("approval")
        if saved is None:
            return None
        access.require_operator()
        _check_snapshot(run)
        if saved["grant"]["model"] != assignment["provider"].get("requested_model"):
            raise ValueError(_MODEL)
        grant = refs.select_grant([saved["grant"]], run, assignment, ledger.catalog, access.resolve_team)
        if grant is None:
            project.refuse("Studio approval binding is invalid")
        if grant.selection != "handoff":
            store._stat(ledger.catalog, directory=True, private=True)
        return grant
    except ValueError as exc:
        raise ValueError(_MODEL if str(exc) == _MODEL else _STORAGE) from None
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, YAMLError):
        raise ValueError(_STORAGE) from None


def _request(payload: dict) -> dict:
    if type(payload) is not dict or not {"action", "id"} <= payload.keys():
        raise ValueError(_REFUSED)
    action = payload["action"]
    required = {"version"} if action in ("approve", "revoke") else set()
    allowed = {"action", "id", "worker_id"} | required
    if action in ("preview", "approve"):
        allowed |= {"paths", "minutes", "revision", "accept_handoffs"}
    if action not in ("preview", "approve", "list", "revoke") or payload.keys() - allowed or required - payload.keys():
        raise ValueError(_REFUSED)
    for field in ("id", "worker_id"):
        if field in payload:
            value = payload[field]
            if (
                not isinstance(value, str) or len(value) > 256 or not value.strip()
                or not value.isprintable() or redact_text(value) != value
            ):
                raise ValueError(_REFUSED)
    if "version" in payload and (
        not isinstance(payload["version"], str) or not _VERSION.fullmatch(payload["version"])
    ):
        raise ValueError(_REFUSED)
    if action in ("list", "revoke"):
        return payload
    paths = payload.get("paths", [])
    minutes = payload.get("minutes", 15)
    commit = payload.get("revision", "HEAD")
    accept = payload.get("accept_handoffs", False)
    if (
        type(paths) is not list or len(paths) > project.MAX_FILES
        or type(minutes) is not int or not 1 <= minutes <= 60
        or type(commit) is not str or not (commit == "HEAD" or project.REVISION.fullmatch(commit))
        or type(accept) is not bool
    ):
        raise ValueError(_REFUSED)
    if len({project.check_path(path) for path in paths}) != len(paths):
        raise ValueError(_REFUSED)
    return {**payload, "paths": sorted(paths), "minutes": minutes, "revision": commit, "accept_handoffs": accept}


def _next_assignment(controller, run: dict, worker_id: str | None, model: str | None) -> tuple[dict, dict]:
    _check_snapshot(run)
    if run["revoked"] or run["status"] not in {"ready", "running"}:
        raise ValueError(_REFUSED)
    _, step = controller._step(run, run["active_step_id"])
    worker = controller._worker(step, worker_id)
    step_id = step["step_id"]
    assignments = run["assignment_ids"]
    corrective = run["superseded"].get(step_id, {})
    legacy = not step.get("workers")
    attempt = run["attempts"].get(step_id, 0) + int(run["status"] == "ready")
    if (
        worker in assignments or worker in run["pending_submissions"]
        or (legacy and (assignments or (corrective and worker not in corrective)))
        or not 1 <= attempt <= step["attempt_limit"]
        or any(effect["status"] == "uncertain" and effect["revision"] != run["revision"]
               for effect in controller.store.list_outbox(run["run_id"]))
    ):
        raise ValueError(_REFUSED)
    if not isinstance(model, str) or not model.strip():
        raise ValueError(_MODEL)
    binding = engine._provider(run, provider_binding(run["organization_id"], "codex-local", model))
    assignment = {
        "run_id": run["run_id"], "organization_id": run["organization_id"],
        "step_id": step_id, "role_id": step["role_id"], "agent_id": worker,
        "revision": run["revision"], "attempt": attempt, "team_id": run.get("team_id"), "provider": binding,
    }
    controller._require_checks(step)
    paths = engine._paths(step, worker)
    actions = ["read", "submit", "reject"]
    if paths:
        actions.append("propose_patch")
    if run["spec"]["communication"]["edges"]:
        actions.append("message")
    permissions = controller._pack(
        {"allowed_actions": actions, "exclusive_paths": paths, "required_policy_ids": step["required_policy_ids"]},
        step["role_id"], "",
    )["permissions"]
    if not {"read", "submit"} <= set(permissions["allowed_actions"]):
        raise ValueError(_REFUSED)
    return assignment, permissions


def _commit(repo: Path, revision: str) -> str:
    root = Path(os.fsdecode(project._git(repo, "rev-parse", "--show-toplevel").rstrip(b"\r\n")))
    if root.resolve() != repo.resolve():
        raise ValueError(_REFUSED)
    if revision == "HEAD":
        revision = project._git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    if not project.REVISION.fullmatch(revision) or project._git(repo, "cat-file", "-t", revision).strip() != b"commit":
        raise ValueError(_REFUSED)
    project._git(repo, "merge-base", "--is-ancestor", revision, "HEAD")
    return revision


def _check_delivery(grant: refs.Grant, permissions: dict, token: str) -> None:
    if grant.selection != "handoff":
        references, _ = refs.retrieve(refs.catalog(grant, permissions), None)
        if any(token in row.get("text", "") for row in references):
            raise ValueError(_REFUSED)


def _current_preview(approval: dict, protected: bool) -> dict:
    return {**approval["metadata"], "protected": protected,
            "approved": _expiry(approval["grant"]["expires_at"]) > datetime.now(UTC)}


def _matching_approvals(entries: dict, request: dict) -> Iterator[tuple[dict, dict]]:
    for entry in entries.values():
        if approval := entry.get("approval"):
            metadata = approval["metadata"]
            if metadata["run_id"] == request["id"] and (
                "worker_id" not in request or metadata["agent_id"] == request["worker_id"]
            ):
                yield entry, approval


def _revoke(entries: dict, request: dict) -> dict:
    matches = [(entry, approval) for entry, approval in _matching_approvals(entries, request)
               if approval["metadata"]["version"] == request["version"]]
    if len(matches) != 1:
        raise ValueError(_STALE)
    entry, approval = matches[0]
    del entry["approval"]
    # A draft predating revocation cannot restore the old grant.
    entry.pop("pending", None)
    metadata = dict(approval["metadata"])
    del metadata["expires_at"]
    return {**metadata, "approved": False, "version": uuid4().hex}


def _decide(ledger: Ledger, entries: dict, access: WorkflowAccess, controller, run: dict,
            request: dict, model: str | None, token: str) -> tuple[dict, str | None]:
    assignment, permissions = _next_assignment(controller, run, request.get("worker_id"), model)
    team = access.resolve_team(run["workflow_id"], run.get("team_id"))
    if not team or ("team_id" in run and run["team_id"] != team):
        raise ValueError(_REFUSED)
    protected = refs.protected_run(controller.store, run["run_id"])
    key = _slot(assignment)
    entry = entries.get(key, {})
    paths, accept = request["paths"], request["accept_handoffs"]
    lookup = request["action"] == "preview" and not paths and not accept
    current = entry.get("approval")
    if lookup and current:
        if current["grant"]["team_id"] == team:
            return _current_preview(current, protected), None
        raise ValueError(_REFUSED)
    if not lookup and refs.select_grant(
        _rollout_record(access.org).get("live_project_reads", []), run, assignment,
        access.live_input_root(), access.resolve_team,
    ) is not None:
        raise ValueError(_COLLISION)
    if not lookup and protected and not accept:
        raise ValueError(_HANDOFF)
    repo = access.org.target_repo_root
    commit = _commit(repo, request["revision"])
    metadata = {
        "run_id": run["run_id"], "team_id": team, "step_id": assignment["step_id"],
        "role_id": assignment["role_id"], "agent_id": assignment["agent_id"], "model": model,
        "attempt": assignment["attempt"], "revision": commit, "protected": protected, "approved": False,
        "accept_handoffs": accept,
    }
    if token in str(metadata) or redact_obj(metadata) != metadata:
        raise ValueError(_REFUSED)
    if lookup:
        return {**metadata, "files": [], "version": uuid4().hex}, None
    bind = {
        **{field: assignment[field] for field in refs._BIND}, "team_id": team, "model": model,
        "workflow_id": run["workflow_id"], "snapshot_digest": run["snapshot_digest"],
        "accept_project_handoffs": accept, "selection": "all" if paths else "handoff",
    }
    subject = {"bind": bind, "run_version": run["version"], "minutes": request["minutes"],
               "paths": paths, "protected": protected, "commit": commit}
    now = datetime.now(UTC)
    if request["action"] == "preview":
        if paths:
            store._private_directory(ledger.catalog)
            if store._checkout_or_org(ledger.catalog):
                raise ValueError(_REFUSED)
            catalog = project.prepare(repo, ledger.catalog, commit, paths, [], {})
            checksum = catalog["catalog_sha256"]
            files = [{field: row[field] for field in ("path", "sha256")} for row in catalog["files"]]
        else:
            checksum, files = "none", []
        metadata.update(files=files, version=uuid4().hex)
        preview_expiry = now + timedelta(minutes=10)
        _check_delivery(refs.Grant(ledger.catalog, checksum, bind["selection"], preview_expiry, team, accept),
                        permissions, token)
        entry["pending"] = {"subject": subject, "metadata": metadata, "checksum": checksum,
                            "expires_at": preview_expiry.isoformat(), "requested_revision": request["revision"]}
        entries[key] = entry
        return metadata, request["revision"]
    pending = entry.get("pending")
    if (
        not pending or pending["subject"] != subject
        or pending["metadata"]["version"] != request["version"]
        or _expiry(pending["expires_at"]) <= now
        or _commit(repo, pending["requested_revision"]) != commit
    ):
        raise ValueError(_STALE)
    checksum = pending["checksum"]
    expires = now + timedelta(minutes=request["minutes"])
    grant = {**bind, "catalog_sha256": checksum, "expires_at": expires.isoformat()}
    selected = refs.select_grant([grant], run, assignment, ledger.catalog, access.resolve_team)
    if selected is None:
        raise ValueError(_REFUSED)
    _check_delivery(selected, permissions, token)
    metadata.update(files=pending["metadata"]["files"], version=uuid4().hex,
                    approved=True, expires_at=grant["expires_at"])
    entry["approval"] = {"metadata": metadata, "grant": grant}
    del entry["pending"]
    return metadata, pending["requested_revision"]


def studio_documents(org: OrgPaths, payload: dict, *, model: str | None) -> dict:
    if org.org_id != "default":
        try:
            org = store._canonical_org(org)
        except (OSError, RuntimeError, ValueError, YAMLError):
            raise ValueError(_REFUSED) from None
    access = WorkflowAccess(org)
    access.require_operator()
    access.authorization()
    ledger = Ledger.for_org(org)
    try:
        request = _request(payload)
        token = os.environ.get(_OPERATOR_TOKEN, "")
        if not token or token in str(request):
            raise ValueError(_REFUSED)
        if request["action"] == "list":
            if not ledger.check(org, create=False):
                return {"approvals": []}
            approvals = [
                _current_preview(approval, approval["metadata"]["protected"])
                for _, approval in _matching_approvals(ledger.load(), request)
            ]
            return {"approvals": sorted(approvals, key=lambda item: (
                item["step_id"], item["agent_id"], item["attempt"], item["expires_at"],
            ))}
        ledger.check(org, create=True)
        with store._lock(ledger.root / "ledger.lock"):
            entries = ledger.load()
            rollout = _rollout_record(org)

            def reauthorize() -> None:
                access.require_operator()
                if _rollout_record(org) != rollout or not ledger.check(org, create=False):
                    raise ValueError(_STALE)
                access.authorization()

            if request["action"] == "revoke":
                result = _revoke(entries, request)
                ledger.save(entries, reauthorize)
                return {"documents": result}
            store._plain_directory(org.data_dir)
            store._stat(org.data_dir / STORE_FILENAME)
            controller = access.controller()
            run = controller.inspect(request["id"])
            _, authority = controller._policy_snapshot(run, revoke_on_drift=False)
            controller._require_input_channel(authority, live=True)
            # A writer lock keeps the active stage and dispatch attempt stable through publication.
            with controller.store.transaction():
                if controller.inspect(request["id"]) != run:
                    raise ValueError(_STALE)
                result, revision = _decide(ledger, entries, access, controller, run, request, model, token)
                if revision is not None:
                    def before_publish() -> None:
                        reauthorize()
                        _, current = controller._policy_snapshot(run, revoke_on_drift=False)
                        if (
                            current != authority
                            or _commit(org.target_repo_root, revision) != result["revision"]
                            or access.resolve_team(run["workflow_id"], run.get("team_id")) != result["team_id"]
                        ):
                            raise ValueError(_STALE)

                    ledger.save(entries, before_publish)
        return {"documents": result}
    except ValueError as exc:
        if str(exc) in {_STALE, _REFUSED, _COLLISION, _HANDOFF, _MODEL} or str(exc).startswith("REFUSE_POLICY: "):
            raise ValueError(str(exc)) from None
        raise ValueError(_REFUSED) from None
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, sqlite3.Error, YAMLError):
        raise ValueError(_REFUSED) from None
