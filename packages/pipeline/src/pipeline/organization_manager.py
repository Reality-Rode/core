"""Prepare organization proposals for owner review from a directory-scoped manager chat."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path

import yaml

from . import authoring
from .injector import _parse_frontmatter
from .operator_store import _canonical_org, _plain_directory, _stat
from .org_resolver import OrgPaths, validate_slug
from .policy_promotion import chat_policy_path
from .records_location import overlaps_engine
from .redaction import redact_text
from .role_injection_export import discover_active_docs
from .session_hook import STUDIO_STEPS, STUDIO_TEMPLATE, STUDIO_WORKFLOW_ID
from .team_directories import TeamRoute, directory_lock, list_directories, match_team
from .team_maps import build_team_map, installed_teams
from .team_setup import _add_team_workflow_locked, _team_data_lock
from .workflow_draft import _content_end, _parse_sections

_RESERVED = {"role-organization-manager", "organization-management"}
_LIMIT = 128 * 1024
_OPERATIONS = {
    "list": (set(), set()),
    "get": ({"kind", "target_id"}, set()),
    "status": ({"id"}, set()),
    "preview": ({"kind", "target_id", "artifact_markdown"}, {"summary", "attach_roles"}),
    "stage": ({"kind", "target_id", "artifact_markdown"}, {"summary", "attach_roles"}),
    "prefer": ({"roles"}, {"summary", "stage"}),
}


def _path_id(directory: Path) -> str:
    return hashlib.sha256(os.fsencode(os.path.normcase(str(directory)))).hexdigest()


def _validate_tree(root: Path, *, skip_proposals: bool = False) -> None:
    # The general authoring dry run copies knowledge and evals. Reject linked
    # children before using it in a project-scoped command.
    _plain_directory(root)
    for directory, folders, files in root.walk():
        if skip_proposals and directory == root and "proposals" in folders:
            folders.remove("proposals")
        for folder in folders:
            _stat(directory / folder, directory=True)
        for filename in files:
            _stat(directory / filename)


def _scope_org(org: OrgPaths) -> OrgPaths:
    current = _canonical_org(org)
    project, code = current.target_repo_root, current.code_root
    if overlaps_engine(code, project):
        raise ValueError("Organization manager editing requires an external project")
    if current.knowledge_dir != current.org_root / "knowledge":
        raise ValueError("Organization knowledge location changed")
    _plain_directory(current.knowledge_dir)
    return current


def _check_route(org: OrgPaths, route: TeamRoute) -> None:
    if (route.org_id != org.org_id or route.repository not in (None, org.target_repo_root)
            or not route.directory.is_relative_to(org.target_repo_root)
            or match_team(org.code_root, route.directory) != route):
        raise ValueError("The project team assignment changed")


def _evals(org: OrgPaths) -> Path:
    root = org.org_root / org.manifest.evals.role_evals
    if root.exists():
        _validate_tree(root)
    return root


def _protected(org: OrgPaths) -> set[str]:
    return {
        *authoring.PROTECTED_SECURITY_POLICIES,
        "policy-studio-authorization",
        *(pin.id for pin in org.manifest.shared_policies if pin.mode == "mandatory"),
    }


def _proposal_meta(kdir: Path, proposal_id: str) -> dict:
    if not validate_slug(proposal_id).startswith(authoring.MANAGER_PROPOSAL_PREFIX):
        raise ValueError("Manager proposal is unavailable")
    root = kdir / "proposals"
    directory = root / proposal_id
    try:
        for entry in (root, directory):
            _stat(entry, directory=True)
        _stat(directory / "proposal.json")
        meta = json.loads((directory / "proposal.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Manager proposal is unavailable") from None
    if not isinstance(meta, dict) or meta.get("id") != proposal_id or not isinstance(meta.get("manager_scope"), dict):
        raise ValueError("Manager proposal is unavailable")
    return meta


def _manager_owners(org: OrgPaths) -> dict[str, set[str]]:
    root = org.knowledge_dir / "proposals"
    if not os.path.lexists(root):
        return {}
    _stat(root, directory=True)
    owners: dict[str, set[str]] = {}
    for directory in root.glob(authoring.MANAGER_PROPOSAL_PREFIX + "*"):
        try:
            meta = _proposal_meta(org.knowledge_dir, directory.name)
        except ValueError:
            continue
        scope = meta["manager_scope"]
        if meta.get("status") == "promoted" and scope.get("base") is None and scope.get("organization_id") == org.org_id:
            owners.setdefault(meta["target_id"], set()).add(scope["team_id"])
    return owners


def _catalog(org: OrgPaths, route: TeamRoute) -> tuple[dict, set[str], set[str], set[str]]:
    kdir = org.knowledge_dir
    authoring.require_complete_library(kdir)
    _validate_tree(kdir, skip_proposals=True)
    # Reserve IDs even when an older definition is inactive, hidden, or
    # lives at a noncanonical path. A new file may never shadow one.
    stored_ids: set[str] = set(org.manifest.excluded_ids) | set(org.manifest.active_roles)
    for path in kdir.rglob("*.md"):
        if "proposals" not in path.relative_to(kdir).parts:
            identifier = _parse_frontmatter(path.read_text(encoding="utf-8")).get("id")
            if isinstance(identifier, str):
                stored_ids.add(identifier.casefold())
    docs = {
        doc["id"]: doc for doc in discover_active_docs(kdir)
        if doc["id"] not in org.manifest.excluded_ids and doc["effective_from"] <= date.today().isoformat()
        and doc["frontmatter"].get("active", True) is True
        and doc["frontmatter"].get("preview_only") is not True
        and doc["frontmatter"].get("organization_id", org.org_id) == org.org_id
        and (doc["type"] != "role" or doc["id"] in org.manifest.active_roles)
        and (doc["type"] != "workflow" or "schema_version" not in doc["frontmatter"])
    }
    owners = _manager_owners(org)
    scope = set(route.workflow_ids) | set(route.role_ids) | set(route.policy_ids) | _protected(org)
    scope.update(key for key, teams in owners.items() if route.team_id in teams)

    # An edit to a definition used by another team affects that team as
    # well. Keep it out of this approval channel even if both teams use it.
    team_map = build_team_map(
        kdir, organization_id=org.org_id, active_role_ids=org.manifest.active_roles,
        excluded_ids=org.manifest.excluded_ids,
    )
    teams, _ = installed_teams(org.org_root, org.manifest)
    other = {key for key, memberships in owners.items() if memberships - {route.team_id}}
    for team in teams or []:
        if team.id == route.team_id:
            continue
        other.update(team.workflow_ids)
        other.update(team.role_ids)
        for workflow in team_map["workflows"]:
            if workflow["id"] in team.workflow_ids:
                for step in workflow["steps"]:
                    other.add(step["role"])
                    other.update(step["policies"])
    for role in team_map["roles"]:
        if role["id"] in other:
            other.update(role["policies"])
    return docs, stored_ids, scope, other


def _proposed_docs(org: OrgPaths, route: TeamRoute, docs: dict) -> dict[str, dict]:
    """New roles and policies that this team's manager has staged. A later draft may already use them."""
    from .proposal_order import proposed_ids

    new = proposed_ids(org.knowledge_dir)
    found = {}
    for meta in authoring.list_proposals(org.knowledge_dir, status="staged"):
        scope = meta.get("manager_scope")
        if (isinstance(scope, dict) and scope.get("organization_id") == org.org_id
                and scope.get("team_id") == route.team_id and meta.get("kind") in ("policy", "role")
                and (meta["kind"], meta.get("target_id")) in new and meta["target_id"] not in docs):
            found[meta["target_id"]] = {"type": meta["kind"]}
    return found


