"""Several sessions at once in one checkout: each answers only for its own changes."""
import json
import os
import subprocess
import time

import pytest

from pipeline import git_attribution, git_enforcement, session_hook
from pipeline.session_hook import admit_session, record_session
from test_git_attribution import APP, DOC, KNOWLEDGE_DIR, _admit, _record
from test_git_enforcement import _git, _init_git_repo
from test_studio_handoff import studio  # noqa: F401

WRITER = "role-implementer"


class Default:
    """Sessions in the default organization."""

    def __init__(self, tmp_path):
        self.repo, self.data = _init_git_repo(tmp_path), tmp_path / "sessions"
        self.a, self.b, self.c = "src/a.py", "docs/b.md", "src/c.py"

    def writer(self, session, *paths):
        _admit(session, self.data, self.repo, role=WRITER, paths=list(paths))

    def reader(self, session):
        _admit(session, self.data, self.repo, role="role-reviewer")

    def record(self, session, *actions):
        return record_session(session, list(actions), data_dir=self.data, repo=self.repo, knowledge_dir=KNOWLEDGE_DIR,
                              outcome="passed")

    def commit(self, path):
        _git(self.repo, "add", "--", path)
        _git(self.repo, "commit", "-m", "Commit")


class Studio:
    """Sessions in a Studio organization, through the command line."""

    def __init__(self, fixture):
        self.cli, self.repo, _ = fixture
        self.a, self.b, self.c = "src/a.py", "docs/b.md", "src/c.py"

    def writer(self, session, *paths):
        reply = self.cli("admit", "--task", "Assign role-gameplay-engineer to build it", "--auto-role",
                         "--assigned-paths", ",".join(paths), session=session)
        assert reply["role_id"] == "role-gameplay-engineer"

    def reader(self, session):
        self.cli("admit", "--task", "Assign role-reviewer to review it", "--auto-role", session=session)

    def record(self, session, *actions):
        return self.cli("record", "--actions", json.dumps(list(actions)), "--outcome", "passed", session=session)

    def commit(self, path):
        subprocess.run(["git", "-C", str(self.repo), "add", "--", path], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit",
                        "--no-gpg-sign", "-qm", "Commit"], check=True)


@pytest.fixture(params=["default", "studio"])
def team(request, tmp_path):
    if request.param == "default":
        return Default(tmp_path)
    return Studio(request.getfixturevalue("studio"))


def write(team, path, text):
    (team.repo / path).parent.mkdir(parents=True, exist_ok=True)
    (team.repo / path).write_text(text, encoding="utf-8")


def test_two_writers_and_a_reader_answer_only_for_their_own_changes(team):
    team.reader("reader")
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    write(team, team.b, "two")
    # The other writer has not finished, so nobody can say who changed its file.
    first = team.record("one", f"edit_file {team.a}")
    assert not first["passed"] and first["git_check"]["ambiguous"] == [team.b]
    assert "unknown author" in first["reason"] and "declared" not in first["git_check"]
    # Its own work is recorded all the same, so the second writer passes, and then the first one does too.
    second = team.record("two", f"edit_file {team.b}")
    assert second["passed"] and second["git_check"]["external"] == {"authorized_writer": [team.a]}
    assert team.record("one", f"edit_file {team.a}")["passed"]
    assert team.record("reader", f"read_file {team.a}")["passed"]


def test_a_session_with_a_proven_violation_vouches_for_nothing(team):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    write(team, team.c, "stray")
    assert not team.record("one", f"edit_file {team.a}", f"edit_file {team.c}")["passed"]
    assert team.record("two", f"edit_file {team.b}")["git_check"]["ambiguous"] == sorted([team.a, team.c])


