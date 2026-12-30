"""Apply one local organization or team setup request from JSON on stdin."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml
from knowledge.org_schema import OrgManifest, OrgTeam, TeamDirectory, load_manifest, validate_slug

from . import orgs
from .authoring import _atomic_write_text
from .operator_store import _stat
from .org_resolver import find_code_root
from .records_location import orgs_root, overlaps_engine, record_root
from .redaction import redact_text
from .team_maps import TEAM_DIRECTORY_LIMIT, build_team_map, export_teams, local_team_directory


REQUEST_LIMIT = 16 * 1024
GUIDED_REQUEST_LIMIT = 128 * 1024


class SetupError(ValueError):
    """A validation message safe to return to the dashboard."""


def _new_project_path(value: str) -> Path:
    path = Path(value)
    if (not path.is_absolute() or value.startswith(("//", "\\\\")) or not path.name
            or any(part.casefold() in ("..", ".git") for part in path.parts[1:])):
        raise SetupError("Enter an absolute path for a new folder on a local drive")
    if os.name == "nt":
        is_reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())
        if (path.name.rstrip(" .") != path.name or is_reserved(path.name)
                or any(char in path.name for char in '<>:"|?*')):
            raise SetupError("Enter a valid new project folder name")
    try:
        parent = orgs._local_target_path(path.parent)
    except FileNotFoundError:
        raise SetupError("Choose an existing local parent folder") from None
    except (ValueError, OSError):
        raise SetupError("Choose an existing local parent folder without links or junctions") from None
    target = parent / path.name
    try:
        target.lstat()
    except FileNotFoundError:
        return target
    raise SetupError("Choose a new project folder that does not already exist")


def _initialize_new_project(target: Path) -> None:
    try:
        git = shutil.which("git")
        if git is None:
            raise SetupError("Install Git before creating a new project folder")
        target = _new_project_path(str(target))
        parent = _stat(target.parent, directory=True)
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        with tempfile.TemporaryDirectory(prefix=".rr-project-", dir=target.parent) as folder:
            stage = Path(folder)
            _stat(stage, directory=True)
            for args in (
                ["init", "--quiet", "--template=", "--initial-branch=main"],
                ["-c", "core.hooksPath=.git/rr-disabled-hooks", "-c", "user.name=RealityRode",
                 "-c", "user.email=realityrode@localhost", "commit", "--quiet", "--allow-empty",
                 "--no-gpg-sign", "-m", "Initialize project"],
            ):
                subprocess.run([git, *args], cwd=stage, env=env, check=True, capture_output=True, timeout=20)
            orgs.validate_git_checkout_root(stage, local_only=True)
            # The managed instructions refer to this operator's local runtime.
            # Only a fresh repository gets this root-only, local exclusion.
            info = stage / ".git" / "info"
            info.mkdir(exist_ok=True)
            _stat(info, directory=True)
            with (info / "exclude").open("xb") as exclude:
                exclude.write(b"/AGENTS.md\n")
            _new_project_path(str(target))
            if not os.path.samestat(parent, _stat(target.parent, directory=True)):
                raise SetupError("The parent folder changed during project creation")
            try:
                target.mkdir(mode=0o700)
            except FileExistsError:
                raise SetupError("Choose a new project folder that does not already exist") from None
            created = _stat(target, directory=True)
            try:
                (stage / ".git").rename(target / ".git")
            except OSError:
                # An empty reservation can be released without removing project data.
                if os.path.samestat(created, _stat(target, directory=True)):
                    target.rmdir()
                raise
    except (OSError, subprocess.SubprocessError):
        raise SetupError("Could not initialize Git in the new project folder") from None


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise SetupError("JSON fields must be unique")
    return value


def _invalid_constant(_: str) -> None:
    raise SetupError("Invalid JSON value")


def _read_request(limit: int = REQUEST_LIMIT) -> dict:
    raw = sys.stdin.buffer.read(limit + 1)
    if len(raw) > limit:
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


def _separate_new_project(root: Path, target_repo: str) -> Path:
    target = _new_project_path(target_repo)
    if overlaps_engine(root.resolve(strict=True), target.parent.resolve(strict=True) / target.name):
        raise SetupError("Choose a new project folder separate from the RealityRode installation")
    return target


def _ids(value: object) -> list[str]:
    if not isinstance(value, list):
        raise SetupError("Workflow and role IDs must be lists")
    ids = [_slug(item) for item in value]
    if len(ids) != len(set(ids)):
        raise SetupError("Selected IDs must be unique")
    return ids


def create_organization(root: Path, selected_org: str, request: dict) -> dict:
    if selected_org != "default":
        raise SetupError("Create organizations from Default")
    allowed = {"id", "name", "template", "target_repo", "onboard_project"}
    if not {"id", "name", "template"} <= request.keys() <= allowed:
        raise SetupError("Invalid organization setup fields")
    onboard = request.get("onboard_project", False)
    if type(onboard) is not bool or (onboard and "target_repo" not in request):
        raise SetupError("Project onboarding requires a local Git checkout")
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
    result = {"ok": True, "id": org_id}
    if onboard:
        # The organization is durable at this point. Never ask the client to
        # submit creation twice if a local setup step needs attention.
        from .project_onboarding import onboard_project

        result["onboarding"] = onboard_project(root, org_id)
    return result


def create_guided_project(root: Path, selected_org: str, request: dict) -> dict:
    from .authoring import _require_host_authoring
    from .project_onboarding import onboard_project
    from .team_directories import check_new_project_route
    from .wizard_plan import WizardPlan

    _require_host_authoring()
    if selected_org != "default":
        raise SetupError("Create guided projects from Default")
    if request.keys() != {"id", "name", "target_repo", "plan"}:
        raise SetupError("Invalid guided project setup fields")
    org_id = _slug(request["id"])
    if org_id == "default":
        raise SetupError("Organization ID already exists")
    name = _name(request["name"])
    value = request["target_repo"]
    if (not isinstance(value, str) or len(value) > 4096
            or not value.isprintable() or redact_text(value) != value):
        raise SetupError("Enter the absolute path of a new local project folder")
    try:
        plan = WizardPlan.model_validate(request["plan"])
    except ValueError:
        raise SetupError("Review the guided project plan and its role and policy references") from None
    target = _separate_new_project(root, value)

    def initialize(path: Path) -> None:
        check_new_project_route(root, path)
        _initialize_new_project(path)

    try:
        orgs.create(root, org_id, name, template=orgs.EMPTY_TEMPLATE, target_repo=str(target), local_only=True,
                    _initialize_target=initialize, _guided_plan=plan)
    except orgs.OrganizationExistsError:
        raise SetupError("Organization ID already exists") from None
    except orgs.OrganizationPublicationError:
        raise SetupError("The Git folder was created before organization setup stopped. Choose a new folder to retry.") from None
    return {"ok": True, "id": org_id, "onboarding": onboard_project(root, org_id)}


def _team_scope(root: Path, org_id: str) -> tuple[Path, OrgManifest | None]:
    if org_id == "default":
        return root, None
    directory = orgs_root(root)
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


@contextmanager
def _team_data_lock(root: Path, org_root: Path, *, create: bool = False) -> Iterator[Path]:
    data = record_root(org_root) / "data"
    path = data / "teams.yaml"
    control = data / ".team-setup"
    orgs._require_untracked(root, path)
    orgs._require_untracked(root, control)
    if create:
        data.mkdir(exist_ok=True)
    try:
        _stat(data, directory=True)
    except FileNotFoundError:
        raise SetupError("Choose a local team with derived roles") from None
    if not create and not os.path.lexists(path):
        raise SetupError("Choose a local team with derived roles")
    orgs._local_storage(control)
    with orgs._CreationLock(control / "lock"):
        yield path


def _write_team_data(path: Path, updated: TeamDirectory) -> None:
    content = yaml.safe_dump(updated.model_dump(mode="json", exclude_defaults=True), sort_keys=False, allow_unicode=True)
    if len(content.encode("utf-8")) > TEAM_DIRECTORY_LIMIT:
        raise SetupError("Local team data exceeds the size limit")
    _stat(path.parent, directory=True)
    if os.path.lexists(path):
        _stat(path)
    _atomic_write_text(path, content)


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

    with _team_data_lock(root, org_root, create=True) as path:
        local = local_team_directory(org_root, require_valid=True) or TeamDirectory()
        registered = manifest.teams if manifest is not None else []
        if any(existing.id == team.id for existing in (*registered, *local.teams)):
            raise SetupError("Team ID already exists")
        _write_team_data(path, TeamDirectory(teams=[*local.teams, team]))
    return {"ok": True, "id": team.id, "team": export_teams([team], current_map)[0]}


def add_team_workflow(root: Path, selected_org: str, request: dict) -> dict:
    if request.keys() != {"team_id", "workflow_id"}:
        raise SetupError("Invalid team workflow fields")
    team_id = _slug(request["team_id"])
    workflow_id = _slug(request["workflow_id"])
    org_id = _slug(selected_org)
    org_root, manifest = _team_scope(root, org_id)
    with _team_data_lock(root, org_root) as path:
        projected = _add_team_workflow_locked(path, org_root, manifest, team_id, workflow_id)
    return {"ok": True, "team": projected}


def _add_team_workflow_locked(
    path: Path, org_root: Path, manifest: OrgManifest | None, team_id: str, workflow_id: str,
) -> dict:
    """Link a live workflow while the caller holds the organization's team data lock."""
    if manifest is not None:
        if manifest.status != "active":
            raise SetupError("Choose an active organization")
        if any(team.id == team_id for team in manifest.teams):
            raise SetupError("Choose a local team with derived roles")
        if workflow_id in manifest.excluded_ids:
            raise SetupError("Choose an existing workflow with active participants")

    local = local_team_directory(org_root, require_valid=True) or TeamDirectory()
    team = next((team for team in local.teams if team.id == team_id), None)
    if team is None or not team.derive_roles:
        raise SetupError("Choose a local team with derived roles")
    knowledge = org_root / "knowledge"
    _stat(knowledge, directory=True)
    current_map = build_team_map(
        knowledge, active_role_ids=manifest.active_roles if manifest is not None else None,
        organization_id=manifest.id if manifest else "default",
    )
    workflow_ids = list(dict.fromkeys([*team.workflow_ids, workflow_id]))
    projected = export_teams([team.model_copy(update={"workflow_ids": workflow_ids})], current_map)[0]
    if workflow_id not in projected["workflow_ids"]:
        raise SetupError("Choose an existing workflow with active participants")
    updated = OrgTeam.model_validate({
        **team.model_dump(), "workflow_ids": workflow_ids, "role_ids": projected["role_ids"],
    })
    if updated != team:
        _write_team_data(path, TeamDirectory(teams=[
            updated if entry.id == team_id else entry for entry in local.teams
        ]))
    return projected


def upgrade_guided_project(root: Path, selected_org: str, request: dict) -> dict:
    from .guided_upgrade import UpgradeError, upgrade

    try:
        return upgrade(root, selected_org, request)
    except UpgradeError as exc:
        raise SetupError(str(exc)) from None
    except (ValueError, KeyError, TypeError, yaml.YAMLError):
        raise SetupError("Check the guided definitions, mandatory policies and upgrade settings.") from None


def main(argv=None) -> int:
    actions = {
        "create-guided-project": create_guided_project,
        "upgrade-guided-project": upgrade_guided_project,
        "create-organization": create_organization,
        "create-team": create_team,
        "add-team-workflow": add_team_workflow,
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True)
    parser.add_argument("command", choices=actions)
    args = parser.parse_args(argv)
    try:
        root = Path.cwd().resolve()
        if find_code_root(root) != root:
            raise SetupError("Run team setup from the checkout root")
        guided = args.command in {"create-guided-project", "upgrade-guided-project"}
        request = _read_request(GUIDED_REQUEST_LIMIT if guided else REQUEST_LIMIT)
        result = actions[args.command](root, _slug(args.org), request)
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
