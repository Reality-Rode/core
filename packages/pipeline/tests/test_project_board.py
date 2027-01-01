from contextlib import closing
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

import pytest

from pipeline import chat_signals, project_board
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import WorkflowController


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _repository(path):
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    (path / "file.txt").write_text(path.name, encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "one")
    return _git(path, "rev-parse", "HEAD")


def _session(data, sid, *, root=None, sha=None, org="default", at="2026-01-02T10:00:00Z", **extra):
    state = {"session_id": sid, "org_id": org, "task": f"Task {sid}", "updated_at": at, "role_id": "role-maker",
             "workflow_id": "delivery", "provider": "openai", **extra}
    if root is not None:
        state["git_baseline"] = {"worktree_root": str(root), "head_sha": sha or "0" * 40}
    path = data / "role-sessions" / f"{sid}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def _run(data, sid, turn, outcome, at, *, org="default", **extra):
    data.mkdir(parents=True, exist_ok=True)
    with (data / "role-runs.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"id": f"run-{sid}-{turn}", "org_id": org, "outcome": outcome,
                              "timestamp": at, **extra}) + "\n")


@pytest.fixture(autouse=True)
def patient_reads(monkeypatch):
    """A busy machine must not turn an ordinary test read into a progress reply."""
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 600)


@pytest.fixture
def root(tmp_path):
    code = tmp_path / "code"
    (code / "knowledge").mkdir(parents=True)
    (code / "data").mkdir()
    return code


def _org(root, org_id="default"):
    if org_id != "default":
        home = root / "orgs" / org_id
        (home / "data").mkdir(parents=True, exist_ok=True)
        if not (home / "org.yaml").exists():
            (home / "org.yaml").write_text(json.dumps({"id": org_id, "name": org_id}), encoding="utf-8")
    return resolve_org(root, org_id)


def _index(root, org_id="default"):
    board = project_board.Board(_org(root, org_id))
    return board.reply({"kind": "index"})


def _items(root, org_id="default", **selector):
    board = project_board.Board(_org(root, org_id))
    return board.reply({"kind": "items", **selector})["items"]


def _save(root, action, org_id="default", **fields):
    org = _org(root, org_id)
    revision = project_board._load_board(org.data_dir)["revision"]
    return project_board.save(org, {"action": action, "revision": revision, **fields})


def _by_name(index, kind="features"):
    return {row["name"]: row for row in index[kind]}


def _records(data):
    return {str(path): path.read_bytes() for path in data.rglob("*")
            if path.is_file() and "project-board" not in path.parts}


def test_worktrees_are_one_project_and_clones_stay_apart(root, tmp_path):
    data = root / "data"
    app = tmp_path / "work" / "my app"
    sha = _repository(app)
    linked = tmp_path / "work" / "linked"
    _git(app, "worktree", "add", "-q", str(linked))
    clone = tmp_path / "other" / "clone"
    clone.parent.mkdir()
    _git(tmp_path, "clone", "-q", str(app), str(clone))
    _session(data, "main", root=app, sha=sha)
    _session(data, "linked", root=linked, sha=sha)
    _session(data, "cloned", root=clone, sha=sha)
    _session(data, "gone", root=tmp_path / "work" / "gone", sha=sha)
    _session(data, "no-root")
    index = _index(root)
    assert sorted((p["name"], p["unsorted"]) for p in index["projects"]) == [
        ("Unknown project", 1), ("clone", 1), ("gone", 1), ("my app", 2),
    ]
    assert str(tmp_path).replace("\\", "\\\\") not in json.dumps(index)


@pytest.mark.parametrize("org_id", ["default", "studio"])
def test_deleted_worktrees_rejoin_only_the_organizations_own_repository(root, tmp_path, monkeypatch, org_id):
    other = tmp_path / "other"
    elsewhere = _repository(other)
    if org_id == "default":
        own = root
        sha = _repository(own)
        data = root / "data"
    else:
        own = tmp_path / "game"
        sha = _repository(own)
        data = _org(root, org_id).data_dir
        (data.parent / "org.yaml").write_text(json.dumps(
            {"id": org_id, "name": org_id, "target_repo": {"path": str(own)}}), encoding="utf-8")
    looked_in = []
    real = project_board._commits_in

    def spy(common, shas):
        looked_in.append(common)
        return real(common, shas)

    monkeypatch.setattr(project_board, "_commits_in", spy)
    _session(data, "live", root=own, sha=sha, org=org_id)
    _session(data, "other", root=other, sha=elsewhere, org=org_id)
    _session(data, "gone", root=tmp_path / "gone", sha=sha, org=org_id)
    _session(data, "lost", root=tmp_path / "lost", sha=elsewhere, org=org_id)
    index = _index(root, org_id)
    assert sorted((p["name"], p["unsorted"]) for p in index["projects"]) == sorted(
        [(own.name, 2), ("lost", 1), ("other", 1)])
    assert looked_in == [(own / ".git").resolve()]


def test_a_failed_commit_lookup_is_not_repeated_on_each_read(root, tmp_path, monkeypatch):
    sha = _repository(root)
    _session(root / "data", "gone", root=tmp_path / "gone", sha=sha)
    calls = []
    monkeypatch.setattr(project_board, "_commits_in", lambda common, shas: calls.append(shas))
    board = project_board.Board(_org(root))
    board.reply({"kind": "index"})
    _session(root / "data", "more", root=tmp_path / "gone-too", sha=sha)
    board.built = None
    assert len(board.reply({"kind": "index"})["projects"]) == 2
    assert len(calls) == 1
    board.git_retry_at = 0
    board.built = None
    board.reply({"kind": "index"})
    assert len(calls) == 2


@pytest.mark.parametrize("share", [
    r"\\host\share\repo", "//host/share/repo", "/\\host\\share\\repo", "\\/host/share/repo",
])
def test_network_paths_named_by_records_are_never_opened(tmp_path, monkeypatch, share):
    touched = []
    for name in ("is_file", "is_dir", "open", "resolve"):
        real = getattr(Path, name)

        def spy(path, *args, _real=real, **kwargs):
            if str(path).replace("\\", "/").startswith("//"):
                touched.append(str(path))
                raise OSError("network access")
            return _real(path, *args, **kwargs)

        monkeypatch.setattr(Path, name, spy)
    assert project_board._common_dir(share) is None
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / ".git").write_text(f"gitdir: {share}\n", encoding="utf-8")
    assert project_board._common_dir(str(checkout)) is None
    (checkout / ".git").unlink()
    (checkout / ".git").mkdir()
    (checkout / ".git" / "commondir").write_text(share + "\n", encoding="utf-8")
    assert project_board._common_dir(str(checkout)) is None
    assert touched == []


def test_bare_repository_and_foreign_path_styles_do_not_fail(root, tmp_path):
    bare = tmp_path / "shared.git"
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    pointer = tmp_path / "checkout"
    pointer.mkdir()
    (pointer / ".git").write_text(f"gitdir: {bare}\n", encoding="utf-8")
    _session(root / "data", "bare", root=pointer)
    _session(root / "data", "windows", root="Z:\\absent\\Windows Folder")
    _session(root / "data", "posix", root="/absent/posix-folder")
    _session(root / "data", "share", root="\\\\server\\share\\repo")
    names = {p["name"] for p in _index(root)["projects"]}
    assert names == {"shared", "Windows Folder", "posix-folder", "repo"}


def test_grouping_names_move_priority_and_unsorted(root):
    data = root / "data"
    _session(data, "early", workflow_run_id="run-1", task="Claude Code session", at="2026-01-01T00:00:00Z")
    _session(data, "named", workflow_run_id="run-1", task="Build the   map " + "x" * 200, at="2026-01-02T00:00:00Z")
    _session(data, "other", workflow_run_id="run-2", task="", at="2026-01-03T00:00:00Z")
    _session(data, "loose", task=None, at="2026-01-04T00:00:00Z")
    index = _index(root)
    assert [f["sessions"] for f in index["features"]] == [1, 2]
    run_two, run_one = index["features"]
    assert run_two["name"] == "Unnamed feature"
    assert run_one["name"].startswith("Build the map x") and len(run_one["name"]) == 90
    assert index["projects"][0]["unsorted"] == 1
    assert index["projects"][0]["unsorted_last_activity"].startswith("2026-01-04")

    moving = next(i for i in _items(root, feature=run_one["id"]) if i["session_id"] == "early")
    assert moving["moved"] is False
    _save(root, "move", items=[moving["key"]], feature_id=run_two["id"])
    assert [i["moved"] for i in _items(root, feature=run_two["id"]) if i["session_id"] == "early"] == [True]
    _save(root, "move", items=[moving["key"]], feature_id=None)
    assert {i["session_id"] for i in _items(root, unsorted=index["projects"][0]["id"])} == {"early", "loose"}
    _save(root, "move", items=[moving["key"]], feature_id=run_one["id"])
    assert project_board._load_board(data)["moves"] == {}


