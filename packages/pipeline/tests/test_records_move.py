"""Move synthetic records out of a synthetic checkout. Never point these tests at real records."""
from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

import pytest

from pipeline import dashboard_export, git_attribution, record_backup, records_move
from pipeline.org_context import resolve_org
from pipeline.orgs import list_orgs
from pipeline.records_location import MARKER, POINTER
from pipeline.records_move import MoveError, main, move, preview, remove_original, status, use
from pipeline.run_management import STORE_FILENAME

LATER = datetime.now(UTC) + timedelta(hours=2)
RECEIPT = "INSERT INTO path_writes VALUES (?, ?, 'root', 'main', 'a.py', 'h', 'h', 'x', 'y', 's', 1.0)"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def database(path: Path, *statements) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        for statement, *values in statements:
            db.execute(statement, values)


def receipts(data: Path, *rows) -> None:
    table = """CREATE TABLE path_writes (data_dir TEXT, org TEXT, root TEXT, branch TEXT, path TEXT, before_head TEXT,
        after_head TEXT, before_file TEXT, after_file TEXT, session TEXT, observed_at REAL)"""
    database(data / git_attribution._DATABASE, (table,), *((RECEIPT, str(row), "o") for row in rows))


def runs(data: Path, state: str) -> None:
    database(data / STORE_FILENAME, ("CREATE TABLE runs (state TEXT)",),
             ("INSERT INTO runs VALUES (?)", json.dumps({"status": state})))


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "check out"
    write(root / ".gitignore", "/data/*\n!/data/.gitkeep\n/orgs/\n/.records-location.json\n")
    write(root / "data" / ".gitkeep", "")
    write(root / "knowledge" / "roles" / "role-tester.md", "role")
    write(root / "data" / "role-sessions" / "one.json", '{"owner": "default"}')
    write(root / "data" / "role-runs.jsonl", '{"run": 1}\n')
    (root / "data" / "empty").mkdir()
    receipts(root / "data", (root / "data").resolve(), "elsewhere")
    for name in ("alpha", "beta"):
        write(root / "orgs" / name / "org.yaml", f"id: {name}\nname: {name.title()}\n")
        write(root / "orgs" / name / "knowledge" / "role.md", name)
        write(root / "orgs" / name / "data" / "role-sessions" / "one.json", json.dumps({"owner": name}))
        write(root / "orgs" / name / "traces" / "trace.jsonl", name)
        receipts(root / "orgs" / name / "data", (root / "orgs" / name / "data").resolve())
    git = ["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run([*git, "add", "."], check=True, capture_output=True)
    subprocess.run([*git, "commit", "-q", "-m", "start"], check=True)
    return root


@pytest.fixture
def home(tmp_path):
    return tmp_path / "live records" / "home"


def contents(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for top in ("data", "orgs")
            for path in (root / top).rglob("*") if path.is_file() and not path.name.endswith(".lock")}


def go(root: Path, home: Path) -> dict:
    return move(root, home, preview(root, home, now=LATER)["confirm"], now=LATER)


def unchanged(root: Path, home: Path, before: dict) -> None:
    assert contents(root) == before and not (root / POINTER).exists()
    assert not home.exists() or not os.listdir(home)
    assert not home.parent.exists() or not list(home.parent.glob(".moving-*"))


def test_a_preview_changes_nothing(checkout, home):
    before = contents(checkout)
    plan = preview(checkout, home, now=LATER)
    assert plan["organizations"] == ["default", "alpha", "beta"] and plan["idle_sessions"] == 3
    assert plan["files"] == len(before)
    unchanged(checkout, home, before)
    assert not home.parent.exists()


def test_every_organization_moves_together_and_the_original_stays(checkout, home):
    before = contents(checkout)
    result = go(checkout, home)
    assert contents(checkout) == before and result["original_kept"]
    assert resolve_org(checkout).data_dir == home / "default" / "data"
    assert (home / "default" / "data" / "empty").is_dir()
    for name in ("alpha", "beta"):
        org = resolve_org(checkout, name)
        assert org.org_root == home / "orgs" / name
        assert (org.knowledge_dir / "role.md").read_text() == name
        assert (org.traces_dir / "trace.jsonl").read_text() == name
        assert json.loads((org.data_dir / "role-sessions" / "one.json").read_text()) == {"owner": name}
    old, new = checkout / "data" / "role-runs.jsonl", home / "default" / "data" / "role-runs.jsonl"
    assert old.stat().st_mtime_ns == new.stat().st_mtime_ns
    ignored = subprocess.run(["git", "-C", str(checkout), "status", "--porcelain"], capture_output=True, text=True)
    assert ignored.stdout == ""


def test_the_original_is_ignored_after_a_move(checkout, home):
    go(checkout, home)
    write(checkout / "data" / "role-sessions" / "stale.json", "{}")
    write(checkout / "orgs" / "stale" / "org.yaml", "id: stale\nname: Stale\n")
    assert dashboard_export.discover_data_dirs(checkout) == [home / "default" / "data"]
    assert [item["id"] for item in list_orgs(checkout)] == ["default", "alpha", "beta"]


def test_edit_history_follows_the_records(checkout, home):
    result = go(checkout, home)
    assert result["edit_records_converted"] == 3 and result["edit_records_from_elsewhere"] == 1
    for name, data in (("default", home / "default" / "data"), ("alpha", home / "orgs" / "alpha" / "data")):
        with closing(sqlite3.connect(data / git_attribution._DATABASE)) as db:
            names = {row[0] for row in db.execute("SELECT data_dir FROM path_writes")}
        assert names == {str(data.resolve())} | ({"elsewhere"} if name == "default" else set())
    with closing(sqlite3.connect(checkout / "data" / git_attribution._DATABASE)) as db:
        assert (str((checkout / "data").resolve()),) in db.execute("SELECT data_dir FROM path_writes").fetchall()


@pytest.mark.parametrize("folder", ["role-sessions", "claude-sessions", "experiments/sessions/role-sessions"])
def test_a_move_waits_for_active_sessions(checkout, home, folder):
    for path in checkout.rglob("one.json"):
        os.utime(path, (1, 1))
    session = checkout / "orgs" / "alpha" / "data" / folder / "live.json"
    write(session, "{}")
    before = contents(checkout)
    with pytest.raises(MoveError, match="active in the last hour"):
        preview(checkout, home)
    unchanged(checkout, home, before)
    write(session, '{"completed": true}')
    assert preview(checkout, home)["idle_sessions"] == 3


@pytest.mark.parametrize("state, allowed", [("ready", False), ("running", False), ("paused", False),
                                            ("completion_pending", False), ("complete", True), ("cancelled", True)])
def test_a_move_waits_for_managed_runs(checkout, home, state, allowed):
    runs(checkout / "orgs" / "beta" / "data", state)
    if allowed:
        assert preview(checkout, home, now=LATER)["files"]
    else:
        with pytest.raises(MoveError, match="managed runs in beta"):
            preview(checkout, home, now=LATER)


def test_a_session_that_starts_during_the_copy_stops_the_move(checkout, home, monkeypatch):
    copy, before = records_move._copy, contents(checkout)
    late = checkout / "data" / "role-sessions" / "late.json"

    def interrupted(*args):
        result = copy(*args)
        write(late, "{}")
        return result

    monkeypatch.setattr(records_move, "_copy", interrupted)
    with pytest.raises(MoveError, match="changed during the copy"):
        go(checkout, home)
    late.unlink()
    unchanged(checkout, home, before)


@pytest.mark.parametrize("step", ["_convert_attribution", "_publish", "_organizations", "_copy_file"])
def test_a_failure_at_any_step_leaves_the_checkout_as_it_was(checkout, home, monkeypatch, step):
    before, original = contents(checkout), getattr(records_move, step)
    code = preview(checkout, home, now=LATER)["confirm"]

    def fail(*args):
        if step == "_organizations" and not (checkout / POINTER).exists():
            return original(*args)  # Fail in the last check, after the switch.
        raise OSError("synthetic failure")

    monkeypatch.setattr(records_move, step, fail)
    with pytest.raises((OSError, MoveError)):
        move(checkout, home, code, now=LATER)
    monkeypatch.undo()
    unchanged(checkout, home, before)
    assert go(checkout, home)["moved"]


def test_a_damaged_copy_is_never_used(checkout, home, monkeypatch):
    before = contents(checkout)
    monkeypatch.setattr(records_move, "_digest", lambda path: (0, "wrong"))
    with pytest.raises(MoveError, match="did not match"):
        go(checkout, home)
    unchanged(checkout, home, before)


def test_the_code_must_match_the_previewed_folder(checkout, home, tmp_path):
    code = preview(checkout, home, now=LATER)["confirm"]
    with pytest.raises(MoveError, match="Preview this move again"):
        move(checkout, tmp_path / "other", code, now=LATER)


def test_unsafe_folders_are_refused(checkout, home, tmp_path):
    write(home / "mine.txt", "keep")
    other = tmp_path / "another checkout"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    for folder in (checkout / "records", checkout.parent, other / "records", home, Path("relative")):
        with pytest.raises(MoveError):
            preview(checkout, folder, now=LATER)
    assert (home / "mine.txt").read_text() == "keep"


def test_links_and_projects_inside_the_records_are_refused(checkout, home, tmp_path):
    project = checkout / "orgs" / "alpha" / "project"
    project.mkdir()
    manifest = checkout / "orgs" / "alpha" / "org.yaml"
    text = manifest.read_text()
    write(manifest, text + f"target_repo:\n  path: {json.dumps(str(project))}\n")
    with pytest.raises(MoveError, match="project of alpha is inside"):
        preview(checkout, home, now=LATER)
    write(manifest, text)
    link, target = checkout / "data" / "linked", tmp_path / "private"
    target.mkdir()
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)
    with pytest.raises(MoveError, match="data/linked is a link"):
        preview(checkout, home, now=LATER)


