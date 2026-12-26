"""Schema validation tests."""
import pytest
from datetime import date

from knowledge.schema import validate_frontmatter, KnowledgeDoc


def test_valid_doc():
    fm = {
        "id": "test-1",
        "type": "fact",
        "source": "test",
        "owner": "me",
        "confidence": 0.8,
        "effective_from": "2026-01-01",
    }
    doc = validate_frontmatter(fm)
    assert doc.id == "test-1"
    assert doc.confidence == 0.8


def test_invalid_confidence():
    fm = {"id": "bad", "type": "fact", "source": "s", "owner": "o", "confidence": 1.5, "effective_from": "2026-01-01"}
    with pytest.raises(Exception):
        validate_frontmatter(fm)


def test_supersedes_dates():
    fm = {
        "id": "d2",
        "type": "policy",
        "source": "s",
        "owner": "o",
        "confidence": 0.7,
        "effective_from": "2026-02-01",
        "effective_to": "2026-01-01",
    }
    with pytest.raises(Exception):
        validate_frontmatter(fm)


def test_workflow_and_routing_fields():
    fm = {
        "id": "wf-custom",
        "type": "workflow",
        "source": "internal",
        "owner": "team",
        "confidence": 0.9,
        "effective_from": "2026-01-01",
        "steps": ["role-planner", "role-implementer", "role-reviewer"],
        "rework_roles": ["role-reviewer"],
        "rework_target": "role-implementer",
        "on_complete": {"hook": "pr-changelist", "changelist": "CHANGELIST.md"},
    }
    doc = validate_frontmatter(fm)
    assert doc.steps == ["role-planner", "role-implementer", "role-reviewer"]
    assert doc.rework_roles == ["role-reviewer"]
    assert doc.rework_target == "role-implementer"
    assert doc.on_complete == {"hook": "pr-changelist", "changelist": "CHANGELIST.md"}

    role_doc = validate_frontmatter(
        {
            "id": "role-docs",
            "type": "role",
            "source": "internal",
            "owner": "team",
            "confidence": 0.9,
            "effective_from": "2026-01-01",
            "routing_keywords": ["documentation", "readme"],
        }
    )
    assert role_doc.routing_keywords == ["documentation", "readme"]


def test_invalid_steps_rejected():
    for bad_steps in [[""], ["Role_Bad"], ["has space"]]:
        fm = {
            "id": "wf-bad",
            "type": "workflow",
            "source": "internal",
            "owner": "team",
            "confidence": 0.9,
            "effective_from": "2026-01-01",
            "steps": bad_steps,
        }
        with pytest.raises(Exception):
            validate_frontmatter(fm)


def test_invalid_rework_target_not_in_steps():
    fm = {
        "id": "wf-bad-rework",
        "type": "workflow",
        "source": "internal",
        "owner": "team",
        "confidence": 0.9,
        "effective_from": "2026-01-01",
        "steps": ["role-planner", "role-reviewer"],
        "rework_target": "role-implementer",
    }
    with pytest.raises(Exception):
        validate_frontmatter(fm)
