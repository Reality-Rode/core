"""Back up and restore synthetic organizations. Never point these tests at real records."""
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest

from pipeline import project_board, record_backup, session_hook
from pipeline.org_context import resolve_org
from pipeline.record_backup import BackupError, create_backup, list_backups, main, restore_backup, status, verify_backup

START = datetime(2026, 1, 1, tzinfo=UTC)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def database(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE notes (value TEXT)")
        db.execute("INSERT INTO notes VALUES (?)", (value,))


def values(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as db:
        return [row[0] for row in db.execute("SELECT value FROM notes")]


def fill(root: Path, name: str) -> None:
    write(root / "knowledge" / "roles" / "role-tester.md", f"{name} role")
    write(root / "evals" / "cases" / "case.yaml", f"{name} case")
    write(root / "data" / "role-sessions" / "one.json", json.dumps({"owner": name}))
    write(root / "data" / "role-edits" / "one.json", json.dumps({"edit": name}))
    write(root / "data" / "role-runs.jsonl", json.dumps({"run": name}) + "\n")
    write(root / "traces" / "trace.jsonl", json.dumps({"trace": name}) + "\n")
    database(root / "data" / "workflow-v2.sqlite3", name)


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "checkout"
    fill(root, "default")
    write(root / "pyproject.toml", "")
    for name in ("alpha", "beta"):
        org = root / "orgs" / name
        fill(org, name)
        write(org / "org.yaml", f"id: {name}\nname: {name.title()}\n")
    return root


@pytest.fixture
def store(tmp_path):
    return tmp_path / "backups"


def contents(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def junction(link: Path, target: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def test_organizations_stay_separate(checkout, store, tmp_path):
    ids = {name: create_backup(resolve_org(checkout, name), store)["id"] for name in ("default", "alpha", "beta")}
    for name, backup in ids.items():
        target = tmp_path / "restored" / name
        restore_backup(store, name, backup, target)
        assert json.loads((target / "data/role-sessions/one.json").read_text()) == {"owner": name}
        assert json.loads((target / "data/role-edits/one.json").read_text()) == {"edit": name}
        assert values(target / "data/workflow-v2.sqlite3") == [name]
        assert (target / "knowledge/roles/role-tester.md").read_text() == f"{name} role"
        assert (target / "org.yaml").exists() == (name != "default")
        assert not (target / "orgs").exists()
        others = {"default", "alpha", "beta"} - {name}
        for path, raw in contents(target).items():
            assert not any(other.encode() in raw for other in others), path
    with pytest.raises(BackupError):
        restore_backup(store, "alpha", ids["beta"], tmp_path / "wrong")


def test_restored_named_organization_can_be_used_in_a_new_checkout(checkout, store, tmp_path):
    backup = create_backup(resolve_org(checkout, "alpha"), store)["id"]
    fresh = tmp_path / "fresh"
    (fresh / "orgs").mkdir(parents=True)
    restore_backup(store, "alpha", backup, fresh / "orgs" / "alpha")
    assert resolve_org(fresh, "alpha").manifest.name == "Alpha"


WRITER = """
import json, sqlite3, sys, time
from pathlib import Path
from pipeline import session_hook
from pipeline.session_management import session_file_lock

data = Path(sys.argv[1])
db = sqlite3.connect(data / "busy.sqlite3", timeout=30)
db.execute(f"PRAGMA journal_mode={sys.argv[2]}")
db.execute("CREATE TABLE entries (side TEXT, number INTEGER)")
db.commit()
number = 0
while True:
    number += 1
    with db:
        db.execute("INSERT INTO entries VALUES ('left', ?)", (number,))
        db.execute("INSERT INTO entries VALUES ('right', ?)", (number,))
    with session_file_lock(data, "busy.json"):
        path = data / "role-sessions" / "busy.json"
        with path.open("w", encoding="utf-8") as stream:
            stream.write('{"number": %d, "padding": "' % number)
            stream.flush()
            time.sleep(0.002)
            stream.write("x" * 5000 + '"}')
    session_hook._append_run(data, {"number": number, "padding": "y" * 500})
    draft = data / "drafts" / "state.json"
    draft.parent.mkdir(exist_ok=True)
    draft.with_name("next").write_text(json.dumps({"number": number}))
    while True:
        try:
            draft.with_name("next").replace(draft)
            break
        except PermissionError:
            time.sleep(0.001)
    if number == 5:
        print("ready", flush=True)
"""


@pytest.mark.parametrize("mode", ["DELETE", "WAL"])
def test_backup_during_active_writes_is_consistent(checkout, store, tmp_path, mode):
    data = checkout / "data"
    writer = subprocess.Popen([sys.executable, "-B", "-c", WRITER, str(data), mode],
                              stdout=subprocess.PIPE, text=True, env=environment())
    try:
        assert writer.stdout.readline().strip() == "ready"
        ids = [create_backup(resolve_org(checkout), store)["id"] for _ in range(4)]
        assert writer.poll() is None, "the backup must not break the writer"
    finally:
        writer.kill()
        writer.wait()
        writer.stdout.close()
    counts = []
    for number, backup in enumerate(ids):
        target = tmp_path / f"restored-{number}"
        restore_backup(store, "default", backup, target)
        with closing(sqlite3.connect(target / "data/busy.sqlite3")) as db:
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            sides = dict(db.execute("SELECT side, COUNT(*) FROM entries GROUP BY side"))
        assert sides["left"] == sides["right"] > 0
        counts.append(sides["left"])
        assert len(json.loads((target / "data/role-sessions/busy.json").read_text())["padding"]) == 5000
        assert json.loads((target / "data/drafts/state.json").read_text())["number"] > 0
        runs = (target / "data/role-runs.jsonl").read_text().splitlines()
        assert len([json.loads(row) for row in runs]) > 1
        assert not list(target.rglob("*-wal")) + list(target.rglob("*-shm")) + list(target.rglob("*-journal"))
    assert counts[-1] > counts[0], "the writer should have kept writing"


def test_a_file_replaced_while_it_is_opened_is_read_again(checkout, store, tmp_path, monkeypatch):
    record, original, calls = checkout / "data" / "draft.json", os.open, []
    record.write_text("old")

    def replaced(path, *args, **kwargs):
        if Path(path).name == record.name and not calls:
            calls.append(1)
            write(checkout / "next.json", "new")
            (checkout / "next.json").replace(record)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(record_backup.os, "open", replaced)
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    assert calls and (tmp_path / "restored/data/draft.json").read_text() == "new"


def environment() -> dict:
    return {**os.environ, "PYTHONPATH": os.pathsep.join(path for path in sys.path if path)}


@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError("disk full")])
def test_failed_backup_is_reported_and_never_listed(checkout, store, monkeypatch, error):
    first = create_backup(resolve_org(checkout), store, now=START)["id"]

    def stop(*_):
        raise error

    monkeypatch.setattr(record_backup, "_publish", stop)
    with pytest.raises((KeyboardInterrupt, OSError)):
        create_backup(resolve_org(checkout), store, now=START + timedelta(hours=1))
    report = status(store, "default")
    assert [item["id"] for item in list_backups(store, "default")] == [first]
    assert report["last_success"]["id"] == first
    assert report["last_failure"]["at"] == "2026-01-01T01:00:00Z"
    assert not list((store / "default").glob(".partial-*"))


def test_killed_backup_is_reported_and_cleaned_up(checkout, store):
    # Both start in the same second.
    first = create_backup(resolve_org(checkout), store, now=START)["id"]
    script = textwrap.dedent("""
        import os, sys
        from datetime import UTC, datetime
        from pathlib import Path
        from pipeline import record_backup
        from pipeline.org_context import resolve_org
        record_backup._publish = lambda *_: os._exit(9)
        record_backup.create_backup(resolve_org(Path(sys.argv[1])), Path(sys.argv[2]), now=datetime(2026, 1, 1, tzinfo=UTC))
    """)
    done = subprocess.run([sys.executable, "-B", "-c", script, str(checkout), str(store)], env=environment())
    assert done.returncode == 9
    assert list((store / "default").glob(".partial-*"))
    assert [item["id"] for item in list_backups(store, "default")] == [first]
    assert status(store, "default")["unfinished_since"]
    create_backup(resolve_org(checkout), store)
    report = status(store, "default")
    assert report["unfinished_since"] is None
    assert "interrupted" in report["last_failure"]["error"]
    assert not list((store / "default").glob(".partial-*"))
    assert len(list_backups(store, "default")) == 2


@pytest.mark.parametrize("damage", ["change", "remove", "add", "manifest"])
def test_damaged_backup_is_not_restored(checkout, store, tmp_path, damage):
    backup = create_backup(resolve_org(checkout), store)["id"]
    assert verify_backup(store, "default", backup) == []
    folder = store / "default" / backup
    record = folder / "files" / "data" / "role-sessions" / "one.json"
    if damage == "change":
        record.write_bytes(record.read_bytes().replace(b"default", b"defaulT"))
    elif damage == "remove":
        record.unlink()
    elif damage == "add":
        write(record.with_name("extra.json"), "{}")
    else:
        manifest = folder / "manifest.json"
        manifest.write_bytes(manifest.read_bytes().replace(b"role-tester", b"role-taster"))
    assert verify_backup(store, "default", backup)
    target = tmp_path / "restored"
    with pytest.raises(BackupError):
        restore_backup(store, "default", backup, target)
    assert not target.exists()
    assert not list(tmp_path.glob(".restoring-*"))


def test_restore_after_the_worktree_is_removed(checkout, store, tmp_path):
    def git(*args, cwd=checkout):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                       cwd=cwd, check=True, capture_output=True)

    shutil.rmtree(checkout / "orgs")
    write(checkout / ".gitignore", "/data/\n/orgs/\n/traces/\n")
    git("init")
    git("add", "-A")
    git("commit", "-m", "synthetic")
    linked = tmp_path / "linked"
    git("worktree", "add", str(linked))
    for name in ("alpha", "beta"):
        fill(linked / "orgs" / name, name)
        write(linked / "orgs" / name / "org.yaml", f"id: {name}\nname: {name}\n")
    write(linked / "data" / "role-sessions" / "one.json", json.dumps({"owner": "default"}))
    ids = {name: create_backup(resolve_org(linked, name), store)["id"] for name in ("default", "alpha", "beta")}
    before = {name: contents(linked / "orgs" / name / "data") for name in ("alpha", "beta")}
    before = {name: {path: raw for path, raw in found.items() if not path.endswith(".lock")}
              for name, found in before.items()}

    # Ignored records do not stop Git from removing the worktree.
    git("worktree", "remove", str(linked))
    assert not linked.exists()

    for name in ("alpha", "beta"):
        restore_backup(store, name, ids[name], tmp_path / "after" / name)
        assert contents(tmp_path / "after" / name / "data").keys() == before[name].keys()
        assert values(tmp_path / "after" / name / "data/workflow-v2.sqlite3") == [name]
    restore_backup(store, "default", ids["default"], tmp_path / "after" / "default")
    assert (tmp_path / "after/default/data/role-sessions/one.json").is_file()


def test_restore_refuses_to_overwrite(checkout, store, tmp_path):
    backup = create_backup(resolve_org(checkout), store)["id"]
    target = tmp_path / "restored"
    write(target / "data" / "role-runs.jsonl", "newer\n")
    with pytest.raises(BackupError, match="empty"):
        restore_backup(store, "default", backup, target)
    assert contents(target) == {"data/role-runs.jsonl": b"newer\n"}
    with pytest.raises(BackupError):
        restore_backup(store, "default", backup, store / "default" / "inside")
    empty = tmp_path / "empty"
    empty.mkdir()
    restore_backup(store, "default", backup, empty)
    assert (empty / "data" / "role-runs.jsonl").is_file()


def test_retention_removes_only_older_complete_backups(checkout, store):
    org = resolve_org(checkout)
    ids = [create_backup(org, store, now=START + timedelta(days=day))["id"] for day in range(3)]
    folder = store / "default"
    write(folder / "my-notes" / "keep.txt", "mine")
    foreign = folder / "20250101T000000Z-abcdef"
    write(foreign / "keep.txt", "not made by the tool")
    create_backup(resolve_org(checkout, "alpha"), store, now=START)
    latest = create_backup(org, store, keep=2, now=START + timedelta(days=3))
    assert latest["removed"] == ids[:2]
    assert [item["id"] for item in list_backups(store, "default")] == [ids[2], latest["id"]]
    assert (folder / "my-notes" / "keep.txt").is_file() and (foreign / "keep.txt").is_file()
    assert len(list_backups(store, "alpha")) == 1
    with pytest.raises(BackupError):
        create_backup(org, store, keep=0)


def test_retention_keeps_the_new_backup_when_older_ones_have_later_dates(checkout, store):
    org = resolve_org(checkout)
    create_backup(org, store, now=START + timedelta(days=400))
    latest = create_backup(org, store, keep=1, now=START)["id"]
    assert [item["id"] for item in list_backups(store, "default")] == [latest]


def test_repeated_scheduled_runs_do_nothing_until_due(checkout, store):
    org = resolve_org(checkout)
    first = create_backup(org, store, now=START)["id"]
    skipped = create_backup(org, store, if_older_than=timedelta(hours=24), now=START + timedelta(hours=23))
    assert skipped == {"created": False, "id": first, "reason": "A recent backup exists"}
    assert create_backup(org, store, if_older_than=timedelta(hours=24), now=START + timedelta(hours=24))["created"]
    # A clock that moved back must not postpone backups.
    assert create_backup(org, store, if_older_than=timedelta(hours=24), now=START - timedelta(days=9))["created"]


def test_links_leading_outside_are_refused(checkout, store, tmp_path):
    outside = tmp_path / "outside"
    write(outside / "secret.txt", "secret")
    link = checkout / "data" / "shared"
    junction(link, outside)
    with pytest.raises(BackupError, match="data/shared"):
        create_backup(resolve_org(checkout), store)
    assert "data/shared" in status(store, "default")["last_failure"]["error"]
    link.unlink() if os.name != "nt" else os.rmdir(link)
    # The default organization contains the others, so this is also a way out.
    junction(link, checkout / "orgs" / "alpha")
    with pytest.raises(BackupError, match="data/shared"):
        create_backup(resolve_org(checkout), store)
    assert list_backups(store, "default") == []
    link.unlink() if os.name != "nt" else os.rmdir(link)
    junction(link, checkout / "data" / "role-edits")
    backup = create_backup(resolve_org(checkout), store)
    assert backup["skipped"] == [{"path": "data/shared", "reason": "link to a folder or file already included"}]


def test_a_link_inside_a_backup_is_not_followed(checkout, store, tmp_path):
    backup = create_backup(resolve_org(checkout), store)["id"]
    sessions = store / "default" / backup / "files" / "data" / "role-sessions"
    moved = tmp_path / "moved"
    shutil.move(sessions, moved)
    junction(sessions, moved)
    assert verify_backup(store, "default", backup)
    with pytest.raises(BackupError):
        restore_backup(store, "default", backup, tmp_path / "restored")


@pytest.mark.parametrize("path", ["../escape", "data/../../escape", "/escape", "C:/escape", "data\\..\\escape",
                                  "orgs/alpha/org.yaml", "data/file:stream", ""])
def test_manifest_paths_cannot_escape(checkout, store, tmp_path, path):
    backup = create_backup(resolve_org(checkout), store)["id"]
    folder = store / "default" / backup
    manifest = json.loads((folder / "manifest.json").read_bytes())
    manifest["files"][0]["path"] = path
    record_backup._write_manifest(folder, manifest)
    with pytest.raises(BackupError):
        restore_backup(store, "default", backup, tmp_path / "restored")
    assert not (tmp_path / "escape").exists()


def test_destination_must_be_outside_every_checkout(checkout, tmp_path):
    org = resolve_org(checkout)
    other = tmp_path / "other"
    write(other / ".git", "gitdir: elsewhere\n")
    linked = tmp_path / "linked"
    junction(linked, other)
    for destination in (checkout, checkout / "data" / "backups", other / "backups", linked / "backups", Path("relative")):
        with pytest.raises(BackupError):
            create_backup(org, destination)
    assert not (other / "backups").exists() and not (checkout / "data" / "backups").exists()
    # The organization's folder must not land on a checkout either.
    write(tmp_path / "default" / ".git", "gitdir: elsewhere\n")
    with pytest.raises(BackupError):
        create_backup(org, tmp_path)


def test_an_empty_git_folder_is_not_a_checkout(checkout, tmp_path):
    (tmp_path / ".git").mkdir()
    assert create_backup(resolve_org(checkout), tmp_path / "backups")["created"]
    write(tmp_path / ".git" / "HEAD", "ref: refs/heads/main\n")
    with pytest.raises(BackupError):
        create_backup(resolve_org(checkout), tmp_path / "backups")


def test_two_checkouts_cannot_share_a_backup_folder(checkout, store, tmp_path):
    create_backup(resolve_org(checkout), store)
    second = tmp_path / "second"
    fill(second, "default")
    with pytest.raises(BackupError, match="another checkout"):
        create_backup(resolve_org(second), store)


def test_definitions_changed_during_the_copy_are_copied_again(checkout, store, tmp_path, monkeypatch):
    role = checkout / "knowledge" / "roles" / "role-tester.md"
    original, calls = record_backup._store, []

    def store_file(source, *args):
        result = original(source, *args)
        if source.name == role.name and not calls:
            calls.append(1)
            role.write_text("promoted while copying")
        return result

    monkeypatch.setattr(record_backup, "_store", store_file)
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    assert (tmp_path / "restored/knowledge/roles/role-tester.md").read_text() == "promoted while copying"


def test_deep_paths_and_lock_named_files(checkout, store, tmp_path):
    deep = checkout / "data" / "experiments"
    for _ in range(4):
        deep = deep / ("folder" * 9)
    long = record_backup._io(deep)
    long.mkdir(parents=True)
    (long / "project.lock").write_text("a real file")
    (long / "empty.lock").write_text("")
    result = create_backup(resolve_org(checkout), store)
    restore_backup(store, "default", result["id"], tmp_path / "restored")
    copied = record_backup._io(tmp_path / "restored" / deep.relative_to(checkout))
    assert (copied / "project.lock").read_text() == "a real file"
    assert not (copied / "empty.lock").exists()


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout


def test_restore_stays_out_of_git(checkout, store, tmp_path):
    backup = create_backup(resolve_org(checkout, "alpha"), store)["id"]
    project = tmp_path / "project"
    (project / "orgs").mkdir(parents=True)
    git(project, "init")
    write(project / ".gitignore", "/orgs/\n")
    with pytest.raises(BackupError, match="Git"):
        restore_backup(store, "alpha", backup, project / "restored")
    assert not (project / "restored").exists()
    restore_backup(store, "alpha", backup, project / "orgs" / "alpha")
    assert git(project, "status", "--porcelain", "-uall") == "?? .gitignore\n"


def test_an_emptied_checkout_cannot_replace_good_backups(checkout, store):
    org = resolve_org(checkout)
    for number in range(20):
        write(checkout / "data" / "role-sessions" / f"{number}.json", "{}")
    good = create_backup(org, store, now=START)["id"]
    shutil.rmtree(checkout / "data")
    (checkout / "data").mkdir()
    with pytest.raises(BackupError, match="no records"):
        create_backup(org, store, keep=1, now=START + timedelta(days=1))
    # The recreated checkout is used again and has a few new records.
    write(checkout / "data" / "role-sessions" / "new.json", "{}")
    for day in range(2, 5):
        result = create_backup(org, store, keep=1, now=START + timedelta(days=day))
        assert result["kept_larger"] == [good]
    assert good in [item["id"] for item in list_backups(store, "default")]
    assert len(list_backups(store, "default")) == 2


@pytest.mark.skipif(os.name == "nt", reason="Windows removes .. before it follows links")
def test_parent_steps_after_a_link_cannot_reach_a_checkout(checkout, tmp_path):
    base = tmp_path / "a"
    write(base / "repo" / ".git", "gitdir: elsewhere\n")
    (tmp_path / "b" / "folder").mkdir(parents=True)
    (base / "link").symlink_to(tmp_path / "b" / "folder", target_is_directory=True)
    with pytest.raises(BackupError):
        create_backup(resolve_org(checkout), base / "link" / ".." / "repo" / "backups")
    assert not (base / "repo" / "backups").exists()


def test_hard_links_are_refused_outside_git_objects(checkout, store):
    objects = checkout / "data" / "experiments" / "clone" / ".git" / "objects"
    write(objects / "one", "object")
    os.link(objects / "one", objects / "two")
    assert create_backup(resolve_org(checkout), store)["created"]
    os.link(checkout / "orgs/beta/data/role-edits/one.json", checkout / "orgs/alpha/data/borrowed.json")
    with pytest.raises(BackupError, match="data/borrowed.json"):
        create_backup(resolve_org(checkout, "alpha"), store)


def test_a_large_database_does_not_block_writers(checkout, store, monkeypatch):
    path = checkout / "data" / "large.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE notes (value BLOB)")
        db.executemany("INSERT INTO notes VALUES (?)", [(b"x" * 4000,)] * 200)
    monkeypatch.setattr(record_backup, "_SQLITE_PAGES", 20)
    original, writes = record_backup.time.monotonic, []

    def between_steps():
        if (store / "default").exists() and not writes and any((store / "default").glob(".partial-*/copy.sqlite3")):
            with closing(sqlite3.connect(path, timeout=0)) as db, db:
                db.execute("INSERT INTO notes VALUES (?)", (b"during",))
            writes.append(1)
        return original()

    # Threads left by other tests also read the shared clock, so replace it in this module only.
    monkeypatch.setattr(record_backup, "time", SimpleNamespace(monotonic=between_steps, sleep=record_backup.time.sleep))
    create_backup(resolve_org(checkout), store)
    assert writes


