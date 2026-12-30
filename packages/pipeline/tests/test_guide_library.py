import copy
import sqlite3
from contextlib import closing

import pytest

from knowledge.guides import READ_LIMIT, json_size
from pipeline.guide_library import HINT_LIMIT, GuideLibrary


def _context(**overrides):
    return {
        "run_id": "run-1", "work_id": "work-1", "actor": "actor-1", "role_id": "importer",
        "policy_ids": ["unique-ids"], "workflow_id": "catalog", "step_id": "review", **overrides,
    }


def _guide(team_id="buying", guide_id="supplier-import", **overrides):
    return {
        "team_id": team_id, "guide_id": guide_id, "title": "Supplier import",
        "description": "Use a vendor CSV.", "owner": "Procurement", "tags": ["supplier"],
        "steps": [
            {
                "step_id": "validate", "title": "Validate", "action": "Count every ID.",
                "success_check": "All IDs are distinct.", "failure_guidance": "Open the example.",
                "section_ids": ["examples"],
            },
            {
                "step_id": "reconcile", "title": "Reconcile", "action": "Reconcile all totals.",
                "success_check": "Totals match.", "failure_guidance": "Review the vendor CSV.",
            },
        ],
        "sections": [{"section_id": "examples", "title": "Worked examples", "body": "Duplicates can be fixed."}],
        "links": [{"role_id": "importer"}, {"policy_id": "unique-ids"}, {"workflow_id": "catalog", "step_id": "review"}],
        **overrides,
    }


def _request(library, action, context=None, **fields):
    return library.request(_context() if context is None else context, {
        "action": action, "guide_id": "supplier-import", **fields,
    })


def test_publish_large_index_and_unicode_reads(tmp_path):
    lib = GuideLibrary(tmp_path, "buying")
    assert not lib.available()
    assert lib.hints(_context()) == {"items": [], "truncated": False}
    assert not lib.path.exists()
    manual = "商品を確認 🧭\n\n" * 65_000 + "UniqueFinalToken explains the supplier fix."
    assert len(manual.encode("utf-8")) > 1024**2
    guide = _guide(sections=[{"section_id": "examples", "title": "Manual", "body": manual}])
    assert lib.save(guide, 0)["version"] == 1
    published = lib.publish(guide["guide_id"], 1)
    assert published["published_revision"] == 1
    initial = lib.hints(_context())
    assert len(initial["items"]) == 1
    assert json_size(initial) <= HINT_LIMIT
    assert initial["items"][0]["step_id"] == "validate"

    hit = _request(lib, "search", query="UniqueFinalToken")["items"][0]
    assert hit["revision"] == 1
    assert hit["section_id"] == "examples"
    assert "UniqueFinalToken" in hit["excerpt"]
    last = _request(lib, "read", section_id=hit["section_id"], cursor=hit["cursor"], revision=hit["revision"])
    assert last["section"]["body"].endswith("UniqueFinalToken explains the supplier fix.")
    assert last["next_cursor"] is None
    with pytest.raises(ValueError, match="cursor"):
        _request(lib, "read", _context(work_id="other-work"), section_id="examples", cursor=hit["cursor"])

    result = _request(lib, "read", section_id="examples")
    pages = []
    while True:
        assert json_size(result) <= READ_LIMIT
        pages.append(result["section"]["body"])
        if not result["next_cursor"]:
            break
        result = _request(lib, "read", section_id="examples", cursor=result["next_cursor"])
    assert "".join(pages) == manual
    loaded = _request(lib, "read")
    assert loaded["step"]["success_check"] == "All IDs are distinct."
    assert _request(lib, "resume")["checkpoint"]["version"] == 0
    assert _request(lib, "outline")["sections"][0]["section_id"] == "examples"


def test_publication_rejects_broken_references_and_rolls_back_index(tmp_path, monkeypatch):
    lib = GuideLibrary(tmp_path, "buying")
    doc = _guide()
    lib.save(doc, 0)
    lib.publish(doc["guide_id"], 1)
    broken = _guide(sections=[])
    assert lib.preview(broken)["errors"] == ["Step 1 has a broken reference."]
    lib.save(broken, 2)
    with pytest.raises(ValueError, match="broken reference"):
        lib.publish(doc["guide_id"], 3)
    assert lib.get(doc["guide_id"])["published_revision"] == 1

    large = copy.deepcopy(doc)
    large["steps"][0]["success_check"] = "🧭" * 3000
    assert lib.preview(large)["step"] is None
    lib.save(large, 3)
    with pytest.raises(ValueError, match="8 KiB"):
        lib.publish(doc["guide_id"], 4)

    lib.save(_guide(title="Revised publish"), 4)
    index = lib._index

    def fail_after_index(*args):
        index(*args)
        raise RuntimeError("Synthetic index failure")

    monkeypatch.setattr(lib, "_index", fail_after_index)
    with pytest.raises(RuntimeError, match="Synthetic"):
        lib.publish(doc["guide_id"], 5)
    assert [row["revision"] for row in lib.get(doc["guide_id"])["revisions"]] == [1]
    assert _request(lib, "search", query="Revised")["items"] == []
    assert _request(lib, "search", query="Supplier")["items"][0]["revision"] == 1


