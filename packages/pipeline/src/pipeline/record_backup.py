"""Back up one organization's private records and definitions, and restore them to a new folder.

A backup is copied to a hidden folder, checked against its manifest and then renamed into
place, so an interrupted backup is never listed. Digests detect damage, not tampering.
"""

from __future__ import annotations

import argparse
from contextlib import closing, nullcontext
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import tempfile
import time

from .org_resolver import _DEVICES, OrgPaths, find_code_root, validate_slug
from .session_management import session_file_lock

DEFINITIONS = ("org.yaml", "knowledge", "evals")
RECORDS = ("data", "traces", "research")
_TOOL = "realityrode-record-backup"
_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{6}")
_SQLITE = b"SQLite format 3\0"
_SQLITE_SIDECARS = ("-wal", "-shm", "-journal")
_ATTEMPTS = 5
_SQLITE_SECONDS = 120


class BackupError(ValueError):
    """The backup or restore stopped before publishing anything."""


# Paths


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


def _included(root: Path, target: Path) -> bool:
    """Whether a resolved path belongs to this organization's backed-up folders."""
    return any(target == base or target.is_relative_to(base) for base in (_real(root) / name for name in DEFINITIONS + RECORDS))


def _outside_checkouts(folder: Path, org: OrgPaths | None = None) -> None:
    for path in {folder, _real(folder)}:
        for parent in (path, *path.parents):
            marker = parent / ".git"
            # Linked worktrees use a .git file. An empty .git folder is not a checkout.
            if marker.is_file() or os.path.lexists(marker / "HEAD"):
                raise BackupError("Choose a backup folder outside every Git checkout")
    if org is not None:
        for root in (org.code_root, org.org_root, org.target_repo_root):
            if _real(folder).is_relative_to(_real(root)):
                raise BackupError("Choose a backup folder outside the checkout and project")


def _folder(destination: Path, org_id: str) -> Path:
    destination = Path(destination)
    if not destination.is_absolute():
        raise BackupError("The backup folder must be an absolute path")
    folder = _io(destination / validate_slug(org_id))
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
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    _rename(Path(stream.name), path, replace=True)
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


def _signature(entry: os.stat_result) -> tuple:
    return entry.st_dev, entry.st_ino, entry.st_size, entry.st_mtime_ns


def _walk(root: Path, name: str, skipped: list[dict]) -> list[Path]:
    """List regular files under one top-level name without following links."""
    found, pending = [], [root / name]
    while pending:
        path = pending.pop()
        label = path.relative_to(root).as_posix()
        try:
            entry = path.lstat()
            if _is_link(path):
                if path == root / name or not _included(root, _real(path)):
                    raise BackupError(f"{label} is a link that leads outside this organization's records")
                skipped.append({"path": label, "reason": "link to a folder or file already included"})
            elif stat.S_ISDIR(entry.st_mode):
                pending.extend(path / child for child in os.listdir(path))
            elif not stat.S_ISREG(entry.st_mode):
                skipped.append({"path": label, "reason": "not a regular file"})
            elif not (path.name.endswith(".lock") and entry.st_size == 0):
                found.append(path)
        except FileNotFoundError:
            continue  # Records can be removed while the backup runs.
    return sorted(found)


def _copy_sqlite(source: Path, target: Path, stage: Path) -> None:
    plain = str(source).removeprefix("\\\\?\\")
    if plain.startswith("UNC\\"):
        plain = "\\\\" + plain[4:]
    deadline = time.monotonic() + _SQLITE_SECONDS

    def progress(*_) -> None:
        if time.monotonic() > deadline:
            raise BackupError("A database stayed busy for too long")

    # SQLite cannot open long Windows paths, so build the copy near the top of the stage.
    copy = stage / "copy.sqlite3"
    with closing(sqlite3.connect(Path(plain).as_uri() + "?mode=ro", uri=True, timeout=15)) as live:
        with closing(sqlite3.connect(copy)) as saved:
            live.backup(saved, progress=progress, sleep=0.05)
            if saved.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise BackupError("A database is damaged")
    _rename(copy, target)