def _references(frontmatter: dict, kind: str) -> tuple[set[str], set[str]]:
    policies = set(frontmatter.get("required_ids", []))
    roles: set[str] = set()
    if kind == "workflow":
        steps = frontmatter.get("steps")
        if not steps:
            raise ValueError("A workflow must define at least one role step")
        roles.update(steps)
        roles.update(frontmatter.get("rework_roles") or [])
        if not roles.issubset(steps):
            raise ValueError("Workflow rework roles must be in its steps")
        if isinstance(frontmatter.get("watchdog"), dict):
            roles.add(frontmatter["watchdog"]["role"])
    return roles, policies


def _validate_candidate(
    org: OrgPaths, kind: str, target_id: str, artifact: str, old: dict, docs: dict, scope: set[str],
) -> None:
    if len(artifact.encode("utf-8")) > _LIMIT or redact_text(artifact) != artifact:
        raise ValueError("The draft exceeds the size limit or contains sensitive text")
    # Reject alias expansion and duplicate keys before the ordinary authoring parser.
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", artifact, re.DOTALL)
    if not match:
        raise ValueError("Provide markdown with YAML frontmatter")
    frontmatter, _ = _parse_sections(match[1])
    if kind == "workflow" and ("schema_version" in frontmatter or "schema_version" in old):
        raise ValueError("Use Studio to author managed workflows")
    validated = authoring.validate_frontmatter(frontmatter)
    if (frontmatter["id"] != target_id or frontmatter["type"] != kind
            or frontmatter.get("organization_id", org.org_id) != org.org_id
            or frontmatter.get("active", True) is not True or frontmatter.get("preview_only") is True):
        raise ValueError("The draft must remain active in the selected organization and match the target")
    prior = authoring.validate_frontmatter(old) if old else None
    if (validated.effective_from > date.today()
            or validated.effective_to != (prior.effective_to if prior else None)
            or (prior and validated.effective_from != prior.effective_from)):
        raise ValueError("The draft must stay effective")
    for field in ("supersedes", "schema_version", "on_complete", "completion"):
        if frontmatter.get(field) != old.get(field):
            raise ValueError("The draft cannot replace other definitions, change schema version, or change completion hooks")
    extra = (old.keys() | frontmatter.keys()) - type(validated).model_fields.keys() - {
        "organization_id", "active", "preview_only", "title", "description", "tags", "injection_tags",
    }
    if kind == "policy":
        from .policy_metadata import validate_changes

        validate_changes(old, frontmatter)
        if "injection_tags" in frontmatter:
            from .injector import injection_tags

            tags = frontmatter["injection_tags"]
            if (not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)
                    or set(tags) != set(injection_tags(old))):
                raise ValueError("The draft cannot change policy injection tags")
    if any(frontmatter.get(field) != old.get(field) for field in extra):
        raise ValueError("The draft cannot change authorizations or other runtime extensions")
    previous_forbidden = set(old.get("forbidden", []))
    if not previous_forbidden.issubset(frontmatter.get("forbidden", [])):
        raise ValueError("The draft cannot remove forbidden actions")
    if not (set(old.get("required_ids", [])) & _protected(org)).issubset(frontmatter.get("required_ids", [])):
        raise ValueError("The draft cannot remove mandatory policies")
    roles, policies = _references(frontmatter, kind)
    old_roles, old_policies = _references(old, kind) if old else (set(), set())
    if any(role not in docs or docs[role]["type"] != "role" or role not in scope for role in roles - old_roles):
        raise ValueError("Choose active workflow roles belonging to the selected team")
    if any(policy not in docs or docs[policy]["type"] != "policy" or policy not in scope
           for policy in policies - old_policies):
        raise ValueError("Choose active policies belonging to the selected team")
    if any(role not in docs or docs[role]["type"] != "role" for role in roles):
        raise ValueError("Each workflow dependency must remain active")
    if any(ref not in docs for ref in policies):
        raise ValueError("Each required reference must remain active")
    if kind == "workflow":
        step_roles = set(frontmatter["steps"])
        teams, _ = installed_teams(org.org_root, org.manifest)
        if any(target_id in team.workflow_ids and not team.derive_roles and not step_roles.issubset(team.role_ids)
               for team in teams or []):
            raise ValueError("Workflow steps must use roles on the assigned team's fixed roster")
    if kind == "workflow" and org.manifest.template and org.manifest.template.id == STUDIO_TEMPLATE and target_id == STUDIO_WORKFLOW_ID:
        if (frontmatter["steps"] != STUDIO_STEPS or any(
            frontmatter.get(field) != old.get(field) for field in ("rework_roles", "rework_target", "watchdog")
        )):
            raise ValueError("Game delivery must preserve its seven steps and review routing")


