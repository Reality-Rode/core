"""Apply one local organization or team setup request from JSON on stdin."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

import yaml
from knowledge.org_schema import OrgManifest, OrgTeam, TeamDirectory, load_manifest, validate_slug

from . import orgs
from .authoring import _atomic_write_text
from .operator_store import _stat
from .org_resolver import find_code_root
from .redaction import redact_text
from .team_maps import TEAM_DIRECTORY_LIMIT, build_team_map, export_teams, local_team_directory


REQUEST_LIMIT = 16 * 1024


class SetupError(ValueError):
    """A validation message safe to return to the dashboard."""


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise SetupError("JSON fields must be unique")
    return value


def _invalid_constant(_: str) -> None:
    raise SetupError("Invalid JSON value")


def _read_request() -> dict:
    raw = sys.stdin.buffer.read(REQUEST_LIMIT + 1)
    if len(raw) > REQUEST_LIMIT:
        raise SetupError("Setup request exceeds the size limit")
    try:
        request = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields, parse_constant=_invalid_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise SetupError("Expected one UTF-8 JSON object") from None
    if not isinstance(request, dict):
        raise SetupError("Expected one JSON object")
    return request


def _slug(value: object) -> str:
    if not isinstance(value, str) or len(value) > 128 or redact_text(value) != value:
        raise SetupError("Invalid ID")
    try:
        return validate_slug(value)
    except ValueError:
        raise SetupError("IDs must use lowercase letters, digits and hyphens") from None


def _name(value: object) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > 100
            or not value.isprintable() or redact_text(value) != value):
        raise SetupError("Enter a valid name of at most 100 characters")
    return value.strip()


def _ids(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise SetupError("Select at least one workflow and its roles")
    ids = [_slug(item) for item in value]
    if len(ids) != len(set(ids)):
        raise SetupError("Selected IDs must be unique")
    return ids


def create_organization(root: Path, selected_org: str, request: dict) -> dict:
    if selected_org != "default":
        raise SetupError("Create organizations from Default")
    if not {"id", "name", "template"} <= request.keys() <= {"id", "name", "template", "target_repo"}:
        raise SetupError("Invalid organization setup fields")
    org_id = _slug(request["id"])
    name = _name(request["name"])
    template = request["template"]
    if template not in orgs.ORGANIZATION_TEMPLATES:
        raise SetupError("Choose an available organization template")
    target_repo = request.get("target_repo")
    if "target_repo" in request or template == orgs.GAME_STUDIO_TEMPLATE:
        if (not isinstance(target_repo, str) or not target_repo or len(target_repo) > 4096
                or not target_repo.isprintable() or redact_text(target_repo) != target_repo):
            raise SetupError("Enter the absolute path of a local Git checkout")
        if template == orgs.EMPTY_TEMPLATE:
            raise SetupError("An empty organization does not accept a target repository")
        try:
            target_repo = str(orgs.validate_git_checkout_root(Path(target_repo), local_only=True))
        except (ValueError, OSError):
            raise SetupError("Target repository must be the root of an existing local Git checkout") from None
    if org_id == "default":
        raise SetupError("Organization ID already exists")
    try:
        orgs.create(root, org_id, name, template=template, target_repo=target_repo, local_only=True)
    except orgs.OrganizationExistsError:
        raise SetupError("Organization ID already exists") from None
    return {"ok": True, "id": org_id}


def _team_scope(root: Path, org_id: str) -> tuple[Path, OrgManifest | None]:
    if org_id == "default":
        return root, None
    directory = root / "orgs"
    _stat(directory, directory=True)
    if [path.name for path in directory.iterdir() if path.name.casefold() == org_id] != [org_id]:
        raise SetupError("Unknown or ambiguous organization")
    org_root = directory / org_id
    _stat(org_root, directory=True)
    path = org_root / "org.yaml"
    _stat(path)
    manifest = load_manifest(path)
    if manifest.id != org_id:
        raise SetupError("Organization manifest ID does not match its scope")
    # Team setup only reads this organization's own manifest and knowledge.
    return org_root, manifest


def create_team(root: Path, selected_org: str, request: dict) -> dict:
    if request.keys() != {"id", "name", "role_ids", "workflow_ids"}:
        raise SetupError("Invalid team setup fields")
    team = OrgTeam(
        id=_slug(request["id"]), name=_name(request["name"]),
        role_ids=_ids(request["role_ids"]), workflow_ids=_ids(request["workflow_ids"]),
        derive_roles=True,
    )
    org_id = _slug(selected_org)
    org_root, manifest = _team_scope(root, org_id)
    knowledge = org_root / "knowledge"
    _stat(knowledge, directory=True)
    current_map = build_team_map(
        knowledge, active_role_ids=manifest.active_roles if manifest is not None else None,
        organization_id=org_id,
    )
    workflow_roles = {
        flow["id"]: {step["role"] for step in flow["steps"]} for flow in current_map["workflows"]
    }
    if any(workflow not in workflow_roles for workflow in team.workflow_ids):
        raise SetupError("Choose existing workflows with active participants")
    required_roles = set().union(*(workflow_roles[workflow] for workflow in team.workflow_ids))
    if set(team.role_ids) != required_roles:
        raise SetupError("Team roles must match the participants of its selected workflows")

    data = org_root / "data"
    path = data / "teams.yaml"
    orgs._require_untracked(root, path)
    data.mkdir(exist_ok=True)
    _stat(data, directory=True)
    control = data / ".team-setup"
    orgs._local_storage(control)
    with orgs._CreationLock(control / "lock"):
        local = local_team_directory(org_root, require_valid=True) or TeamDirectory()
        registered = manifest.teams if manifest is not None else []
        if any(existing.id == team.id for existing in (*registered, *local.teams)):
            raise SetupError("Team ID already exists")
        updated = TeamDirectory(teams=[*local.teams, team])
        content = yaml.safe_dump(updated.model_dump(mode="json", exclude_defaults=True), sort_keys=False, allow_unicode=True)
        if len(content.encode("utf-8")) > TEAM_DIRECTORY_LIMIT:
            raise SetupError("Local team data exceeds the size limit")
        _stat(data, directory=True)
        if os.path.lexists(path):
            _stat(path)
        _atomic_write_text(path, content)
    return {"ok": True, "id": team.id, "team": export_teams([team], current_map)[0]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True)
    parser.add_argument("command", choices=("create-organization", "create-team"))
    args = parser.parse_args(argv)
    try:
        root = Path.cwd().resolve()
        if find_code_root(root) != root:
            raise SetupError("Run team setup from the checkout root")
        request = _read_request()
        action = create_organization if args.command == "create-organization" else create_team
        result = action(root, _slug(args.org), request)
    except SetupError as exc:
        result = {"ok": False, "error": str(exc)}
    except orgs.TrackedSetupPathError:
        result = {"ok": False, "error": "Setup data must use an untracked path."}
    except (ValueError, OSError, RecursionError, yaml.YAMLError):
        result = {"ok": False, "error": "Setup could not be completed. Check the local organization files."}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
