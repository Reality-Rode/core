"""Organization-local Watchdog settings and a read-only view of session decisions."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from .org_resolver import OrgPaths, confined_path
from .redaction import redact_text
from .watchdog import normalize_config

_FIELDS = {"token_warn", "token_limit", "cadence_turns"}


def _profile_path(data: Path, workflow: str, role: str) -> Path:
    key = hashlib.sha256(json.dumps([workflow, role]).encode()).hexdigest()
    path = data / "watchdog-profiles" / (key + ".json")
    if path.resolve() != data.resolve() / "watchdog-profiles" / path.name:
        raise ValueError("Invalid Watchdog settings location")
    return path


def _validate(settings: dict) -> dict:
    if not isinstance(settings, dict) or settings.keys() != _FIELDS:
        raise ValueError("Provide warning, reset and monitor interval settings")
    normalize_config(settings)
    if not settings["token_warn"] < settings["token_limit"] <= 1_000_000:
        raise ValueError("Reset must exceed the warning and be at most 1,000,000 tokens")
    return settings


def effective_config(data: Path, workflow: str, role: str, base: dict | None) -> dict:
    cfg = normalize_config(base)
    path = _profile_path(data, workflow, role)
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return cfg
    except (OSError, ValueError):
        raise ValueError("Cannot read Watchdog settings. Restore workflow defaults in Studio.") from None
    return {**cfg, **_validate(settings)}


def _catalog(org: OrgPaths) -> dict:
    from .role_injection_export import discover_active_docs
    from .session_hook import STUDIO_TEMPLATE, STUDIO_WORKFLOW_ID, load_workflow_config

    docs = discover_active_docs(org.knowledge_dir)
    roles = {doc["id"] for doc in docs if doc["type"] == "role"}
    if org.manifest:
        roles.intersection_update(org.manifest.active_roles)
        roles.difference_update(org.manifest.excluded_ids)
    catalog = {}
    for doc in docs:
        fm = doc["frontmatter"]
        if doc["type"] != "workflow" or fm.get("schema_version") is not None:
            continue
        workflow = doc["id"]
        if org.manifest and workflow in org.manifest.excluded_ids:
            continue
        if (org.manifest and org.manifest.template and org.manifest.template.id == STUDIO_TEMPLATE
                and workflow != STUDIO_WORKFLOW_ID):
            # The owner catalog has no directory admission. Read profile data
            # without authorizing a session for the additional workflow.
            if (fm.get("organization_id", org.org_id) != org.org_id or fm.get("active", True) is not True
                    or fm.get("preview_only") or not all(isinstance(step, str) for step in doc["steps"])):
                continue
            cfg = {"steps": doc["steps"], "watchdog": fm.get("watchdog")}
        else:
            cfg = load_workflow_config(org.knowledge_dir, workflow)
        tickets = fm.get("ticket_roles") or {}
        members = set(cfg["steps"])
        if isinstance(tickets, dict):
            members.update(tickets)
        for role in sorted(members & roles):
            catalog[workflow, role] = cfg["watchdog"]
    return catalog


def _save(data: Path, catalog: dict, request: dict) -> None:
    if not isinstance(request, dict):
        raise ValueError("Expected Watchdog settings")
    workflow, role = request.get("workflow_id"), request.get("role_id")
    if not isinstance(workflow, str) or not isinstance(role, str) or (workflow, role) not in catalog:
        raise ValueError("Choose an active role and workflow in this organization")
    path = _profile_path(data, workflow, role)
    options = {k: v for k, v in request.items() if k not in {"workflow_id", "role_id"}}
    if options.keys() == {"reset"} and options["reset"] is True:
        path.unlink(missing_ok=True)
        return
    settings = _validate(options)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        tmp = Path(fh.name)
    try:
        tmp.write_text(json.dumps(settings), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def guidance(verdict: str) -> str:
    if verdict == "reset_or_compact":
        return ("Save work and compact or reset context. The agent must then run watchdog --ack-reset "
                "for this session and re-admit the same assignment before continuing.")
    if verdict == "warn":
        return "Work can continue. Save progress and review the cause before the next check."
    return "No Watchdog action required."


def _summary(state: dict, catalog: dict) -> dict | None:
    wd = state.get("watchdog")
    if not isinstance(wd, dict):
        return None
    decision = wd.get("intervention") or wd
    acknowledged = bool(decision.get("acknowledged"))
    stopped = bool(wd.get("reset_required"))
    verdict = "reset_or_compact" if stopped else decision.get("verdict", "ok")
    if verdict not in ("warn", "ok", "reset_or_compact"):
        return None
    role = decision.get("role_id") or state.get("role_id")
    workflow = decision.get("workflow_id") or state.get("workflow_id")
    cancelled = state.get("cancelled") is True
    completed = bool(state.get("completed")) and not cancelled
    if not all(isinstance(v, str) for v in (role, workflow, state.get("session_id"))):
        return None
    cfg = normalize_config(catalog.get((workflow, role)))
    context = decision.get("context_tokens")
    reason = decision.get("reset_reason") or decision.get("reason") or "within limits"
    action = guidance(verdict)
    if acknowledged:
        action = "Compaction acknowledged. Re-admit the same assignment to resume."
    if completed:
        action = "Assignment complete."
    if cancelled:
        action = "Session closed in Studio."
    return {
        "session_id": redact_text(state["session_id"])[:160], "workflow_id": workflow, "role_id": role,
        "team_id": state.get("team_id"), "completed": completed, "acknowledged": acknowledged,
        **({"cancelled": True} if cancelled else {}),
        "verdict": verdict, "reason": redact_text(str(reason))[:600], "action": action,
        "updated_at": decision.get("updated_at") or state.get("updated_at") or "",
        "context_tokens": context if type(context) is int and context > 0 else None,
        **{k: decision.get(k, cfg[k]) for k in ("token_warn", "token_limit")},
    }


def panel(org: OrgPaths, request: dict | None = None) -> dict:
    catalog = _catalog(org)
    if request is not None:
        _save(org.data_dir, catalog, request)
    profiles = []
    for (workflow, role), base in catalog.items():
        invalid = False
        try:
            cfg = effective_config(org.data_dir, workflow, role, base)
            overridden = _profile_path(org.data_dir, workflow, role).exists()
        except (ValueError, OSError):
            # Keep alerts visible and let the owner repair only this profile.
            cfg = normalize_config(base)
            overridden = invalid = True
        profiles.append({"workflow_id": workflow, "role_id": role,
                         "overridden": overridden, "invalid": invalid,
                         **{k: cfg[k] for k in _FIELDS}})
    sessions = []
    directory = confined_path(org.data_dir, "role-sessions")
    for path in directory.glob("*.json"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            state = json.loads(path.read_bytes())
            if state.get("org_id", "default") != org.org_id:
                continue
            row = _summary(state, catalog)
            if row:
                sessions.append(row)
        except (OSError, ValueError, TypeError, AttributeError):
            # A partial legacy session write must not hide other interventions.
            continue
    sessions.sort(key=lambda row: str(row["updated_at"]), reverse=True)
    return {"ok": True, "profiles": profiles, "sessions": sessions}


def main() -> int:
    from .org_context import resolve_org

    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--org", required=True)
    parser.add_argument("command", choices=["show", "save"])
    args = parser.parse_args()
    try:
        org = resolve_org(args.repo, args.org)
        request = None
        if args.command == "save":
            request = json.load(sys.stdin)
            if not isinstance(request, dict):
                raise ValueError("Expected Watchdog settings")
        print(json.dumps(panel(org, request)))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": redact_text(str(exc))[:240]}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
