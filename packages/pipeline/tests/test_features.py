"""Manual feature assignment through the same CLI used by session starters."""
import json
import os
from pathlib import Path

import pytest

from pipeline import features, project_board
from test_project_board import _org, _save
from test_team_admission import harness  # noqa: F401


@pytest.fixture
def sessions(harness, monkeypatch):
    root, run = harness
    knowledge = Path(__file__).resolve().parents[3] / "knowledge"
    monkeypatch.setattr("pipeline.claude_receiver.start_if_approved", lambda *args: None)

    def cli(command, sid=None, *args, ok=True, task="Implement the new settings button in Python"):
        session = ("--session", sid) if sid else ()
        request = ("--task", task, "--auto-role") if command == "admit" else ()
        return run("--knowledge-dir", str(knowledge), command, *session, *request, *args, ok=ok)

    return root, cli


def test_admit_join_show_and_list(sessions):
    root, cli = sessions
    plain = cli("admit", "plain")
    assert "feature" not in plain and "feature_from" not in plain
    first = cli("admit", "one", "--feature", "Settler character", "--new-feature")
    assert first["role_id"] == plain["role_id"] == "role-implementer"
    for key in ("step", "workflow_id", "forbidden", "required_ids", "injected_ids", "pack_text"):
        assert first[key] == plain[key]
    assert not first.get("workflow_run_id")
    feature = {"id": project_board._id("f-", "name:settler character"), "name": "Settler character"}
    assert first["feature"] == feature and first["feature_from"] == "new"
    for sid, name in (("two", "  SETTLER   Character "), ("three", feature["id"])):
        joined = cli("admit", sid, "--feature", name, "--new-feature")
        assert joined["feature"] == feature and joined["feature_from"] == "named"
    assert cli("show", "one")["feature"] == feature
    assert cli("admit", "one")["feature_from"] == "session"
    result = cli("features")
    assert result["total"] == 1 and result["features"][0]["sessions"] == 3
    assert features.of_sessions(_org(root)) == dict.fromkeys(["one", "two", "three"], feature)


def test_refusals_and_dry_run(sessions):
    root, cli = sessions
    for flags in ((), ("--check-only",)):
        refused = cli("admit", "bad", "--feature", "Unknown", *flags, ok=False)
        assert refused["features"] == []
    for name in (" ", "bad\nname", "a" * 121, "Password: reset flow", "API_KEY=abcdef123456",
                 "C:/Users/private/file.txt", "f-" + "a" * 20):
        cli("admit", "bad", "--feature", name, "--new-feature", ok=False)
    cli("feature", "bad", "--feature", "Test", "--new-feature", ok=False)
    result = cli("admit", "bad", "--feature", "Test", "--new-feature", "--check-only")
    assert result["feature_from"] == "new"
    assert not (root / "data" / "role-sessions").exists()
    with pytest.raises(SystemExit):
        cli("admit", "bad", "--new-feature")


def test_chat_and_agent_follow_latest_parent(sessions):
    root, cli = sessions
    for sid in ("first", "second"):
        cli("admit", sid, "--claude-session", "chat", "--feature", sid, "--new-feature")
    assert cli("admit", "first", "--claude-session", "chat")["feature"]["name"] == "first"
    cli("admit", "second", "--claude-session", "chat")
    cli("admit", "sibling", "--claude-session", "chat/b", "--feature", "first")
    for sid, owner in (("agent", "chat/a"), ("next", "chat")):
        reply = cli("admit", sid, "--claude-session", owner)
        assert reply["feature_from"] == "chat" and reply["feature"]["name"] == "second"
    assert "feature" not in cli("admit", "other", "--claude-session", "unrelated")


def test_change_and_correct(sessions):
    root, cli = sessions
    cli("admit", "one", "--feature", "A", "--new-feature")
    reply = cli("admit", "one", "--feature", "B", "--new-feature", task="Plan a change")
    assert reply["feature"]["name"] == "B"
    cli("record", "one", "--actions", "read_file", "--outcome", "passed")
    for flags in (("--check-only",), ()):
        refusal = cli("admit", "one", "--feature", "C", "--new-feature", *flags, ok=False)
        assert "new session ID" in refusal["error"]
    assert cli("show", "one")["feature"]["name"] == "B"
    cli("feature", "one", "--feature", "C", "--new-feature")
    assert cli("show", "one")["feature"]["name"] == "C"


