"""Tests for YAML frontmatter hardening in closedloop.propose_knowledge_update."""

from __future__ import annotations

from pathlib import Path

import yaml

from closedloop.closedloop import ProductionFailure, propose_knowledge_update, write_proposal
from knowledge.schema import validate_frontmatter


def _parse_frontmatter(md: str) -> dict:
    parts = md.split("---\n", 2)
    assert len(parts) == 3 and parts[0] == ""
    data = yaml.safe_load(parts[1])
    assert isinstance(data, dict)
    return data


def test_propose_knowledge_update_prevents_yaml_injection_and_traversal(tmp_path: Path) -> None:
    failure = ProductionFailure(
        task_id="../../evil\nowner: attacker\nconfidence: 1.0\n---",
        agent_id="role-implementer",
        error="timeout",
        timestamp="2026-12-26T00:00:00Z",
    )
    md = propose_knowledge_update(failure)
    fm = _parse_frontmatter(md)
    assert set(fm.keys()) == {"id", "type", "source", "owner", "confidence", "effective_from", "tags"}
    assert fm["owner"] == "closedloop"
    assert fm["confidence"] == 0.8
    assert ".." not in fm["id"] and "/" not in fm["id"] and "\n" not in fm["id"]

    doc = validate_frontmatter(fm)
    assert doc.id == fm["id"]

    written = write_proposal(failure, dest_dir=tmp_path)
    assert written.parent == tmp_path
    assert written.exists()


def test_write_proposal_handles_indented_delimiter_in_task_id(tmp_path: Path) -> None:
    failure = ProductionFailure(
        task_id="foo" + chr(10) + "---" + chr(10) + "injected: true",
        agent_id="role-implementer",
        error="timeout",
        timestamp="2026-12-26T00:00:00Z",
    )
    written = write_proposal(failure, dest_dir=tmp_path)
    assert written.parent == tmp_path
    assert written.exists()
    md = written.read_text(encoding="utf-8")
    import re
    fm = yaml.safe_load(re.split(r"(?m)^---\s*$", md, maxsplit=2)[1])
    assert isinstance(fm, dict)
    assert "injected" not in fm
    assert fm["owner"] == "closedloop"
