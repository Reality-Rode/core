"""Roles own their methods, and each session's choice of method is recorded."""
import copy
import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from pipeline import claude_hook, methods, session_hook
from pipeline.guide_library import GuideLibrary
from test_review_links import BUILD, GAP, art  # noqa: F401
from test_team_admission import ROOT, harness  # noqa: F401


def step(step_id, **extra):
    return {"step_id": step_id, "title": f"Approve the {step_id}", "action": "Build it, then render it.",
            "check": "No gaps in a side view", "evidence": "A side render", **extra}


BUILD_METHOD = {"title": "Realistic character build", "use_when": "Building a figure that will move",
                "avoid_when": "The figure is a static prop", "steps": [step("body"), step("face")]}


@pytest.fixture
def role(art, monkeypatch):  # noqa: F811
    def send(session, request, *, ok=True):
        body = json.dumps(request).encode()
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(body), encoding="utf-8"))
        return art.cli("method", session, "--request-json", "-", ok=ok)

    art.send = send
    art.start = lambda session: art.cli(
        "admit", session, "--task", "Assign role-character to build the settler", "--auto-role",
        "--workflow", "game-delivery", "--assigned-paths", BUILD)
    return art


def create(role, session="artist-1", method_id="character-build", **changes):
    return role.send(session, {"action": "create", "method_id": method_id, "method": {**BUILD_METHOD, **changes}})


