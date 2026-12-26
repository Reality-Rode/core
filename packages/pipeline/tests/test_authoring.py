"""Unit tests for proposal-first authoring engine (pipeline.authoring)."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from pipeline.authoring import (
    discard_proposal,
    get_proposal,
    list_proposals,
    main as authoring_main,
    preview_proposal,
    promote_proposal,
    stage_proposal,
)


def _seed_kdir(tmp_path: Path) -> tuple[Path, Path]:
    kdir = tmp_path / "knowledge"
    (kdir / "roles").mkdir(parents=True)
    (kdir / "workflows").mkdir(parents=True)
    edir = tmp_path / "evals" / "roles"
    edir.mkdir(parents=True)

    for pid in ("policy-auth", "policy-secrets", "policy-pr-changelist"):
        (kdir / f"{pid}.md").write_text(
            f"""---
id: {pid}
type: policy
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security]
---

Policy text for {pid}.
""",
            encoding="utf-8",
        )

    (kdir / "roles" / "role-coordinator.md").write_text(
        """---
id: role-coordinator
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [coordination]
required_ids: [policy-auth, policy-secrets, policy-pr-changelist]
allowed_tags: [coordination]
forbidden: [edit-code]
---

Coordinate work.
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
steps: [role-coordinator]
on_complete:
  hook: pr-changelist
  changelist: CHANGELIST.md
---

Default workflow.
""",
        encoding="utf-8",
    )
    return kdir, edir


def test_path_traversal_and_bad_id_rejected(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    good_md = """---
id: policy-safe
type: policy
source: internal
owner: team
confidence: 0.9
effective_from: 2026-01-01
tags: [security]
---

Safe policy.
"""
    with pytest.raises(ValueError):
        preview_proposal(
            kind="policy",
            target_id="../escape",
            artifact_markdown=good_md,
            knowledge_dir=kdir,
            evals_dir=edir,
        )
    with pytest.raises(ValueError):
        preview_proposal(
            kind="policy",
            target_id="policy-safe",
            artifact_markdown=good_md,
            knowledge_dir=kdir,
            evals_dir=edir,
            target_relpath="../../outside.md",
        )


def test_stage_preview_promote_discard_and_legacy_flat_md_coexistence(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    (kdir / "proposals").mkdir(parents=True, exist_ok=True)
    (kdir / "proposals" / "legacy-note.md").write_text("# Legacy proposal note\n", encoding="utf-8")

    policy_md = """---
id: policy-logging
type: policy
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security, logging]
---

Never log raw credentials or tokens.
"""
    staged = stage_proposal(
        kind="policy",
        target_id="policy-logging",
        artifact_markdown=policy_md,
        knowledge_dir=kdir,
        evals_dir=edir,
        attach_roles=["role-coordinator"],
        summary="Add logging policy",
    )
    assert staged["ok"] is True
    pid = staged["proposal"]["id"]
    assert staged["proposal"]["status"] == "staged"
    assert staged["proposal"]["dry_run_summary"]["after_passed"] > staged["proposal"]["dry_run_summary"]["before_passed"]
    assert not (kdir / "policy-logging.md").exists()

    listed = list_proposals(kdir)
    assert [p["id"] for p in listed] == [pid]

    fetched = get_proposal(kdir, pid, evals_dir=edir, include_preview=True)
    assert fetched["ok"] is True
    assert "policy-logging.md" in fetched["diffs"]
    assert "roles/role-coordinator.md" in fetched["diffs"]

    promoted = promote_proposal(kdir, pid, evals_dir=edir)
    assert promoted["ok"] is True
    assert (kdir / "policy-logging.md").is_file()
    assert "policy-logging" in (kdir / "roles" / "role-coordinator.md").read_text(encoding="utf-8")
    assert promoted["proposal"]["status"] == "promoted"

    staged2 = stage_proposal(
        kind="policy",
        target_id="policy-temp",
        artifact_markdown=policy_md.replace("policy-logging", "policy-temp"),
        knowledge_dir=kdir,
        evals_dir=edir,
    )
    pid2 = staged2["proposal"]["id"]
    disc = discard_proposal(kdir, pid2, reason="not needed")
    assert disc["ok"] is True
    assert disc["proposal"]["status"] == "discarded"
    assert not (kdir / "policy-temp.md").exists()


def test_anti_weakening_guard_blocks_and_allows_override(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    weakened_role_md = """---
id: role-coordinator
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [coordination]
required_ids: [policy-auth, policy-pr-changelist]
allowed_tags: [coordination]
forbidden: []
---

Weakened coordinator removing policy-secrets and edit-code forbidden rule.
"""
    staged = stage_proposal(
        kind="role",
        target_id="role-coordinator",
        artifact_markdown=weakened_role_md,
        knowledge_dir=kdir,
        evals_dir=edir,
    )
    pid = staged["proposal"]["id"]
    assert staged["proposal"]["security_weakening_detected"] is True
    assert any("policy-secrets" in w for w in staged["proposal"]["warnings"])
    assert any("edit-code" in w for w in staged["proposal"]["warnings"])

    blocked = promote_proposal(kdir, pid, evals_dir=edir, confirm_security_weakening=False)
    assert blocked["ok"] is False
    assert blocked["security_weakening_detected"] is True
    assert "policy-secrets" in (kdir / "roles" / "role-coordinator.md").read_text(encoding="utf-8")

    allowed = promote_proposal(kdir, pid, evals_dir=edir, confirm_security_weakening=True)
    assert allowed["ok"] is True
    promoted_text = (kdir / "roles" / "role-coordinator.md").read_text(encoding="utf-8")
    assert "required_ids: [policy-auth, policy-pr-changelist]" in promoted_text


def test_cli_redacts_secrets_in_output(tmp_path: Path, monkeypatch, capsys) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    secret = "sk-proj-1234567890abcdefghijklmnop"
    payload = {
        "kind": "policy",
        "target_id": "policy-redact-check",
        "artifact_markdown": f"""---
id: policy-redact-check
type: policy
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security]
---

Example secret {secret} should be redacted in CLI output.
""",
        "summary": f"Summary mentioning {secret}",
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    rc = authoring_main(["--knowledge-dir", str(kdir), "--evals-dir", str(edir), "stage"])
    assert rc == 0
    raw_out = capsys.readouterr().out
    assert secret.lower() not in raw_out.lower()
