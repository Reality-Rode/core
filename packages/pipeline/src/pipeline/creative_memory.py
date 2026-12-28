"""Private, explicitly reviewed creative examples for the local operator."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from yaml import YAMLError

from . import workflow_access
from .org_context import resolve_org
from .org_resolver import OrgPaths, validate_slug


_LEDGER_LIMIT = 8 * 1024 * 1024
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
_ENTRY_FIELDS = {"version", "created_at", "updated_at", "pairs", "example"}
_OPEN_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)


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


def _example(value: object) -> dict:
    error = "Invalid creative memory example."
    if (
        type(value) is not dict or value.keys() != _EXAMPLE_FIELDS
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
    return {**value, "alternatives": {label: dict(arm) for label, arm in value["alternatives"].items()}}


def _digest(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _pair_key(example: dict) -> str:
    return _digest([example["plan_id"], example["pair_id"]])


def _stat(path: Path, *, directory: bool = False, private: bool = False) -> os.stat_result:
    entry = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected(entry.st_mode)
        or getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (not directory and entry.st_nlink != 1)
        or (private and os.name != "nt" and (entry.st_uid != os.geteuid() or entry.st_mode & 0o077))
    ):
        raise ValueError("Unsafe filesystem entry")
    if private and os.name == "nt":
        from .creative_memory_windows import require_private

        require_private(path)
    return entry


def _plain_directory(path: Path) -> None:
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("Expected a canonical directory")
    for entry in (*reversed(path.parents), path):
        _stat(entry, directory=True)


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _private_directory(path: Path) -> None:
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        if os.name != "nt":
            _sync_directory(path.parent)
    _stat(path, directory=True, private=True)


def _checkout_or_org(directory: Path) -> bool:
    marker = directory / ".git"
    try:
        _stat(marker, directory=True)
    except FileNotFoundError:
        return os.path.lexists(directory / "org.yaml")
    except ValueError:
        # Linked worktrees use a .git file.
        return True
    return os.path.lexists(marker / "HEAD") or os.path.lexists(directory / "org.yaml")


def _canonical_org(original: OrgPaths) -> OrgPaths:
    if validate_slug(original.org_id) == "default":
        raise ValueError("Expected a named organization")
    _plain_directory(original.code_root)
    org_root = original.code_root / "orgs" / original.org_id
    _plain_directory(org_root)
    _stat(org_root / "org.yaml")
    current = resolve_org(original.code_root, original.org_id)
    manifest = current.manifest
    if (
        current.org_root != org_root or original.org_root != org_root
        or not manifest or manifest.status != "active" or not manifest.target_repo
        or str(current.target_repo_root) != str(original.target_repo_root)
    ):
        raise ValueError("Organization scope changed")
    project = Path(manifest.target_repo.path)
    if (project.anchor and not project.is_absolute()) or (project.parts and project.parts[0].startswith("~")):
        raise ValueError("Expected a stable project path")
    if not project.is_absolute():
        project = current.code_root / project
    # Check each spelling before normalizing; resolution alone can conceal links.
    for entry in (*reversed(project.parents), project):
        _stat(entry, directory=True)
    _plain_directory(current.target_repo_root)
    return current


def _profile(org: OrgPaths) -> Path:
    path = workflow_access._profile_directory()
    if str(path).startswith(("//", "\\\\")) or not path.is_absolute():
        raise ValueError("Expected a local profile")
    if os.name == "nt":
        from ctypes import windll

        if windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise ValueError("Expected a local profile")
    _plain_directory(path)
    for directory in (*path.parents, path):
        if (
            directory in (org.code_root, org.target_repo_root)
            or _checkout_or_org(directory)
        ):
            raise ValueError("Profile storage must be outside checkouts")
    _stat(path / "workflow-access.json", private=True)
    return path


@contextmanager
def _open_checked(path: Path, flags: int, *, create: bool = False) -> Iterator[int]:
    try:
        previous = _stat(path, private=True)
    except FileNotFoundError:
        if not create:
            raise
        previous = None
        flags |= os.O_CREAT | os.O_EXCL
    try:
        descriptor = os.open(path, flags | _OPEN_FLAGS, 0o600)
    except FileExistsError:
        if previous is not None:
            raise
        # Another process can create the permanent lock between lstat and open.
        previous = _stat(path, private=True)
        descriptor = os.open(path, (flags & ~(os.O_CREAT | os.O_EXCL)) | _OPEN_FLAGS)
    except FileNotFoundError:
        raise ValueError("Entry disappeared while opening") from None
    try:
        try:
            current = _stat(path, private=True)
        except FileNotFoundError:
            raise ValueError("Entry disappeared while opening") from None
        opened = os.fstat(descriptor)
        if not os.path.samestat(opened, current) or (previous and not os.path.samestat(opened, previous)):
            raise ValueError("Entry changed while opening")
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def _lock(path: Path) -> Iterator[None]:
    with _open_checked(path, os.O_RDWR, create=True) as descriptor:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_EX)
        if not os.path.samestat(os.fstat(descriptor), _stat(path, private=True)):
            raise ValueError("Lock changed while waiting")
        # Closing the descriptor releases the lock, including on process exit.
        yield


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field in creative memory")
    return result


def _load(path: Path, scope: list[str]) -> dict:
    try:
        with _open_checked(path, os.O_RDONLY) as descriptor:
            with open(descriptor, "rb", closefd=False) as stream:
                raw = stream.read(_LEDGER_LIMIT + 1)
    except FileNotFoundError:
        return {}
    if len(raw) > _LEDGER_LIMIT:
        raise ValueError("Creative memory size limit")
    ledger = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    if (
        type(ledger) is not dict or ledger.keys() != {"schema", "scope", "entries"}
        or type(ledger["schema"]) is not int or ledger["schema"] != 1 or ledger["scope"] != scope
        or type(ledger["entries"]) is not dict
    ):
        raise ValueError("Invalid creative memory ledger")
    seen = set()
    for memory_id, entry in ledger["entries"].items():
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
    return ledger["entries"]


def _discard_staged(path: Path) -> None:
    try:
        _stat(path, private=True)
    except FileNotFoundError:
        return
    path.unlink()


def _replace(staged: Path, path: Path) -> None:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
        move.restype = wintypes.BOOL
        # Replace an existing file and request write-through publication.
        if not move(str(staged), str(path), 0x1 | 0x8):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(staged, path)
        _sync_directory(path.parent)


def _save(path: Path, staged: Path, scope: list[str], entries: dict) -> None:
    payload = json.dumps(
        {"schema": 1, "scope": scope, "entries": entries}, ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    if len(payload) > _LEDGER_LIMIT:
        raise CreativeMemoryError("Creative memory is full.")
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _OPEN_FLAGS, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            if not os.path.samestat(os.fstat(descriptor), _stat(staged, private=True)):
                raise ValueError("Staged file changed before writing")
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if os.path.lexists(path):
            _stat(path, private=True)
        _replace(staged, path)
    finally:
        _discard_staged(staged)


def _set_updated(entry: dict, now: datetime) -> None:
    entry["version"] += 1
    entry["updated_at"] = _iso(max(now, _timestamp(entry["updated_at"])))


def _withdraw(entry: dict, now: datetime) -> None:
    _set_updated(entry, now)
    entry["example"] = None


def _metadata(memory_id: str, entry: dict) -> dict:
    return {
        "memory_id": memory_id, "version": entry["version"],
        "status": "withdrawn" if entry["example"] is None else "active",
    }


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
            ]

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
