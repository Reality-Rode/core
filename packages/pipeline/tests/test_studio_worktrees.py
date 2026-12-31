"""Studio sessions that work in their own Git worktree of the project."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from pipeline import claude_hook, orgs, session_hook, studio_worktrees, usage
from test_studio_docs import routed_studio  # noqa: F401
from test_studio_handoff import studio  # noqa: F401
from test_team_admission import harness  # noqa: F401

ENGINEER = ("--task", "Assign role-gameplay-engineer to build it", "--auto-role", "--assigned-paths", "src/")
REVIEWER = ("--task", "Assign role-reviewer to review it", "--auto-role")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout.strip()


def write(root, path, text="x"):
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


def record(cli, session, *actions, repo=None, ok=True):
    return cli("record", "--actions", json.dumps(list(actions)), "--outcome", "passed",
               *(("--repo", str(repo)) if repo else ()), session=session, ok=ok)


@pytest.fixture
def trees(studio, tmp_path):  # noqa: F811
    cli, project, org = studio
    folders = []
    for name in ("one", "two"):
        git(project, "worktree", "add", "-q", str(tmp_path / name))
        folders.append((tmp_path / name).resolve())
    return cli, project.resolve(), org, folders


def state(org, session):
    return json.loads((org / "data" / "role-sessions" / f"{session}.json").read_text(encoding="utf-8"))


def test_each_session_answers_only_for_its_own_worktree(trees):
    cli, project, org, (one, two) = trees
    first = cli("admit", *ENGINEER, "--repo", str(one), session="first")
    assert first["studio_worktree"] == str(one) and f"works only in {one}" in first["pack_text"]
    assert "shared_checkout" not in cli("admit", *ENGINEER, "--repo", str(two), session="second")
    cli("admit", *REVIEWER, session="main")
    assert state(org, "first")["studio_project"] == str(project) and "studio_worktree" not in state(org, "main")
    write(one, "src/a.py")
    git(one, "add", "-A")
    git(one, "commit", "-qm", "First")
    write(two, "src/b.py")
    # The records are the organization's, and other worktrees' files are nobody else's concern.
    assert record(cli, "first", "edit_file src/a.py", repo=one)["git_check"]["changed"] == ["src/a.py"]
    second = record(cli, "second", "edit_file src/b.py")
    assert second["passed"] and second["git_check"]["changed"] == ["src/b.py"]
    assert record(cli, "main", "read_file src/a.py")["git_check"]["changed"] == []


def test_limits_hold_in_a_worktree(trees):
    cli, _, org, (one, two) = trees
    cli("admit", *ENGINEER, "--repo", str(one), session="first")
    cli("admit", *REVIEWER, "--repo", str(two), session="reader")
    write(one, "other/a.py")
    write(two, "src/a.py")
    assert record(cli, "first", "edit_file other/a.py")["git_check"]["violations"] == ["assigned-paths"]
    assert record(cli, "reader", "read_file a")["git_check"]["violations"] == ["edit-code"]
    limits = state(org, "first")
    draft = {"project": str(one)}
    assert claude_hook._assigned("src/a.py", {}, draft, limits)
    assert not claude_hook._assigned(str(two / "src/a.py"), {}, draft, limits)


def test_a_session_keeps_the_folder_it_started_in(trees):
    cli, project, _, (one, two) = trees
    cli("admit", *ENGINEER, "--repo", str(one), session="first")
    cli("admit", *ENGINEER, session="main")
    assert "Start a new session" in record(cli, "first", repo=two, ok=False)["error"]
    assert "Start a new session" in record(cli, "main", repo=one, ok=False)["error"]
    # Naming the project folder does not move the session there.
    write(project, "src/a.py")
    assert record(cli, "first", repo=project)["git_check"]["changed"] == []
    assert cli("admit", *ENGINEER, session="first")["studio_worktree"] == str(one)


def test_a_workflow_keeps_its_worktree_across_roles(trees):
    cli, project, org, (one, _) = trees
    cli("admit", "--task", "Dash brief", "--repo", str(one))
    assert record(cli, "build", "read_file brief.md")["passed"]
    assert cli("handoff", "--text", "Producer checks")["role_id"] == "role-game-designer"
    assert state(org, "build")["git_baseline"]["worktree_root"] == str(one)


def test_other_folders_are_refused(trees, tmp_path):
    cli, project, _, (one, _) = trees
    git(tmp_path, "clone", "-q", str(project), "clone")
    shutil.copytree(one, tmp_path / "copied")
    git(tmp_path, "init", "-q", "unrelated")
    # A pointer to the project's own Git folder does not make a worktree.
    write(tmp_path, "forged/.git", f"gitdir: {project / '.git'}\n")
    write(tmp_path, "plain/a.txt")
    for name in ("clone", "copied", "unrelated", "forged", "plain"):
        reply = cli("admit", *ENGINEER, "--repo", str(tmp_path / name), session=name, ok=False)
        assert "separate clone is not supported" in reply["error"], name


def test_a_removed_worktree_stops_the_session(trees):
    cli, project, _, (one, _) = trees
    cli("admit", *ENGINEER, "--repo", str(one), session="first")
    git(project, "worktree", "remove", "--force", str(one))
    assert "worktree is missing" in record(cli, "first", ok=False)["error"]
    git(project, "worktree", "prune")
    git(project, "worktree", "add", "-q", str(one), "one")
    assert record(cli, "first")["passed"]


def test_another_organizations_project_is_refused(trees):
    cli, _, org, (one, _) = trees
    harness = org.parents[1]
    orgs.create(harness, "other", "Other", template="game-dev-studio", target_repo=str(one))
    assert "another organization: other" in cli("admit", *ENGINEER, "--repo", str(one), session="first", ok=False)["error"]


def test_a_project_that_is_itself_a_worktree(studio, tmp_path):  # noqa: F811
    _, project, org = studio
    git(project, "worktree", "add", "-q", str(tmp_path / "one"))
    assert studio_worktrees.find(tmp_path / "one", project) == project.resolve()
    assert studio_worktrees.find(tmp_path / "one", tmp_path / "one") is None
    (project / "deep").mkdir()
    assert studio_worktrees.find(tmp_path / "one", project / "deep") == project.resolve()


@pytest.mark.parametrize("reviewer_in_worktree", (False, True))
def test_a_review_reads_the_authors_worktree(trees, reviewer_in_worktree):
    cli, project, org, (one, two) = trees
    cli("admit", *ENGINEER, "--repo", str(one), session="author")
    write(one, "src/a.py", "new")
    write(project, "src/a.py", "old")
    record(cli, "author", "edit_file src/a.py")
    where = ("--repo", str(two)) if reviewer_in_worktree else ()
    cli("admit", *REVIEWER, "--reviews", "author", *where, session="reviewer")
    assert state(org, "reviewer")["review_assignment"]["root"] == str(one)


def test_a_review_of_the_project_folder_from_a_worktree(trees):
    cli, project, org, (one, _) = trees
    cli("admit", *ENGINEER, session="author")
    write(project, "src/a.py", "new")
    write(one, "src/a.py", "old")
    record(cli, "author", "edit_file src/a.py")
    cli("admit", *REVIEWER, "--reviews", "author", "--repo", str(one), session="reviewer")
    assert state(org, "reviewer")["review_assignment"]["root"] == str(project)


def test_codex_token_use_in_a_worktree(trees, codex_test_home):
    cli, _, org, (one, _) = trees
    text = codex_test_home.read_text(encoding="utf-8")
    meta = {"type": "session_meta", "payload": {"id": "00000000-0000-0000-0000-000000000001", "cwd": str(one)}}
    codex_test_home.write_text(json.dumps(meta) + "\n" + text, encoding="utf-8")
    cli("admit", *ENGINEER, "--repo", str(one), session="first")
    record(cli, "first", "read_file a")
    found = usage.collect(org.parents[1], org_id="test-studio", data_dir=org / "data")["rows"]
    assert [row["sessions"] for row in found if row["usage"]] == [["first"]]


@pytest.fixture
def routed_tree(routed_studio, tmp_path):  # noqa: F811
    cli, project, _ = routed_studio
    git(project, "worktree", "add", "-q", str(tmp_path / "one"))
    return cli, project.resolve(), (tmp_path / "one").resolve()


def test_a_worktree_belongs_to_the_projects_team(routed_tree, tmp_path, monkeypatch):
    cli, project, one = routed_tree
    monkeypatch.chdir(tmp_path)
    # The organization and team come from the project's assignment, without --org.
    reply = cli("admit", "--session", "first", "--task", "Assign role-reviewer to document it", "--auto-role", "--repo", str(one))
    assert (reply["org_id"], reply["team_id"], reply["studio_worktree"]) == ("example", "crew", str(one))
    assert reply["docs_only"] and reply["assigned_paths"] == ["docs/"]
    write(one, "docs/a.md")
    result = cli("record", "--session", "first", "--actions", "edit_file docs/a.md", "--outcome", "passed", "--repo", str(one))
    assert result["passed"] and result["git_check"]["changed"] == ["docs/a.md"]
    assert not (project / "docs" / "a.md").exists()
    refused = cli("admit", "--session", "other", "--task", "Review", "--repo", str(one), "--org", "default", ok=False)
    assert not refused["ok"]


def test_a_worktree_inside_the_assigned_folder_is_checked_itself(routed_tree):
    cli, project, _ = routed_tree
    inside = project / ".claude" / "worktrees" / "two"
    git(project, "worktree", "add", "-q", str(inside))
    reply = cli("admit", "--session", "first", "--task", "Assign role-reviewer to document it", "--auto-role", "--repo", str(inside))
    assert reply["studio_worktree"] == str(inside)


def test_starting_in_a_worktree_without_naming_it_is_explained(routed_tree, monkeypatch):
    cli, project, one = routed_tree
    monkeypatch.chdir(one)
    reply = cli("admit", "--session", "first", "--task", "Assign role-reviewer to review it", "--auto-role")
    assert reply["team_id"] == "crew" and "studio_worktree" not in reply
    assert str(project) in reply["worktree_note"] and f"--repo {one}" in reply["worktree_note"]
