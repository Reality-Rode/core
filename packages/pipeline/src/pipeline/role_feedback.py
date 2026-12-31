"""Resolve one conversational correction against the admitted organization's roster."""

from __future__ import annotations

import hashlib
import os
import re
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import authoring
from .operator_store import _plain_directory, _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths
from .policy_metadata import validate_metadata
from .records_location import record_root
from .organization_manager import _path_id, _validate_tree
from .redaction import redact_text
from .role_injection_export import discover_active_docs
from .team_directories import TeamRoute, directory_lock, list_directories, match_team
from .team_maps import _current_documents, build_team_map, export_teams, installed_teams
from .team_setup import _team_data_lock


@dataclass(frozen=True)
class Target:
    role_id: str
    path: Path
    workflows: list[str]
    docs: dict


def validate_rule(value: object) -> str:
    if (not isinstance(value, str) or not value.isprintable() or not 1 <= len(value) <= 600
            or not value.strip() or redact_text(value) != value
            or value.lstrip().startswith(("---", "~~~", "\x60\x60\x60", "#", "<"))
            or re.search(r"\b(required_ids|allowed_tags|forbidden|attach_roles|on_complete)\s*:", value, re.I)):
        raise ValueError("Supply one short, non-sensitive plain-text rule")
    return value.strip()


def _name(value: str) -> str:
    return " ".join(value.casefold().replace("-", " ").split())


def resolve_role(roles: list[dict], value: str) -> str:
    """Exact IDs win. Never use task routing or substring similarity for a recipient."""
    if value.startswith("role-") and any(r["id"] == value for r in roles):
        return value
    name = _name(value)
    matches = {r["id"] for r in roles if name and name in {
        _name(r["id"].removeprefix("role-")), _name(r.get("name", "")),
    }}
    if len(matches) != 1:
        raise ValueError("Name one unambiguous active role or supply its exact role ID")
    return matches.pop()


@contextmanager
def locked_org(org: OrgPaths, *, routed: bool):
    """Use the team editor's lock order and reload settings under the locks."""
    _plain_directory(org.org_root)
    if org.data_dir != record_root(org.org_root) / "data":
        raise ValueError("Organization data path changed")
    with (_team_data_lock(org.code_root, org.org_root, create=True),
          directory_lock(org.code_root) if routed else nullcontext(),
          authoring._authoring_lock(org)):
        current = resolve_org(org.code_root, org.org_id)
        if (current.org_root != org.org_root or current.knowledge_dir != org.org_root / "knowledge"
                or current.data_dir != org.data_dir or current.target_repo_root != org.target_repo_root
                or (current.manifest and current.manifest.status != "active")):
            raise ValueError("Organization scope changed")
        _validate_tree(current.knowledge_dir, skip_proposals=True)
        proposals = current.knowledge_dir / "proposals"
        if os.path.lexists(proposals):
            _stat(proposals, directory=True)
        yield current


def role_evals(org: OrgPaths) -> Path:
    path = (org.org_root / org.manifest.evals.role_evals if org.manifest
            else org.org_root / "evals" / "roles")
    if os.path.lexists(path):
        _validate_tree(path)
    return path


def active_attached_policies(org: OrgPaths, required_ids: list[str]) -> dict[str, str]:
    if not required_ids:
        return {}
    excluded = org.manifest.excluded_ids if org.manifest else ()
    docs = _current_documents(org.knowledge_dir, org.org_id)
    policies = {}
    for doc_id in required_ids:
        if doc_id in excluded or doc_id not in docs:
            continue
        fm, body = docs[doc_id]
        if fm["type"] == "policy" and not fm.get("preview_only"):
            policies[doc_id] = body.strip()
    return policies


