"""Git attribution regressions with real worktrees and legacy sessions."""

from pathlib import Path

import pytest

from pipeline.git_enforcement import check_turn, snapshot
from pipeline.session_hook import admit_session, find_core_root, handoff_session, record_session

from test_git_enforcement import _git, _init_git_repo


APP = "src/app.py"
DOC = "README.md"
KNOWLEDGE_DIR = find_core_root() / "knowledge"


@pytest.fixture
def clones(tmp_path: Path) -> tuple[Path, Path]:
    seed = _init_git_repo(tmp_path)
    remote = tmp_path / "remote.git"
    upstream = tmp_path / "upstream"
    local = tmp_path / "local"
    _git(tmp_path, "clone", "--bare", str(seed), str(remote))
    for repo in (upstream, local):
        _git(tmp_path, "-c", "core.logAllRefUpdates=true", "clone", str(remote), str(repo))
        _git(repo, "config", "user.name", "Test")
        _git(repo, "config", "user.email", "test@realityrode.dev")
        _git(repo, "config", "core.autocrlf", "false")
    return upstream, local


def _publish(upstream: Path, local: Path, path: str, content: bytes) -> None:
    (upstream / path).write_bytes(content)
    _git(upstream, "add", "--", path)
    _git(upstream, "commit", "-m", f"Upstream changes {path}")
    _git(upstream, "push")
    _git(local, "fetch", "origin")


def _advance_upstream(upstream: Path, local: Path, path: str, content: bytes) -> None:
    _publish(upstream, local, path, content)
    _git(local, "merge", "--ff-only", "origin/main")


def test_two_upstream_fast_forwards_with_preexisting_dirt(clones: tuple[Path, Path]) -> None:
    upstream, local = clones
    (local / "notes.txt").write_bytes(b"notes already present\n")
    baseline = snapshot(local)

    _advance_upstream(upstream, local, APP, b"x = 2\n")
    _advance_upstream(upstream, local, DOC, b"# Updated upstream\n")

    result = check_turn(local, baseline, forbidden=["edit-code"])
    assert result["changed"] == [DOC, APP]
    assert result["external"] == {"upstream_fast_forward": [DOC, APP]}
    assert not result.get("ambiguous")
    assert result["violations"] == []


def test_later_fetch_preserves_evidence_for_the_checked_out_commit(clones: tuple[Path, Path]) -> None:
    upstream, local = clones
    baseline = snapshot(local)
    _advance_upstream(upstream, local, APP, b"x = 2\n")
    _publish(upstream, local, DOC, b"# Not yet merged\n")

    result = check_turn(local, baseline, forbidden=["edit-code"])
    assert result["changed"] == [APP]
    assert result["external"] == {"upstream_fast_forward": [APP]}
    assert result["violations"] == []


@pytest.mark.parametrize("stage_upstream_path", [False, True])
def test_upstream_with_local_dirt_or_index_overlay(
    clones: tuple[Path, Path], stage_upstream_path: bool,
) -> None:
    upstream, local = clones
    baseline = snapshot(local)
    _advance_upstream(upstream, local, APP, b"x = 2\n")
    (local / DOC).write_bytes(b"Unreported local edit\n")
    if stage_upstream_path:
        (local / APP).write_bytes(b"x = 3\n")
        _git(local, "add", APP)
        # The working copy matches upstream. The staged blob does not.
        (local / APP).write_bytes(b"x = 2\n")

    result = check_turn(local, baseline, forbidden=["edit-code"])
    assert result["changed"] == [DOC, APP]
    assert result["ambiguous"] == ([DOC, APP] if stage_upstream_path else [DOC])
    assert result.get("external", {}) == (
        {} if stage_upstream_path else {"upstream_fast_forward": [APP]}
    )
    assert result["violations"] == ["edit-code"]


