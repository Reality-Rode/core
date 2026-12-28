"""Read operator-staged text for an exact mock workflow assignment."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import NoReturn

from .git_enforcement import broker_relative_path, inspect_broker_path, is_runtime
from .workflow_guard import _CONTROLLER_PREFIX, _PROTECTED_FILES

_IDS = ("run_id", "step_id", "agent_id", "role_id")
_COUNTERS = ("revision", "attempt")
_BINDING = (*_IDS, *_COUNTERS)
_FIELDS = {*_BINDING, "path", "sha256", "expires_at"}
_DIGEST = re.compile(r"[0-9a-f]{64}")
_MAX_GRANTS = 16
_MAX_BYTES = 32 * 1024
_OPEN_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
_PROHIBITED_NAMES = {".git", ".ssh", ".aws", "credentials", "data", "log", "logs", "secret", "secrets"}
_PROHIBITED_SUFFIXES = (".log", ".pem", ".key", ".pfx", ".p12")


def _refuse(detail: str) -> NoReturn:
    raise ValueError(f"REFUSE_INPUT: {detail}") from None


def _binding(record: dict) -> tuple[str | int, ...] | None:
    ids = tuple(record.get(field) for field in _IDS)
    counters = tuple(record.get(field) for field in _COUNTERS)
    if any(not isinstance(value, str) or not value.strip() for value in ids):
        return None
    if any(type(value) is not int or value < 1 for value in counters):
        return None
    return (*ids, *counters)


def _expiry(value: object) -> datetime:
    if not isinstance(value, str):
        _refuse("invalid grant expiry")
    try:
        expiry = datetime.fromisoformat(value)
        if expiry.tzinfo is not None:
            return expiry.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    _refuse("invalid grant expiry")


def _path_key(value: object) -> str:
    try:
        path = broker_relative_path(value)
    except ValueError:
        _refuse("invalid logical path")
    if (
        path != value
        or path != unicodedata.normalize("NFC", path)
        or any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in path)
    ):
        _refuse("invalid logical path")
    key = path.casefold()
    if (
        key in _PROTECTED_FILES
        or key.startswith(_CONTROLLER_PREFIX)
        or is_runtime(key)
        or any(
            part.split(".", 1)[0] in _PROHIBITED_NAMES
            or part in _PROHIBITED_NAMES
            or part == ".env"
            or part.startswith(".env.")
            or part.endswith(_PROHIBITED_SUFFIXES)
            for part in key.split("/")
        )
    ):
        _refuse("prohibited logical path")
    return key


def validate_grants(raw: object) -> list[dict]:
    """Validate grant structure and return a copy of the approved fields."""
    if not isinstance(raw, list) or len(raw) > _MAX_GRANTS:
        _refuse("invalid grant list")
    grants = []
    seen = set()
    for grant in raw:
        if not isinstance(grant, dict) or set(grant) != _FIELDS:
            _refuse("invalid grant fields")
        binding = _binding(grant)
        if binding is None:
            _refuse("invalid grant binding")
        key = (binding, _path_key(grant["path"]))
        if key in seen:
            _refuse("duplicate logical path for assignment")
        seen.add(key)
        digest = grant["sha256"]
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            _refuse("invalid grant checksum")
        _expiry(grant["expires_at"])
        grants.append(dict(grant))
    return grants


def _regular(info: os.stat_result) -> bool:
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _read_snapshot(root: Path, digest: str, remaining: int) -> bytes:
    path = root / digest
    try:
        if not inspect_broker_path(root, digest):
            raise OSError("staged input is missing")
        initial = path.lstat()
        if not _regular(initial):
            raise OSError("staged input is unsafe")
        with open(path, "rb", opener=lambda filename, flags: os.open(filename, flags | _OPEN_FLAGS)) as stream:
            opened = os.fstat(stream.fileno())
            if not _regular(opened) or not os.path.samestat(initial, opened):
                raise OSError("staged input changed during open")
            content = stream.read(remaining + 1)
    except (OSError, ValueError):
        _refuse("staged input could not be opened safely")
    if len(content) > remaining:
        _refuse("staged inputs exceed the size limit")
    if hashlib.sha256(content).hexdigest() != digest:
        _refuse("staged input failed integrity validation")
    return content


def _matching_grants(grants: list[dict], assignment: dict) -> list[dict]:
    binding = _binding(assignment)
    return [grant for grant in validate_grants(grants) if _binding(grant) == binding]


def _check_expiry(matching: list[dict]) -> None:
    now = datetime.now(timezone.utc)
    if any(_expiry(grant["expires_at"]) <= now for grant in matching):
        _refuse("grant expired")


def check_expiry(grants: list[dict], assignment: dict) -> None:
    """Recheck the matching grants at the delivery boundary."""
    _check_expiry(_matching_grants(grants, assignment))


def read_inputs(root: Path, grants: list[dict], assignment: dict) -> dict[str, str]:
    """Load bounded staged text for an assignment with permission to read it."""
    matching = _matching_grants(grants, assignment)
    if not matching:
        return {}
    provider = assignment.get("provider")
    actions = assignment.get("allowed_actions")
    if (
        not isinstance(provider, dict) or provider.get("transport_kind") != "mock"
        or not isinstance(actions, list) or "read" not in actions
    ):
        _refuse("assignment cannot receive staged inputs")
    _check_expiry(matching)
    texts = {}
    remaining = _MAX_BYTES
    for grant in matching:
        content = _read_snapshot(root, grant["sha256"], remaining)
        remaining -= len(content)
        try:
            texts[grant["path"]] = content.decode("utf-8")
        except UnicodeDecodeError:
            _refuse("staged input must be UTF-8")
    _check_expiry(matching)
    return texts