def _copy_file(source: Path, target: Path, root: Path, stage: Path) -> dict | None:
    """Copy one unchanged version of a file and describe it, or return None if it is gone."""
    for attempt in range(_ATTEMPTS):
        if attempt:
            time.sleep(0.05 * attempt)
        try:
            before = source.lstat()
            with open(os.open(source, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)), "rb") as stream:
                if not os.path.samestat(before, os.fstat(stream.fileno())):
                    continue
                # A folder on the way can turn into a link after it was listed.
                if not _included(root, _real(source)):
                    raise BackupError("A link leads outside this organization's records")
                head = stream.read(len(_SQLITE))
                database = head == _SQLITE
                size, digest = len(head), hashlib.sha256(head)
                target.parent.mkdir(parents=True, exist_ok=True)
                if not database:
                    with target.open("wb") as copy:
                        copy.write(head)
                        while block := stream.read(1 << 20):
                            copy.write(block)
                            digest.update(block)
                            size += len(block)
            if database:
                _copy_sqlite(source, target, stage)
                size, checksum = _digest(target)
            elif _signature(source.lstat()) != _signature(before) or size != before.st_size:
                continue
            else:
                checksum = digest.hexdigest()
        except FileNotFoundError:
            target.unlink(missing_ok=True)
            return None
        except PermissionError:
            # Windows refuses a read while another process replaces the file.
            if os.name != "nt" or attempt == _ATTEMPTS - 1:
                raise
            continue
        return {"path": source.relative_to(root).as_posix(), "size": size, "sha256": checksum,
                "mtime_ns": before.st_mtime_ns, "kind": "sqlite" if database else "file"}
    raise BackupError("A record kept changing while it was read")


def _record_lock(root: Path, path: Path):
    """Use the harness's own lock for files it rewrites in place or appends to."""
    for data in (root / "data", root / "data" / "experiments" / "sessions"):
        plain = Path(str(data).removeprefix("\\\\?\\")) if not str(data).startswith("\\\\?\\UNC") else data
        if path == data / "role-runs.jsonl":
            return session_file_lock(plain, "role-runs-log")
        if path.parent == data / "role-sessions":
            return session_file_lock(plain, path.name)
    return nullcontext()


def _copy_records(root: Path, name: str, files: Path, stage: Path, skipped: list[dict]) -> list[dict]:
    copied = []
    for path in _walk(root, name, skipped):
        if path.name.endswith(_SQLITE_SIDECARS):
            owner = path.with_name(path.name.rsplit("-", 1)[0])
            try:
                with owner.open("rb") as stream:
                    if stream.read(len(_SQLITE)) == _SQLITE:
                        continue  # The database copy already includes these pages.
            except FileNotFoundError:
                pass
        label = path.relative_to(root).as_posix()
        try:
            # Hold each lock for one file only. Waiting writers fail after ten seconds on Windows.
            with _record_lock(root, path):
                item = _copy_file(path, files / path.relative_to(root), root, stage)
        except (BackupError, OSError, sqlite3.Error) as exc:
            reason = str(exc) if isinstance(exc, BackupError) else getattr(exc, "strerror", None) or type(exc).__name__
            raise BackupError(f"{label}: {reason}") from exc
        if item:
            copied.append(item)
    return copied