def test_checkpoint_idempotency_transfer_revision_and_withdrawal(tmp_path):
    lib = GuideLibrary(tmp_path, "buying")
    doc = _guide()
    lib.save(doc, 0)
    lib.publish(doc["guide_id"], 1)
    start = _request(lib, "checkpoint", expected_version=0, request_id="check-1", status="blocked",
                     section_id="examples")
    assert _request(lib, "checkpoint", expected_version=0, request_id="check-1", status="blocked",
                    section_id="examples") == start
    with pytest.raises(ValueError, match="Reload"):
        _request(lib, "checkpoint", expected_version=0, request_id="stale", status="completed")

    lib = GuideLibrary(tmp_path, "buying")
    recipient = _context(actor="reviewer", checkpoint_owner="review-assignment")
    assert _request(lib, "resume", recipient) == start
    with pytest.raises(ValueError, match="No checkpoint"):
        _request(lib, "resume", _context(work_id="parallel"))

    lib.save(_guide(title="New revision"), 2)
    lib.publish(doc["guide_id"], 3)
    assert _request(lib, "read", recipient)["revision"] == 1
    assert _request(lib, "read", _context(work_id="new-work"))["revision"] == 2
    advance = _request(lib, "checkpoint", recipient, expected_version=1, request_id="check-2",
                       step_id="validate", status="completed")["checkpoint"]
    assert advance["step_id"] == "reconcile"
    assert advance["last_completed_step_id"] == "validate"
    assert advance["actor"] == "reviewer"
    rework = _context(actor="reset-actor", recheck_id="rework-1", recheck_owner="review-assignment")
    reset = _request(lib, "resume", rework)
    assert reset["history"] == advance
    assert reset["checkpoint"]["status"] == "retry"
    assert reset["checkpoint"]["step_id"] == "validate"
    assert reset == _request(lib, "resume", rework)

    lib.withdraw(doc["guide_id"], 4)
    assert not lib.available()
    assert not lib.is_current(doc["guide_id"], 1)
    assert lib.hints(recipient)["items"] == []
    with pytest.raises(ValueError, match="unavailable"):
        _request(lib, "resume", recipient)
    lib.publish(doc["guide_id"], 5)
    with pytest.raises(ValueError, match="unavailable"):
        _request(lib, "read", recipient)
    assert _request(lib, "read", _context(work_id="later"))["revision"] == 3


def test_rework_reopens_rejected_assignment_first_step_only(tmp_path):
    lib = GuideLibrary(tmp_path, "buying")
    rejected = _guide()
    rejected["steps"].append({**rejected["steps"][-1], "step_id": "approve", "title": "Approve"})
    for doc in (rejected, _guide(guide_id="unrelated"), _guide(guide_id="fresh")):
        lib.publish(doc["guide_id"], lib.save(doc, 0)["version"])

    def complete(ctx, guide_id, version, request_id):
        return _request(
            lib, "checkpoint", ctx, guide_id=guide_id,
            expected_version=version, request_id=request_id, status="completed",
        )["checkpoint"]

    author = _context(actor="author", checkpoint_owner="author-assignment")
    reviewer = _context(actor="reviewer", checkpoint_owner="review-assignment")
    complete(author, "supplier-import", 0, "first")
    complete(author, "supplier-import", 1, "second")
    reviewed = complete(reviewer, "supplier-import", 2, "reviewed")
    assert reviewed["step_id"] == "approve"
    assert reviewed["status"] == "completed"
    unrelated = complete(reviewer, "unrelated", 0, "other")

    incomplete = _context(recheck_id="return-1")
    assert _request(lib, "resume", incomplete)["checkpoint"] == reviewed
    rework = _context(
        actor="returning-author", checkpoint_owner="new-author-assignment",
        recheck_id="return-1", recheck_owner="author-assignment",
    )
    hints = lib.hints(rework)["items"]
    assert (hints[0]["guide_id"], hints[0]["step_id"], hints[0]["status"]) == (
        "supplier-import", "validate", "retry",
    )
    reset = _request(lib, "resume", rework)
    assert reset["history"] == reviewed
    assert reset["checkpoint"]["step_id"] == "validate"
    assert reset["checkpoint"]["last_completed_step_id"] is None
    assert reset["checkpoint"]["version"] == 4
    assert _request(lib, "resume", rework, guide_id="unrelated") == {
        "guide_id": "unrelated", "checkpoint": unrelated,
    }
    assert _request(lib, "read", rework, guide_id="fresh")["step"]["step_id"] == "validate"
    fresh = _request(lib, "resume", rework, guide_id="fresh")
    assert fresh["checkpoint"]["version"] == 0
    assert fresh["checkpoint"]["status"] == "pending"
    assert "history" not in fresh

    after_retry = complete(rework, "supplier-import", 4, "retried")
    resumed = _request(lib, "resume", rework)
    assert resumed["checkpoint"] == after_retry
    assert resumed["checkpoint"]["step_id"] == "reconcile"
    assert resumed["history"] == reviewed