def test_choices_survive_a_new_process_and_records_are_never_changed(root):
    data = root / "data"
    _session(data, "a", workflow_run_id="run-a", at="2026-01-01T00:00:00Z")
    _session(data, "b", workflow_run_id="run-b", at="2026-01-02T00:00:00Z")
    _session(data, "c", at="2026-01-03T00:00:00Z")
    _run(data, "a", 1, "passed", "2026-01-01T00:00:00Z")
    before = _records(data)
    index = _index(root)
    features = _by_name(index)
    a, b = features["Task a"]["id"], features["Task b"]["id"]
    project = index["projects"][0]["id"]
    key = _items(root, unsorted=project)[0]["key"]

    def command(body):
        line = json.dumps({"kind": "save", "org": "default", "request": body})
        done = subprocess.run(
            [sys.executable, "-B", "-P", "-m", "pipeline.project_board", "--repo", str(root), "serve"],
            input=line + "\n", capture_output=True, text=True, cwd=root,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
        )
        assert done.stderr == ""
        return json.loads(done.stdout)["data"]

    assert command({"action": "rename_project", "revision": 0, "project_id": project, "name": " Game "}) == {
        "ok": True, "revision": 1}
    assert command({"action": "rename", "revision": 1, "feature_id": a, "name": "Castle"})["ok"]
    stale = command({"action": "rename", "revision": 1, "feature_id": a, "name": "Lost"})
    assert not stale["ok"] and stale["error"].startswith("The board changed.")
    assert command({"action": "merge", "revision": 2, "feature_id": b, "into": a})["feature_id"] == a
    created = command({"action": "create", "revision": 3, "name": "Market", "items": [key]})["feature_id"]
    assert command({"action": "done", "revision": 4, "feature_id": a, "done": True})["ok"]

    index = _index(root)
    assert index["revision"] == 5 and index["projects"][0]["name"] == "Game" and index["projects"][0]["named"]
    features = _by_name(index)
    assert set(features) == {"Castle", "Market"}
    assert features["Castle"]["merged"] == [{"id": b, "name": "Task b"}]
    assert features["Castle"]["sessions"] == 2 and features["Castle"]["done_at"].endswith("Z")
    assert features["Market"]["id"] == created

    with pytest.raises(project_board.BoardError):
        _save(root, "merge", feature_id=a, into=b)
    _save(root, "unmerge", feature_id=b)
    _save(root, "rename", feature_id=a, name="")
    _save(root, "done", feature_id=a, done=False)
    index = _index(root)
    assert set(_by_name(index)) == {"Task a", "Task b", "Market"}
    assert all(f["done_at"] is None and not f["merged"] for f in index["features"])
    assert _records(data) == before


def test_sessions_use_saved_names_without_expanding_index(root):
    path = _session(root / "data", "saved_name", session_id="another:id", workflow_run_id="job", task="Make a map")
    before = path.read_bytes()
    boards = {}
    request = {"kind": "sessions", "org": "default"}
    reply = project_board._request(root, boards, request)
    feature, = reply["features"]
    index = _index(root)
    assert index["features"][0]["sessions"] == 1
    assert "saved_name" not in json.dumps(index)
    assert feature["project_id"] == index["projects"][0]["id"]
    assert feature["sessions"] == ["saved_name"]
    assert _items(root, feature=feature["id"])[0]["file_stem"] == "saved_name"
    with pytest.raises(ValueError):
        project_board._request(root, boards, {**request, "request": {"action": "move"}})
    assert path.read_bytes() == before


def test_same_filename_in_distinct_worktrees_is_shared(root):
    _repository(root)
    linked = root.parent / "code-linked"
    _git(root, "worktree", "add", "-q", str(linked))
    _session(root / "data", "chat_1", session_id="chat:1", workflow_run_id="job")
    _session(linked / "data", "chat_1", session_id="chat_1")
    reply = project_board._request(root, {}, {"kind": "sessions", "org": "default"})
    feature, = reply["features"]
    assert feature["shared_sessions"] == ["chat_1"]
    assert _items(root, feature=feature["id"])[0]["shared_stem"]


def test_sessions_follow_moves_and_merges(root):
    for name in ("one", "two", "three"):
        _session(root / "data", name, workflow_run_id=name)
    boards = {}
    request = {"kind": "sessions", "org": "default"}

    def read(**extra):
        return project_board._request(root, boards, {**request, **extra})

    first = read()
    assert first["version"] == _index(root)["version"]
    assert read(version=first["version"]) == {"unchanged": True}
    ids = {f["sessions"][0]: f["id"] for f in first["features"]}
    key = _items(root, feature=ids["one"])[0]["key"]
    _save(root, "move", items=[key], feature_id=ids["two"])
    moved = read(version=first["version"])
    assert any(set(f["sessions"]) == {"one", "two"} for f in moved["features"])
    _save(root, "merge", feature_id=ids["two"], into=ids["three"])
    final = read(version=moved["version"])
    target = next(f for f in final["features"] if f["id"] == ids["three"])
    assert set(target["sessions"]) == set(ids)
    assert target["managed_runs"] == []


def test_merge_chains_and_cycles(root):
    for name in "abc":
        _session(root / "data", name, workflow_run_id=name)
    ids = {f["name"][-1]: f["id"] for f in _index(root)["features"]}
    _save(root, "merge", feature_id=ids["a"], into=ids["b"])
    _save(root, "merge", feature_id=ids["b"], into=ids["c"])
    with pytest.raises(project_board.BoardError, match="itself"):
        _save(root, "merge", feature_id=ids["c"], into=ids["a"])
    with pytest.raises(project_board.BoardError, match="itself"):
        _save(root, "merge", feature_id=ids["c"], into=ids["c"])
    feature, = _index(root)["features"]
    assert feature["id"] == ids["c"] and {m["id"] for m in feature["merged"]} == {ids["a"], ids["b"]}


def test_invalid_requests_change_nothing(root):
    _session(root / "data", "a", workflow_run_id="a")
    _session(root / "data", "b")
    index = _index(root)
    fid, pid = index["features"][0]["id"], index["projects"][0]["id"]
    key = _items(root, feature=fid)[0]["key"]
    org = _org(root)
    bad = [
        None, [], {"action": "rename"}, {"action": [], "revision": 0},
        {"action": "rename", "revision": True, "feature_id": fid, "name": "x"},
        {"action": "rename", "revision": 0, "feature_id": fid, "name": "x", "extra": 1},
        {"action": "rename", "revision": 0, "feature_id": "f-missing", "name": "x"},
        {"action": "rename", "revision": 0, "feature_id": [], "name": "x"},
        {"action": "rename", "revision": 0, "feature_id": fid, "name": "x\ny"},
        {"action": "rename", "revision": 0, "feature_id": fid, "name": "x" * 121},
        {"action": "rename", "revision": 0, "feature_id": fid, "name": 5},
        {"action": "rename_project", "revision": 0, "project_id": "p-missing", "name": "x"},
        {"action": "create", "revision": 0, "name": "", "items": [key]},
        {"action": "create", "revision": 0, "name": "x", "items": []},
        {"action": "create", "revision": 0, "name": "x", "items": [key] * 501},
        {"action": "move", "revision": 0, "items": ["i-missing"], "feature_id": None},
        {"action": "move", "revision": 0, "items": [{}], "feature_id": None},
        {"action": "move", "revision": 0, "items": [key], "feature_id": pid},
        {"action": "unmerge", "revision": 0, "feature_id": fid},
        {"action": "done", "revision": 0, "feature_id": fid, "done": 1},
    ]
    for request in bad:
        with pytest.raises(project_board.BoardError):
            project_board.save(org, request)
    assert not (root / "data" / "project-board" / "board.json").exists()


def test_attention_and_results(root):
    data = root / "data"

    def feature(name, rows, history=()):
        _session(data, name, workflow_run_id=name,
                 rework_history=[{"ts": at} for at in history])
        for turn, (outcome, day) in enumerate(rows):
            _run(data, name, turn, outcome, f"2026-01-{day:02}T00:00:00Z")

    feature("failed", [("passed", 1), ("failed", 2), ("unknown", 3)])
    feature("recovered", [("failed", 1), ("passed", 2), ("unknown", 3)])
    feature("unproven", [("unknown", 1)])
    feature("sent", [("passed", 1)], ["2026-01-02T00:00:00Z"])
    feature("resent", [("passed", 3)], ["2026-01-02T00:00:00Z"])
    _session(data, "legacy", workflow_run_id="legacy")
    with (data / "role-runs.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"id": "run-legacy-1", "timestamp": "2026-01-01T00:00:00Z", "passed": False,
                              "faults": ["missing-usage"]}) + "\n")
        log.write('[]\n{"id": 7}\n{"id": "run-legacy-2", "faults": 3, "timestamp": "2026-01-01T00:00:00Z"}\nnot json\n')
    features = _by_name(_index(root))
    seen = {name[5:]: (f["attention"], (f["last_result"] or {}).get("outcome")) for name, f in features.items()}
    assert seen == {
        "failed": ("failed", "failed"), "recovered": (None, "passed"), "unproven": (None, None),
        "sent": ("sent_back", "passed"), "resent": (None, "passed"), "legacy": (None, "passed"),
    }
    assert features["Task sent"]["sent_back_at"].startswith("2026-01-02")


