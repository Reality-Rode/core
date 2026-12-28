"""Deterministic controls for a local studio review inbox."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import json
import re
from types import MappingProxyType

from .redaction import redact_text


ACTIONS = ("queue-playtest", "queue-art-review")
MODES = ("simulation", "observation", "assisted", "conditional", "bounded")

_DESTINATIONS = MappingProxyType({action: f"studio-review-inbox/{action}" for action in ACTIONS})
_ACTOR = "local-operator"
_OFFLINE_SCOPE = "sha256:" + hashlib.sha256(b"offline-action-board").hexdigest()
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_REQUEST_ID = re.compile(r"[0-9a-f]{32}")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")
_FIELDS = {
    "status": set(),
    "history": set(),
    "inbox": set(),
    "configure": {"expected_version", "mode", "expires_at", "limit", "reason"},
    "pause": {"expected_version", "reason"},
    "restore": {"expected_version", "target_version", "reason"},
    "propose": {"expected_version", "run_id"},
    "inspect": {"request_id"},
    "approve": {"request_id", "expected_version", "reason"},
    "deny": {"request_id", "expected_version", "reason"},
    "revoke": {"request_id", "expected_version", "reason"},
    "deliver": {"request_id", "expected_version"},
}
_READ = {"status", "history", "inbox", "inspect"}
_NEEDS_SUBJECT = {"propose", "approve", "deliver"}
_SUBJECT_FIELDS = {"run_id", "workflow_id", "revision", "snapshot_digest", "manifest_digest", "artifacts"}


def _text(value: object) -> bool:
    return (
        type(value) is str and bool(value.strip())
        and not any(0xD800 <= ord(character) <= 0xDFFF for character in value)
        and redact_text(value) == value
    )


def _matches(value: object, pattern: re.Pattern) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def _timestamp(value: object) -> datetime:
    if not _matches(value, _UTC):
        raise ValueError("Expected a UTC timestamp ending in Z.")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("Expected a valid UTC timestamp.") from None


def _iso(now: datetime) -> str:
    return now.isoformat().replace("+00:00", "Z")


def validate_request(request: dict) -> None:
    """Validate request shape before the host resolves a managed subject."""
    _validate_request(request, _DESTINATIONS)


def _validate_request(request: dict, destinations: Mapping[str, str]) -> None:
    if type(request) is not dict:
        raise ValueError("Invalid approval request.")
    op, action = request.get("op"), request.get("action")
    if type(op) is not str or op not in _FIELDS or type(action) is not str or action not in destinations:
        raise ValueError("Invalid approval request.")
    fields = _FIELDS[op] | {"op", "action"}
    if op == "configure" and request.get("mode") == "conditional":
        fields.add("workflow_id")
    if request.keys() != fields:
        raise ValueError("Invalid approval request fields.")
    for key in fields & {"expected_version", "target_version"}:
        if type(request[key]) is not int or request[key] < 0:
            raise ValueError("Invalid approval version.")
    if "reason" in fields and (not _text(request["reason"]) or len(request["reason"]) > 240):
        raise ValueError("Invalid approval reason.")
    if "request_id" in fields and not _matches(request["request_id"], _REQUEST_ID):
        raise ValueError("Invalid approval request ID.")
    for key in fields & {"run_id", "workflow_id"}:
        if not _text(request[key]):
            raise ValueError("Invalid managed run or workflow ID.")
    if op == "configure":
        if type(request["mode"]) is not str or request["mode"] not in MODES:
            raise ValueError("Invalid approval mode.")
        if type(request["limit"]) is not int or not 1 <= request["limit"] <= 100:
            raise ValueError("Invalid approval delivery limit.")
        _timestamp(request["expires_at"])


def _validate_subject(op: str, subject: dict | None) -> None:
    if op not in _NEEDS_SUBJECT:
        if subject is not None:
            raise ValueError("Unexpected managed action subject.")
        return
    if (
        type(subject) is not dict or subject.keys() != _SUBJECT_FIELDS
        or not _text(subject["run_id"]) or not _text(subject["workflow_id"])
        or type(subject["revision"]) is not int or subject["revision"] < 1
        or not _matches(subject["snapshot_digest"], _DIGEST)
        or not _matches(subject["manifest_digest"], _DIGEST)
        or type(subject["artifacts"]) is not list or not subject["artifacts"]
        or not all(_matches(digest, _DIGEST) for digest in subject["artifacts"])
        or subject["artifacts"] != sorted(set(subject["artifacts"]))
    ):
        raise ValueError("Invalid managed action subject.")


@dataclass(frozen=True)
class _Policy:
    mode: str
    expires: datetime | None = None
    limit: int = 0
    workflow_id: str | None = None


@dataclass
class _Action:
    action: str
    scope_digest: str
    destination: str
    version: int = 0
    policy_version: int = 0
    paused: bool = False
    policies: dict[int, _Policy] = field(default_factory=lambda: {0: _Policy("simulation")})
    used: dict[int, int] = field(default_factory=dict)
    requests: dict[str, dict] = field(default_factory=dict)
    outstanding: dict[str, str] = field(default_factory=dict)
    inbox: dict[str, dict] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    last_event: datetime | None = None

    @property
    def policy(self) -> _Policy:
        return self.policies[self.policy_version]

    @property
    def remaining(self) -> int:
        return self.policy.limit - self.used.get(self.policy_version, 0)

    def expired(self, now: datetime) -> bool:
        return self.policy.expires is not None and now >= self.policy.expires

    def status(self, now: datetime) -> dict:
        policy = self.policy
        result = {
            "mode": policy.mode, "version": self.version, "paused": self.paused,
            "remaining": self.remaining, "expired": self.expired(now),
            "expires_at": _iso(policy.expires) if policy.expires is not None else None,
            "configured_version": self.policy_version,
        }
        if policy.workflow_id is not None:
            result["workflow_id"] = policy.workflow_id
        return result

    def change_policy(self, request: dict, now: datetime) -> dict:
        op = request["op"]
        current_mode = MODES.index(self.policy.mode)
        if op == "configure":
            if self.paused:
                raise ValueError("Restore the paused action before configuring it.")
            mode = request["mode"]
            if MODES.index(mode) > current_mode + 1:
                raise ValueError("Advance the approval mode one level at a time.")
            expires = _timestamp(request["expires_at"])
            if not timedelta(0) < expires - now <= timedelta(hours=24):
                raise ValueError("Approval configuration must expire within 24 hours.")
            self.policy_version = self.version + 1
            self.policies[self.policy_version] = _Policy(mode, expires, request["limit"], request.get("workflow_id"))
        elif op == "pause":
            if self.paused:
                raise ValueError("The action is already paused.")
            self.paused = True
        else:
            if not self.paused:
                raise ValueError("Pause the action before restoring a configuration.")
            target = request["target_version"]
            policy = self.policies.get(target)
            if policy is None or (policy.expires is not None and now >= policy.expires):
                raise ValueError("Restore requires an unexpired configured version.")
            if MODES.index(policy.mode) > current_mode:
                raise ValueError("Restore cannot promote the approval mode.")
            self.policy_version = target
            self.paused = False
        self.version += 1
        return self.status(now)

    def require_active(self, now: datetime) -> None:
        if self.paused:
            raise ValueError("The action is paused.")
        if self.expired(now):
            raise ValueError("The approval configuration has expired.")

    def require_capacity(self) -> None:
        if self.remaining == 0:
            raise ValueError("The approval delivery limit is exhausted.")

    def propose(self, request: dict, subject: dict, now: datetime) -> tuple[dict, bool]:
        self.require_active(now)
        run_id = request["run_id"]
        if run_id != subject["run_id"]:
            raise ValueError("Managed action subject does not match the request.")
        result = {"subject": subject, "version": self.version, "destination": self.destination}
        mode = self.policy.mode
        if mode == "simulation":
            return {**result, "status": "simulated"}, False
        if mode == "observation":
            return {**result, "status": "observed"}, True
        if run_id in self.inbox or run_id in self.outstanding:
            raise ValueError("The action has a delivery or outstanding request for this run.")
        self.require_capacity()
        auto = mode == "bounded" or (mode == "conditional" and self.policy.workflow_id == subject["workflow_id"])
        identity = [self.scope_digest, self.action, len(self.events), _iso(now), subject]
        encoded = json.dumps(identity, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        request_id = hashlib.sha256(encoded).hexdigest()[:32]
        if request_id in self.requests:
            raise ValueError("Approval request ID is already in use.")
        record = {**result, "status": "authorized" if auto else "pending", "request_id": request_id}
        self.requests[request_id] = record
        self.outstanding[run_id] = request_id
        return record, True

    def decision(self, op: str, record: dict, subject: dict | None, now: datetime) -> tuple[dict, bool]:
        run_id = record["subject"]["run_id"]
        status = record["status"]
        # Let the operator clear obsolete requests using the current action version.
        if op == "deny" and status == "pending":
            record["status"] = "denied"
            del self.outstanding[run_id]
        elif op == "revoke" and status in ("pending", "authorized"):
            record["status"] = "revoked"
            del self.outstanding[run_id]
        elif op in ("approve", "deliver"):
            return self.authorize_or_deliver(op, record, subject, now)
        else:
            raise ValueError("The approval request is ineligible for this decision.")
        return record, True

    def authorize_or_deliver(self, op: str, record: dict, subject: dict, now: datetime) -> tuple[dict, bool]:
        self.require_active(now)
        if self.version != record["version"]:
            raise ValueError("The approval request belongs to an obsolete version.")
        if subject != record["subject"]:
            raise ValueError("The managed action subject has changed.")
        status = record["status"]
        if op == "approve" and status == "pending":
            self.require_capacity()
            record["status"] = "authorized"
            return record, True
        if op != "deliver" or status not in ("authorized", "delivered"):
            raise ValueError("The approval request is ineligible for this decision.")
        if status == "delivered":
            return record, False
        run_id = subject["run_id"]
        self.require_capacity()
        if run_id in self.inbox:
            raise ValueError("The action was already delivered for this run.")
        record.update(status="delivered", item_id=record["request_id"], delivered_at=_iso(now))
        self.inbox[run_id] = dict(record, action=self.action)
        self.used[self.policy_version] = self.used.get(self.policy_version, 0) + 1
        del self.outstanding[run_id]
        return record, True

    def execute(self, request: dict, subject: dict | None, now: datetime) -> tuple[dict, bool]:
        if self.last_event is not None and now < self.last_event:
            raise ValueError("Approval timestamps must be chronological.")
        op = request["op"]
        if op == "status":
            return self.status(now), False
        if op == "history":
            return {"events": self.events}, False
        if op == "inbox":
            return {"items": list(self.inbox.values())}, False
        if op not in _READ and request["expected_version"] != self.version:
            raise ValueError("The approval version is stale.")
        if op in ("configure", "pause", "restore"):
            return self.change_policy(request, now), True
        if op == "propose":
            return self.propose(request, subject, now)
        record = self.requests.get(request["request_id"])
        if record is None:
            raise ValueError("Unknown approval request.")
        if op == "inspect":
            return {
                **record, "current": record["version"] == self.version and not self.paused and not self.expired(now),
            }, False
        return self.decision(op, record, subject, now)

    def audit(self, request: dict, result: dict, now: datetime) -> None:
        event = {
            **request, **result, "version": self.version, "actor": _ACTOR,
            "at": _iso(now), "destination": self.destination,
        }
        if "request_id" in result:
            event["request_version"] = result["version"]
        self.events.append(event)
        self.last_event = now


def _replay(state: dict, scope_digest: str, destinations: Mapping[str, str]) -> dict[str, _Action]:
    actions = {
        action: _Action(action, scope_digest, destination)
        for action, destination in destinations.items()
    }
    if type(state) is not dict:
        raise ValueError("Invalid approval state.")
    if not state:
        return actions
    if (
        state.keys() != {"scope_digest", "actions"} or state["scope_digest"] != scope_digest
        or type(state["actions"]) is not dict or not state["actions"]
        or not state["actions"].keys() <= actions.keys()
    ):
        raise ValueError("Invalid approval state.")
    try:
        for action, journal in state["actions"].items():
            if type(journal) is not list or not journal:
                raise ValueError
            board = actions[action]
            for entry in journal:
                if type(entry) is not dict or entry.keys() != {"at", "request", "subject"}:
                    raise ValueError
                request, subject = entry["request"], entry["subject"]
                _validate_request(request, destinations)
                if request["action"] != action or request["op"] in _READ:
                    raise ValueError
                _validate_subject(request["op"], subject)
                at = _timestamp(entry["at"])
                result, persist = board.execute(request, subject, at)
                if not persist:
                    raise ValueError
                board.audit(request, result, at)
    except ValueError:
        raise ValueError("Invalid approval state.") from None
    return actions


def apply(
    state: dict, request: dict, subject: dict | None, now: datetime, *, scope_digest: str = _OFFLINE_SCOPE,
) -> dict:
    """Apply a trusted operator command to a JSON journal, committing only on success."""
    return _apply(state, request, subject, now, scope_digest=scope_digest, destinations=_DESTINATIONS)


def _apply(
    state: dict, request: dict, subject: dict | None, now: datetime, *,
    scope_digest: str, destinations: Mapping[str, str],
) -> dict:
    _validate_request(request, destinations)
    _validate_subject(request["op"], subject)
    if type(now) is not datetime or now.utcoffset() != timedelta(0):
        raise ValueError("Approval requires an aware UTC clock.")
    if not _matches(scope_digest, _DIGEST):
        raise ValueError("Invalid approval scope.")
    board = _replay(state, scope_digest, destinations)[request["action"]]
    result, persist = board.execute(request, subject, now)
    if persist:
        entry = {"at": _iso(now), "request": deepcopy(request), "subject": deepcopy(subject)}
        if state:
            state["actions"].setdefault(board.action, []).append(entry)
        else:
            state.update(scope_digest=scope_digest, actions={board.action: [entry]})
    return deepcopy(result)
