"""Studio documentation permissions for the passive Git check."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from pipeline.edit_scope import is_document
from pipeline.git_enforcement import _document_changes_outside_scope, check_turn, snapshot


def _write(repo: Path, relative: str, content: str = "Documentation\n") -> Path:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@realityrode.dev")
    _git(repo, "config", "user.name", "Test")
    # Passive inspection ignores global and system Git configuration.
    _git(repo, "config", "core.autocrlf", "false")
    _write(repo, "docs/plans/original.md")
    _write(repo, "src/app.py", "VALUE = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "Initial project")
    return repo


def _docs_check(repo: Path, baseline, paths) -> dict:
    return check_turn(
        repo, baseline, forbidden=["edit-code"], assigned_paths=paths, passive=True,
        docs_only=True,
    )


@pytest.mark.parametrize(("path", "allowed"), [
    ("docs/plans/idea.md", True),
    ("docs/notes.TXT", True),
    ("docs/plans/AGENTS.md", False),
    ("docs/plans/AGENTS.override.md", False),
    ("docs/plans/sKiLl.TxT", False),
    ("docs/CLAUDE.md", False),
    ("docs/CLAUDE.local.md", False),
    ("docs/GEMINI.md", False),
    ("docs/CHANGELIST.md", False),
    ("docs/copilot-instructions.md", False),
    ("docs/developer.instructions.md", False),
    ("docs/plans/.github/instructions.md", False),
    ("docs/Policies/rule.md", False),
    ("docs/roles/planner.md", False),
    ("docs/workflows/review.md", False),
    ("docs/templates/review.md", False),
    ("docs/prompts/review.md", False),
    ("docs/eval/evidence.md", False),
    ("docs/automation/review.txt", False),
    ("docs/hooks/pre-commit.md", False),
    ("docs/knowledge/note.txt", False),
    ("docs/role-description/notes.txt", True),
    ("docs/example.py", False),
    ("Docs/idea.md", False),
    ("docs-other/idea.md", False),
    ("README.md", False),
])
def test_classify_existing_paths(tmp_path: Path, path: str, allowed: bool) -> None:
    _write(tmp_path, path)
    assert is_document(tmp_path, path) is allowed
    assert is_document(tmp_path, path.replace("/", "\\")) is allowed


def test_reject_nonliteral_and_nonfile_targets(tmp_path: Path) -> None:
    doc = _write(tmp_path, "docs/notes.txt")
    (tmp_path / "docs" / "directory.md").mkdir()
    for unsafe in (
        str(doc), "docs/notes.txt:stream", "docs/notes.txt.", "docs/notes.txt ",
        "docs//notes.txt", "./docs/notes.txt", "docs/../docs/notes.txt", "docs/NOTES.txt",
        "docs/missing.md", "docs/directory.md", "docs/NUL.txt",
    ):
        assert not is_document(tmp_path, unsafe)


def test_reject_hard_links(tmp_path: Path) -> None:
    doc = _write(tmp_path, "docs/notes.txt")
    os.link(doc, tmp_path / "docs" / "alias.md")
    assert not is_document(tmp_path, "docs/alias.md")
    assert not is_document(tmp_path, "docs/notes.txt")


def test_reject_symlinked_target_and_parent(tmp_path: Path) -> None:
    doc = _write(tmp_path, "docs/notes.txt")
    _write(tmp_path, "outside/notes.txt")
    try:
        (tmp_path / "docs" / "alias.md").symlink_to(doc)
        (tmp_path / "docs" / "nested").symlink_to(tmp_path / "outside", target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Symlink creation is unavailable: {exc}")
    assert not is_document(tmp_path, "docs/alias.md")
    assert not is_document(tmp_path, "docs/nested/notes.txt")


@pytest.mark.skipif(os.name == "nt", reason="Windows chmod cannot set POSIX execute bits")
def test_reject_executable_worktree_document(tmp_path: Path) -> None:
    doc = _write(tmp_path, "docs/notes.txt")
    doc.chmod(0o744)
    assert not is_document(tmp_path, "docs/notes.txt")


def test_assigned_document_create_edit_and_stage(project: Path) -> None:
    baseline = snapshot(project, passive=True)
    _write(project, "docs/plans/original.md", "Revised plan\n")
    _write(project, "docs/new.txt")
    paths = ["docs\\plans\\original.md", "docs/new.txt"]
    before_stage = _docs_check(project, baseline, paths)
    assert before_stage["active"] is True
    assert before_stage["changed"] == ["docs/new.txt", "docs/plans/original.md"]
    assert before_stage["violations"] == []
    _git(project, "add", "docs")
    assert _docs_check(project, baseline, paths) == before_stage


@pytest.mark.parametrize("paths", [
    None, [], ["docs/**"], ["docs/*.txt"], ["./docs/new.txt"],
    ["/docs/new.txt"], ["docs/NEW.txt"], ["docs/plans/original.md"],
])
def test_assignment_must_match_literal_document(project: Path, paths) -> None:
    baseline = snapshot(project, passive=True)
    _write(project, "docs/new.txt")
    assert _docs_check(project, baseline, paths)["violations"] == ["edit-code"]


def test_directory_assignment_is_bounded_to_literal_components(project: Path) -> None:
    baseline = snapshot(project, passive=True)
    _write(project, "docs/plans/new.txt")
    for paths in (["docs/"], ["docs/plans/"], ["docs\\plans\\"], ["docs"], ["docs/plans"]):
        assert _docs_check(project, baseline, paths)["violations"] == []
    for paths in (["docs/plan/"], ["Docs/"], ["docs/plan"], ["Docs"], ["docs/plans/**"]):
        assert _docs_check(project, baseline, paths)["violations"] == ["edit-code"]


def test_literal_backslash_in_git_evidence_is_not_a_separator(project: Path) -> None:
    baseline = snapshot(project, passive=True)
    assert baseline is not None
    _write(project, "docs/plans/new.txt")
    # Exercise POSIX Git evidence on Windows too, where a literal backslash
    # cannot be created in a filename.
    evidence = "docs/plans\\new.txt"
    current = {"index": {evidence: ["??"]}}
    assert is_document(project, evidence)
    assert _document_changes_outside_scope(
        project, project, [evidence], ["docs\\"], baseline, current,
    ) == [evidence]


def test_mixed_change_never_grants_code_or_runtime_write(project: Path) -> None:
    baseline = snapshot(project, passive=True)
    _write(project, "docs/new.md")
    _write(project, "docs/plans/agents.md")
    _write(project, "src/app.py", "VALUE = 2\n")
    _write(project, "data/notes.txt")
    paths = ["docs/new.md", "docs/plans/agents.md", "src/app.py", "data/notes.txt"]
    result = _docs_check(project, baseline, paths)
    assert result["violations"] == ["edit-code"]
    assert result["changed"] == sorted(paths)
    assert "docs/new.md" not in result["reasons"][0]


def test_unchanged_preexisting_dirty_code_is_ignored(project: Path) -> None:
    _write(project, "src/app.py", "VALUE = 2\n")
    baseline = snapshot(project, passive=True)
    _write(project, "docs/new.txt")
    result = _docs_check(project, baseline, ["docs/new.txt"])
    assert result["changed"] == ["docs/new.txt"]
    assert result["violations"] == []


@pytest.mark.parametrize("mode", ["100755", "120000"])
def test_reject_unsafe_index_mode_with_regular_worktree(project: Path, mode: str) -> None:
    baseline = snapshot(project, passive=True)
    doc = _write(project, "docs/new.md")
    blob = _git(project, "hash-object", "-w", "docs/new.md")
    _git(project, "update-index", "--add", "--cacheinfo", mode, blob, "docs/new.md")
    assert is_document(project, "docs/new.md")
    assert doc.is_file()
    assert _docs_check(project, baseline, ["docs/new.md"])["violations"] == ["edit-code"]


@pytest.mark.parametrize("mode", ["100755", "120000"])
def test_reject_converting_clean_non_document_mode_to_regular(project: Path, mode: str) -> None:
    relative = "docs/special.md"
    _git(project, "config", "core.filemode", "false")
    _git(project, "config", "core.symlinks", "false")
    _write(project, relative, "original")
    blob = _git(project, "hash-object", "-w", relative)
    _git(project, "update-index", "--add", "--cacheinfo", mode, blob, relative)
    _git(project, "commit", "-m", "Track file with a non-document mode")
    baseline = snapshot(project, passive=True)
    assert baseline is not None and relative not in baseline["index"]
    _write(project, relative, "updated")
    blob = _git(project, "hash-object", "-w", relative)
    _git(project, "update-index", "--cacheinfo", "100644", blob, relative)
    assert is_document(project, relative)
    assert _docs_check(project, baseline, [relative])["violations"] == ["edit-code"]


@pytest.mark.parametrize("operation", ["delete", "rename", "staged-delete-with-replacement"])
def test_reject_document_deletes_and_renames(project: Path, operation: str) -> None:
    old, new = "docs/plans/original.md", "docs/plans/renamed.md"
    baseline = snapshot(project, passive=True)
    if operation == "rename":
        _git(project, "mv", old, new)
    elif operation == "staged-delete-with-replacement":
        _git(project, "rm", old)
        _write(project, old)
    else:
        (project / old).unlink()
    assert _docs_check(project, baseline, [old, new])["violations"] == ["edit-code"]


def test_reject_head_movement_even_with_only_document_edits(project: Path) -> None:
    baseline = snapshot(project, passive=True)
    _write(project, "docs/new.txt")
    _git(project, "add", "docs/new.txt")
    _git(project, "commit", "-m", "Add docs")
    assert _docs_check(project, baseline, ["docs/new.txt"])["violations"] == ["edit-code"]


def test_docs_exception_is_opt_in_and_requires_passive_check(project: Path) -> None:
    baseline = snapshot(project, passive=True)
    _write(project, "docs/new.txt")
    settings = dict(
        forbidden=["edit-code"], assigned_paths=["docs/new.txt"],
    )
    assert check_turn(project, baseline, passive=True, **settings)["violations"] == ["edit-code"]
    with pytest.raises(ValueError, match="require passive"):
        check_turn(project, baseline, docs_only=True, **settings)
    settings["forbidden"].append("edit-docs")
    assert check_turn(
        project, baseline, passive=True, docs_only=True, **settings,
    )["violations"] == ["edit-code"]
