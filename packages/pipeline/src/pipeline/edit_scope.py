"""Classify ordinary documents for Studio's narrow edit permission."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from .git_enforcement import _broker_path_stat, broker_relative_path, inspect_broker_path

# Keep agent instructions, delivery inputs, and machine-consumed locations
# outside the permission, even if a project puts them under docs/.
_CONTROL_DIRECTORIES = frozenset({
    "agent", "agents", "automation", "automations", "ci", "config", "configs",
    "eval", "evals", "evaluation", "evaluations", "hooks", "instructions",
    "knowledge", "policies", "policy", "prompt", "prompts", "role", "roles",
    "scripts", "skill", "skills", "template", "templates", "test", "tests",
    "workflow", "workflows",
})
_CONTROL_STEMS = frozenset({
    "agent", "agents", "agents.override", "changelist", "claude", "claude.local",
    "codeowners", "copilot-instructions", "gemini", "instructions", "jenkinsfile",
    "skill",
})
_DOCUMENT_SUFFIXES = frozenset({".md", ".txt"})


def _eligible_path(relative: str) -> bool:
    parts = relative.split("/")
    if (
        parts[0] != "docs" or len(parts) < 2
        or any(part.startswith(".") for part in parts)
        or any(part.casefold() in _CONTROL_DIRECTORIES for part in parts[1:-1])
    ):
        return False
    if relative.endswith("/"):
        return True
    name = Path(parts[-1])
    return (
        names_document(parts[-1])
        and name.stem.casefold() not in _CONTROL_STEMS
        and not name.stem.casefold().endswith(".instructions")
    )


def folder_claim(repo: Path, path: str) -> str:
    """Add the final slash to an assigned folder. A new path without a file extension is a folder too."""
    path = path.replace("\\", "/")
    folder = not names_document(path) and (not Path(path).suffix or (repo / path).is_dir())
    return path + "/" if folder and not path.endswith("/") else path


def names_document(path: str) -> bool:
    return Path(path).suffix.casefold() in _DOCUMENT_SUFFIXES


def is_document_claim(repo: Path, path: str) -> bool:
    """Check literal claims before advertising permission, including absent directories."""
    try:
        relative = broker_relative_path(path, allow_directory=True)
        if not _eligible_path(relative):
            return False
        target = repo.absolute()
        for part in relative.split("/")[:-1]:
            parent = target
            target /= part
            if not _broker_path_stat(target, directory=True):
                return True
            if part not in os.listdir(parent):
                return False
        return (relative.endswith("/") or not inspect_broker_path(repo, relative)
                or is_document(repo, relative))
    except (OSError, RuntimeError, ValueError):
        return False


def is_document(repo: Path, path: str) -> bool:
    """Whether an existing target is an ordinary non-executable docs file."""
    try:
        relative = broker_relative_path(path)
        if not _eligible_path(relative):
            return False
        parts = relative.split("/")
        root = repo.absolute()
        if not inspect_broker_path(root, relative):
            return False
        target = root
        for part in parts:
            if part not in os.listdir(target):
                return False
            target /= part
        return (
            target.resolve(strict=True).parts == target.parts
            and not target.lstat().st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        )
    except (OSError, RuntimeError, ValueError):
        return False
