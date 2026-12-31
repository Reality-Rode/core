"""Back up one organization's private records and definitions, and restore them to a new folder.

A backup is copied to a hidden folder, checked against its manifest and then renamed into
place, so an interrupted backup is never listed. Digests detect damage, not tampering.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import closing, contextmanager, nullcontext, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

from .org_resolver import _DEVICES, OrgPaths, validate_slug
from .records_location import records_home
from .session_management import session_file_lock

DEFINITIONS = ("org.yaml", "knowledge", "evals")
RECORDS = ("data", "traces", "research")
# Git recreates these in an empty checkout, so they do not count as records.
PLACEHOLDERS = {"data/.gitkeep", "data/production/.gitkeep", "data/sor.example.json"}
# Copies of images, video and samples for the dashboard. They can be large, so a backup leaves them out unless asked.
_MEDIA = "data/previews/media"
# What chats wait for right now. It is out of date by the time a backup is restored.
_WAITS = "data/waiting"
_TOOL = "realityrode-record-backup"
_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{6}")
_SQLITE = b"SQLite format 3\0"
_SQLITE_SIDECARS = ("-wal", "-shm", "-journal")
_ATTEMPTS = 5
_SQLITE_SECONDS = 120
_SQLITE_PAGES = 1000
_SQLITE_RESTARTS = 3
_LOCK_SECONDS = 60
_HOLD_SECONDS = 3
_IN_MEMORY = 16 << 20


class BackupError(ValueError):
    """The backup or restore stopped before publishing anything."""


class _Changed(BackupError):
    pass


class BackupBusy(BackupError):
    """Another backup of this organization is running."""


# Paths


@dataclass(frozen=True)
class _Source:
    """One organization's folder and the resolved folders that belong in its backup."""

    root: Path
    data: Path
    bases: tuple[Path, ...]

    @classmethod
    def of(cls, org: OrgPaths) -> _Source:
        # An owner can keep the default organization's data outside the checkout.
        root, data = _io(org.org_root), _io(org.data_dir)
        return cls(root, data, (*(_real(root) / name for name in DEFINITIONS + RECORDS if name != "data"), _real(data)))

    def top(self, name: str) -> Path:
        return self.data if name == "data" else self.root / name

    def label(self, path: Path) -> str:
        return path.relative_to(self.data.parent if path.is_relative_to(self.data) else self.root).as_posix()

    def includes(self, target: Path) -> bool:
        return any(target == base or target.is_relative_to(base) for base in self.bases)


def _io(path: Path) -> Path:
    """Lift the 260 character limit on Windows."""
    text = os.path.abspath(path)
    if os.name != "nt" or text.startswith("\\\\?\\"):
        return Path(text)
    return Path("\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text)


def _real(path: Path) -> Path:
    text = os.path.realpath(path)
    if os.name == "nt" and text.startswith("\\\\?\\"):
        text = "\\\\" + text[8:] if text.startswith("\\\\?\\UNC\\") else text[4:]
    return Path(os.path.normcase(text))


def _is_link(path: Path) -> bool:
    return path.is_symlink() or os.path.isjunction(path)


def _checkout(folder: Path) -> Path | None:
    """Return the Git checkout that contains a path, if any."""
    for path in (folder, _real(folder)):
        for parent in (path, *path.parents):
            marker = parent / ".git"
            # Linked worktrees use a .git file. An empty .git folder is not a checkout.
            if marker.is_file() or os.path.lexists(marker / "HEAD"):
                return parent
    return None


def _outside_checkouts(folder: Path, org: OrgPaths) -> None:
    if _checkout(folder):
        raise BackupError("Choose a backup folder outside every Git checkout")
    for root in (org.code_root, org.org_root, org.target_repo_root):
        if _real(folder).is_relative_to(_real(root)):
            raise BackupError("Choose a backup folder outside the checkout and project")
    if (home := records_home(org.code_root)) and _real(folder).is_relative_to(_real(home)):
        raise BackupError("Choose a backup folder outside the records folder")


def _absolute(path: Path, purpose: str) -> Path:
    if not Path(path).is_absolute():
        raise BackupError(f"The {purpose} folder must be an absolute path")
    # Check and write the same spelling. Resolving ".." after a link leads elsewhere.
    return Path(os.path.abspath(path))


def _folder(destination: Path, org_id: str) -> Path:
    folder = _io(_absolute(destination, "backup") / validate_slug(org_id))
    if _is_link(folder):
        raise BackupError("The organization's backup folder must not be a link")
    return folder


def _backup_folder(destination: Path, org_id: str, backup_id: str) -> Path:
    if not isinstance(backup_id, str) or not _ID.fullmatch(backup_id):
        raise BackupError("Unknown backup ID")
    folder = _folder(destination, org_id) / backup_id
    if _is_link(folder) or not folder.is_dir():
        raise BackupError("Unknown backup ID")
    return folder


# Files


def _write_json(path: Path, value: dict) -> bytes:
    raw = json.dumps(value, indent=1, sort_keys=True).encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".write-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        _rename(temporary, path, replace=True)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return raw


def _rename(source: Path, target: Path, *, replace: bool = False) -> None:
    # Virus scanners briefly hold new files open on Windows.
    for attempt in range(_ATTEMPTS):
        try:
            return os.replace(source, target) if replace else os.rename(source, target)
        except PermissionError:
            if os.name != "nt" or attempt == _ATTEMPTS - 1:
                raise
            time.sleep(0.2 * (attempt + 1))


def _digest(path: Path) -> tuple[int, str]:
    size, digest = 0, hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1 << 20):
            size += len(block)
            digest.update(block)
    return size, digest.hexdigest()