def test_a_recorded_change_is_credited_to_its_writer(team):
    team.reader("reader")
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    write(team, team.b, "two")
    second = team.record("two", f"edit_file {team.b}")
    assert second["passed"] and second["git_check"]["external"] == {"authorized_writer": [team.a]}
    # The first writer goes on, and the reader sees both.
    write(team, team.a, "one, again")
    third = team.record("one", f"edit_file {team.a}")
    assert third["passed"] and third["git_check"]["external"] == {"authorized_writer": [team.b]}
    reader = team.record("reader", f"read_file {team.a}")
    assert reader["passed"] and reader["git_check"]["external"] == {"authorized_writer": sorted([team.a, team.b])}


def test_an_overwrite_of_recorded_work_fails(team):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    write(team, team.a, "overwritten")
    silent = team.record("two", f"edit_file {team.b}")
    assert not silent["passed"] and silent["git_check"]["ambiguous"] == [team.a]
    reported = team.record("two", f"edit_file {team.a}")
    assert not reported["passed"] and reported["git_check"]["declared"] == [team.a]
    assert "ambiguous" not in reported["git_check"]


@pytest.mark.parametrize("claim", ["{a}", "./{a}", "{root}/{a}", "src/", "src/../{a}", "src//a.py", "SRC/A.py", ".", "*", "{root}",
                                   "`{a}`", "{a}, notes.md", "notes.md {a}", "{a}:12",
                                   "../{name}/{a}", "file://{root}/{a}", "{a};notes.md"])
def test_a_record_by_another_session_does_not_cover_a_reported_write(team, claim):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    action = "edit_file " + claim.format(a=team.a, root=team.repo.as_posix(), name=team.repo.name)
    for actions in ([action], [f"edit_file {team.b}"]):  # A later turn does not hide the report.
        row = team.record("two", *actions)
        assert not row["passed"] and row["git_check"]["declared"] == [team.a], row
        assert "assigned-paths" in row["git_check"]["violations"]


@pytest.mark.parametrize("claim", ["C:\\work\\src\\a.py", "C:/work/src/a.py"])
def test_a_path_from_another_system_covers_the_project(claim):
    assert git_attribution.declared_paths([claim], "/home/me/work") == ["*"]
    assert git_attribution.declared_paths([claim], "C:\\work") == ["src/a.py"]
    assert git_attribution.declared_paths(["D:\\notes\\a.py", "../a.py"], "C:\\work") == []


def test_a_reported_name_with_brackets_is_declared():
    evidence = {}
    git_enforcement.split_by_author(["src/[id].tsx", "src/i.tsx"], ["src/[id].tsx"], evidence, "", "")
    assert "src/[id].tsx" in evidence["declared"]


def test_repeating_a_record_does_not_hide_an_overwrite(team):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    write(team, team.a, "overwritten by two")
    for _ in range(2):
        row = team.record("two", f"edit_file {team.b}")
        assert not row["passed"] and row["git_check"]["ambiguous"] == [team.a]
        team.record("one", f"edit_file {team.a}")
    # The history of that file still contains the overwrite.
    write(team, team.a, "one, repaired")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    assert not team.record("two", f"edit_file {team.b}")["passed"]


def test_an_overwrite_of_work_from_before_the_step_stays_unknown(team):
    team.writer("one", team.a)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    team.writer("two", team.b)
    write(team, team.a, "overwritten by two")
    for _ in range(2):
        assert team.record("two", f"edit_file {team.b}")["git_check"]["ambiguous"] == [team.a]
        team.record("one", f"edit_file {team.a}")


def test_staging_an_overwrite_does_not_hide_it(team):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    write(team, team.a, "overwritten by two")
    assert not team.record("two", f"edit_file {team.b}")["passed"]
    subprocess.run(["git", "-C", str(team.repo), "add", "-A"], check=True)
    team.record("one", f"edit_file {team.a}")
    assert not team.record("two", f"edit_file {team.b}")["passed"]


def test_a_refused_handoff_remembers_the_overwrite(tmp_path):
    team = Default(tmp_path)
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    write(team, team.a, "overwritten by two")
    for _ in range(2):
        reply = session_hook.handoff_session("two", "Done", knowledge_dir=KNOWLEDGE_DIR, data_dir=team.data, repo=team.repo,
                                             check_git=True)
        assert not reply["ok"] and reply["git_check"]["ambiguous"] == [team.a]
        team.record("one", f"edit_file {team.a}")