def _target(org: OrgPaths, route: TeamRoute, kind: str, target_id: str, *, edit: bool) -> tuple:
    docs, ids, scope, other = _catalog(org, route)
    doc = docs.get(target_id)
    if (target_id in _RESERVED or target_id in other or
            (doc and (target_id not in scope or doc["type"] != kind)) or
            (not doc and target_id in ids)):
        raise ValueError("Target is unavailable for the selected team")
    if edit and target_id in _protected(org):
        raise ValueError("Mandatory policies are read-only in organization manager chat")
    path = doc["path"] if doc else org.knowledge_dir / authoring.default_target_relpath(kind, target_id)
    if not doc and os.path.lexists(path):
        raise ValueError("Target is unavailable for the selected team")
    if doc and redact_text(doc["text"]) != doc["text"]:
        raise ValueError("Target is unavailable for the selected team")
    return doc, path, docs, scope, other


def manager_request(org: OrgPaths, route: TeamRoute, session_id: str, operation: str, payload: dict) -> dict:
    """Serve only a caller that has already verified a live manager admission."""
    if operation not in _OPERATIONS or not isinstance(payload, dict):
        raise ValueError("Choose a supported organization manager operation")
    required, optional = _OPERATIONS[operation]
    if not required <= payload.keys() <= required | optional:
        raise ValueError("Unexpected organization manager request fields")

    org = _scope_org(org)
    with (_team_data_lock(org.code_root, org.org_root, create=True),
          directory_lock(org.code_root), authoring._authoring_lock(org)):
        org = _scope_org(org)
        _check_route(org, route)
        return _request(org, route, session_id, operation, payload)