def _private(folder: Path) -> None:
    """Create a folder and its missing parents for this user only. `mkdir` applies its mode to the last one."""
    for path in reversed([path for path in (folder, *folder.parents) if not path.is_dir()]):
        path.mkdir(mode=0o700, exist_ok=True)


def _create(path: Path):
    """Create a private file. Windows uses the folder's permissions."""
    _private(path.parent)
    return open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600), "wb")


def _reason(exc: BaseException) -> str:
    """Describe a failure without the full paths that system errors include."""
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, sqlite3.Error):
        return f"SQLite could not read a database ({getattr(exc, 'sqlite_errorname', type(exc).__name__)})"
    return getattr(exc, "strerror", None) or type(exc).__name__


def _signature(entry: os.stat_result) -> tuple:
    return entry.st_dev, entry.st_ino, entry.st_size, entry.st_mtime_ns


def _is_lock(path: Path) -> bool:
    return path.name.endswith(".lock") or (path.name == "lock" and path.parent.name == ".team-setup")


def _empty_folders(source: _Source) -> list[str]:
    """List folders without files. Git repositories need some of theirs."""
    found = []
    for name in DEFINITIONS + RECORDS:
        for folder, children, files in os.walk(source.top(name)):
            links = [child for child in children if _is_link(Path(folder, child))]
            children[:] = [child for child in children if child not in links]
            if not (children or files or links):
                found.append(source.label(Path(folder)))
    return found


def _walk(source: _Source, name: str, skipped: list[dict], left_out: dict | None = None) -> list[Path]:
    """List regular files under one top-level name without following links. Saved previews are only counted
    if left_out is given."""
    found, pending = [], [source.top(name)]
    while pending:
        path = pending.pop()
        label = source.label(path)
        try:
            entry = path.lstat()
            if _is_link(path):
                if path == source.top(name) or not source.includes(_real(path)):
                    raise BackupError(f"{label} is a link that leads outside this organization's records")
                skipped.append({"path": label, "reason": "link to a folder or file already included"})
            elif stat.S_ISDIR(entry.st_mode) and label == _MEDIA and left_out is not None:
                left_out.update(files=0, bytes=0)
                for child in os.listdir(path):
                    with suppress(FileNotFoundError):  # Copies can be replaced while the backup runs.
                        left_out["bytes"] += (path / child).lstat().st_size
                        left_out["files"] += 1
            elif stat.S_ISDIR(entry.st_mode) and label == _WAITS:
                continue
            elif stat.S_ISDIR(entry.st_mode):
                pending.extend(path / child for child in os.listdir(path))
            elif not stat.S_ISREG(entry.st_mode):
                skipped.append({"path": label, "reason": "not a regular file"})
            elif entry.st_size == 0 and _is_lock(path):
                continue
            elif entry.st_nlink > 1 and "/.git/objects/" not in f"/{label}":
                # The other name can belong to another organization. Local Git clones share objects.
                raise BackupError(f"{label} is a hard link. Replace it with a separate copy")
            else:
                found.append(path)
        except FileNotFoundError:
            continue  # Records can be removed while the backup runs.
    return sorted(found)


