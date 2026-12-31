"""Resolve a named organization's paths without crossing its directory boundary."""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Mapping

from .records_location import records_home

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def validate_slug(value: str) -> str:
    if not isinstance(value, str) or not _SLUG.fullmatch(value) or value in _DEVICES:
        raise ValueError(f"Invalid organization or document slug: {value!r}")
    return value


def find_code_root(start: Path | None = None) -> Path:
    """Find the engine checkout by its package structure, independent of policies."""
    path = Path(start if start is not None else __file__).resolve()
    for candidate in (path, *path.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return candidate
    raise ValueError(f"RealityRode code root not found from {path}")


@dataclass(frozen=True)
class OrgPaths:
    org_id: str
    code_root: Path
    org_root: Path
    target_repo_root: Path
    knowledge_dir: Path
    evals_dir: Path
    data_dir: Path
    traces_dir: Path
    research_dir: Path
    manifest: Any | None


def confined_path(root: Path, relative: str | Path) -> Path:
    """Resolve an org-owned path and reject traversal and symlink escapes."""
    text = str(relative)
    windows = PureWindowsPath(text)
    posix = PurePosixPath(text)
    if not text or windows.drive or windows.is_absolute() or posix.is_absolute() or ".." in windows.parts or ".." in posix.parts:
        raise ValueError(f"Organization path must be relative: {relative}")
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Organization path escapes its root: {relative}")
    return path


def select_org(explicit: str | None = None, *, environ: Mapping[str, str] | None = None,
               pointer: Path | None = None) -> str:
    """Choose the explicit ID, environment ID, optional pointer, or default."""
    env = os.environ if environ is None else environ
    if explicit is not None:
        return validate_slug(explicit)
    if "RR_ORG" in env:
        return validate_slug(env["RR_ORG"])
    if pointer is not None and Path(pointer).is_file():
        return validate_slug(Path(pointer).read_text(encoding="utf-8-sig").strip())
    return "default"


def resolve_org(code_root: Path, org_id: str = "default", *, manifest_loader: Callable[[Path], Any] | None = None) -> OrgPaths:
    """Resolve the legacy default or an existing standalone organization."""
    org_id = validate_slug(org_id)
    code_root = Path(code_root).resolve()
    if not code_root.is_dir():
        raise ValueError(f"Code root does not exist: {code_root}")
    manifest = None
    if org_id == "default":
        root = code_root
    else:
        base = records_home(code_root) or code_root
        orgs = confined_path(base, "orgs")
        if orgs != base / "orgs":
            raise ValueError("Redirected orgs directory crosses the organization boundary")
        if not orgs.is_dir():
            raise ValueError(f"Unknown organization: {org_id}")
        matches = [p.name for p in orgs.iterdir() if p.name.casefold() == org_id.casefold()]
        if matches != [org_id]:
            raise ValueError(f"Unknown or ambiguous organization: {org_id}")
        entry = orgs / org_id
        if entry.is_symlink() or getattr(os.path, "isjunction", lambda _: False)(entry):
            raise ValueError("Organization root must not be a symbolic link or junction")
        root = confined_path(orgs, org_id)
        if root != entry:
            raise ValueError("Organization root must not resolve to another directory")
        if not root.is_dir():
            raise ValueError(f"Unknown organization: {org_id}")
        manifest_path = confined_path(root, "org.yaml")
        if not manifest_path.is_file():
            raise ValueError(f"Missing organization manifest: {manifest_path}")
        if manifest_loader is None:
            raise ValueError("Named organization resolution requires a manifest loader")
        manifest = manifest_loader(manifest_path)
        if manifest.id != org_id:
            raise ValueError(f"Manifest ID {manifest.id!r} does not match {org_id!r}")
    target = code_root
    if manifest and manifest.target_repo:
        target_path = Path(manifest.target_repo.path).expanduser()
        target = (target_path if target_path.is_absolute() else code_root / target_path).resolve()
    fields = {name + "_dir": confined_path(root, name) for name in ("knowledge", "evals", "data", "traces", "research")}
    if org_id == "default" and (home := records_home(code_root)):
        # Definitions stay in the checkout, where Git tracks them.
        fields["data_dir"] = confined_path(home / "default", "data")
    # The default root also contains every named organization. Confinement to
    # the checkout alone would allow a link to expose a sibling's private tree.
    if org_id == "default" and any(
        path == root or path.is_relative_to(root / "orgs") for path in fields.values()
    ):
        raise ValueError("Default directory crosses the organization boundary")
    if manifest:
        for path in (manifest.evals.injection_suite, manifest.evals.role_evals, manifest.evals.cases):
            confined_path(root, path)
    return OrgPaths(org_id=org_id, code_root=code_root, org_root=root,
                    target_repo_root=target, manifest=manifest, **fields)
