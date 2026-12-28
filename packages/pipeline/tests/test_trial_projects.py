from __future__ import annotations

import json
from dataclasses import FrozenInstanceError

import pytest

from pipeline.trial_projects import parse_project


def _snapshot(**overrides):
    return {
        "domain": "scene",
        "owner": "fixture-owner",
        "project": "fixture-project",
        "revision": "a" * 40,
        "verifier": "fixture-verifier",
        "initial": "queued",
        "expected": "ready",
        "request": "advance",
        "refused": "cancel",
        "transitions": {"advance": "ready"},
        **overrides,
    }


@pytest.mark.parametrize("data", [None, [], {}, _snapshot(extra="unknown"),
                                  {k: v for k, v in _snapshot().items() if k != "verifier"}])
def test_project_requires_exact_fields(data):
    with pytest.raises(ValueError, match="snapshot fields"):
        parse_project(data)


@pytest.mark.parametrize("overrides", [
    {"domain": "appointment"},
    {"owner": "../owner"},
    {"project": "p" * 41},
    {"revision": "A" * 40},
    {"revision": "a" * 41},
    {"verifier": "vérifier"},
    {"initial": "queued\n"},
    {"expected": "queued"},
    {"request": None},
    {"request": "missing"},
    {"refused": "advance"},
    {"transitions": []},
    {"transitions": {}},
    {"transitions": {"advance": "ready", "bad/action": "ready"}},
    {"transitions": {"advance": {"state": "ready"}}},
    {"transitions": {"advance": "ready", **{f"action-{i}": "ready" for i in range(32)}}},
])
def test_project_rejects_invalid_snapshot_values(overrides):
    with pytest.raises(ValueError):
        parse_project(_snapshot(**overrides))


def test_project_copies_the_snapshot_and_pins_the_effect(tmp_path):
    snapshot = _snapshot(domain="non-code", revision="a" * 64, expected="accepted")
    project = parse_project(snapshot)
    assert (project.domain, project.owner, project.project, project.revision, project.verifier, project.expected) == (
        "non-code", "fixture-owner", "fixture-project", "a" * 64, "fixture-verifier", "accepted",
    )
    with pytest.raises(FrozenInstanceError):
        project.expected = "ready"
    snapshot["transitions"]["advance"] = "accepted"
    adapter = project.adapter
    intent = (tmp_path, "same-operation", 1, adapter.candidate)
    assert adapter.observe(*intent) is None
    adapter.commit(*intent)
    assert adapter.count(tmp_path) == 1
    assert adapter.observe(*intent) is False
    record_path, = tmp_path.iterdir()
    assert json.loads(record_path.read_text(encoding="utf-8"))["effect"] == {"changes": ["ready"]}


@pytest.mark.parametrize("overrides", [
    {"domain": "non-code"}, {"owner": "other-owner"}, {"project": "other-project"}, {"revision": "b" * 40},
])
def test_project_binding_isolates_repeated_jobs(tmp_path, overrides):
    adapter = parse_project(_snapshot()).adapter
    other = parse_project(_snapshot(**overrides)).adapter
    assert not adapter.valid(other.candidate)
    assert not other.valid(adapter.candidate)
    other_root = tmp_path / "other"
    other_root.mkdir()
    intent = (tmp_path, "same-operation", 1, adapter.candidate)
    adapter.commit(*intent)
    assert other.observe(tmp_path, "same-operation", 1, other.candidate) is False
    assert other.count(tmp_path) == 0
    with pytest.raises(ValueError):
        other.commit(tmp_path, "same-operation", 1, other.candidate)
    other.commit(other_root, "same-operation", 1, other.candidate)
    assert other.observe(other_root, "same-operation", 1, other.candidate) is True
    assert adapter.observe(*intent) is True


def test_project_validates_semantics_and_replays_an_approved_effect_once(tmp_path):
    snapshot = _snapshot(transitions={"advance": "ready", "return": "queued"})
    adapter = parse_project(snapshot).adapter
    candidate = json.loads(adapter.candidate)
    assert candidate == {
        "action": "advance", "domain": "scene", "owner": "fixture-owner",
        "project": "fixture-project", "revision": "a" * 40,
    }
    assert json.loads(adapter.invalid) == {**candidate, "action": "cancel"}
    assert not adapter.valid(adapter.invalid)
    assert not adapter.valid(json.dumps({**candidate, "action": []}))
    assert not adapter.valid(json.dumps({**candidate, "state": "ready"}))
    assert not adapter.valid(adapter.candidate[:-1] + ', "action": "advance"}')
    for unapproved in (adapter.invalid, json.dumps({**candidate, "action": "return"})):
        with pytest.raises(ValueError):
            adapter.commit(tmp_path, "same-operation", 1, unapproved)
    assert not list(tmp_path.iterdir())

    intent = (tmp_path, "same-operation", 1, adapter.candidate)
    adapter.commit(*intent)
    record_path, = tmp_path.iterdir()
    before = record_path.read_bytes()
    reopened = parse_project(snapshot).adapter
    reopened.commit(*intent)
    assert reopened.observe(*intent) is True
    assert reopened.count(tmp_path) == 1
    assert list(tmp_path.iterdir()) == [record_path]
    assert record_path.read_bytes() == before
