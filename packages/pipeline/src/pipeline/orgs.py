"""Create and inspect standalone RealityRode organizations."""
from __future__ import annotations

import argparse
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import secrets
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING

import yaml
from knowledge.org_schema import OrgManifest, OrgTeam, TeamDirectory, validate_slug
from .operator_store import _stat
from .org_resolver import find_code_root
from .org_context import resolve_org
from .records_location import orgs_root, superseded

if TYPE_CHECKING:
    from .wizard_plan import WizardPlan


DEFAULT_TEMPLATE = "base-software-dev"
GAME_STUDIO_TEMPLATE = "game-dev-studio"
EMPTY_TEMPLATE = "empty"
STARTER_TEMPLATES = (DEFAULT_TEMPLATE, GAME_STUDIO_TEMPLATE)
ORGANIZATION_TEMPLATES = (*STARTER_TEMPLATES, EMPTY_TEMPLATE)
_STARTER_TEAMS = {
    DEFAULT_TEMPLATE: ("engineering", "Engineering"),
    GAME_STUDIO_TEMPLATE: ("game-dev-studio", "Game Dev Studio"),
}


class OrganizationExistsError(ValueError):
    """An organization already occupies this ID."""


class OrganizationPublicationError(ValueError):
    """The project was initialized before organization publication failed."""


class TrackedSetupPathError(ValueError):
    """A local setup operation would write into the tracked checkout."""


def validate_template_tree(template: Path) -> None:
    """Reject links and junctions before reading or copying template contents."""
    def linked(path: Path) -> bool:
        return path.is_symlink() or getattr(os.path, "isjunction", lambda _: False)(path)

    if linked(template.parent) or linked(template):
        raise ValueError("Template must not contain symbolic links or junctions")
    for directory, dirs, files in os.walk(template, followlinks=False):
        for name in dirs + files:
            if linked(Path(directory) / name):
                raise ValueError("Template must not contain symbolic links or junctions")


def list_orgs(root: Path) -> list[dict]:
    orgs = [{"id": "default", "name": "Default", "path": str(root), "valid": True}]
    directory = orgs_root(root)
    if not directory.is_dir():
        return orgs
    for child in sorted(directory.iterdir(), key=lambda p: p.name.casefold()):
        if not child.is_dir() or child.name.startswith('.'):
            continue
        try:
            org = resolve_org(root, child.name)
            orgs.append({"id": org.org_id, "name": org.manifest.name, "path": str(org.org_root), "valid": True})
        except (ValueError, OSError, RecursionError, yaml.YAMLError) as exc:
            orgs.append({"id": child.name, "path": str(child), "valid": False, "error": str(exc)})
    return orgs


def describe(root: Path, org_id: str) -> dict:
    org = resolve_org(root, org_id)
    return {"id": org.org_id, "code_root": str(org.code_root), "org_root": str(org.org_root),
            "target_repo_root": str(org.target_repo_root), "knowledge_dir": str(org.knowledge_dir),
            "evals_dir": str(org.evals_dir), "data_dir": str(org.data_dir),
            "traces_dir": str(org.traces_dir), "research_dir": str(org.research_dir),
            "manifest": org.manifest.model_dump(mode="json") if org.manifest else None}


# record_backup._waiting sets `once` to try a lock without blocking and keep its own time limit.
_TRY = threading.local()


class _CreationLock:
    """Serialize updates to local settings across processes."""

    def __init__(self, path: Path):
        self.path = path
        self.handle = None

    def __enter__(self):
        if os.path.lexists(self.path):
            _stat(self.path)
        self.handle = os.open(
            self.path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0), 0o600,
        )
        try:
            if not os.path.samestat(os.fstat(self.handle), _stat(self.path)):
                raise ValueError("Creation lock changed while opening")
            once = getattr(_TRY, "once", False)
            if os.name == "nt":
                import msvcrt

                # LK_LOCK also gives up after ten seconds, but it only looks once a second.
                deadline = time.monotonic() + (0 if once else 10)
                while True:
                    try:
                        msvcrt.locking(self.handle, msvcrt.LK_NBLCK, 1)
                        break
                    except PermissionError:  # Another process holds it.
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.02)
            else:
                import fcntl

                fcntl.flock(self.handle, fcntl.LOCK_EX | (fcntl.LOCK_NB if once else 0))
            if not os.path.samestat(os.fstat(self.handle), _stat(self.path)):
                raise ValueError("Creation lock changed while waiting")
            if superseded(self.path):
                raise ValueError("The records moved while this was waiting. Try again")
        except BaseException:
            os.close(self.handle)
            raise

    def __exit__(self, exc_type, exc, tb):
        os.close(self.handle)