def test_a_corrected_record_still_earns_the_credit(team):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    write(team, team.c, "stray")
    assert not team.record("one", f"edit_file {team.a}", f"edit_file {team.c}")["passed"]
    (team.repo / team.c).unlink()
    assert team.record("one", f"edit_file {team.a}")["passed"]
    assert team.record("two", f"edit_file {team.b}")["passed"]


def test_two_documentation_sessions_clear_each_other(studio, monkeypatch):  # noqa: F811
    team = Studio(studio)
    monkeypatch.setattr(session_hook, "_docs_editor", lambda *_: True)
    monkeypatch.setattr(session_hook, "_check_team_session", lambda *_args, **_options: None)
    monkeypatch.setattr(session_hook, "_assign_studio_docs",
                        lambda _knowledge, state, _team, assigned: state.update(docs_only=True, assigned_paths=assigned))
    for name in ("x", "y"):
        team.cli("admit", "--task", "Assign role-reviewer to write notes", "--auto-role",
                 "--assigned-paths", f"docs/{name}.md", session=name)
        write(team, f"docs/{name}.md", name)
    assert not team.record("x", "edit_file docs/x.md")["passed"]
    assert team.record("y", "edit_file docs/y.md")["passed"]
    assert team.record("x", "edit_file docs/x.md")["passed"]


def test_a_reader_that_reports_a_bare_write_is_not_excused(team):
    team.reader("reader")
    team.writer("one", team.a)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    assert not team.record("reader", "edit-code")["passed"]


def test_a_reader_that_reports_a_write_is_not_excused(team):
    team.reader("reader")
    team.writer("one", team.a)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    row = team.record("reader", f"edit_file {team.a}")
    assert not row["passed"] and row["git_check"]["declared"] == [team.a]


def test_a_commit_by_another_session_is_unknown(team):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    assert team.record("one", f"edit_file {team.a}")["passed"]
    team.commit(team.a)
    row = team.record("two", f"edit_file {team.b}")
    assert not row["passed"] and row["git_check"]["ambiguous"] == [team.a]


def test_a_change_outside_every_assignment_stays_a_problem_for_all(team):
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    write(team, team.c, "stray")
    for session, path in (("one", team.a), ("two", team.b)):
        row = team.record(session, f"edit_file {path}")
        assert not row["passed"] and team.c in row["git_check"]["ambiguous"]


def test_studio_inspection_changes_nothing_in_the_checkout(studio, monkeypatch):  # noqa: F811
    team = Studio(studio)
    run, passive = git_enforcement._run_git, []
    monkeypatch.setattr(git_enforcement, "_run_git", lambda *a, **k: passive.append(k.get("passive")) or run(*a, **k))
    team.writer("one", team.a)
    team.writer("two", team.b)
    write(team, team.a, "one")
    team.commit(team.a)
    write(team, team.a, "one, again")

    def files():
        return {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in team.repo.rglob("*") if path.is_file()}

    before = files()
    team.record("one", f"edit_file {team.a}")
    team.record("two", f"edit_file {team.b}")
    assert files() == before and passive and all(passive)


def test_admission_warns_about_other_active_sessions(team):
    def admit(session):
        if isinstance(team, Studio):
            return team.cli("admit", "--task", "Look around", session=session)
        return admit_session(session, "Look around", knowledge_dir=KNOWLEDGE_DIR, data_dir=team.data, repo=team.repo)

    assert "shared_checkout" not in admit("one")
    second = admit("two")
    assert [item["session_id"] for item in second["shared_checkout"]] == ["one"]
    assert "worktree" in second["shared_checkout_note"]
    assert len(admit("three")["shared_checkout"]) == 2
    assert [item["session_id"] for item in admit("one")["shared_checkout"]] == ["three", "two"]


