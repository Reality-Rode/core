"""Private, explicitly reviewed creative examples for the local operator."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
from uuid import uuid4

from yaml import YAMLError

from . import workflow_access
from .operator_store import (
    _canonical_org, _checkout_or_org, _discard_staged, _load as _load_entries, _lock,
    _plain_directory, _private_directory, _profile, _save, _stat,
)
from .org_resolver import OrgPaths


_TOPIC = re.compile(r"[a-z][a-z0-9-]{0,47}")
# The frozen study has three repeats. Tickets 5 and 6 are never tuning inputs.
_PAIR = re.compile(r"t[1-4]-r[1-3]")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
_HEX = re.compile(r"[0-9a-f]+")
_EXAMPLE_FIELDS = {
    "plan_id", "pair_id", "topic", "brief", "applicability", "owner",
    "expires_at", "reason", "preference", "alternatives",
}
_ALTERNATIVE_FIELDS = {"revision", "build_sha256", "evidence_sha256", "accepted", "summary"}
_PERMISSION_FIELDS = {"plan_id", "pair_id", "granted_by", "granted_at", "use"}
# Permission covers one named use. Any other use needs its own approval and its own reader.
_USES = {"operator-reference"}
_ENTRY_FIELDS = {"version", "created_at", "updated_at", "pairs", "example"}


class CreativeMemoryError(ValueError):
    """A refusal whose message is safe to display to the operator."""


def _matches(value: object, pattern: re.Pattern) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def _hex(value: object, width: int) -> bool:
    return type(value) is str and len(value) == width and _matches(value, _HEX)


def _version(value: object) -> bool:
    return type(value) is int and value > 0


def _text(value: object, limit: int) -> bool:
    return (
        type(value) is str and 0 < len(value) <= limit and bool(value.strip())
        and not any(0xD800 <= ord(character) <= 0xDFFF for character in value)
    )


def _timestamp(value: object) -> datetime:
    if not _matches(value, _UTC):
        raise ValueError("Expected a UTC timestamp")
    return datetime.fromisoformat(value)


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _permission(value: object, example: dict) -> dict:
    """The example's named owner must have given permission for this exact pair."""
    error = "The named owner's permission for this pair is required."
    if (
        type(value) is not dict or value.keys() != _PERMISSION_FIELDS
        or value["granted_by"] != example["owner"]
        or any(value[key] != example[key] for key in ("plan_id", "pair_id"))
        or type(value["use"]) is not str or value["use"] not in _USES
    ):
        raise CreativeMemoryError(error)
    try:
        _timestamp(value["granted_at"])
    except ValueError:
        raise CreativeMemoryError(error) from None
    return dict(value)


def _granted(value: object, example: dict, now: datetime) -> dict:
    permission = _permission(value, example)
    if _timestamp(permission["granted_at"]) > now:
        raise CreativeMemoryError("Creative memory permission cannot be dated in the future.")
    return permission


def _example(value: object) -> dict:
    """Validate an example. Examples saved before permission was recorded have no permission field."""
    error = "Invalid creative memory example."
    if (
        type(value) is not dict or value.keys() - {"permission"} != _EXAMPLE_FIELDS
        or not _hex(value["plan_id"], 64) or not _matches(value["pair_id"], _PAIR)
        or not _matches(value["topic"], _TOPIC) or not _text(value["owner"], 120)
        or any(not _text(value[key], 1000) for key in ("brief", "applicability", "reason"))
        or type(value["preference"]) is not str or value["preference"] not in ("A", "B", "tie", "neither")
        or type(value["alternatives"]) is not dict or value["alternatives"].keys() != {"A", "B"}
    ):
        raise CreativeMemoryError(error)
    try:
        _timestamp(value["expires_at"])
    except ValueError:
        raise CreativeMemoryError(error) from None
    for arm in value["alternatives"].values():
        if (
            type(arm) is not dict or arm.keys() != _ALTERNATIVE_FIELDS
            or not _hex(arm["revision"], 40) or not _hex(arm["build_sha256"], 64)
            or not _hex(arm["evidence_sha256"], 64) or type(arm["accepted"]) is not bool
            or not _text(arm["summary"], 1000)
        ):
            raise CreativeMemoryError(error)
    if "permission" in value:
        _permission(value["permission"], value)
    return {**value, "alternatives": {label: dict(arm) for label, arm in value["alternatives"].items()}}


