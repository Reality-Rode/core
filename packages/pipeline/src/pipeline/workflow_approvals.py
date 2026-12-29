"""Operator-only approval controls for the private studio review inbox."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

from yaml import YAMLError

from . import action_board
from .operator_store import (
    _canonical_org, _checkout_or_org, _decode, _discard_staged, _load, _lock,
    _plain_directory, _private_directory, _profile, _save, _stat,
)
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
from .workflow_access import WorkflowAccess, _OPERATOR_TOKEN, _rollout_record
from .workflow_controller import STORE_FILENAME, WorkflowController
from .workflow_store import digest, snapshot_digest


_REQUEST_LIMIT = 16 * 1024
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_CURRENT_SUBJECT_OPS = {"propose", "approve", "deliver"}
_RESOLVED_EFFECTS = {"succeeded", "cancelled", "failed", "not_delivered"}
_AUTH_ERROR = "Action approvals require an authorized operator and active project."
_REQUEST_ERROR = "Action approval request refused. Check the current action state and run evidence."
_STORAGE_ERROR = "Action approval storage is unavailable or unsafe."


class WorkflowApprovalError(ValueError):
    """An action approval refusal with a fixed operator-safe message."""


def _is_digest(value: object) -> bool:
    return type(value) is str and _DIGEST.fullmatch(value) is not None


def _manifest(run: dict) -> tuple[list[dict], list[str]]:
    accepted = run["accepted"]
    steps = run["spec"]["steps"]
    if not steps or accepted.keys() != {step["step_id"] for step in steps}:
        raise ValueError(_REQUEST_ERROR)
    records = []
    digests = set()
    for step in steps:
        step_id = step["step_id"]
        workers = accepted[step_id]
        expected_workers = {worker["id"] for worker in step.get("workers", [])} or {step["role_id"]}
        if workers.keys() != expected_workers:
            raise ValueError(_REQUEST_ERROR)
        for worker_id, submission in sorted(workers.items()):
            submission_id = submission["submission_id"]
            assignment_id = submission["assignment_id"]
            revision = submission["revision"]
            if (
                not all(type(value) is str and value for value in (worker_id, submission_id, assignment_id))
                or submission["step_id"] != step_id or submission["agent_id"] != worker_id
                or run["submissions"].get(submission_id) != submission
                or type(revision) is not int or not 0 < revision <= run["revision"]
            ):
                raise ValueError(_REQUEST_ERROR)
            artifacts = {}
            for artifact in submission["artifacts"]:
                artifact_id, content_digest = artifact["artifact_id"], artifact["digest"]
                if (
                    type(artifact_id) is not str or not artifact_id or artifact_id in artifacts
                    or not _is_digest(content_digest) or artifact["immutable"] is not True
                    or run["artifact_digests"].get(artifact_id) != content_digest
                ):
                    raise ValueError(_REQUEST_ERROR)
                artifacts[artifact_id] = content_digest
                digests.add(content_digest)
            if not artifacts:
                raise ValueError(_REQUEST_ERROR)
            records.append({
                "step_id": step_id, "worker_id": worker_id, "submission_id": submission_id,
                "assignment_id": assignment_id, "revision": revision, "artifacts": artifacts,
            })
    return records, sorted(digests)


def _subject(controller: WorkflowController, run_id: str) -> dict:
    run = controller.inspect(run_id)
    if (
        run["status"] != "complete" or run["revoked"] is not False
        or run["run_id"] != run_id or run["organization_id"] != controller.organization_id
        or type(run["revision"]) is not int or run["revision"] <= 0
        or not _is_digest(run["snapshot_digest"])
        or run["snapshot_digest"] != snapshot_digest(run["spec"], run["baseline_digest"], run.get("team_id"))
        or any(effect["status"] not in _RESOLVED_EFFECTS for effect in controller.store.list_outbox(run_id))
    ):
        raise ValueError(_REQUEST_ERROR)
    controller._policy(run)
    manifest, artifacts = _manifest(run)
    for content_digest in artifacts:
        controller._content(content_digest)
    return {
        "run_id": run_id, "workflow_id": run["workflow_id"], "revision": run["revision"],
        "snapshot_digest": run["snapshot_digest"], "manifest_digest": digest(manifest),
        "artifacts": artifacts,
    }


class WorkflowApprovals:
    """Persist action decisions and inbox items in one operator-only ledger."""

    def __init__(self, org: OrgPaths):
        self._org = org

    def require_operator(self) -> None:
        self._authorized_scope()

    def _authorized_scope(self) -> tuple[Path, list[str]]:
        try:
            org = _canonical_org(self._org)
            profile = _profile(org)
            rollout = _rollout_record(org)
            access = WorkflowAccess(org)
            access.require_operator()
            access.authorization()
            rollout_project = Path(rollout["repository_id"])
            _plain_directory(rollout_project)
            if (
                rollout.get("enabled") is not True or rollout != _rollout_record(org)
                or str(rollout_project.resolve()) != str(org.target_repo_root)
            ):
                raise ValueError(_AUTH_ERROR)
            return profile, [str(org.code_root), org.org_id, str(org.target_repo_root)]
        except (OSError, RuntimeError, ValueError, YAMLError):
            raise WorkflowApprovalError(_AUTH_ERROR) from None

    def execute(self, request: dict) -> dict:
        profile, scope = self._authorized_scope()
        try:
            action_board.validate_request(request)
            # An unlabeled operator token would not match a credentials pattern.
            token = os.environ.get(_OPERATOR_TOKEN, "")
            if not token or any(token in value for value in request.values() if isinstance(value, str)):
                raise ValueError(_REQUEST_ERROR)
        except ValueError:
            raise WorkflowApprovalError(_REQUEST_ERROR) from None
        root = profile / "action-approvals"
        scope_digest = digest(scope)
        namespace = root / scope_digest.removeprefix("sha256:")

        def reauthorize() -> None:
            if self._authorized_scope() != (profile, scope):
                raise WorkflowApprovalError(_AUTH_ERROR)
            for directory in (root, namespace):
                _stat(directory, directory=True, private=True)
                if _checkout_or_org(directory):
                    raise ValueError(_STORAGE_ERROR)

        try:
            for directory in (root, namespace):
                _private_directory(directory)
                if _checkout_or_org(directory):
                    raise ValueError(_STORAGE_ERROR)
            with _lock(namespace / "ledger.lock"), ExitStack() as run_lock:
                reauthorize()
                path = namespace / "ledger.json"
                staged = namespace / "ledger.pending"
                state = _load(path, scope)
                _discard_staged(staged)
                subject = None
                controller = None
                expiry = None
                now = datetime.now(UTC)
                try:
                    operation = request["op"]
                    if operation in _CURRENT_SUBJECT_OPS:
                        if operation == "propose":
                            run_id = request["run_id"]
                        else:
                            saved = action_board.apply(state, {
                                "op": "inspect", "action": request["action"], "request_id": request["request_id"],
                            }, None, now, scope_digest=scope_digest)
                            run_id = saved["subject"]["run_id"]
                        _plain_directory(self._org.data_dir)
                        _stat(self._org.data_dir / STORE_FILENAME)
                        controller = WorkflowAccess(self._org).controller()
                        # Keep the run and its evidence stable through inbox publication.
                        run_lock.enter_context(controller.store.transaction())
                        subject = _subject(controller, run_id)
                    before = digest(state)
                    result = action_board.apply(state, request, subject, datetime.now(UTC), scope_digest=scope_digest)
                    if operation in _CURRENT_SUBJECT_OPS:
                        summary = action_board.apply(state, {"op": "status", "action": request["action"]},
                                                     None, datetime.now(UTC), scope_digest=scope_digest)
                        expiry = summary["expires_at"]
                    elif operation in {"configure", "restore"}:
                        expiry = result["expires_at"]
                except (AttributeError, KeyError, OSError, TypeError, ValueError, sqlite3.Error):
                    raise WorkflowApprovalError(_REQUEST_ERROR) from None

                def before_publish() -> None:
                    reauthorize()
                    try:
                        if controller is not None:
                            controller._policy(controller.inspect(subject["run_id"]))
                        if expiry is not None and datetime.now(UTC) >= datetime.fromisoformat(expiry):
                            raise ValueError(_REQUEST_ERROR)
                    except (OSError, ValueError, sqlite3.Error):
                        raise WorkflowApprovalError(_REQUEST_ERROR) from None

                if digest(state) != before:
                    reauthorize()
                    _save(path, staged, scope, state, before_publish=before_publish)
                else:
                    before_publish()
                return result
        except WorkflowApprovalError:
            raise
        except (OSError, OverflowError, RuntimeError, ValueError, sqlite3.Error):
            raise WorkflowApprovalError(_STORAGE_ERROR) from None


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, "Invalid action approval arguments. Use --help for usage.\n")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(prog="python -m pipeline.workflow_approvals", description=__doc__, allow_abbrev=False)
    parser.add_argument("--org", required=True, help="Named organization")
    parser.add_argument("--request-json", required=True, choices=["-"], help="Read one JSON object from stdin")
    args = parser.parse_args(argv)
    try:
        approvals = WorkflowApprovals(resolve_org(find_code_root(), args.org))
        approvals.require_operator()
    except (OSError, RuntimeError, ValueError, YAMLError):
        print(_AUTH_ERROR, file=sys.stderr)
        return 1
    try:
        raw = sys.stdin.buffer.read(_REQUEST_LIMIT + 1)
        if len(raw) > _REQUEST_LIMIT:
            raise ValueError(_REQUEST_ERROR)
        result = approvals.execute(_decode(raw))
        encoded = json.dumps(result, allow_nan=False)
    except (OSError, RuntimeError, ValueError):
        print(_REQUEST_ERROR, file=sys.stderr)
        return 1
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
