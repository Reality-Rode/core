"""Per-operator team routing. Never read preferences from a project being opened."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path

import yaml

from . import operator_store as store, orgs, studio_worktrees, workflow_access
from .org_resolver import find_code_root
from .team_maps import build_team_map, export_teams, local_team_directory
from .team_setup import SetupError, _read_request, _slug, _team_scope


@dataclass(frozen=True)
class TeamRoute:
    org_id: str
    team_id: str
    workflow_ids: tuple[str, ...]
    role_ids: tuple[str, ...]
    policy_ids: tuple[str, ...]
    directory: Path
    # Adding a managed workflow does not change an existing session binding.
    # Controller launches recheck their own membership under the registry lock.
    managed_workflow_ids: tuple[str, ...] = field(default=(), compare=False)
    repository: Path | None = None
    checkout: Path | None = None


def _scope(root: Path) -> list[str]:
    return ["team-directories", os.path.normcase(str(root.resolve()))]


def _registry_path(root: Path) -> Path:
    profile = workflow_access._profile_directory()
    digest = hashlib.sha256(os.fsencode(_scope(root)[1])).hexdigest()
    return profile / "team-directories" / (digest + ".json")


def _prepare(path: Path, *, create: bool = False) -> bool:
    profile = path.parent.parent
    home = profile.parent
    if not home.is_absolute() or str(home).startswith(("//", "\\\\")):
        raise ValueError("Expected a local profile")
    if os.name == "nt":
        from ctypes import windll
        if windll.kernel32.GetDriveTypeW(home.anchor) not in (2, 3, 6):
            raise ValueError("Expected a local profile")
    store._plain_directory(home)
    if create:
        if any(store._checkout_or_org(entry) for entry in (*home.parents, home)):
            raise ValueError("Expected a profile outside a checkout")
        profile.mkdir(mode=0o700, exist_ok=True)
    try:
        store._stat(profile, directory=True)
        if create:
            if store._checkout_or_org(profile):
                raise ValueError("Expected a profile outside a checkout")
            store._private_directory(path.parent)
        store._stat(path.parent, directory=True, private=True)
    except FileNotFoundError:
        if create:
            raise
        return False
    return True


def _path(value: object) -> Path:
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value) <= 4096:
        raise SetupError("Enter an absolute local folder path")
    path = Path(value)
    if not path.is_absolute() or path == Path(path.anchor) or ".." in path.parts or value.startswith(("//", "\\\\")):
        raise SetupError("Choose a local folder below the drive root without parent traversal")
    return path


def _local(value: str) -> Path:
    try:
        return orgs._local_target_path(_path(value)).resolve(strict=True)
    except (OSError, ValueError, RuntimeError):
        raise SetupError("Choose an existing local directory without links or junctions") from None


def _binding(value: object) -> tuple[list[str], str | None]:
    """Legacy entries are lists. An explicit checkout travels with the same versioned entry."""
    if isinstance(value, list):
        return value, None
    if (not isinstance(value, dict) or value.keys() != {"directories", "repository"}
            or not isinstance(value["directories"], list)):
        raise SetupError("Invalid team directory settings")
    _path(value["repository"])
    return value["directories"], value["repository"]


def _routes(entries: dict) -> dict[Path, tuple[str, str]]:
    routes = {}
    for org_id, teams in entries.items():
        _slug(org_id)
        if not isinstance(teams, dict):
            raise SetupError("Invalid team directory settings")
        for team_id, entry in teams.items():
            _slug(team_id)
            directories, _ = _binding(entry)
            if not 1 <= len(directories) <= 64:
                raise SetupError("Expected up to 64 directory paths per team")
            for value in directories:
                path = _path(value)
                if path in routes:
                    raise SetupError("A directory can only be assigned once")
                routes[path] = (org_id, team_id)
    return routes


def _settings(entries: dict, org_id: str) -> dict:
    _routes(entries)
    teams = entries.get(org_id, {})
    version = hashlib.sha256(json.dumps(teams, sort_keys=True).encode()).hexdigest()
    bindings = {key: _binding(value) for key, value in teams.items()}
    repositories = {key: repo for key, (_, repo) in bindings.items() if repo}
    return {"ok": True, "teams": {key: paths for key, (paths, _) in bindings.items()}, "version": version,
            **({"repositories": repositories} if repositories else {})}


def list_directories(root: Path, org_id: str) -> dict:
    _team_scope(root, _slug(org_id))
    path = _registry_path(root)
    return _settings(store._load(path, _scope(root)) if _prepare(path) else {}, org_id)


def _validate_checkout(root: Path, owner: str, checkout: Path) -> None:
    try:
        orgs.validate_git_checkout_root(checkout, local_only=True)
        common = studio_worktrees._repository(checkout)
        if common is None or not studio_worktrees._registered(checkout, common):
            raise ValueError("Unregistered worktree")
    except (OSError, ValueError, RuntimeError):
        raise SetupError("Choose an existing local Git checkout root or registered worktree for the team") from None
    if project_owner(root, checkout) not in (None, owner):
        raise SetupError("This checkout belongs to another organization")


def _checkout(root: Path, owner: str, repository: Path, folder: Path) -> Path:
    """Allow a workspace containing the repository, its own folders and verified sibling worktrees."""
    checkout = studio_worktrees.checkout_root(folder)
    if checkout is None and repository.is_relative_to(folder):
        checkout = repository
    if checkout is None:
        raise SetupError("Choose a folder in the team repository or a workspace containing it")
    if checkout == repository:
        return repository
    _validate_checkout(root, owner, checkout)
    if studio_worktrees.find(repository, folder) != checkout:
        raise SetupError("This directory belongs to a different Git repository")
    return checkout


def _team(root: Path, org_id: str, team_id: str, folders: list[Path],
          repository: str | None = None, *, here: Path | None = None) -> TeamRoute:
    org_root, manifest = _team_scope(root, org_id)
    if manifest and manifest.status != "active":
        raise SetupError("Select an active organization")
    if manifest and manifest.template and manifest.template.id == orgs.GAME_STUDIO_TEMPLATE:
        if repository is not None:
            raise SetupError("Game studio teams use the studio's target repository")
        if not manifest.target_repo:
            raise SetupError("Game studio requires a target repository")
        target = _local(str(root / manifest.target_repo.path))
        if any(not folder.is_relative_to(target) for folder in folders):
            raise SetupError("Choose directories inside the studio's target repository")
    project = checkout = None
    if repository is not None:
        project = _local(repository)
        _validate_checkout(root, org_id, project)
        for folder in folders:
            checkout = _checkout(root, org_id, project, folder)
        if here is not None and here != folders[0]:
            # Non-Git workspace subfolders use the configured root. Never inherit across Git boundaries.
            if studio_worktrees.checkout_root(here) is not None or checkout != project:
                checkout = _checkout(root, org_id, project, here)
    local = local_team_directory(org_root, require_valid=True)
    teams = [*(manifest.teams if manifest else []), *(local.teams if local else [])]
    matching = [team for team in teams if team.id == team_id]
    if len(matching) != 1:
        raise SetupError("Select an installed team with a unique ID")
    current = build_team_map(org_root / "knowledge", organization_id=org_id,
                             active_role_ids=manifest.active_roles if manifest else None)
    projected = export_teams(matching, current)
    if (not projected or not projected[0]["workflow_ids"] or not projected[0]["role_ids"]
            or projected[0]["workflow_ids"] != matching[0].workflow_ids):
        raise SetupError("The team needs valid workflows and active participants")
    # Keep controller-only workflows out of session defaults and policy packs.
    managed = {flow["id"] for flow in current["workflows"] if flow["communication"] is not None}
    workflows = tuple(item for item in projected[0]["workflow_ids"] if item not in managed)
    managed_workflows = tuple(item for item in projected[0]["workflow_ids"] if item in managed)
    if not workflows:
        raise SetupError("Managed workflows require the workflow controller. Choose a team with a session workflow.")
    roles = tuple(projected[0]["role_ids"])
    policies = {policy for role in current["roles"] if role["id"] in roles for policy in role["policies"]}
    policies.update(policy for flow in current["workflows"] if flow["id"] in workflows
                    for step in flow["steps"] for policy in step["policies"])
    return TeamRoute(org_id, team_id, workflows, roles, tuple(sorted(policies)), folders[0], managed_workflows,
                     project, checkout)


def save_directories(root: Path, org_id: str, request: dict) -> dict:
    if request.keys() - {"repository"} != {"team_id", "directories", "version"}:
        raise SetupError("Invalid team directory fields")
    if not isinstance(request.get("repository", ""), str):
        raise SetupError("Enter a Git checkout path or leave it blank")
    team_id = _slug(request["team_id"])
    _team_scope(root, _slug(org_id))
    values = request["directories"]
    if not isinstance(values, list) or len(values) > 64:
        raise SetupError("Expected up to 64 directory paths per team")
    folders = [_local(value) for value in values]
    path = _registry_path(root)
    _prepare(path, create=True)
    with store._lock(path.with_suffix(".lock")):
        entries = store._load(path, _scope(root))
        if _settings(entries, org_id)["version"] != request["version"]:
            raise SetupError("Directory assignments changed. Reload before saving.")
        if folders:
            teams = entries.setdefault(org_id, {})
            repository = request.get("repository", _binding(teams.get(team_id, []))[1])
            route = _team(root, org_id, team_id, folders, repository or None)
            paths = [str(folder) for folder in folders]
            teams[team_id] = ({"directories": paths, "repository": str(route.repository)}
                              if route.repository else paths)
        else:
            entries.get(org_id, {}).pop(team_id, None)
            if not entries.get(org_id):
                entries.pop(org_id, None)
        result = _settings(entries, org_id)
        store._save(path, path.with_suffix(".tmp"), _scope(root), entries)
    return result


@contextmanager
def directory_lock(root: Path):
    """Keep a route stable through an operation that depends on its owner."""
    path = _registry_path(root)
    _prepare(path, create=True)
    with store._lock(path.with_suffix(".lock")):
        yield path


def check_new_project_route(root: Path, directory: Path) -> None:
    """Reject inherited or stale assignments before initializing a new checkout."""
    path = _registry_path(root)
    if not _prepare(path):
        return
    routes = _routes(store._load(path, _scope(root)))
    if any(directory.is_relative_to(folder) or folder.is_relative_to(directory) for folder in routes):
        raise SetupError("Choose a new project folder outside existing team directory assignments")


def ensure_project_team(root: Path, org_id: str, directory: Path) -> TeamRoute:
    """Bind the project's initial team without taking over an existing assignment."""
    org_root, manifest = _team_scope(root, _slug(org_id))
    if not manifest or not manifest.target_repo:
        raise SetupError("Choose a project team in Team directories")
    folder = _local(str(directory))
    if manifest.template and manifest.template.id in orgs.STARTER_TEMPLATES:
        team_id, _ = orgs._STARTER_TEAMS[manifest.template.id]
    elif manifest.template is None and manifest.default_workflow:
        local = local_team_directory(org_root, require_valid=True)
        if not local or not any(
            team.id == org_id and team.derive_roles and manifest.default_workflow in team.workflow_ids
            for team in local.teams
        ):
            raise SetupError("Choose a project team in Team directories")
        if folder != _local(str(root / manifest.target_repo.path)):
            raise SetupError("Choose the project's own checkout")
        team_id = org_id
    else:
        raise SetupError("Choose a project team in Team directories")
    with directory_lock(root) as path:
        entries = store._load(path, _scope(root))
        routes = _routes(entries)
        if folder in routes:
            owner, team_id = routes[folder]
            if owner != org_id:
                raise SetupError("This checkout is already assigned")
            return _team(root, org_id, team_id, [folder], _binding(entries[org_id][team_id])[1])
        if any(parent in routes for parent in folder.parents):
            raise SetupError("This checkout inherits another directory assignment")
        paths, repository = _binding(entries.setdefault(org_id, {}).setdefault(team_id, []))
        route = _team(root, org_id, team_id, [folder], repository)
        paths.append(str(folder))
        _routes(entries)
        store._save(path, path.with_suffix(".tmp"), _scope(root), entries)
        return route


