import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from pipeline import project_board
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


def test_worktrees_are_one_project_clones_stay_apart_and_deleted_worktrees_join_by_commit(root, tmp_path):
    data = root / "data"
    app = tmp_path / "work" / "my app"
    sha = _repository(app)
    linked, gone = tmp_path / "work" / "linked", tmp_path / "work" / "gone"
    _git(app, "worktree", "add", "-q", str(linked))
    clone = tmp_path / "other" / "clone"
    clone.parent.mkdir()
    _git(tmp_path, "clone", "-q", str(app), str(clone))
    (app / "only-here.txt").write_text("x", encoding="utf-8")
    _git(app, "add", "-A")
    _git(app, "commit", "-q", "-m", "two")
    newer = _git(app, "rev-parse", "HEAD")
    _session(data, "main", root=app, sha=sha)
    _session(data, "linked", root=linked, sha=sha)
    _session(data, "gone", root=gone, sha=newer)
    index = _index(root)
    assert [(p["name"], p["unsorted"]) for p in index["projects"]] == [("my app", 3)]

    _session(data, "cloned", root=clone, sha=sha)
    _session(data, "ambiguous", root=tmp_path / "work" / "both", sha=sha)
    _session(data, "unknown-sha", root=tmp_path / "work" / "lost", sha="a" * 40)
    _session(data, "no-root")
    index = _index(root)
    assert sorted((p["name"], p["unsorted"]) for p in index["projects"]) == [
        ("Unknown project", 1), ("both", 1), ("clone", 1), ("lost", 1), ("my app", 3),
    ]
    assert str(tmp_path).replace("\\", "\\\\") not in json.dumps(index)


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
        done = subprocess.run(
            [sys.executable, "-B", "-P", "-m", "pipeline.project_board", "--repo", str(root),
             "--org", "default", "save"],
            input=json.dumps(body), capture_output=True, text=True, cwd=root,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
        )
        assert done.stderr == ""
        return json.loads(done.stdout), done.returncode

    assert command({"action": "rename_project", "revision": 0, "project_id": project, "name": " Game "}) == (
        {"ok": True, "revision": 1}, 0)
    assert command({"action": "rename", "revision": 1, "feature_id": a, "name": "Castle"})[0]["ok"]
    stale, code = command({"action": "rename", "revision": 1, "feature_id": a, "name": "Lost"})
    assert (stale["ok"], code) == (False, 1) and stale["error"].startswith("The board changed.")
    assert command({"action": "merge", "revision": 2, "feature_id": b, "into": a})[0]["feature_id"] == a
    created = command({"action": "create", "revision": 3, "name": "Market", "items": [key]})[0]["feature_id"]
    assert command({"action": "done", "revision": 4, "feature_id": a, "done": True})[0]["ok"]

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
    _save(root, "rename", feature_id=feature["id"], name=r"See C:\Users\someone\x.txt")
    index = _index(root)
    text = json.dumps([index, _items(root, feature=feature["id"])])
    for leaked in ("secret place", "someone", "abcdef123456"):
        assert leaked not in text
    assert index["features"][0]["name"] == "See [path]"
    assert "/api/orgs" in text and index["projects"][0]["name"] == "game"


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
    assert (item["kind"], item["run_id"], item["session_id"]) == ("managed_run", "managed-run", None)
    assert "Private managed" not in json.dumps([index, item])


def test_corrupt_board_is_reported_and_never_overwritten(root):
    _session(root / "data", "a", workflow_run_id="a")
    index = _index(root)
    path = root / "data" / "project-board" / "board.json"
    path.parent.mkdir(exist_ok=True)
    for content in ("{", "[]", '{"schema":1,"revision":0}',
                    '{"schema":1,"revision":0,"names":{"a":1},"projects":{},"moves":{},"merged":{},"done":{}}'):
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
    for content in ("{", '{"schema":1,"org":"default","files":{"x":[1,2,{"sid":[]}]}}'):
        cache.write_text(content, encoding="utf-8")
        read.clear()
        assert len(server().reply({"kind": "index"})["features"]) == 1
        assert "b.json" in read and json.loads(cache.read_text(encoding="utf-8"))["files"]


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
        b"[bad", b" " * 9000,
    )
    assert replies[0] == {"ok": True, "data": {"unchanged": True}}
    assert replies[1]["data"]["version"] == version and len(replies[1]["data"]["items"]) == 1
    assert replies[2] == replies[3] == {"ok": True, "data": {"notFound": True}}
    assert replies[4:] == [{"ok": False, "error": "unavailable"}] * 5
    path = root / "data" / "project-board" / "board.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text("{", encoding="utf-8")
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