def test_board_names_and_merges(sessions):
    root, cli = sessions
    a, b = [cli("admit", name, "--feature", name, "--new-feature")["feature"]["id"] for name in ("A", "B")]
    _save(root, "rename", feature_id=a, name="B")
    assert "ID" in cli("admit", "ambiguous", "--feature", "B", ok=False)["error"]
    assert not (root / "data" / "role-sessions" / "ambiguous.json").exists()
    _save(root, "rename", feature_id=a, name="Renamed")
    _save(root, "merge", feature_id=a, into=b)
    for name in ("A", "Renamed", a):
        assert cli("admit", "joined", "--feature", name)["feature"] == {"id": b, "name": "B"}
    _save(root, "unmerge", feature_id=a)
    assert features.of_sessions(_org(root))["A"] == {"id": a, "name": "Renamed"}
    _save(root, "done", feature_id=b, done=True)
    assert [f["id"] for f in cli("admit", "unknown", "--feature", "X", ok=False)["features"]] == [a]


def test_review_feature(sessions):
    root, cli = sessions
    cli("admit", "artist")
    cli("record", "artist", "--actions", "read_file", "--outcome", "passed")
    feature = cli("feature", "artist", "--feature", "Settler", "--new-feature")["feature"]
    request = ("--reviews", "artist", "--submission", "pyproject.toml")
    task = "Assign role-reviewer to review the settler"
    refusal = cli("admit", "wrong", *request, "--feature", "Other", "--new-feature", task=task, ok=False)
    assert "author" in refusal["error"]
    assert not (root / "data" / "role-sessions" / "wrong.json").exists()
    result = cli("admit", "reader", *request, task=task)
    assert result["feature"] == feature and result["feature_from"] == "review"
    assert cli("show", "reader")["feature"] == feature


def test_check_only_does_not_create_files_or_start_managed_run(sessions):
    root, cli = sessions
    data = root / "data"
    before = list(data.rglob("*"))
    flags = ("--feature", "Work", "--new-feature", "--check-only")
    cli("admit", "dry", *flags)
    cli("admit", "dry", "--check-only", "--claude-session", "chat")
    cli("admit", "dry", "--feature", "Missing", "--check-only", ok=False)
    refused = cli("admit", "dry", *flags, "--workflow", "feature-delivery-v2", ok=False)
    assert "--feature" in refused["error"]
    assert list(data.rglob("*")) == before


def test_inheritance_reads_only_changed_records(tmp_path, monkeypatch):
    import json

    folder = tmp_path / "role-sessions"
    folder.mkdir()
    (folder / "broken.json").write_bytes(b"{" * 1000)
    path = folder / "old.json"
    state = {"claude_usage": {"session": "chat"}, "feature": {"id": "f-" + "c" * 20, "name": "Old"}}
    path.write_text(json.dumps(state), encoding="utf-8")
    assert features.inherited(tmp_path, "chat", None) == state["feature"]
    read = Path.read_bytes
    opened = []

    def track(file):
        if file.parent == folder:
            opened.append(file)
        return read(file)

    monkeypatch.setattr(Path, "read_bytes", track)
    assert features.inherited(tmp_path, "chat/agent", None) == state["feature"]
    assert not opened
    state["feature"]["name"] = "Changed"
    path.write_text(json.dumps(state), encoding="utf-8")
    assert features.inherited(tmp_path, "chat", None) == state["feature"]
    assert opened == [path]


def test_limits_and_suggestions(sessions):
    from test_project_board import _session

    root, cli = sessions
    for i in range(52):
        name = "Settler character" if i == 0 else f"Task {i}"
        _session(root / "data", f"item{i}", at=f"2026-01-01T00:00:{i:02d}Z",
                 feature={"id": f"f-{i:020x}", "name": name})
    rows = cli("features")
    assert rows["total"] == 52 and len(rows["features"]) == 50
    suggestions = cli("admit", "new", "--feature", "Settler animation", ok=False)["features"]
    assert len(suggestions) == 20
    assert [row["name"] for row in suggestions[:2]] == ["Settler character", "Task 51"]


def test_join_board_feature_and_follow_old_id(sessions):
    from test_project_board import _key, _named, _two_chats

    root, cli = sessions
    data, old, _ = _two_chats(root)
    _named(data, "a", branch="feat/one")
    _named(data, "b", branch="feat/one")
    branch = cli("admit", "new", "--feature", old)["feature"]
    assert branch["id"] != old
    created = _save(root, "create", name="Owner choice", items=[_key("a")])["feature_id"]
    for sid, name in (("joined", created), ("also", "owner choice")):
        assert cli("admit", sid, "--feature", name)["feature"]["id"] == created
    _save(root, "merge", feature_id=created, into=branch["id"])
    assert features.of_sessions(_org(root))["joined"] == branch
    _save(root, "unmerge", feature_id=created)
    _save(root, "rename", feature_id=created, name="New name")
    assert features.resolve(_org(root), "Owner choice") == {"id": created, "name": "New name"}