def test_other_organizations_experiments_and_unreadable_records_are_left_out(root):
    data = root / "data"
    studio = _org(root, "studio").data_dir
    _session(data, "mine", at="2026-01-01T00:00:00Z")
    _session(data, "theirs", org="studio", task="private studio work")
    _run(data, "mine", 1, "failed", "2026-01-05T00:00:00Z", org="studio")
    _run(data, "mine", 2, "failed", "2026-01-05T00:00:00Z", experiment_id="exp-1")
    _session(data, "trial", experiment_id="exp-1", task="blind trial")
    _session(data / "experiments" / "sessions", "folder-trial", task="blind trial")
    _session(studio, "studio-one", org="studio", task="studio work")
    _session(studio, "stray", task="default work")
    folder = data / "role-sessions"
    (folder / "partial.json").write_text('{"session_id":', encoding="utf-8")
    (folder / "list.json").write_text("[]", encoding="utf-8")
    (folder / "deep.json").write_text("[" * 100_000, encoding="utf-8")
    (folder / "bytes.json").write_bytes(b"\xff\xfe\x00")
    (folder / "digits.json").write_text('{"turn": ' + "9" * 5000 + "}", encoding="utf-8")
    (folder / "directory.json").mkdir()
    _session(data, "odd", task={"not": "text"}, updated_at=float("nan"), turn=float("inf"), step="x",
             git_baseline="nope", rework_history={"a": 1}, role_id=["x"], workflow_run_id=9)
    try:
        (folder / "link.json").symlink_to(studio / "role-sessions" / "studio-one.json")
    except OSError:
        pass  # Creating links needs a privilege on some Windows hosts.

    index = _index(root)
    project, = index["projects"]
    assert project["unsorted"] == 2 and not index["features"]
    items = _items(root, unsorted=project["id"])
    assert {i["session_id"] for i in items} == {"mine", "odd"}
    assert all(i["last_result"] is None for i in items)
    other = _index(root, "studio")
    assert [i["session_id"] for i in _items(root, "studio", unsorted=other["projects"][0]["id"])] == ["studio-one"]


def test_no_reply_contains_a_local_path_or_secret(root, tmp_path):
    repo = tmp_path / "secret place" / "game"
    sha = _repository(repo)
    task = f"Fix {repo}{os.sep}file.py and /home/someone/notes.txt API_KEY=abcdef123456 but keep /api/orgs"
    _session(root / "data", "a", root=repo, sha=sha, task=task, workflow_run_id=str(repo), role_id=str(repo))
    index = _index(root)
    feature, = index["features"]
    text = json.dumps([index, _items(root, feature=feature["id"])])
    for leaked in ("secret place", "someone", "abcdef123456"):
        assert leaked not in text
    assert "/api/orgs" in text and index["projects"][0]["name"] == "game"


@pytest.mark.parametrize("path", [
    "/c/Users/someone/game/a.py", "/d/someone/a.py", "//server/share/someone/a.py", "/Applications/someone/a",
    "/workspaces/someone/a.py", "file:/home/someone/a.py", "file:///c:/someone/a.py", r"\Users\someone\a.py",
    r"\\server\share\someone", "at:/home/someone/a.py", r"C:\Program Files\someone\a.py", "~/someone/a.py",
])
def test_local_paths_are_hidden(path):
    text = project_board._text(f"Fix {path} today")
    assert "someone" not in text and "[path]" in text and text.endswith("today")
    assert project_board._private(path)


@pytest.mark.parametrize("text", [
    "and/or", "Open /projects and /api/orgs", "Read http://host.invalid/data/x", "a // comment",
    "Ratio 1/2 of N/A", r"Match \d+\w in the text", "Home/users page", "Docs: https://example.invalid/c/a",
])
def test_ordinary_text_is_not_taken_for_a_path(text):
    assert project_board._text(text) == text and not project_board._private(text)


@pytest.mark.parametrize("piece", ["/", "\\", "//a", "a ", "/c/", "C:\\a b ", "file:", " \\Users\\"])
def test_path_hiding_stays_fast_on_repetitive_text(piece):
    start = time.perf_counter()
    project_board._PATHS.sub("[path]", (piece * 4000)[:4000])
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize("name", [
    "Password: reset flow", "API_KEY=abcdef123456", r"See C:\Users\someone\x.txt", "Fix /home/someone/x",
])
def test_names_that_cleaning_would_change_are_refused_and_never_shown(root, name):
    _session(root / "data", "a", workflow_run_id="a")
    index = _index(root)
    fid, pid = index["features"][0]["id"], index["projects"][0]["id"]
    for request in ({"action": "rename", "feature_id": fid, "name": name},
                    {"action": "rename_project", "project_id": pid, "name": name}):
        with pytest.raises(project_board.BoardError, match="passwords, keys or file paths"):
            _save(root, request.pop("action"), **request)
    # A hand-edited file is not trusted either.
    path = root / "data" / "project-board" / "board.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"schema": 1, "revision": 0, "names": {fid: name}, "projects": {pid: name},
                                "moves": {}, "merged": {}, "done": {}}), encoding="utf-8")
    index = _index(root)
    assert name not in (index["features"][0]["name"], index["projects"][0]["name"])
    assert not index["features"][0]["named"] and not index["projects"][0]["named"]


def test_saved_names_are_shown_exactly_as_accepted(root):
    _session(root / "data", "a", workflow_run_id="a")
    fid = _index(root)["features"][0]["id"]
    for name in ("Token budget  and/or /projects", "Secrets policy"):
        _save(root, "rename", feature_id=fid, name=name)
        assert _index(root)["features"][0]["name"] == name


def test_moved_in_items_do_not_rename_a_feature_or_move_it(root):
    data = root / "data"
    _session(data, "old", root="/absent/first", at="2026-01-01T00:00:00Z")
    _session(data, "own", root="/absent/second", workflow_run_id="run", at="2026-02-01T00:00:00Z")
    index = _index(root)
    feature, = index["features"]
    first = next(p for p in index["projects"] if p["name"] == "first")
    key = _items(root, unsorted=first["id"])[0]["key"]
    _save(root, "move", items=[key], feature_id=feature["id"])
    moved, = _index(root)["features"]
    assert (moved["name"], moved["project_id"], moved["sessions"]) == ("Task own", feature["project_id"], 2)
    # With nothing of its own left, the moved items describe it.
    own = next(i for i in _items(root, feature=feature["id"]) if i["session_id"] == "own")
    _save(root, "move", items=[own["key"]], feature_id=None)
    only, = _index(root)["features"]
    assert (only["name"], only["project_id"]) == ("Task old", first["id"])


def test_managed_runs_group_by_run_and_hide_their_compatibility_sessions(root):
    knowledge = root / "knowledge"
    front = {"source": "fixture", "owner": "fixture", "confidence": 1.0, "effective_from": "2025-01-01"}

    def document(name, meta):
        path = knowledge / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\n{json.dumps({**front, **meta})}\n---\nFixture.\n", encoding="utf-8")

    document("role-maker.md", {"id": "role-maker", "type": "role"})
    document("workflows/managed.md", {
        "id": "managed", "type": "workflow", "schema_version": 2, "default": True,
        "steps": [{"step_id": "first", "role_id": "role-maker", "required_policy_ids": [], "exclusive_paths": [],
                   "output_contract": "report", "required_checks": ["artifact-nonempty"], "attempt_limit": 2}],
        "budgets": {"max_corrective_retries_per_edge": 2, "max_rejection_events": 4, "max_transport_retries": 2},
        "completion": {"hook_id": "none", "require_all_steps_accepted": True},
    })
    repo = root.parent / "target"
    _repository(repo)
    WorkflowController(
        organization_id="default", repository=repo, knowledge_dir=knowledge, data_dir=root / "data",
        default_workflow_id="managed",
    ).start("managed-run", "Private managed task text")
    _session(root / "data", "compat", workflow_run_id="managed-run")
    index = _index(root)
    feature, = index["features"]
    assert (feature["managed_runs"], feature["sessions"], feature["name"]) == (1, 0, "managed")
    assert index["projects"][0]["name"] == "target"
    item, = _items(root, feature=feature["id"])
    reply = project_board._request(root, {}, {"org": "default", "kind": "sessions"})
    assert reply["features"][0]["managed_runs"] == ["managed-run"]
    assert reply["features"][0]["sessions"] == []
    assert (item["kind"], item["run_id"], item["session_id"]) == ("managed_run", "managed-run", None)
    assert "Private managed" not in json.dumps([index, item])


def test_corrupt_board_is_reported_and_never_overwritten(root):
    _session(root / "data", "a", workflow_run_id="a")
    index = _index(root)
    path = root / "data" / "project-board" / "board.json"
    path.parent.mkdir(exist_ok=True)
    def board(**maps):
        empty = {key: {} for key in ("names", "projects", "moves", "merged", "done")}
        return json.dumps({"schema": 1, "revision": 0, **empty, **maps})

    fid = index["features"][0]["id"]
    for content in ("{", "[]", '{"schema":1,"revision":0}', board(names={fid: 1}), board(names={"/home/x": "y"}),
                    board(merged={fid: "/home/x"}), board(moves={"i-" + "0" * 20: "secret"})):
        path.write_text(content, encoding="utf-8")
        with pytest.raises(project_board.BoardUnreadable):
            _index(root)
        with pytest.raises(project_board.BoardUnreadable):
            project_board.save(_org(root), {"action": "rename", "revision": 0, "name": "x",
                                            "feature_id": index["features"][0]["id"]})
        assert path.read_text(encoding="utf-8") == content


