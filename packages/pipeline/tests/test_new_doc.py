"""Tests for the pipeline.new_doc scaffold CLI using tmp_path."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.new_doc import main as new_doc_main


def _seed_knowledge(tmp_path: Path) -> Path:
    kdir = tmp_path / "knowledge"
    (kdir / "roles").mkdir(parents=True)
    (kdir / "workflows").mkdir(parents=True)
    (kdir / "notes").mkdir(parents=True)

    (kdir / "policy-auth.md").write_text(
        """---
id: policy-auth
type: policy
source: security-team
owner: alice@realityrode.dev
confidence: 0.95
effective_from: 2026-01-01
effective_to: null
supersedes: null
tags: [auth, security]
---
Use OAuth2.
""",
        encoding="utf-8",
    )
    (kdir / "notes" / "note-eval-on-dashboard.md").write_text(
        """---
id: note-eval-on-dashboard
type: fact
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [coordination, implementation]
---
Be honest on dashboard.
""",
        encoding="utf-8",
    )
    (kdir / "roles" / "role-planner.md").write_text(
        """---
id: role-planner
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [planning]
required_ids: []
allowed_tags: [planning]
forbidden: [edit-code]
model_hint: xai/grok-4.7#high
output_contract: plan
---
Planner role.
""",
        encoding="utf-8",
    )
    (kdir / "workflows" / "feature-delivery.md").write_text(
        """---
id: feature-delivery
type: workflow
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [workflow]
steps: [role-planner]
---
Feature delivery workflow.
""",
        encoding="utf-8",
    )
    return kdir


def test_new_doc_role_scaffolds_warns_and_verifies_export(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    export_dir = tmp_path / "export"

    rc = new_doc_main(
        [
            "role",
            "role-reviewer",
            "--title",
            "Test definition",
            "--tags",
            "review",
            "--required-ids",
            "note-eval-on-dashboard",
            "--allowed-tags",
            "review",
            "--forbidden",
            "edit-code,redesign-plan",
            "--model-hint",
            "xai/grok-4.7#high",
            "--output-contract",
            "findings in severity order, no edits",
            "--knowledge-dir",
            str(kdir),
            "--export-dir",
            str(export_dir),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert "WARNING: role 'role-reviewer' is not listed in any workflow's steps" in captured.err
    assert (kdir / "roles" / "role-reviewer.md").is_file()

    evals = json.loads((export_dir / "evals.json").read_text(encoding="utf-8"))
    traces = json.loads((export_dir / "traces.json").read_text(encoding="utf-8"))
    assert any(e["agent_id"] == "role-reviewer" for e in evals)
    assert any(t.get("agent_id") == "role-reviewer" for t in traces)


def test_new_doc_role_add_to_workflow_suppresses_warning(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    export_dir = tmp_path / "export"

    rc = new_doc_main(
        [
            "role",
            "role-security-reviewer",
            "--title",
            "Test definition",
            "--tags",
            "security",
            "--required-ids",
            "policy-auth",
            "--allowed-tags",
            "security",
            "--forbidden",
            "edit-code",
            "--add-to-workflow",
            "feature-delivery",
            "--knowledge-dir",
            str(kdir),
            "--export-dir",
            str(export_dir),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert "WARNING:" not in captured.err
    wf_text = (kdir / "workflows" / "feature-delivery.md").read_text(encoding="utf-8")
    assert "role-security-reviewer" in wf_text


def test_new_doc_policy_scaffolds_and_appears_in_evals_and_traces(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    export_dir = tmp_path / "export"

    rc = new_doc_main(
        [
            "policy",
            "policy-secrets",
            "--title",
            "Test definition",
            "--tags",
            "security,secrets",
            "--owner",
            "security-team",
            "--body",
            "Never read, print, or commit .env files, tokens, or API keys.",
            "--knowledge-dir",
            str(kdir),
            "--export-dir",
            str(export_dir),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert (kdir / "policy-secrets.md").is_file()

    evals = json.loads((export_dir / "evals.json").read_text(encoding="utf-8"))
    traces = json.loads((export_dir / "traces.json").read_text(encoding="utf-8"))
    assert any(e["agent_id"] == "policy-secrets" for e in evals)
    assert any(t.get("agent_id") == "policy-secrets" for t in traces)


def test_new_doc_rejects_unknown_required_id(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    rc = new_doc_main(
        [
            "role",
            "role-bad",
            "--title",
            "Test definition",
            "--required-ids",
            "does-not-exist",
            "--knowledge-dir",
            str(kdir),
            "--no-export",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 1
    assert "Unknown required_ids" in captured.err
    assert not (kdir / "roles" / "role-bad.md").exists()


def test_new_doc_dry_run_writes_nothing(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    rc = new_doc_main(
        [
            "policy",
            "policy-dry",
            "--title",
            "Test definition",
            "--tags",
            "security",
            "--knowledge-dir",
            str(kdir),
            "--dry-run",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert "[dry-run]" in captured.out
    assert not (kdir / "policy-dry.md").exists()


def test_new_doc_workflow_creation(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    # Also seed a second role so we can have a multi-step workflow
    (kdir / "roles" / "role-reviewer.md").write_text(
        """---
