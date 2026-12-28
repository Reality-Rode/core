"""Validate a sanitized one-step project snapshot for an offline trial."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .portability_adapters import PortabilityAdapter, _serialize


_FIELDS = {
    "domain", "owner", "project", "revision", "verifier", "expected",
    "initial", "request", "refused", "transitions",
}
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_REVISION = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")
_MAX_TRANSITIONS = 32


@dataclass(frozen=True)
class Project:
    domain: str
    owner: str
    project: str
    revision: str
    verifier: str
    initial: str
    expected: str
    adapter: PortabilityAdapter


def _slug(value: object) -> str:
    if type(value) is not str or not _SLUG.fullmatch(value):
        raise ValueError("Invalid project snapshot token")
    return value


def parse_project(data: object) -> Project:
    """Build a local adapter with independently pinned readback evidence."""
    if type(data) is not dict or data.keys() != _FIELDS:
        raise ValueError("Invalid project snapshot fields")

    domain = _slug(data["domain"])
    if domain not in ("scene", "non-code"):
        raise ValueError("Invalid project snapshot domain")
    owner = _slug(data["owner"])
    project = _slug(data["project"])
    revision = data["revision"]
    if type(revision) is not str or not _REVISION.fullmatch(revision):
        raise ValueError("Invalid project snapshot revision")
    verifier = _slug(data["verifier"])
    expected = _slug(data["expected"])
    initial = _slug(data["initial"])
    if expected == initial:
        raise ValueError("Expected project state must differ from initial state")

    request = _slug(data["request"])
    refused = _slug(data["refused"])
    source_transitions = data["transitions"]
    if type(source_transitions) is not dict or len(source_transitions) > _MAX_TRANSITIONS:
        raise ValueError("Invalid project snapshot transitions")
    transitions = {_slug(action): _slug(state) for action, state in source_transitions.items()}
    if request not in transitions or refused in transitions:
        raise ValueError("Invalid project snapshot request or refusal")

    binding = {"domain": domain, "owner": owner, "project": project, "revision": revision}
    candidate = {**binding, "action": request}

    def effect(payload: dict[str, object]) -> dict[str, object] | None:
        if payload.keys() != candidate.keys() or any(payload[key] != value for key, value in binding.items()):
            return None
        action = payload["action"]
        if isinstance(action, str) and action in transitions:
            return {"changes": [transitions[action]]}
        return None

    adapter = PortabilityAdapter(
        candidate=_serialize(candidate),
        invalid=_serialize({**binding, "action": refused}),
        _name=":".join((domain, owner, project, revision)),
        _effect_items="changes",
        _expected_effect=_serialize({"changes": [expected]}),
        _domain_effect=effect,
    )
    return Project(domain, owner, project, revision, verifier, initial, expected, adapter)
