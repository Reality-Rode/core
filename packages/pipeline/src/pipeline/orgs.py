"""Create and inspect standalone RealityRode organizations."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import time
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

import yaml
from knowledge.org_schema import OrgManifest, validate_slug
from .org_resolver import find_code_root
from .org_context import resolve_org


DEFAULT_TEMPLATE = "base-software-dev"
GAME_STUDIO_TEMPLATE = "game-dev-studio"
STARTER_TEMPLATES = (DEFAULT_TEMPLATE, GAME_STUDIO_TEMPLATE)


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
    directory = root / "orgs"
    if not directory.is_dir():
        return orgs
    for child in sorted(directory.iterdir(), key=lambda p: p.name.casefold()):
        if not child.is_dir() or child.name.startswith('.'):
            continue
        try:
            org = resolve_org(root, child.name)
            orgs.append({"id": org.org_id, "name": org.manifest.name, "path": str(org.org_root), "valid": True})
        except (ValueError, OSError) as exc:
            orgs.append({"id": child.name, "path": str(child), "valid": False, "error": str(exc)})
    return orgs


def describe(root: Path, org_id: str) -> dict:
    org = resolve_org(root, org_id)
    return {"id": org.org_id, "code_root": str(org.code_root), "org_root": str(org.org_root),
            "target_repo_root": str(org.target_repo_root), "knowledge_dir": str(org.knowledge_dir),
            "evals_dir": str(org.evals_dir), "data_dir": str(org.data_dir),
            "traces_dir": str(org.traces_dir), "research_dir": str(org.research_dir),
            "manifest": org.manifest.model_dump(mode="json") if org.manifest else None}


class _OrganizationCreationLock:
    """Serialize organization ID checks and publication across processes."""

    def __init__(self, path: Path):
        self.path = path
        self.handle = None

    def __enter__(self):
        self.handle = self.path.open("a+b")
        if os.name == "nt":
            import msvcrt
            self.handle.seek(0)
            if self.path.stat().st_size == 0:
                self.handle.write(b"0")
                self.handle.flush()
            while True:
                try:
                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
        else:
            import fcntl
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.handle is not None:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()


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


def validate_git_checkout_root(path: Path) -> Path:
    """Return a resolved Git checkout root without executing Git there."""
    target = path.resolve()
    marker = target / ".git"
    # Worktrees and separate Git directories use a pointer file. Inspect their
    # metadata directly so creation never invokes Git in the target project.
    git_dir = marker if marker.is_dir() else _git_directory_pointer(marker, "gitdir: ")
    if git_dir is not None:
        common_dir = _git_directory_pointer(git_dir / "commondir") or git_dir
        if (git_dir / "HEAD").is_file() and (common_dir / "objects").is_dir() and (common_dir / "refs").is_dir():
            return target
    raise ValueError("Target repository must be the root of an existing Git checkout")


def create(root: Path, org_id: str, name: str, *, target_repo: str | None = None,
           owner: str = "local", description: str = "", template: str = DEFAULT_TEMPLATE) -> dict:
    org_id = org_id.casefold()
    validate_slug(org_id)
    if org_id == "default":
        raise ValueError("The default organization already exists")
    if not name.strip():
        raise ValueError("Organization name is required")
    if template not in STARTER_TEMPLATES:
        raise ValueError(f"Unknown starter template: {template!r}")
    if template == GAME_STUDIO_TEMPLATE:
        if not target_repo or not target_repo.strip():
            raise ValueError("The game-dev-studio template requires --target-repo")
        target_repo = str(validate_git_checkout_root(root / Path(target_repo).expanduser()))
    template_dir = root / "templates" / template
    validate_template_tree(template_dir)
    if not (template_dir / "template.yaml").is_file():
        raise ValueError("Starter template is missing")
    orgs = root / "orgs"
    orgs.mkdir(exist_ok=True)
    if orgs.is_symlink() or orgs.resolve() != root.resolve() / "orgs":
        raise ValueError("Organizations directory must be inside the code root")
    with _OrganizationCreationLock(orgs / ".create.lock"):
        if any(p.name.casefold() == org_id.casefold() for p in orgs.iterdir()):
            raise ValueError("Organization ID already exists")
        git = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
        with tempfile.TemporaryDirectory(prefix=".create-", dir=orgs) as stage:
            stage_path = Path(stage)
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
            manifest = {"schema_version": 1, "id": org_id, "name": name.strip(), "description": description,
                        "owner": owner, "created_at": datetime.now(timezone.utc).isoformat(), "status": "active",
                        "default_workflow": settings.get("default_workflow", "feature-delivery"), "active_roles": roles,
                        "template": {"id": template, "version": settings.get("version"), "git_sha": git.stdout.strip() if git.returncode == 0 else None,
                                     "selected_ids": roles, "file_hashes": hashes},
                        "excluded_ids": settings.get("excluded_ids", []),
                        "shared_policies": [{"id": p, "version": "1.0.0", "mode": "mandatory"} for p in ("policy-secrets", "policy-destructive-ops")],
                        "evals": {"injection_suite": "evals/injection_suite", "role_evals": "evals/roles", "cases": "evals/cases", "gate_thresholds": {"tier1_min": 1.0, "tier2_min": 0.75}, "holdout_budget": 20},
                        "completion": settings.get("completion", {"changelist": True})}
            if target_repo:
                manifest["target_repo"] = {"path": target_repo, "default_branch": "main"}
            OrgManifest.model_validate(manifest)
            for name_ in ("knowledge", "evals"):
                shutil.copytree(snapshot / name_, stage_path / name_, symlinks=True)
            shutil.rmtree(snapshot)
            validate_template_tree(stage_path)
            for name_ in ("data", "traces", "research", "knowledge/proposals", "evals/roles"):
                (stage_path / name_).mkdir(parents=True, exist_ok=True)
            (stage_path / ".gitignore").write_text("/data/\n/traces/\n", encoding="utf8")
            (stage_path / "org.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True), encoding="utf8")
            # Check the exact published payload and its source immediately before the
            # atomic rename. Any observed link or source mutation fails closed.
            validate_template_tree(template_dir)
            validate_template_tree(stage_path)
            for relpath, expected in hashes.items():
                payload = stage_path / relpath
                if not payload.is_file() or hashlib.sha256(payload.read_bytes()).hexdigest() != expected:
                    raise ValueError("Staged template changed before publication")
            # The lock serializes all creators; the explicit existence check keeps
            # publication from replacing an organization created by another actor.
            destination = orgs / org_id
            if destination.exists():
                raise ValueError("Organization ID already exists")
            stage_path.rename(destination)
    return describe(root, org_id)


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
    part.add_argument("--template", choices=STARTER_TEMPLATES, default=DEFAULT_TEMPLATE)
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