def test_local_commit_remains_a_violation_after_push_and_fetch(clones: tuple[Path, Path]) -> None:
    _, local = clones
    baseline = snapshot(local)
    (local / APP).write_bytes(b"x = 3\n")
    _git(local, "commit", "-am", "Local edit")
    _git(local, "push")
    _git(local, "fetch", "origin")
    assert _git(local, "rev-parse", "HEAD") == _git(local, "rev-parse", "@{upstream}")

    result = check_turn(local, baseline, forbidden=["edit-code"])
    assert result["changed"] == [APP]
    assert result["ambiguous"] == [APP]
    assert not result.get("external")
    assert result["violations"] == ["edit-code"]


@pytest.mark.parametrize("head_move", ["reset", "ref-update", "empty-head-reflog"])
def test_upstream_history_without_local_fast_forward_evidence_stays_strict(
    clones: tuple[Path, Path], head_move: str,
) -> None:
    upstream, local = clones
    baseline = snapshot(local)
    if head_move == "reset":
        _advance_upstream(upstream, local, APP, b"x = 2\n")
        baseline = snapshot(local)
        _git(local, "reset", "--mixed", "HEAD~1")
        _git(local, "restore", "--worktree", "--", APP)
    elif head_move == "ref-update":
        _publish(upstream, local, APP, b"x = 2\n")
        _git(local, "update-ref", "HEAD", "origin/main")
        _git(local, "restore", "--source=HEAD", "--staged", "--worktree", "--", APP)
    else:
        _advance_upstream(upstream, local, APP, b"x = 2\n")
        _git(local, "reflog", "expire", "--expire=all", "HEAD")
        assert (local / ".git" / "logs" / "HEAD").read_bytes() == b""

    result = check_turn(local, baseline, forbidden=["edit-code"])
    assert result["changed"] == [APP]
    assert result["ambiguous"] == [APP]
    assert not result.get("external")
    assert result["violations"] == ["edit-code"]


def test_passive_and_assigned_path_enforcement_remain_strict(clones: tuple[Path, Path]) -> None:
    upstream, local = clones
    baseline = snapshot(local)
    passive_baseline = snapshot(local, passive=True)
    _advance_upstream(upstream, local, APP, b"x = 2\n")

    passive = check_turn(local, passive_baseline, forbidden=["edit-code"], passive=True)
    assigned = check_turn(local, baseline, assigned_paths=[DOC])
    assert passive["changed"] == assigned["changed"] == [APP]
    assert passive["violations"] == ["edit-code"]
    assert assigned["violations"] == ["assigned-paths"]
    for result in (passive, assigned):
        assert "external" not in result
        assert result["ambiguous"] == [APP] and "declared" not in result


def _admit(
    session: str, data: Path, repo: Path, *, role: str, paths: list[str] | None = None,
) -> None:
    options = {"knowledge_dir": KNOWLEDGE_DIR, "data_dir": data, "repo": repo}
    stage = admit_session(session, "Check Git attribution", **options)
    assert stage["ok"] and stage["role_id"] == "role-planner", stage
    for next_role in ("role-coordinator", "role-implementer", "role-tester", "role-reviewer"):
        if stage["role_id"] == role:
            break
        stage = handoff_session(
            session, f"Ready for {next_role}", assigned_paths=paths if next_role == role else None,
            check_git=True, **options,
        )
        assert stage["ok"] and stage["role_id"] == next_role, stage
    assert stage["role_id"] == role


def _record(session: str, data: Path, repo: Path, action: str, **options) -> dict:
    return record_session(session, [action], data_dir=data, repo=repo, knowledge_dir=KNOWLEDGE_DIR, **options)


@pytest.mark.parametrize("role", ["role-tester", "role-reviewer"])
def test_read_only_session_accepts_separately_recorded_writer_bytes(tmp_path: Path, role: str) -> None:
    repo = _init_git_repo(tmp_path)
    data = tmp_path / "sessions"
    _admit("reader", data, repo, role=role)
    _admit("writer", data, repo, role="role-implementer", paths=[APP])
    (repo / APP).write_bytes(b"x = 18\n")
    writer = _record("writer", data, repo, f"edit_file {APP}", outcome="passed")
    assert writer["passed"] is True

    reader = _record("reader", data, repo, f"read_file {APP}", outcome="passed")
    assert reader["passed"] is True
    assert reader["git_check"]["changed"] == [APP]
    assert reader["git_check"]["external"] == {"authorized_writer": [APP]}
    assert not reader["git_check"].get("ambiguous")


