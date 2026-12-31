"""Move a checkout's live records to a folder outside every checkout.

The records are copied and checked next to the new folder, and published in one rename. The
checkout's setting is written last, so a move that stops early leaves the checkout as it was.
The original stays until the owner confirms its removal.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import ExitStack, closing
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys

from .git_attribution import _DATABASE as ATTRIBUTION
from .org_resolver import OrgPaths
from .record_backup import (_SQLITE, _SQLITE_SIDECARS, _belongs_to_database, _checkout, _copy_sqlite, _create, _digest, _io,
                            _is_link, _is_lock, _open, _private, _publish, _real, _reason, _signature, _stamp, _waiting, _write_json)
from .records_location import MARKER, POINTER, TOOL, read_marker, record_root, records_home

ORIGINAL = "original.json"
_PLACES = {"data": Path("default", "data"), "orgs": Path("orgs")}
_STAGE = re.compile(r"\.moving-[0-9a-f]{32}")
_RECENT = timedelta(hours=1)
_SESSIONS = ("role-sessions", "experiments/sessions/role-sessions")


class MoveError(ValueError):
    """Nothing was switched, and the original records are unchanged."""


def default_home() -> Path:
    return Path.home() / ".reality-rode" / "records"


def _root(repo: Path) -> Path:
    root = Path(repo).resolve()
    if not (root / "knowledge").is_dir() or os.path.lexists(root / "org.yaml"):
        raise MoveError("Choose a RealityRode checkout")
    return root


def _home(root: Path, home: Path) -> Path:
    if not Path(home).is_absolute():
        raise MoveError("The records folder must be an absolute path")
    if _is_link(Path(os.path.abspath(home))):
        raise MoveError("The records folder must not be a link")
    home = Path(os.path.abspath(home)).resolve()
    if _checkout(home) or _real(home).is_relative_to(_real(root)) or _real(root).is_relative_to(_real(home)):
        raise MoveError("Choose a records folder outside every Git checkout")
    return home


def _leftover(path: Path, size: int) -> bool:
    """Lock files and SQLite helper files hold no records."""
    return (size == 0 and (_is_lock(path) or path.name.endswith(_SQLITE_SIDECARS)) or
            path.name.endswith("-shm") and _belongs_to_database(path))


def _tracked(root: Path) -> set[str]:
    if not os.path.lexists(root / ".git"):
        return set()
    result = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", *_PLACES], capture_output=True, check=False)
    if result.returncode:
        raise MoveError("Git could not list the tracked files in this checkout")
    return {name for name in os.fsdecode(result.stdout).split("\0") if name}


def _walk(root: Path) -> Iterator[tuple[Path, str, os.stat_result]]:
    """List folders and files that would move. Refuse anything a copy would change the meaning of."""
    pending = [_io(root) / name for name in _PLACES]
    while pending:
        path = pending.pop()
        label = path.relative_to(_io(root)).as_posix()
        try:
            entry = path.lstat()
            if _is_link(path):
                raise MoveError(f"{label} is a link. Replace it with a real folder or file first")
            if stat.S_ISDIR(entry.st_mode):
                pending.extend(path / name for name in os.listdir(path))
            elif not stat.S_ISREG(entry.st_mode):
                raise MoveError(f"{label} is not a regular file")
            elif entry.st_nlink > 1 and "/.git/objects/" not in label:
                raise MoveError(f"{label} is a hard link. Replace it with a separate copy first")
        except FileNotFoundError:
            continue
        yield path, label, entry


def _inventory(root: Path) -> dict[str, list[int]]:
    return {label: [entry.st_size, entry.st_mtime_ns] for path, label, entry in _walk(root)
            if stat.S_ISREG(entry.st_mode) and not _leftover(path, entry.st_size)}


def _organizations(root: Path) -> list[OrgPaths]:
    from .org_context import resolve_org
    from .orgs import list_orgs

    found = []
    for item in list_orgs(root):
        if not item.get("valid", True):
            raise MoveError(f"Repair or remove the organization {item['id']} first")
        found.append(resolve_org(root, item["id"]))
    return found


def _check_quiet(orgs: list[OrgPaths], now: datetime) -> int:
    """Refuse a move while work is running. Return how many idle sessions will move."""
    from .run_management import ACTIVE, _store_path
    from .session_management import _is_ended

    idle = 0
    for org in orgs:
        store = _store_path(org)
        if store.exists():
            with closing(sqlite3.connect(store.as_uri() + "?mode=ro", uri=True)) as db:
                for (encoded,) in db.execute("SELECT state FROM runs"):
                    run = json.loads(encoded)
                    if run["status"] in ACTIVE and not run.get("revoked"):
                        raise MoveError(f"Finish or cancel the managed runs in {org.org_id} first")
        for folder in _SESSIONS:
            for path in _io(org.data_dir / folder).glob("*.json"):
                try:
                    state = json.loads(path.read_bytes())
                    ended = isinstance(state, dict) and _is_ended(state)
                except ValueError:
                    ended = False
                if ended:
                    continue
                if now.timestamp() - path.stat().st_mtime < _RECENT.total_seconds():
                    raise MoveError(f"Sessions in {org.org_id} were active in the last hour. Finish them or wait")
                idle += 1
        # These sessions keep a folder each, with a state file and pending actions.
        for app, name in (("Claude Code", "claude-sessions"), ("Codex", "codex-sessions"), ("OpenCode", "opencode-sessions"),
                          ("Grok Build", "grok-sessions")):
            if any(now.timestamp() - path.stat().st_mtime < _RECENT.total_seconds()
                   for pattern in ("*/state.json", "*/actions/*") for path in _io(org.data_dir / name).glob(pattern)):
                raise MoveError(f"{app} sessions in {org.org_id} were active in the last hour. Finish them or wait")
    return idle


def _moved_from(home: Path, root: Path) -> dict | None:
    """Return the file list of a move from this checkout to this folder."""
    try:
        listed = json.loads((home / ORIGINAL).read_bytes())
        if listed["tool"] == TOOL and isinstance(listed["files"], dict) and _real(Path(listed["root"])) == _real(root):
            return listed["files"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _check(root: Path, home: Path, now: datetime) -> tuple[list[OrgPaths], int]:
    if os.path.lexists(root / POINTER):
        raise MoveError("This checkout already keeps its records outside")
    if _moved_from(home, root):
        raise MoveError(f"{home} holds records that were moved from this checkout, and it can have newer ones. "
                        "To use it again, run `use` with this folder. Do not delete it before you have checked it")
    if os.path.lexists(home) and (not home.is_dir() or os.listdir(home)):
        raise MoveError("Choose a new or empty records folder")
    orgs = _organizations(root)
    for org in orgs:
        if any(_real(org.target_repo_root).is_relative_to(_real(root / name)) for name in _PLACES):
            raise MoveError(f"The project of {org.org_id} is inside the records. Move the project out first")
    return orgs, _check_quiet(orgs, now)


def _token(*parts: object) -> str:
    return hashlib.sha256(json.dumps([str(part) for part in parts]).encode()).hexdigest()[:12]


def _move_token(root: Path, home: Path, orgs: list[OrgPaths]) -> str:
    return _token("move", _real(root), _real(home), *(org.org_id for org in orgs))


def preview(repo: Path, home: Path, *, now: datetime | None = None) -> dict:
    """Describe a move without changing any record."""
    root = _root(repo)
    home = _home(root, home)
    orgs, idle = _check(root, home, now or datetime.now(UTC))
    files = _inventory(root)
    size = sum(item[0] for item in files.values())
    parent = next(path for path in (home, *home.parents) if path.is_dir())
    free = shutil.disk_usage(parent).free
    if free < size * 1.1:
        raise MoveError(f"The new location needs {size} bytes and has {free}")
    leftovers = [] if not home.parent.is_dir() else sorted(p.name for p in home.parent.iterdir() if _STAGE.fullmatch(p.name))
    return {"from": str(root), "to": str(home), "organizations": [org.org_id for org in orgs], "files": len(files),
            "bytes": size, "idle_sessions": idle, "unfinished_copies": leftovers, "confirm": _move_token(root, home, orgs)}


def _copy_file(path: Path, entry: os.stat_result, target: Path, stage: Path) -> None:
    with _open(path) as stream:
        database = stream.read(len(_SQLITE)) == _SQLITE
        if not database:
            stream.seek(0)
            digest = hashlib.sha256()
            with _create(target) as copy:
                while block := stream.read(1 << 20):
                    digest.update(block)
                    copy.write(block)
                copy.flush()
                os.fsync(copy.fileno())  # A power cut after the switch must not leave empty copies.
    if database:
        _copy_sqlite(path, target, stage)
    elif _digest(target)[1] != digest.hexdigest():
        raise MoveError(f"{path.name}: the copy did not match")
    if _signature(entry) != _signature(path.lstat()):
        raise MoveError("Records changed during the copy. Stop the dashboard and agents, then try again")
    shutil.copystat(path, target)


def _copy(root: Path, stage: Path) -> dict[str, list[int]]:
    copied = {}
    for path, label, entry in _walk(root):
        top, *rest = label.split("/")
        target = stage.joinpath(_PLACES[top], *rest)
        try:
            if stat.S_ISDIR(entry.st_mode):
                _private(target)
            elif not _leftover(path, entry.st_size):
                copied[label] = [entry.st_size, entry.st_mtime_ns]
                if not _belongs_to_database(path):  # The database copy already includes these pages.
                    _copy_file(path, entry, target, stage)
        except (OSError, sqlite3.Error) as exc:
            raise MoveError(f"{label}: {_reason(exc)}") from exc
    return copied


def _sync_folders(*folders: Path) -> None:
    """Linux needs this for new names to survive a power cut. Windows records them itself."""
    if os.name == "nt":
        return
    for folder in folders:
        handle = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)


def _convert_attribution(root: Path, stage: Path, home: Path) -> dict:
    """Edit history names its data folder. Point the copied rows at the new one."""
    converted = other = 0
    for top, place in _PLACES.items():
        for path in (stage / place).rglob(ATTRIBUTION):
            inside = path.parent.relative_to(stage / place)
            old, new = _real(root / top / inside), str(home / place / inside)
            with closing(sqlite3.connect(str(path).removeprefix("\\\\?\\"))) as db, db:
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='path_writes'").fetchone():
                    continue
                for name, count in db.execute("SELECT data_dir, count(*) FROM path_writes GROUP BY data_dir").fetchall():
                    if _real(Path(name)) == old:
                        db.execute("UPDATE path_writes SET data_dir=? WHERE data_dir=?", (new, name))
                        converted += count
                    else:
                        other += count
    return {"edit_records_converted": converted, "edit_records_from_elsewhere": other}


def move(repo: Path, home: Path, confirm: str, *, now: datetime | None = None) -> dict:
    """Copy every organization's records, check them, then switch the checkout. Keep the original."""
    from .authoring import _authoring_lock
    from .orgs import _CreationLock
    from .session_management import direct_session_lock

    now = now or datetime.now(UTC)
    plan = preview(repo, home, now=now)
    if confirm != plan["confirm"]:
        raise MoveError("Preview this move again and confirm it with the new code")
    root, home, home_id = _root(repo), _home(_root(repo), home), secrets.token_hex(16)
    _private(home.parent)
    if home.parent.resolve() != home.parent:
        raise MoveError("The records folder must not be a link")
    stage, pointer, published, switched = _io(home.parent) / f".moving-{home_id}", root / POINTER, False, False
    try:
        stage.mkdir(mode=0o700)
        for place in _PLACES.values():
            _private(stage / place)
        copied = _copy(root, stage)
        converted = _convert_attribution(root, stage, home)
        _write_json(stage / MARKER, {"tool": TOOL, "schema": 1, "id": home_id})
        _write_json(stage / ORIGINAL, {"tool": TOOL, "schema": 1, "root": str(root), "moved_at": _stamp(now), "files": copied})
        with ExitStack() as locks:
            orgs = _organizations(root)
            for org in orgs:
                locks.enter_context(_waiting(lambda org=org: direct_session_lock(org.data_dir)))
                if (control := org.data_dir / ".team-setup").is_dir():
                    locks.enter_context(_waiting(lambda path=control / "lock": _CreationLock(path)))
                locks.enter_context(_waiting(lambda org=org: _authoring_lock(org)))
                for name in ("project-board", "previews"):
                    if (folder := org.data_dir / name).is_dir():
                        locks.enter_context(_waiting(lambda path=folder / ".lock": _CreationLock(path)))
            orgs, _ = _check(root, home, now)
            if confirm != _move_token(root, home, orgs) or _inventory(root) != copied:
                raise MoveError("Records changed during the copy. Stop the dashboard and agents, then try again")
            if os.path.lexists(home):
                home.rmdir()  # Fails if anything was added meanwhile.
            _sync_folders(*(Path(folder) for folder, _, _ in os.walk(stage)))
            _publish(stage, _io(home))
            published = True
            _sync_folders(home.parent)
            _write_json(pointer, {"tool": TOOL, "schema": 1, "id": home_id, "home": str(home)})
            switched = True
            _sync_folders(root)
            _confirm_switch(root, home, orgs)
    except BaseException:
        # Once the setting exists, other programs can write to the new folder, so never delete it.
        if not switched and not os.path.lexists(pointer):
            _remove_tree(_io(home) if published else stage)
        raise
    try:
        late = _changed(copied, _inventory(root))
    except (OSError, MoveError):
        late = None  # The records already moved. `status` tries again.
    return {"moved": True, "from": str(root), "to": str(home), "organizations": plan["organizations"], "files": len(copied),
            **converted, "original_kept": True, "changed_in_original": late}


