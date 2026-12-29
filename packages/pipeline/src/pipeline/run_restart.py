"""Start a managed workflow again from a cancelled run's broker task."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3

from yaml import YAMLError

from .authoring import _authoring_data_lock
from .operator_store import _stat
from .org_context import resolve_org
from .org_resolver import find_code_root, validate_slug
from .run_management import resolve_reference, restart_scope_problem
from .workflow_access import WorkflowAccess
from .workflow_controller import STORE_FILENAME
from .workflow_recovery import recovery_plan
from .workflow_store import Record, digest, read_outbox

_RUN_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}")
_RESOLVED_EFFECTS = {"cancelled", "failed", "not_delivered", "succeeded"}
_PUBLIC_ERRORS = {
    "REFUSE_OPERATOR": "An active local operator credential is required.",
    "REFUSE_ORGANIZATION": "The managed workflow organization is unavailable.",
    "REFUSE_PATCH": "The patch baseline could not be verified or captured.",
    "REFUSE_POLICY": "Current managed workflow policy could not be verified.",
    "REFUSE_ROLLOUT": "The local managed workflow rollout is unavailable.",
    "REFUSE_RUN": "The managed run is unavailable in this organization and repository.",
    "REFUSE_STALE": "The restart identifier is already bound to a different run snapshot.",
    "REFUSE_TEAM": "The original workflow team is unavailable.",
    "REFUSE_WORKFLOW": "The original workflow is unavailable under the current configuration.",
}


class RestartRefusal(ValueError):
    """A fixed diagnostic suitable for chat output."""


def restart(access: WorkflowAccess, run_id: str, *, team: str | None = None) -> Record:
    if not _RUN_ID.fullmatch(run_id) or run_id.endswith("."):
        raise RestartRefusal("REFUSE_RUN: Expected a safe managed run identifier.")

    access.require_operator()
    org = access.org
    path = org.data_dir / STORE_FILENAME
    try:
        if path.resolve() != path:
            raise ValueError
        _stat(path)
    except (OSError, ValueError) as exc:
        raise RestartRefusal(
            "REFUSE_RUN: The managed run is unavailable in this organization and repository."
        ) from exc
    run_id = resolve_reference(org, run_id)
    controller = access.controller()
    source = controller.inspect(run_id)
    if source.get("run_id") != run_id or source.get("organization_id") != org.org_id:
        raise RestartRefusal("REFUSE_RUN: The managed run is unavailable in this organization and repository.")
    if source["status"] != "cancelled":
        if source["status"] == "paused" and source["revoked"]:
            raise RestartRefusal("REFUSE_RESTART: Cancel the revoked run before restarting it.")
        raise RestartRefusal("REFUSE_RESTART: Only cancelled runs can be restarted.")

    with controller.store.transaction(write=False) as db:
        if any(
            effect["status"] not in _RESOLVED_EFFECTS
            or effect["run_id"] != run_id or effect["organization_id"] != org.org_id
            for effect in read_outbox(db, run_id)
        ):
            raise RestartRefusal("REFUSE_OUTBOX: Reconcile unresolved effects before restarting this run.")
        saved = db.execute(
            "SELECT catalog_digest, task FROM broker_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
    if not saved or not isinstance(saved[1], str):
        raise RestartRefusal("REFUSE_RESTART: The original broker task is unavailable.")
    task = saved[1]
    if task.startswith("\x00") and controller._uses_patch_contract(source["spec"]):
        task = controller._patch_metadata(source, saved)["task"]
    if not isinstance(task, str) or not task.strip() or "\x00" in task:
        raise RestartRefusal("REFUSE_RESTART: The original broker task is invalid.")

    workflow_id = source["workflow_id"]
    team_id = source.get("team_id")
    replacement = "restart-" + digest([org.org_id, controller.repository_id, run_id]).removeprefix("sha256:")
    # Check attribution and start under the lock shared with proposal approval.
    with _authoring_data_lock(org.data_dir):
        _stat(path)
        current_team = controller._resolve_team(workflow_id, team_id)
        if team_id is None and current_team is not None and team != current_team:
            raise RestartRefusal(
                "REFUSE_TEAM: Review the workflow's current unique team and confirm it with --team."
            )
        if team is not None and team != current_team:
            raise RestartRefusal("REFUSE_TEAM: The supplied team does not match the workflow's team.")
        if team_id is not None and team_id != current_team:
            raise RestartRefusal("REFUSE_TEAM: The original workflow team attribution has changed.")
        problem = restart_scope_problem(controller, source, task)
        if problem:
            raise RestartRefusal("REFUSE_RESTART: " + problem)
        run = controller._start_locked(replacement, task, workflow_id, current_team)
    return {"run_id": replacement, "status": run["status"], "active_step_id": run["active_step_id"]}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage()
        self.exit(2, "REFUSE_REQUEST: Supply --org and --run-id, with --team if needed.\n")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(prog="python -m pipeline.run_restart", allow_abbrev=False)
    parser.add_argument("--org", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--inspect", action="store_true", help="read the recovery plan without starting a run")
    parser.add_argument("--team", help="confirm the current unique team for an unattributed cancelled run")
    args = parser.parse_args(argv)
    try:
        org = resolve_org(find_code_root(), validate_slug(args.org))
        access = WorkflowAccess(org)
        if args.inspect:
            access.require_operator()
            access.authorization()
            if not re.fullmatch(r"rrref-[0-9a-f]{32}", args.run_id):
                raise RestartRefusal("REFUSE_RUN: Expected a Studio run reference.")
            plan = recovery_plan(org.data_dir / STORE_FILENAME, run_id=resolve_reference(org, args.run_id),
                                 organization_id=org.org_id, repository_id=str(org.target_repo_root))
            plan["run_id"] = args.run_id
            output = {"ok": True, "recovery": plan}
        else:
            output = {"ok": True, **restart(access, args.run_id, team=args.team)}
    except RestartRefusal as exc:
        output = {"ok": False, "error": str(exc)}
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, YAMLError, sqlite3.Error) as exc:
        # Lower layers can include configuration, file paths or task data in errors.
        code = str(exc).partition(":")[0]
        message = (
            f"{code}: {_PUBLIC_ERRORS[code]}" if code in _PUBLIC_ERRORS
            else "REFUSE_RESTART: The managed run could not be restarted."
        )
        output = {"ok": False, "error": message}
    print(json.dumps(output))
    return 0 if output["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
