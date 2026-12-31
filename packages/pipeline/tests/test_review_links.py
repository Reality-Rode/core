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


def test_drafts_in_a_worktree_are_found_and_an_empty_review_is_refused(art):
    project = Path.cwd()
    exclude = project / ".git" / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text(".worktrees/\n", encoding="utf-8")
    trees = [f".worktrees/{name}" for name in ("character", "spare")]
    for tree in trees:
        subprocess.run(["git", "worktree", "add", "-q", "--detach", tree], cwd=project, check=True)

    def author(session, content):
        art.cli("admit", session, "--task", "Assign role-character to build the settler", "--auto-role",
                "--workflow", "game-delivery", "--assigned-paths", BUILD)
        if content:
            art.master.parent.mkdir(parents=True, exist_ok=True)
            art.master.write_text(content, encoding="utf-8")
        art.cli("record", session, "--actions", "Saved the draft", "--outcome", "unknown")

    art.master = project / trees[0] / BUILD / "settler.blend"
    author("artist", None)
    assert "No submitted files" in art.review("reader", "artist", ok=False)["error"]
    assert art.rows() == []

    author("artist", "v1")
    typo = f"{trees[0]}/{BUILD},{trees[0]}/Art/Cast/Setler/"
    assert "Setler" in art.review("reader", "artist", "--submission", typo, ok=False)["error"]
    # The same reviewer can continue once the files are found.
    linked = art.review("reader", "artist", "--work-item", "settler")
    assert linked["review_assignment"]["files"] == 1
    assert str(project / trees[0]) in linked["pack_text"]
    art.master.write_text("edited during review", encoding="utf-8")
    assert "changed during the review" in art.verdict("reader", {"decision": "accept"}, ok=False)["error"]
    art.verdict("reader", {"decision": "return", "findings": [GAP]})

    author("artist-2", "v2")
    second = art.review("reader-2", "artist-2", "--work-item", "settler")["review_assignment"]
    assert (second["round"], second["files"]) == (2, 1)
    art.verdict("reader-2", {"decision": "accept"})

    shutil.copytree(project / trees[0] / "Art", project / trees[1] / "Art")
    assert "Several worktrees" in art.review("reader-3", "artist-2", ok=False)["error"]
    named = art.review("reader-3", "artist-2", "--submission", f"{trees[0]}/{BUILD}")
    assert named["review_assignment"]["files"] == 1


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
