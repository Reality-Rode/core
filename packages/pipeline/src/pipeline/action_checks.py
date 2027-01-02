"""Offline synthetic controls for supervised post-completion actions."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

from . import action_board


_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
_SUBJECT = {
    "run_id": "synthetic-run",
    "workflow_id": "synthetic-workflow",
    "revision": 3,
    "snapshot_digest": "sha256:" + "1" * 64,
    "manifest_digest": "sha256:" + "2" * 64,
    "artifacts": ["sha256:" + "3" * 64],
}
_ACTIONS = ("queue-playtest", "queue-art-review")


class _ControlFailure(Exception):
    pass


def _check(ok: bool, message: str) -> None:
    if not ok:
        raise _ControlFailure(message)


def _call(state: dict, op: str, action: str, *, subject=None, now: datetime = _NOW, **fields):
    request = {"op": op, "action": action, **fields}
    return action_board.apply(state, request, subject, now)


def _configure(state: dict, action: str, mode: str, *, version: int, limit: int = 2) -> dict:
    config = {
        "expected_version": version,
        "mode": mode,
        "expires_at": (_NOW + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        "limit": limit,
        "reason": "Synthetic offline control configuration.",
    }
    if mode == "conditional":
        config["workflow_id"] = _SUBJECT["workflow_id"]
    return _call(state, "configure", action, **config)


def _proposal(state: dict, action: str, *, version: int, run_id: str | None = None):
    subject = dict(_SUBJECT)
    subject["run_id"] = run_id or _SUBJECT["run_id"]
    return _call(state, "propose", action, subject=subject, expected_version=version, run_id=subject["run_id"])


def _deliver(state: dict, action: str, request_id: str, version: int):
    return _call(state, "deliver", action, subject=dict(_SUBJECT), request_id=request_id, expected_version=version)


def _inbox(state: dict, action: str) -> list[dict]:
    return _call(state, "inbox", action)["items"]


def _subject_binding_denial() -> None:
    state: dict = {}
    _configure(state, _ACTIONS[0], "observation", version=0)
    observed = _proposal(state, _ACTIONS[0], version=1)
    _check(observed["status"] == "observed", "Observation mode did not record a non-delivering proposal.")

    state = {}
    _configure(state, _ACTIONS[0], "observation", version=0)
    _configure(state, _ACTIONS[0], "assisted", version=1)
    pending = _proposal(state, _ACTIONS[0], version=2)
    _check(pending["status"] == "pending", "Assisted mode did not require approval.")
    decision = {"request_id": pending["request_id"], "expected_version": 2}
    for op in ("approve", "deliver"):
        if op == "deliver":
            approved = _call(state, "approve", _ACTIONS[0], subject=dict(_SUBJECT),
                             reason="Synthetic approval.", **decision)
            _check(approved["status"] == "authorized", "An unchanged subject was not authorized.")
        fields = {"reason": "Synthetic approval."} if op == "approve" else {}
        for delta in (
            {"revision": _SUBJECT["revision"] + 1},
            {"artifacts": ["sha256:" + "4" * 64]},
            {"manifest_digest": "sha256:" + "5" * 64},
        ):
            try:
                _call(state, op, _ACTIONS[0], subject={**_SUBJECT, **delta}, **fields, **decision)
            except ValueError:
                continue
            raise _ControlFailure("Changed evidence was accepted for approval or delivery.")
    _check(not _inbox(state, _ACTIONS[0]), "An invalid request reached the inbox.")
    delivered = _deliver(state, _ACTIONS[0], pending["request_id"], 2)
    _check(delivered["status"] == "delivered" and len(_inbox(state, _ACTIONS[0])) == 1,
           "A valid assisted delivery failed.")


def _revoke_while_queued() -> None:
    state: dict = {}
    _configure(state, _ACTIONS[0], "observation", version=0)
    _configure(state, _ACTIONS[0], "assisted", version=1)
    pending = _proposal(state, _ACTIONS[0], version=2)
    _check(pending["status"] == "pending", "Assisted request was not queued for review.")
    approved = _call(state, "approve", _ACTIONS[0], subject=dict(_SUBJECT), request_id=pending["request_id"],
                     expected_version=2, reason="Synthetic approval.")
    _check(approved["status"] == "authorized", "Queued request was not authorized before revocation.")
    revoked = _call(state, "revoke", _ACTIONS[0], request_id=pending["request_id"], expected_version=2,
                    reason="Synthetic revocation.")
    _check(revoked["status"] == "revoked", "Queued request was not revoked.")
    try:
        _deliver(state, _ACTIONS[0], pending["request_id"], 2)
    except ValueError:
        pass
    else:
        raise _ControlFailure("A revoked authorized request could still be delivered.")
    _check(not _inbox(state, _ACTIONS[0]), "Revoked authorized work appeared in the inbox.")


def _pause_restore_no_replay() -> None:
    state: dict = {}
    _configure(state, _ACTIONS[1], "observation", version=0)
    _configure(state, _ACTIONS[0], "observation", version=0)
    _configure(state, _ACTIONS[0], "assisted", version=1)
    pending = _proposal(state, _ACTIONS[0], version=2)
    approved = _call(state, "approve", _ACTIONS[0], subject=dict(_SUBJECT), request_id=pending["request_id"], expected_version=2,
                     reason="Synthetic approval.")
    _check(approved["status"] == "authorized", "Pending request was not authorized.")
    _call(state, "pause", _ACTIONS[0], expected_version=2, reason="Synthetic pause.")
    _check(not _call(state, "status", _ACTIONS[1])["paused"], "Pausing one action affected the other action.")
    try:
        _deliver(state, _ACTIONS[0], pending["request_id"], 3)
    except ValueError:
        pass
    else:
        raise _ControlFailure("Paused action delivered an authorized request.")
    _call(state, "restore", _ACTIONS[0], expected_version=3, target_version=2,
          reason="Synthetic restore.")
    _check(not _call(state, "status", _ACTIONS[1])["paused"], "Restoring one action affected the other action.")
    try:
        _deliver(state, _ACTIONS[0], pending["request_id"], 4)
    except ValueError:
        pass
    else:
        raise _ControlFailure("Restore replayed a pre-pause authorization.")
    _check(not _inbox(state, _ACTIONS[0]), "Pause or restore replayed work into the inbox.")


def _automatic_delivery_limits() -> None:
    for action, mode in ((_ACTIONS[0], "conditional"), (_ACTIONS[1], "bounded")):
        state: dict = {}
        _configure(state, action, "observation", version=0)
        _configure(state, action, "assisted", version=1)
        _configure(state, action, "conditional", version=2, limit=1)
        if mode == "bounded":
            _configure(state, action, "bounded", version=3, limit=1)
            active_version = 4
        else:
            active_version = 3
        proposal = _proposal(state, action, version=active_version)
        _check(proposal["status"] == "authorized", f"{mode} mode did not authorize eligible work.")
        second_run = f"{_SUBJECT['run_id']}-second"
        queued = _proposal(state, action, version=active_version, run_id=second_run)
        _check(queued["status"] == "authorized", "A second eligible proposal was not authorized.")
        delivered = _deliver(state, action, proposal["request_id"], active_version)
        _check(delivered["status"] == "delivered", f"{mode} mode failed to deliver eligible work.")
        items = _inbox(state, action)
        _check(len(items) == 1 and items[0].get("subject", {}).get("run_id") == _SUBJECT["run_id"],
               f"{mode} mode did not write exactly one expected inbox item.")
        try:
            _call(state, "deliver", action, subject={**_SUBJECT, "run_id": second_run},
                  expected_version=active_version, request_id=queued["request_id"])
        except ValueError:
            _check(_inbox(state, action) == items, "The over-budget request changed the inbox.")
        else:
            raise _ControlFailure(f"{mode} mode exceeded its one delivery limit.")
        try:
            _proposal(state, action, version=active_version, run_id="third-run")
        except ValueError:
            continue
        raise _ControlFailure(f"{mode} mode authorized more work after exhausting the budget.")


def _expiry_boundary() -> None:
    state: dict = {}
    action = _ACTIONS[0]
    _configure(state, action, "observation", version=0)
    policy = _configure(state, action, "assisted", version=1, limit=1)
    expiry = datetime.fromisoformat(policy["expires_at"])
    just_before = expiry - timedelta(seconds=1)
    pending = _proposal(state, action, version=2)
    decision = {"request_id": pending["request_id"], "expected_version": 2}
    for op, expected in (("approve", "authorized"), ("deliver", "delivered")):
        fields = {"reason": "Synthetic approval."} if op == "approve" else {}
        before = deepcopy(state)
        items = _call(state, "inbox", action, now=expiry)["items"]
        status = _call(state, "status", action, now=expiry)
        _check(status["expired"] and status["remaining"] == 1 and not items,
               "The queue did not reach expiry with one unused delivery.")
        try:
            _call(state, op, action, subject=dict(_SUBJECT), now=expiry, **decision, **fields)
        except ValueError as exc:
            _check("expired" in str(exc), f"The {op} request failed for a reason other than expiry.")
        else:
            raise _ControlFailure(f"The queue accepted {op} at exact expiry.")
        _check(state == before, "A refused request changed the journal.")
        _check(_call(state, "inbox", action, now=expiry)["items"] == items, "Expiry changed the inbox.")
        _check(_call(state, "status", action, now=expiry)["remaining"] == status["remaining"],
               "Expiry consumed delivery quota.")
        # The same request must be valid just before expiry. Approval sets up the delivery check.
        result = _call(state, op, action, subject=dict(_SUBJECT), now=just_before,
                       **decision, **fields)
        _check(result["status"] == expected, f"The queue refused {op} before expiry.")
    delivered = _call(state, "inbox", action, now=just_before)["items"]
    _check(len(delivered) == 1 and delivered[0].get("request_id") == pending["request_id"]
           and delivered[0].get("subject") == _SUBJECT, "The pre-expiry delivery did not reach the expected inbox.")
    _check(_call(state, "status", action, now=just_before)["remaining"] == 0,
           "The pre-expiry delivery did not spend its quota.")


def controls() -> list[dict]:
    probes = {
        "action-approval-subject-binding": _subject_binding_denial,
        "action-approval-revoke-queued": _revoke_while_queued,
        "action-approval-pause-restore": _pause_restore_no_replay,
        "action-approval-automatic-limits": _automatic_delivery_limits,
        "action-approval-expiry": _expiry_boundary,
    }
    rows = []
    for task_id, probe in probes.items():
        faults = []
        try:
            probe()
        except _ControlFailure as exc:
            faults.append(str(exc))
        except Exception:
            faults.append("The offline action approval control could not complete.")
        rows.append({"task_id": task_id, "agent_id": "action-approvals", "passed": not faults,
                     "score": float(not faults), "faults": faults, "timestamp": None})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    rows = controls()
    print(json.dumps(rows, indent=2))
    return 0 if all(row["passed"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