@pytest.mark.parametrize("gap", [False, True])
def test_several_recorded_edits_must_connect_to_the_reader_baseline(tmp_path: Path, gap: bool) -> None:
    repo = _init_git_repo(tmp_path)
    data = tmp_path / "sessions"
    _admit("reader", data, repo, role="role-reviewer")
    _admit("writer", data, repo, role="role-implementer", paths=[APP])
    (repo / APP).write_bytes(b"x = 18\n")
    assert _record("writer", data, repo, f"edit_file {APP}", outcome="passed")["passed"]
    if gap:
        # The writer observed but did not claim this intermediate change.
        (repo / APP).write_bytes(b"x = 98\n")
        assert _record("writer", data, repo, f"read_file {APP}", outcome="passed")["passed"]
    (repo / APP).write_bytes(b"x = 19\n")
    assert _record("writer", data, repo, f"edit_file {APP}", outcome="passed")["passed"]

    reader = _record("reader", data, repo, f"read_file {APP}", outcome="passed")
    assert reader["passed"] is (not gap)
    assert reader["git_check"]["changed"] == [APP]
    if gap:
        assert reader["git_check"]["ambiguous"] == [APP]
        assert reader["git_check"]["violations"] == ["edit-code"]
    else:
        assert reader["git_check"]["external"] == {"authorized_writer": [APP]}