@contextmanager
def _creation_stage(parent: Path, prefix: str = ".create-"):
    # On Windows mode 0700 installs a new ACL that can exclude restricted tokens.
    # Inherit the parent's ACL instead. Keep the private mode on POSIX.
    stage = parent / (prefix + secrets.token_hex(16))
    stage.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    try:
        yield stage
    finally:
        if os.path.lexists(stage):
            shutil.rmtree(stage)


def _local_storage(directory: Path) -> None:
    """Initialize a local control directory without writing Git metadata."""
    if not os.path.lexists(directory):
        with _creation_stage(directory.parent) as staging_path:
            (staging_path / ".gitignore").write_text("/*\n", encoding="utf8")
            try:
                staging_path.rename(directory)
            except OSError:
                if not os.path.lexists(directory):
                    raise
    _stat(directory, directory=True)
    ignore = directory / ".gitignore"
    _stat(ignore)
    with ignore.open(encoding="utf8") as stream:
        if stream.read(4) != "/*\n":
            raise ValueError("Local storage is missing its Git ignore rule")


def _require_untracked(root: Path, path: Path) -> None:
    # Unpacked installations have no index. In a Git checkout, reject a tracked
    # path even if a sparse checkout or local deletion has left it absent.
    if not os.path.lexists(root / ".git") or not path.is_relative_to(root):
        return
    result = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-C", str(root), "ls-files", "-z", "--",
         f":(icase,literal){path.relative_to(root).as_posix()}"],
        capture_output=True,
    )
    if result.returncode != 0:
        raise ValueError("Could not verify local Git state")
    if result.stdout:
        raise TrackedSetupPathError("Setup data must use an untracked path")


def _git_directory_pointer(path: Path, prefix: str = "") -> Path | None:
    if not path.is_file():
        return None
    with path.open(encoding="utf8", errors="replace") as stream:
        value = stream.read(4097).strip()
    if len(value) > 4096 or not value.startswith(prefix):
        return None
    location = value.removeprefix(prefix).strip()
    if not location or any(char in location for char in "\r\n\x00"):
        return None
    return path.parent / location


def _local_target_path(path: Path) -> Path:
    if not path.is_absolute() or str(path).startswith(("//", "\\\\")):
        raise ValueError("Expected an absolute path on a local drive")
    if os.name == "nt":
        from ctypes import windll

        is_reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())
        if any(":" in part or part.rstrip(" .") != part or is_reserved(part)
               for part in path.parts[1:] if part != ".."):
            raise ValueError("Expected a regular local path")
        if windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise ValueError("Expected an absolute path on a local drive")
    normalized = Path(os.path.normpath(path))
    for entry in (*reversed(normalized.parents), normalized):
        _stat(entry, directory=True)
    return normalized


def validate_git_checkout_root(path: Path, *, local_only: bool = False) -> Path:
    """Return a resolved Git checkout root without executing Git there."""
    target = _local_target_path(path) if local_only else path.resolve()
    marker = target / ".git"
    # Worktrees and separate Git directories use a pointer file. Inspect their
    # metadata directly so creation never invokes Git in the target project.
    if local_only:
        try:
            _stat(marker, directory=True)
        except ValueError:
            _stat(marker)
            git_dir = _git_directory_pointer(marker, "gitdir: ")
        else:
            git_dir = marker
    else:
        git_dir = marker if marker.is_dir() else _git_directory_pointer(marker, "gitdir: ")
    if git_dir is not None:
        common_marker = git_dir / "commondir"
        if local_only:
            git_dir = _local_target_path(git_dir)
            common_marker = git_dir / "commondir"
            if os.path.lexists(common_marker):
                _stat(common_marker)
                common_dir = _git_directory_pointer(common_marker)
                if common_dir is None:
                    raise ValueError("Invalid Git worktree metadata")
                common_dir = _local_target_path(common_dir)
            else:
                common_dir = git_dir
            _stat(git_dir / "HEAD")
            _stat(common_dir / "objects", directory=True)
            _stat(common_dir / "refs", directory=True)
            return target
        common_dir = _git_directory_pointer(common_marker) or git_dir
        if (git_dir / "HEAD").is_file() and (common_dir / "objects").is_dir() and (common_dir / "refs").is_dir():
            return target
    raise ValueError("Target repository must be the root of an existing Git checkout")