def test_a_later_session_inherits_the_method_and_its_turns_name_it(role):
    assert "## Methods" not in role.start("artist-1")["pack_text"]
    assert create(role) == {"ok": True, "method_id": "character-build", "revision": 1, "duplicate": False}
    assert create(role)["duplicate"]

    pack = role.start("artist-2")["pack_text"]
    assert "character-build: Realistic character build. Use when: Building a figure that will move" in pack
    assert pack.index("## Methods") < pack.index("## Not in Scope (Omitted)")
    unused = role.cli("record", "artist-2", "--actions", "Looked around", "--outcome", "passed")
    assert "method" not in unused and "method_note" not in unused

    chosen = role.send("artist-2", {"action": "use", "method_id": "character-build"})
    assert [item["step_id"] for item in chosen["method"]["steps"]] == ["body", "face"]
    assert role.send("artist-2", {"action": "use", "method_id": "character-build"})["use_id"] == chosen["use_id"]
    passed = {"action": "step", "step_id": "body", "result": "passed", "evidence": "Renders/side.png"}
    assert "evidence" in role.send("artist-2", {**passed, "evidence": ""}, ok=False)["error"]
    for _ in range(2):
        assert role.send("artist-2", passed)["next_step"]["step_id"] == "face"
    assert "Next is step face" in role.cli("show", "artist-2")["pack_text"]

    row = role.cli("record", "artist-2", "--actions", "Checked the model", "--outcome", "passed")
    saved = {"method_id": "character-build", "revision": 1, "use_id": chosen["use_id"]}
    assert row["method"] == saved and row["method_note"].endswith("for: face")
    last = json.loads((role.data / "role-runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last["method"] == saved and "method_note" not in last

    history = role.send("artist-2", {"action": "history", "method_id": "character-build"})
    assert [(item["session"], item["turn"]) for item in history["revisions"]] == [("artist-1", 1)]
    use, = history["recent_uses"]
    assert (use["session"], use["turn"], list(use["steps"])) == ("artist-2", 2, ["body"])


def test_a_revision_keeps_every_check_and_leaves_running_work_alone(role):
    role.start("artist-1")
    create(role)
    role.send("artist-1", {"action": "use", "method_id": "character-build"})
    revise = {"action": "revise", "method_id": "character-build", "expected_revision": 1,
              "reason": "Front views hid the gap", "method": {**BUILD_METHOD, "steps": [step("body")]}}
    assert "face" in role.send("artist-1", revise, ok=False)["error"]
    longer = {**revise, "method": {**BUILD_METHOD, "steps": [step("face"), step("body"), step("side")]}}
    assert role.send("artist-1", longer)["revision"] == 2
    assert role.send("artist-1", longer)["duplicate"]
    stale = {**longer, "method": {**BUILD_METHOD, "title": "Another title", "steps": longer["method"]["steps"]}}
    assert "revision 2" in role.send("artist-1", stale, ok=False)["error"]

    unknown = {"action": "step", "step_id": "side", "result": "skipped"}
    assert "no such step" in role.send("artist-1", unknown, ok=False)["error"]
    assert role.cli("record", "artist-1", "--actions", "x", "--outcome", "passed")["method"]["revision"] == 1
    assert role.send("artist-1", {"action": "use", "method_id": "character-build"})["method"]["revision"] == 2
    old = role.send("artist-1", {"action": "read", "method_id": "character-build", "revision": 1})["method"]
    assert [item["step_id"] for item in old["steps"]] == ["body", "face"]


def test_another_role_cannot_see_or_change_it(role):
    role.author("artist-1", "v1")
    create(role)
    role.review("reader-1", "artist-1")
    assert "## Methods" not in role.cli("show", "reader-1")["pack_text"]
    assert role.send("reader-1", {"action": "list"})["methods"] == []
    for request in ({"action": "read", "method_id": "character-build"}, {"action": "use", "method_id": "character-build"},
                    {"action": "revise", "method_id": "character-build", "expected_revision": 1, "reason": "x",
                     "method": BUILD_METHOD}):
        assert "no such method" in role.send("reader-1", request, ok=False)["error"]
    assert "unknown fields" in role.send("reader-1", {"action": "list", "role_id": "role-character"}, ok=False)["error"]

    # A reviewer's own methods survive being linked to an author.
    create(role, "reader-1", "side-check")
    role.author("artist-2", "v2")
    assert "side-check" in role.review("reader-2", "artist-2")["pack_text"]


def test_a_trap_can_cite_only_a_return_of_this_roles_work(role):
    role.author("artist-1", "v1")
    request = role.review("reader-1", "artist-1")["review_assignment"]["request_id"]
    traps = [{"text": "A front view hides gaps at the eyelids", "review_request": request}]
    asked = {"action": "create", "method_id": "character-build", "method": {**BUILD_METHOD, "traps": traps}}
    assert "returned this role's work" in role.send("artist-1", asked, ok=False)["error"]
    role.verdict("reader-1", {"decision": "return", "findings": [GAP]}, outcome="failed")
    assert role.send("artist-1", asked)["revision"] == 1
    asked["method_id"] = "review-build"
    role.author("artist-2", "v2")
    role.review("reader-2", "artist-2")
    assert "returned this role's work" in role.send("reader-2", asked, ok=False)["error"]


def test_a_step_opens_the_exact_guide_revision_it_was_written_with(role):
    library = GuideLibrary(role.data, "art")
    guide = {"guide_id": "skin", "title": "Skin", "description": "Skin weights", "owner": "Art", "team_id": "art",
             "steps": [{"step_id": "a", "title": "A", "action": "a", "success_check": "b", "failure_guidance": "c"}],
             "sections": [{"section_id": "limits", "title": "Limits", "body": "Four bones"}]}
    library.save(guide, 0)
    library.publish("skin", 1)
    role.start("artist-1")
    link = {"guide_id": "skin", "revision": 1, "section_id": "limits"}
    asked = {"action": "create", "method_id": "rig", "method": {**BUILD_METHOD, "steps": [step("body", guides=[link])]}}
    missing = copy.deepcopy(asked)
    missing["method"]["steps"][0]["guides"][0]["revision"] = 2
    role.send("artist-1", missing, ok=False)
    role.send("artist-1", asked)
    guide["sections"][0]["body"] = "Eight bones"
    library.save(guide, 2)
    library.publish("skin", 3)
    section = role.send("artist-1", {"action": "guide", **link})["section"]
    assert (section["body"], section["next_page"]) == ("Four bones", None)
    library.withdraw("skin", 4)
    role.send("artist-1", {"action": "guide", **link}, ok=False)


@pytest.mark.parametrize("changes, message", [
    ({"steps": []}, "at least one step"),
    ({"steps": [step("a"), step("a")]}, "must be different"),
    ({"steps": [step(f"s{n}") for n in range(13)]}, "at most 12"),
    ({"steps": [step("a", check=" ")]}, "Step check"),
    ({"steps": [step("a", permissions="all")]}, "unknown fields"),
    ({"title": "One\n## Injected Notes"}, "one line"),
    ({"use_when": "API_KEY=abcdefgh12345678"}, "credential"),
])
def test_unusable_methods_are_refused(role, changes, message):
    role.start("artist-1")
    asked = {"action": "create", "method_id": "x", "method": {**BUILD_METHOD, **changes}}
    assert message in role.send("artist-1", asked, ok=False)["error"]
    assert not (role.data / methods.FILENAME).exists()


def test_records_are_permanent_and_a_damaged_file_does_not_block_admission(role):
    role.start("artist-1")
    create(role)
    path = role.data / methods.FILENAME
    for statement in ("DELETE FROM revision", "UPDATE revision SET document='{}'"):
        db = sqlite3.connect(path)
        with pytest.raises(sqlite3.IntegrityError, match="permanent"):
            db.execute(statement)
        db.close()
    path.write_bytes(b"not a database" * 100)
    assert "## Methods" not in role.start("artist-2")["pack_text"]


def test_experiments_completed_sessions_and_other_roles_do_not_carry_a_method(role):
    role.start("artist-1")
    create(role)
    state = session_hook._load_state(role.data, "artist-1")
    assert methods.card(role.data, state)
    assert methods.card(role.data, {**state, "experiment_id": "e"}) == ""
    assert methods.card(role.data, {**state, "completed": True}) == ""
    role.send("artist-1", {"action": "use", "method_id": "character-build"})
    state = session_hook._load_state(role.data, "artist-1")
    assert methods.current(state) and methods.current({**state, "role_id": "role-reviewer"}) is None


def test_a_new_job_in_the_same_session_drops_the_choice(tmp_path):
    def admit(task):
        return session_hook.admit_session("s", task, knowledge_dir=ROOT / "knowledge", data_dir=tmp_path, repo=ROOT)

    def used():
        return session_hook._load_state(tmp_path, "s").get("methods_used")

    admit("Plan the harbor")
    state = session_hook._load_state(tmp_path, "s")
    methods.request(tmp_path, state, {"action": "create", "method_id": "plan", "method": BUILD_METHOD})
    for task, kept in (("Plan the harbor", True), ("Plan the market", False)):
        methods.request(tmp_path, state, {"action": "use", "method_id": "plan"})
        session_hook._save_state(tmp_path, "s", state)
        admit(task)
        assert bool(used()) is kept
    session_hook._save_state(tmp_path, "s", {**state, "completed": True})
    session_hook.admit_session("s", "Plan the harbor", knowledge_dir=ROOT / "knowledge", data_dir=tmp_path,
                               repo=ROOT, auto_role=True)
    assert not used()


def test_a_reviewers_verdict_also_names_its_method(role):
    role.author("artist-1", "v1")
    role.review("reader-1", "artist-1")
    create(role, "reader-1", "side-check")
    role.send("reader-1", {"action": "use", "method_id": "side-check"})
    row = role.verdict("reader-1", {"decision": "accept"})
    assert row["method"]["method_id"] == "side-check" and row["method_note"].endswith("for: body, face")


def test_the_card_stays_short_and_can_move_out_of_a_full_claude_code_pack(role):
    role.start("artist-1")
    for number in range(8):
        create(role, method_id=f"method-{number}", use_when="Long " * 30)
    reply = role.start("artist-2")
    card = methods.card(role.data, session_hook._load_state(role.data, "artist-2"))
    assert len(card) <= methods.CARD_LIMIT and " more. Send" in card and card in reply["pack_text"]
    pack = claude_hook.fit_pack(reply, len(reply["pack_text"]) - 1, Path("pack.md"))
    assert len(pack) < len(reply["pack_text"])
    review = {"pack_text": "## Injected Notes\n### role-a\nrole\n\n### note-b\n" + "x" * 500
              + "\n\n## Review assignment\nReview artist-1.\n\n## Methods\nThese are your role's own recipes. "
              + "y" * 500 + "\n\n## Not in Scope (Omitted)\n- none",
              "injected_ids": ["role-a", "note-b"], "role_id": "role-a"}
    text = claude_hook.fit_pack(review, 400, Path("pack.md"))
    assert "Review artist-1." in text and "xxx" not in text and "yyy" not in text