class _Restarted(Exception):
    pass


def _copy_sqlite(source: Path, target: Path, stage: Path) -> None:
    plain = str(source).removeprefix("\\\\?\\")
    if plain.startswith("UNC\\"):
        plain = "\\\\" + plain[4:]
    # SQLite refuses a server name in a file address, so a network path goes after an empty one.
    address = "file://" + quote(plain.replace("\\", "/")) if plain.startswith("\\\\") else Path(plain).as_uri()
    deadline = time.monotonic() + _SQLITE_SECONDS

    restarts, left = 0, None

    def check(_status: int, remaining: int, _total: int) -> None:
        nonlocal restarts, left
        if time.monotonic() > deadline:
            raise BackupError("A database stayed busy for too long")
        restarts += left is not None and remaining >= left
        left = remaining
        if pages > 0 and restarts >= _SQLITE_RESTARTS:
            raise _Restarted

    # SQLite cannot open long Windows paths, so build the copy near the top of the stage.
    copy = stage / "copy.sqlite3"
    _create(copy).close()
    try:
        with closing(sqlite3.connect(address + "?mode=ro", uri=True, timeout=15)) as live:
            wal = live.execute("PRAGMA journal_mode").fetchone() == ("wal",)
            with closing(sqlite3.connect(copy)) as saved:
                # A reader blocks writers unless the store uses WAL, so release the lock between steps.
                pages = -1 if wal else _SQLITE_PAGES
                try:
                    live.backup(saved, pages=pages, progress=check, sleep=0.05)
                except _Restarted:
                    # Every outside write starts the copy again. Finish in one pass instead.
                    pages, left = -1, None
                    live.backup(saved, pages=pages, progress=check, sleep=0.05)
                saved.execute("PRAGMA trusted_schema=OFF")
                saved.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
                if saved.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise BackupError("A database is damaged")
    except sqlite3.OperationalError as exc:
        if getattr(exc, "sqlite_errorname", "") in ("SQLITE_READONLY_ROLLBACK", "SQLITE_READONLY_RECOVERY"):
            raise BackupError("A program stopped while writing this database. "
                              "Open it once with the program that uses it, then back up again") from None
        raise
    _rename(copy, target)


def _open(path: Path):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    return open(os.open(path, flags), "rb")


def _read_file(path: Path, source: _Source) -> tuple[os.stat_result, bytes] | None:
    """Read one unchanged version of a small file, or the start of a larger one."""
    for attempt in range(_ATTEMPTS):
        if attempt:
            time.sleep(0.05 * attempt)
        try:
            before = path.lstat()
            # Windows refuses to replace an open file, so keep it open only for the read itself.
            with _open(path) as stream:
                opened = os.fstat(stream.fileno())
                raw = stream.read(_IN_MEMORY + 1)
            after = path.lstat()
        except FileNotFoundError:
            return None
        except PermissionError:
            # Windows refuses a read while another process replaces the file.
            if os.name != "nt" or attempt == _ATTEMPTS - 1:
                raise
            continue
        if raw.startswith(_SQLITE):
            unchanged = os.path.samestat(before, opened) and os.path.samestat(before, after)
        else:
            unchanged = _signature(before) == _signature(after) and os.path.samestat(before, opened) and (
                len(raw) == before.st_size or before.st_size > _IN_MEMORY)
        if unchanged:
            # A folder on the way can turn into a link after it was listed.
            if not source.includes(_real(path)):
                raise BackupError("A link leads outside this organization's records")
            return before, raw
    raise BackupError("A record kept changing while it was read")


def _store(path: Path, read: tuple[os.stat_result, bytes], target: Path, source: _Source, stage: Path) -> dict:
    """Write what was read to the backup and describe it."""
    before, raw = read
    database = raw.startswith(_SQLITE)
    _private(target.parent)
    if database:
        _copy_sqlite(path, target, stage)
    elif len(raw) <= _IN_MEMORY:
        with _create(target) as copy:
            copy.write(raw)
    else:
        with _open(path) as stream, _create(target) as copy:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise _Changed("A record was replaced while it was read")
            shutil.copyfileobj(stream, copy, 1 << 20)
    if database or len(raw) > _IN_MEMORY:
        # These were opened by path again, so confirm that it still leads to the same file.
        after = path.lstat()
        if not os.path.samestat(before, after) or not source.includes(_real(path)):
            raise _Changed("A record was replaced while it was read")
        if not database and _signature(before) != _signature(after):
            raise _Changed("A large record changed while it was read")
        size, checksum = _digest(target)
    else:
        size, checksum = len(raw), hashlib.sha256(raw).hexdigest()
    return {"path": source.label(path), "size": size, "sha256": checksum,
            "mtime_ns": before.st_mtime_ns, "kind": "sqlite" if database else "file"}