def match_team(root: Path, directory: Path) -> TeamRoute | None:
    try:
        path = _registry_path(root)
        if not _prepare(path):
            return None
        entries = store._load(path, _scope(root))
        routes = _routes(entries)
        if not routes:
            return None
        # Do not let an alias or a replaced assigned folder silently redirect a chat.
        lexical = directory.absolute()
        # A deleted folder has no team unless it was in an assigned one, which is refused below.
        here = directory.resolve(strict=os.path.lexists(directory))
        assigned = next((entry for entry in (lexical, *lexical.parents) if entry in routes), None)
        canonical = next((entry for entry in (here, *here.parents) if entry in routes), None)
        if assigned != canonical:
            raise SetupError("Conflicting directory assignments")
        if assigned is None:
            return None
        if _local(str(lexical)) != here:
            raise SetupError("Directory alias is not supported")
        org_id, team_id = routes[assigned]
        return _team(root, org_id, team_id, [assigned], _binding(entries[org_id][team_id])[1], here=here)
    except (OSError, ValueError, RuntimeError, yaml.YAMLError):
        raise ValueError("Cannot safely resolve local team assignments. Check dashboard settings.") from None


def project_owner(root: Path, folder: Path) -> str | None:
    """Name the organization whose project folder this is."""
    from .org_context import resolve_org

    for item in orgs.list_orgs(root):
        if item["valid"] and item["id"] != "default":
            org = resolve_org(root, item["id"])
            if org.manifest.target_repo and org.target_repo_root == folder:
                return org.org_id
    return None