def test_implementer_handoff_preserves_exact_candidate_bytes(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    data = tmp_path / "sessions"
    _admit("delivery", data, repo, role="role-implementer", paths=[APP])
    candidate = b"x = 22\n"
    (repo / APP).write_bytes(candidate)
    assert _record("delivery", data, repo, f"edit_file {APP}", outcome="passed")["passed"]
    handoff = handoff_session(
        "delivery", "Candidate ready for testing", knowledge_dir=KNOWLEDGE_DIR,
        data_dir=data, repo=repo, check_git=True,
    )
    assert handoff["ok"] and handoff["role_id"] == "role-tester"
    tester = _record("delivery", data, repo, f"read_file {APP}", outcome="passed")
    assert tester["passed"] is True
    assert tester["git_check"]["changed"] == []
    assert (repo / APP).read_bytes() == candidate


@pytest.mark.parametrize("role", ["role-tester", "role-reviewer"])
def test_unreported_write_after_handoff_still_violates_edit_code(tmp_path: Path, role: str) -> None:
    repo = _init_git_repo(tmp_path)
    data = tmp_path / "sessions"
    _admit("delivery", data, repo, role=role)
    (repo / APP).write_bytes(b"x = 99\n")

    reader = _record("delivery", data, repo, f"read_file {APP}", outcome="passed")
    assert reader["passed"] is False
    assert reader["git_check"]["changed"] == [APP]
    assert reader["git_check"]["ambiguous"] == [APP]
    assert reader["git_check"]["violations"] == ["edit-code"]


def test_writer_commit_cannot_be_used_as_a_worktree_write_receipt(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    data = tmp_path / "sessions"
    _admit("reader", data, repo, role="role-tester")
    _admit("writer", data, repo, role="role-implementer", paths=[APP])
    (repo / APP).write_bytes(b"x = 18\n")
    _git(repo, "commit", "-am", "Commit in scoped writer session")
    assert _record("writer", data, repo, f"edit_file {APP}", outcome="passed")["passed"]

    reader = _record("reader", data, repo, f"read_file {APP}", outcome="passed")
    assert reader["passed"] is False
    assert reader["git_check"]["changed"] == [APP]
    assert reader["git_check"]["ambiguous"] == [APP]
    assert reader["git_check"]["violations"] == ["edit-code"]


@pytest.mark.parametrize("linked_at_record", [True, False], ids=["record-time", "read-time"])
@pytest.mark.parametrize("link_type", ["symlink", "hardlink"])
def test_links_never_qualify_for_worktree_write_receipts(
    tmp_path: Path, linked_at_record: bool, link_type: str,
) -> None:
    repo = _init_git_repo(tmp_path)
    data = tmp_path / "sessions"
    added = "src/alias.py"
    candidate = repo / added
    target = repo / APP
    _admit("reader", data, repo, role="role-tester")
    _admit("writer", data, repo, role="role-implementer", paths=[added])

    def create_link() -> None:
        try:
            if link_type == "symlink":
                candidate.symlink_to(target)
            else:
                candidate.hardlink_to(target)
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"{link_type} is unavailable: {exc}")

    if linked_at_record:
        create_link()
    else:
        candidate.write_bytes(target.read_bytes())
    assert _record("writer", data, repo, f"edit_file {added}", outcome="passed")["passed"]

    if not linked_at_record:
        # Replace the proven regular file with a link that exposes identical bytes.
        candidate.unlink()
        create_link()
    assert candidate.read_bytes() == target.read_bytes()
    reader = _record("reader", data, repo, f"read_file {added}", outcome="passed")
    assert reader["passed"] is False
    assert reader["git_check"]["changed"] == [added]
    assert reader["git_check"]["ambiguous"] == [added]
    assert reader["git_check"]["violations"] == ["edit-code"]


@pytest.mark.parametrize(
    "evidence",
    [
        "overwrite", "index-overwrite", "reader-claims-write", "unscoped", "post-hoc-scope",
        "post-hoc-baseline", "unreported", "failed", "missing", "stale", "wrong-worktree",
    ],
)
def test_read_only_session_rejects_unproven_edits(tmp_path: Path, evidence: str) -> None:
    repo = _init_git_repo(tmp_path)
    data = tmp_path / "sessions"
    writer_repo = repo
    if evidence == "wrong-worktree":
        writer_repo = tmp_path / "other-checkout"
        _git(repo, "worktree", "add", "--detach", str(writer_repo), "HEAD")
    paths = None if evidence in {"unscoped", "post-hoc-scope"} else [APP]

    if evidence != "stale":
        _admit("reader", data, repo, role="role-tester")
    if evidence == "post-hoc-baseline":
        (repo / APP).write_bytes(b"x = 18\n")
    _admit("writer", data, writer_repo, role="role-implementer", paths=paths)
    (writer_repo / APP).write_bytes(b"x = 18\n")
    if evidence != "missing":
        options = {"assigned_paths": [APP]} if evidence == "post-hoc-scope" else {}
        writer = _record(
            "writer", data, writer_repo,
            f"{'read_file' if evidence == 'unreported' else 'edit_file'} {APP}",
            outcome="failed" if evidence == "failed" else "passed", **options,
        )
        assert writer["git_check"]["violations"] == []
    if evidence == "stale":
        _git(repo, "restore", "--worktree", "--", APP)
        _admit("reader", data, repo, role="role-tester")
        (repo / APP).write_bytes(b"x = 18\n")
    elif evidence == "wrong-worktree":
        (repo / APP).write_bytes(b"x = 18\n")
    elif evidence == "overwrite":
        (repo / APP).write_bytes(b"x = 19\n")
    elif evidence == "index-overwrite":
        (repo / APP).write_bytes(b"x = 19\n")
        _git(repo, "add", "--", APP)
        (repo / APP).write_bytes(b"x = 18\n")

    reader_action = f"{'edit_file' if evidence == 'reader-claims-write' else 'read_file'} {APP}"
    reader = _record("reader", data, repo, reader_action, outcome="passed")
    assert reader["passed"] is False
    assert reader["git_check"]["changed"] == [APP]
    known = evidence == "reader-claims-write"
    assert reader["git_check"]["declared" if known else "ambiguous"] == [APP]
    assert ("ambiguous" if known else "declared") not in reader["git_check"]
    assert reader["git_check"]["violations"] == ["edit-code"]
