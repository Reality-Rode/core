"""Task files for assistants that RealityRode cannot reach."""
import io
import json
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

import pytest

from pipeline import session_hook, task_file

KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"


def git(repo, *arguments):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                           *arguments], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def job(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("RR_ORG", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    repo = tmp_path / "project"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "a.py").write_text("x = 1\n")
    (repo / "notes.md").write_text("notes\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "First")
    places = [f"--data-dir={tmp_path / 'data'}", f"--knowledge-dir={KNOWLEDGE}"]

    def run(task, *options, session="grok-1"):
        code = task_file.main([f"--session={session}", "--provider=xai", f"--task={task}", f"--repo={repo}",
                               f"--out={tmp_path / 'task.md'}", f"--result={tmp_path / 'result.md'}", *places, *options])
        reply = json.loads(capsys.readouterr().out)
        assert code == (0 if reply["ok"] else 1)
        return reply

    def record(actions, session="grok-1"):
        session_hook.main([*places, "record", f"--session={session}", f"--actions={actions}", "--outcome=passed",
                           f"--repo={repo}"])
        return json.loads(capsys.readouterr().out)

    return SimpleNamespace(run=run, record=record, repo=repo, folder=tmp_path, file=tmp_path / "task.md")


def test_review_file_has_role_commit_and_result(job):
    reply = job.run("Review the total function", "--base=HEAD")
    commit = git(job.repo, "rev-parse", "HEAD")
    text = job.file.read_text(encoding="utf-8")
    assert (reply["role_id"], reply["model_hint"], reply["commit"]) == ("role-reviewer", "xai/grok-4.7#high", commit)
    assert reply["characters"] == len(text) and reply["warnings"] == []
    assert text.startswith("# Task\n\nReview the total function\n") and text.endswith(f"\n{reply['last_line']}\n")
    assert "Forbidden actions: edit-code" in text and "### policy-test-integrity" in text
    assert "This job is read-only" in text and str(job.folder / "result.md") in text
    assert f"from commit `{commit}` to commit `{commit}`" in text
    message = reply["message"]
    assert re.fullmatch("End of task file [0-9a-f]{8}", reply["last_line"]) and text.count(reply["last_line"]) == 1
    assert reply["last_line"] not in message  # Copying it proves that the whole file was read.
    assert len(message) < 1000 and str(job.file) in message and str(job.folder / "result.md") in message
    assert b"\r" not in job.file.read_bytes()
    assert job.record("read_file")["git_check"]["violations"] == []


def test_review_leaves_out_later_commits_on_the_base_branch(job):
    first = git(job.repo, "rev-parse", "HEAD")
    git(job.repo, "branch", "work")
    git(job.repo, "commit", "-qm", "Later", "--allow-empty")
    git(job.repo, "branch", "later")
    git(job.repo, "checkout", "-q", "work")
    git(job.repo, "commit", "-qm", "Work", "--allow-empty")
    work = git(job.repo, "rev-parse", "HEAD")
    job.run("Review the total function", "--base=later")
    assert f"from commit `{first}` to commit `{work}`" in job.file.read_text(encoding="utf-8")


def test_edits_outside_the_assigned_folder_are_reported(job):
    reply = job.run("Implement a total function", "--assigned-paths=src/")
    assert reply["role_id"] == "role-implementer" and reply["warnings"] == []
    assert "Change only these files and folders: `src/`." in job.file.read_text(encoding="utf-8")
    (job.repo / "src" / "a.py").write_text("x = 2\n")
    (job.repo / "notes.md").write_text("changed\n")
    assert job.record("read_file,edit_file")["git_check"]["violations"] == ["assigned-paths"]


def test_warnings(job):
    (job.repo / "notes.md").write_text("changed\n")
    warnings = job.run("Implement a total function", "--limit=1000")["warnings"]
    assert len(warnings) == 3
    assert "over your limit of 1000" in warnings[0]
    assert "uncommitted" in warnings[1] and "--assigned-paths" in warnings[2]
    assert job.file.exists()


def test_limit_counts_the_whole_file(job):
    size = job.run("Review the total function")["characters"]
    job.file.unlink()
    assert job.run("Review the total function", f"--limit={size}", session="grok-2")["characters"] == size
    # The first job is still open in the same folder, so only that warning may appear.
    job.file.unlink()
    warnings = job.run("Review the total function", f"--limit={size - 1}", session="grok-3")["warnings"]
    assert [("limit" in item, "checkout" in item) for item in warnings] == [(True, False), (False, True)]


@pytest.mark.parametrize("options, message", [
    (["--out={project}/task.md"], "--out must be outside"),
    (["--result={project}/result.md"], "--result must be outside"),
    (["--result={folder}/task.md"], "must be different"),
    (["--result={folder}/missing/result.md"], "does not exist"),
    (["--out={project}/../project/src/a.py"], "--out must be outside"),
    (["--base=missing"], "Git found no answer"),
    (["--base=--all"], "Git found no answer"),
    (["--repo={folder}"], "Git found no answer"),
    (["--limit=0"], "at least 1"),
    (["--task= "], "empty"),
    (["--task=Review it with API_KEY=abcdef1234567890"], "password or key"),
])
def test_a_refused_request_admits_nothing(job, options, message):
    reply = job.run("Review the total function",
                    *(item.format(project=job.repo, folder=job.folder) for item in options))
    assert message in reply["error"]
    assert not job.file.exists() and not list(job.folder.glob("data/role-sessions/*"))


def test_an_organization_that_checks_another_folder_is_refused(job, monkeypatch):
    seen = []

    def resolve(root, name):
        seen.append(name)
        return SimpleNamespace(target_repo_root=job.folder / "other", manifest=None)

    monkeypatch.setattr(task_file, "resolve_org", resolve)
    assert "checks edits only in" in job.run("Review the total function", "--org=studio")["error"]
    monkeypatch.setenv("RR_ORG", "studio")
    assert "checks edits only in" in job.run("Review the total function")["error"]
    assert seen == ["studio", "studio"] and not job.file.exists()


def test_a_job_whose_edits_would_be_checked_elsewhere_gets_no_file(job, monkeypatch):
    admit = session_hook.admit_session
    monkeypatch.setattr(session_hook, "admit_session",
                        lambda *args, **options: admit(*args, **options | {"repo": KNOWLEDGE.parent}))
    assert "No file was written" in job.run("Review the total function")["error"]
    assert not job.file.exists()


def test_existing_files_and_sessions_are_kept(job):
    job.run("Review the total function")
    before = job.file.read_bytes()
    assert "already exists" in job.run("Implement a total function", session="grok-2")["error"]
    assert job.file.read_bytes() == before
    job.file.unlink()
    assert "in use" in job.run("Implement a total function")["error"]
    assert not job.file.exists()


def test_task_from_standard_input_and_short_label(job, monkeypatch):
    task = "Review the café menu\n\nCheck “prices”."
    monkeypatch.setattr("sys.stdin", SimpleNamespace(buffer=io.BytesIO(b"\xef\xbb\xbf" + task.encode())))
    job.run("-")
    assert task in job.file.read_text(encoding="utf-8")
    state = json.loads((job.folder / "data" / "role-sessions" / "grok-1.json").read_text(encoding="utf-8"))
    assert state["task"] == "Review the café menu"


def test_sections_that_only_offer_commands_are_left_out(tmp_path):
    feedback = session_hook._role_feedback_instructions(
        {"role_feedback_scope": {"org_id": "default"}, "role_id": "role-reviewer", "session_id": "s", "org_id": "default"})
    assert "feedback --session" in feedback
    methods = "\n\n## Methods\nThese are your role's own recipes.\n- one\n\nRun a command."
    text = task_file.compose(
        {"role_id": "role-reviewer", "forbidden": ["edit-code"],
         "pack_text": f"Role: role-reviewer{feedback}{methods}\n\n## Not in Scope (Omitted)\n- none"},
        task="Review", project=tmp_path, commit="abc", base=None, result=tmp_path / "result.md")
    assert "feedback --session" not in text and "recipes" not in text
    assert "Role: role-reviewer\n\n## Not in Scope (Omitted)\n- none\n\nEnd of task file " in text
