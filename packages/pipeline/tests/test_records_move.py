"""Move synthetic records out of a synthetic checkout. Never point these tests at real records."""
from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

import pytest

from knowledge import mcp_server
from pipeline import (authoring, claude_receiver, dashboard_export, git_attribution, methods, organization_manager,
                      organization_pack, outcomes, project_board, project_onboarding, record_backup, records_move,
                      review_cases, review_events, showcase, session_hook, team_setup)
from pipeline.authoring import _authoring_lock
from pipeline.org_context import resolve_org
from pipeline.orgs import _CreationLock, list_orgs
from pipeline.records_location import MARKER, POINTER, RecordsLocationError
from pipeline.records_move import MoveError, main, move, preview, remove_original, status, use
from pipeline.run_management import STORE_FILENAME
from pipeline.session_management import direct_session_lock, session_file_lock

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


def contents(root: Path, *tops: str) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for top in tops or ("data", "orgs")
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


@pytest.mark.parametrize("folder", ["role-sessions", "experiments/sessions/role-sessions"])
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


@pytest.mark.parametrize("app, folder", [("Claude Code", "claude-sessions"), ("Codex", "codex-sessions"), ("OpenCode", "opencode-sessions")])
@pytest.mark.parametrize("name", ["state.json", "actions/1.json"])
def test_a_move_waits_for_sessions_in_other_applications(checkout, home, name, app, folder):
    for path in checkout.rglob("one.json"):
        os.utime(path, (1, 1))
    draft = checkout / "data" / folder / "key" / name
    write(draft, "{}")
    with pytest.raises(MoveError, match=f"{app} sessions in default"):
        preview(checkout, home)
    os.utime(draft, (1, 1))
    assert preview(checkout, home)["files"]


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


@pytest.mark.parametrize("step", ["_convert_attribution", "_publish", "_copy_file"])
def test_a_failure_at_any_step_leaves_the_checkout_as_it_was(checkout, home, monkeypatch, step):
    before = contents(checkout)
    code = preview(checkout, home, now=LATER)["confirm"]

    def fail(*args):
        raise OSError("synthetic failure")

    monkeypatch.setattr(records_move, step, fail)
    with pytest.raises((OSError, MoveError)):
        move(checkout, home, code, now=LATER)
    monkeypatch.undo()
    unchanged(checkout, home, before)
    assert go(checkout, home)["moved"]


@pytest.mark.parametrize("interrupted", [True, False])
def test_records_written_after_the_switch_are_never_deleted(checkout, home, monkeypatch, interrupted):
    before, original = contents(checkout), records_move._organizations
    new = home / "default" / "data" / "role-sessions" / "new.json"

    def organizations(root):
        if not (root / POINTER).exists():
            return original(root)
        write(new, "{}")
        raise KeyboardInterrupt if interrupted else OSError("synthetic failure")

    monkeypatch.setattr(records_move, "_organizations", organizations)
    with pytest.raises(KeyboardInterrupt if interrupted else MoveError):
        go(checkout, home)
    assert new.exists() and contents(checkout) == before
    assert (checkout / POINTER).exists() is interrupted


def test_a_writer_that_waited_during_the_switch_cannot_use_the_original(checkout, home):
    org = resolve_org(checkout, "alpha")
    go(checkout, home)
    for lock in (session_file_lock(org.data_dir, "one.json"), direct_session_lock(org.data_dir), _authoring_lock(org)):
        with pytest.raises(ValueError, match="records moved"), lock:
            pass
    with _authoring_lock(resolve_org(checkout, "alpha")):
        pass


def test_a_command_running_during_the_switch_cannot_save_to_the_original(checkout, home):
    data = checkout / "data"
    before = contents(checkout)
    with session_file_lock(data, "busy.json"):
        go(checkout, home)
        with pytest.raises(ValueError, match="records moved during this command"):
            session_hook._save_state(data, "busy", {"session_id": "busy"})
    assert contents(checkout) == before


def test_a_move_waits_for_team_setup(checkout, home):
    control = checkout / "data" / ".team-setup"
    control.mkdir()
    go(checkout, home)
    with pytest.raises(ValueError, match="records moved"), _CreationLock(control / "lock"):
        pass


def test_a_move_waits_for_a_projects_page_save(checkout, home, monkeypatch):
    monkeypatch.setattr(record_backup, "_LOCK_SECONDS", 1)
    lock = checkout / "data" / "project-board" / ".lock"
    lock.parent.mkdir()
    code = preview(checkout, home, now=LATER)["confirm"]
    with _CreationLock(lock), pytest.raises(ValueError, match="kept this record locked"):
        move(checkout, home, code, now=LATER)
    assert not (checkout / POINTER).exists() and not home.exists()