def test_cache_is_reused_rebuilt_and_changed_files_are_reread(root, monkeypatch):
    data = root / "data"
    first = _session(data, "a", workflow_run_id="a")
    _session(data, "b", workflow_run_id="b")
    _run(data, "a", 1, "passed", "2026-01-01T00:00:00Z")
    read = []
    real = project_board._read_snapshot

    def spy(path):
        read.append(path.name)
        return real(path)

    monkeypatch.setattr(project_board, "_read_snapshot", spy)

    def server():
        return project_board.Board(_org(root), write_cache=True)

    board = server()
    version = board.reply({"kind": "index"})["version"]
    cache = data / "project-board" / "index-cache.json"
    written = cache.stat().st_mtime_ns
    assert sorted(read) == ["a.json", "b.json", "index-cache.json", "role-runs.jsonl"]
    read.clear()
    assert board.reply({"kind": "index", "version": version}) == {"unchanged": True}
    assert read == [] and cache.stat().st_mtime_ns == written

    assert server().reply({"kind": "index", "version": version}) == {"unchanged": True}
    assert read == ["index-cache.json"]

    read.clear()
    _session(data, "a", workflow_run_id="a", task="A longer changed task", at="2026-01-03T00:00:00Z")
    assert board.reply({"kind": "index", "version": version})["version"] != version
    assert read == ["a.json"]
    assert "A longer changed task" in _by_name(board.reply({"kind": "index"}))

    first.unlink()
    assert len(server().reply({"kind": "index"})["features"]) == 1
    saved = json.loads(cache.read_text(encoding="utf-8"))
    wrong = []
    for field, value in (("title", 5), ("turn", "1"), ("sha", "--all"), ("experiment", None)):
        damaged = json.loads(json.dumps(saved))
        for path, entry in damaged["files"].items():
            if path.endswith(".json"):
                entry[2][field] = value
        wrong.append(json.dumps(damaged))
    for content in ("{", '{"schema":1,"org":"default","files":[]}',
                    '{"schema":1,"org":"default","files":{"x":[1,2,{"sid":[]}]}}', *wrong):
        cache.write_text(content, encoding="utf-8")
        read.clear()
        assert len(server().reply({"kind": "index"})["features"]) == 1
        assert "b.json" in read and json.loads(cache.read_text(encoding="utf-8"))["files"]


def test_an_unexpected_build_error_drops_the_cache_and_rebuilds_once(root, monkeypatch):
    _session(root / "data", "a", workflow_run_id="a")
    project_board.Board(_org(root), write_cache=True).reply({"kind": "index"})
    real = project_board._assemble
    failures = []

    def fail_once(*args):
        if not failures:
            failures.append(1)
            raise KeyError("damaged")
        return real(*args)

    monkeypatch.setattr(project_board, "_assemble", fail_once)
    board = project_board.Board(_org(root), write_cache=True)
    assert len(board.reply({"kind": "index"})["features"]) == 1
    monkeypatch.setattr(project_board, "_assemble", lambda *args: {}["always"])
    board.built = None
    with pytest.raises(KeyError):
        board.reply({"kind": "index"})


def test_a_failed_or_half_written_read_keeps_known_work_and_retries(root, monkeypatch):
    data = root / "data"
    path = _session(data, "a", workflow_run_id="a")
    board = project_board.Board(_org(root))
    version = board.reply({"kind": "index"})["version"]
    _session(data, "a", workflow_run_id="a", task="Finished writing")
    full = path.read_text(encoding="utf-8")
    real = project_board._read_snapshot

    def locked(target):
        raise ValueError("unstable")

    monkeypatch.setattr(project_board, "_read_snapshot", locked)
    assert board.reply({"kind": "index"})["version"] == version and board.built is None
    monkeypatch.setattr(project_board, "_read_snapshot", real)
    stamp = path.stat()
    path.write_text(full[:20].ljust(len(full)), encoding="utf-8")
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert board.reply({"kind": "index"})["version"] == version and board.built is None
    # Same size and time as the half-written state, as a coarse file system can report.
    path.write_text(full, encoding="utf-8")
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert "Finished writing" in _by_name(board.reply({"kind": "index"}))
    assert board.built is not None


def test_a_file_that_stays_broken_stops_being_read(root, monkeypatch):
    _session(root / "data", "a", workflow_run_id="a")
    (root / "data" / "role-sessions" / "broken.json").write_text("{", encoding="utf-8")
    board = project_board.Board(_org(root))
    for _ in range(project_board._PARSE_ATTEMPTS):
        board.reply({"kind": "index"})
    assert board.built is not None
    monkeypatch.setattr(project_board, "_read_snapshot", lambda path: pytest.fail("read again"))
    board.built = None
    board.reply({"kind": "index"})


def test_cached_titles_are_cleaned_when_loaded(root):
    _session(root / "data", "a", workflow_run_id="a")
    project_board.Board(_org(root), write_cache=True).reply({"kind": "index"})
    cache = root / "data" / "project-board" / "index-cache.json"
    saved = json.loads(cache.read_text(encoding="utf-8"))
    for entry in saved["files"].values():
        entry[2]["title"] = "See /home/someone/x " + "y" * 200
    cache.write_text(json.dumps(saved), encoding="utf-8")
    name = _index(root)["features"][0]["name"]
    assert name.startswith("See [path] y") and len(name) == 90


def test_a_long_merge_chain_is_resolved_quickly(root):
    _session(root / "data", "a", workflow_run_id="a")
    start = _index(root)["features"][0]["id"]
    chain = [start, *(f"f-{n:020x}" for n in range(3000))]
    board = {"schema": 1, "revision": 0, "names": {}, "projects": {}, "moves": {}, "done": {},
             "merged": dict(zip(chain, chain[1:]))}
    path = root / "data" / "project-board" / "board.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(board), encoding="utf-8")
    began = time.perf_counter()
    feature, = _index(root)["features"]
    assert time.perf_counter() - began < 2
    assert feature["id"] == chain[-1] and len(feature["merged"]) == 3000


def test_a_managed_run_without_a_text_id_is_skipped(root):
    with closing(sqlite3.connect(root / "data" / project_board.STORE_FILENAME)) as db, db:
        db.execute("CREATE TABLE runs (run_id, organization_id, state)")
        db.execute("CREATE TABLE assignments (run_id, snapshot)")
        db.execute("CREATE TABLE events (run_id, record)")
        for run_id in (b"\x00\xff", "good"):
            db.execute("INSERT INTO runs VALUES (?, 'default', ?)", (run_id, '{"workflow_id":"managed"}'))
    feature, = _index(root)["features"]
    assert feature["managed_runs"] == 1


def _many_sessions(data, count=40):
    for n in range(count):
        _session(data, f"s{n:02}", workflow_run_id=f"run-{n % 4}", at=f"2026-01-01T00:00:{n:02}Z")


def test_a_stopped_first_read_resumes_from_the_partial_cache(root, monkeypatch):
    data = root / "data"
    _many_sessions(data)
    monkeypatch.setattr(project_board, "_CHECKPOINT_SECONDS", 0)
    real = project_board._session_facts
    parsed = []

    def stop_partway(raw, stem, *args):
        if len(parsed) == 25:
            raise KeyboardInterrupt  # Stands for the server stopping the process.
        parsed.append(stem)
        return real(raw, stem, *args)

    monkeypatch.setattr(project_board, "_session_facts", stop_partway)
    with pytest.raises(KeyboardInterrupt):
        project_board.Board(_org(root), write_cache=True).reply({"kind": "index"})
    first, parsed[:] = set(parsed), []
    monkeypatch.setattr(project_board, "_session_facts",
                        lambda raw, stem, *args: parsed.append(stem) or real(raw, stem, *args))
    index = project_board.Board(_org(root), write_cache=True).reply({"kind": "index"})
    assert sum(f["sessions"] for f in index["features"]) == 40
    assert len(first) == 25 and len(parsed) == 15 and not first & set(parsed)


def test_reading_ahead_gives_the_same_result_as_reading_one_at_a_time(root, monkeypatch):
    data = root / "data"
    _many_sessions(data)
    (data / "role-sessions" / "s07.json").write_text("{", encoding="utf-8")
    real = project_board._read_snapshot

    def locked(path):
        if path.name == "s21.json":
            raise ValueError("unstable")
        return real(path)

    monkeypatch.setattr(project_board, "_read_snapshot", locked)

    def read(readers):
        monkeypatch.setattr(project_board, "_READERS", readers)
        board = project_board.Board(_org(root))
        reply = board.reply({"kind": "index"})
        return reply, list(board.files.items()), board.built

    together, one_at_a_time = read(8), read(1000)
    assert together == one_at_a_time
    assert sum(f["sessions"] for f in together[0]["features"]) == 38 and together[2] is None


