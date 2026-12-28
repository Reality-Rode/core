from copy import deepcopy
from datetime import UTC, datetime
import json

import pytest

from pipeline import action_board, portability_approval


NOW = datetime(2026, 12, 28, tzinfo=UTC)
SCOPE = "sha256:" + "a" * 64
OTHER_SCOPE = "sha256:" + "b" * 64
SUBJECT = {
    "run_id": "fixture-run",
    "workflow_id": "fixture-workflow",
    "revision": 1,
    "snapshot_digest": "sha256:" + "c" * 64,
    "manifest_digest": "sha256:" + "d" * 64,
    "artifacts": ["sha256:" + "e" * 64],
}


def command(state, op, action, *, subject=None, scope=SCOPE, **fields):
    return portability_approval.apply(
        state, {"op": op, "action": action, **fields}, subject, NOW, scope_digest=scope,
    )


def propose(state, action, *, scope=SCOPE):
    for version, mode in enumerate(("observation", "assisted")):
        command(
            state, "configure", action, scope=scope, expected_version=version, mode=mode,
            expires_at="2026-12-28T12:00:00Z", limit=1, reason="Synthetic configuration",
        )
    return command(
        state, "propose", action, scope=scope, subject=SUBJECT, expected_version=2,
        run_id=SUBJECT["run_id"],
    )


@pytest.mark.parametrize("action", ("scene", "appointment", "non-code"))
def test_portable_delivery_replays_to_its_fixed_offline_inbox(action):
    state = {}
    destination = f"portable-offline-inbox/{action}"
    pending = propose(state, action)
    assert pending["status"] == "pending"
    assert pending["destination"] == destination
    decision = {"request_id": pending["request_id"], "expected_version": 2}
    command(state, "approve", action, subject=SUBJECT, reason="Synthetic approval", **decision)
    delivered = command(state, "deliver", action, subject=SUBJECT, **decision)

    journal = json.loads(json.dumps(state))
    assert command(state, "deliver", action, subject=SUBJECT, **decision) == delivered
    assert state == journal
    assert command(journal, "inbox", action) == {"items": [dict(delivered, action=action)]}
    events = command(journal, "history", action)["events"]
    assert [event["op"] for event in events] == ["configure", "configure", "propose", "approve", "deliver"]
    assert all(event["destination"] == destination for event in events)
    other_action = "appointment" if action == "scene" else "scene"
    assert command(journal, "inbox", other_action) == {"items": []}


def test_portable_requests_and_journals_are_scope_bound():
    state, other_state = {}, {}
    pending = propose(state, "scene")
    other_pending = propose(other_state, "scene", scope=OTHER_SCOPE)
    assert pending["request_id"] != other_pending["request_id"]

    with pytest.raises(ValueError, match="Invalid approval state"):
        command(state, "history", "scene", scope=OTHER_SCOPE)

    original = deepcopy(other_state)
    with pytest.raises(ValueError, match="Unknown approval request"):
        command(
            other_state, "approve", "scene", scope=OTHER_SCOPE, subject=SUBJECT,
            request_id=pending["request_id"], expected_version=2, reason="Synthetic approval",
        )
    assert other_state == original


def test_live_and_portable_catalogs_reject_each_others_actions_and_journals():
    assert action_board.ACTIONS == ("queue-playtest", "queue-art-review")
    offline_state = {}
    propose(offline_state, "scene")
    live_state = {}
    action_board.apply(live_state, {
        "op": "configure", "action": "queue-playtest", "expected_version": 0,
        "mode": "observation", "expires_at": "2026-12-28T12:00:00Z", "limit": 1,
        "reason": "Local configuration",
    }, None, NOW, scope_digest=SCOPE)

    for action in ("scene", "appointment", "non-code"):
        request = {"op": "status", "action": action}
        with pytest.raises(ValueError, match="Invalid approval request"):
            action_board.validate_request(request)
        with pytest.raises(ValueError, match="Invalid approval request"):
            action_board.apply({}, request, None, NOW, scope_digest=SCOPE)
    for action in action_board.ACTIONS:
        with pytest.raises(ValueError, match="Invalid approval request"):
            command({}, "status", action)

    with pytest.raises(ValueError, match="Invalid approval state"):
        action_board.apply(offline_state, {"op": "inbox", "action": "queue-playtest"}, None, NOW, scope_digest=SCOPE)
    with pytest.raises(ValueError, match="Invalid approval state"):
        command(live_state, "inbox", "scene")
    with pytest.raises(ValueError, match="Invalid approval request fields"):
        command(offline_state, "inbox", "scene", destination="studio-review-inbox/queue-playtest")