def test_a_busy_or_slow_database_ends_at_the_deadline(checkout, store, monkeypatch):
    monkeypatch.setattr(record_backup, "_SQLITE_SECONDS", -1)
    with pytest.raises(BackupError, match="busy"):
        create_backup(resolve_org(checkout), store)


def test_a_database_left_by_a_crashed_writer_is_explained(checkout, store):
    script = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("PRAGMA cache_size=1")
db.execute("BEGIN IMMEDIATE")
db.executemany("INSERT INTO notes VALUES (?)", [("x" * 3000,)] * 200)
os._exit(1)
"""
    subprocess.run([sys.executable, "-c", script, str(checkout / "data" / "workflow-v2.sqlite3")])
    assert (checkout / "data" / "workflow-v2.sqlite3-journal").stat().st_size
    with pytest.raises(BackupError, match="Open it once"):
        create_backup(resolve_org(checkout), store)


@pytest.mark.parametrize("change", ["path", "zone", "skipped", "source"])
def test_malformed_manifests_are_reported(checkout, store, change):
    org = resolve_org(checkout)
    backup = create_backup(org, store)["id"]
    folder = store / "default" / backup
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if change == "path":
        del manifest["files"][0]["path"]
    elif change == "zone":
        manifest["created_at"] = "2026-01-01T00:00:00"
    else:
        del manifest[change]
    record_backup._write_manifest(folder, manifest)
    assert list_backups(store, "default") == [] and status(store, "default")["unreadable"] == [backup]
    assert verify_backup(store, "default", backup)
    assert create_backup(org, store, keep=1, if_older_than=timedelta(hours=1))["created"]
    assert folder.is_dir()


def test_a_lost_status_file_does_not_let_another_checkout_in(checkout, store, tmp_path):
    first = create_backup(resolve_org(checkout), store)["id"]
    (store / "default" / "state.json").unlink()
    fill(tmp_path / "second", "default")
    with pytest.raises(BackupError, match="another checkout"):
        create_backup(resolve_org(tmp_path / "second"), store, keep=1)
    assert [item["id"] for item in list_backups(store, "default")] == [first]


def test_errors_leave_out_full_paths(checkout, store, tmp_path, monkeypatch):
    def fail(*_):
        raise PermissionError(13, "Permission denied", str(tmp_path / "private"))

    monkeypatch.setattr(record_backup, "_publish", fail)
    with pytest.raises(PermissionError):
        create_backup(resolve_org(checkout), store)
    assert status(store, "default")["last_failure"]["error"] == "Permission denied"


@pytest.mark.skipif(os.name == "nt", reason="Windows uses the folder's permissions")
def test_copies_are_private(checkout, store, tmp_path):
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    for path in (store, *store.rglob("*"), *(tmp_path / "restored").rglob("*")):
        assert path.stat().st_mode & 0o077 == 0, path


LIVE_EDITS = """
import sys, time
from pathlib import Path
from pipeline.authoring import _atomic_write_text, _authoring_lock
from pipeline.org_context import resolve_org
from pipeline.team_setup import _team_data_lock