id: role-reviewer
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [review]
required_ids: [policy-auth]
allowed_tags: [review]
forbidden: [edit-code]
---

Reviewer role.
""",
        encoding="utf-8",
    )
    rc = new_doc_main(
        [
            "workflow",
            "fast-track",
            "--steps",
            "role-planner,role-reviewer",
            "--rework-roles",
            "role-reviewer",
            "--rework-target",
            "role-planner",
            "--on-complete",
            '{"hook":"pr-changelist","changelist":"CHANGELIST.md"}',
            "--knowledge-dir",
            str(kdir),
            "--no-export",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    wf_file = kdir / "workflows" / "fast-track.md"
    assert wf_file.is_file()
    text = wf_file.read_text(encoding="utf-8")
    assert "id: fast-track" in text
    assert "rework_target: role-planner" in text
    assert "pr-changelist" in text


def test_new_doc_policy_attach_roles_idempotent(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    rc = new_doc_main(
        [
            "policy",
            "policy-audit",
            "--title",
            "Test definition",
            "--tags",
            "security,audit",
            "--attach-roles",
            "role-planner",
            "--knowledge-dir",
            str(kdir),
            "--no-export",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert (kdir / "policy-audit.md").is_file()
    role_text = (kdir / "roles" / "role-planner.md").read_text(encoding="utf-8")
    assert "policy-audit" in role_text

    # Re-run with --force to verify idempotent attachment (no duplicate entry)
    rc2 = new_doc_main(
        [
            "policy",
            "policy-audit",
            "--title",
            "Test definition",
            "--tags",
            "security,audit",
            "--attach-roles",
            "role-planner",
            "--knowledge-dir",
            str(kdir),
            "--no-export",
            "--force",
        ]
    )
    assert rc2 == 0
    role_text2 = (kdir / "roles" / "role-planner.md").read_text(encoding="utf-8")
    assert role_text2.count("policy-audit") == 1


def test_new_doc_role_starter_eval_and_opt_out(tmp_path: Path, capsys) -> None:
    kdir = _seed_knowledge(tmp_path)
    rc = new_doc_main(
        [
            "role",
            "role-docs",
            "--title",
            "Test definition",
            "--tags",
            "docs",
            "--required-ids",
            "policy-auth",
            "--forbidden",
            "deploy-prod",
            "--knowledge-dir",
            str(kdir),
            "--no-export",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    eval_path = tmp_path / "evals" / "roles" / "role-docs.yaml"
    assert eval_path.is_file()
    eval_text = eval_path.read_text(encoding="utf-8")
    assert "starter-in-scope" in eval_text
    assert "starter-forbids-deploy-prod" in eval_text

    rc2 = new_doc_main(
        [
            "role",
            "role-no-eval",
            "--title",
            "Test definition",
            "--tags",
            "docs",
            "--no-starter-eval",
            "--knowledge-dir",
            str(kdir),
            "--no-export",
        ]
    )
    assert rc2 == 0
    assert not (tmp_path / "evals" / "roles" / "role-no-eval.yaml").exists()


def test_new_doc_requires_a_title_for_roles_and_policies(tmp_path: Path, capsys) -> None:
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    for kind in ("role", "policy"):
        args = [kind, f"{kind}-sample", "--knowledge-dir", str(kdir), "--dry-run"]
        assert new_doc_main(args) == 1
        assert "--title" in capsys.readouterr().err
        assert new_doc_main([*args, "--title", "Sample name"]) == 0
        assert "title: Sample name" in capsys.readouterr().out