def _slow_reads(monkeypatch, delay):
    """Make each file slow to open and count how often it is opened."""
    real = project_board._read_snapshot
    opened = []

    def slow(path):
        if path.parent.name == "role-sessions":
            opened.append(path.name)
            time.sleep(delay(path.name))
        return real(path)

    monkeypatch.setattr(project_board, "_read_snapshot", slow)
    return opened


def test_sessions_first_read_reports_progress(root, monkeypatch):
    _many_sessions(root / "data")
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 0)
    _slow_reads(monkeypatch, lambda name: 0.02)
    reply = project_board._request(root, {}, {"kind": "sessions", "org": "default"})
    assert set(reply) == {"reading"}
    assert reply["reading"]["total"] == 40


def _until_board(root, boards):
    replies = []
    while not replies or "reading" in replies[-1]:
        replies.append(project_board._request(root, boards, {"kind": "index", "org": "default"}))
        assert len(replies) < 100
    return replies


@pytest.mark.parametrize("delay", [lambda name: 0.02, lambda name: 0.3 if name == "s03.json" else 0])
def test_a_first_read_over_budget_reports_progress_then_the_whole_board(root, monkeypatch, delay):
    _many_sessions(root / "data")
    whole = _index(root)
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 0)
    opened = _slow_reads(monkeypatch, delay)
    boards = {}
    *progress, board = _until_board(root, boards)
    done = [reply["reading"]["done"] for reply in progress]
    assert progress and done == sorted(set(done)) and done[0] >= project_board._READERS
    assert all(set(reply) == {"reading"} and reply["reading"]["total"] == 40 for reply in progress)
    assert board == whole
    assert sorted(opened) == [f"s{n:02}.json" for n in range(40)]
    # Once there is a board, a later change is read to the end.
    for n in range(40):
        _session(root / "data", f"s{n:02}", workflow_run_id="again")
    assert "features" in project_board._request(root, boards, {"kind": "index", "org": "default"})


def test_a_save_before_there_is_a_board_is_refused_in_time(root, monkeypatch):
    _many_sessions(root / "data")
    fid = _index(root)["features"][0]["id"]
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 0)
    opened = _slow_reads(monkeypatch, lambda name: 0.02)
    boards = {}
    request = {"action": "rename", "revision": 0, "feature_id": fid, "name": "Castle"}
    save = {"kind": "save", "org": "default", "request": request}
    assert project_board._request(root, boards, save) == {
        "ok": False, "error": "Your records are still being read. Try again in a moment."}
    assert len(opened) < 40 and not (root / "data" / "project-board" / "board.json").exists()
    _until_board(root, boards)
    assert project_board._request(root, boards, save)["ok"]
    # A direct call is not limited: it reads everything.
    assert project_board.save(_org(root), {**request, "revision": 1, "name": "Tower"})["ok"]


def test_a_build_that_always_fails_is_reported_after_one_restart(root, monkeypatch):
    _many_sessions(root / "data")
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 0)
    opened = _slow_reads(monkeypatch, lambda name: 0.01)
    monkeypatch.setattr(project_board, "_assemble", lambda *args: {}["always"])
    boards, replies = {}, 0
    with pytest.raises(KeyError):
        while replies < 30:
            project_board._request(root, boards, {"kind": "index", "org": "default"})
            replies += 1
    assert replies < 12 and len(opened) <= 80
    reads = len(opened)
    for _ in range(3):
        with pytest.raises(KeyError):
            project_board._request(root, boards, {"kind": "index", "org": "default"})
    assert len(opened) == reads


def _timed(root, boards):
    start = time.perf_counter()
    reply = project_board._request(root, boards, {"kind": "index", "org": "default"})
    return reply, time.perf_counter() - start


def test_many_slow_unreadable_files_never_hold_up_a_reply(root, monkeypatch):
    _many_sessions(root / "data", 80)
    real = project_board._read_snapshot
    attempts = []

    def unreadable(path):
        if path.parent.name == "role-sessions" and int(path.stem[1:]) < 60:
            attempts.append(path.name)
            time.sleep(0.2)
            raise ValueError("unstable")
        return real(path)

    monkeypatch.setattr(project_board, "_read_snapshot", unreadable)
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 0.3)
    boards, took = {}, []
    reply = {"reading": None}
    while "reading" in reply:
        reply, seconds = _timed(root, boards)
        took.append(seconds)
        assert len(took) < 30
    # Each failed file was tried once, and the board shows what could be read.
    assert len(attempts) == 60 and sum(f["sessions"] for f in reply["features"]) == 20
    attempts.clear()
    for _ in range(8):
        before = len(attempts)
        reply, seconds = _timed(root, boards)
        took.append(seconds)
        assert 8 <= len(attempts) - before <= 32  # Only some of the failed files per reply.
    # Retries take turns, so each file gets another chance. All of them at once would take 1.6 seconds.
    assert len(set(attempts)) == 60 and boards["default"].built is None
    print(f"longest reply {max(took):.2f} s")
    assert max(took) < 3


def test_files_that_keep_changing_do_not_keep_the_first_read_going(root, monkeypatch):
    _many_sessions(root / "data")
    real = project_board._read_snapshot
    changes = []

    def churning(path):
        result = real(path)
        if path.parent.name == "role-sessions":
            time.sleep(0.02)
            if int(path.stem[1:]) < 20:
                changes.append(1)
                os.utime(path, ns=(len(changes) * 10**9, len(changes) * 10**9))
        return result

    monkeypatch.setattr(project_board, "_read_snapshot", churning)
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 0)
    boards = {}
    replies = _until_board(root, boards)
    assert len(replies) <= 6 and sum(f["sessions"] for f in replies[-1]["features"]) == 40


def test_default_reads_linked_worktree_data_once_per_session(root):
    _repository(root)
    linked = root.parent / "code-linked"
    _git(root, "worktree", "add", "-q", str(linked))
    _session(root / "data", "same", at="2026-01-01T00:00:00Z", task="Old")
    _session(linked / "data", "same", at="2026-01-02T00:00:00Z", task="New")
    _run(linked / "data", "same", 1, "failed", "2026-01-02T00:00:00Z")
    project, = _index(root)["projects"]
    item, = _items(root, unsorted=project["id"])
    assert item["title"] == "New" and item["last_result"]["outcome"] == "failed"


def test_protocol_reports_unchanged_missing_unreadable_and_unavailable(root):
    _session(root / "data", "a", workflow_run_id="a")

    def exchange(*requests):
        sink = io.BytesIO()
        lines = [r if isinstance(r, bytes) else json.dumps(r).encode() for r in requests]
        project_board.serve(root, io.BytesIO(b"\n".join(lines) + b"\n"), sink)
        return [json.loads(line) for line in sink.getvalue().decode("ascii").splitlines()]

    index, = exchange({"kind": "index", "org": "default"})
    version, fid = index["data"]["version"], index["data"]["features"][0]["id"]
    replies = exchange(
        {"kind": "index", "org": "default", "version": version},
        {"kind": "items", "org": "default", "feature": fid},
        {"kind": "items", "org": "default", "feature": "f-missing"},
        {"kind": "items", "org": "default", "unsorted": "p-missing"},
        {"kind": "index", "org": "missing"},
        {"kind": "items", "org": "default"},
        {"kind": "index", "org": "default", "repo": "x"},
        b"[bad", b" " * 200_000,
    )
    assert replies[0] == {"ok": True, "data": {"unchanged": True}}
    assert replies[1]["data"]["version"] == version and len(replies[1]["data"]["items"]) == 1
    assert replies[2] == replies[3] == {"ok": True, "data": {"notFound": True}}
    assert replies[4:] == [{"ok": False, "error": "unavailable"}] * 5
    save = {"kind": "save", "org": "default"}
    rename = {"action": "rename", "revision": 0, "feature_id": fid, "name": "Castle " + "x" * 100}
    refused, saved = exchange({**save, "request": []}, {**save, "request": rename})
    assert refused["data"] == {"ok": False, "error": "Invalid project board request."}
    assert saved["data"] == {"ok": True, "revision": 1, "feature_id": fid}
    path = root / "data" / "project-board" / "board.json"
    path.write_text("{", encoding="utf-8")
    broken, = exchange({**save, "request": rename})
    assert broken["data"]["ok"] is False and "board file" in broken["data"]["error"]
    assert exchange({"kind": "index", "org": "default"}) == [{"ok": True, "data": {"error": "board_unreadable"}}]


def test_a_redirected_board_folder_is_refused(root, tmp_path):
    _session(root / "data", "a", workflow_run_id="a")
    fid = _index(root)["features"][0]["id"]
    outside = tmp_path / "outside"
    outside.mkdir()
    shutil.rmtree(root / "data" / "project-board", ignore_errors=True)
    folder = root / "data" / "project-board"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(folder), str(outside)], check=True, capture_output=True)
    else:
        folder.symlink_to(outside, target_is_directory=True)
    with pytest.raises((ValueError, OSError)):
        _save(root, "rename", feature_id=fid, name="x")
    with pytest.raises(project_board.BoardUnreadable):
        _index(root)
    assert list(outside.iterdir()) == []
    assert Path(folder).exists()


# Saved images and video


def _version(sha, session, at, *, ext="png", thumb=True, **extra):
    return {"sha": sha * 64, "ext": ext, "size": 5, "width": 2, "height": 1, "at": at, "thumb": thumb, "stored": True,
            "reason": None, "session": session, "run": None, "also": [], "mtime": 1, **extra}