root = Path(sys.argv[1])
org = resolve_org(root)
end, number = time.monotonic() + float(sys.argv[2]), 0
with _team_data_lock(root, org.org_root, create=True) as teams:
    _atomic_write_text(teams, "teams: []")
print("ready", flush=True)
while time.monotonic() < end:
    number += 1
    with _authoring_lock(org):
        _atomic_write_text(root / "knowledge" / "roles" / "role-tester.md", "x" * number)
    with _team_data_lock(root, org.org_root) as teams:
        _atomic_write_text(teams, "teams: []" + " " * (number % 50))
    time.sleep(0.02)
print(number, flush=True)
"""


def test_live_edits_never_fail_because_of_a_backup(checkout, store):
    """The harness does not retry these writes, so this writer does not either."""
    writer = subprocess.Popen([sys.executable, "-B", "-c", LIVE_EDITS, str(checkout), "8"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment())
    assert writer.stdout.readline().strip() == "ready"
    made = 0
    while writer.poll() is None:
        try:
            create_backup(resolve_org(checkout), store)
            made += 1
        except BackupError as exc:
            assert "Definitions kept changing" in str(exc)
    output, errors = writer.communicate()
    assert writer.returncode == 0, errors
    assert made and int(output) > 5  # Loaded machines manage fewer edits. None may fail.


def test_definitions_are_read_under_the_authoring_lock(checkout, store, monkeypatch):
    from pipeline import authoring

    held, original_lock, original_read = [], authoring._authoring_lock, record_backup._read_file

    @contextmanager
    def lock(org):
        with original_lock(org):
            held.append(1)
            try:
                yield
            finally:
                held.pop()

    def read(path, source):
        if "knowledge" in path.parts:
            assert held
        return original_read(path, source)

    monkeypatch.setattr(authoring, "_authoring_lock", lock)
    monkeypatch.setattr(record_backup, "_read_file", read)
    assert create_backup(resolve_org(checkout), store)["created"]


def test_a_file_written_while_it_is_read_is_read_again(checkout, store, tmp_path, monkeypatch):
    record, original, calls = checkout / "data" / "notes.json", record_backup._open, []
    record.write_text("half")

    class Torn(io.BytesIO):
        def fileno(self):
            return self.stream.fileno()

        def close(self):
            self.stream.close()

    def opened(path):
        stream = original(path)
        if path.name == record.name and not calls:
            calls.append(1)
            torn = Torn(stream.read())
            torn.stream = stream
            record.write_text("a complete record")
            return torn
        return stream

    monkeypatch.setattr(record_backup, "_open", opened)
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    assert calls and (tmp_path / "restored/data/notes.json").read_text() == "a complete record"


def test_large_files_that_change_are_copied_again(checkout, store, tmp_path, monkeypatch):
    monkeypatch.setattr(record_backup, "_IN_MEMORY", 100)
    log, original, calls = checkout / "data" / "large.log", shutil.copyfileobj, []
    log.write_bytes(b"x" * 1000)

    def copy(source, target, *args):
        original(source, target, *args)
        if not calls:
            calls.append(1)
            with log.open("ab") as more:
                more.write(b"y" * 10)

    monkeypatch.setattr(record_backup.shutil, "copyfileobj", copy)
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    assert (tmp_path / "restored/data/large.log").read_bytes() == b"x" * 1000 + b"y" * 10


def test_a_second_backup_is_refused_at_once(checkout, store):
    create_backup(resolve_org(checkout), store)
    before = status(store, "default")
    with record_backup._exclusive(store / "default"):
        with pytest.raises(BackupError, match="Another backup is running"):
            create_backup(resolve_org(checkout), store)
    assert status(store, "default") == before


@pytest.mark.skipif(os.name != "nt", reason="Other systems wait for the lock")
def test_a_long_held_session_lock_is_waited_for(checkout, store, monkeypatch):
    from pipeline import orgs

    original, calls = orgs._CreationLock.__enter__, []

    def enter(self):
        if "role-session-locks" in str(self.path) and not calls:
            calls.append(1)
            raise OSError(36, "Resource deadlock avoided")
        return original(self)

    monkeypatch.setattr(orgs._CreationLock, "__enter__", enter)
    assert create_backup(resolve_org(checkout), store)["created"] and calls
    calls.clear()
    monkeypatch.setattr(record_backup, "_LOCK_SECONDS", -1)
    with pytest.raises(BackupError, match="kept this record locked"):
        create_backup(resolve_org(checkout), store)


def test_a_lock_that_stays_held_ends_the_wait_and_then_works_again(tmp_path):
    from pipeline.orgs import _CreationLock

    path = tmp_path / ".lock"
    with _CreationLock(path), pytest.raises(BackupError, match="kept this record locked"):
        with record_backup._waiting(lambda: _CreationLock(path), 0.3):
            pass
    with record_backup._waiting(lambda: _CreationLock(path), 0.3):
        pass


def test_a_copy_that_does_not_match_is_never_published(checkout, store, monkeypatch):
    original = record_backup._write_manifest

    def damaged(folder, manifest):
        original(folder, manifest)
        (folder / "files/data/role-runs.jsonl").write_text("damaged")

    monkeypatch.setattr(record_backup, "_write_manifest", damaged)
    with pytest.raises(BackupError, match="did not match"):
        create_backup(resolve_org(checkout), store)
    assert list_backups(store, "default") == []


def test_damage_during_a_restore_is_caught(checkout, store, tmp_path, monkeypatch):
    backup = create_backup(resolve_org(checkout), store)["id"]
    monkeypatch.setattr(record_backup, "_problems", lambda *_: [])
    (store / "default" / backup / "files/data/role-runs.jsonl").write_text("damaged")
    with pytest.raises(BackupError, match="contents changed"):
        restore_backup(store, "default", backup, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_restore_keeps_modification_times(checkout, store, tmp_path):
    record = checkout / "data" / "role-runs.jsonl"
    os.utime(record, ns=(10**18, 10**18))
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    assert (tmp_path / "restored/data/role-runs.jsonl").stat().st_mtime_ns == 10**18


def test_a_damaged_database_stops_the_backup(checkout, store):
    path = checkout / "data" / "damaged.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE notes (value TEXT)")
        db.execute("CREATE INDEX by_value ON notes(value)")
        db.executemany("INSERT INTO notes VALUES (?)", [(f"value {number}",) for number in range(2000)])
    raw = bytearray(path.read_bytes())
    raw[8192:12288] = b"\xff" * 4096
    path.write_bytes(raw)
    with pytest.raises(BackupError, match="data/damaged.sqlite3"):
        create_backup(resolve_org(checkout), store)


def test_a_constantly_written_database_still_finishes(checkout, store, monkeypatch):
    path = checkout / "data" / "large.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE notes (value BLOB)")
        db.executemany("INSERT INTO notes VALUES (?)", [(b"x" * 4000,)] * 200)
    monkeypatch.setattr(record_backup, "_SQLITE_PAGES", 20)
    original, writes = record_backup.time.monotonic, []

    def every_step():
        if any((store / "default").glob(".partial-*/copy.sqlite3")):
            with closing(sqlite3.connect(path, timeout=0)) as db, db:
                db.execute("INSERT INTO notes VALUES (?)", (b"during",))
            writes.append(1)
        return original()

    clock = SimpleNamespace(monotonic=every_step, sleep=record_backup.time.sleep)
    monkeypatch.setattr(record_backup, "time", clock)
    monkeypatch.setattr(record_backup, "_SQLITE_SECONDS", 20)
    assert create_backup(resolve_org(checkout), store)["created"]
    assert len(writes) >= record_backup._SQLITE_RESTARTS


def test_a_full_disk_recovers(checkout, store, monkeypatch):
    org = resolve_org(checkout)
    create_backup(org, store)
    leftover = store / "default" / ".partial-20260101T000000Z-abcdef"
    write(leftover / "files" / "data" / "large", "x")
    original = record_backup._write_json

    def full(path, value):
        if leftover.exists():
            raise OSError(28, "No space left on device")
        return original(path, value)

    monkeypatch.setattr(record_backup, "_write_json", full)
    assert create_backup(org, store)["created"]

    def always(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(record_backup, "_write_json", always)
    with pytest.raises(OSError, match="No space"):
        create_backup(org, store)
    assert not list((store / "default").glob(".partial-*"))


def test_a_cleanup_problem_does_not_fail_a_finished_backup(checkout, store, monkeypatch):
    org = resolve_org(checkout)
    create_backup(org, store, now=START)

    def busy(_):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(record_backup, "_discard", busy)
    result = create_backup(org, store, keep=1, now=START + timedelta(days=1))
    assert result["created"] and result["cleanup_error"] == "Permission denied"
    assert status(store, "default")["last_failure"] is None


def test_a_backup_finished_just_before_a_crash_counts_as_a_success(checkout, store):
    org = resolve_org(checkout)
    backup = create_backup(org, store, now=START)["id"]
    path = store / "default" / "state.json"
    state = json.loads(path.read_bytes())
    crashed = {"started_at": "2026-01-01T00:00:00Z", "started_id": backup}
    path.write_text(json.dumps({"tool": state["tool"], "source": state["source"], **crashed}))
    assert status(store, "default")["last_success"]["id"] == backup
    assert not create_backup(org, store, if_older_than=timedelta(hours=9), now=START + timedelta(hours=1))["created"]
    report = status(store, "default")
    assert report["unfinished_since"] is None and report["last_failure"] is None


@pytest.mark.parametrize("problem", ["missing", "yaml"])
def test_scheduled_runs_that_cannot_start_show_in_status(checkout, store, capsys, problem):
    command = ["backup", "--org", "alpha", "--destination", str(store), "--repo", str(checkout)]
    assert main(command) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["source"] == str(checkout / "orgs" / "alpha")
    if problem == "missing":
        shutil.rmtree(checkout)
    else:
        write(checkout / "orgs" / "alpha" / "org.yaml", "id: [")
    assert main(command) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert status(store, "alpha")["last_failure"]


def test_the_checkout_must_be_named(store, capsys):
    with pytest.raises(SystemExit):
        main(["backup", "--org", "default", "--destination", str(store)])
    assert "--repo" in capsys.readouterr().err


def test_command_line(checkout, store, tmp_path, capsys):
    (checkout / "packages/pipeline/src/pipeline").mkdir(parents=True)
    common = ["--org", "alpha", "--destination", str(store)]
    assert main(["backup", *common, "--repo", str(checkout), "--keep", "3", "--if-older-than-hours", "20"]) == 0
    backup = json.loads(capsys.readouterr().out)["id"]
    assert main(["backup", *common, "--repo", str(checkout), "--if-older-than-hours", "20"]) == 0
    assert json.loads(capsys.readouterr().out)["created"] is False
    assert main(["list", *common]) == 0
    assert json.loads(capsys.readouterr().out)["backups"][0]["id"] == backup
    assert main(["status", *common]) == 0
    assert json.loads(capsys.readouterr().out)["last_success"]["id"] == backup
    assert main(["verify", *common, "--backup", backup]) == 0
    assert main(["restore", *common, "--backup", backup, "--to", str(tmp_path / "restored")]) == 0
    capsys.readouterr()
    assert main(["restore", *common, "--backup", backup, "--to", str(tmp_path / "restored")]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    write(store / "alpha" / backup / "files" / "org.yaml", "damaged")
    assert main(["verify", *common, "--backup", backup]) == 1


@pytest.mark.parametrize("org_id", ["default", "alpha"])
def test_owner_choices_and_unknown_folders_are_included(checkout, store, tmp_path, monkeypatch, org_id):
    monkeypatch.setattr(record_backup, "_IN_MEMORY", 1024)
    data = (checkout if org_id == "default" else checkout / "orgs" / org_id) / "data"
    board = json.dumps({"pinned": [org_id]}).encode()
    added = {"project-board/board.json": board, "a-future-folder/nested/choice.bin": b"\0\1",
             "a-future-folder/preview.png": bytes(range(256)) * 40}
    for name, raw in added.items():
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_bytes(raw)
    write(data / "waiting" / "chat.json", "{}")
    result = create_backup(resolve_org(checkout, org_id), store)
    assert result["skipped"] == [] and verify_backup(store, org_id, result["id"]) == []
    restore_backup(store, org_id, result["id"], tmp_path / "restored")
    for name, raw in added.items():
        assert (tmp_path / "restored" / "data" / name).read_bytes() == raw
    assert not (tmp_path / "restored" / "data" / "waiting").exists()
    (store / org_id / result["id"] / "files" / "data" / "project-board" / "board.json").write_bytes(b"{}")
    assert verify_backup(store, org_id, result["id"]) == ["data/project-board/board.json: contents changed"]


def test_placeholders_match_the_files_git_tracks():
    root = Path(__file__).resolve().parents[3]
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "data"], capture_output=True, text=True, check=True)
    assert set(tracked.stdout.split()) == record_backup.PLACEHOLDERS


def test_a_recreated_checkout_cannot_replace_a_good_backup(checkout, store):
    org = resolve_org(checkout)
    good = create_backup(org, store, now=START)["id"]
    shutil.rmtree(checkout / "data")
    for name in record_backup.PLACEHOLDERS:
        write(checkout / name, "")
    with pytest.raises(BackupError, match="There are no records"):
        create_backup(org, store, keep=1, now=START + timedelta(days=1))
    assert [item["id"] for item in list_backups(store, "default")] == [good]
    report = status(store, "default")
    assert report["last_success"]["id"] == good and "no records" in report["last_failure"]["error"]


def test_a_held_team_setup_lock_does_not_stop_a_backup(checkout, store):
    write(checkout / "data" / "teams.yaml", "teams: []\n")
    lock = checkout / "data" / ".team-setup" / "lock"
    write(lock, "")
    script = textwrap.dedent("""
        import sys
        from pathlib import Path
        from pipeline.orgs import _CreationLock
        with _CreationLock(Path(sys.argv[1])):
            print("held", flush=True)
            sys.stdin.readline()
    """)
    with subprocess.Popen([sys.executable, "-B", "-c", script, str(lock)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          env=environment()) as holder:
        try:
            assert holder.stdout.readline().strip() == b"held"
            (checkout / "data" / "teams.yaml").unlink()  # Its own copy waits for this lock.
            result = create_backup(resolve_org(checkout), store)
        finally:
            holder.stdin.close()
    assert verify_backup(store, "default", result["id"]) == []


def test_a_packed_git_repository_still_works_after_a_restore(checkout, store, tmp_path):
    project = checkout / "data" / "project"
    git = ["git", "-C", str(project), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    write(project / "a.txt", "a")
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    for command in (["add", "."], ["commit", "-q", "-m", "one"], ["gc", "-q"]):
        subprocess.run([*git, *command], check=True, capture_output=True)
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    log = subprocess.run(["git", "-C", str(tmp_path / "restored" / "data" / "project"), "log", "--format=%s"],
                         capture_output=True, text=True)
    assert log.stdout.strip() == "one", log.stderr


def test_a_restore_stays_out_of_every_backup_folder(checkout, store):
    backup = create_backup(resolve_org(checkout), store)["id"]
    with pytest.raises(BackupError, match="outside the backup folder"):
        restore_backup(store, "default", backup, store / "alpha")


def test_a_large_definition_that_changes_during_the_copy_is_copied_again(checkout, store, tmp_path, monkeypatch):
    monkeypatch.setattr(record_backup, "_IN_MEMORY", 64)
    large, original, changed = checkout / "knowledge" / "large.bin", record_backup.shutil.copyfileobj, []
    large.write_bytes(b"old" * 100)

    def copy(source, target, *size):
        original(source, target, *size)
        if not changed:
            changed.append(True)
            large.write_bytes(b"newer" * 100)

    monkeypatch.setattr(record_backup.shutil, "copyfileobj", copy)
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    assert (tmp_path / "restored" / "knowledge" / "large.bin").read_bytes() == b"newer" * 100


def test_a_file_that_turns_into_a_folder_can_still_be_restored(checkout, store, tmp_path, monkeypatch):
    record, original = checkout / "data" / "role-edits" / "one.json", record_backup._empty_folders

    def swapped(source):
        record.unlink()
        (record / "inner").mkdir(parents=True)
        return original(source)

    monkeypatch.setattr(record_backup, "_empty_folders", swapped)
    backup = create_backup(resolve_org(checkout), store)["id"]
    restore_backup(store, "default", backup, tmp_path / "restored")
    assert (tmp_path / "restored" / "data" / "role-edits" / "one.json").is_file()


def test_a_large_definition_deleted_during_the_copy_is_left_out(checkout, store, monkeypatch):
    monkeypatch.setattr(record_backup, "_IN_MEMORY", 64)
    large, original = checkout / "knowledge" / "large.bin", record_backup.shutil.copyfileobj
    large.write_bytes(b"old" * 100)

    def copy(source, target, *size):
        original(source, target, *size)
        source.close()
        large.write_bytes(b"newer" * 100)

    store_file = record_backup._store

    def store_then_delete(path, *rest):
        try:
            return store_file(path, *rest)
        finally:
            if path.name == "large.bin":
                large.unlink()

    monkeypatch.setattr(record_backup.shutil, "copyfileobj", copy)
    monkeypatch.setattr(record_backup, "_store", store_then_delete)
    backup = create_backup(resolve_org(checkout), store)["id"]
    assert verify_backup(store, "default", backup) == []
    assert not (store / "default" / backup / "files" / "knowledge" / "large.bin").exists()


def add_previews(data: Path) -> dict[str, bytes]:
    """One session with a saved image of two versions and a sample."""
    versions, files = [], {}
    for number, letter in enumerate("ab", 1):
        sha = letter * 64
        files |= {f"{sha}.png": letter.encode() * 3000, f"{sha}.thumb.webp": letter.encode() * 100}
        versions.append({
            "sha": sha, "ext": "png", "size": 3000, "width": 2, "height": 1, "at": f"2026-01-0{number}T10:00:00.000000Z",
            "thumb": True, "stored": True, "reason": None, "session": "one", "run": "run-1", "also": [], "mtime": 1})
    item = {"id": "v-" + "0" * 20, "session": "one", "run": "run-1", "source": "shared", "name": "shot.png", "title": None,
            "kind": "image", "pinned": False, "versions": versions}
    sample = b'RRSAMPLE1\n{"entry":"index.html","files":[["index.html",3]]}\n<p>'
    sha = hashlib.sha256(sample).hexdigest()
    files[f"{sha}.sample"] = sample
    page = {**item, "id": "v-" + "1" * 20, "name": "menu/index.html", "kind": "sample", "versions": [{
        **versions[0], "sha": sha, "ext": "sample", "size": len(sample), "width": None, "height": None, "thumb": False}]}
    write(data / "previews" / "index.json", json.dumps({**project_board.empty_previews(), "items": [item, page]}))
    write(data / "previews" / ".lock", "")
    write(data / "previews" / "pickup.json", json.dumps({"revision": 0, "id": "", "logs": {}, "trying": {}}))
    for name, raw in files.items():
        (data / "previews" / "media").mkdir(exist_ok=True)
        (data / "previews" / "media" / name).write_bytes(raw)
    write(data / "role-sessions" / "one.json", json.dumps({
        "session_id": "one", "org_id": data.parent.name, "workflow_run_id": "run-1", "updated_at": "2026-01-02T10:00:00Z"}))
    return files


@pytest.mark.parametrize("included", [False, True])
def test_saved_previews_are_left_out_unless_asked(checkout, store, tmp_path, capsys, included):
    org = resolve_org(checkout, "alpha")
    plain = create_backup(org, store, now=START)
    files = add_previews(org.data_dir)
    (checkout / "packages/pipeline/src/pipeline").mkdir(parents=True)
    common = ["--org", "alpha", "--destination", str(store)]
    assert main(["backup", *common, "--repo", str(checkout), *["--include-previews"] * included]) == 0
    result = json.loads(capsys.readouterr().out)
    assert verify_backup(store, "alpha", result["id"]) == [] and result["skipped"] == []
    # The index and pickup marks are two more records. The copies never count, so the other safeguards behave the same.
    assert result["records"] == plain["records"] + 2
    target = tmp_path / "fresh" / "orgs" / "alpha"
    replies = [result, list_backups(store, "alpha")[-1], status(store, "alpha"), restore_backup(store, "alpha", result["id"], target)]
    for reply in replies:
        if included:
            assert "previews_left_out" not in reply
        else:
            left_out = reply["previews_left_out"]
            assert (left_out["files"], left_out["bytes"]) == (5, sum(map(len, files.values())))
            assert "--include-previews" in left_out["note"]
    media = target / "data" / "previews" / "media"
    assert ({path.name: path.read_bytes() for path in media.iterdir()} if media.exists() else {}) == (files if included else {})
    for name in ("index.json", "pickup.json"):
        assert (target / "data/previews" / name).read_bytes() == (org.data_dir / "previews" / name).read_bytes()
    board = project_board.Board(resolve_org(tmp_path / "fresh", "alpha"))
    [feature] = board.reply({"kind": "index"})["features"]
    row, page = sorted(board.reply({"kind": "items", "feature": feature["id"]})["previews"], key=lambda row: row["kind"])
    assert feature["previews"] == 2 and (feature["cover"] is not None) == included
    assert page["kind"] == "sample" and page["versions"][0]["stored"] == included
    assert {(v["stored"], v["thumb"], v["reason"]) for v in row["versions"]} == {
        (True, True, None) if included else (False, False, "missing")}


def test_saved_previews_do_not_hide_an_emptied_checkout(checkout, store):
    org = resolve_org(checkout, "alpha")
    create_backup(org, store, now=START)
    shutil.rmtree(org.data_dir)
    write(org.data_dir / "previews" / "media" / ("a" * 64 + ".png"), "copy")
    for include in (False, True):
        with pytest.raises(BackupError, match="There are no records"):
            create_backup(org, store, include_previews=include)


def test_many_saved_previews_do_not_count_as_records(checkout, store):
    org = resolve_org(checkout, "alpha")
    for number in range(40):
        write(org.data_dir / "previews" / "media" / f"{number:064x}.png", "copy")
    first = create_backup(org, store, now=START, include_previews=True)
    second = create_backup(org, store, now=START + timedelta(days=1), keep=1)
    assert first["files"] == second["files"] + 40 and second["removed"] == [first["id"]] and second["kept_larger"] == []


def test_backups_made_before_previews_existed_still_work(checkout, store, tmp_path):
    backup = create_backup(resolve_org(checkout, "alpha"), store)["id"]
    assert "previews_left_out" not in json.loads((store / "alpha" / backup / "manifest.json").read_text())
    assert "previews_left_out" not in list_backups(store, "alpha")[0] and verify_backup(store, "alpha", backup) == []
    assert "previews_left_out" not in restore_backup(store, "alpha", backup, tmp_path / "restored")


def test_a_linked_media_folder_stops_the_backup(checkout, store, tmp_path):
    org = resolve_org(checkout, "alpha")
    write(tmp_path / "private" / "a.png", "private")
    (org.data_dir / "previews").mkdir()
    junction(org.data_dir / "previews" / "media", tmp_path / "private")
    with pytest.raises(BackupError, match="leads outside"):
        create_backup(org, store)