def _copy_definitions(org: OrgPaths, root: Path, files: Path, stage: Path, skipped: list[dict]) -> list[dict]:
    """Copy definitions without the authoring lock, then use it to confirm that they still match."""
    from .authoring import _authoring_lock

    def state() -> dict:
        return {str(path): _signature(path.lstat()) for name in DEFINITIONS for path in _walk(root, name, [])}

    for _ in range(_ATTEMPTS):
        links: list[dict] = []
        before = state()
        copied = [item for name in DEFINITIONS for item in _copy_records(root, name, files, stage, links)]
        with _authoring_lock(org):
            if state() == before:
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
    (folder / "manifest.sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n", encoding="ascii")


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
        datetime.fromisoformat(manifest["created_at"])
        for item in manifest["files"]:
            if type(item["size"]) is not int or type(item["mtime_ns"]) is not int or not isinstance(item["sha256"], str):
                raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise BackupError("The backup manifest is missing or damaged") from None
    paths = [item["path"] for item in manifest["files"]]
    if not all(map(_safe_path, paths)) or len(set(paths)) != len(paths):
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
                              "bytes": sum(item["size"] for item in manifest["files"])})
    return sorted(found, key=lambda item: item["id"])


def status(destination: Path, org_id: str) -> dict:
    folder = _folder(destination, org_id)
    state, backups = _state(folder), list_backups(destination, org_id)
    unreadable = [] if not folder.is_dir() else sorted(
        path.name for path in folder.iterdir() if _ID.fullmatch(path.name) and path.name not in {item["id"] for item in backups})
    return {"org_id": org_id, "last_success": state.get("last_success"), "last_failure": state.get("last_failure"),
            "unfinished_since": state.get("started_at"), "backups": len(backups), "unreadable": unreadable}


def verify_backup(destination: Path, org_id: str, backup_id: str) -> list[str]:
    """Return every difference between a backup and its manifest."""
    folder = _backup_folder(destination, org_id, backup_id)
    try:
        return _problems(folder, _load_manifest(folder, org_id))
    except BackupError as exc:
        return [str(exc)]


def create_backup(org: OrgPaths, destination: Path, *, keep: int | None = None,
                  if_older_than: timedelta | None = None, now: datetime | None = None) -> dict:
    """Back up one organization. The destination must be outside every checkout."""
    from .orgs import _CreationLock

    if keep is not None and keep < 1:
        raise BackupError("Keep at least one backup")
    folder = _folder(destination, org.org_id)
    _outside_checkouts(Path(destination), org)
    _outside_checkouts(Path(destination) / org.org_id, org)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        lock = _CreationLock(folder / ".backup.lock")
        lock.__enter__()
    except OSError:
        raise BackupError("Another backup is running") from None
    try:
        now = now or datetime.now(UTC)
        source = hashlib.sha256(str(_real(org.org_root)).encode()).hexdigest()
        state = _state(folder)
        if state.get("source", source) != source:
            raise BackupError("This folder holds backups from another checkout. Choose a different one")
        if if_older_than is not None:
            ages = [(now - datetime.fromisoformat(item["created_at"]), item["id"])
                    for item in list_backups(destination, org.org_id)]
            recent = [item for item in ages if timedelta(0) <= item[0] < if_older_than]
            if recent:
                return {"created": False, "id": min(recent)[1], "reason": "A recent backup exists"}
        if state.get("started_at"):
            state["last_failure"] = {"at": state["started_at"], "error": "The backup was interrupted"}
        state |= {"tool": _TOOL, "source": source, "started_at": _stamp(now)}
        _write_json(folder / "state.json", state)
        stage = None
        try:
            _clear_leftovers(folder)
            backup_id = f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"
            stage = folder / f".partial-{backup_id}"
            result = _build(org, stage, backup_id, now)
            _publish(stage, folder / backup_id)
        except BaseException as exc:
            state["last_failure"] = {"at": _stamp(now), "error": str(exc) or type(exc).__name__}
            state["started_at"] = None
            _write_json(folder / "state.json", state)
            if stage is not None and stage.exists():
                shutil.rmtree(stage, ignore_errors=True)
            raise
        state |= {"last_success": {"at": _stamp(now), "id": backup_id}, "started_at": None}
        _write_json(folder / "state.json", state)
        removed = []
        if keep is not None:
            # The backup just checked always stays, whatever the dates of the others say.
            older = [item["id"] for item in list_backups(destination, org.org_id) if item["id"] != backup_id]
            for old in older[:max(0, len(older) - (keep - 1))]:
                _discard(folder / old)
                removed.append(old)
        return {"created": True, "id": backup_id, **result, "removed": removed}
    finally:
        lock.__exit__(None, None, None)


