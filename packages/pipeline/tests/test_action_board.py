from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json

import pytest

from pipeline.action_board import ACTIONS, MODES, apply


NOW = datetime(2026, 12, 28, tzinfo=UTC)
EXPIRY = "2026-12-29T00:00:00Z"
PLAYTEST, ART = ACTIONS


def subject(run_id="completed-run", workflow_id="studio-workflow"):
    return {
        "run_id": run_id, "workflow_id": workflow_id, "revision": 2,
        "snapshot_digest": "sha256:" + "a" * 64,
        "manifest_digest": "sha256:" + "b" * 64,
        "artifacts": ["sha256:" + "c" * 64],
    }


def command(state, op, action=PLAYTEST, *, binding=None, now=NOW, scope_digest=None, **fields):
    scope = {} if scope_digest is None else {"scope_digest": scope_digest}
    return apply(state, {"op": op, "action": action, **fields}, binding, now, **scope)


def configure(state, mode, version, action=PLAYTEST, *, now=NOW, scope_digest=None, **changes):
    fields = {"expected_version": version, "mode": mode, "expires_at": EXPIRY, "limit": 2, "reason": "Operator configuration"}
    if mode == "conditional":
        fields["workflow_id"] = "studio-workflow"
    return command(state, "configure", action, now=now, scope_digest=scope_digest, **(fields | changes))


def advance(state, mode, **changes):
    for version, next_mode in enumerate(MODES[1: MODES.index(mode) + 1]):
        configure(state, next_mode, version, **changes)
    return MODES.index(mode)


def propose(state, version, binding=None, **fields):
    binding = subject() if binding is None else binding
    return command(state, "propose", binding=binding, expected_version=version, run_id=binding["run_id"], **fields)


def test_sensitive_audit_fields_are_refused_without_persisting_or_echoing():
    marker = "TOKEN=synthetic-operator-value"
    state = {}
    with pytest.raises(ValueError) as refused:
        configure(state, "observation", 0, reason=marker)
    assert marker not in str(refused.value)
    assert state == {}
    configure(state, "observation", 0)
    with pytest.raises(ValueError):
        propose(state, 1, subject(run_id=marker))
    assert marker not in json.dumps(command(state, "history"))
    assert marker not in json.dumps(state)


def test_progressive_modes_have_separate_effects_and_an_immutable_inbox():
    state = {}
    assert command(state, "status")["mode"] == "simulation"
    assert propose(state, 0)["status"] == "simulated"
    assert state == {}

    configure(state, "observation", 0)
    assert propose(state, 1)["status"] == "observed"
    assert command(state, "inbox") == {"items": []}
    assert command(state, "history")["events"][-1]["subject"] == subject()

    configure(state, "assisted", 1)
    pending = propose(state, 2)
    assert pending["status"] == "pending"
    request_id = pending["request_id"]
    with pytest.raises(ValueError, match="ineligible"):
        command(state, "deliver", binding=subject(), request_id=request_id, expected_version=2)
    approved = command(state, "approve", binding=subject(), request_id=request_id, expected_version=2, reason="Approved studio review")
    assert approved["status"] == "authorized"
    assert command(state, "inbox") == {"items": []}
    delivered = command(state, "deliver", binding=subject(), request_id=request_id, expected_version=2)
    assert delivered["status"] == "delivered"
    state = json.loads(json.dumps(state))
    assert command(state, "deliver", binding=subject(), request_id=request_id, expected_version=2) == delivered
    items = command(state, "inbox")["items"]
    assert len(items) == 1
    assert items[0]["item_id"] == delivered["item_id"]
    assert items[0]["destination"] == "studio-review-inbox/queue-playtest"
    items[0]["subject"]["artifacts"].clear()
    assert command(state, "inbox")["items"][0]["subject"] == subject()
    events = command(state, "history")["events"]
    assert [event["op"] for event in events] == ["configure", "propose", "configure", "propose", "approve", "deliver"]
    assert all(event["actor"] == "local-operator" and event["at"].endswith("Z") for event in events)
    assert events[-2]["reason"] == "Approved studio review"
    assert events[-1]["subject"] == subject()


