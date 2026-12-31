"""Team-scoped Guides operations for the local Studio owner."""
from __future__ import annotations

import hashlib
import re

from knowledge.guides import split_markdown

from .guide_library import GuideLibrary
from .injector import _parse_frontmatter
from .org_resolver import OrgPaths
from .records_location import record_root
from .team_maps import build_team_map, export_teams, installed_teams
from .session_hook import _workflow_path


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_FIELDS = {
    "list": set(),
    "get": {"guide_id"},
    "split": {"markdown", "existing_sections"},
    "discover": {"url"},
    "import": {"guide_id", "sources", "urls"},
    "preview": {"document", "step_id"},
    "save": {"document", "expected_version"},
    "publish": {"guide_id", "expected_version"},
    "withdraw": {"guide_id", "expected_version"},
}


def _id(value: object) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _targets(org: OrgPaths, team_id: str) -> list[dict]:
    from .authoring import require_complete_library

    require_complete_library(org.knowledge_dir)
    manifest = org.manifest
    if manifest and manifest.status != "active":
        raise ValueError("Select an active organization.")
    teams, _ = installed_teams(org.org_root, manifest)
    matches = [team for team in teams or [] if team.id == team_id]
    if len(matches) != 1:
        raise ValueError("Select an installed team.")
    team_map = build_team_map(
        org.knowledge_dir, organization_id=org.org_id,
        active_role_ids=manifest.active_roles if manifest else None,
        excluded_ids=manifest.excluded_ids if manifest else (),
    )
    team, = export_teams(matches, team_map)
    role_ids = set(team["role_ids"])
    workflow_ids = set(team["workflow_ids"])
    scoped_roles = [role for role in team_map["roles"] if role["id"] in role_ids]
    scoped_flows = [flow for flow in team_map["workflows"] if flow["id"] in workflow_ids]
    policy_ids = {policy for role in scoped_roles for policy in role["policies"]}
    policy_ids.update(policy for flow in scoped_flows for step in flow["steps"] for policy in step["policies"])
    if manifest:
        policy_ids.update(pin.id for pin in manifest.shared_policies if pin.mode == "mandatory")

    targets = [
        {"label": f'Role · {role.get("name", role["id"])}', "link": {"role_id": role["id"]}}
        for role in scoped_roles
    ]
    targets.extend(
        {"label": f'Policy · {policy.get("name", policy["id"])}', "link": {"policy_id": policy["id"]}}
        for policy in team_map["policies"] if policy["id"] in policy_ids
    )
    for flow in scoped_flows:
        workflow_id = flow["id"]
        legacy = flow["communication"] is None
        if legacy:
            try:
                raw = _workflow_path(org.knowledge_dir, workflow_id).read_bytes()
                definition = _parse_frontmatter(raw.decode("utf-8"))
                if (not isinstance(definition, dict) or definition.get("id") != workflow_id
                        or definition.get("steps") != [step["role"] for step in flow["steps"]]):
                    continue
                revision = hashlib.sha256(raw).hexdigest()
            except (OSError, ValueError):
                continue
        for position, step in enumerate(flow["steps"]):
            selector = (
                {"workflow_revision": revision, "position": position, "role_id": step["role"]}
                if legacy else {"step_id": step["id"]}
            )
            name = flow.get("name", workflow_id)
            targets.append({
                "label": f'Workflow · {name} · {position + 1}. {step["id"]}',
                "link": {"workflow_id": workflow_id, **selector},
            })
    return targets


def _stale_links(document: dict, targets: list[dict]) -> list[int]:
    links = document.get("links", [])
    if not isinstance(links, list):
        raise ValueError("Guide links must be a list.")
    return [
        index for index, link in enumerate(links)
        if not any(link == target["link"] for target in targets)
    ]