def create(root: Path, org_id: str, name: str, *, target_repo: str | None = None,
           owner: str = "local", description: str = "", template: str = DEFAULT_TEMPLATE,
           local_only: bool = False, _initialize_target: Callable[[Path], None] | None = None,
           _guided_plan: WizardPlan | None = None) -> dict:
    org_id = org_id.casefold()
    validate_slug(org_id)
    if org_id == "default":
        raise ValueError("The default organization already exists")
    if not name.strip():
        raise ValueError("Organization name is required")
    if template not in ORGANIZATION_TEMPLATES:
        raise ValueError(f"Unknown starter template: {template!r}")
    if template == GAME_STUDIO_TEMPLATE:
        if not target_repo or not target_repo.strip():
            raise ValueError("The game-dev-studio template requires --target-repo")
    if template == EMPTY_TEMPLATE and target_repo is not None and _guided_plan is None:
        raise ValueError("An empty organization does not accept a target repository")
    if _guided_plan is not None and (template != EMPTY_TEMPLATE or _initialize_target is None):
        raise ValueError("Guided setup requires a new local project")
    if _initialize_target is not None and (not local_only or not target_repo):
        raise ValueError("Project initialization requires a local target repository")
    if target_repo and _initialize_target is None and (local_only or template == GAME_STUDIO_TEMPLATE):
        candidate = Path(target_repo) if local_only else root / Path(target_repo).expanduser()
        target_repo = str(validate_git_checkout_root(candidate, local_only=local_only))
    template_dir = None if template == EMPTY_TEMPLATE else root / "templates" / template
    if template_dir is not None:
        validate_template_tree(template_dir)
        if not (template_dir / "template.yaml").is_file():
            raise ValueError("Starter template is missing")
    orgs = orgs_root(root)
    orgs.mkdir(exist_ok=True)
    _stat(orgs, directory=True)
    control = orgs / ".create"
    _local_storage(control)
    with _CreationLock(control / "lock"):
        if any(p.name.casefold() == org_id.casefold() for p in orgs.iterdir()):
            raise OrganizationExistsError("Organization ID already exists")
        destination = orgs / org_id
        if local_only:
            _require_untracked(root, destination)
        with tempfile.TemporaryDirectory(prefix=".create-", dir=control) as stage:
            stage_path = Path(stage)
            if _guided_plan is not None:
                _stat(stage_path, directory=True, private=True)
            manifest = {"schema_version": 1, "id": org_id, "name": name.strip(), "description": description,
                        "owner": owner, "created_at": datetime.now(timezone.utc).isoformat(), "status": "active"}
            hashes = {}
            if template_dir is None:
                manifest.update(default_workflow=None, active_roles=[], completion={"changelist": False})
                (stage_path / "knowledge").mkdir()
                (stage_path / "evals").mkdir()
            else:
                hashes = _copy_starter(root, template, template_dir, stage_path, manifest)
            if target_repo:
                manifest["target_repo"] = {"path": target_repo, "default_branch": "main"}
            if _guided_plan is not None:
                from .guided_setup import stage_guided_plan

                stage_guided_plan(root, stage_path, manifest, _guided_plan)
            OrgManifest.model_validate(manifest)
            for name_ in ("data", "traces", "research", "knowledge/proposals", "evals/roles"):
                (stage_path / name_).mkdir(parents=True, exist_ok=True)
            if local_only and template_dir is not None:
                _seed_starter_team(stage_path, org_id, template, manifest["active_roles"])
            (stage_path / ".gitignore").write_text(
                "/*\n" if local_only else "/data/\n/traces/\n", encoding="utf8",
            )
            (stage_path / "org.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True), encoding="utf8")
            # Check the exact published payload and its source immediately before the
            # atomic rename. Any observed link or source mutation fails closed.
            if template_dir is not None:
                validate_template_tree(template_dir)
            validate_template_tree(stage_path)
            for relpath, expected in hashes.items():
                payload = stage_path / relpath
                if not payload.is_file() or hashlib.sha256(payload.read_bytes()).hexdigest() != expected:
                    raise ValueError("Staged template changed before publication")
            if os.path.lexists(destination):
                raise OrganizationExistsError("Organization ID already exists")
            if _initialize_target is not None:
                # Keep this under the same lock as regular organization creation.
                # Validate and stage the organization before touching the project.
                _initialize_target(Path(target_repo))
            try:
                stage_path.rename(destination)
            except OSError as exc:
                if _initialize_target is not None:
                    raise OrganizationPublicationError from exc
                raise
    return describe(root, org_id)


def _copy_starter(root: Path, template: str, template_dir: Path, stage_path: Path, manifest: dict) -> dict[str, str]:
    git = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
    # Snapshot once, then validate and derive both the copied payload and its
    # provenance from that snapshot. Reading hashes from the live template
    # before copying could record hashes for different bytes than we publish.
    snapshot = stage_path / ".template-snapshot"
    shutil.copytree(template_dir, snapshot, symlinks=True)
    validate_template_tree(snapshot)
    validate_template_tree(template_dir)
    settings = yaml.safe_load((snapshot / "template.yaml").read_text(encoding="utf-8-sig"))
    if not isinstance(settings, dict) or settings.get("id") != template:
        raise ValueError("Starter template ID does not match the selected template")
    template_files = sorted(p for p in snapshot.rglob("*")
                            if p.is_file() and p.name != "template.yaml"
                            and p.relative_to(snapshot).parts[0] in ("knowledge", "evals"))
    hashes = {p.relative_to(snapshot).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in template_files}
    roles = sorted(p.stem for p in (snapshot / "knowledge" / "roles").glob("*.md"))
    if "active_roles" in settings:
        active_roles = settings["active_roles"]
        if not isinstance(active_roles, list) or any(not isinstance(role, str) for role in active_roles) or sorted(active_roles) != roles:
            raise ValueError("Starter template active roles do not match its role cards")
        roles = active_roles
    manifest.update({
        "default_workflow": settings.get("default_workflow", "feature-delivery"),
        "active_roles": roles,
        "template": {
            "id": template, "version": settings.get("version"),
            "git_sha": git.stdout.strip() if git.returncode == 0 else None,
            "selected_ids": roles, "file_hashes": hashes,
        },
        "excluded_ids": settings.get("excluded_ids", []),
        "shared_policies": [
            {"id": policy_id, "version": "1.0.0", "mode": "mandatory"}
            for policy_id in ("policy-secrets", "policy-destructive-ops")
        ],
        "evals": {
            "injection_suite": "evals/injection_suite", "role_evals": "evals/roles", "cases": "evals/cases",
            "gate_thresholds": {"tier1_min": 1.0, "tier2_min": 0.75}, "holdout_budget": 20,
        },
        "completion": settings.get("completion", {"changelist": True}),
    })
    for name_ in ("knowledge", "evals"):
        shutil.copytree(snapshot / name_, stage_path / name_, symlinks=True)
    shutil.rmtree(snapshot)
    return hashes


def _seed_starter_team(stage: Path, org_id: str, template: str, active_roles: list[str]) -> None:
    from .team_maps import build_team_map

    team_id, name = _STARTER_TEAMS[template]
    current = build_team_map(stage / "knowledge", active_role_ids=active_roles, organization_id=org_id)
    workflows = current["workflows"]
    # Managed delivery requires a separate rollout. New engineering workspaces
    # start with the runnable template default, retaining v2 for explicit adoption.
    if template == DEFAULT_TEMPLATE and any(flow["id"] == "feature-delivery" for flow in workflows):
        workflows = [flow for flow in workflows if flow["id"] != "feature-delivery-v2"]
    if not workflows:
        raise ValueError("Starter template has no installed workflows for its team")
    team = OrgTeam(
        id=team_id, name=name, derive_roles=True,
        workflow_ids=[workflow["id"] for workflow in workflows],
        role_ids=list(dict.fromkeys(step["role"] for workflow in workflows for step in workflow["steps"])),
    )
    directory = TeamDirectory(teams=[team])
    content = yaml.safe_dump(directory.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
    (stage / "data" / "teams.yaml").write_text(content, encoding="utf8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for cmd in ("show", "validate"):
        part = sub.add_parser(cmd)
        part.add_argument("id")
    part = sub.add_parser("create")
    part.add_argument("id")
    part.add_argument("--name", required=True)
    part.add_argument("--owner", default="local")
    part.add_argument("--description", default="")
    part.add_argument("--target-repo")
    part.add_argument("--template", choices=ORGANIZATION_TEMPLATES, default=DEFAULT_TEMPLATE)
    args = parser.parse_args(argv)
    try:
        root = find_code_root().resolve()
        if args.cmd == "list":
            result = list_orgs(root)
        elif args.cmd == "create":
            result = create(root, args.id, args.name, target_repo=args.target_repo, owner=args.owner,
                            description=args.description, template=args.template)
        else:
            result = describe(root, args.id)
            if args.cmd == "validate":
                result["valid"] = True
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