def _preview(number, *versions, source="auto", pinned=False, kind="image", title=None):
    return {"id": f"v-{number:020x}", "session": versions[-1]["session"], "run": None, "source": source,
            "name": f"shots/{number}.png", "title": title, "kind": kind, "pinned": pinned, "versions": list(versions)}


def _save_previews(data, *items, files=True, **extra):
    media = data / "previews" / "media"
    media.mkdir(parents=True, exist_ok=True)
    if files:
        for name in {name for item in items for version in item["versions"] for name in project_board.media_names(version)}:
            (media / name).write_bytes(b"saved")
    index = {**project_board.empty_previews(), "items": list(items), **extra}
    (data / "previews" / "index.json").write_text(json.dumps(index), encoding="utf-8")


def _day(number):
    return f"2026-01-{number:02}T10:00:00.000000Z"


def test_previews_join_features_through_their_sessions(root, tmp_path):
    data, app = root / "data", tmp_path / "app"
    app.mkdir()
    for sid, run in (("one", "run-1"), ("two", "run-2"), ("loose", None), ("trial", "run-1")):
        _session(data, sid, root=app, workflow_run_id=run, **({"experiment_id": "x"} if sid == "trial" else {}))
    both = _preview(1, _version("a", "one", _day(1)), _version("b", "two", _day(2)), _version("c", "two", _day(3)))
    _save_previews(
        data, both, _preview(2, _version("d", "loose", _day(4)), source="shared", title="A caption"),
        _preview(3, _version("e", "trial", _day(5))), _preview(4, _version("f", "gone", _day(6))), more={"one": 7})
    index = _index(root)
    names = {name: row for name, row in _by_name(index).items()}
    assert {name: (row["previews"], row["cover"]) for name, row in names.items()} == {
        "Task one": (1, {"id": both["id"], "sha": "a" * 64, "kind": "image"}),
        "Task two": (1, {"id": both["id"], "sha": "c" * 64, "kind": "image"})}
    assert [row["unsorted_previews"] for row in index["projects"]] == [1]
    board = project_board.Board(_org(root))
    reply = board.reply({"kind": "items", "feature": names["Task one"]["id"]})
    [row] = reply["previews"]
    assert reply["previews_total"] == 1 and reply["version"] == index["version"]
    # The feature's own version comes first, then the others from newest to oldest.
    assert [(v["sha"][0], v["number"]) for v in row["versions"]] == [("a", 1), ("c", 3), ("b", 2)]
    assert {key: row[key] for key in row if key != "versions"} == {
        "id": both["id"], "source": "auto", "name": "shots/1.png", "title": None, "kind": "image", "pinned": False,
        "at": _day(1), "session_title": "Task one", "more": 7}
    assert row["versions"][0] == {"sha": "a" * 64, "at": _day(1), "number": 1, "size": 5, "width": 2, "height": 1,
                                  "thumb": True, "stored": True, "reason": None}
    [unsorted] = board.reply({"kind": "items", "unsorted": index["projects"][0]["id"]})["previews"]
    assert unsorted["title"] == "A caption" and unsorted["source"] == "shared"
    # Moving a session or merging features takes the previews along.
    key = next(item["key"] for item in _items(root, unsorted=index["projects"][0]["id"]))
    _save(root, "move", items=[key], feature_id=names["Task one"]["id"])
    _save(root, "merge", feature_id=names["Task two"]["id"], into=names["Task one"]["id"])
    [feature] = _index(root)["features"]
    assert feature["previews"] == 2 and feature["cover"]["sha"] == "d" * 64
    assert _index(root)["projects"][0]["unsorted_previews"] == 0


def test_content_shared_again_by_another_session_shows_in_both_features(root):
    _session(root / "data", "one", workflow_run_id="run-1")
    _session(root / "data", "two", workflow_run_id="run-2")
    _save_previews(root / "data", _preview(1, _version("a", "two", _day(1), also=["one"])))
    assert [row["previews"] for row in _index(root)["features"]] == [1, 1]


def test_covers_and_lists_prefer_pinned_then_shared_then_newest(root):
    data = root / "data"
    _session(data, "one", workflow_run_id="run-1")
    items = [_preview(1, _version("1", "one", _day(9))), _preview(2, _version("2", "one", _day(8))),
             _preview(3, _version("3", "one", _day(2)), source="shared"),
             _preview(4, _version("4", "one", _day(3)), source="shared"),
             _preview(5, _version("5", "one", _day(1)), pinned=True),
             _preview(6, _version("6", "one", _day(7), ext="mp4", thumb=False), kind="video", source="shared", pinned=True)]

    def state():
        [feature] = _index(root)["features"]
        reply = project_board.Board(_org(root)).reply({"kind": "items", "feature": feature["id"]})
        return feature["cover"] and feature["cover"]["sha"][0], [row["name"][6] for row in reply["previews"]]

    _save_previews(data, *items)
    assert state() == ("5", ["6", "5", "4", "3", "1", "2"])
    _save_previews(data, *items[:4])
    assert state() == ("4", ["4", "3", "1", "2"])
    _save_previews(data, *items[:2])
    assert state() == ("1", ["1", "2"])
    _save_previews(data, items[5])
    assert state() == (None, ["6"])


def test_only_the_opened_feature_looks_for_saved_files(root, monkeypatch):
    data = root / "data"
    _session(data, "one", workflow_run_id="run-1")
    _save_previews(data, *(_preview(n, _version("a", "one", _day(1))) for n in range(70)))
    looked = []
    real = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: looked.append(path) or real(path))
    board = project_board.Board(_org(root))
    [feature] = board.reply({"kind": "index"})["features"]
    assert feature["previews"] == 70 and not any("media" in path.parts for path in looked)
    reply = board.reply({"kind": "items", "feature": feature["id"]})
    assert len(reply["previews"]) == 60 and reply["previews_total"] == 70


def test_missing_copies_are_reported_and_an_empty_restore_has_no_covers(root):
    data = root / "data"
    _session(data, "one", workflow_run_id="run-1")
    _save_previews(data, _preview(1, _version("a", "one", _day(1)), _version("b", "one", _day(2))))
    (data / "previews" / "media" / ("b" * 64 + ".png")).unlink()
    [feature] = _index(root)["features"]
    rows = lambda: project_board.Board(_org(root)).reply({"kind": "items", "feature": feature["id"]})["previews"]
    assert [(v["stored"], v["thumb"], v["reason"]) for v in rows()[0]["versions"]] == [
        (False, False, "missing"), (True, True, None)]
    shutil.rmtree(data / "previews" / "media")
    [feature] = _index(root)["features"]
    assert feature["previews"] == 1 and feature["cover"] is None
    assert {v["reason"] for v in rows()[0]["versions"]} == {"missing"}


def test_an_open_board_notices_previews_but_not_rewrites(root):
    data = root / "data"
    _session(data, "one", workflow_run_id="run-1")
    board = project_board.Board(_org(root))
    first = board.reply({"kind": "index"})["version"]
    _save_previews(data, _preview(1, _version("a", "one", _day(1))))
    second = board.reply({"kind": "index"})["version"]
    _save_previews(data, _preview(1, _version("a", "one", _day(1))), revision=5)
    assert first != second and board.reply({"kind": "index", "version": second}) == {"unchanged": True}
    _save_previews(data, _preview(1, _version("a", "one", _day(1)), title="New caption"))
    assert board.reply({"kind": "index"})["version"] != second
    shutil.rmtree(data / "previews")
    assert board.reply({"kind": "index"})["version"] == first


@pytest.mark.parametrize("change", [
    {"schema": 2}, {"items": {}}, {"items": [5]}, {"extra": 1}, {"more": {"one": "x"}},
    {"items": [{**_preview(1, _version("a", "one", _day(1))), "id": "../x"}]},
    {"items": [_preview(1, {**_version("a", "one", _day(1)), "sha": "../../secret"})]},
    {"items": [_preview(1, {**_version("a", "one", _day(1)), "ext": "svg"})]},
    {"items": [_preview(1, {**_version("a", "one", _day(1)), "stored": 1})]},
    {"items": [{**_preview(1, _version("a", "one", _day(1))), "versions": []}]},
    # A sample that nobody shared, and kinds that don't match the saved file.
    {"items": [_preview(1, _version("a", "one", _day(1), ext="sample", thumb=False), kind="sample", source="auto")]},
    {"items": [_preview(1, _version("a", "one", _day(1), ext="sample", thumb=False), kind="image", source="shared")]},
    {"items": [_preview(1, _version("a", "one", _day(1), ext="html", thumb=False), kind="sample", source="shared")]},
])
def test_a_damaged_previews_index_counts_as_empty(root, change):
    _session(root / "data", "one", workflow_run_id="run-1")
    _save_previews(root / "data", files=False)
    path = root / "data" / "previews" / "index.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **change}), encoding="utf-8")
    [feature] = _index(root)["features"]
    assert feature["previews"] == 0 and feature["cover"] is None


