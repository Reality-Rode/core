"""Commits that a Studio session brings in are traced to the sessions that made them."""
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
    assert result["passed"] and f"1 commit arrived from elsewhere with no session behind it: {stray[:10]}" in result["reason"]


def test_a_fully_recorded_import_adds_no_note(trees):  # noqa: F811
    cli, project, _, (one, _) = trees
    cli("admit", *ENGINEER, "--repo", str(one), session="author")
    commit(one, "src/a.py")
    record(cli, "author", "edit_file src/a.py")
    cli("admit", *ENGINEER, session="import")
    git(project, "merge", "-q", "--ff-only", "one")
    result = record(cli, "import", "edit_file src/a.py")
    assert result["commits"]["without_session"] == 0 and "arrived" not in result["reason"]


def test_a_merge_made_elsewhere_and_a_copied_commit_have_no_session(trees):  # noqa: F811
    cli, project, _, (one, two) = trees
    cli("admit", *ENGINEER, "--repo", str(two), session="author")
    copied = commit(two, "src/b.py")
    record(cli, "author", "edit_file src/b.py")
    commit(one, "src/a.py")
    git(one, "merge", "-q", "--no-ff", "--no-edit", "two")
    cli("admit", *ENGINEER, session="import")
    git(project, "merge", "-q", "--ff-only", "one")
    # The author's own commit is linked. The other commit and the merge are not.
    found = record(cli, "import", "edit_file src/a.py")["commits"]
    assert (found["made"], found["imported"], found["without_session"]) == (0, 3, 2)
    git(project, "reset", "-q", "--hard", "HEAD~1")
    git(project, "commit", "-q", "--allow-empty", "-m", "Other")
    cli("admit", *ENGINEER, session="copy")
    git(project, "cherry-pick", copied)
    assert record(cli, "copy", "edit_file src/b.py")["commits"]["without_session"] == 1


def test_no_commits_and_no_log(trees):  # noqa: F811
    cli, project, _, _ = trees
    cli("admit", *ENGINEER, session="main")
    write(project, "src/a.py")
    assert "commits" not in record(cli, "main", "edit_file src/a.py")
    commit(project, "src/b.py")
    (project / ".git" / "logs" / "HEAD").unlink()
    result = record(cli, "main", "edit_file src/a.py")
    assert result["passed"] and result["commits"] == {"unavailable": True}
    assert "Could not tell which commits" in result["reason"]


def test_a_long_list_is_shortened():
    found = {"without_session": 7, "without_session_commits": [{"commit": str(n) * 40} for n in range(7)]}
    assert session_commits.note(found).endswith("4444444444, ...")