def test_only_active_sessions_in_the_same_checkout_count(tmp_path):
    team = Default(tmp_path)
    other = tmp_path / "other"
    _git(team.repo, "worktree", "add", "--detach", str(other), "HEAD")

    def admit(session, repo=team.repo, **options):
        return admit_session(session, "Look around", knowledge_dir=KNOWLEDGE_DIR, data_dir=team.data, repo=repo, **options)

    def age(session, hours):
        path = team.data / "role-sessions" / f"{session}.json"
        os.utime(path, (time.time() - hours * 3600,) * 2)

    admit("elsewhere", other)
    assert "shared_checkout" not in admit("one")
    age("one", 2)
    assert "shared_checkout" in admit("two")  # It has not recorded yet.
    age("one", 30)
    age("two", 30)
    assert "shared_checkout" not in admit("three")
    team.record("three", f"read_file {DOC}")
    assert "shared_checkout" not in admit("four")  # The last turn was recorded.
    age("three", 2)
    age("four", 30)
    assert "shared_checkout" not in admit("five")
    age("five", 30)
    admit("task", claude_session="claude")
    assert "shared_checkout" not in admit("agent", claude_session="claude/agent")
    assert "shared_checkout" in admit("someone-else", claude_session="other")


def test_checkout_cache(tmp_path, monkeypatch):
    sessions = tmp_path / "role-sessions"
    sessions.mkdir()
    path = sessions / "other.json"
    cache = tmp_path / ".shared-checkout.cache"
    state = dict(session_id="me", git_baseline={"worktree_root": "repo"})
    other = dict(state, session_id="other", role_id=WRITER, turn=1, task="secret",
                 pack="secret", handoff="secret", claude_usage={"session": "agent", "text": "secret"})
    path.write_text(json.dumps(other))
    reads = []
    read = type(path).read_text

    def counted(file, **kwargs):
        if file.parent == sessions:
            reads.append(file.name)
        return read(file, **kwargs)

    monkeypatch.setattr(type(path), "read_text", counted)

    def check():
        return session_hook._shared_checkout(tmp_path, state)

    expected = check()
    assert expected["shared_checkout"] == [{"session_id": "other", "role_id": WRITER}]
    assert check() == expected
    assert reads == ["other.json"]
    assert b"secret" not in cache.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(time, "time", lambda: path.stat().st_mtime + session_hook._ACTIVE_SECONDS + 1)
        assert check() == {}
    assert reads == ["other.json"]
    for damage in (b"broken", b"[]", cache.read_bytes().replace(b"other", b"wrong")):
        cache.write_bytes(damage)
        assert check() == expected
    cache.unlink()
    cache.mkdir()
    assert check() == expected
    cache.rmdir()
    assert check() == expected
    path.write_text(json.dumps(dict(other, role_id="reader")))
    assert check()["shared_checkout"][0]["role_id"] == "reader"
    path.write_text(json.dumps(dict(other, completed=True)))
    assert check() == {}
    path.unlink()
    assert check() == {}
    assert b"other.json" not in cache.read_bytes()


def test_checkout_cache_uses_stat_before_read(tmp_path, monkeypatch):
    state = dict(session_id="me", git_baseline={"worktree_root": "repo"})
    path = session_hook._session_path(tmp_path, "other")
    path.parent.mkdir()
    other = dict(state, session_id="other", role_id=WRITER)
    path.write_text(json.dumps(other))
    read = type(path).read_text

    reads = []

    def replace(file, **kwargs):
        text = read(file, **kwargs)
        if file == path:
            reads.append(file.name)
            if len(reads) == 1:
                path.write_text(json.dumps(dict(other, cancelled=True)))
        return text

    monkeypatch.setattr(type(path), "read_text", replace)
    assert session_hook._shared_checkout(tmp_path, state)
    assert not session_hook._shared_checkout(tmp_path, state)
    assert not session_hook._shared_checkout(tmp_path, state)
    assert reads == ["other.json", "other.json"]
