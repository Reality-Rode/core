"""Tests for export-time redaction in export_ui and dashboard_export."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline import export_ui as export_ui_mod
from pipeline.dashboard_export import sanitize_span


def test_sanitize_span_redacts_secrets() -> None:
    sp = sanitize_span(
        {
            "event": "span_end",
            "name": "call with Bearer eyJhbGciOiJIUzI1NiJ9.abcdef",
            "span_id": "sp-sk-proj-1234567890abcdef12",
            "injected_ids": ["policy-secrets", "API_KEY=supersecret999"],
        }
    )
    assert "eyJhbGci" not in sp["name"]
    assert "Bearer [REDACTED]" in sp["name"]
    assert "sk-proj-" not in sp["span_id"]
    assert "supersecret999" not in " ".join(sp["injected_ids"])


def test_export_ui_redacts_traces_and_evals(tmp_path: Path, monkeypatch) -> None:
    fake_root = tmp_path / "repo"
    kdir = fake_root / "knowledge"
    kdir.mkdir(parents=True)
    # Minimal valid knowledge doc
    (kdir / "policy-auth.md").write_text(
        "---\nid: policy-auth\ntype: policy\nsource: internal\nowner: system\n"
        "confidence: 0.9\neffective_from: 2026-01-01\ntags: [auth]\n---\nUse OAuth2.\n",
        encoding="utf-8",
    )

    # Runtime trace with secret
    traces_dir = fake_root / "traces"
    traces_dir.mkdir(parents=True)
    (traces_dir / "policy-spans.jsonl").write_text(
        json.dumps(
            {
                "event": "trace_start",
                "trace_id": "case-sec-1",
                "name": "trace with AKIAIOSFODNN7EXAMPLE",
                "start_time": 1700000000.0,
            }
        )
        + "\n"
        + json.dumps(
            {
                "event": "span_end",
                "trace_id": "case-sec-1",
                "span_id": "sp1",
                "name": "span with ghp_1234567890abcdefghij123456",
                "start_time": 1700000000.0,
                "end_time": 1700000001.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Live run with secrets in name, task_id, reason, and spans
    data_dir = fake_root / "data"
    runs_dir = data_dir / "experiments" / "sessions"
    runs_dir.mkdir(parents=True)
    (runs_dir / "role-runs.jsonl").write_text(
        json.dumps(
            {
                "id": "run-sec-1",
                "name": "task Bearer secret_token_abcdef12",
                "agent_id": "role-implementer",
                "task_id": "task sk-live-1234567890abcdef12",
                "passed": False,
                "score": 0.0,
                "faults": ["role-injection"],
                "reason": "failed with DB_PASSWORD=my_secret_pw_99",
                "timestamp": "2026-12-26T00:00:00Z",
                "spans": [
                    {
                        "event": "span_end",
                        "span_id": "run-sec-1-pack",
                        "name": "span -----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----",
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(export_ui_mod, "_find_core_root", lambda: fake_root)
    monkeypatch.setattr(export_ui_mod, "role_injection_records", lambda *a, **kw: [])
    monkeypatch.setattr(export_ui_mod, "role_injection_traces", lambda *a, **kw: [])

    out_dir = tmp_path / "out"
    export_ui_mod.export_ui(out_dir, data_dir=data_dir, knowledge_dir=kdir)

    traces_text = (out_dir / "traces.json").read_text(encoding="utf-8")
    evals_text = (out_dir / "evals.json").read_text(encoding="utf-8")
    for secret in [
        "AKIAIOSFODNN7EXAMPLE",
        "ghp_1234567890abcdefghij123456",
        "secret_token_abcdef12",
        "sk-live-1234567890abcdef12",
        "my_secret_pw_99",
        "BEGIN RSA PRIVATE KEY",
    ]:
        assert secret not in traces_text, f"Leaked in traces.json: {secret}"
        assert secret not in evals_text, f"Leaked in evals.json: {secret}"


def test_export_ui_redacts_workflow_task_and_handoff(tmp_path: Path, monkeypatch) -> None:
    fake_root = tmp_path / "repo"
    kdir = fake_root / "knowledge"
    kdir.mkdir(parents=True)
    (kdir / "policy-auth.md").write_text(
        "---" + chr(10) + "id: policy-auth" + chr(10) + "type: policy" + chr(10) + "source: internal" + chr(10)
        + "owner: system" + chr(10) + "confidence: 0.9" + chr(10) + "effective_from: 2026-01-01" + chr(10)
        + "tags: [auth]" + chr(10) + "---" + chr(10) + "Use OAuth2." + chr(10),
        encoding="utf-8",
    )
    data_dir = fake_root / "data"
    sess_dir = data_dir / "role-sessions"
    sess_dir.mkdir(parents=True)
    (sess_dir / "s-secret.json").write_text(
        json.dumps({
            "session_id": "s-secret",
            "task": "deploy with sk-proj-1234567890abcdef12",
            "handoff": "continue with Bearer secret_token_abcdef12",
            "workflow_id": "feature-delivery",
            "step": 2,
            "role_id": "role-implementer",
            "updated_at": "2026-12-26T00:00:00Z",
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(export_ui_mod, "_find_core_root", lambda: fake_root)
    monkeypatch.setattr(export_ui_mod, "role_injection_records", lambda *a, **kw: [])
    monkeypatch.setattr(export_ui_mod, "role_injection_traces", lambda *a, **kw: [])
    out_dir = tmp_path / "out"
    export_ui_mod.export_ui(out_dir, data_dir=data_dir, knowledge_dir=kdir)
    wf = json.loads((out_dir / "workflow.json").read_text(encoding="utf-8"))
    blob = json.dumps(wf)
    assert "sk-proj-1234567890abcdef12" not in blob
    assert "secret_token_abcdef12" not in blob
    assert "[REDACTED]" in str(wf.get("task") or "")
    assert "Bearer [REDACTED]" in str(wf.get("handoff") or "")
    sessions = wf.get("sessions") or []
    assert sessions
    assert "sk-proj-1234567890abcdef12" not in str(sessions[0].get("task") or "")
    assert "[REDACTED]" in str(sessions[0].get("task") or "")
    assert "secret_token_abcdef12" not in str(sessions[0].get("handoff") or "")
    assert "Bearer [REDACTED]" in str(sessions[0].get("handoff") or "")
