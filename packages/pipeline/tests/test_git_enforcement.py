"""Unit tests for pipeline.git_enforcement."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from pipeline import git_enforcement
from pipeline.git_enforcement import (
    changed_since,
    check_turn,
    check_turn_with_snapshot,
    is_runtime,
    path_allowed,
    snapshot,
    snapshot_with_diagnostic,
)


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@realityrode.dev")
    _git(repo, "config", "user.name", "Test")
    # Passive Git reads skip system and global config. Use the same line-ending
    # handling here even when Git for Windows sets core.autocrlf globally.
    _git(repo, "config", "core.autocrlf", "false")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "README.md").write_text("# Repo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo


def test_snapshot_and_changed_since_dirty_untracked_and_rename(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    base = snapshot(repo)
    assert base is not None
    assert base["head_sha"]
    assert base["dirty"] == {}

    # Modify tracked file + add untracked file + rename tracked file
    (repo / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "src" / "new_mod.py").write_text("y = 3\n", encoding="utf-8")
    _git(repo, "mv", "README.md", "DOCS.md")

    changed = changed_since(repo, base)
    assert "src/app.py" in changed
    assert "src/new_mod.py" in changed
    assert "README.md" in changed
    assert "DOCS.md" in changed


def test_changed_since_detects_edits_to_already_dirty_file(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    (repo / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    base = snapshot(repo)
    assert base is not None
    assert "src/app.py" in base["dirty"]

    # Clean turn with no further edits -> no changes
    assert changed_since(repo, base) == []

    # Further edit to already-dirty file -> detected via sha256 diff
    (repo / "src" / "app.py").write_text("x = 3\n", encoding="utf-8")
    assert changed_since(repo, base) == ["src/app.py"]


def test_changed_since_ignores_preexisting_dirty_content_committed_unchanged(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    app = repo / "src" / "app.py"
    app.write_text("x = 2\n", encoding="utf-8")
    base = snapshot(repo)
    assert base is not None

    _git(repo, "add", "src/app.py")
    _git(repo, "commit", "-m", "commit existing work")

    assert changed_since(repo, base) == []


def test_changed_since_detects_different_commit_with_baseline_content_restored(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    app = repo / "src" / "app.py"
    app.write_text("x = 2\n", encoding="utf-8")
    base = snapshot(repo)
    assert base is not None

    app.write_text("x = 3\n", encoding="utf-8")
    _git(repo, "add", "src/app.py")
    _git(repo, "commit", "-m", "commit different work")
    app.write_text("x = 2\n", encoding="utf-8")

    assert changed_since(repo, base) == ["src/app.py"]


def test_changed_since_detects_committed_edits_and_head_reset(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    base = snapshot(repo)
    assert base is not None

    # Commit a change on HEAD
    (repo / "src" / "app.py").write_text("x = 99\n", encoding="utf-8")
    _git(repo, "add", "src/app.py")
    _git(repo, "commit", "-m", "update app")
    assert changed_since(repo, base) == ["src/app.py"]

    # Commit a second change and reset HEAD back one commit
    base2 = snapshot(repo)
    assert base2 is not None
    (repo / "src" / "other.py").write_text("z = 1\n", encoding="utf-8")
    _git(repo, "add", "src/other.py")
    _git(repo, "commit", "-m", "add other")
    assert changed_since(repo, base2) == ["src/other.py"]

    base3 = snapshot(repo)
    assert base3 is not None
    _git(repo, "reset", "--hard", "HEAD~1")
    assert changed_since(repo, base3) == ["src/other.py"]


def test_is_runtime_paths() -> None:
    assert is_runtime("data/role-runs.jsonl")
    assert is_runtime("data\\experiments\\sessions\\s.json")
    assert is_runtime("./dashboard/public/data/evals.json")
    assert is_runtime("traces/policy-spans.jsonl")
    assert is_runtime("results/run.json")
    assert not is_runtime("packages/pipeline/src/pipeline/session_hook.py")
    assert not is_runtime("dashboard/src/pages/Traces.tsx")
    assert not is_runtime("data_utils/helper.py")


def test_path_allowed_windows_and_posix_patterns() -> None:
    patterns = [
        "packages\\pipeline\\src\\pipeline\\",
        "packages/pipeline/tests/**",
        "CHANGELIST.md",
        "docs/*.md",
    ]
    assert path_allowed("packages/pipeline/src/pipeline/git_enforcement.py", patterns)
    assert path_allowed("packages\\pipeline\\src\\pipeline\\nested\\a.py", patterns)
    assert path_allowed("packages/pipeline/tests/test_git_enforcement.py", patterns)
    assert path_allowed("packages/pipeline/tests/sub/test_x.py", patterns)
    assert path_allowed("CHANGELIST.md", patterns)
    assert path_allowed("docs/guide.md", patterns)
    assert not path_allowed("packages/pipeline/src/other.py", patterns)
    assert not path_allowed("packages/runtime/src/runtime/app.py", patterns)


@pytest.mark.parametrize("folder", ["src/game", "src/game/", "src/game/**", "src\\game", "./src/game"])
def test_an_assigned_folder_covers_its_contents_however_it_is_written(folder: str) -> None:
    assert path_allowed("src/game/a.py", [folder], literal=True)
    assert path_allowed("src/game/levels/one.py", [folder], literal=True)
    for outside in ("src/game2/a.py", "src/game-tools/a.py", "src/game.py", "src/a.py", "other/src/game/a.py", "src"):
        assert not path_allowed(outside, [folder], literal=True), outside


def test_an_assigned_file_covers_only_that_file() -> None:
    assert path_allowed("src/a.py", ["src/a.py"])
    for outside in ("src/a.pyi", "src/a.py.bak", "src/b.py", "src/a", "src"):
        assert not path_allowed(outside, ["src/a.py"]), outside
    # A pattern still matches only what it spells out.
    assert not path_allowed("docs/guide.md/x.py", ["docs/*.md"])
    assert not path_allowed("src/a/x.py", ["src/?"])
    assert not path_allowed("src/a.py", ["", ".", " "])


def test_check_turn_runtime_exclusion_and_violations(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    base = snapshot(repo)
    assert base is not None

    # Runtime-only writes do not trigger edit-code or assigned-paths violations
    (repo / "data").mkdir()
    (repo / "data" / "role-runs.jsonl").write_text("{}\n", encoding="utf-8")
    (repo / "dashboard" / "public" / "data").mkdir(parents=True)
    (repo / "dashboard" / "public" / "data" / "evals.json").write_text("[]", encoding="utf-8")

    res_runtime = check_turn(repo, base, forbidden=["edit-code"])
    assert res_runtime["active"] is True
    assert res_runtime["changed"] == []
    assert res_runtime["violations"] == []

    # Modifying code while edit-code is forbidden triggers edit-code violation
    (repo / "src" / "app.py").write_text("x = 42\n", encoding="utf-8")
    res_forb = check_turn(repo, base, forbidden=["edit-code"])
    assert res_forb["active"] is True
    assert res_forb["changed"] == ["src/app.py"]
    assert res_forb["violations"] == ["edit-code"]

    # When editing is allowed, assigned_paths restricts changes
    res_ok = check_turn(repo, base, forbidden=["redesign-plan"], assigned_paths=["src/"])
    assert res_ok["active"] is True
    assert res_ok["violations"] == []

    res_outside = check_turn(repo, base, forbidden=["redesign-plan"], assigned_paths=["docs/"])
    assert res_outside["active"] is True
    assert res_outside["violations"] == ["assigned-paths"]
    assert "src/app.py" in res_outside["reasons"][0]


def test_check_turn_inactive_for_non_git_or_missing_baseline(tmp_path: Path) -> None:
    non_git = tmp_path / "plain"
    non_git.mkdir()
    assert snapshot(non_git) is None
    res1 = check_turn(non_git, {"head_sha": "abc", "dirty": {}}, forbidden=["edit-code"])
    assert res1 == {
        "active": False, "changed": [], "violations": [],
        "diagnostic": "worktree-unavailable", "reasons": ["Cannot locate the Git worktree"],
    }

    repo = _init_git_repo(tmp_path)
    res2 = check_turn(repo, None, forbidden=["edit-code"])
    assert res2 == {
        "active": False, "changed": [], "violations": [],
        "diagnostic": "baseline-unavailable", "reasons": ["Cannot find a Git baseline for this turn"],
    }
    res3 = check_turn(repo, {}, forbidden=["edit-code"])
    assert res3 == {
        "active": False, "changed": [], "violations": [],
        "diagnostic": "baseline-head-unavailable", "reasons": ["Cannot find the baseline Git HEAD"],
    }


def test_passive_check_turn_compares_many_assigned_binary_assets(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    (repo / "README.md").write_text("# Existing dirty content\n", encoding="utf-8")
    (repo / "local.bin").write_bytes(b"\x00\xff")
    baseline = snapshot(repo, passive=True)
    assert baseline is not None

    (repo / "assets").mkdir()
    paths = [f"assets/frame-{frame:02d}.bin" for frame in range(64)]
    for frame, path in enumerate(paths):
        (repo / path).write_bytes(bytes([frame, 0, 255, 128]) * 16384)
    _git(repo, "add", paths[0])

    result, current = check_turn_with_snapshot(repo, baseline, passive=True, assigned_paths=["assets/"])

    assert result == {"active": True, "changed": paths, "violations": [], "reasons": []}
    assert current == snapshot(repo, passive=True)
    assert current["index"][paths[0]][0] == "A "
    assert current["index"][paths[1]] == ["??"]
    assert current["dirty"]["local.bin"] == baseline["dirty"]["local.bin"]

    (repo / "local.bin").write_bytes(b"\x11\xff")
    result = check_turn(repo, baseline, passive=True, assigned_paths=["assets/"])
    assert result["violations"] == ["assigned-paths"]
    assert result["changed"] == paths + ["local.bin"]


@pytest.mark.parametrize(("args_prefix", "code"), [
    (("rev-parse", "--verify", "HEAD^{commit}"), "head-unavailable"),
    (("status",), "status-unavailable"),
    (("ls-files", "--stage"), "index-unavailable"),
])
def test_passive_git_command_diagnostics_omit_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args_prefix: tuple[str, ...], code: str,
) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo, passive=True)
    assert baseline is not None
    original = git_enforcement._run_git

    def failing_git(root, args, **kwargs):
        if tuple(args[:len(args_prefix)]) == args_prefix:
            return subprocess.CompletedProcess(args, 1, "", "Private diagnostic from Git")
        return original(root, args, **kwargs)

    monkeypatch.setattr(git_enforcement, "_run_git", failing_git)
    captured, diagnostic = snapshot_with_diagnostic(repo, passive=True)
    assert captured is None
    assert diagnostic["diagnostic"] == code
    assert "Private diagnostic from Git" not in diagnostic["reasons"][0]

    result, current = check_turn_with_snapshot(repo, baseline, passive=True)
    assert current is None
    assert result == {"active": False, "changed": [], "violations": [], **diagnostic}


def test_passive_git_command_timeout_is_reported_without_process_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo, passive=True)
    assert baseline is not None
    original = subprocess.run

    def time_out_status(command, **kwargs):
        if "status" in command:
            assert kwargs["timeout"] == 120
            raise subprocess.TimeoutExpired(command, kwargs["timeout"], stderr=b"private output")
        return original(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", time_out_status)
    result, current = check_turn_with_snapshot(repo, baseline, passive=True)
    assert current is None
    assert result == {
        "active": False, "changed": [], "violations": [],
        "diagnostic": "git-timeout", "reasons": ["Git inspection timed out running git status"],
    }


@pytest.mark.parametrize(("digest", "code"), [
    ("<unsafe>", "file-unsafe"),
    ("<unreadable>", "file-unreadable"),
    ("<deleted>", "file-unavailable"),
])
def test_passive_turn_distinguishes_unavailable_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, digest: str, code: str,
) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo, passive=True)
    assert baseline is not None
    (repo / "private-file.bin").write_bytes(b"\xff\x00")
    monkeypatch.setattr(git_enforcement, "_hash_file", lambda *args, **kwargs: digest)

    result = check_turn(repo, baseline, passive=True, assigned_paths=["private-file.bin"])
    assert result["active"] is False
    assert result["diagnostic"] == code
    assert "private-file.bin" not in result["reasons"][0]


def test_passive_turn_reports_missing_baseline_index(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo)
    result = check_turn(repo, baseline, passive=True)
    assert result["active"] is False
    assert result["diagnostic"] == "baseline-index-unavailable"


def test_passive_turn_detects_tracked_file_deletion(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo, passive=True)
    (repo / "README.md").unlink()

    result = check_turn(repo, baseline, passive=True, assigned_paths=["src/"])
    assert result["active"] is True
    assert result["changed"] == ["README.md"]
    assert result["violations"] == ["assigned-paths"]


def test_passive_turn_detects_committed_edit(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo, passive=True)
    (repo / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "commit", "-am", "change application")

    result = check_turn(repo, baseline, passive=True, assigned_paths=["README.md"])
    assert result["active"] is True
    assert result["changed"] == ["src/app.py"]
    assert result["violations"] == ["assigned-paths"]


def test_check_turn_detects_different_linked_worktree(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "--detach", str(linked), "HEAD")
    base = snapshot(repo)
    assert base is not None
    (repo / "src" / "app.py").write_text("main dirty\n", encoding="utf-8")
    (linked / "README.md").write_text("linked dirty\n", encoding="utf-8")

    result = check_turn(linked, base, forbidden=[], assigned_paths=["src/"])
    assert result["active"] is True
    assert result["violations"] == ["worktree-mismatch"]
    assert "worktree-mismatch" in result["reasons"][0]


def test_check_turn_legacy_snapshot_retains_path_and_forbidden_checks(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo)
    assert baseline is not None
    legacy = {"head_sha": baseline["head_sha"], "dirty": baseline["dirty"]}
    (repo / "src" / "app.py").write_text("changed\n", encoding="utf-8")
    result = check_turn(repo, legacy, forbidden=["edit-code"])
    assert result["violations"] == ["edit-code"]
    assert check_turn(repo, legacy, forbidden=[], assigned_paths=["docs/"])["violations"] == ["assigned-paths"]


def test_check_turn_rooted_baseline_fails_closed_for_non_git_repo(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    baseline = snapshot(repo)
    assert baseline is not None
    non_git = tmp_path / "not-a-repo"
    non_git.mkdir()

    result = check_turn(non_git, baseline, forbidden=[])
    assert result["active"] is True
    assert result["violations"] == ["worktree-mismatch"]
    assert "not a git worktree" in result["reasons"][0]


def _commit_injector(repo: Path) -> None:
    src = repo / "packages" / "pipeline" / "src"
    src.mkdir(parents=True)
    (src / "injector.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add injector")
    # Force rename detection so a committed git mv would otherwise report only the destination.
    _git(repo, "config", "diff.renames", "true")


def test_committed_rename_into_runtime_data_is_edit_code_violation(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    _commit_injector(repo)
    base = snapshot(repo)
    assert base is not None

    (repo / "data").mkdir()
    _git(repo, "mv", "packages/pipeline/src/injector.py", "data/injector.py")
    _git(repo, "commit", "-m", "move injector into runtime data")

    changed = changed_since(repo, base)
    assert "packages/pipeline/src/injector.py" in changed
    assert "data/injector.py" in changed

    res = check_turn(repo, base, forbidden=["edit-code"])
    assert res["active"] is True
    assert "packages/pipeline/src/injector.py" in res["changed"]
    assert "data/injector.py" not in res["changed"]
    assert res["violations"] == ["edit-code"]


def test_committed_rename_outside_assigned_paths_is_violation(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    _commit_injector(repo)
    base = snapshot(repo)
    assert base is not None

    (repo / "docs").mkdir()
    _git(repo, "mv", "packages/pipeline/src/injector.py", "docs/injector.py")
    _git(repo, "commit", "-m", "move injector into docs")

    changed = changed_since(repo, base)
    assert "packages/pipeline/src/injector.py" in changed
    assert "docs/injector.py" in changed

    res = check_turn(repo, base, forbidden=[], assigned_paths=["docs/"])
    assert res["active"] is True
    assert "packages/pipeline/src/injector.py" in res["changed"]
    assert res["violations"] == ["assigned-paths"]
    assert "packages/pipeline/src/injector.py" in res["reasons"][0]