def _changed(before: dict, after: dict) -> list[str]:
    """List originals that a program still wrote to. The records folder does not have those changes."""
    return sorted(label for label, item in after.items() if before.get(label) != item)


def _confirm_switch(root: Path, home: Path, before: list[OrgPaths]) -> None:
    """Check that every organization resolves to its copy. Otherwise return to the original and keep the copy."""
    try:
        after = _organizations(root)
        same = [(org.org_id, org.target_repo_root) for org in after] == [(org.org_id, org.target_repo_root) for org in before]
        if same and all(org.data_dir.is_relative_to(home) for org in after):
            return
        problem = "the organizations did not match"
    except (OSError, ValueError) as exc:
        problem = _reason(exc)
    (root / POINTER).unlink(missing_ok=True)
    raise MoveError(f"The checkout uses its original records again, because {problem}. The copy is still in {home}")


def _remove_tree(folder: Path) -> None:
    def retry(function, path, _error):
        try:
            os.chmod(path, stat.S_IWRITE)  # Git objects are read-only.
            function(path)
        except OSError:
            pass  # `preview` lists what is left.

    if folder.is_dir():
        shutil.rmtree(folder, onexc=retry)


def use(repo: Path, home: Path) -> dict:
    """Let another checkout share records that were already moved."""
    root = _root(repo)
    home = _home(root, home)
    if os.path.lexists(root / POINTER):
        raise MoveError("This checkout already keeps its records outside")
    marker = read_marker(home)
    if _own(root):
        raise MoveError("This checkout has its own records, and they would be hidden. Back them up and set them aside first")
    _write_json(root / POINTER, {"tool": TOOL, "schema": 1, "id": marker["id"], "home": str(home)})
    try:
        if _own(root):
            raise MoveError("A program wrote records to this checkout just now. Stop it and try again")
    except BaseException:
        (root / POINTER).unlink(missing_ok=True)
        raise
    return {"using": str(home)}


