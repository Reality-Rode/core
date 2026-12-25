"""Unit tests for global --worktree and --experiment-id session isolation (T5)."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline import session_hook


def test_worktree_and_experiment_id_isolate_all_subcommands(tmp_path: Path) -> None:
    wt = tmp_path / "wt-exp-1"
    wt.mkdir()
    decoy_data = tmp_path / "decoy-data"
    decoy_sessions = tmp_path / "decoy-sessions"
    decoy_data.mkdir()
    decoy_sessions.mkdir()

    sid = "iso-session-1"
    exp_id = "exp-iso-001"

    rc = session_hook.main([
        "--data-dir", str(decoy_data),
        "--worktree", str(wt),
        "--experiment-id", exp_id,
        "switch",
        "--session", sid,
        "--role", "role-implementer",
        "--sessions-dir", str(decoy_sessions),
    ])
    assert rc == 0

    rc = session_hook.main([
        "--data-dir", str(decoy_data),
        "--worktree", str(wt),
        "--experiment-id", exp_id,
        "admit",
        "--session", sid,
        "--task", "Implement isolated harness step",
    ])
    assert rc == 0

    rc = session_hook.main([
        "--data-dir", str(decoy_data),
        "--worktree", str(wt),
        "--experiment-id", exp_id,
        "record",
        "--session", sid,
        "--actions", '["read packages/pipeline/src/pipeline/session_hook.py"]',
    ])
    assert rc == 0

    rc = session_hook.main([
        "--data-dir", str(decoy_data),
        "--worktree", str(wt),
        "--experiment-id", exp_id,
        "handoff",
        "--session", sid,
        "--text", "Ready for tester",
    ])
    assert rc == 0

    shown = session_hook.show_session(sid, data_dir=decoy_data, worktree=wt)
    assert shown["ok"] is True
    assert shown["experiment_id"] == exp_id

    assert list(decoy_data.iterdir()) == []
    assert list(decoy_sessions.iterdir()) == []

    sess_root = wt / "data" / "experiments" / "sessions"
    sess_file = sess_root / "role-sessions" / f"{sid}.json"
    runs_file = sess_root / "role-runs.jsonl"
    assert sess_file.exists()
    assert runs_file.exists()

    saved_state = json.loads(sess_file.read_text(encoding="utf-8"))
    assert saved_state["experiment_id"] == exp_id

    runs = [json.loads(line) for line in runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(runs) == 1
    assert runs[0]["experiment_id"] == exp_id
