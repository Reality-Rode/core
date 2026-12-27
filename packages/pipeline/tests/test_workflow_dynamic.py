"""Tests for dynamic workflow config, routing_keywords, and proposals isolation."""
from __future__ import annotations

from pathlib import Path

from pipeline.injector import build_pack
from pipeline.session_hook import (
    admit_session,
    load_workflow_config,
    rework_session,
    suggest_role,
    switch_session,
)


def _seed_custom_workflow(tmp_path: Path) -> tuple[Path, Path]:
    kdir = tmp_path / "knowledge"
    (kdir / "roles").mkdir(parents=True)
    (kdir / "workflows").mkdir(parents=True)
    ddir = tmp_path / "data"
    ddir.mkdir(parents=True)

    (kdir / "policy-auth.md").write_text(
        """---
id: policy-auth
type: policy
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security]
---

Use OAuth2.
""",
        encoding="utf-8",
    )
    (kdir / "roles" / "role-drafter.md").write_text(
        """---
id: role-drafter
type: role
source: internal
owner: team
confidence: 0.9
effective_from: 2026-01-01
tags: [writing]
required_ids: [policy-auth]
allowed_tags: [writing]
forbidden: [deploy-prod]
routing_keywords: [release notes, changelog summary]
---

Draft release documentation.
""",
        encoding="utf-8",
    )
    (kdir / "roles" / "role-editor.md").write_text(
        """---
id: role-editor
type: role
source: internal
owner: team
confidence: 0.9
effective_from: 2026-01-01
tags: [editing]
required_ids: [policy-auth]
allowed_tags: [editing]
forbidden: [deploy-prod]
---

Edit and approve release documentation.
""",
        encoding="utf-8",
    )
    (kdir / "workflows" / "docs-release.md").write_text(
        """---
id: docs-release
type: workflow
source: internal
owner: team
confidence: 0.9
effective_from: 2026-01-01
tags: [workflow]
steps: [role-drafter, role-editor]
rework_roles: [role-editor]
rework_target: role-drafter
on_complete:
  hook: notify
---

Two-step documentation release workflow.
""",
        encoding="utf-8",
    )
    return kdir, ddir


def test_load_workflow_config_and_dynamic_rework(tmp_path: Path) -> None:
    kdir, ddir = _seed_custom_workflow(tmp_path)
    cfg = load_workflow_config(kdir, "docs-release")
    assert cfg["steps"] == ["role-drafter", "role-editor"]
    assert cfg["rework_roles"] == ["role-editor"]
    assert cfg["rework_target"] == "role-drafter"
    assert cfg["on_complete"] == {"hook": "notify"}

    admit = admit_session("sess-docs", "write release notes", knowledge_dir=kdir, data_dir=ddir, workflow_id="docs-release")
    assert admit["ok"] is True
    assert admit["workflow_id"] == "docs-release"
    assert admit["role_id"] == "role-drafter"

    # Rework from role-drafter should be rejected
    bad_rework = rework_session("sess-docs", "cannot rework from drafter", knowledge_dir=kdir, data_dir=ddir)
    assert bad_rework["ok"] is False

    # Switch to role-editor with workflow preserved, then rework back to role-drafter
    sw = switch_session("sess-docs", "role-editor", knowledge_dir=kdir, data_dir=ddir, workflow_id="docs-release")
    assert sw["ok"] is True
    assert sw["workflow_id"] == "docs-release"
    assert sw["step"] == 1

    rw = rework_session("sess-docs", "tighten wording", knowledge_dir=kdir, data_dir=ddir)
    assert rw["ok"] is True
    assert rw["role_id"] == "role-drafter"
    assert rw["step"] == 0


def test_suggest_role_routing_keywords_additive(tmp_path: Path) -> None:
    kdir, _ = _seed_custom_workflow(tmp_path)
    res = suggest_role("please prepare the release notes for v2", knowledge_dir=kdir)
    assert res["suggested_role"] == "role-drafter"
    assert any(s.startswith("routing_keyword:release notes") for s in res["matched_signals"])


def test_injector_ignores_proposals_dir(tmp_path: Path) -> None:
    kdir, _ = _seed_custom_workflow(tmp_path)
    prop_dir = kdir / "proposals" / "prop-1"
    prop_dir.mkdir(parents=True)
    (prop_dir / "artifact.md").write_text(
        """---
id: policy-staged-secret
type: policy
source: internal
owner: team
confidence: 0.99
effective_from: 2026-01-01
tags: [writing]
---

Staged proposal text that must not be injected.
""",
        encoding="utf-8",
    )
    pack = build_pack(kdir, "role-drafter", "writing release notes")
    assert pack["ok"] is True
    assert "policy-staged-secret" not in pack["injected_ids"]
