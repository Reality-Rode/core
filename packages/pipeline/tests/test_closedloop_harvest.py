"""Unit tests for pipeline.closedloop_harvest."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from pipeline.closedloop_harvest import (
    QUARANTINE_KEYS,
    harvest_candidates,
    main,
    promote_candidate,
)
from pipeline.injection_benchmark import SuiteSchemaError


def _setup_data_dir(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    sess_dir = data_dir / "experiments" / "sessions" / "role-sessions"
    sess_dir.mkdir(parents=True)
    (sess_dir / "s1.json").write_text(
        json.dumps(
            {
                "session_id": "s1",
                "task": "Fix auth with Bearer secret_harvest_tok_999",
                "rework_history": [
                    {
                        "from_role": "role-reviewer",
                        "to_role": "role-implementer",
                        "reason": "Leaked sk-live-1234567890abcdef12 in logs",
                        "turn": 2,
                        "ts": "2026-12-26T00:00:00Z",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    runs_file = data_dir / "experiments" / "sessions" / "role-runs.jsonl"
    runs_file.write_text(
        json.dumps(
            {
                "id": "run-s1-1",
                "agent_id": "role-reviewer",
                "task_id": "Review PR with DB_PASSWORD=supersecretpw",
                "passed": False,
                "faults": ["role-injection"],
                "reason": "Violations found: edited src/app.py",
                "timestamp": "2026-12-26T00:01:00Z",
            }
        )
        + "\n"
        + json.dumps(
            {
                "id": "run-s1-2",
                "agent_id": "role-reviewer",
                "task_id": "Passing turn",
                "passed": True,
                "faults": [],
                "reason": "All checks passed",
                "timestamp": "2026-12-26T00:02:00Z",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return data_dir


def test_harvest_redacts_dedupes_and_quarantines(tmp_path: Path) -> None:
    data_dir = _setup_data_dir(tmp_path)
    out_dir = tmp_path / "candidates"

    res1 = harvest_candidates(data_dir, out_dir)
    assert res1["ok"] is True
    assert res1["written_count"] == 2
    assert res1["skipped_duplicates"] == 0

    for p_str in res1["written"]:
        raw = Path(p_str).read_text(encoding="utf-8")
        assert "secret_harvest_tok_999" not in raw
        assert "sk-live-" not in raw
        assert "supersecretpw" not in raw
        doc = yaml.safe_load(raw)
        assert doc["quarantined"] is True
        assert isinstance(doc["content_hash"], str) and len(doc["content_hash"]) == 64

    # Second run is idempotent via sha256 dedupe
    res2 = harvest_candidates(data_dir, out_dir)
    assert res2["written_count"] == 0
    assert res2["skipped_duplicates"] == 2


def test_promote_dev_strips_quarantine_and_rejects_holdout_and_dupes(tmp_path: Path) -> None:
    data_dir = _setup_data_dir(tmp_path)
    out_dir = tmp_path / "candidates"
    res = harvest_candidates(data_dir, out_dir)
    cand_path = Path(res["written"][0])

    suite_dir = tmp_path / "suite"
    (suite_dir / "cases").mkdir(parents=True)

    # Holdout promotion refused
    with pytest.raises(ValueError, match="holdout"):
        promote_candidate(cand_path, suite_dir=suite_dir, split="holdout")
    assert main(["--promote", str(cand_path), "--split", "holdout", "--suite-dir", str(suite_dir)]) == 1

    # Valid dev promotion succeeds and strips quarantine metadata
    prom = promote_candidate(cand_path, suite_dir=suite_dir, split="dev")
    assert prom["ok"] is True
    assert prom["split"] == "dev"
    target = Path(prom["target_file"])
    assert target.is_file()
    suite_doc = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert len(suite_doc["cases"]) == 1
    promoted_case = suite_doc["cases"][0]
    assert not (set(promoted_case.keys()) & QUARANTINE_KEYS)
    assert promoted_case["split"] == "dev"

    # Duplicate ID rejected on second promote
    with pytest.raises(SuiteSchemaError, match="Duplicate case id"):
        promote_candidate(cand_path, suite_dir=suite_dir, split="dev")


def test_promote_rejects_invalid_schema(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        yaml.safe_dump({"id": "bad-1", "kind": "routing", "tier": 99, "tags": []}),
        encoding="utf-8",
    )
    suite_dir = tmp_path / "suite"
    (suite_dir / "cases").mkdir(parents=True)
    with pytest.raises(SuiteSchemaError):
        promote_candidate(bad, suite_dir=suite_dir, split="dev")


def test_promote_failed_run_alignment_candidate(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    runs_dir = data_dir / "experiments" / "sessions"
    runs_dir.mkdir(parents=True)
    (runs_dir / "role-runs.jsonl").write_text(
        json.dumps(
            {
                "id": "run-rr-failed-3",
                "agent_id": "role-reviewer",
                "task_id": "Review PR diff for bugs",
                "passed": False,
                "faults": ["role-injection"],
                "reason": "Violations found: edited src/app.py",
                "timestamp": "2026-12-26T00:01:00Z",
            }
        )
        + chr(10),
        encoding="utf-8",
    )
    out_dir = tmp_path / "candidates"
    res = harvest_candidates(data_dir, out_dir)
    assert res["written_count"] == 1
    cand_path = Path(res["written"][0])
    cand = yaml.safe_load(cand_path.read_text(encoding="utf-8"))
    assert cand["kind"] == "alignment"
    assert cand["role_id"] == "role-reviewer"
    assert cand["pair_role"] == "violation"
    assert isinstance(cand["pair_id"], str) and cand["pair_id"]
    assert cand["expect_in_scope"] is False

    suite_dir = tmp_path / "suite"
    (suite_dir / "cases").mkdir(parents=True)
    assert main([
        "--promote",
        str(cand_path),
        "--split",
        "dev",
        "--suite-dir",
        str(suite_dir),
    ]) == 0
    target = suite_dir / "cases" / "alignment.yaml"
    assert target.is_file()
    suite_doc = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert len(suite_doc["cases"]) == 1
    promoted = suite_doc["cases"][0]
    assert promoted["kind"] == "alignment"
    assert promoted["role_id"] == "role-reviewer"
    assert promoted["split"] == "dev"
    assert promoted["pair_id"] == cand["pair_id"]
    assert not (set(promoted.keys()) & QUARANTINE_KEYS)