def test_conditional_matches_exact_workflow_and_deliver_rechecks_quota():
    state = {}
    version = advance(state, "conditional", limit=1)
    matching = propose(state, version)
    second = propose(state, version, subject("another-run"))
    fallback = propose(state, version, subject("fallback", "studio-workflow-extra"))
    assert matching["status"] == second["status"] == "authorized"
    assert fallback["status"] == "pending"
    command(state, "deliver", binding=subject(), request_id=matching["request_id"], expected_version=version)
    assert command(state, "status")["remaining"] == 0
    with pytest.raises(ValueError, match="limit"):
        command(state, "deliver", binding=second["subject"], request_id=second["request_id"], expected_version=version)
    with pytest.raises(ValueError, match="limit"):
        command(state, "approve", binding=fallback["subject"], request_id=fallback["request_id"], expected_version=version, reason="Review")


@pytest.mark.parametrize("key,value", [
    ("revision", 3), ("snapshot_digest", "sha256:" + "d" * 64),
    ("manifest_digest", "sha256:" + "d" * 64), ("artifacts", ["sha256:" + "d" * 64]),
])
def test_approve_and_deliver_require_the_current_identical_binding(key, value):
    state = {}
    version = advance(state, "assisted")
    binding = subject()
    request_id = propose(state, version, binding)["request_id"]
    original = deepcopy(state)
    binding[key] = value
    with pytest.raises(ValueError, match="changed"):
        command(state, "approve", binding=binding, request_id=request_id, expected_version=version, reason="Approval")
    assert state == original
    command(state, "approve", binding=subject(), request_id=request_id, expected_version=version, reason="Approval")
    original = deepcopy(state)
    with pytest.raises(ValueError, match="changed"):
        command(state, "deliver", binding=binding, request_id=request_id, expected_version=version)
    assert state == original


def test_pause_restore_invalidates_old_requests_and_inherits_original_quota():
    state = {}
    version = advance(state, "bounded", limit=2)
    delivered = propose(state, version)
    queued = propose(state, version, subject("queued"))
    command(state, "deliver", binding=subject(), request_id=delivered["request_id"], expected_version=version)
    with pytest.raises(ValueError, match="Pause"):
        command(state, "restore", expected_version=version, target_version=0, reason="Too early")
    paused = command(state, "pause", expected_version=version, reason="Investigating")
    assert paused["paused"] and paused["version"] == version + 1
    assert command(state, "status", ART)["version"] == 0
    with pytest.raises(ValueError, match="paused"):
        configure(state, "simulation", version + 1)
    restored = command(state, "restore", expected_version=version + 1, target_version=version, reason="Review complete")
    assert restored["remaining"] == 1
    assert restored["version"] == version + 2
    with pytest.raises(ValueError, match="obsolete"):
        command(state, "deliver", binding=queued["subject"], request_id=queued["request_id"], expected_version=version + 2)
    with pytest.raises(ValueError, match="obsolete"):
        command(state, "deliver", binding=subject(), request_id=delivered["request_id"], expected_version=version + 2)
    with pytest.raises(ValueError, match="delivery or outstanding"):
        propose(state, version + 2)
    revoked = command(state, "revoke", request_id=queued["request_id"], expected_version=version + 2, reason="Obsolete approval")
    assert revoked["status"] == "revoked"
    assert command(state, "history")["events"][-1]["request_version"] == version
    replacement = propose(state, version + 2, queued["subject"])
    assert replacement["request_id"] != queued["request_id"]
    command(state, "deliver", binding=queued["subject"], request_id=replacement["request_id"], expected_version=version + 2)
    assert command(state, "status")["remaining"] == 0
    assert len(command(state, "inbox")["items"]) == 2