def test_the_original_is_removed_only_after_confirmation(checkout, home):
    go(checkout, home)
    moved = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    plan = remove_original(checkout)
    assert plan["permanent"] and not plan["removed"] and (checkout / "orgs" / "alpha" / "org.yaml").exists()
    with pytest.raises(MoveError, match="Preview the removal again"):
        remove_original(checkout, "wrong")
    assert remove_original(checkout, plan["confirm"])["removed"]
    assert not (checkout / "orgs").exists()
    assert [path.name for path in (checkout / "data").iterdir()] == [".gitkeep"]
    assert {p: p.read_bytes() for p in home.rglob("*") if p.is_file()} == moved
    assert status(checkout)["original_kept"] is False


@pytest.mark.parametrize("change", ["edit", "add"])
def test_a_changed_original_is_never_removed(checkout, home, change):
    go(checkout, home)
    plan = remove_original(checkout)
    write(checkout / "data" / ("role-runs.jsonl" if change == "edit" else "new.json"), "written later")
    before = contents(checkout)
    with pytest.raises(MoveError, match="1 original files changed"):
        remove_original(checkout, plan["confirm"])
    assert contents(checkout) == before


def test_another_checkout_can_share_the_records(checkout, home, tmp_path):
    go(checkout, home)
    other = tmp_path / "other"
    write(other / "knowledge" / "role.md", "role")
    write(other / "data" / "own.json", "{}")
    with pytest.raises(MoveError, match="its own records"):
        use(other, home)
    (other / "data" / "own.json").unlink()
    use(other, home)
    assert resolve_org(other, "alpha").data_dir == home / "orgs" / "alpha" / "data"
    with pytest.raises(MoveError, match="not moved from this checkout"):
        remove_original(other)


