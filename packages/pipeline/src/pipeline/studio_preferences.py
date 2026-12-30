"""An operator's non-secret Studio model preference, scoped to checkout and org."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from . import operator_store as store, workflow_access
from .codex_provider import valid_model_id
from .org_resolver import validate_slug


def _location(repo: Path, org: str | None, *, create: bool) -> tuple[Path, list[str]]:
    root = workflow_access._profile_directory()
    store._plain_directory(root.parent)
    if any(store._checkout_or_org(path) for path in root.parents):
        raise ValueError("REFUSE_PREFERENCES")
    directory = root / "studio-models"
    for path in (root, directory):
        if create:
            store._private_directory(path)
        else:
            store._stat(path, directory=True, private=True)
        if store._checkout_or_org(path):
            raise ValueError("REFUSE_PREFERENCES")
    key = hashlib.sha256(os.fsencode(os.path.normcase(repo.resolve()))).hexdigest()
    if org is None:
        return directory / f"{key}.json", [key]
    scope = [key, validate_slug(org)]
    return directory / f"{key}-{org}.json", scope


def codex_disconnected(repo: Path) -> bool:
    """A Studio disconnect applies to every organization on this desktop."""
    try:
        path, scope = _location(repo, None, create=False)
        values = store._load(path, scope)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        raise ValueError("REFUSE_PREFERENCES") from None
    if not values:
        return False
    if values.keys() != {"codex_disconnected"} or values["codex_disconnected"] is not True:
        raise ValueError("REFUSE_PREFERENCES")
    return True


def set_codex_disconnected(repo: Path, disconnected: bool) -> None:
    try:
        path, scope = _location(repo, None, create=True)
        with store._lock(path.with_suffix(".lock")):
            values = {"codex_disconnected": True} if disconnected else {}
            store._save(path, path.with_suffix(".tmp"), scope, values)
    except (OSError, ValueError):
        raise ValueError("REFUSE_PREFERENCES") from None


def read_default(repo: Path, org: str) -> dict[str, str] | None:
    try:
        path, scope = _location(repo, org, create=False)
        choice = store._load(path, scope)
    except FileNotFoundError:
        return None
    if not choice:
        return None
    if (choice.keys() != {"provider", "model"} or choice["provider"] not in ("codex-local", "gemini", "claude-code", "claude-local")
            or not valid_model_id(choice["model"])):
        raise ValueError("REFUSE_PREFERENCES")
    return choice


def save_default(repo: Path, org: str, preference: dict[str, str] | None) -> None:
    # Never persist a login, probe result, ephemeral choice ID, prompt or draft.
    values = {} if preference is None else {k: preference[k] for k in ("provider", "model")}
    path, scope = _location(repo, org, create=True)
    with store._lock(path.with_suffix(".lock")):
        store._save(path, path.with_suffix(".tmp"), scope, values)
