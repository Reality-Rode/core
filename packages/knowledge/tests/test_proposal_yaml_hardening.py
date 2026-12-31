"""Tests for YAML frontmatter hardening in knowledge.mcp_server._write_proposal."""

from __future__ import annotations

from pathlib import Path

import yaml

from knowledge.mcp_server import _write_proposal
from knowledge.schema import validate_frontmatter


def _parse_frontmatter(md: str) -> dict:
    parts = md.split("---\n", 2)
    assert len(parts) == 3 and parts[0] == ""
    data = yaml.safe_load(parts[1])
    assert isinstance(data, dict)
    return data


def test_write_proposal_prevents_yaml_key_injection(tmp_path: Path) -> None:
    path_str, pid = _write_proposal(
        title="../escape\npriority: critical\n---",
        body="Body text",
        model="gpt\nowner: attacker\nconfidence: 1.0",
        task_id="t1\nforbidden: [all]\n---",
        dest=tmp_path,
    )
    out_path = Path(path_str)
    assert out_path.parent == tmp_path
    assert ".." not in pid and "/" not in pid and "\n" not in pid

    fm = _parse_frontmatter(out_path.read_text(encoding="utf-8"))
    assert set(fm.keys()) == {"id", "type", "title", "source", "owner", "confidence", "effective_from", "tags"}
    assert fm["title"] == "../escape priority: critical -"
    assert fm["owner"] == "unknown"
    assert fm["confidence"] == 0.4
    assert "priority" not in fm
    assert "forbidden" not in fm

    doc = validate_frontmatter(fm)
    assert doc.id == pid
    assert any("t1\nforbidden:" in t for t in doc.tags)