def _original(root: Path) -> tuple[Path, dict, dict]:
    """Return the records folder, the files listed at the move and the files in the checkout now."""
    home = records_home(root)
    if home is None:
        raise MoveError("This checkout keeps its own records")
    listed = _moved_from(home, root)
    if listed is None:
        raise MoveError("These records were not moved from this checkout")
    return home, listed, _own(root)


def _own(root: Path) -> dict:
    tracked = _tracked(root)
    return {label: item for label, item in _inventory(root).items() if label not in tracked}


def _owner(label: str) -> str:
    return "/".join(label.split("/")[:2]) if label.startswith("orgs/") else "data"


def _placed(home: Path, label: str) -> Path:
    top, *rest = label.split("/")
    return _io(home / _PLACES[top]).joinpath(*rest)


def _absent(home: Path, labels: dict) -> tuple[list[str], list[str]]:
    absent, kept = [], []
    for label in labels:
        if label.endswith(_SQLITE_SIDECARS):
            continue  # The database copy already includes these pages.
        (kept if _placed(home, label).is_file() else absent).append(label)
    return absent, kept


def _tables(path: Path) -> dict[str, int]:
    """Check a database and count the rows of each table."""
    with closing(sqlite3.connect(Path(str(path).removeprefix("\\\\?\\")).as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError("quick_check failed")
        names = [name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {name: db.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0] for name in names}


def _starts_with(copy: Path, original: Path) -> bool:
    with _open(copy) as new, _open(original) as old:
        while block := old.read(1 << 20):
            if new.read(len(block)) != block:
                return False
    return True


def _is_json(path: Path) -> bool:
    try:
        json.loads(path.read_bytes())
    except ValueError:
        return False
    return True


def _damaged(label: str, original: Path, copy: Path) -> bool:
    """Return whether a moved file is no longer a good replacement for its original."""
    with _open(original) as stream:
        database = stream.read(len(_SQLITE)) == _SQLITE
    if database:
        with _open(copy) as stream:
            if stream.read(len(_SQLITE)) != _SQLITE:
                return True
        try:
            before, after = _tables(original), _tables(copy)
        except sqlite3.DatabaseError as exc:
            if getattr(exc, "sqlite_errorcode", 0) & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise MoveError(f"{copy.name} is in use. Stop the program that uses it and try again") from None
            return True
        # Losing most of a table means that something recreated it. Reviews empty manual_examples as they go.
        return any(name not in after or name != "manual_examples" and after[name] * 2 < count
                   for name, count in before.items())
    # Programs only add lines to these logs. People can edit the ones in evals/ and knowledge/.
    if original.suffix == ".jsonl" and {"data", "traces"} & set(label.split("/")):
        return not _starts_with(copy, original)
    before, after = original.stat(), copy.stat()
    # The copy keeps the original's time, so an equal time means that nothing has rewritten it. Some drives round it.
    age = abs(before.st_mtime_ns - after.st_mtime_ns)
    if not age or age < 2_000_000_000 and before.st_size == after.st_size:
        return _digest(original)[1] != _digest(copy)[1]
    return bool(before.st_size and not after.st_size) or original.suffix == ".json" and not _is_json(copy) and _is_json(original)


def remove_original(repo: Path, confirm: str | None = None) -> dict:
    """Delete the checkout's old copy after a move. Refuse if anything in it changed since."""
    root = _root(repo)
    home, listed, present = _original(root)
    changed = _changed(listed, present)
    if changed:
        raise MoveError(f"{len(changed)} original files changed after the move, so nothing was removed. First: {changed[0]}")
    absent, kept = _absent(home, present)
    # Definitions and records can be removed after a move, but a whole organization should still be there.
    if gone := sorted({_owner(label) for label in absent} - {_owner(label) for label in kept}):
        raise MoveError(f"The records folder has nothing left from {gone[0]}, so nothing was removed. Check it first")
    if damaged := sorted(label for label in kept if _damaged(label, _io(root / label), _placed(home, label))):
        raise MoveError(f"{len(damaged)} files in the records folder look damaged, so nothing was removed. First: {damaged[0]}")
    token = _token("remove", _real(root), _real(home), len(present), len(absent))
    if confirm is None:
        return {"removed": False, "from": str(root), "files": len(present), "not_in_records_folder": len(absent),
                "permanent": True, "confirm": token}
    if confirm != token:
        raise MoveError("Preview the removal again and confirm it with the new code")
    tracked = _tracked(root)
    folders = []
    for path, label, entry in list(_walk(root)):
        if stat.S_ISDIR(entry.st_mode):
            folders.append(path)
        elif label not in tracked and (label in present or _leftover(path, entry.st_size)):
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            path.unlink(missing_ok=True)
    for path in sorted(folders, key=lambda item: len(item.parts), reverse=True):
        if not os.listdir(path):
            path.rmdir()
    return {"removed": True, "files": len(present)}


def status(repo: Path) -> dict:
    root = _root(repo)
    home = records_home(root)
    if home is None:
        # Git's clean commands can remove the setting. The records are then safe but not in use.
        moved = default_home() if _moved_from(default_home(), root) is not None else None
        return {"records": str(root), "outside": False, **({"not_in_use": str(moved)} if moved else {})}
    result = {"records": str(record_root(root)), "home": str(home), "outside": True}
    listed = _moved_from(home, root)
    try:
        present = _own(root)
    except (OSError, MoveError) as exc:
        return {**result, "original_kept": None, "changed_in_original": None, "original_error": _reason(exc)}
    return {**result, "original_kept": listed is not None and bool(present),
            "changed_in_original": _changed(listed or {}, present)}


def main(argv: list[str] | None = None) -> int:
    import yaml

    parser = argparse.ArgumentParser(description="Keep live records outside the checkout.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "preview", "move", "use", "remove-original"):
        command = commands.add_parser(name)
        command.add_argument("--repo", type=Path, required=True, help="Checkout that holds or uses the records")
        if name in ("preview", "move", "use"):
            command.add_argument("--to", type=Path, default=default_home(), help="Records folder (default: %(default)s)")
        if name in ("move", "remove-original"):
            command.add_argument("--confirm", required=name == "move", help="Code from the preview")
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            result = status(args.repo)
        elif args.command == "preview":
            result = preview(args.repo, args.to)
        elif args.command == "move":
            result = move(args.repo, args.to, args.confirm)
        elif args.command == "use":
            result = use(args.repo, args.to)
        else:
            result = remove_original(args.repo, args.confirm)
    except (ValueError, OSError, sqlite3.Error, yaml.YAMLError) as exc:
        print(json.dumps({"ok": False, "error": _reason(exc)}, indent=2))
        return 1
    print(json.dumps({"ok": True, **result}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