def _build(org: OrgPaths, stage: Path, backup_id: str, now: datetime) -> dict:
    root, files, skipped = _io(org.org_root), stage / "files", []
    files.mkdir(mode=0o700, parents=True)
    copied = _copy_definitions(org, root, files, stage, skipped)
    for name in RECORDS:
        copied += _copy_records(root, name, files, stage, skipped)
    _write_manifest(stage, {"tool": _TOOL, "schema": 1, "id": backup_id, "org_id": org.org_id,
                            "created_at": _stamp(now), "files": copied, "skipped": skipped})
    if problems := _problems(stage, _load_manifest(stage, org.org_id)):
        raise BackupError(f"The new backup did not match its manifest: {problems[0]}")
    return {"files": len(copied), "bytes": sum(item["size"] for item in copied), "skipped": skipped}


def restore_backup(destination: Path, org_id: str, backup_id: str, target: Path) -> dict:
    """Restore to a new or empty folder. Existing records are never replaced."""
    folder = _backup_folder(destination, org_id, backup_id)
    target = Path(target)
    if not target.is_absolute():
        raise BackupError("The restore folder must be an absolute path")
    if _real(target).is_relative_to(_real(_folder(destination, org_id))):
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
            path.parent.mkdir(parents=True, exist_ok=True)
            with (folder / "files" / item["path"]).open("rb") as source, path.open("xb") as copy:
                shutil.copyfileobj(source, copy)
            if _digest(path) != (item["size"], item["sha256"]):
                raise BackupError(f"{item['path']}: contents changed during the restore")
            os.utime(path, ns=(item["mtime_ns"], item["mtime_ns"]))
        if os.path.lexists(output):
            output.rmdir()  # Fails if anything was added meanwhile.
        _publish(stage, output)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return {"id": backup_id, "files": len(manifest["files"]), "skipped": manifest["skipped"], "restored_to": str(target)}


def main(argv: list[str] | None = None) -> int:
    from .org_context import resolve_org

    parser = argparse.ArgumentParser(description="Back up and restore one organization's private records.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("backup", "list", "status", "verify", "restore"):
        command = commands.add_parser(name)
        command.add_argument("--org", required=True)
        command.add_argument("--destination", type=Path, required=True, help="Absolute folder outside every checkout")
        if name == "backup":
            command.add_argument("--repo", type=Path, help="Checkout that holds the records")
            command.add_argument("--keep", type=int, help="Remove older complete backups beyond this number")
            command.add_argument("--if-older-than-hours", type=float, help="Do nothing if a newer backup exists")
        if name in ("verify", "restore"):
            command.add_argument("--backup", required=True)
        if name == "restore":
            command.add_argument("--to", type=Path, required=True, help="New or empty folder")
    args = parser.parse_args(argv)
    ok = True
    try:
        if args.command == "backup":
            hours = args.if_older_than_hours
            result = create_backup(resolve_org(args.repo or find_code_root(), args.org), args.destination, keep=args.keep,
                                   if_older_than=None if hours is None else timedelta(hours=hours))
        elif args.command == "list":
            result = {"backups": list_backups(args.destination, args.org)}
        elif args.command == "status":
            result = status(args.destination, args.org)
        elif args.command == "verify":
            problems = verify_backup(args.destination, args.org, args.backup)
            ok, result = not problems, {"problems": problems}
        else:
            result = restore_backup(args.destination, args.org, args.backup, args.to)
    except (ValueError, OSError, OverflowError, sqlite3.Error) as exc:
        ok, result = False, {"error": str(exc)}
    print(json.dumps({"ok": ok, **result}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
