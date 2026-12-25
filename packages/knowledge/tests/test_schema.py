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