def test_the_projects_page_does_not_mix_organizations_after_a_move(checkout, home):
    go(checkout, home)
    assert project_board.Board(resolve_org(checkout)).data_dirs() == [home / "default" / "data"]
    assert project_board.Board(resolve_org(checkout, "alpha")).data_dirs() == [home / "orgs" / "alpha" / "data"]


def test_a_running_usage_receiver_follows_the_records(checkout, home):
    data = resolve_org(checkout).data_dir
    with claude_receiver.Receiver(data, 0, lambda: resolve_org(checkout).data_dir) as server, \
            claude_receiver.Receiver(data, 0) as fixed:
        assert server.folder() == fixed.folder() == data
        go(checkout, home)
        assert server.folder() == home / "default" / "data"
        with pytest.raises(RecordsLocationError, match="records moved"):
            fixed.folder()
        home.rename(home.with_name("unplugged"))
        with pytest.raises(RecordsLocationError, match="missing"):
            server.folder()
        assert not home.exists()
        home.with_name("unplugged").rename(home)
        (checkout / POINTER).unlink()  # The owner goes back.
        assert server.folder() == data


def test_a_late_write_to_the_original_is_reported(checkout, home, monkeypatch):
    confirm = records_move._confirm_switch

    def late(*args):
        confirm(*args)
        write(checkout / "data" / "role-runs.jsonl", "a program without a lock wrote this")

    monkeypatch.setattr(records_move, "_confirm_switch", late)
    assert go(checkout, home)["changed_in_original"] == ["data/role-runs.jsonl"]
    assert status(checkout)["changed_in_original"] == ["data/role-runs.jsonl"]
    with pytest.raises(MoveError, match="1 original files changed"):
        remove_original(checkout)


def test_copies_are_on_disk_before_the_switch(checkout, home, monkeypatch):
    synced, sync = [], os.fsync
    monkeypatch.setattr(records_move.os, "fsync", lambda handle: (synced.append((checkout / POINTER).exists()), sync(handle)))
    go(checkout, home)
    # Every regular file is synced before the setting exists. SQLite syncs its own copies.
    assert synced.count(False) >= sum(path.is_file() for path in home.rglob("*") if path.suffix != ".sqlite3")


def test_other_writers_cannot_use_the_original_after_a_move(checkout, home):
    default, alpha = resolve_org(checkout), resolve_org(checkout, "alpha")
    go(checkout, home)
    before = contents(checkout)
    with pytest.raises(ValueError, match="records moved"), review_events._writer(default.data_dir, "default"):
        pass
    with pytest.raises(ValueError, match="records moved"), review_cases.store(default.data_dir, "default", write=True):
        pass
    with pytest.raises(ValueError, match="records moved"), methods._open(default.data_dir, write=True):
        pass
    with pytest.raises(ValueError, match="records moved"):
        outcomes.append_receipt(default.data_dir, None, writer_id="w", key=b"k")
    with pytest.raises(ValueError, match="records moved"):
        authoring.stage_proposal(kind="policy", target_id="policy-x", artifact_markdown="x", knowledge_dir=alpha.knowledge_dir)
    assert contents(checkout) == before


def test_an_interrupted_return_keeps_the_new_folder(checkout, home, monkeypatch):
    new = home / "default" / "data" / "new.json"

    def interrupted(root, *_):
        write(new, "{}")
        (root / POINTER).unlink()
        raise KeyboardInterrupt

    monkeypatch.setattr(records_move, "_confirm_switch", interrupted)
    with pytest.raises(KeyboardInterrupt):
        go(checkout, home)
    assert new.exists()
    with pytest.raises(MoveError, match="Do not delete it"):
        preview(checkout, home, now=LATER)