def test_write_authorization_is_rechecked_under_lock(tmp_path):
    lib = GuideLibrary(tmp_path, "buying")
    doc = _guide()
    lib.publish(doc["guide_id"], lib.save(doc, 0)["version"])

    def deny():
        with closing(sqlite3.connect(lib.path, timeout=0)) as another_writer:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                another_writer.execute("BEGIN IMMEDIATE")
        return False

    denied = _context(authorize_write=deny)
    with pytest.raises(ValueError, match="unavailable"):
        _request(lib, "read", denied)
    with pytest.raises(ValueError, match="No checkpoint"):
        _request(lib, "resume")

    allowed = _context(authorize_write=lambda: True)
    initial = _request(lib, "checkpoint", allowed, expected_version=0, request_id="first")["checkpoint"]
    with pytest.raises(ValueError, match="unavailable"):
        _request(lib, "checkpoint", denied, expected_version=1, request_id="attempt", status="completed")
    assert _request(lib, "resume")["checkpoint"] == initial


def test_team_and_org_scopes_hide_guide_cursors_and_unlinked_content_is_searchable(tmp_path):
    buyer = GuideLibrary(tmp_path, "buying")
    producer = GuideLibrary(tmp_path, "production")
    another_org = GuideLibrary(tmp_path / "other", "buying")
    for library, title, marker in (
        (buyer, "Buyers", "buyeronly"), (producer, "Producers", "produceronly"),
        (another_org, "Another organization", "foreignmarker"),
    ):
        doc = _guide(
            team_id=library.team, title=title, links=[],
            sections=[{"section_id": "examples", "title": "Reference", "body": ("Page of data. " * 2000) + marker}],
        )
        library.save(doc, 0)
        library.publish(doc["guide_id"], 1)
    assert buyer.hints(_context()) == {"items": [], "truncated": False}
    hit = _request(buyer, "search", query="buyeronly")["items"][0]
    assert hit["title"] == "Buyers"
    for scope in (producer, another_org):
        assert _request(scope, "search", query="buyeronly")["items"] == []
        with pytest.raises(ValueError, match="cursor"):
            _request(scope, "read", section_id=hit["section_id"], cursor=hit["cursor"])
    assert _request(buyer, "search", query="foreignmarker")["items"] == []


def test_hints_use_checkpoint_then_exact_workflow_policy_and_role_matches(tmp_path):
    lib = GuideLibrary(tmp_path, "buying")
    legacy = {"workflow_id": "catalog", "workflow_revision": "e" * 64, "position": 1, "role_id": "importer"}
    docs = [
        _guide(guide_id="a-role", links=[{"role_id": "importer"}]),
        _guide(guide_id="b-policy", links=[{"policy_id": "unique-ids"}]),
        _guide(guide_id="c-step", links=[{"workflow_id": "catalog", "step_id": "review"}]),
        _guide(guide_id="d-legacy", links=[legacy]),
    ]
    for doc in docs:
        lib.publish(doc["guide_id"], lib.save(doc, 0)["version"])
    request = {"action": "checkpoint", "guide_id": "a-role", "expected_version": 0, "request_id": "start", "status": "blocked"}
    lib.request(_context(), request)
    normal = lib.hints(_context(work_id="different"))
    assert [item["guide_id"] for item in normal["items"]] == ["c-step", "b-policy", "a-role"]
    assert not normal["truncated"]
    resumed = lib.hints(_context(**legacy))
    assert [item["guide_id"] for item in resumed["items"]] == ["a-role", "c-step", "d-legacy"]
    assert resumed["truncated"]
    assert resumed["items"][0]["status"] == "blocked"
    moved = lib.hints(_context(**{**legacy, "position": 2}))
    assert [item["guide_id"] for item in moved["items"]] == ["a-role", "c-step", "b-policy"]