def test_backups_follow_the_records(checkout, home, tmp_path):
    go(checkout, home)
    write(home / "default" / "data" / "role-sessions" / "two.json", "{}")
    write(checkout / "traces" / "trace.jsonl", "trace")
    org, store = resolve_org(checkout), tmp_path / "backups"
    result = record_backup.create_backup(org, store)
    record_backup.restore_backup(store, "default", result["id"], tmp_path / "restored")
    assert (tmp_path / "restored" / "data" / "role-sessions" / "two.json").exists()
    assert (tmp_path / "restored" / "traces" / "trace.jsonl").read_text() == "trace"
    assert (tmp_path / "restored" / "knowledge" / "roles" / "role-tester.md").read_text() == "role"
    with pytest.raises(record_backup.BackupError, match="outside the records folder"):
        record_backup.create_backup(org, home / "backups")


def test_records_can_move_to_another_drive(checkout):
    drives = [drive for drive in os.listdrives() if drive[0].casefold() != str(checkout)[0].casefold()] if os.name == "nt" else []
    for drive in drives:
        try:
            with tempfile.TemporaryDirectory(prefix="rr synthetic ", dir=drive) as folder:
                home = Path(folder).resolve() / "live records"
                go(checkout, home)
                assert resolve_org(checkout, "alpha").data_dir == home / "orgs" / "alpha" / "data"
                return
        except PermissionError:
            continue
    pytest.skip("No second drive can hold a temporary folder")


def test_the_commands_work_together(checkout, home, capsys):
    for path in checkout.rglob("one.json"):
        os.utime(path, (1, 1))

    def run(*args):
        code = main([args[0], "--repo", str(checkout), *args[1:]])
        return code, json.loads(capsys.readouterr().out)

    assert run("status")[1]["outside"] is False
    plan = run("preview", "--to", str(home))[1]
    assert run("move", "--to", str(home), "--confirm", "wrong")[0] == 1
    assert run("move", "--to", str(home), "--confirm", plan["confirm"])[1]["moved"]
    assert run("status")[1]["original_kept"] and (home / MARKER).exists()
    assert run("remove-original", "--confirm", run("remove-original")[1]["confirm"])[1]["removed"]