@contextmanager
def _waiting(lock, seconds: float | None = None) -> Iterator[None]:
    """Wait for a harness lock, but not forever. Other systems would block without a limit."""
    from .orgs import _TRY

    deadline = time.monotonic() + (_LOCK_SECONDS if seconds is None else seconds)
    while True:
        try:
            lock_now, _TRY.once = lock(), True
            try:
                lock_now.__enter__()
            finally:
                _TRY.once = False
            break
        except OSError as exc:
            if exc.errno not in (errno.EDEADLK, errno.EACCES, errno.EAGAIN):
                raise
            if time.monotonic() > deadline:
                raise BackupError("Another program kept this record locked") from None
            time.sleep(0.1)
    try:
        yield
    finally:
        lock_now.__exit__(None, None, None)


def _record_lock(top: Path, path: Path):
    """Return the harness's own lock for a file it rewrites in place, appends to or replaces."""
    from .orgs import _CreationLock

    for data in (top, top / "experiments" / "sessions"):
        plain = Path(str(data).removeprefix("\\\\?\\")) if not str(data).startswith("\\\\?\\UNC") else data
        if path == data / "role-runs.jsonl":
            return lambda: session_file_lock(plain, "role-runs-log")
        if path.parent == data / "role-sessions":
            return lambda: session_file_lock(plain, path.name)
    if path == top / "teams.yaml" and (control := path.parent / ".team-setup").is_dir():
        return lambda: _CreationLock(control / "lock")
    return nullcontext


def _belongs_to_database(path: Path) -> bool:
    if not path.name.endswith(_SQLITE_SIDECARS):
        return False
    try:
        with _open(path.with_name(path.name.rsplit("-", 1)[0])) as stream:
            return stream.read(len(_SQLITE)) == _SQLITE
    except FileNotFoundError:
        return False


@contextmanager
def _naming(path: Path, source: _Source) -> Iterator[None]:
    try:
        yield
    except (BackupError, OSError, sqlite3.Error) as exc:
        raise (_Changed if isinstance(exc, _Changed) else BackupError)(f"{source.label(path)}: {_reason(exc)}") from exc


def _copy_records(source: _Source, name: str, files: Path, stage: Path, skipped: list[dict],
                  left_out: dict | None) -> list[dict]:
    copied = []
    for path in _walk(source, name, skipped, left_out):
        with _naming(path, source):
            if _belongs_to_database(path):
                continue  # The database copy already includes these pages.
            target = files / source.label(path)
            for attempt in range(_ATTEMPTS):
                try:
                    # Hold each lock for one read only. Waiting writers fail after ten seconds on Windows.
                    with _waiting(_record_lock(source.data, path)):
                        read = _read_file(path, source)
                        large = read and len(read[1]) > _IN_MEMORY and not read[1].startswith(_SQLITE)
                        item = _store(path, read, target, source, stage) if large else None
                    if read:
                        copied.append(item or _store(path, read, target, source, stage))
                    break
                except (_Changed, FileNotFoundError):
                    target.unlink(missing_ok=True)
                    if attempt == _ATTEMPTS - 1:
                        raise
                    time.sleep(0.2 * (attempt + 1))
    return copied


