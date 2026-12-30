"""Team-scoped, optional Guide context for ordinary (non-managed) sessions."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from .guide_library import LIBRARY_FILENAME, GuideLibrary

ACTIONS = ("list", "search", "outline", "read", "checkpoint", "resume")
FIELDS = {"action", "guide_id", "step_id", "section_id", "query", "cursor", "status",
          "expected_version", "request_id", "revision"}


def validate_request(request: dict) -> dict:
    if (not isinstance(request, dict) or request.keys() - FIELDS
            or request.get("action") not in ACTIONS):
        raise ValueError("Invalid Guide operation")
    for key, value in request.items():
        if key in ("revision", "expected_version"):
            if type(value) is not int or not 0 <= value < 2**63:
                raise ValueError("Invalid Guide version")
        elif not isinstance(value, str) or len(value.encode()) > 2048:
            raise ValueError("Invalid Guide argument")
    return request


def _assignment(state: dict) -> str:
    # An optimistic concurrency marker. Team authorization is checked separately.
    return f"{state['step']}-{state['admitted_at']}"


def _context(state: dict, knowledge: Path) -> dict:
    from .session_hook import _workflow_path

    workflow = state["workflow_id"]
    revision = hashlib.sha256(_workflow_path(knowledge, workflow).read_bytes()).hexdigest()
    session = state["session_id"]
    step, role = state["step"], state["role_id"]
    # A rework round can revisit several roles. Find the last round in which
    # this assignment was active, including a jump past an intermediate role.
    history = state.get("rework_history", [])
    round_id = len(history)
    recheck = {}
    if history and history[-1]["to_step"] == step and history[-1]["to_role"] == role:
        prior = max((i for i, event in enumerate(history[:-1], 1)
                     if event["to_step"] <= step <= event["from_step"]), default=0)
        recheck = {"recheck_id": str(round_id), "recheck_owner": f"step:{step}:{role}:{prior}"}
    return {
        "run_id": state.get("workflow_run_id") or session,
        "work_id": f"session:{session}", "actor": state["role_id"],
        "role_id": state["role_id"], "policy_ids": [key for key in state["injected_ids"] if key != state["role_id"]],
        "workflow_id": workflow, "workflow_revision": revision,
        "position": state["step"], "step_id": str(state["step"]),
        "checkpoint_owner": f"step:{step}:{role}:{round_id}", **recheck,
    }


def summaries(library: GuideLibrary, context: dict, **extra) -> dict | None:
    if not library.available():
        return None
    result = {**library.hints(context), **extra}
    while len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()) > 1024:
        if not result["items"]:
            return None
        result["items"].pop()
        result["truncated"] = True
    return result


def admission(state: dict, knowledge: Path, data: Path) -> dict | None:
    if not state.get("team_id") or state.get("completed") or not (data / LIBRARY_FILENAME).is_file():
        return None
    try:
        library = GuideLibrary(data, state["team_id"])
        context = _context(state, knowledge)
        hints = summaries(library, context, assignment=_assignment(state), tool="guide")
        if hints:
            result = {"guides": hints}
            # This is an ephemeral sibling of the mandatory policy pack. Never
            # put imported source text into the persisted session or telemetry.
            if selected := library.relevant(context, state.get("task") or "", hints):
                result["guide_context"] = selected
            return result
        return None
    except (ValueError, OSError, sqlite3.Error):
        # A local library outage must never prevent mandatory policy delivery.
        return None


def request_guide(org, session: str, assignment: str, request: dict, *, include_image=False) -> dict:
    """Resolve the caller's actual directory binding again on every operation."""
    validate_request(request)
    org, state = _authorized(org, session, assignment)
    context = _context(state, org.knowledge_dir)

    def still_current():
        # Recheck after acquiring the SQLite writer lock. A queued write must
        # not survive a handoff or directory reassignment while it was waiting.
        _, current = _authorized(org, session, assignment)
        return current["team_id"] == state["team_id"]

    context["authorize_write"] = still_current
    library = GuideLibrary(org.data_dir, state["team_id"])
    result = library.request(context, request)
    if include_image and result.get("image_section_id"):
        import base64

        if not still_current():
            raise ValueError("Guide assignment changed")
        result["image_png"] = base64.b64encode(library.image(context, result)).decode("ascii")
    return result


def _authorized(org, session, assignment):
    from . import session_hook as hook
    from .org_context import resolve_org
    from .project_runtime import check_client
    from .team_directories import match_team
    from .workflow_access import WorkflowAccess

    route = match_team(org.code_root, Path.cwd())
    if not route or route.org_id != org.org_id or not isinstance(session, str) or not session:
        raise ValueError("A team directory and active session are required")
    current = resolve_org(org.code_root, org.org_id)
    if current.org_root != org.org_root or current.data_dir != org.data_dir:
        raise ValueError("Organization storage changed")
    org = current
    check_client(org)
    state = hook._load_state(org.data_dir, session)
    if (not state or state.get("session_id") != session or state.get("org_id") != org.org_id
            or state.get("completed") or not state.get("role_id") or not state.get("admitted_at")
            or _assignment(state) != assignment or hook._studio_resume_refusal(state) or hook._reset_refusal(state)
            or hook._managed_refusal(org.data_dir, session, state.get("workflow_run_id"))):
        raise ValueError("Re-admit the current assignment to use Guides")
    team = hook._TeamAdmission(route, tuple(WorkflowAccess(org).shared_policies()),
                               frozenset(org.manifest.excluded_ids if org.manifest else ()))
    hook._team_workflow(team, org.knowledge_dir, None, state)
    hook._check_team_session(state, team, org.knowledge_dir, refresh=False)
    return org, state
