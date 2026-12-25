"""Tests for real stdio MCP and SDK span emission."""

import asyncio
from pathlib import Path

import pytest

from realityrode_runtime.mcp_client import consult_mcp
from realityrode_runtime.tracing import emit_case_spans


def test_emit_case_spans_writes_knowledge_consult(tmp_path: Path) -> None:
    out = tmp_path / "spans.jsonl"
    emit_case_spans("case-123", "test task", out)
    content = out.read_text(encoding="utf-8")
    assert "knowledge_consult" in content


def test_consult_mcp_returns_nonempty() -> None:
    result = consult_mcp("auth")
    assert isinstance(result, str)
    assert len(result) > 0
