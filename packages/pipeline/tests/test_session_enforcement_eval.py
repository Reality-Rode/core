"""Tests for the session-enforcement dashboard eval row (T4)."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline import role_injection_export
from pipeline.export_ui import export_ui
from pipeline.session_hook import find_core_root

KNOWLEDGE_DIR = find_core_root() / "knowledge"


def test_role_injection_export_includes_session_enforcement_eval() -> None:
    recs = role_injection_export.records(knowledge_dir=KNOWLEDGE_DIR)
    matches = [
        r for r in recs
        if r["task_id"] == "session-enforcement: git check + rework available"
    ]
    assert len(matches) == 1
    row = matches[0]
    assert row["agent_id"] == "session-enforcement"
    assert row["passed"] is True
    assert row["faults"] == []

    trcs = role_injection_export.traces(knowledge_dir=KNOWLEDGE_DIR)
    tmatches = [t for t in trcs if t["id"] == "injector-session-enforcement-git-rework"]
    assert len(tmatches) == 1
    assert tmatches[0]["passed"] is True


def test_export_ui_writes_passing_session_enforcement_eval(tmp_path: Path) -> None:
    export_ui(tmp_path, knowledge_dir=KNOWLEDGE_DIR)
    evals_path = tmp_path / "evals.json"
    assert evals_path.is_file()
    evals = json.loads(evals_path.read_text(encoding="utf-8"))
    matches = [
        e for e in evals
        if e.get("task_id") == "session-enforcement: git check + rework available"
    ]
    assert len(matches) == 1
    assert matches[0]["passed"] is True
    assert matches[0]["agent_id"] == "session-enforcement"
