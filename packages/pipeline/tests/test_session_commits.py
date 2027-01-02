"""Commits that a Studio session brings in are traced to the sessions that made them."""
import subprocess

import pytest

from pipeline import session_commits
from test_studio_handoff import studio  # noqa: F401
from test_studio_worktrees import ENGINEER, git, record, state, trees, write  # noqa: F401


def commit(root, path, subject="Work"):
    write(root, path)
    git(root, "add", "-A")
    git(root, "commit", "-qm", subject)
    return git(root, "rev-parse", "HEAD")


def test_an_import_names_its_sessions_and_the_commits_without_one(trees):  # noqa: F811
    cli, project, org, (one, two) = trees
    cli("admit", *ENGINEER, "--repo", str(one), session="author")
    made = [commit(one, "src/a.py"), commit(one, "src/b.py")]
    own = record(cli, "author", "edit_file src/a.py")
    assert (own["commits"]["made"], own["commits"]["imported"]) == (2, 0)
    assert state(org, "author")["commits_made"] == made
    stray = commit(two, "src/c.py", "Nobody recorded this")

    cli("admit", *ENGINEER, session="import")
    git(project, "merge", "-q", "--ff-only", "one")
    git(project, "merge", "-q", "--no-edit", "two")
    result = record(cli, "import", "edit_file src/a.py")
    found = result["commits"]
    # The merge commit itself is the importing session's work.
    assert (found["made"], found["imported"], found["without_session"]) == (1, 3, 1)
    assert found["from_sessions"] == [{"session_id": "author", "role_id": "role-gameplay-engineer", "commits": 2}]
    assert found["without_session_commits"] == [{"commit": stray, "subject": "Nobody recorded this"}]
    assert result["passed"] and f"1 commit could not be traced to a session: {stray[:10]}" in result["reason"]


def test_a_fully_recorded_import_adds_no_note(trees):  # noqa: F811
    cli, project, _, (one, _) = trees
    cli("admit", *ENGINEER, "--repo", str(one), session="author")
    commit(one, "src/a.py")
    record(cli, "author", "edit_file src/a.py")
    cli("admit", *ENGINEER, session="import")
    git(project, "merge", "-q", "--ff-only", "one")
    result = record(cli, "import", "edit_file src/a.py")
    assert result["commits"]["without_session"] == 0 and "traced" not in result["reason"]


def start(trees, session="main", repo=None):  # noqa: F811
    trees[0]("admit", *ENGINEER, *(("--repo", str(repo)) if repo else ()), session=session)


def found_in(trees, session="main"):  # noqa: F811
    return record(trees[0], session, "read_file a")["commits"]


def test_a_commit_from_before_the_session_is_not_its_own(trees):  # noqa: F811
    _, project, org, _ = trees
    main = git(project, "branch", "--show-current")
    git(project, "checkout", "-qb", "feature")
    earlier = commit(project, "src/a.py")
    git(project, "checkout", "-q", main)
    start(trees)
    git(project, "merge", "-q", "--ff-only", "feature")
    found = found_in(trees)
    assert (found["made"], found["without_session"]) == (0, 1) and "commits_made" not in state(org, "main")
    assert found["without_session_commits"][0]["commit"] == earlier


def test_work_in_the_step_is_the_sessions_own(trees):  # noqa: F811
    _, project, _, _ = trees
    start(trees)
    commit(project, "src/a.py", "Fix Fast-forward")
    git(project, "revert", "--no-edit", "HEAD")
    commit(project, "src/b.py")
    git(project, "commit", "-q", "--amend", "-m", "Better")
    assert (found := found_in(trees))["made"] == 3 and found["without_session"] == 0


def test_a_merge_made_elsewhere_has_no_session(trees):  # noqa: F811
    _, project, _, (one, two) = trees
    start(trees, "author", two)
    commit(two, "src/b.py")
    found_in(trees, "author")
    commit(one, "src/a.py")
    git(one, "merge", "-q", "--no-ff", "--no-edit", "two")
    start(trees)
    # With -m, Git adds a remark after "Fast-forward".
    git(project, "merge", "-q", "-m", "note", "one")
    found = found_in(trees)
    assert (found["made"], found["imported"], found["without_session"]) == (0, 3, 2)


def test_a_rebase_keeps_the_sessions_own_commits(trees):  # noqa: F811
    _, project, org, (one, _) = trees
    start(trees, "author", one)
    commit(one, "src/a.py")
    commit(project, "src/up.py")
    git(project, "merge", "-q", "--no-ff", "--no-edit", "-m", "Merge", "two")
    git(one, "rebase", "-q", git(project, "rev-parse", "HEAD"))
    found = found_in(trees, "author")
    assert (found["made"], found["copied"], found["imported"]) == (1, 0, 1)
    assert git(one, "rev-parse", "HEAD") in state(org, "author")["commits_made"]