def test_a_shared_sample_is_listed_without_a_cover(root):
    _session(root / "data", "one", workflow_run_id="run-1")
    version = _version("a", "one", _day(1), ext="sample", thumb=False, width=None, height=None)
    _save_previews(root / "data", _preview(1, version, kind="sample", source="shared"))
    [feature] = _index(root)["features"]
    assert feature["previews"] == 1 and feature["cover"] is None
    [row] = project_board.Board(_org(root)).reply({"kind": "items", "feature": feature["id"]})["previews"]
    assert row["kind"] == "sample" and row["versions"][0]["stored"] and not row["versions"][0]["thumb"]


def test_private_text_in_the_previews_index_is_not_shown(root, tmp_path):
    _session(root / "data", "one", workflow_run_id="run-1")
    item = {**_preview(1, _version("a", "one", _day(1)), title=f"See {tmp_path / 'secret.png'}"),
            "name": str(tmp_path / "secret.png")}
    _save_previews(root / "data", item)
    [feature] = _index(root)["features"]
    reply = project_board.Board(_org(root)).reply({"kind": "items", "feature": feature["id"]})
    assert reply["previews_total"] == 1 and tmp_path.name not in json.dumps(reply)


# Chat names and branches


REPOSITORY = "p-" + "a" * 20


def _named(data, sid, *, title=None, name=None, branch=None, repository=REPOSITORY):
    path = data / "chat-names" / f"{chat_signals.entry_name(sid)}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"schema": 1, "session": sid, "app": "claude-code", "title": title, "name": name,
                                "branch": branch, "repository": repository if branch else None}), encoding="utf-8")
    return path


def _chat(data, sid, run=None, **extra):
    return _session(data, sid, **{"task": "Claude Code session", "workflow_run_id": run or sid, **extra})


def _places(root):
    """Every session's feature name."""
    board = project_board.Board(_org(root))
    names = {row["id"]: row["name"] for row in board.reply({"kind": "index"})["features"]}
    return {record["sid"]: names.get(record["feature"]) for record in board.built[2]["records"]}


def _key(sid):
    return project_board._id("i-", "session:" + sid)


def test_a_session_is_called_by_the_best_name_known(root):
    data = root / "data"
    for sid in ("titled", "named", "labelled", "plain", "roleless"):
        _chat(data, sid, "run", role_id=None if sid == "roleless" else "role-security-reviewer")
    _session(data, "labelled", workflow_run_id="run", task="Add a map")
    _named(data, "titled", title="Login work", name="Other")
    _named(data, "named", name="Fix login page")
    feature = next(iter(_index(root)["features"]))
    assert {item["session_id"]: item["title"] for item in _items(root, feature=feature["id"])} == {
        "titled": "Login work", "named": "Fix login page", "labelled": "Add a map",
        "plain": "Claude Code chat (security reviewer)", "roleless": "Claude Code chat"}


def test_a_generic_title_never_names_a_feature_that_has_a_better_one(root):
    data = root / "data"
    _chat(data, "a1", "a", admitted_at="2026-01-01T00:00:00Z")
    _session(data, "a2", workflow_run_id="a", task="Claude Code agent: Explore", admitted_at="2026-01-01T01:00:00Z")
    assert _places(root)["a1"] == "Claude Code chat (maker)"
    _session(data, "a3", workflow_run_id="a", task="Add a map")
    assert _places(root)["a1"] == "Add a map"
    _chat(data, "b1", "b")
    _named(data, "b1", branch="feat/login-page-ab12")
    assert _places(root)["b1"] == "Login page ab12"
    _named(data, "b1", branch="feat/login-page-ab12", name="Fix login page")
    assert _places(root)["b1"] == "Fix login page"


def test_chats_on_one_branch_are_one_feature_with_their_agents_and_later_tasks(root):
    data = root / "data"
    for sid, run, hour in (("a", "a", 1), ("a-agent", "a", 2), ("a-task-2", "a", 3), ("a-late", "a", 4), ("b", "b", 5),
                           ("far", "far", 6), ("none", "none", 7)):
        _chat(data, sid, run, admitted_at=f"2026-01-01T0{hour}:00:00Z")
    for sid, branch, repository in (("a", "feat/one", REPOSITORY), ("a-task-2", "feat/two", REPOSITORY),
                                    ("b", "feat/one", REPOSITORY), ("far", "feat/one", "p-" + "b" * 20)):
        _named(data, sid, branch=branch, repository=repository)
    places = _places(root)
    assert places == {"a": "One", "a-agent": "One", "b": "One", "a-task-2": "Two", "a-late": "Two", "far": "One",
                      "none": "Claude Code chat (maker)"}
    features = _index(root)["features"]
    assert sorted((row["name"], row["sessions"]) for row in features) == [
        ("Claude Code chat (maker)", 1), ("One", 1), ("One", 3), ("Two", 2)]
    assert project_board._id("f-", f"branch:{REPOSITORY}:feat/one") in {row["id"] for row in features}


def _two_chats(root):
    data = root / "data"
    _session(data, "a", workflow_run_id="a")
    _session(data, "b", workflow_run_id="b")
    return data, project_board._feature_of_run("a"), project_board._feature_of_run("b")


def _where(root):
    board = project_board.Board(_org(root))
    board.reply({"kind": "index"})
    return {record["sid"]: record["feature"] for record in board.built[2]["records"]}


BRANCH = project_board._id("f-", f"branch:{REPOSITORY}:feat/one")


@pytest.mark.parametrize("choose, home", [
    (lambda root, a, b: _save(root, "rename", feature_id=a, name="Mine"), "a"),
    (lambda root, a, b: _save(root, "done", feature_id=a, done=True), "a"),
    (lambda root, a, b: _save(root, "merge", feature_id=b, into=a), "a"),
    (lambda root, a, b: _save(root, "merge", feature_id=a, into=b), "b"),
    (lambda root, a, b: _save(root, "move", items=[_key("b")], feature_id=a), "a"),
])
def test_a_branch_found_later_never_undoes_a_choice(root, choose, home):
    data, a, b = _two_chats(root)
    choose(root, a, b)
    before = _index(root)
    _named(data, "a", branch="feat/one")
    after = _index(root)
    assert _where(root)["a"] == {"a": a, "b": b}[home]
    assert before["features"] == after["features"]
    _named(data, "b", branch="feat/one")
    assert [row for row in _index(root)["features"] if row["id"] == a] == [row for row in after["features"] if row["id"] == a]


def test_a_moved_session_stays_where_the_owner_put_it(root):
    data, a, b = _two_chats(root)
    _save(root, "move", items=[_key("a")], feature_id=None)
    _named(data, "a", branch="feat/one")
    _named(data, "b", branch="feat/one")
    assert _where(root) == {"a": None, "b": BRANCH}
    # Its own place is now the branch, so going there removes the override.
    _save(root, "move", items=[_key("a")], feature_id=BRANCH)
    assert project_board._load_board(data)["moves"] == {} and _where(root)["a"] == BRANCH


def test_moving_back_works_where_a_choice_keeps_the_old_feature(root):
    data, a, b = _two_chats(root)
    _save(root, "rename", feature_id=a, name="Mine")
    _named(data, "a", branch="feat/one")
    _named(data, "b", branch="feat/one")
    _save(root, "move", items=[_key("a")], feature_id=BRANCH)
    assert _where(root) == {"a": BRANCH, "b": BRANCH}
    created = _save(root, "create", name="New", items=[_key("a")])["feature_id"]
    assert _where(root)["a"] == created
    _save(root, "merge", feature_id=BRANCH, into=created)
    assert _where(root) == {"a": created, "b": created}
    _save(root, "unmerge", feature_id=BRANCH)
    assert _where(root) == {"a": created, "b": BRANCH}


def test_a_move_whose_removal_would_send_it_elsewhere_is_kept(root):
    data, a, b = _two_chats(root)
    _session(data, "a2", workflow_run_id="a")
    _save(root, "move", items=[_key("b")], feature_id=a)
    _named(data, "a", branch="feat/one")
    board = project_board._load_board(data)
    board["moves"] = {_key("a2"): a}  # The only choice that keeps the run's own feature.
    (data / "project-board" / "board.json").write_text(json.dumps(board), encoding="utf-8")
    _save(root, "move", items=[_key("a2")], feature_id=a)
    assert _where(root)["a2"] == a


@pytest.mark.parametrize("choose, undo", [
    (("rename", {"name": "Mine"}), ("rename", {"name": ""})), (("done", {"done": True}), ("done", {"done": False})),
    (("merge", {"into": "c"}), ("unmerge", {})), ("move", "move")])
def test_undoing_a_choice_does_not_merge_what_was_apart(root, choose, undo):
    data, a, b = _two_chats(root)
    _session(data, "c", workflow_run_id="c")
    c = project_board._feature_of_run("c")
    if choose == "move":
        _save(root, "move", items=[_key("c")], feature_id=a)
    else:
        _save(root, choose[0], feature_id=a, **{key: c if value == "c" else value for key, value in choose[1].items()})
    _named(data, "a", branch="feat/one")
    _named(data, "b", branch="feat/one")
    if undo == "move":
        created = _save(root, "create", name="New", items=[_key("c")])["feature_id"]
        assert _where(root) == {"a": a, "b": BRANCH, "c": created}
    else:
        _save(root, undo[0], feature_id=a, **undo[1])
        assert _where(root) == {"a": a, "b": BRANCH, "c": c}


