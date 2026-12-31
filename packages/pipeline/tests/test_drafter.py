"""Unit tests for swappable agent drafter backends (pipeline.drafter)."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from pipeline.drafter import (
    CLIDrafterAdapter,
    DraftProposal,
    MockDrafterAdapter,
    OpenAICompatibleDrafterAdapter,
    WebhookDrafterAdapter,
    list_providers,
    main as drafter_main,
)


def test_mock_drafter_draft_and_refine_validates_schema() -> None:
    adapter = MockDrafterAdapter()
    draft = adapter.draft({"kind": "role", "target_id": "role-docs", "prompt": "Write release docs"})
    assert isinstance(draft, DraftProposal)
    assert draft.kind == "role"
    assert draft.target_id == "role-docs"
    assert draft.eval_yaml is not None and "starter-in-scope" in draft.eval_yaml

    refined = adapter.refine(draft.model_dump(), "Add changelog check", {})
    assert "Add changelog check" in refined.artifact_markdown


def test_providers_never_expose_secret_values(tmp_path: Path, monkeypatch) -> None:
    secret = "sk-proj-supersecretvalue1234567890"
    monkeypatch.setenv("TEST_DRAFTER_SECRET", secret)
    monkeypatch.setenv("RR_DRAFTER_OPENAI_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("RR_DRAFTER_OPENAI_MODEL", "gpt-test")
    monkeypatch.setenv("RR_DRAFTER_OPENAI_API_KEY_ENV", "TEST_DRAFTER_SECRET")

    providers = list_providers(tmp_path / "knowledge")
    raw = json.dumps(providers)
    assert secret not in raw
    openai_row = next(p for p in providers if p["id"] == "openai")
    assert openai_row["available"] is True
    assert openai_row["api_key_env"] == "TEST_DRAFTER_SECRET"


def test_webhook_blocks_metadata_ips_and_enforces_allowlist() -> None:
    with pytest.raises(ValueError, match="metadata"):
        WebhookDrafterAdapter("wh", "http://169.254.169.254/latest/meta-data")
    with pytest.raises(ValueError, match="metadata"):
        WebhookDrafterAdapter("wh", "http://[fd00:ec2::254]/latest")
    with pytest.raises(ValueError, match="scheme"):
        WebhookDrafterAdapter("wh", "file:///etc/passwd")
    with pytest.raises(ValueError, match="allowlist"):
        WebhookDrafterAdapter("wh", "https://evil.example.com/hook", allowed_hosts={"good.example.com"})


def test_openai_adapter_validates_scheme_and_missing_key(monkeypatch) -> None:
    with pytest.raises(ValueError, match="scheme"):
        OpenAICompatibleDrafterAdapter("oa", "ftp://example.com", "m")
    monkeypatch.delenv("MISSING_KEY_VAR", raising=False)
    adapter = OpenAICompatibleDrafterAdapter("oa", "https://api.example.com/v1", "m", api_key_env="MISSING_KEY_VAR")
    with pytest.raises(RuntimeError, match="MISSING_KEY_VAR"):
        adapter.draft({"kind": "policy", "prompt": "test"})


def test_cli_adapter_runs_without_shell(tmp_path: Path) -> None:
    script = tmp_path / "fake_drafter.py"
    script.write_text(
        """import json, sys
data = json.loads(sys.stdin.read())
md = "---\\nid: policy-cli\\ntype: policy\\nsource: cli\\nowner: team\\nconfidence: 0.95\\neffective_from: 2026-01-01\\ntags: [security]\\n---\\n\\nCLI policy.\\n"
print(json.dumps({"kind": "policy", "target_id": "policy-cli", "artifact_markdown": md, "summary": "from cli"}))
""",
        encoding="utf-8",
    )
    adapter = CLIDrafterAdapter("cli", [sys.executable, str(script)])
    res = adapter.draft({"kind": "policy", "prompt": "cli test"})
    assert res.target_id == "policy-cli"
    assert res.provider == "cli"


def test_drafter_cli_providers_and_draft_read_only(tmp_path: Path, monkeypatch, capsys) -> None:
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    rc = drafter_main(["--knowledge-dir", str(kdir), "providers"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert any(p["id"] == "mock" for p in out["providers"])

    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(json.dumps({"kind": "policy", "target_id": "policy-ro", "prompt": "Stay read only"})),
    )
    rc2 = drafter_main(["--knowledge-dir", str(kdir), "draft", "--provider", "mock"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["ok"] is True
    assert out2["draft"]["target_id"] == "policy-ro"
    # Strictly read-only on live knowledge/
    assert list(kdir.iterdir()) == []

def test_webhook_blocks_ipv4_mapped_metadata_ip() -> None:
    with pytest.raises(ValueError, match="metadata"):
        WebhookDrafterAdapter("wh", "http://[::ffff:169.254.169.254]/latest/meta-data")


def test_webhook_rejects_http_302_redirect() -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            # Closing a socket with unread POST data can reset it on Windows
            # before the adapter receives the redirect we need to exercise.
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data")
            self.end_headers()

        def log_message(self, format: str, *args) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        adapter = WebhookDrafterAdapter("wh", f"http://127.0.0.1:{port}/hook")
        with pytest.raises(ValueError, match="redirect"):
            adapter.draft({"kind": "policy", "prompt": "redirect check"})
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("org_id", ["default", "existing-studio", "new-studio"])
@pytest.mark.parametrize("kind", ["role", "policy", "workflow"])
def test_studio_manager_is_builtin(tmp_path, monkeypatch, org_id, kind):
    from types import SimpleNamespace

    from pipeline import drafter, manager_session

    provider = drafter.StudioProvider(tmp_path)
    captured = []
    org = SimpleNamespace(org_id=org_id, knowledge_dir=tmp_path, manifest=None)
    monkeypatch.setattr(provider, "_require_model", lambda org_id: None)
    monkeypatch.setattr(drafter, "_build_read_only_context", lambda path: {})
    monkeypatch.setattr(drafter.workflow_proposal, "available_ids", lambda path: {})
    monkeypatch.setattr(drafter.workflow_proposal, "suggestion_schema", lambda: {})

    def capture(scope, selection, **turn):
        captured.append((scope, turn))
        return {"result": {}, "usage": {}}

    monkeypatch.setattr(provider, "_turn", capture)
    provider._draft(org, "draft", {"kind": kind, "prompt": "Review releases"}, None)
    (scope, turn), = captured
    assert scope == org_id
    assert manager_session.ROLE_ID in turn["role_pack"]
    assert "Review releases" in json.loads(turn["task_input"])["prompt"]
    assert "Review releases" not in turn["role_pack"]
    assert callable(turn["validate_result"])
    if kind == "workflow":
        assert drafter.workflow_proposal.INSTRUCTIONS in turn["role_pack"]


@pytest.mark.parametrize("kind", ["role", "policy"])
def test_drafts_of_new_definitions_have_a_title(kind):
    draft = MockDrafterAdapter().draft({"kind": kind, "target_id": f"{kind}-level-design", "prompt": "Review levels"})
    assert "\ntitle: Level design\n" in draft.artifact_markdown
