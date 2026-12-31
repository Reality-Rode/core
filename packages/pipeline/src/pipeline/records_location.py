"""Find live records when the owner keeps them outside the checkout.

A checkout opts in with an ignored pointer file. Without it, records stay in the checkout.
A pointer that cannot be followed stops the caller, so records never split across two places.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re

POINTER = ".records-location.json"
MARKER = "records-home.json"
TOOL = "realityrode-records"
_ID = re.compile(r"[0-9a-f]{32}")


class RecordsLocationError(ValueError):
    """The configured records folder cannot be used."""


def is_link(path: Path) -> bool:
    return path.is_symlink() or os.path.isjunction(path)


def _read(path: Path) -> dict:
    if is_link(path) or not path.is_file() or path.stat().st_size > 64 * 1024:
        raise ValueError
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("tool") != TOOL or value.get("schema") != 1:
        raise ValueError
    if not isinstance(value.get("id"), str) or not _ID.fullmatch(value["id"]):
        raise ValueError
    return value


def read_marker(home: Path) -> dict:
    try:
        return _read(home / MARKER)
    except (OSError, ValueError):
        raise RecordsLocationError(f"Not a records folder: {home}") from None


def records_home(root: Path) -> Path | None:
    """Return the owner's records folder for a checkout, or None when records stay in it."""
    pointer = Path(root) / POINTER
    if not os.path.lexists(pointer):
        return None
    # Only a checkout can opt in. An organization must not redirect its own records.
    if os.path.lexists(Path(root) / "org.yaml"):
        return None
    try:
        value = _read(pointer)
        home = Path(value["home"])
        if not home.is_absolute():
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise RecordsLocationError(f"The records setting is damaged: {pointer}") from None
    if is_link(home) or not home.is_dir():
        raise RecordsLocationError(
            f"The records folder is missing: {home}. Reconnect it or restore a backup. Nothing was created in its place.")
    if home.resolve() != home or read_marker(home)["id"] != value["id"]:
        raise RecordsLocationError(f"The records folder is not the one this checkout uses: {home}")
    # Without these folders the harness would start an empty history.
    for part in (home / "default", home / "default" / "data", home / "orgs"):
        if is_link(part) or not part.is_dir():
            raise RecordsLocationError(f"The records folder is incomplete: {part} is missing or is a link. Restore a backup")
    return home


def superseded(path: Path) -> bool:
    """Return whether a records path is in a checkout that now keeps its records outside."""
    path = Path(path)
    return any(path.relative_to(parent).parts[0] in ("data", "orgs") and os.path.lexists(parent / POINTER)
               and not os.path.lexists(parent / "org.yaml") for parent in path.parents)


def refuse_superseded(path: Path) -> None:
    """Stop a writer that found its folder before the records moved."""
    if superseded(path):
        raise RecordsLocationError("The records moved during this command. Try again")


def overlaps_engine(code_root: Path, path: Path) -> bool:
    """Return whether a project folder contains, or is inside, the checkout or its records folder."""
    roots = (Path(code_root), records_home(code_root))
    return any(path.is_relative_to(root) or root.is_relative_to(path) for root in roots if root)


def record_root(root: Path) -> Path:
    """Return the folder that holds `data` for a checkout or a named organization's own folder."""
    home = records_home(root)
    return Path(root) if home is None else home / "default"


def orgs_root(code_root: Path) -> Path:
    """Return the folder that holds named organizations."""
    home = records_home(code_root)
    return (Path(code_root) if home is None else home) / "orgs"