@pytest.mark.parametrize("conflict", (False, True))
def test_a_copied_commit_is_named(trees, conflict):  # noqa: F811
    _, project, _, (one, _) = trees
    if conflict:
        write(project, "src/a.py", "other")
        git(project, "add", "-A")
        git(project, "commit", "-qm", "Other")
    write(one, "src/a.py", "mine")
    git(one, "add", "-A")
    git(one, "-c", "user.email=other@example.invalid", "commit", "-qm", "Elsewhere")
    start(trees)
    if conflict:
        with pytest.raises(subprocess.CalledProcessError):
            git(project, "cherry-pick", "one")
        write(project, "src/a.py", "both")
        git(project, "add", "-A")
        git(project, "-c", "core.editor=true", "cherry-pick", "--continue")
    else:
        git(project, "cherry-pick", "one")
    assert (found := found_in(trees))["copied"] == found["without_session"] == 1


def test_a_cherry_pick_that_only_moves_forward(trees):  # noqa: F811
    _, project, _, (one, _) = trees
    commit(one, "src/a.py")
    start(trees)
    git(project, "cherry-pick", "--ff", "one")
    found = found_in(trees)
    assert (found["made"], found["copied"], found["imported"], found["without_session"]) == (0, 0, 1, 1)


def test_an_applied_patch_is_named(trees):  # noqa: F811
    _, project, _, (one, _) = trees
    write(one, "src/a.py")
    git(one, "add", "-A")
    git(one, "-c", "user.email=other@example.invalid", "commit", "-qm", "Elsewhere")
    git(one, "format-patch", "-q", "-1", "-o", str(one.parent / "patches"))
    start(trees)
    commit(project, "src/b.py")
    git(project, "am", "-q", *map(str, (one.parent / "patches").iterdir()))
    found = found_in(trees)
    assert (found["made"], found["copied"], found["without_session"]) == (1, 1, 1)


def test_an_own_commit_that_git_removed_does_not_hide_the_rest(trees, monkeypatch):  # noqa: F811
    _, project, _, _ = trees
    monkeypatch.setattr(session_commits, "_BATCH", 1)
    known = git(project, "rev-parse", "HEAD")
    assert list(session_commits._authorship(project, ["0" * 39 + "1", known])) == [known]
    monkeypatch.setattr(session_commits, "_BATCH", 300)
    assert list(session_commits._authorship(project, ["0" * 39 + "1", known])) == [known]


@pytest.mark.parametrize("message, kind", (
    ("rebase (reset): 'onto'", "moved"), ("rebase (pick): Work", "copied"), ("cherry-pick: fast-forward", "moved"),
    ("cherry-pick: Work", "copied"), ("merge two: In-index merge", "made"), ("merge two: Fast-forward", "moved"),
))
def test_what_a_log_message_means(message, kind):
    assert session_commits._kind(message) == kind


def test_a_subject_in_another_encoding(trees):  # noqa: F811
    _, project, org, (one, _) = trees
    git(one, "commit", "-q", "--allow-empty", "-m", "Plain")
    subprocess.run(["git", "-C", str(one), "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                    "-c", "i18n.commitEncoding=ISO-8859-1", "commit", "--allow-empty", "-q", "-F", "-"],
                   input=b"caf\xe9\n", check=True)
    raw_commit = subprocess.run(["git", "-C", str(one), "cat-file", "commit", "HEAD"],
                                check=True, capture_output=True).stdout
    assert raw_commit.endswith(b"\n\ncaf\xe9\n")
    start(trees)
    git(project, "merge", "-q", "--ff-only", "one")
    own = commit(project, "src/a.py")
    found = found_in(trees)
    assert found["without_session"] == 2 and state(org, "main")["commits_made"] == [own]
    assert "Plain" in {item["subject"] for item in found["without_session_commits"]}


def test_no_commits_and_an_incomplete_log(trees):  # noqa: F811
    cli, project, _, _ = trees
    start(trees)
    write(project, "src/a.py")
    assert "commits" not in record(cli, "main", "edit_file src/a.py")
    commit(project, "src/b.py")
    log = project / ".git" / "logs" / "HEAD"
    log.write_text(log.read_text(encoding="utf-8").splitlines(keepends=True)[-1], encoding="utf-8")
    result = record(cli, "main", "edit_file src/a.py")
    assert result["passed"] and result["commits"] == {"unavailable": True}
    assert "log for this step is incomplete" in result["reason"]


def test_a_handoff_starts_a_new_step(trees):  # noqa: F811
    cli, project, _, (one, _) = trees
    cli("admit", "--task", "Dash brief")
    record(cli, "build", "read_file a")
    commit(one, "src/a.py")
    cli("handoff", "--text", "Checked")
    git(project, "merge", "-q", "--ff-only", "one")
    assert found_in(trees, "build")["without_session"] == 1


def test_a_long_list_is_shortened():
    found = {"without_session": 7, "more": True, "without_session_commits": [{"commit": str(n) * 40} for n in range(7)]}
    assert session_commits.note(found).startswith("At least 7") and session_commits.note(found).endswith("4444444444, ...")