def test_deny_and_revoke_clear_only_eligible_requests():
    state = {}
    version = advance(state, "assisted")
    pending = propose(state, version)
    denied = command(state, "deny", request_id=pending["request_id"], expected_version=version, reason="Needs revision")
    assert denied["status"] == "denied"
    with pytest.raises(ValueError, match="ineligible"):
        command(state, "approve", binding=subject(), request_id=pending["request_id"], expected_version=version, reason="Override")
    fresh = propose(state, version)
    command(state, "approve", binding=subject(), request_id=fresh["request_id"], expected_version=version, reason="Approval")
    with pytest.raises(ValueError, match="ineligible"):
        command(state, "deny", request_id=fresh["request_id"], expected_version=version, reason="Needs revision")
    command(state, "revoke", request_id=fresh["request_id"], expected_version=version, reason="Approval withdrawn")
    with pytest.raises(ValueError, match="ineligible"):
        command(state, "deliver", binding=subject(), request_id=fresh["request_id"], expected_version=version)
    assert command(state, "inbox") == {"items": []}


def test_expiry_and_restore_can_recover_to_simulation_but_cannot_promote():
    state = {}
    version = advance(state, "assisted")
    pending = propose(state, version)
    expired = datetime.fromisoformat(EXPIRY)
    with pytest.raises(ValueError, match="expired"):
        propose(state, version, now=expired)
    with pytest.raises(ValueError, match="expired"):
        command(state, "approve", binding=subject(), request_id=pending["request_id"], expected_version=version, reason="Late", now=expired)
    command(state, "pause", expected_version=version, reason="Expired policy", now=expired)
    with pytest.raises(ValueError, match="unexpired"):
        command(state, "restore", expected_version=version + 1, target_version=version, reason="Recover", now=expired)
    recovered = command(state, "restore", expected_version=version + 1, target_version=0, reason="Recover", now=expired)
    assert recovered["mode"] == "simulation"
    assert propose(state, version + 2, now=expired)["status"] == "simulated"

    state = {}
    advance(state, "bounded")
    configure(state, "observation", 4)
    command(state, "pause", expected_version=5, reason="Pause after downgrade")
    with pytest.raises(ValueError, match="promote"):
        command(state, "restore", expected_version=6, target_version=4, reason="Skip approval steps")


def test_strict_request_subject_and_journal_validation_fail_closed():
    state = {}
    for fields in ({"expected_version": False}, {"limit": True}, {"expires_at": "2026-12-29T00:00:01Z"}, {"workflow_id": "unused"}):
        with pytest.raises(ValueError):
            configure(state, "observation", 0, **fields)
    with pytest.raises(ValueError, match="one level"):
        configure(state, "bounded", 0)
    with pytest.raises(ValueError):
        configure(state, "observation", 0, expires_at="2026-12-29T00:00:00+00:00")
    with pytest.raises(ValueError):
        propose(state, 0, subject() | {"revision": True})
    with pytest.raises(ValueError):
        propose(state, 0, subject() | {"artifacts": ["sha256:" + "e" * 64, "sha256:" + "d" * 64]})
    assert state == {}
    configure(state, "observation", 0, ART)
    with pytest.raises(ValueError, match="chronological"):
        command(state, "pause", ART, expected_version=1, reason="Clock changed", now=NOW - timedelta(seconds=1))
    state["actions"][ART][0]["request"]["expected_version"] = False
    with pytest.raises(ValueError, match="Invalid approval state"):
        command(state, "status")


def test_request_ids_bind_scope_and_cross_scope_decisions_fail_closed():
    scope_a = "sha256:" + "0" * 64
    scope_b = "sha256:" + "1" * 64
    state_a, state_b = {}, {}
    version = advance(state_a, "assisted", scope_digest=scope_a)
    advance(state_b, "assisted", scope_digest=scope_b)
    request_a = propose(state_a, version, scope_digest=scope_a)
    before_proposal = deepcopy(state_b)
    request_b = propose(state_b, version, scope_digest=scope_b)
    assert request_a["request_id"] != request_b["request_id"]
    assert propose(before_proposal, version, scope_digest=scope_b) == request_b
    before_refusal = deepcopy(state_b)
    with pytest.raises(ValueError, match="Unknown approval request"):
        command(
            state_b, "approve", binding=subject(), request_id=request_a["request_id"],
            expected_version=version, reason="Cross-scope command", scope_digest=scope_b,
        )
    assert state_b == before_refusal
    with pytest.raises(ValueError, match="Invalid approval state"):
        command(state_b, "status", scope_digest=scope_a)
