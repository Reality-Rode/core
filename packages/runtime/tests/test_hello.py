"""Tests for hello-world agent (stub mode always passes in CI)."""

import json
from pathlib import Path

import pytest

from realityrode_runtime.hello import run_hello_world
from realityrode_runtime.knowledge_tools import consult_knowledge


@pytest.mark.asyncio
async def test_hello_stub(tmp_path):
    # Force traces into tmp_path by monkeypatching inside run (simpler: run and check default, but use tmp for isolation)
    # For this slice we run stub and then verify the spans file exists with expected events
    result = await run_hello_world(use_stub=True)
    assert "stub" in result.lower()
    assert "Hello" in result

    # Assert JSONL was written via the processor
    spans_file = Path("traces/spans.jsonl")
    assert spans_file.exists()
    lines = spans_file.read_text(encoding="utf-8").strip().splitlines()
    events = [json.loads(l) for l in lines if l.strip()]
    names = [e.get("name") for e in events]
    assert "hello_world_run" in names or "agent_run" in names
    assert any(e["event"] in ("span_start", "trace_start") for e in events)
    assert any(e["event"] in ("span_end", "trace_end") for e in events)


def test_consult_knowledge_does_not_crash():
    text = consult_knowledge("auth")
    assert isinstance(text, str)
    assert len(text) > 0


@pytest.mark.asyncio
async def test_hello_auto_stub_no_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = await run_hello_world()
    assert "stub" in result.lower()