@pytest.mark.parametrize("damage", ["empty", "zeros", "short", "rewritten log", "database", "broken database", "new database", "json"])
def test_the_original_stays_if_its_copy_is_damaged(checkout, home, damage):
    go(checkout, home)
    data = home / "default" / "data"
    log, session = data / "role-runs.jsonl", data / "role-sessions" / "one.json"
    code = remove_original(checkout)["confirm"]
    if damage == "zeros":
        entry = log.stat()
        log.write_bytes(bytes(entry.st_size))
        os.utime(log, ns=(entry.st_atime_ns, entry.st_mtime_ns))
    elif damage == "json":
        session.write_text('{"owner": "def')
    elif damage == "rewritten log":
        log.write_bytes(bytes(log.stat().st_size) + b'{"run": 2}\n')
    elif damage == "new database":
        (data / git_attribution._DATABASE).unlink()
        database(data / git_attribution._DATABASE, ("CREATE TABLE path_writes (data_dir TEXT)",))
    elif damage == "database":
        (data / git_attribution._DATABASE).write_bytes(b"")
    elif damage == "broken database":
        raw = (data / git_attribution._DATABASE).read_bytes()
        (data / git_attribution._DATABASE).write_bytes(raw[:4096] + b"\xff" * (len(raw) - 4096))
    else:
        log.write_text("" if damage == "empty" else "{}")
    if damage != "zeros":  # A program rewrote it after the move.
        for file in (log, session, data / git_attribution._DATABASE):
            os.utime(file, (LATER.timestamp(), LATER.timestamp()))
    before = contents(checkout)
    for confirm in (None, code):
        with pytest.raises(MoveError, match="look damaged"):
            remove_original(checkout, confirm)
    assert contents(checkout) == before


def test_normal_changes_after_a_move_do_not_look_like_damage(checkout, home):
    go(checkout, home)
    data = home / "default" / "data"
    for file, mode, text in ((data / "role-runs.jsonl", "a", '{"run": 2}\n'), (data / "role-sessions" / "one.json", "w", "{}")):
        with file.open(mode) as stream:
            stream.write(text)
        os.utime(file, (LATER.timestamp(), LATER.timestamp()))
    assert remove_original(checkout, remove_original(checkout)["confirm"])["removed"]


def test_finished_reviews_and_edited_examples_are_not_damage(checkout, home):
    cases = checkout / "data" / "production" / "review-cases.sqlite3"
    cases.parent.mkdir(parents=True, exist_ok=True)
    database(cases, ("CREATE TABLE manual_examples (id TEXT)",), ("INSERT INTO manual_examples VALUES (?)", "one"))
    write(checkout / "orgs" / "alpha" / "evals" / "cases.jsonl", '{"a": 1}\n{"b": 2}\n')
    go(checkout, home)
    with closing(sqlite3.connect(home / "default" / "data" / "production" / cases.name)) as db, db:
        db.execute("DELETE FROM manual_examples")
    edited = home / "orgs" / "alpha" / "evals" / "cases.jsonl"
    write(edited, '{"b": 2}\n')
    os.utime(edited, (LATER.timestamp(), LATER.timestamp()))
    assert remove_original(checkout)["files"]


def test_a_log_can_grow_right_after_a_move(checkout, home):
    go(checkout, home)
    with (home / "default" / "data" / "role-runs.jsonl").open("a") as log:
        log.write('{"run": 2}\n')
    assert remove_original(checkout)["files"]


def test_a_busy_database_is_not_called_damaged(checkout, home):
    go(checkout, home)
    with closing(sqlite3.connect(home / "default" / "data" / git_attribution._DATABASE)) as db:
        db.execute("BEGIN EXCLUSIVE")
        with pytest.raises(MoveError, match="in use"):
            remove_original(checkout)


def test_a_lost_setting_never_calls_the_only_history_a_leftover(checkout, home):
    go(checkout, home)
    remove_original(checkout, remove_original(checkout)["confirm"])
    (checkout / POINTER).unlink()
    with pytest.raises(MoveError, match="can have newer ones.*run `use`.*Do not delete it"):
        preview(checkout, home, now=LATER)
    use(checkout, home)
    assert resolve_org(checkout).data_dir == home / "default" / "data"


def test_status_and_use_survive_an_unreadable_checkout(checkout, home, tmp_path, monkeypatch):
    go(checkout, home)
    other = tmp_path / "other"
    (other / "knowledge").mkdir(parents=True)
    calls, original = [], records_move._inventory

    def second(root):
        calls.append(root)
        if len(calls) == 2:
            raise MoveError("data/x is a link")
        return original(root)

    monkeypatch.setattr(records_move, "_inventory", second)
    with pytest.raises(MoveError, match="is a link"):
        use(other, home)
    assert not (other / POINTER).exists()
    monkeypatch.setattr(records_move, "_inventory", lambda root: (_ for _ in ()).throw(MoveError("data/x is a link")))
    result = status(checkout)
    assert result["home"] == str(home) and result["changed_in_original"] is None


def test_the_receiver_survives_a_broken_organization(checkout, home):
    with claude_receiver.Receiver(home, 0, lambda: resolve_org(checkout, "alpha").data_dir) as server:
        write(checkout / "orgs" / "alpha" / "org.yaml", "id: [")
        with pytest.raises(RecordsLocationError):
            server.folder()


