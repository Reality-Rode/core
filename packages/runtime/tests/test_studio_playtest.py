"""Exercise the Unity adapter with real Git and simulated editor/player boundaries."""

from copy import deepcopy
import hashlib
import json
import subprocess

import pytest

from realityrode_runtime import studio_playtest as adapter


def _replay(run_id, revision):
    trials = []
    for fps, lane in ((30, "gap"), (60, "wall"), (60, "gap"), (30, "wall")):
        held = False
        active_ticks = 0
        last_dash = -fps
        progress = 0
        position = 0.0
        frames = []
        for frame in range(2 * fps):
            pressed = frame not in (fps // 3, 3 * fps // 2 + 2)
            paused = fps // 2 <= frame < fps
            started = False
            if not paused:
                if pressed and not held and active_ticks - last_dash >= fps:
                    last_dash = active_ticks
                    progress = fps // 5
                    started = True
                if progress:
                    position += 15 / fps
                    if lane == "wall":
                        position = min(position, 1.75)
                    progress -= 1
            ready = active_ticks - last_dash >= fps
            frames.append(dict(frame=frame, held=pressed, paused=paused, started=started,
                               x=position, ready=ready, cue=ready))
            held = pressed
            if not paused:
                active_ticks += 1
        trials.append(dict(fps=fps, lane=lane, frames=frames))
    return dict(schema=1, run_id=run_id, revision=revision, trials=trials)


def _git(repo, *args):
    result = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    return result.stdout.decode("ascii").strip()


@pytest.fixture
def worktree(tmp_path, monkeypatch):
    repo = tmp_path / "source with spaces"
    repo.mkdir()
    _git(repo, "init", "-q", "--object-format=sha1")
    _git(repo, "config", "user.name", "Studio Test")
    _git(repo, "config", "user.email", "studio-test@example.invalid")
    project_version = repo / "examples/studio-dash/ProjectSettings/ProjectVersion.txt"
    project_version.parent.mkdir(parents=True)
    project_version.write_text("m_EditorVersion: 6000.4.11f1\n", encoding="utf-8")
    _git(repo, "add", "--all")
    _git(repo, "commit", "-qm", "Test source")
    revision = _git(repo, "rev-parse", "HEAD")

    editor = tmp_path / "Unity editor" / "Unity.exe"
    editor.parent.mkdir()
    editor.touch()
    monkeypatch.setattr(adapter, "_editor_product_version", lambda path: "6000.4.11f1_b0a1d6caadd2")
    return repo, revision, editor, tmp_path / "local run"


@pytest.fixture
def processes(worktree, monkeypatch):
    calls = []
    native_run = subprocess.run
    _, revision, editor, _ = worktree
    state = {"build": "success", "player": "success"}

    def run(argv, **kwargs):
        output = kwargs["cwd"]
        if argv[0] not in (str(editor), str(output / "player/StudioDash.exe")):
            return native_run(argv, **kwargs)
        calls.append((argv, kwargs))
        project = output / "project"
        baked = json.loads((project / "Assets/Resources/Trial.json").read_text(encoding="utf-8"))
        assert baked["revision"] == revision
        if argv[0] == str(editor):
            assert argv == [
                str(editor), "-batchmode", "-nographics", "-quit", "-buildTarget", "Win64",
                "-projectPath", str(project), "-executeMethod", "StudioDashBuilder.Build",
                "-rrBuildPath", str(output / "player/StudioDash.exe"), "-logFile", str(output / "build.log"),
            ]
            if state["build"] != "missing":
                (output / "player/StudioDash.exe").write_bytes(b"fake Win64 test player")
                (output / "player/UnityPlayer.dll").write_bytes(b"fake engine")
            if state["build"] == "premature":
                (output / "replay.json").touch()
            return subprocess.CompletedProcess(argv, 7 if state["build"] == "failed" else 0)
        assert argv == [
            str(output / "player/StudioDash.exe"), "-batchmode", "-nographics", "-rrReport",
            str(output / "replay.json"), "-logFile", str(output / "player.log"),
        ]
        if state["player"] == "timeout":
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if state["player"] == "failed":
            return subprocess.CompletedProcess(argv, 7)
        if state["player"] == "tampered":
            (output / "player/UnityPlayer.dll").write_bytes(b"changed during replay")
        if state["player"] == "linked":
            external_report = output.parent / "outside.json"
            external_report.touch()
            (output / "replay.json").hardlink_to(external_report)
            return subprocess.CompletedProcess(argv, 0)
        if state["player"] == "missing":
            return subprocess.CompletedProcess(argv, 0)
        report = _replay(**baked)
        if state["player"] == "stale":
            report["run_id"] = "f" * 32
        if state["player"] == "nonfinite":
            report["trials"][0]["frames"][2]["x"] = float("nan")
        raw = json.dumps(report)
        if state["player"] == "malformed":
            raw = raw[:-4]
        if state["player"] == "duplicate":
            raw = raw.replace('"schema": 1', '"schema": 2, "schema": 1', 1)
        (output / "replay.json").write_text(raw, encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(adapter.subprocess, "run", run)
    return state, calls


def test_success_binds_report_and_build_to_fresh_run(worktree, processes, monkeypatch):
    _, calls = processes
    repo, revision, editor, output = worktree
    monkeypatch.setenv("OPENAI_API_KEY", "sample omitted from child environment")
    monkeypatch.setenv("GITHUB_TOKEN", "sample omitted from child environment")
    result = adapter.run_unity(*worktree, timeout=30)
    assert len(calls) == 2
    for _, kwargs in calls:
        assert kwargs["shell"] is False
        assert 0 < kwargs["timeout"] <= 30
        assert kwargs["cwd"] == output
        assert set(kwargs["env"]).isdisjoint({"OPENAI_API_KEY", "GITHUB_TOKEN"})
        assert kwargs["env"]["TMP"] == str(output / "temp")
    assert result == json.loads((output / "result.json").read_bytes())
    assert result["revision"] == revision
    assert result["platform"] == "Win64"
    assert result["editor_version"] == "6000.4.11f1"
    assert result["report_sha256"] == hashlib.sha256((output / "replay.json").read_bytes()).hexdigest()
    assert result["build_sha256"] == adapter._tree_digest(output / "player")
    assert _git(repo, "status", "--porcelain") == ""

    other_result = adapter.run_unity(repo, revision, editor, output.with_name("second local run"))
    assert other_result["run_id"] != result["run_id"]
    assert other_result["report_sha256"] != result["report_sha256"]
    assert other_result["build_sha256"] == result["build_sha256"]
    with pytest.raises(ValueError, match="new directory"):
        adapter.run_unity(repo, revision, editor, output)


@pytest.mark.parametrize(("stage", "failure", "error", "message", "invocations"), [
    ("build", "failed", RuntimeError, "Unity build failed", 1),
    ("build", "missing", FileNotFoundError, "StudioDash.exe", 1),
    ("build", "premature", ValueError, "before player launch", 1),
    ("player", "failed", RuntimeError, "Unity player failed", 2),
    ("player", "timeout", RuntimeError, "Unity player timed out", 2),
    ("player", "missing", FileNotFoundError, "replay.json", 2),
    ("player", "malformed", ValueError, "Malformed replay report", 2),
    ("player", "duplicate", ValueError, "Malformed replay report", 2),
    ("player", "stale", ValueError, "another run", 2),
    ("player", "nonfinite", ValueError, "Unexpected position", 2),
    ("player", "tampered", ValueError, "changed during the replay", 2),
    ("player", "linked", ValueError, "unlinked regular file", 2),
])
def test_failed_runs_have_no_result(worktree, processes, stage, failure, error, message, invocations):
    state, calls = processes
    state[stage] = failure
    with pytest.raises(error, match=message):
        adapter.run_unity(*worktree)
    assert len(calls) == invocations
    assert not (worktree[-1] / "result.json").exists()


def test_refuses_incomplete_trace():
    run_id = "2" * 32
    revision = "3" * 40
    report = _replay(run_id, revision)
    adapter.verify_replay(report, run_id, revision)
    partial = deepcopy(report)
    partial["trials"][2]["frames"].pop()
    with pytest.raises(ValueError, match="Incomplete"):
        adapter.verify_replay(partial, run_id, revision)
    report["trials"][2] = report["trials"][0]
    with pytest.raises(ValueError, match="duplicate"):
        adapter.verify_replay(report, run_id, revision)


@pytest.mark.parametrize(("trial", "frame", "field", "value"), [
    (0, 1, "started", True),             # Held dash cannot repeat.
    (0, 11, "started", True),            # Press before cooldown is ignored.
    (0, 15, "paused", False),            # Cooldown freezes while paused.
    (0, 44, "ready", True),              # Cooldown cannot complete early.
    (1, 90, "cue", False),               # UI readiness must match game state.
    (2, 92, "held", True),               # Release before the second dash.
    (2, 93, "started", False),           # Fresh press after cooldown must dash.
    (2, 119, "x", 3),                    # Second dash crosses the gap.
    (3, 6, "x", 3),                      # Wall must clip first dash.
    (3, 59, "x", 3.5),                   # Repeated dash must still hit wall.
    (3, 59, "x", float("inf")),
    (3, 59, "x", True),
    (3, 0, "frame", False),
])
def test_rejects_wrong_frame_evidence(trial, frame, field, value):
    run_id = "2" * 32
    revision = "3" * 40
    report = _replay(run_id, revision)
    report["trials"][trial]["frames"][frame][field] = value
    with pytest.raises(ValueError, match=f"frame {frame}"):
        adapter.verify_replay(report, run_id, revision)


def test_refuses_wrong_commit_and_dirty_checkout(worktree, processes):
    repo, revision, editor, output = worktree
    with pytest.raises(ValueError, match="full lowercase"):
        adapter.run_unity(repo, revision[:7], editor, output)
    with pytest.raises(ValueError, match="checkout HEAD"):
        adapter.run_unity(repo, "a" * 40, editor, output)
    (repo / "extra.txt").touch()
    with pytest.raises(ValueError, match="clean Git checkout"):
        adapter.run_unity(*worktree)
    assert not output.exists()
    assert not processes[1]


def test_refuses_outputs_inside_checkout(worktree, processes):
    repo, revision, editor, _ = worktree
    with pytest.raises(ValueError, match="outside the checkout"):
        adapter.run_unity(repo, revision, editor, repo / "local run")
    assert not processes[1]


def test_refuses_incorrect_editor_or_project_version(worktree, processes, monkeypatch):
    repo, _, editor, output = worktree
    monkeypatch.setattr(adapter, "_editor_product_version", lambda path: "6000.4.11f10")
    with pytest.raises(ValueError, match="Expected Unity editor"):
        adapter.run_unity(*worktree)
    monkeypatch.setattr(adapter, "_editor_product_version", lambda path: "6000.4.11f1")
    (repo / "examples/studio-dash/ProjectSettings/ProjectVersion.txt").write_text(
        "m_EditorVersion: 6000.4.11f10\n", encoding="utf-8",
    )
    _git(repo, "commit", "-qam", "Invalid project version")
    with pytest.raises(ValueError, match="committed Unity project version"):
        adapter.run_unity(repo, _git(repo, "rev-parse", "HEAD"), editor, output)
    assert not output.exists()
    assert not processes[1]


def test_refuses_committed_trial_and_checkout_hardlink(worktree, processes):
    repo, _, editor, output = worktree
    project = repo / "examples/studio-dash"
    # A hard link has the same bytes as the committed source and Git sees it as clean.
    link = output.parent / "linked source.txt"
    link.hardlink_to(project / "ProjectSettings/ProjectVersion.txt")
    with pytest.raises(ValueError, match="unlinked regular file"):
        adapter.run_unity(*worktree)
    link.unlink()

    trial_path = project / "Assets/Resources/Trial.json"
    trial_path.parent.mkdir(parents=True)
    trial_path.touch()
    _git(repo, "add", "--all")
    _git(repo, "commit", "-qm", "Disallowed baked trial")
    with pytest.raises(ValueError, match="generated trial asset"):
        adapter.run_unity(repo, _git(repo, "rev-parse", "HEAD"), editor, output)
    assert not output.exists()
    assert not processes[1]


@pytest.mark.parametrize(("path", "mode"), [
    ("Assets/fake-link", "120000"),
    ("Assets/../escape", "100644"),
    ("Assets/file:stream", "100644"),
    ("Assets/NUL.bin", "100644"),
    ("Assets/.env", "100644"),
])
def test_refuses_unsafe_snapshot_entries(path, mode):
    raw = f"{mode} blob {'0' * 40}\texamples/studio-dash/{path}\0".encode("ascii")
    with pytest.raises(ValueError):
        adapter._tracked_files(raw)


def test_build_digest_is_sorted_and_sensitive_to_file_names_and_bytes(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    for directory, names in ((first, ("a", "b")), (second, ("b", "a"))):
        for name in names:
            (directory / name).write_text(name, encoding="utf-8")
    original = adapter._tree_digest(first)
    assert adapter._tree_digest(second) == original
    (second / "a").write_text("b", encoding="utf-8")
    assert adapter._tree_digest(second) != original
    (second / "a").write_text("a", encoding="utf-8")
    (second / "a").rename(second / "c")
    assert adapter._tree_digest(second) != original
