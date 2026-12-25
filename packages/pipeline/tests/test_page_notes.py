"""Tests for page_notes using tmp_path only."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline.page_notes import create_note, accept_note, handle


def test_create_writes_matching(tmp_path):
    proposals = tmp_path / "proposals"
    proposals.mkdir()
    path, pid = create_note("Test Title", "Test body content.", proposals)
    assert Path(path).exists()
    content = Path(path).read_text(encoding="utf-8")
    assert "Test Title" in content or "test-title" in content
    assert "Test body content." in content


def test_accept_copies_and_leaves_source(tmp_path):
    proposals = tmp_path / "proposals"
    knowledge = tmp_path / "knowledge"
    proposals.mkdir()
    knowledge.mkdir()
    path, pid = create_note("Accept Test", "Body for accept.", proposals)
    dest = accept_note(pid, proposals, knowledge)
    assert dest.exists()
    assert (proposals / f"{pid}.md").exists()
    assert dest.read_bytes() == (proposals / f"{pid}.md").read_bytes()


def test_accept_from_closedloop_write(tmp_path):
    from closedloop.closedloop import write_proposal, ProductionFailure
    proposals = tmp_path / "proposals"
    knowledge = tmp_path / "knowledge"
    proposals.mkdir()
    failure = ProductionFailure("t1", "a1", "err", "2026-01-01")
    prop_path = write_proposal(failure, proposals)
    note_id = prop_path.stem
    dest = accept_note(note_id, proposals, knowledge)
    assert dest.exists()
    assert (proposals / f"{note_id}.md").exists()


def test_bad_id_and_missing(tmp_path):
    proposals = tmp_path / "proposals"
    knowledge = tmp_path / "knowledge"
    proposals.mkdir()
    knowledge.mkdir()
    with pytest.raises(ValueError):
        accept_note("../bad", proposals, knowledge)
    with pytest.raises(FileNotFoundError):
        accept_note("nonexistent123", proposals, knowledge)


def test_refresh_called_once_on_success(tmp_path):
    proposals = tmp_path / "proposals"
    knowledge = tmp_path / "knowledge"
    proposals.mkdir()
    knowledge.mkdir()
    calls = []
    def refresh():
        calls.append(1)
    res = handle({"action": "create", "title": "R", "body": "B"}, proposals_dir=proposals, knowledge_dir=knowledge, refresh=refresh)
    assert res["ok"]
    assert len(calls) == 1
    res2 = handle({"action": "accept", "id": res["id"]}, proposals_dir=proposals, knowledge_dir=knowledge, refresh=refresh)
    assert res2["ok"]
    assert len(calls) == 2
    res3 = handle({"action": "create", "title": "", "body": ""}, proposals_dir=proposals, knowledge_dir=knowledge, refresh=refresh)
    assert not res3["ok"]
    assert len(calls) == 2