def test_reviewer_can_choose_when_author_has_no_feature(sessions):
    root, cli = sessions
    cli("admit", "writer")
    cli("record", "writer", "--actions", "read_file", "--outcome", "passed")
    options = ("--reviews", "writer", "--submission", "pyproject.toml",
               "--feature", "Review only", "--new-feature")
    task = "Assign role-reviewer to review this change"
    check = cli("admit", "reviewer", *options, "--check-only", task=task)
    assert check["feature_from"] == "new"
    assert not (root / "data" / "role-sessions" / "reviewer.json").exists()
    reply = cli("admit", "reviewer", *options, task=task)
    assert reply["feature"] == check["feature"]
    assert "feature" not in cli("show", "writer")
    assert cli("show", "reviewer")["feature"] == reply["feature"]


def test_manual_data_directory_stays_separate(harness):
    root, run = harness
    knowledge = Path(__file__).resolve().parents[3] / "knowledge"
    opts = ("--knowledge-dir", str(knowledge), "--data-dir", str(root / "custom"))
    created = run(*opts, "admit", "--session", "one", "--task", "Plan the UI",
                  "--feature", "Manual", "--new-feature")
    assert run(*opts, "features")["features"][0]["id"] == created["feature"]["id"]
    assert run("features")["total"] == 0
    run(*opts, "feature", "--session", "one", "--feature", "Corrected", "--new-feature")
    assert run(*opts, "show", "--session", "one")["feature"]["name"] == "Corrected"


def test_recorded_session_needs_correction_even_for_first_assignment(sessions):
    root, cli = sessions
    cli("admit", "old")
    cli("record", "old", "--actions", "read_file", "--outcome", "passed")
    path = root / "data" / "role-sessions" / "old.json"
    before = path.read_bytes()
    for flags in (("--check-only",), ()):
        result = cli("admit", "old", "--feature", "New", "--new-feature", *flags, ok=False)
        assert "new session ID" in result["error"]
        assert path.read_bytes() == before
    assert cli("feature", "old", "--feature", "New", "--new-feature")["feature"]["name"] == "New"


def test_readmitting_recorded_member_does_not_pin_it_to_merge_target(sessions):
    root, cli = sessions
    original = cli("admit", "old", "--feature", "Original", "--new-feature")["feature"]
    cli("record", "old", "--actions", "read_file", "--outcome", "passed")
    target = cli("admit", "other", "--feature", "Target", "--new-feature")["feature"]
    _save(root, "merge", feature_id=original["id"], into=target["id"])
    cli("admit", "old", "--feature", original["id"])
    _save(root, "unmerge", feature_id=original["id"])
    assert features.of_sessions(_org(root))["old"] == original


def test_feature_does_not_override_admission_refusal(sessions):
    root, cli = sessions
    args = ("--workflow", "missing-workflow")
    plain = cli("admit", "before", *args, ok=False)
    named = cli("admit", "after", *args, "--feature", "Game", "--new-feature", ok=False)
    assert named == plain
    assert not (root / "data" / "role-sessions").exists()


def test_feature_preview_leaves_session_unchanged_and_switch_still_locks(sessions, monkeypatch):
    from pipeline import session_hook

    root, cli = sessions
    cli("admit", "one", "--feature", "Original", "--new-feature")
    path = root / "data" / "role-sessions" / "one.json"
    before = path.read_bytes()
    locks = []
    lock = session_hook.session_file_lock

    def track(data, name):
        locks.append(name)
        return lock(data, name)

    monkeypatch.setattr(session_hook, "session_file_lock", track)
    preview = cli("admit", "one", "--feature", "Other", "--new-feature", "--check-only")
    assert preview["feature"]["name"] == "Other"
    assert not locks and path.read_bytes() == before
    cli("switch", "one", "--role", "role-reviewer", "--check-only")
    assert path.name in locks and path.read_bytes() == before


def test_a_first_start_reads_only_the_newest_records(tmp_path, monkeypatch):
    folder = tmp_path / "role-sessions"
    folder.mkdir()
    feature = {"id": "f-" + "a" * 20, "name": "Settler character"}
    for number in range(200):
        path = folder / f"s{number}.json"
        path.write_text(json.dumps({"claude_usage": {"session": f"chat-{number}", "agent": None},
                                    "admitted_at": number, "feature": feature}), encoding="utf-8")
        os.utime(path, (1_000_000 + number,) * 2)
    opened, entry = [], features._chat_entry
    monkeypatch.setattr(features, "_chat_entry", lambda *args: opened.append(args[0]) or entry(*args))
    assert features.inherited(tmp_path, "chat-199", None) == feature
    assert len(opened) == features._READ_AT_ONCE
    opened.clear()
    assert features.inherited(tmp_path, "chat-199", None) == feature
    assert len(opened) == features._READ_AT_ONCE  # It goes on with the older ones.
    for _ in range(3):
        features.inherited(tmp_path, "chat-0", None)
    opened.clear()
    assert features.inherited(tmp_path, "chat-0", None) == feature
    assert not opened