def _show(root, feature):
    """A feature's name and its project's."""
    index = _index(root)
    row = next(row for row in index["features"] if row["id"] == feature)
    return row["name"], next(project["name"] for project in index["projects"] if project["id"] == row["project_id"])


@pytest.mark.parametrize("merged", [False, True])
def test_undoing_a_choice_keeps_the_features_name_and_project(root, merged):
    data, a, b = _two_chats(root)
    folders = [root / "one", root / "two"]
    for folder in folders:
        folder.mkdir()
    _chat(data, "a", admitted_at="2026-01-01T00:00:00Z", git_root=str(folders[0]))
    _save(root, "done", feature_id=a, done=True)
    _named(data, "a", title="Login work", branch="feat/one")
    shown = _show(root, a)
    assert shown[0] == "Login work"
    _save(root, "done", feature_id=a, done=False)
    assert project_board._load_board(data)["moves"] == {_key("a"): a} and _show(root, a) == shown
    _chat(data, "a-agent", "a", admitted_at="2026-01-02T00:00:00Z", git_root=str(folders[1]))
    assert _where(root)["a-agent"] == a and _show(root, a) == shown
    if merged:
        _save(root, "merge", feature_id=a, into=b)
        [row] = _index(root)["features"]
        assert (row["id"], row["name"]) == (b, "Task b")
        assert row["merged"] == [{"id": a, "name": "Login work"}]
        assert _show(root, b)[1] == shown[1]  # The oldest session decides, and it is the pinned one.


def test_a_session_put_on_its_own_branch_can_name_it_but_a_strangers_can_not(root):
    data, a, b = _two_chats(root)
    for sid, hour in (("a", 1), ("b", 2), ("c", 0)):
        _chat(data, sid, admitted_at=f"2026-01-01T0{hour}:00:00Z")
    _named(data, "b", title="Later work", branch="feat/one")
    _save(root, "rename", feature_id=a, name="Mine")
    _named(data, "a", title="Login work", branch="feat/one")
    _named(data, "c", title="Unrelated")
    _save(root, "move", items=[_key("a"), _key("c")], feature_id=BRANCH)
    assert project_board._load_board(data)["moves"] == {_key("a"): BRANCH, _key("c"): BRANCH}
    assert _show(root, BRANCH)[0] == "Login work"


def test_an_earlier_id_opens_the_branch_feature(root):
    data, a, b = _two_chats(root)
    _named(data, "a", branch="feat/one")
    _named(data, "b", branch="feat/one")
    [row] = _index(root)["features"]
    assert (row["id"], row["former"]) == (BRANCH, sorted([a, b]))
    assert {item["session_id"] for item in _items(root, feature=a)} == {"a", "b"}
    created = _save(root, "create", name="New", items=[_key("b")])["feature_id"]
    _save(root, "merge", feature_id=BRANCH, into=created)
    [row] = _index(root)["features"]
    assert (row["id"], row["former"]) == (created, [a])


def test_a_hidden_path_or_branch_with_unseen_characters_is_not_shown(root):
    data = root / "data"
    unseen = "C:\u200b\\Users\\someone\\x"
    _session(data, "a", workflow_run_id="a", task=unseen)
    _session(data, "b", workflow_run_id="b", task="sk-\u202e" + "a1B2" * 8)
    _chat(data, "c")
    _named(data, "c", title=unseen, branch="feat/one\u200b")
    text = json.dumps(_index(root))
    assert "someone" not in text and "a1B2" not in text and "u200b" not in text and BRANCH not in text
    assert project_board._text("Plain\u200d name\u202e") == "Plain name"


@pytest.mark.parametrize("unseen", ["\u034f", "\u115f", "\u1160", "\u3164", "\uffa0", "\ufe00", "\ufe0f", "\U000e0100", "\U000e01ef"])
def test_characters_that_look_like_nothing_hide_nothing(root, unseen):
    data = root / "data"
    _chat(data, "a")
    _named(data, "a", branch=f"feat/one{unseen}")
    assert BRANCH not in _where(root).values()
    for hidden in (f"C:{unseen}\\Users\\someone\\x", f"sk-{unseen}" + "a1B2" * 8):
        assert chat_signals.clean_name(hidden) is None
        assert "someone" not in project_board._text(hidden) and "a1B2" not in project_board._text(hidden)
    assert chat_signals.clean_name(f"Login{unseen} work") == project_board._text(f"Login{unseen} work") == "Login work"


def test_emoji_in_a_title_stay_readable():
    for title, shown in (("\U0001f680 Launch", "\U0001f680 Launch"), ("\u2764\ufe0f Fixes", "\u2764 Fixes"),
                         ("\U0001f44d\U0001f3fd Done", "\U0001f44d\U0001f3fd Done")):
        assert chat_signals.clean_name(title) == project_board._text(title) == shown


def test_an_open_board_notices_a_new_name(root):
    data = root / "data"
    _chat(data, "a")
    board = project_board.Board(_org(root))
    version = board.reply({"kind": "index"})["version"]
    assert board.reply({"kind": "index", "version": version}) == {"unchanged": True}
    path = _named(data, "a", title="Login work")
    changed = board.reply({"kind": "index", "version": version})
    assert changed["version"] != version and changed["features"][0]["name"] == "Login work"
    path.unlink()
    assert board.reply({"kind": "index"})["version"] == version


@pytest.mark.parametrize("content", [
    b"", b"{", b"[]", b"[" * 4000, b"\xff", b" " * 5000, {"title": 5}, {"schema": 2}, {"extra": 1}, {"session": "b"},
    {"title": "C:\\Users\\someone\\x"}, {"title": "sk-" + "a1B2" * 8}, {"branch": "feat/one", "repository": "/home/someone/x"},
    {"branch": "feat/one", "repository": None}, {"branch": "x C:\\Users\\someone", "repository": REPOSITORY}])
def test_a_damaged_or_changed_names_file_is_ignored(root, content):
    data = root / "data"
    _session(data, "a", workflow_run_id="a")
    before = _index(root)
    path = _named(data, "a")
    path.write_bytes(content if isinstance(content, bytes) else json.dumps({**json.loads(path.read_text()), **content}).encode())
    assert _index(root) == before


def test_a_names_file_being_replaced_keeps_the_last_name(root, monkeypatch):
    data = root / "data"
    _chat(data, "a")
    _named(data, "a", title="First")
    board = project_board.Board(_org(root))
    board.reply({"kind": "index"})
    path, real = _named(data, "a", title="Second one"), project_board._read_snapshot

    def busy(wanted):
        if wanted == path:
            raise OSError("busy")
        return real(wanted)

    monkeypatch.setattr(project_board, "_read_snapshot", busy)
    assert board.reply({"kind": "index"})["features"][0]["name"] == "First"
    monkeypatch.setattr(project_board, "_read_snapshot", real)
    assert board.reply({"kind": "index"})["features"][0]["name"] == "Second one"


def test_names_do_not_change_records_or_hand_admitted_sessions(root):
    data, a, b = _two_chats(root)
    index = _index(root)
    assert {row["id"]: row["name"] for row in index["features"]} == {a: "Task a", b: "Task b"}
    before = _records(data / "role-sessions")
    _named(data, "a", title="Login work")
    _index(root)
    assert _records(data / "role-sessions") == before


def test_saved_feature_and_owner_choices(root):
    from pipeline import features

    data = root / "data"
    fid = "f-" + "a" * 20
    _session(data, "first", workflow_run_id="run", feature={"id": fid, "name": "Old"})
    _session(data, "second", at="2026-03-01T00:00:00Z", feature={"id": fid, "name": "New"})
    for i, bad in enumerate(({"id": "wrong", "name": "X"}, {"id": fid, "name": " "},
                             {"id": fid, "name": "X", "extra": 2}, {"id": fid, "name": "/home/me/file"})):
        _session(data, f"bad{i}", feature=bad)
    row, = _index(root)["features"]
    assert (row["name"], row["sessions"]) == ("New", 2)
    item = project_board._id("i-", "session:first")
    _save(root, "create", name="Owner choice", items=[item])
    org = _org(root)
    created = features.of_sessions(org)["first"]
    assert created["name"] == "Owner choice"
    assert features.resolve(org, "owner choice") == features.resolve(org, created["id"]) == created
    _session(data, "third", feature=created)
    _save(root, "move", items=[item], feature_id=fid)
    assert features.of_sessions(org)["first"]["id"] == fid
    assert features.of_sessions(org)["third"] == created


def test_earlier_run_link_stays_with_branch_when_first_session_names_a_feature(root):
    from pipeline import features

    data = root / "data"
    named = {"id": "f-" + "b" * 20, "name": "Named"}
    _session(data, "early", workflow_run_id="shared", feature=named)
    _session(data, "late", workflow_run_id="shared", at="2026-02-01T00:00:00Z")
    _named(data, "early", branch="feat/one")
    _named(data, "late", branch="feat/one")
    org = _org(root)
    assert features.of_sessions(org)["early"] == named
    assert features.resolve(org, project_board._feature_of_run("shared"))["id"] == BRANCH
