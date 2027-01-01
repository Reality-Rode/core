"""Find the worktree of a Studio project that a session wants to work in.

Only Git's own files are read, so nothing that a folder's Git settings name can run.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .orgs import _git_directory_pointer


def checkout_root(folder: Path) -> Path | None:
    """Return the nearest folder at or above this one that Git treats as a checkout."""
    here = Path(folder).resolve()
    return next((path for path in (here, *here.parents) if os.path.lexists(path / ".git")), None)


def _repository(root: Path) -> Path | None:
    """Return the folder that every worktree of this checkout's repository shares."""
    marker = root / ".git"
    git = marker if marker.is_dir() else _git_directory_pointer(marker, "gitdir: ")
    if git is None:
        return None
    return (_git_directory_pointer(git / "commondir") or git).resolve()


def _registered(root: Path, repository: Path) -> bool:
    """A worktree and its repository name each other. A copied or moved folder fails this."""
    marker = root / ".git"
    if marker.is_symlink() or marker.is_junction():
        return False  # A copied folder could borrow another one's identity this way.
    if marker.is_dir():
        return marker.resolve() == repository
    git = _git_directory_pointer(marker, "gitdir: ")
    if git is None or git.resolve().parent != repository / "worktrees":
        return False
    back = _git_directory_pointer(git / "gitdir")
    return back is not None and back.name == ".git" and back.parent.resolve() == root


def find(project: Path, folder: Path) -> Path | None:
    """Return the root of the project's other worktree that holds this folder.

    A separate clone is not one, because nothing on disk ties it to the project.
    """
    try:
        project, root = Path(project).resolve(), checkout_root(folder)
        if root is None or root == project:
            return None
        repository = _repository(project)
        if repository is None or _repository(root) != repository or not _registered(root, repository):
            return None
        return root
    except (OSError, RuntimeError, ValueError):
        return None


def reported_edits(folder: Path, resources: list[str]) -> list[dict[str, str]]:
    """Describe edit paths in other registered worktrees without inspecting their changes."""
    found = set()
    for resource in resources:
        path = folder / resource
        if path.is_relative_to(folder) and ".." not in path.parts:
            continue
        try:
            path = path.resolve()
            if path.is_relative_to(folder):
                continue
            root = find(folder, path.parent)
            if root is not None:
                found.add((root.name, path.relative_to(root).as_posix()))
        except (OSError, RuntimeError, ValueError):
            continue
    return [{"worktree": name, "path": path} for name, path in sorted(found)]


def writes_elsewhere(folder: Path, resources: list[str]) -> list[str]:
    """Return reported writes to the project's other checkouts, which this folder's Git check can't see."""
    found = set()
    for part in (part for resource in resources for part in re.split(r"[,;]\s*", resource) if part.strip()):
        # Words after the path can mention another file that was only read.
        for name in {part, part.split()[0]}:
            name = name.strip(" ,;`'\"").removeprefix("path=").removeprefix("file://")
            if name and find(folder, folder / name) is not None:
                found.add(name)
    return sorted(found)
