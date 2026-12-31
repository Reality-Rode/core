"""Private per-operator filesystem primitives shared by independent scoped ledgers.

Callers authorize their own operations and validate the entry schema. The scope
and file protections apply to both stores, with distinct top-level directories.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat

from . import workflow_access
from .org_context import resolve_org
from .org_resolver import OrgPaths, validate_slug
from .records_location import orgs_root


_LEDGER_LIMIT = 8 * 1024 * 1024
_OPEN_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)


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
    org_root = orgs_root(original.code_root) / original.org_id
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
        raise ValueError("Duplicate field in private JSON")
    return result


def _invalid_constant(_: str) -> None:
    raise ValueError("Non-finite JSON number")


def _decode(raw: bytes) -> object:
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant)


def _load(path: Path, scope: list[str]) -> dict:
    try:
        with _open_checked(path, os.O_RDONLY) as descriptor:
            with open(descriptor, "rb", closefd=False) as stream:
                raw = stream.read(_LEDGER_LIMIT + 1)
    except FileNotFoundError:
        return {}
    if len(raw) > _LEDGER_LIMIT:
        raise ValueError("Private ledger size limit")
    ledger = _decode(raw)
    if (
        type(ledger) is not dict or ledger.keys() != {"schema", "scope", "entries"}
        or type(ledger["schema"]) is not int or ledger["schema"] != 1 or ledger["scope"] != scope
        or type(ledger["entries"]) is not dict
    ):
        raise ValueError("Invalid private ledger")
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


def _save(
    path: Path, staged: Path, scope: list[str], entries: dict, *,
    before_publish: Callable[[], None] | None = None,
) -> None:
    payload = json.dumps(
        {"schema": 1, "scope": scope, "entries": entries}, ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    if len(payload) > _LEDGER_LIMIT:
        raise ValueError("Private ledger is full.")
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
        # Staging can be slow. Refusal here keeps the previous ledger intact.
        if before_publish is not None:
            before_publish()
        _replace(staged, path)
    finally:
        _discard_staged(staged)