def _copy_definitions(org: OrgPaths, source: _Source, files: Path, stage: Path, skipped: list[dict]) -> list[dict]:
    """Read definitions in short holds of the authoring lock, then confirm that they all still match."""
    from .authoring import _authoring_lock

    for _ in range(_ATTEMPTS):
        links: list[dict] = []
        copied, signatures, pending = [], {}, None
        while pending is None or pending:
            reads = []
            with _waiting(lambda: _authoring_lock(org)):
                started = time.monotonic()
                if pending is None:
                    pending = [path for name in DEFINITIONS for path in _walk(source, name, links)]
                while pending and time.monotonic() - started < _HOLD_SECONDS:
                    path = pending.pop()
                    with _naming(path, source):
                        if read := _read_file(path, source):
                            signatures[path] = _signature(read[0])
                            reads.append((path, read))
            for path, read in reads:
                try:
                    with _naming(path, source):
                        copied.append(_store(path, read, files / source.label(path), source, stage))
                except _Changed:
                    signatures.pop(path)  # Start again below.
                    (files / source.label(path)).unlink(missing_ok=True)
            if pending:
                time.sleep(1.2)  # Windows waits a second between tries for a lock. Let writers in.
        with _waiting(lambda: _authoring_lock(org)):
            now = {path: _signature(path.lstat()) for name in DEFINITIONS for path in _walk(source, name, [])}
        if now == signatures:
            skipped.extend(links)
            return copied
        for name in DEFINITIONS:
            if (files / name).is_dir():
                shutil.rmtree(files / name)
            else:
                (files / name).unlink(missing_ok=True)
    raise BackupError("Definitions kept changing during the backup")


# Manifest


def _write_manifest(folder: Path, manifest: dict) -> None:
    raw = _write_json(folder / "manifest.json", manifest)
    with _create(folder / "manifest.sha256") as stream:
        stream.write(hashlib.sha256(raw).hexdigest().encode() + b"\n")


def _safe_path(text) -> bool:
    if not isinstance(text, str) or not text or "\\" in text or "\0" in text:
        return False
    path = PurePosixPath(text)
    if path.is_absolute() or path.as_posix() != text or ".." in path.parts or path.parts[0] not in DEFINITIONS + RECORDS:
        return False
    return os.name != "nt" or not any(
        re.search(r'[:<>"|?*]', part) or part.endswith((".", " ")) or part.split(".")[0].casefold() in _DEVICES
        for part in path.parts)


def _load_manifest(folder: Path, org_id: str) -> dict:
    try:
        raw = (folder / "manifest.json").read_bytes()
        expected = (folder / "manifest.sha256").read_text(encoding="ascii").strip()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError
        manifest = json.loads(raw)
        if (manifest["tool"], manifest["schema"], manifest["org_id"], manifest["id"]) != (
                _TOOL, 1, org_id, folder.name.removeprefix(".partial-")):
            raise ValueError
        if datetime.fromisoformat(manifest["created_at"]).tzinfo is None or not isinstance(manifest["source"], str):
            raise ValueError
        for item in manifest["files"]:
            if (type(item["size"]) is not int or type(item["mtime_ns"]) is not int or not isinstance(item["sha256"], str)
                    or not isinstance(item["path"], str)):
                raise ValueError
        if (any(not isinstance(item["path"], str) or not isinstance(item["reason"], str) for item in manifest["skipped"])
                or not isinstance(manifest["folders"], list)):
            raise ValueError
        if (left_out := manifest.get("previews_left_out")) and any(type(left_out[key]) is not int for key in ("files", "bytes")):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise BackupError("The backup manifest is missing or damaged") from None
    paths = [item["path"] for item in manifest["files"]]
    if not all(map(_safe_path, [*paths, *manifest["folders"]])) or len(set(paths)) != len(paths):
        raise BackupError("The backup manifest lists an unsafe path")
    return manifest


def _problems(folder: Path, manifest: dict) -> list[str]:
    root = folder / "files"
    present, pending, problems = set(), [root], []
    while pending:
        path = pending.pop()
        if _is_link(path):
            problems.append(f"{path.relative_to(folder).as_posix()}: unexpected link")
        elif path.is_dir():
            pending.extend(path / child for child in os.listdir(path))
        elif path != root and not path.is_file():
            problems.append(f"{path.relative_to(folder).as_posix()}: not a regular file")
        elif path != root:
            present.add(path.relative_to(root).as_posix())
    expected = {item["path"]: item for item in manifest["files"]}
    problems += [f"{path}: missing" for path in expected.keys() - present]
    problems += [f"{path}: not in the manifest" for path in present - expected.keys()]
    for path in present & expected.keys():
        try:
            if _digest(root / path) != (expected[path]["size"], expected[path]["sha256"]):
                problems.append(f"{path}: contents changed")
        except OSError:
            problems.append(f"{path}: cannot be read")
    return sorted(problems)