def _digest(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _pair_key(example: dict) -> str:
    return _digest([example["plan_id"], example["pair_id"]])


def _load(path: Path, scope: list[str]) -> dict:
    entries = _load_entries(path, scope)
    seen = set()
    for memory_id, entry in entries.items():
        if (
            not _hex(memory_id, 32) or type(entry) is not dict or entry.keys() != _ENTRY_FIELDS
            or not _version(entry["version"]) or _timestamp(entry["updated_at"]) < _timestamp(entry["created_at"])
            or type(entry["pairs"]) is not list
            or len(entry["pairs"]) != entry["version"] - (entry["example"] is None)
            or not entry["pairs"]
        ):
            raise ValueError("Invalid creative memory entry")
        for pair in entry["pairs"]:
            if not _hex(pair, 64) or pair in seen:
                raise ValueError("Invalid creative memory provenance")
            seen.add(pair)
        if entry["example"] is not None and _pair_key(_example(entry["example"])) != entry["pairs"][-1]:
            raise ValueError("Invalid creative memory provenance")
    return entries


def _set_updated(entry: dict, now: datetime) -> None:
    entry["version"] += 1
    entry["updated_at"] = _iso(max(now, _timestamp(entry["updated_at"])))


def _withdraw(entry: dict, now: datetime) -> None:
    _set_updated(entry, now)
    entry["example"] = None


def _metadata(memory_id: str, entry: dict) -> dict:
    example = entry["example"]
    status = "withdrawn" if example is None else "active" if "permission" in example else "needs_permission"
    return {"memory_id": memory_id, "version": entry["version"], "status": status}


class CreativeMemory:
    """An operator-only store isolated by engine, named organization and project."""

    def __init__(self, org: OrgPaths):
        self._org = org

    def require_operator(self) -> None:
        """Validate the same scope and privileges used by every operation."""
        self._authorized_scope()

    def _authorized_scope(self) -> tuple[Path, list[str]]:
        try:
            org = _canonical_org(self._org)
            profile = _profile(org)
            rollout = workflow_access._rollout_record(org)
            workflow_access.WorkflowAccess(org).require_operator()
            rollout_project = Path(rollout["repository_id"])
            _plain_directory(rollout_project)
            if (
                rollout.get("enabled") is not True or rollout != workflow_access._rollout_record(org)
                or str(rollout_project.resolve()) != str(org.target_repo_root)
            ):
                raise ValueError("Creative memory rollout is disabled or changed")
            scope = [str(org.code_root), org.org_id, str(org.target_repo_root)]
            return profile, scope
        except (OSError, RuntimeError, ValueError, YAMLError):
            raise CreativeMemoryError("Creative memory requires an authorized operator and active project.") from None

    @contextmanager
    def _transaction(self) -> Iterator[tuple[dict, datetime]]:
        profile, scope = self._authorized_scope()
        root = profile / "creative-memory"
        namespace = root / _digest(scope)
        try:
            for directory in (root, namespace):
                _private_directory(directory)
                if _checkout_or_org(directory):
                    raise ValueError("Creative memory directory overlaps a checkout")
            with _lock(namespace / "ledger.lock"):
                def reauthorize() -> None:
                    if self._authorized_scope() != (profile, scope):
                        raise CreativeMemoryError("Creative memory location changed.")
                    for directory in (root, namespace):
                        _stat(directory, directory=True, private=True)
                        if _checkout_or_org(directory):
                            raise ValueError("Creative memory directory overlaps a checkout")

                reauthorize()
                path = namespace / "ledger.json"
                staged = namespace / "ledger.pending"
                entries = _load(path, scope)
                _discard_staged(staged)
                now = datetime.now(UTC)
                expired = [
                    entry for entry in entries.values()
                    if entry["example"] is not None and _timestamp(entry["example"]["expires_at"]) <= now
                ]
                if expired:
                    for entry in expired:
                        _withdraw(entry, now)
                    reauthorize()
                    _save(path, staged, scope, entries)
                # All edits below replace dictionary entries, so this tracks mutation
                # without copying private descriptions or serializing a read twice.
                before = entries.copy()
                yield entries, now
                if entries != before:
                    reauthorize()
                    _save(path, staged, scope, entries)
        except CreativeMemoryError:
            raise
        except (OSError, RuntimeError, ValueError):
            raise CreativeMemoryError("Creative memory storage is unavailable or unsafe.") from None

    @staticmethod
    def _new_pair(entries: dict, example: dict, now: datetime) -> str:
        if _timestamp(example["expires_at"]) <= now:
            raise CreativeMemoryError("Creative memory expiry must be in the future.")
        _granted(example.get("permission"), example, now)
        pair = _pair_key(example)
        if any(pair in entry["pairs"] for entry in entries.values()):
            raise CreativeMemoryError("This reviewed pair has already been used.")
        return pair

    @staticmethod
    def _active_entry(entries: dict, memory_id: str, expected_version: int) -> dict:
        if not _hex(memory_id, 32) or not _version(expected_version):
            raise CreativeMemoryError("Invalid creative memory identifier or version.")
        entry = entries.get(memory_id)
        if entry is None or entry["version"] != expected_version or entry["example"] is None:
            raise CreativeMemoryError("Creative memory is unavailable at the requested version.")
        return entry.copy()

    def remember(self, example: dict) -> dict:
        with self._transaction() as (entries, now):
            reviewed = _example(example)
            pair = self._new_pair(entries, reviewed, now)
            memory_id = uuid4().hex
            if memory_id in entries:
                raise CreativeMemoryError("Creative memory identifier collision.")
            entry = {
                "version": 1, "created_at": _iso(now), "updated_at": _iso(now),
                "pairs": [pair], "example": reviewed,
            }
            entries[memory_id] = entry
            return _metadata(memory_id, entry)

    def recall(self, topic: str) -> list[dict]:
        with self._transaction() as (entries, _):
            if not _matches(topic, _TOPIC):
                raise CreativeMemoryError("Invalid creative memory topic.")
            return [
                {
                    **_metadata(memory_id, entry), "visibility": "operator",
                    "created_at": entry["created_at"], "updated_at": entry["updated_at"], **entry["example"],
                }
                for memory_id, entry in entries.items()
                if entry["example"] is not None and entry["example"]["topic"] == topic
                and "permission" in entry["example"]
            ]

    def pending(self) -> list[dict]:
        """List examples that need permission: whom to ask and about which pair, without the review text."""
        with self._transaction() as (entries, _):
            return [
                {
                    **_metadata(memory_id, entry),
                    **{key: entry["example"][key] for key in ("owner", "plan_id", "pair_id", "topic", "expires_at")},
                }
                for memory_id, entry in entries.items()
                if entry["example"] is not None and "permission" not in entry["example"]
            ]

    def permit(self, memory_id: str, expected_version: int, permission: dict) -> dict:
        """Add the owner's permission to an earlier example. The example, and so its version, stay the same."""
        with self._transaction() as (entries, now):
            entry = self._active_entry(entries, memory_id, expected_version)
            example = entry["example"]
            if "permission" in example:
                raise CreativeMemoryError("This example already has permission.")
            entry["example"] = {**example, "permission": _granted(permission, example, now)}
            entry["updated_at"] = _iso(max(now, _timestamp(entry["updated_at"])))
            entries[memory_id] = entry
            return _metadata(memory_id, entry)

    def supersede(self, memory_id: str, expected_version: int, example: dict) -> dict:
        with self._transaction() as (entries, now):
            entry = self._active_entry(entries, memory_id, expected_version)
            reviewed = _example(example)
            pair = self._new_pair(entries, reviewed, now)
            _set_updated(entry, now)
            entry["pairs"] = [*entry["pairs"], pair]
            entry["example"] = reviewed
            entries[memory_id] = entry
            return _metadata(memory_id, entry)

    def withdraw(self, memory_id: str, expected_version: int) -> dict:
        with self._transaction() as (entries, now):
            entry = self._active_entry(entries, memory_id, expected_version)
            _withdraw(entry, now)
            entries[memory_id] = entry
            return _metadata(memory_id, entry)