def _operate(org: OrgPaths, action: str, team_id: str, request: dict) -> dict:
    targets = _targets(org, team_id)
    library = GuideLibrary(org.data_dir, team_id)
    if action == "list":
        return {"guides": library.catalog(), "targets": targets}
    if action == "get":
        guide = library.get(request["guide_id"])
        return {"guide": guide, "targets": targets}
    if action == "discover":
        from knowledge.guide_import import discover_links
        from .guide_fetch import fetch_pages

        page, = fetch_pages([request["url"]])
        links = discover_links(page["text"], page["url"]) if page["kind"] == "html" else []
        return {"links": links, "url": page["url"]}
    if action == "import":
        from .guide_images import draft_from_sources
        from .guide_fetch import import_sources

        sources = import_sources(request["sources"], request["urls"])
        doc = draft_from_sources(sources, guide_id=request["guide_id"], team_id=team_id)
        # Validate exactly as the editor does, without saving or publishing.
        preview = library.preview(doc)
        if preview["errors"]:
            raise ValueError(preview["errors"][0])
        return {"document": preview["document"]}
    if action == "split":
        previous = request["existing_sections"]
        if not isinstance(previous, list) or any(
            not isinstance(section, dict) or not _id(section.get("section_id"))
            or not isinstance(section.get("title"), str) or not isinstance(section.get("body"), str)
            for section in previous
        ):
            raise ValueError("Invalid existing reference sections.")
        return {"sections": split_markdown(request["markdown"], previous)}
    if action in {"save", "preview"}:
        document = request["document"]
        if not isinstance(document, dict) or document.get("team_id") != team_id:
            raise ValueError("Guide team must match the selected team.")
        if action == "save":
            return {"guide": library.save(document, request["expected_version"])}
        result = library.preview(document, step_id=request["step_id"])
        preview = {field: result[field] for field in ("summary", "step", "errors")}
        return {"preview": preview, "stale_links": _stale_links(document, targets), "targets": targets}
    guide_id = request["guide_id"]
    version = request["expected_version"]
    if action == "publish":
        current = library.get(guide_id)
        if current["version"] != version:
            raise ValueError("Guide changed. Reload before publishing.")
        if _stale_links(current["draft"], targets):
            raise ValueError("Resolve stale team links before publishing.")
        return {"guide": library.publish(guide_id, version)}
    return {"guide": library.withdraw(guide_id, version)}


def studio_guides(org: OrgPaths, request: dict) -> dict:
    """Use only the selected, installed team inside the resolved organization."""
    from .authoring import _authoring_data_lock, _require_host_authoring
    from .org_context import resolve_org

    _require_host_authoring()
    if org.data_dir != record_root(org.org_root) / "data" or org.knowledge_dir != org.org_root / "knowledge":
        raise ValueError("Guide storage requires local organization directories.")
    action = request.get("action")
    team_id = request.get("team_id")
    if not isinstance(action, str) or action not in _FIELDS or not _id(team_id):
        raise ValueError("Select a team and a valid Guide action.")
    if request.keys() != {"action", "team_id"} | _FIELDS[action]:
        raise ValueError("Invalid Guide request fields.")
    if "guide_id" in request and not _id(request["guide_id"]):
        raise ValueError("Invalid Guide ID.")
    if request.get("step_id") is not None and not _id(request["step_id"]):
        raise ValueError("Invalid Guide step ID.")
    if "expected_version" in request:
        version = request["expected_version"]
        if type(version) is not int or version < 0:
            raise ValueError("Invalid Guide version.")
    if action in {"save", "publish", "withdraw"}:
        with _authoring_data_lock(record_root(org.org_root) / "data"):
            live = resolve_org(org.code_root, org.org_id)
            if (live.data_dir != org.data_dir or live.knowledge_dir != org.knowledge_dir
                    or live.org_root != org.org_root):
                raise ValueError("The organization changed. Reload Studio.")
            return _operate(live, action, team_id, request)
    return _operate(org, action, team_id, request)