# Operations


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _state(folder: Path) -> dict:
    try:
        state = json.loads((folder / "state.json").read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise BackupError("The backup status file cannot be read") from None
    if not isinstance(state, dict) or state.get("tool") != _TOOL:
        raise BackupError("This folder was not made by the backup tool")
    return state


def _publish(stage: Path, target: Path) -> None:
    if os.path.lexists(target):
        raise BackupError("The target already exists")
    _rename(stage, target)


def _discard(folder: Path) -> None:
    """Hide a backup before deleting it, so a partial deletion is never listed."""
    if folder.name.startswith("."):
        hidden = folder
    else:
        hidden = folder.with_name(".removing-" + folder.name)
        _rename(folder, hidden)
    shutil.rmtree(hidden)


def _clear_leftovers(folder: Path) -> None:
    for path in folder.iterdir():
        name = path.name.removeprefix(".partial-").removeprefix(".removing-")
        if path.name.startswith((".partial-", ".removing-")) and _ID.fullmatch(name) and not _is_link(path):
            _discard(path)


def list_backups(destination: Path, org_id: str) -> list[dict]:
    """List complete backups, oldest first. Folders without this tool's manifest are ignored."""
    folder, found = _folder(destination, org_id), []
    if folder.is_dir():
        for path in folder.iterdir():
            if _ID.fullmatch(path.name) and not _is_link(path) and path.is_dir():
                try:
                    manifest = _load_manifest(path, org_id)
                except BackupError:
                    continue
                found.append({"id": path.name, "created_at": manifest["created_at"], "files": len(manifest["files"]),
                              "records": _records(manifest["files"]), "source": manifest["source"],
                              "bytes": sum(item["size"] for item in manifest["files"]), **_left_out(manifest)})
    return sorted(found, key=lambda item: item["id"])


def _records(files: list[dict]) -> int:
    return sum(item["path"].startswith("data/") and item["path"] not in PLACEHOLDERS
               and not item["path"].startswith(_MEDIA + "/") for item in files)


def _left_out(manifest: dict) -> dict:
    """Say plainly that a backup has no saved previews. Older manifests never left any out."""
    found = manifest.get("previews_left_out")
    if not found:
        return {}
    return {"previews_left_out": {
        "files": found["files"], "bytes": found["bytes"],
        "note": "Saved images, video and samples were left out. Use --include-previews to back them up."}}


def status(destination: Path, org_id: str) -> dict:
    folder = _folder(destination, org_id)
    state, backups = _state(folder), list_backups(destination, org_id)
    unreadable = [] if not folder.is_dir() else sorted(
        path.name for path in folder.iterdir() if _ID.fullmatch(path.name) and path.name not in {item["id"] for item in backups})
    # A backup can be complete even if the tool stopped before it saved its status.
    newest = max(backups, key=lambda item: item["created_at"], default=None)
    success = {"at": newest["created_at"], "id": newest["id"]} if newest else state.get("last_success")
    left_out = {"previews_left_out": newest["previews_left_out"]} if newest and "previews_left_out" in newest else {}
    return {"org_id": org_id, **left_out, "last_success": success, "last_failure": state.get("last_failure"),
            "unfinished_since": state.get("started_at"), "backups": len(backups), "unreadable": unreadable}


def verify_backup(destination: Path, org_id: str, backup_id: str) -> list[str]:
    """Return every difference between a backup and its manifest."""
    folder = _backup_folder(destination, org_id, backup_id)
    try:
        return _problems(folder, _load_manifest(folder, org_id))
    except BackupError as exc:
        return [str(exc)]


@contextmanager
def _exclusive(folder: Path) -> Iterator[None]:
    """Refuse a second backup at once, so scheduled runs never queue behind a slow one."""
    path = folder / ".backup.lock"
    if _is_link(path):
        raise BackupError("The backup lock must not be a link")
    handle = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise BackupBusy("Another backup is running") from None
        yield
    finally:
        os.close(handle)


def record_failure(destination: Path, org_id: str, exc: BaseException, now: datetime | None = None) -> None:
    """Show a run that failed before it could start in `status`. Never create a backup folder for it."""
    try:
        folder = _folder(destination, org_id)
        if isinstance(exc, BackupBusy) or not _state(folder):
            return
        with _exclusive(folder):
            state = _state(folder)
            state["last_failure"] = {"at": _stamp(now or datetime.now(UTC)), "error": _reason(exc)}
            _write_json(folder / "state.json", state)
    except (OSError, ValueError):
        pass  # The command still reports the original failure.


def create_backup(org: OrgPaths, destination: Path, *, keep: int | None = None,
                  if_older_than: timedelta | None = None, now: datetime | None = None,
                  include_previews: bool = False) -> dict:
    """Back up one organization. The destination must be outside every checkout."""
    if keep is not None and keep < 1:
        raise BackupError("Keep at least one backup")
    destination = _absolute(destination, "backup")
    folder = _folder(destination, org.org_id)
    _outside_checkouts(destination, org)
    _outside_checkouts(destination / org.org_id, org)
    _private(folder)
    now = now or datetime.now(UTC)
    with _exclusive(folder):
        source = hashlib.sha256(str(_real(org.org_root)).encode()).hexdigest()
        state = _state(folder)
        earlier = list_backups(destination, org.org_id)
        if state.get("source", source) != source or any(item["source"] != source for item in earlier):
            raise BackupError("This folder holds backups from another checkout. Choose a different one")
        if started := state.get("started_at"):
            if not any(item["id"] == state.get("started_id") for item in earlier):
                state["last_failure"] = {"at": started, "error": "The backup was interrupted"}
            state["started_at"] = None
        _clear_leftovers(folder)  # Before any write, so a full disk can recover.
        if if_older_than is not None:
            ages = [(now - datetime.fromisoformat(item["created_at"]), item["id"]) for item in earlier]
            recent = [item for item in ages if timedelta(0) <= item[0] < if_older_than]
            if recent:
                if started:
                    _write_json(folder / "state.json", state)
                return {"created": False, "id": min(recent)[1], "reason": "A recent backup exists"}
        backup_id = f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"
        stage = folder / f".partial-{backup_id}"
        state |= {"tool": _TOOL, "source": source, "started_at": _stamp(now), "started_id": backup_id}
        try:
            _write_json(folder / "state.json", state)
            result = _build(org, stage, backup_id, now, source, include_previews)
            if not result["records"] and any(item["records"] for item in earlier):
                # A recreated checkout starts empty. Never let that look like a successful backup.
                raise BackupError("There are no records under data, but earlier backups have some. Check the checkout")
            _publish(stage, folder / backup_id)
        except BaseException as exc:
            shutil.rmtree(stage, ignore_errors=True)
            state |= {"last_failure": {"at": _stamp(now), "error": _reason(exc)}, "started_at": None}
            try:
                _write_json(folder / "state.json", state)
            except OSError:
                pass  # Report the original failure.
            raise
        removed, protected, problem = [], [], None
        try:
            state |= {"last_success": {"at": _stamp(now), "id": backup_id}, "started_at": None}
            _write_json(folder / "state.json", state)
            # The backup just checked always stays, whatever the dates of the others say.
            for item in earlier[:max(0, len(earlier) - (keep - 1))] if keep is not None else []:
                # A sharp drop can mean lost records, so leave the larger backup for the owner to review.
                if item["records"] > 2 * result["records"]:
                    protected.append(item["id"])
                else:
                    _discard(folder / item["id"])
                    removed.append(item["id"])
        except OSError as exc:
            problem = _reason(exc)  # The new backup is complete, so this is not a failed backup.
        return {"created": True, "id": backup_id, **result, "removed": removed, "kept_larger": protected,
                "cleanup_error": problem}


def _build(org: OrgPaths, stage: Path, backup_id: str, now: datetime, source: str, include_previews: bool) -> dict:
    origin, files, skipped = _Source.of(org), stage / "files", []
    _private(files)
    copied = _copy_definitions(org, origin, files, stage, skipped)
    left_out: dict = {}
    for name in RECORDS:
        copied += _copy_records(origin, name, files, stage, skipped, None if include_previews else left_out)
    # A file can turn into a folder during the backup. The copied file wins.
    taken = {item["path"] for item in copied}
    folders = [name for name in _empty_folders(origin)
               if name not in taken and taken.isdisjoint(parent.as_posix() for parent in PurePosixPath(name).parents)]
    manifest = {"tool": _TOOL, "schema": 1, "id": backup_id, "org_id": org.org_id, "source": source,
                "created_at": _stamp(now), "files": copied, "skipped": skipped, "folders": folders}
    if left_out.get("files"):
        manifest["previews_left_out"] = left_out
    _write_manifest(stage, manifest)
    if problems := _problems(stage, _load_manifest(stage, org.org_id)):
        raise BackupError(f"The new backup did not match its manifest: {problems[0]}")
    return {"files": len(copied), "records": _records(copied), "bytes": sum(item["size"] for item in copied), "skipped": skipped,
            **_left_out(manifest)}


def restore_backup(destination: Path, org_id: str, backup_id: str, target: Path) -> dict:
    """Restore to a new or empty folder. Existing records are never replaced."""
    folder = _backup_folder(destination, org_id, backup_id)
    target = _absolute(target, "restore")
    if checkout := _checkout(target):
        # An organization can return to the ignored orgs folder. Elsewhere, Git could publish the records.
        ignored = subprocess.run(["git", "-C", str(checkout), "check-ignore", "-q", "--", str(target)], capture_output=True)
        if ignored.returncode:
            raise BackupError("Restore outside Git checkouts, or to a folder that Git ignores")
    if _real(target).is_relative_to(_real(destination)):
        raise BackupError("Restore outside the backup folder")
    output = _io(target)
    if os.path.lexists(output) and (_is_link(output) or not output.is_dir() or os.listdir(output)):
        raise BackupError("Restore to a new or empty folder")
    manifest = _load_manifest(folder, org_id)
    if problems := _problems(folder, manifest):
        raise BackupError(f"The backup is damaged ({len(problems)} problems). First: {problems[0]}")
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".restoring-", dir=output.parent))
    try:
        for item in manifest["files"]:
            path = stage / item["path"]
            if os.path.lexists(path):
                raise BackupError(f"{item['path']}: two names in the backup are the same here")
            with (folder / "files" / item["path"]).open("rb") as source, _create(path) as copy:
                shutil.copyfileobj(source, copy)
            if _digest(path) != (item["size"], item["sha256"]):
                raise BackupError(f"{item['path']}: contents changed during the restore")
            os.utime(path, ns=(item["mtime_ns"], item["mtime_ns"]))
        for name in manifest["folders"]:
            _private(stage / name)
        if os.path.lexists(output):
            output.rmdir()  # Fails if anything was added meanwhile.
        _publish(stage, output)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return {"id": backup_id, "files": len(manifest["files"]), "skipped": manifest["skipped"], "restored_to": str(target),
            **_left_out(manifest)}