def _request(org: OrgPaths, route: TeamRoute, session_id: str, operation: str, payload: dict) -> dict:
    if operation == "list":
        docs, _, scope, other = _catalog(org, route)
        entries = [{"kind": doc["type"], "target_id": key, "editable": key not in _protected(org)}
                   for key, doc in docs.items() if key in scope - other - _RESERVED
                   and doc["type"] in authoring.VALID_KINDS]
        return {"ok": True, "organization_id": org.org_id, "team_id": route.team_id, "documents": entries}
    if operation == "status":
        meta = _proposal_meta(org.knowledge_dir, payload["id"])
        scope = meta["manager_scope"]
        if (scope["organization_id"], scope["team_id"], scope["session_id"], scope["directory"]) != (
            org.org_id, route.team_id, session_id, _path_id(route.directory)
        ):
            raise ValueError("Manager proposal is unavailable")
        return {"ok": True, "proposal": _public_meta(meta)}

    if operation == "prefer":
        return _prefer(org, route, session_id, payload)

    kind, target_id = payload["kind"], validate_slug(payload["target_id"])
    if not isinstance(kind, str) or kind not in authoring.VALID_KINDS:
        raise ValueError("Choose a policy, role, or workflow")
    doc, path, docs, scope, other = _target(org, route, kind, target_id, edit=operation != "get")
    if operation == "get":
        if doc is None:
            raise ValueError("Target is unavailable for the selected team")
        return {"ok": True, "kind": kind, "target_id": target_id, "markdown": doc["text"]}

    artifact = payload["artifact_markdown"]
    summary = payload.get("summary", "")
    if not isinstance(artifact, str) or not isinstance(summary, str) or len(summary) > 300 or redact_text(summary) != summary:
        raise ValueError("Supply markdown and an optional short, non-sensitive summary")
    attachments = _attachments(kind, payload.get("attach_roles"), docs, scope, other)
    artifact = artifact.replace("\r\n", "\n")
    if target_id.startswith(authoring.CHAT_POLICY_PREFIX):
        from .policy_promotion import validate_chat_edit

        if chat_policy_path(org.knowledge_dir, target_id, org) != path:
            raise ValueError("The chat policy target changed")
        validate_chat_edit(path, artifact)
    proposed = _proposed_docs(org, route, docs)
    _validate_candidate(org, kind, target_id, artifact, doc["frontmatter"] if doc else {},
                        docs | proposed, scope | proposed.keys())
    fields = {
        "kind": kind, "target_id": target_id, "artifact_markdown": artifact,
        "knowledge_dir": org.knowledge_dir, "evals_dir": _evals(org),
        "target_relpath": path.relative_to(org.knowledge_dir).as_posix(),
        "attach_roles": attachments, "org": org,
    }
    manager_scope = {
        "organization_id": org.org_id, "team_id": route.team_id, "session_id": session_id,
        "directory": _path_id(route.directory),
    }
    assignment = {}
    if kind == "workflow":
        # The document owner is attribution. Only a new definition for a
        # writable team proposes a membership change for the owner to review.
        if doc is None:
            _, writable = installed_teams(org.org_root, org.manifest)
            manager_scope["assign_workflow"] = route.team_id in writable
        assigned = target_id in route.workflow_ids or manager_scope.get("assign_workflow")
        assignment["workflow_team_ids"] = [route.team_id] if assigned else []
    if operation == "preview":
        preview = authoring.preview_proposal(**fields)
        if preview["security_weakening_detected"]:
            raise ValueError("The draft must preserve security safeguards")
        return {"ok": True, "kind": kind, "target_id": target_id, "diffs": preview["diffs"],
                "warnings": preview["warnings"], **assignment}
    staged = authoring.stage_proposal(**fields, manager_scope=manager_scope,
                                     author=f"organization manager ({session_id})", summary=summary)
    return {"ok": True, "proposal": _public_meta(staged["proposal"]), "diffs": staged["diffs"],
            "warnings": staged["warnings"], **assignment}