def resolve_target(org: OrgPaths, value: str, scope: dict) -> Target:
    """Re-run the same roster and ownership checks at capture and approval."""
    manifest = org.manifest
    team = scope["team_id"]
    current = build_team_map(
        org.knowledge_dir, organization_id=org.org_id,
        active_role_ids=manifest.active_roles if manifest else None,
        excluded_ids=manifest.excluded_ids if manifest else (),
    )
    role = resolve_role(current["roles"], value)
    source = scope["source_role_id"]
    if source not in {r["id"] for r in current["roles"]}:
        raise ValueError("Feedback requires an active reporting role")
    if scope["directory"]:
        folders = list_directories(org.code_root, org.org_id)["teams"].get(team, [])
        folder = next((Path(p) for p in folders if _path_id(Path(p)) == scope["directory"]), None)
        route = match_team(org.code_root, folder) if folder else None
        if (not route or route.org_id != org.org_id or route.team_id != team
                or scope["workflow_id"] not in route.workflow_ids
                or not {role, source}.issubset(route.role_ids)):
            raise ValueError("Feedback is outside the assigned directory team")
    workflows = sorted(
        flow["id"] for flow in current["workflows"]
        if any(step["role"] == role for step in flow["steps"])
    )
    if scope["managed"] and scope["workflow_id"] not in workflows:
        raise ValueError("Feedback is outside the managed workflow")
    if team:
        teams, _ = installed_teams(org.org_root, manifest)
        assigned = export_teams(teams or [], current)
        if not any(t["id"] == team and {role, source}.issubset(t["role_ids"])
                   and scope["workflow_id"] in t["workflow_ids"] for t in assigned):
            raise ValueError("Feedback is outside the assigned team")
        if any(t.id != team and (role in t.role_ids or set(workflows).intersection(t.workflow_ids))
               for t in teams or []):
            raise ValueError("A team-scoped proposal cannot change a shared role")
    docs = {doc["id"]: doc for doc in discover_active_docs(org.knowledge_dir)}
    doc = docs.get(role)
    if (not doc or doc["type"] != "role" or doc["frontmatter"].get("preview_only")
            or doc["effective_from"] > date.today().isoformat()
            or doc["frontmatter"].get("organization_id", org.org_id) != org.org_id
            or doc["frontmatter"].get("active", True) is not True
            or redact_text(doc["text"]) != doc["text"]):
        raise ValueError("The target role is unavailable")
    return Target(role, doc["path"], workflows, docs)


def capture_feedback(
    org: OrgPaths, state: dict, request: dict, *, route: TeamRoute | None = None,
    managed: bool = False, managed_roles: set[str] | None = None,
) -> dict:
    """Stage only. Session authority is supplied by the hook, never by the request."""
    from .feedback_review import stage_feedback

    required = {"role", "rule", "request_id"}
    if not isinstance(request, dict) or not required <= request.keys():
        raise ValueError("Expected role, rule and request_id")
    metadata = validate_metadata({key: request[key] for key in request.keys() - required})
    rule = validate_rule(request["rule"])
    key, role = request["request_id"], request["role"]
    if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key)
            or not isinstance(role, str) or not role.isprintable() or len(role) > 128):
        raise ValueError("Supply a role and an opaque retry ID")
    if (state.get("completed") or not state.get("session_id") or not state.get("role_id")
            or not state.get("workflow_id") or state.get("org_id") != org.org_id
            or (not managed and state.get("team_id") != (route.team_id if route else None))
            or (route and (managed or route.org_id != org.org_id))):
        raise ValueError("Feedback requires a current admission in this organization and team")
    source = state["role_id"]
    scope = {
        "organization_id": org.org_id, "team_id": state.get("team_id"), "source_role_id": source,
        "directory": _path_id(route.directory) if route else None,
        "workflow_id": state["workflow_id"], "managed": managed,
    }
    # Only an opaque digest of the retry key and session is retained.
    retry = hashlib.sha256(f"{state['session_id']}\0{key}".encode()).hexdigest()
    with locked_org(org, routed=route is not None) as current:
        target = resolve_target(current, source if role == "self" else role, scope)
        if managed and not {target.role_id, source}.issubset(managed_roles or ()):
            raise ValueError("Choose a role in the managed run")
        options = {"metadata": metadata} if metadata else {}
        return stage_feedback(current, target, scope, rule, retry, **options)