def main(argv: list[str] | None = None) -> int:
    import yaml
    from .org_context import resolve_org

    parser = argparse.ArgumentParser(description="Back up and restore one organization's private records.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("backup", "list", "status", "verify", "restore"):
        command = commands.add_parser(name)
        command.add_argument("--org", required=True)
        command.add_argument("--destination", type=Path, required=True, help="Absolute folder outside every checkout")
        if name == "backup":
            command.add_argument("--repo", type=Path, required=True, help="Checkout that holds the records")
            command.add_argument("--keep", type=int, help="Remove older complete backups beyond this number")
            command.add_argument("--if-older-than-hours", type=float, help="Do nothing if a newer backup exists")
            command.add_argument("--include-previews", action="store_true",
                                 help="Also back up saved images, video and samples, up to 500 MB")
        if name in ("verify", "restore"):
            command.add_argument("--backup", required=True)
        if name == "restore":
            command.add_argument("--to", type=Path, required=True, help="New or empty folder")
    args = parser.parse_args(argv)
    ok = True
    try:
        if args.command == "backup":
            hours = args.if_older_than_hours
            org = resolve_org(args.repo, args.org)
            result = create_backup(org, args.destination, keep=args.keep,
                                   if_older_than=None if hours is None else timedelta(hours=hours),
                                   include_previews=args.include_previews)
            result["source"] = str(org.org_root)
        elif args.command == "list":
            result = {"backups": list_backups(args.destination, args.org)}
        elif args.command == "status":
            result = status(args.destination, args.org)
        elif args.command == "verify":
            problems = verify_backup(args.destination, args.org, args.backup)
            ok, result = not problems, {"problems": problems}
        else:
            result = restore_backup(args.destination, args.org, args.backup, args.to)
    except (ValueError, OSError, OverflowError, sqlite3.Error, yaml.YAMLError) as exc:
        if args.command == "backup":
            record_failure(args.destination, args.org, exc)
        ok, result = False, {"error": _reason(exc)}
    print(json.dumps({"ok": ok, **result}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
