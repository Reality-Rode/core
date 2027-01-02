"""Specialist returns reach the ledger with both sessions and what was wrong."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from pipeline import review_cases, review_events, review_links, review_metrics, session_hook
from test_studio_handoff import ROOT, git_project
from test_team_admission import _assign, _document, harness  # noqa: F401

BUILD = "Art/Cast/Settler/"
GAP = {"severity": "high", "expected": "Lids touch the eyes", "observed": "A gap shows in the side view"}


@pytest.fixture
def art(harness, tmp_path, monkeypatch):  # noqa: F811
    """Artist and reviewer hold separate tickets from different workflows, with no run ID."""
    root, run = harness
    project = git_project(tmp_path / "game")
    org = root / "orgs" / "games"
    knowledge = org / "knowledge"
    shutil.copytree(ROOT / "templates" / "game-dev-studio" / "knowledge", knowledge)
    _document(knowledge, "role-character", "role", required_ids=["policy-assigned-paths"])
    roles = [*session_hook.STUDIO_STEPS, "role-character"]
    (org / "org.yaml").write_text(yaml.safe_dump({
        "id": "games", "name": "Games", "default_workflow": "game-delivery", "active_roles": roles,
        "template": {"id": "game-dev-studio", "version": "1.0.0", "git_sha": "a" * 40},
        "target_repo": {"path": str(project), "default_branch": "main"},
        "teams": [{"id": "art", "name": "Art", "role_ids": roles, "workflow_ids": ["game-delivery", "wf-local"]}],
    }), encoding="utf-8")
    _document(knowledge, "game-delivery", "workflow", steps=session_hook.STUDIO_STEPS,
              ticket_roles={"role-character": ["Art/Cast/"]})
    _document(knowledge, "wf-local", "workflow", steps=["role-producer", "role-reviewer"])
    _assign(root, "games", "art", project)
    monkeypatch.chdir(project)
    folder = project / BUILD
    folder.mkdir(parents=True)

    class Art:
        data = org / "data"
        master = folder / "settler.blend"

        def cli(self, command, session, *args, ok=True):
            return run(command, "--session", session, *args, ok=ok)

        def author(self, session, content):
            self.master.write_text(content, encoding="utf-8")
            self.cli("admit", session, "--task", "Assign role-character to build the settler", "--auto-role",
                     "--workflow", "game-delivery", "--assigned-paths", BUILD)
            return self.cli("record", session, "--actions", "Checked the model", "--outcome", "passed")

        def review(self, session, author, *args, ok=True):
            return self.cli("admit", session, "--task", "Assign role-reviewer to review the settler", "--auto-role",
                            "--workflow", "wf-local", "--reviews", author, *args, ok=ok)

        def verdict(self, session, payload, *, outcome="passed", ok=True):
            extra = () if payload is None else ("--review-decision-json", json.dumps(payload))
            return self.cli("record", session, "--actions", "read_file", "--outcome", outcome, *extra, ok=ok)

        def rows(self):
            return review_metrics.load_reviews(self.data, "games")

        def triage(self):
            return review_events.triage(self.data, "games")

        def turns(self):
            return (self.data / "role-runs.jsonl").read_text(encoding="utf-8").count("\n")

    return Art()


def test_return_names_the_artist_and_the_defect_then_continues_as_round_two(art):
    assert "--reviews artist-1" in art.author("artist-1", "v1")["review_note"]
    admitted = art.review("reader-1", "artist-1", "--work-item", "settler")
    work = admitted["review_assignment"]
    assert (work["author_session"], work["author_role"], work["round"], work["files"]) == (
        "artist-1", "role-character", 1, 1)
    assert "## Review assignment" in admitted["pack_text"] and "review_note" not in admitted
    row, = art.rows()
    assert (row["status"], row["author_session"], row["reviewer_session"]) == ("open", "artist-1", "reader-1")

    # Neither a pass nor a failure can end the review without a usable verdict.
    turns = art.turns()
    for outcome in ("passed", "failed"):
        assert "artist-1" in art.verdict("reader-1", None, outcome=outcome, ok=False)["error"]
    assert "what was wrong" in art.verdict("reader-1", {"decision": "return"}, ok=False)["error"]
    advice = {**GAP, "caused_return": False}
    art.verdict("reader-1", {"decision": "return", "findings": [advice]}, ok=False)
    assert art.turns() == turns and art.rows()[0]["status"] == "open"
    art.verdict("reader-1", None, outcome="unknown")

    sent = {"decision": "return", "findings": [GAP]}
    receipt = art.verdict("reader-1", sent, outcome="failed")["review_receipt"]
    assert receipt == {"status": "decided", "duplicate": False}
    turns = art.turns()
    assert art.verdict("reader-1", sent, outcome="failed")["review_receipt"]["duplicate"]
    assert art.turns() == turns
    row, = art.rows()
    assert (row["decision"], row["repair_destination"]) == ("return", "role-character")
    assert (row["findings"][0]["observed"], row["findings"][0]["severity"]) == (GAP["observed"], "high")
    assert art.triage()["requests"] == []
    assert "## Review assignment" not in art.cli("show", "reader-1")["pack_text"]

    # The correction comes from a new artist session and a new reviewer.
    art.author("artist-2", "v2")
    second = art.review("reader-2", "artist-2", "--work-item", "settler")["review_assignment"]
    assert second["round"] == 2
    art.verdict("reader-2", {"decision": "accept"})
    first, fixed = art.rows()
    assert fixed["parent_submission_id"] == first["submission_id"]
    assert (fixed["author_session"], fixed["decision"]) == ("artist-2", "accept")
    gate = review_metrics.summarize_reviews(art.rows())["all"]["review"]
    assert gate["first"] == {"count": 1, "n": 1, "value": 1}
    assert gate["all_rounds"]["n"] == 2

    # Later work on an accepted job starts again at round one.
    art.author("artist-3", "v3")
    assert art.review("reader-3", "artist-3", "--work-item", "settler")["review_assignment"]["round"] == 1


def test_changed_files_block_acceptance_but_never_hide_a_return(art):
    art.author("artist", "v1")
    art.review("reader", "artist")
    art.master.write_text("edited during review", encoding="utf-8")
    assert "changed during the review" in art.verdict("reader", {"decision": "accept"}, ok=False)["error"]
    art.verdict("reader", {"decision": "return", "findings": [GAP]})
    assert art.rows()[0]["decision"] == "return"


def test_retry_and_replacement_reviewer(art):
    art.author("artist", "v1")
    first = art.review("reader", "artist")["review_assignment"]
    assert art.review("reader", "artist")["review_assignment"] == first
    assert len(art.rows()) == 1
    art.author("other", "v1")
    assert "current review" in art.review("reader", "other", ok=False)["error"]
    # The first reviewer disappears. Its open request stays visible for triage.
    art.review("replacement", "artist")
    art.verdict("replacement", {"decision": "accept"})
    assert [r["status"] for r in art.rows()] == ["open", "decided"]


def test_unusable_links_are_refused_before_admission(art, tmp_path):
    art.cli("admit", "idle", "--task", "Assign role-character to build", "--auto-role",
            "--workflow", "game-delivery", "--assigned-paths", BUILD)
    for author, message in (("missing", "same organization"), ("reader", "own work"), ("idle", "Record the author")):
        assert message in art.review("reader", author, ok=False)["error"]
        assert not session_hook._session_path(art.data, "reader").exists()
    art.cli("admit", "reader", "--task", "Assign role-reviewer", "--auto-role", "--work-item", "x", ok=False)

    art.author("artist", "v1")
    not_reviewer = art.cli("admit", "peer", "--task", "Assign role-character to look", "--auto-role",
                           "--workflow", "game-delivery", "--reviews", "artist", ok=False)
    assert not_reviewer["admitted"] and "reviewer role" in not_reviewer["error"]
    art.review("reader", "artist", "--submission", "../outside", ok=False)
    outside = tmp_path / "private"
    outside.mkdir()
    (art.master.parent / "link").symlink_to(outside, target_is_directory=True)
    assert "link" in art.review("reader", "artist", ok=False)["error"]
    assert art.rows() == []
    (art.master.parent / "link").unlink()
    assert art.review("reader", "artist")["review_assignment"]["files"] == 1


@pytest.fixture
def trees(art):
    """Two worktrees inside the project, and an artist who can save in any checkout."""
    project = Path.cwd()
    exclude = project / ".git" / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text(".worktrees/\n", encoding="utf-8")
    names = ["character", "spare"]
    for name in names:
        subprocess.run(["git", "worktree", "add", "-q", "--detach", f".worktrees/{name}"], cwd=project, check=True)

    def save(tree, content, path=BUILD + "settler.blend"):
        target = project / tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def author(session, paths=BUILD):
        art.cli("admit", session, "--task", "Assign role-character to build the settler", "--auto-role",
                "--workflow", "game-delivery", "--assigned-paths", paths)
        return lambda: art.cli("record", session, "--actions", "Saved the draft", "--outcome", "unknown")

    return project, [f".worktrees/{name}" for name in names], save, author


def test_drafts_in_a_worktree_are_found_and_an_empty_review_is_refused(art, trees):
    project, (character, spare), save, author = trees
    author("artist")()
    assert "No submitted files" in art.review("reader", "artist", ok=False)["error"]
    assert art.rows() == []

    draft = save(character, "v1")
    typo = f"{character}/{BUILD},{character}/Art/Cast/Setler/"
    assert "Setler" in art.review("reader", "artist", "--submission", typo, ok=False)["error"]
    assert "names no files" in art.review("reader", "artist", "--submission", ",", ok=False)["error"]
    # The same reviewer can continue once the files are found.
    linked = art.review("reader", "artist", "--work-item", "settler")
    assert linked["review_assignment"]["files"] == 1
    assert str(project / character) in linked["pack_text"] and "confirm that they are" in linked["pack_text"]
    draft.write_text("edited during review", encoding="utf-8")
    assert "changed during the review" in art.verdict("reader", {"decision": "accept"}, ok=False)["error"]
    art.verdict("reader", {"decision": "return", "findings": [GAP]})

    author("artist-2")()
    second = art.review("reader-2", "artist-2", "--work-item", "settler")["review_assignment"]
    assert (second["round"], second["files"]) == (2, 1)
    art.verdict("reader-2", {"decision": "accept"})

    # A link in an unrelated worktree does not block the review, but a second copy needs a choice.
    (project / spare / BUILD).mkdir(parents=True)
    (project / spare / BUILD / "link").symlink_to(project, target_is_directory=True)
    assert art.review("reader-3", "artist-2")["review_assignment"]["files"] == 1
    save(spare, "other")
    assert "Several worktrees" in art.review("reader-4", "artist-2", ok=False)["error"]
    named = art.review("reader-4", "artist-2", "--submission", f"{character}/{BUILD}")
    assert named["review_assignment"]["files"] == 1


def test_other_peoples_changes_never_stand_in_for_the_draft(art, trees, monkeypatch):
    project, (character, _), save, author = trees
    record = author("artist")
    save(".", "a peer's work", "Art/Other/peer.blend")
    record()
    assert session_hook._load_state(art.data, "artist")["last_git_check"]["changed"] == ["Art/Other/peer.blend"]
    assert "No submitted files" in art.review("reader", "artist", ok=False)["error"]
    save(character, "v1")
    linked = art.review("reader", "artist")
    assert linked["review_assignment"]["files"] == 1 and str(project / character) in linked["pack_text"]
    # An older copy in the project folder is used, but the reviewer hears about the other one.
    save(".", "older")
    linked = art.review("reader-2", "artist")
    assert linked["review_assignment"]["files"] == 1 and "also have files" in linked["pack_text"]
    workflow = {"studio_mode": "workflow", "assigned_paths": [BUILD],
                "last_git_check": {"changed": ["Art/Other/peer.blend"]}}
    _, paths, caution = review_links._locate(project, workflow)
    assert paths == [BUILD] and "also have files" in caution
    monkeypatch.setattr(review_links, "_worktrees", lambda root: None)
    assert "could not list" in review_links._locate(project, workflow)[2]


def test_work_split_between_folders_needs_a_choice(art, trees):
    _, (character, _), save, author = trees
    author("artist", f"{BUILD},Art/Cast/Shared/")()
    draft = save(character, "v1")
    linked = art.review("reader-1", "artist")
    assert linked["review_assignment"]["files"] == 1
    assert "Nothing was found at Art/Cast/Shared/" in linked["pack_text"]
    draft.unlink()
    save(".", "shared", "Art/Cast/Shared/cloth.blend")
    linked = art.review("reader", "artist")
    assert linked["review_assignment"]["files"] == 1 and f"Nothing was found at {BUILD}" in linked["pack_text"]
    save(character, "v1")
    assert "lacks some" in art.review("reader-2", "artist", ok=False)["error"]


@pytest.fixture
def tracked(tmp_path):
    """A project with committed art, and the baseline an author would have recorded there."""
    project = git_project(tmp_path / "game")
    (project / "Art").mkdir()
    for name in ("old", "second"):
        (project / "Art" / f"{name}.blend").write_text(name, encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "add", "Art"], cwd=project, check=True)
    subprocess.run([*git, "commit", "-qm", "art"], cwd=project, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, check=True, capture_output=True, text=True)
    return project, head.stdout.strip()


def test_only_recorded_deletions_are_reviewed_without_files(tracked, monkeypatch):
    project, head = tracked
    names = ["Art/old.blend", "Art/second.blend"]
    author = {"studio_mode": "ticket", "assigned_paths": ["Art/"], "git_baseline": {"head_sha": head}}
    shutil.rmtree(project / "Art")
    # Git reported no change, so the folder is only not checked out here.
    with pytest.raises(ValueError, match="No submitted files"):
        review_links._locate(project, author)
    author["last_git_check"] = {"changed": names}
    assert review_links._locate(project, author) == (project, ["Art/", *names], "")
    review_links._check_named(project, ["Art/", "Art", "Art\\old.blend"], author)
    with pytest.raises(ValueError, match="No files"):
        review_links._check_named(project, ["Art/never.blend"], author)

    # A draft that Git never tracked is gone, not deleted.
    gone = {**author, "assigned_paths": ["New/"], "last_git_check": {"changed": ["New/a.blend"]}}
    with pytest.raises(ValueError, match="No submitted files"):
        review_links._locate(project, gone)
    with pytest.raises(ValueError, match="don't name a folder"):
        review_links._locate(project, {"assigned_paths": ["src/*.py"]})
    assert review_links._locate(project, {"studio_mode": "ticket"}) == (project, [], "")

    # One Git call covers any number of deleted files.
    calls, run = [], review_links.git_enforcement._run_git
    monkeypatch.setattr(review_links.git_enforcement, "_run_git", lambda *a, **k: calls.append(a) or run(*a, **k))
    plain = {"last_git_check": {"changed": names}, "git_baseline": {"head_sha": head, "worktree_root": str(project)}}
    assert review_links._locate(project, plain) == (project, names, "")
    assert len(calls) == 1

    # The deleted folder may have moved to a worktree, so the reviewer chooses.
    subprocess.run(["git", "worktree", "add", "-q", "--detach", str(project.parent / "tree")], cwd=project, check=True)
    with pytest.raises(ValueError, match="lacks some"):
        review_links._locate(project, author)


def test_other_organizations_use_the_authors_recorded_checkout(tmp_path, monkeypatch):
    project, tree, other = git_project(tmp_path / "game"), tmp_path / "tree", tmp_path / "other"
    for path in (tree, other):
        subprocess.run(["git", "worktree", "add", "-q", "--detach", str(path)], cwd=project, check=True)
        (path / "x.py").write_text(path.name, encoding="utf-8")
    author = {"git_baseline": {"worktree_root": str(tree)}, "last_git_check": {"changed": ["x.py"]}}
    assert review_links._checkout(project, author) == tree
    assert review_links._locate(tree, author) == (tree, ["x.py"], "")
    # Without that record the harness must not pick one of the two.
    unknown = {"last_git_check": {"changed": ["x.py"]}}
    assert review_links._checkout(project, unknown) == project
    with pytest.raises(ValueError, match="Several worktrees"):
        review_links._locate(project, unknown)
    # An old copy in the reviewer's checkout must not replace work that can't be found.
    clone = {"git_baseline": {"worktree_root": str(tmp_path / "clone")}}
    with pytest.raises(ValueError, match="--repo"):
        review_links._checkout(project, clone)
    monkeypatch.setattr(review_links.git_enforcement, "_run_git", lambda *a, **k: None)
    with pytest.raises(ValueError, match="--repo"):
        review_links._checkout(project, author)
    with pytest.raises(ValueError, match="could not list"):
        review_links._locate(project, unknown)


def test_unlinked_review_is_visible_and_still_recorded(art):
    admitted = art.cli("admit", "loose", "--task", "Assign role-reviewer to review", "--auto-role",
                       "--workflow", "wf-local")
    assert "--reviews" in admitted["review_note"]
    art.verdict("loose", None, outcome="failed")
    item, = art.triage()["unlinked_reviews"]
    assert (item["session_id"], item["outcome"]) == ("loose", "failed")


def test_same_defect_keeps_one_identity_and_reaches_the_case_queue(art):
    art.author("artist", "v1")
    art.review("reader", "artist")
    strap = {**GAP, "observed": "The strap floats"}
    art.verdict("reader", {"decision": "return", "findings": [GAP, strap]})
    ids = [f["finding_id"] for f in art.rows()[0]["findings"]]
    assert len(set(ids)) == 2
    art.author("artist-2", "v2")
    art.review("reader-2", "artist-2", "--work-item", "artist")
    art.verdict("reader-2", {"decision": "return", "findings": [GAP]})
    assert art.rows()[1]["findings"][0]["finding_id"] == ids[0]
    review_cases.harvest(art.data, "games")
    assert len(review_cases.list_candidates(art.data, "games")) == 2


@pytest.mark.parametrize("role,gate", [
    ("role-reviewer", "review"), ("role-release-reviewer", "review"), ("role-qa-engineer", "test"),
    ("role-playtester", "test"), ("role-security-reviewer", "security-review"),
    ("role-app-security-reviewer", "security-review"), ("role-3d-artist", None), (None, None),
])
def test_gate_for_role(role, gate):
    assert review_events.gate_for_role(role) == gate


def test_submission_defaults_and_deleted_files(tmp_path):
    claims = ["./src/**", "docs/*.md", ".", "Art\\Cast\\"]
    author = {"assigned_paths": claims, "last_git_check": {"changed": ["src/a.py"]}}
    assert review_links._submitted_paths(author) == ["src/a.py"]
    assert review_links._submitted_paths({**author, "studio_mode": "ticket"}) == ["Art/Cast/", "src/", "src/a.py"]
    assert review_links._submitted_paths({"assigned_paths": claims}) == ["Art/Cast/", "src/"]

    work = {"author_session": "a", "author_turn": 1, "paths": ["a.txt"], "root": str(tmp_path)}
    deleted, count = review_links.fingerprint(work)
    assert count == 0
    (tmp_path / "a.txt").write_text("restored", encoding="utf-8")
    assert review_links.fingerprint(work)[0] != deleted


def test_ticket_specialist_in_assigned_worktree(art, trees):
    project, (first, other), _, _ = trees
    repo = project / first
    art.cli("admit", "lead", "--task", "Act as role-producer. Review the design", "--auto-role",
            "--claude-session", "chat", "--repo", str(repo))
    args = ("handoff", "lead", "--text", "Build model", "--to-role", "role-character", "--assigned-paths")
    path = art.data / "role-sessions/lead.json"
    before = path.read_bytes()
    art.cli(*args, "Art/World/", ok=False)
    assert path.read_bytes() == before
    offer = art.cli(*args, BUILD)
    assert "--repo" in offer["admit"] and repo.as_posix() in offer["admit"]
    args = ("admit", offer["child_session"], "--task", "handoff", "--claim-from", "lead",
            "--claude-session", "chat/model", "--repo")
    for wrong in (project, project / other):
        assert "checkout" in art.cli(*args, str(wrong), ok=False)["error"]
    result = art.cli(*args, str(repo))
    assert result["role_id"] == "role-character" and result["assigned_paths"] == [BUILD]
    assert Path(result["studio_worktree"]) == repo


@pytest.mark.parametrize("role", ["role-reviewer", "role-qa-tester"])
def test_ticket_review_retry_and_chain(art, role):
    art.cli("admit", "engineer", "--task", "Act as role-gameplay-engineer. Review the design",
            "--auto-role", "--claude-session", "chat", "--assigned-paths", BUILD)
    args = ("handoff", "engineer", "--to-role", role, "--text", "Verify")
    error = art.cli(*args, ok=False)["error"]
    assert "record --org games --session engineer --actions" in error
    assert "delegated" not in session_hook._load_state(art.data, "engineer")
    art.cli("record", "engineer", "--actions", "Checked the candidate", "--outcome", "passed")
    tester = role == "role-qa-tester"
    offer = art.cli(*args, *(("--assigned-paths", BUILD) if tester else ()))
    assert offer["brief"]["assigned_paths"] == ([BUILD] if tester else [])
    child = offer["child_session"]
    claim = ("admit", child, "--task", "handoff", "--claim-from", "engineer",
             "--claude-session", "chat/check", "--reviews", "engineer")
    assert art.cli(*claim, ok=False)["admitted"]
    art.master.write_text("draft")
    result = art.cli(*claim)
    work = result["review_assignment"]
    assert result["role_id"] == role and work["author_session"] == "engineer" and work["files"] == 1
    assert session_hook._load_state(art.data, child)["task"] == "Review the design"
    if tester:
        art.verdict(child, {"decision": "accept"})
        next_offer = art.cli("handoff", child, "--to-role", "role-reviewer", "--text", "Check evidence")
        last = next_offer["child_session"]
        linked = art.cli("admit", last, "--task", "handoff", "--claim-from", child,
                         "--claude-session", "chat/review", "--reviews", child)
        assert linked["review_assignment"]["author_session"] == child
        assert linked["role_id"] == "role-reviewer" and linked["workflow_run_id"] == "engineer"
        assert session_hook._load_state(art.data, last)["task"] == "Review the design"