def match_worktree_team(root: Path, directory: Path, org_id: str | None = None) -> TeamRoute | None:
    """Match a worktree of a Studio project as if it were the same folder in the project itself.

    The requested organization only decides between several that use the repository. The caller refuses a conflict.
    """
    try:
        path = _registry_path(root)
        if not directory.exists() or studio_worktrees.checkout_root(directory) is None or not _prepare(path):
            return None
        routes = _routes(store._load(path, _scope(root)))
        here, found = directory.resolve(strict=True), []
        for owner in sorted({owner for owner, _ in routes.values()}):
            try:
                _, manifest = _team_scope(root, owner)
                if (not manifest or not manifest.template or manifest.template.id != orgs.GAME_STUDIO_TEMPLATE
                        or not manifest.target_repo):
                    continue
                target = _local(str(root / manifest.target_repo.path))
            except (OSError, ValueError, RuntimeError, yaml.YAMLError):
                if org_id == owner:
                    raise
                continue  # Another organization's damaged settings say nothing about this folder.
            if (copy := studio_worktrees.find(target, here)) is None:
                continue
            inside = target / here.relative_to(copy)
            assigned = next((entry for entry in (inside, *inside.parents) if entry in routes), None)
            if assigned is not None and routes[assigned][0] == owner:
                found.append((owner, routes[assigned][1], assigned))
        # A worktree can be another organization's own project folder. It is then not a copy of this project.
        if not found or project_owner(root, studio_worktrees.checkout_root(here)):
            return None
        if org_id not in (None, "default", *(item[0] for item in found)):
            # The requested organization may share the repository without having assigned folders.
            _, manifest = _team_scope(root, org_id)
            if manifest and manifest.target_repo and studio_worktrees.find(root / manifest.target_repo.path, here):
                return None
        if len(found) > 1:
            found = [item for item in found if item[0] == org_id]
            if not found:
                raise SetupError("Several organizations use this repository")
        owner, team_id, assigned = found[0]
        return _team(root, owner, team_id, [assigned])
    except (OSError, ValueError, RuntimeError, yaml.YAMLError):
        raise ValueError("Cannot safely resolve local team assignments. Check dashboard settings.") from None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True)
    parser.add_argument("command", choices=("team-directories", "save-team-directories"))
    args = parser.parse_args(argv)
    try:
        root = Path.cwd().resolve()
        if find_code_root(root) != root:
            raise SetupError("Run team setup from the checkout root")
        request = _read_request()
        if args.command == "team-directories":
            if request:
                raise SetupError("Unexpected directory query fields")
            result = list_directories(root, args.org)
        else:
            result = save_directories(root, args.org, request)
    except SetupError as exc:
        result = {"ok": False, "error": str(exc)}
    except (OSError, ValueError, RuntimeError, yaml.YAMLError):
        result = {"ok": False, "error": "Check private folder permissions and local team configuration."}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