def test_hidden_records_are_reported(checkout, home, tmp_path, monkeypatch, capsys):
    go(checkout, home)
    other = tmp_path / "other"
    (other / "knowledge").mkdir(parents=True)
    use(other, home)
    write(other / "data" / "production" / "late.jsonl", "x")
    assert status(other)["changed_in_original"] == ["data/production/late.jsonl"] and not status(other)["original_kept"]
    monkeypatch.setattr(records_move, "default_home", lambda: home)
    assert "not_in_use" not in status(checkout)
    (checkout / POINTER).unlink()
    assert status(checkout)["not_in_use"] == str(home)


def test_use_steps_back_if_records_appear(checkout, home, tmp_path, monkeypatch):
    go(checkout, home)
    other, original = tmp_path / "other", records_move._write_json
    (other / "knowledge").mkdir(parents=True)

    def late(path, value):
        write(other / "data" / "late.json", "{}")
        return original(path, value)

    monkeypatch.setattr(records_move, "_write_json", late)
    with pytest.raises(MoveError, match="just now"):
        use(other, home)
    assert not (other / POINTER).exists() and (other / "data" / "late.json").exists()


def test_a_pack_import_is_recovered_by_the_checkout_that_started_it(checkout, home, tmp_path):
    go(checkout, home)
    other = tmp_path / "other"
    (other / "knowledge").mkdir(parents=True)
    use(other, home)
    journal = organization_pack._journal_path(resolve_org(checkout))
    write(journal, json.dumps({"writes": [], "manifest": None, "teams": None, "new_roles_directory": False,
                               "new_workflows_directory": False, "checkout": str(checkout)}))
    with pytest.raises(ValueError, match="from the checkout that started it"):
        organization_pack._rollback(resolve_org(other))
    assert journal.exists()
    organization_pack._rollback(resolve_org(checkout))
    assert not journal.exists()


@pytest.mark.parametrize("org_id", ["default", "alpha"])
def test_previews_move_with_their_pins_and_versions(checkout, home, tmp_path, org_id):
    project, name = tmp_path / "app", "clip.mp4"
    project.mkdir()

    def video(text):
        (project / name).write_bytes(b"\0\0\0\x18ftypisom" + text)

    def share(session="film"):
        return showcase.share(resolve_org(checkout, org_id), session, name)

    old = resolve_org(checkout, org_id)
    for sid, root in (("film", project), ("wide", tmp_path)):
        write(old.data_dir / "role-sessions" / f"{sid}.json", json.dumps({
            "session_id": sid, "org_id": org_id, "updated_at": datetime.now(UTC).isoformat(), "git_baseline": {"worktree_root": str(root)}}))
    video(b"one")
    first = share()
    video(b"two")
    assert share()["version"] == 2
    showcase.save(old, {"action": "pin", "id": first["id"], "pinned": True})
    before, media = showcase._load(old), contents(old.data_dir / "previews" / "media", "")
    assert len(media) == 2 and before["items"][0]["pinned"]

    go(checkout, home)
    new = resolve_org(checkout, org_id)
    assert new.data_dir.is_relative_to(home)
    assert showcase._load(new) == before and contents(new.data_dir / "previews" / "media", "") == media
    # A program from before the move can't save to the original. New shares go to the new folder without a note.
    with pytest.raises(ValueError, match="records moved"), showcase._locked(old):
        pass
    video(b"three")
    reply = share()
    assert reply["version"] == 3 and "note" not in reply
    assert showcase._load(new)["items"][0]["pinned"] and showcase._load(old) == before
    assert not remove_original(checkout)["not_in_records_folder"]
    # Records stay private, also from a project whose folder holds them.
    for path in (new.data_dir / "previews" / "media" / next(iter(media)), home / "orgs" / "beta" / "knowledge" / name):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\0\0\0\x18ftypisom")
        with pytest.raises(showcase.BoardError):
            showcase.share(new, "wide", path.relative_to(tmp_path).as_posix())


def test_records_another_checkout_moved_stay_private(checkout, home, tmp_path):
    write(checkout / "orgs" / "beta" / "data" / "clip.mp4", "\0\0\0\x18ftypisom")
    go(checkout, home)
    other = tmp_path / "other"
    write(other / "data" / "role-sessions" / "wide.json", json.dumps({
        "session_id": "wide", "org_id": "default", "updated_at": datetime.now(UTC).isoformat(), "git_baseline": {"worktree_root": str(tmp_path)}}))
    clip = (home / "orgs" / "beta" / "data" / "clip.mp4").relative_to(tmp_path).as_posix()
    with pytest.raises(showcase.BoardError, match="inside"):
        showcase.share(resolve_org(other), "wide", clip)