def _with_preferences(text: str, rules: list[dict]) -> str:
    """Replace the provider preferences in a role's text and leave every other line as it is."""
    from knowledge.provider_preferences import normalize

    match = re.match(r"^---[ \t]*\n(.*?\n)---[ \t]*(?:\n|$)", text, re.DOTALL)
    tree = yaml.compose(match[1], Loader=yaml.SafeLoader) if match else None
    if not isinstance(tree, yaml.MappingNode) or tree.flow_style:
        raise ValueError("The role's frontmatter can't be changed automatically. Draft the whole role instead")
    header, lines = match[1], match[1].splitlines(keepends=True)
    for key, value in tree.value:
        if key.value == "provider_preferences":
            # The value ends inside its last line, or at the start of the line after it.
            stop = match[1].count("\n", 0, _content_end(value) - 1) + 1
            header = "".join(lines[:key.start_mark.line] + lines[stop:])
    saved = [{key: value for key, value in rule.items() if value not in (None, False)} for rule in rules]
    block = yaml.safe_dump({"provider_preferences": saved}, sort_keys=False, allow_unicode=True) if saved else ""
    changed = text[:match.start(1)] + header + block + text[match.end(1):]
    before, after = _parse_frontmatter(text), _parse_frontmatter(changed)
    if normalize(after.pop("provider_preferences", None)) != rules or (
            before.pop("provider_preferences", None), before)[1] != after:
        raise ValueError("The role's frontmatter can't be changed automatically. Draft the whole role instead")
    return changed


def _prefer(org: OrgPaths, route: TeamRoute, session_id: str, payload: dict) -> dict:
    """Preview or stage one provider decision as a proposal for each role that it affects."""
    from knowledge.provider_preferences import normalize

    roles, decision, stage = payload["roles"], payload.get("summary", ""), payload.get("stage", False)
    if not isinstance(roles, dict) or not 1 <= len(roles) <= 16 or not isinstance(stage, bool) or not isinstance(decision, str):
        raise ValueError("Supply roles with a list of rules for each role ID, and optionally summary and stage")
    requests = []
    for role_id in sorted(roles):
        rules = normalize(roles[role_id] if roles[role_id] is not None else "")
        current = _request(org, route, session_id, "get", {"kind": "role", "target_id": role_id})["markdown"]
        others = [other for other in sorted(roles) if other != role_id]
        also = f" (same decision: {', '.join(others)})" if others else ""
        if len(decision + also) > 300:
            also = f" (same decision for {len(others)} more)"
        summary = decision + (also if len(decision + also) <= 300 else "")
        requests.append({"kind": "role", "target_id": role_id, "summary": summary.strip(),
                         "artifact_markdown": _with_preferences(current.replace("\r\n", "\n"), rules)})
    # Every role is checked before the first one is staged.
    previews = [_request(org, route, session_id, "preview", request) for request in requests]
    if any(not preview["diffs"] for preview in previews):
        raise ValueError("One of these roles already has this preference. Leave it out")
    if not stage:
        return {"ok": True, "staged": False, "roles": previews}
    staged = []
    try:
        for request in requests:
            staged.append(_request(org, route, session_id, "stage", request))
    except (ValueError, OSError):
        for item in staged:
            authoring.discard_proposal(org.knowledge_dir, item["proposal"]["id"], reason="The decision could not be staged as a whole")
        raise
    return {"ok": True, "staged": True, "roles": staged}


