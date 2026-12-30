"""Back up and restore synthetic organizations. Never point these tests at real records."""
from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import textwrap

import pytest

from pipeline import record_backup, session_hook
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
    first = create_backup(resolve_org(checkout), store)["id"]
    script = textwrap.dedent("""
        import os, sys
        from pathlib import Path
        from pipeline import record_backup
        from pipeline.org_context import resolve_org
        record_backup._publish = lambda *_: os._exit(9)
        record_backup.create_backup(resolve_org(Path(sys.argv[1])), Path(sys.argv[2]))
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
    original, calls = record_backup._copy_file, []

    def copy(source, target, *args):
        result = original(source, target, *args)
        if source.name == role.name and not calls:
            calls.append(1)
            role.write_text("promoted while copying")
        return result

    monkeypatch.setattr(record_backup, "_copy_file", copy)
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