def test_previews_find_a_studio_after_its_original_is_removed(checkout, home, tmp_path, monkeypatch):
    app, other = tmp_path / "app", tmp_path / "other"
    app.mkdir()
    (other / "packages" / "pipeline" / "src" / "pipeline").mkdir(parents=True)
    write(checkout / "orgs" / "alpha" / "org.yaml", json.dumps({
        "id": "alpha", "name": "Alpha", "template": {"id": "game-dev-studio", "version": "1", "git_sha": "a" * 40},
        "target_repo": {"path": str(app)}}))
    monkeypatch.setattr(showcase, "find_code_root", lambda: checkout)
    monkeypatch.setattr("pipeline.session_hook._directory_route", lambda *_: None)
    monkeypatch.delenv("RR_ORG", raising=False)
    go(checkout, home)
    remove_original(checkout, remove_original(checkout)["confirm"])
    assert showcase._resolve(other, "alpha").data_dir == home / "orgs" / "alpha" / "data"


def test_a_move_waits_for_a_preview_being_saved(checkout, home, monkeypatch):
    monkeypatch.setattr(record_backup, "_LOCK_SECONDS", 1)
    lock = checkout / "data" / "previews" / ".lock"
    lock.parent.mkdir()
    code = preview(checkout, home, now=LATER)["confirm"]
    with _CreationLock(lock), pytest.raises(ValueError, match="kept this record locked"):
        move(checkout, home, code, now=LATER)
    assert not (checkout / POINTER).exists() and not home.exists()


def test_a_running_knowledge_server_follows_the_records(checkout, home, monkeypatch):
    monkeypatch.setattr(mcp_server, "_BOUND_ORG", resolve_org(checkout, "alpha"))
    go(checkout, home)
    assert mcp_server._proposals_dir() == home / "orgs" / "alpha" / "knowledge" / "proposals"
    assert not (checkout / "orgs" / "alpha" / "knowledge" / "proposals").exists()


def test_worktree_sessions_follow_the_records(checkout, home):
    go(checkout, home)
    folder = session_hook._resolve_session_data_dir(worktree=checkout)
    assert folder == home / "default" / "data" / "experiments" / "sessions"


def test_a_project_inside_the_records_folder_is_refused(checkout, home):
    go(checkout, home)
    project = home / "orgs" / "beta" / "project"
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    manifest = home / "orgs" / "alpha" / "org.yaml"
    write(manifest, manifest.read_text() + f"target_repo:\n  path: {json.dumps(str(project))}\n")
    with pytest.raises(ValueError, match="REFUSE_TARGET"):
        project_onboarding._target(resolve_org(checkout, "alpha"))
    with pytest.raises(team_setup.SetupError, match="separate from the RealityRode installation"):
        team_setup._separate_new_project(checkout, str(home / "orgs" / "new"))
    with pytest.raises(ValueError, match="external project"):
        organization_manager._scope_org(resolve_org(checkout, "alpha"))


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


@pytest.mark.parametrize("lost", ["default", "orgs", "orgs/alpha"])
def test_the_only_copy_is_never_removed(checkout, home, lost):
    go(checkout, home)
    plan, before = remove_original(checkout), contents(checkout)
    shutil.rmtree(home / lost)
    with pytest.raises(ValueError, match="incomplete|nothing left from orgs/alpha"):
        remove_original(checkout, plan["confirm"])
    if lost != "orgs/alpha":
        with pytest.raises(ValueError, match="incomplete"):
            resolve_org(checkout)
    assert contents(checkout) == before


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


def test_owner_choices_and_unknown_folders_move(checkout, home):
    places = {"default": checkout / "data", "alpha": checkout / "orgs" / "alpha" / "data"}
    for org_id, data in places.items():
        write(data / "project-board" / "board.json", json.dumps({"pinned": [org_id]}))
        write(data / "a-future-folder" / "nested" / "choice.txt", org_id)
    go(checkout, home)
    for org_id in places:
        data = resolve_org(checkout, org_id).data_dir
        assert data.is_relative_to(home)
        assert json.loads((data / "project-board" / "board.json").read_text()) == {"pinned": [org_id]}
        assert (data / "a-future-folder" / "nested" / "choice.txt").read_text() == org_id