def _attachments(kind: str, value: object, docs: dict, scope: set[str], other: set[str]) -> list[str]:
    attachments = authoring._attach_role_ids(value)
    if attachments and kind != "policy":
        raise ValueError("Attachments are only supported for policies")
    if any(role not in scope or role in other or role in _RESERVED or docs.get(role, {}).get("type") != "role"
           for role in attachments):
        raise ValueError("Choose active roles belonging to the selected team")
    return attachments


def _public_meta(meta: dict) -> dict:
    return {key: meta[key] for key in ("id", "kind", "target_id", "summary", "status")} | {
        "organization_id": meta["manager_scope"]["organization_id"],
        "team_id": meta["manager_scope"]["team_id"],
        "owner_review_required": meta["status"] == "staged",
    }


def approve_manager_proposal(org: OrgPaths, payload: dict) -> dict:
    """Apply the exact reviewed proposal from the authenticated local Studio route."""
    from .proposal_order import require_ready
    from .session_management import direct_session_lock

    authoring._require_host_authoring()
    if not isinstance(payload, dict) or payload.keys() != {"id", "revision"}:
        raise ValueError("Approve a reviewed proposal revision")
    proposal_id = validate_slug(payload["id"])
    revision = payload["revision"]
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{64}", revision):
        raise ValueError("Approve a reviewed proposal revision")
    org = _scope_org(org)
    with (direct_session_lock(org.data_dir),
          _team_data_lock(org.code_root, org.org_root, create=True) as teams_path,
          directory_lock(org.code_root), authoring._authoring_lock(org)):
        org = _scope_org(org)
        meta = _proposal_meta(org.knowledge_dir, proposal_id)
        scope = meta["manager_scope"]
        if meta.get("status") != "staged" or scope.get("organization_id") != org.org_id:
            raise ValueError("Manager proposal is no longer staged")
        folders = list_directories(org.code_root, org.org_id)["teams"].get(scope["team_id"], [])
        directory = next((Path(path) for path in folders if _path_id(Path(path)) == scope["directory"]), None)
        route = match_team(org.code_root, directory) if directory else None
        if not route or route.team_id != scope["team_id"]:
            raise ValueError("The project team assignment changed")
        _check_route(org, route)
        kind, target_id = meta["kind"], validate_slug(meta["target_id"])
        draft = org.knowledge_dir / "proposals" / proposal_id
        _stat(draft / "artifact.md")
        if os.path.lexists(draft / "eval.yaml"):
            raise ValueError("Manager proposal has an unexpected eval file")
        artifact = (draft / "artifact.md").read_text(encoding="utf-8")
        doc, path, docs, allowed, other = _target(org, route, kind, target_id, edit=True)
        _attachments(kind, meta.get("attach_roles"), docs, allowed, other)
        if (meta["target_relpath"] != path.relative_to(org.knowledge_dir).as_posix()
                or authoring._manager_base(path) != scope["base"]):
            raise ValueError("The live definition changed. Ask the organization manager for a new proposal.")
        require_ready(org.knowledge_dir, proposal_id, org)
        _validate_candidate(org, kind, target_id, artifact, doc["frontmatter"] if doc else {}, docs, allowed)
        team_assignment = None
        if "assign_workflow" in scope:
            _, writable = installed_teams(org.org_root, org.manifest)
            if (kind != "workflow" or doc is not None
                    or scope["assign_workflow"] is not (route.team_id in writable)):
                raise ValueError("Workflow team assignment changed. Stage a new proposal.")
            if scope["assign_workflow"]:
                _stat(teams_path)

                def assign(path: Path) -> None:
                    _add_team_workflow_locked(path, org.org_root, org.manifest, route.team_id, target_id)

                team_assignment = (teams_path, assign)
        return authoring._promote_proposal(
            org.knowledge_dir, proposal_id, _evals(org), False, "Studio owner", org,
            reviewed_manager_revision=revision, team_assignment=team_assignment,
        )
