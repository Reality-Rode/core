"""Unit tests for proposal-first authoring engine (pipeline.authoring)."""
from __future__ import annotations

import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml

from pipeline import authoring
from pipeline.authoring import (
    discard_proposal,
    get_live_doc,
    get_proposal,
    list_proposals,
    main as authoring_main,
    preview_proposal,
    promote_proposal,
    stage_proposal,
)
from pipeline.org_context import resolve_org
from pipeline.orgs import create
from pipeline.team_maps import build_team_map, export_teams
from pipeline.workflow_draft import workflow_draft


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
title: Test definition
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
title: Test definition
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
title: Test definition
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
title: Test definition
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
    with pytest.raises(ValueError, match="changed after it was reviewed"):
        discard_proposal(kdir, pid2, reviewed_updated_at="2020-01-01T00:00:00Z")
    disc = discard_proposal(kdir, pid2, reason="not needed", reviewed_updated_at=staged2["proposal"]["updated_at"])
    assert disc["ok"] is True
    assert disc["proposal"]["status"] == "discarded"
    assert not (kdir / "policy-temp.md").exists()


def test_anti_weakening_guard_blocks_and_allows_override(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    weakened_role_md = """---
id: role-coordinator
type: role
title: Test definition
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
title: Test definition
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

def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_get_live_doc_returns_full_frontmatter_for_role_and_workflow() -> None:
    kdir = _repo_root() / "knowledge"
    edir = _repo_root() / "evals" / "roles"
    role = get_live_doc(kdir, edir, "role", "role-implementer")
    assert role["ok"] is True
    assert role["kind"] == "role"
    assert role["target_id"] == "role-implementer"
    assert "required_ids:" in role["markdown"]
    assert "forbidden:" in role["markdown"]
    assert role["markdown"].lstrip().startswith("---")

    wf = get_live_doc(kdir, edir, "workflow", "feature-delivery")
    assert wf["ok"] is True
    assert wf["kind"] == "workflow"
    assert "steps:" in wf["markdown"]
    assert "on_complete:" in wf["markdown"]
    assert isinstance(wf["eval_yaml"], str)


def test_get_live_doc_rejects_invalid_id_and_proposals(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    with pytest.raises(ValueError):
        get_live_doc(kdir, edir, "role", "../role-implementer")
    with pytest.raises(ValueError):
        get_live_doc(kdir, edir, "policy", "Bad_ID")

    prop = kdir / "proposals" / "prop-1"
    prop.mkdir(parents=True)
    (prop / "artifact.md").write_text(
        """---
id: policy-staged-only
type: policy
title: Test definition
source: internal
owner: team
confidence: 0.9
effective_from: 2026-01-01
tags: [security]
---

Staged only.
""",
        encoding="utf-8",
    )
    with pytest.raises((FileNotFoundError, ValueError)):
        get_live_doc(kdir, edir, "policy", "policy-staged-only")


def test_preview_rejects_proposals_target_relpath(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    md = """---
id: policy-auth
type: policy
title: Test definition
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security]
---

Policy text.
"""
    with pytest.raises(ValueError, match="proposals"):
        preview_proposal(
            kind="policy",
            target_id="policy-auth",
            artifact_markdown=md,
            knowledge_dir=kdir,
            evals_dir=edir,
            target_relpath="proposals/prop-1/artifact.md",
        )


def test_get_doc_cli_preserves_secret_like_examples(tmp_path: Path, capsys) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7\n-----END PRIVATE KEY-----"
    secret_line = "API_KEY=supersecretvalue123"
    (edir / "role-example-secrets.yaml").write_text(
        "cases:\n  - note: API_KEY=supersecretvalue123\n",
        encoding="utf-8",
    )
    (kdir / "roles" / "role-example-secrets.md").write_text(
        """---
id: role-example-secrets
type: role
title: Test definition
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [security]
required_ids: [policy-auth]
allowed_tags: [security]
forbidden: []
---

Role example.
""",
        encoding="utf-8",
    )
    (kdir / "policy-example-secrets.md").write_text(
        f"""---
id: policy-example-secrets
type: policy
title: Test definition
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security]
---

Example assignment {secret_line}

{pem}
""",
        encoding="utf-8",
    )
    rc = authoring_main(
        [
            "--knowledge-dir",
            str(kdir),
            "--evals-dir",
            str(edir),
            "get-doc",
            "--kind",
            "policy",
            "--id",
            "policy-example-secrets",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert secret_line in out["markdown"]
    assert "-----BEGIN PRIVATE KEY-----" in out["markdown"]
    assert "-----END PRIVATE KEY-----" in out["markdown"]
    assert "[REDACTED]" not in out["markdown"]

    rc_role = authoring_main(
        [
            "--knowledge-dir",
            str(kdir),
            "--evals-dir",
            str(edir),
            "get-doc",
            "--kind",
            "role",
            "--id",
            "role-example-secrets",
        ]
    )
    assert rc_role == 0
    role_out = json.loads(capsys.readouterr().out)
    assert role_out["ok"] is True
    assert secret_line in role_out["eval_yaml"]
    assert "[REDACTED]" not in role_out["eval_yaml"]


def _managed_route(workflow_id="custom-route"):
    return f"""---
id: {workflow_id}
type: workflow
owner: team
source: studio
confidence: 0.9
effective_from: 2025-01-01
schema_version: 2
steps:
- step_id: coordinate
  role_id: role-coordinator
  required_policy_ids: [policy-auth]
  required_checks: [artifact-nonempty]
  exclusive_paths: []
  output_contract: report
  attempt_limit: 1
budgets:
  max_corrective_retries_per_edge: 2
  max_rejection_events: 4
  max_transport_retries: 2
completion: {{hook_id: none, require_all_steps_accepted: true}}
---

A synthetic route.
"""


def _session_proposal(tmp_path, steps="steps: [role-coordinator]"):
    kdir, edir = _seed_kdir(tmp_path)
    source = _managed_route().split("schema_version:")[0] + steps + "\n---\n\nSession brief.\n"
    return dict(kind="workflow", target_id="custom-route", knowledge_dir=kdir,
                evals_dir=edir, artifact_markdown=source)


@pytest.mark.parametrize("steps, error", [
    ("", "at least one role"),
    ("steps: []", "at least one role"),
    ("steps: ['']", "active role"),
    ("steps: [role-missing]", "active role"),
    ("steps: [{role_id: role-coordinator}]", "ordered list"),
    ("steps: [role-coordinator]\nsteps: []", "Duplicate YAML key"),
    ("steps: [role-coordinator]\nrework_target: missing", "rework target"),
    ("steps: [role-coordinator]\nrework_roles: [role-missing]", "rework roles"),
    ("steps: [role-coordinator]\ncompletion: {}", "managed mode"),
    ("steps: [role-coordinator]\nschema_version: null", "schema_version 2"),
])
def test_raw_session_proposals_fail_before_staging(tmp_path, steps, error):
    args = _session_proposal(tmp_path, steps)
    for operation in (preview_proposal, stage_proposal):
        with pytest.raises(ValueError, match=error):
            operation(**args)
    assert not (args["knowledge_dir"] / "proposals").exists()


@pytest.mark.parametrize("field", ["owner", "source"])
def test_blank_workflow_metadata_blocks_staging(tmp_path, field):
    args = _session_proposal(tmp_path)
    old = "owner: team" if field == "owner" else "source: studio"
    args["artifact_markdown"] = args["artifact_markdown"].replace(old, f"{field}: '  '")
    with pytest.raises(ValueError, match=field):
        stage_proposal(**args)


def test_session_proposal_preserves_source_and_rechecks_roles_on_promotion(tmp_path):
    args = _session_proposal(tmp_path)
    kdir = args["knowledge_dir"]
    live = kdir / "workflows" / "custom-route.md"
    assert preview_proposal(**args)["workflow"]["legacy"] is True
    pid = stage_proposal(**args)["proposal"]["id"]
    role = kdir / "roles" / "role-coordinator.md"
    original = role.read_bytes()
    role.unlink()
    with pytest.raises(ValueError, match="neither live nor proposed: role role-coordinator"):
        promote_proposal(kdir, pid, evals_dir=args["evals_dir"])
    assert not live.exists()
    role.write_bytes(original)
    assert promote_proposal(kdir, pid, evals_dir=args["evals_dir"])["ok"]
    assert live.read_text(encoding="utf-8") == args["artifact_markdown"]


def test_new_workflow_reserves_a_unique_knowledge_id_through_promotion(tmp_path):
    args = dict(_session_proposal(tmp_path), create_workflow=True)
    kdir = args["knowledge_dir"]
    for used in ("role-coordinator", "policy-auth", "feature-delivery"):
        with pytest.raises(ValueError, match="already"):
            stage_proposal(**dict(args, target_id=used,
                                  artifact_markdown=args["artifact_markdown"].replace("custom-route", used)))
    proposal = stage_proposal(**args)["proposal"]
    assert proposal["create_workflow"] is True
    with pytest.raises(ValueError, match="creation setting"):
        stage_proposal(**dict(args, create_workflow=False, proposal_id=proposal["id"]))
    live = kdir / "workflows" / "custom-route.md"
    live.write_text("An existing draft needing repair.", encoding="utf-8")
    with pytest.raises(ValueError, match="already"):
        promote_proposal(kdir, proposal["id"], evals_dir=args["evals_dir"])
    assert live.read_text(encoding="utf-8") == "An existing draft needing repair."


@pytest.mark.parametrize("derived", [False, True])
def test_new_workflow_keeps_selected_team_through_promotion(tmp_path, derived):
    args = _session_proposal(tmp_path)
    kdir = args["knowledge_dir"]
    manifest = kdir.parent / "org.yaml"
    team = {"id": "studio", "name": "Studio", "role_ids": ["role-coordinator"],
            "workflow_ids": ["feature-delivery"], "derive_roles": derived}
    org = {"id": "games", "name": "Games", "active_roles": ["role-coordinator"],
           "teams": [team], "default_workflow": "feature-delivery"}
    manifest.write_text(yaml.safe_dump(org), encoding="utf-8")
    with pytest.raises(ValueError, match="installed team"):
        preview_proposal(**args, workflow_team_id="missing")
    proposal = stage_proposal(**args, workflow_team_id="studio")["proposal"]
    assert proposal["workflow_team_id"] == "studio"
    with pytest.raises(ValueError, match="team changed"):
        stage_proposal(**args, proposal_id=proposal["id"])
    team.update(role_ids=[], workflow_ids=[])
    manifest.write_text(yaml.safe_dump(org), encoding="utf-8")
    for source in (args["artifact_markdown"], _managed_route()):
        scoped = dict(args, workflow_team_id="studio", artifact_markdown=source)
        for operation in (preview_proposal, stage_proposal):
            with pytest.raises(ValueError, match="active role"):
                operation(**scoped)
    with pytest.raises(ValueError, match="active role"):
        promote_proposal(kdir, proposal["id"], evals_dir=args["evals_dir"])
    assert not (kdir / "workflows" / "custom-route.md").exists()


def test_raw_flow_mapping_checks_roles_without_requiring_visual_source_spans(tmp_path):
    args = _session_proposal(tmp_path)
    source = args["artifact_markdown"]
    metadata = yaml.safe_load(source.split("---")[1])
    raw = "---\n" + json.dumps(metadata, default=str) + "\n---\nSession brief.\n"
    assert preview_proposal(**dict(args, artifact_markdown=raw))["workflow"]["legacy"]
    with pytest.raises(ValueError, match="active role"):
        stage_proposal(**dict(args, artifact_markdown=raw.replace("role-coordinator", "role-missing")))
    with pytest.raises(ValueError, match="Duplicate YAML key"):
        stage_proposal(**dict(args, artifact_markdown=raw.replace('{"id"', '{"steps": [], "id"')))


def test_session_proposal_cannot_downgrade_a_managed_workflow(tmp_path):
    args = _session_proposal(tmp_path)
    live = args["knowledge_dir"] / "workflows" / "custom-route.md"
    live.write_text(_managed_route(), encoding="utf-8")
    with pytest.raises(ValueError, match="managed workflow cannot be replaced"):
        stage_proposal(**args)
    assert live.read_text(encoding="utf-8") == _managed_route()


def test_workflow_proposal_rechecks_gates_even_without_visual_editor(tmp_path):
    kdir, edir = _seed_kdir(tmp_path)
    name = "feature-delivery-v2"
    args = dict(kind="workflow", target_id=name, knowledge_dir=kdir, evals_dir=edir,
                artifact_markdown=_managed_route(name))
    for operation in (preview_proposal, stage_proposal):
        with pytest.raises(ValueError, match="ordered planning"):
            operation(**args)
    assert not (kdir / "proposals").exists()


def test_workflow_promote_rechecks_staged_source_and_current_scope(tmp_path):
    kdir, edir = _seed_kdir(tmp_path)
    live = kdir / "workflows" / "custom-route.md"
    live.write_text(_managed_route(), encoding="utf-8")
    edited = _managed_route().replace("[policy-auth]", "[]").replace("[artifact-nonempty]", "[]")
    result = stage_proposal(kind="workflow", target_id="custom-route", knowledge_dir=kdir,
                            evals_dir=edir, artifact_markdown=edited)
    pid = result["proposal"]["id"]
    denied = promote_proposal(kdir, pid, evals_dir=edir)
    assert not denied["ok"] and denied["security_weakening_detected"]
    assert any("policy-auth" in warning for warning in denied["warnings"])
    assert any("artifact-nonempty" in warning for warning in denied["warnings"])
    assert live.read_text(encoding="utf-8") == _managed_route()

    artifact = kdir / "proposals" / pid / "artifact.md"
    for content in ("", edited.replace("role-coordinator", "role-missing")):
        artifact.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError):
            promote_proposal(kdir, pid, evals_dir=edir, confirm_security_weakening=True)
        assert live.read_text(encoding="utf-8") == _managed_route()


def _stage_blank_org_role(org, role_id, *, eval_yaml=None):
    markdown = f"""---
id: {role_id}
type: role
title: Test definition
source: studio
owner: team
confidence: 0.9
effective_from: 2026-01-01
required_ids: []
allowed_tags: [custom]
forbidden: []
output_contract: Report findings
---

Report findings.
"""
    return stage_proposal(
        kind="role", target_id=role_id, knowledge_dir=org.knowledge_dir,
        artifact_markdown=markdown, eval_yaml=eval_yaml,
    )["proposal"]


def test_promoting_blank_org_roles_activates_them_at_promotion(tmp_path, capsys):
    create(tmp_path, "blank", "Blank", template="empty", description="Keep this metadata")
    org = resolve_org(tmp_path, "blank")
    manifest_path = org.org_root / "org.yaml"
    manifest_before = yaml.safe_load(manifest_path.read_bytes())
    first = _stage_blank_org_role(org, "role-first")
    second = _stage_blank_org_role(org, "role-second")
    assert yaml.safe_load(manifest_path.read_bytes()) == manifest_before
    assert not (org.knowledge_dir / first["target_relpath"]).exists()
    workflow = dict(kind="workflow", target_id="custom-route", knowledge_dir=org.knowledge_dir,
                    artifact_markdown=_managed_route().replace("role-coordinator", "role-first").replace("[policy-auth]", "[]"))
    # It can be staged while the role is a proposal, but not approved before it.
    waiting = stage_proposal(**workflow)["proposal"]["id"]
    with pytest.raises(ValueError, match="needs first: role role-first"):
        promote_proposal(org.knowledge_dir, waiting, org=org)
    discard_proposal(org.knowledge_dir, waiting)
    with pytest.raises(ValueError, match="Choose an active role"):
        preview_proposal(**{**workflow, "artifact_markdown": workflow["artifact_markdown"].replace("role-first", "role-unknown")})

    assert authoring_main(["--repo", str(tmp_path), "--org", "blank", "promote", "--id", first["id"]]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert yaml.safe_load(manifest_path.read_bytes()) == {**manifest_before, "active_roles": ["role-first"]}
    assert preview_proposal(**workflow)["ok"]
    assert promote_proposal(org.knowledge_dir, second["id"], org=org)["ok"]
    assert yaml.safe_load(manifest_path.read_bytes()) == {**manifest_before, "active_roles": ["role-first", "role-second"]}

    first_role = org.knowledge_dir / first["target_relpath"]
    assert first_role.is_file()
    manifest_path.write_text(yaml.safe_dump({**manifest_before, "active_roles": ["role-second"]}), encoding="utf-8")
    disabled_edit = _stage_blank_org_role(org, "role-first")
    assert promote_proposal(org.knowledge_dir, disabled_edit["id"], org=org)["ok"]
    assert resolve_org(tmp_path, "blank").manifest.active_roles == ["role-second"]


def test_promoting_starter_org_role_exposes_it_to_workflow_authoring(tmp_path, capsys):
    org_root = tmp_path / "orgs" / "studio"
    kdir, _ = _seed_kdir(org_root)
    manifest_path = org_root / "org.yaml"
    manifest_before = {
        "id": "studio",
        "name": "Synthetic Studio",
        "default_workflow": "feature-delivery",
        "active_roles": ["role-coordinator"],
        "template": {"id": "base-software-dev", "version": "1.0.0", "git_sha": "synthetic"},
        "teams": [{"id": "engineering", "name": "Engineering", "role_ids": ["role-coordinator"],
                   "workflow_ids": ["feature-delivery"], "derive_roles": True}],
    }
    manifest_path.write_text(yaml.safe_dump(manifest_before), encoding="utf-8")
    org = resolve_org(tmp_path, "studio")
    proposal = _stage_blank_org_role(org, "role-studio-artist")
    workflow = dict(kind="workflow", target_id="custom-route", knowledge_dir=kdir,
                    artifact_markdown=_managed_route().replace("role-coordinator", "role-studio-artist"))
    assert preview_proposal(**workflow)["ok"]

    assert authoring_main(["--repo", str(tmp_path), "--org", "studio", "promote", "--id", proposal["id"]]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert yaml.safe_load(manifest_path.read_bytes()) == {
        **manifest_before, "active_roles": ["role-coordinator", "role-studio-artist"],
    }
    assert preview_proposal(**workflow)["ok"]
    manifest = resolve_org(tmp_path, "studio").manifest
    current = build_team_map(kdir, active_role_ids=manifest.active_roles, organization_id=manifest.id)
    assert {role["id"] for role in current["roles"]} == {"role-coordinator", "role-studio-artist"}
    assert export_teams(manifest.teams, current) == [{
        "id": "engineering", "name": "Engineering", "role_ids": ["role-coordinator"],
        "workflow_ids": ["feature-delivery"],
    }]

    def choices():
        return workflow_draft(kdir, {
            "target_id": "feature-delivery", "artifact_markdown": _managed_route("feature-delivery"),
        })["roles"]

    assert choices() == ["role-coordinator", "role-studio-artist"]
    fixed = yaml.safe_load(manifest_path.read_bytes())
    fixed["teams"][0]["derive_roles"] = False
    manifest_path.write_text(yaml.safe_dump(fixed), encoding="utf-8")
    assert choices() == ["role-coordinator"]


@pytest.mark.parametrize("settings", [{"excluded_ids": ["role-first"]}, {"status": "archived"}])
def test_promoting_role_preserves_manifest_activation_restrictions(tmp_path, settings):
    create(tmp_path, "blank", "Blank", template="empty")
    org = resolve_org(tmp_path, "blank")
    manifest_path = org.org_root / "org.yaml"
    manifest_before = {**yaml.safe_load(manifest_path.read_bytes()), **settings}
    manifest_path.write_text(yaml.safe_dump(manifest_before), encoding="utf-8")
    proposal = _stage_blank_org_role(org, "role-first")

    assert promote_proposal(org.knowledge_dir, proposal["id"], org=org)["ok"]
    assert yaml.safe_load(manifest_path.read_bytes()) == manifest_before


def test_blank_org_concurrent_promotions_retain_both_roles(tmp_path):
    create(tmp_path, "blank", "Blank", template="empty")
    org = resolve_org(tmp_path, "blank")
    proposal_ids = [_stage_blank_org_role(org, role_id)["id"] for role_id in ("role-first", "role-second")]

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda pid: promote_proposal(org.knowledge_dir, pid, org=org), proposal_ids))
    assert all(result["ok"] for result in results)
    assert set(resolve_org(tmp_path, "blank").manifest.active_roles) == {"role-first", "role-second"}


def test_role_promotion_rolls_back_on_manifest_write_failure(tmp_path, monkeypatch):
    create(tmp_path, "blank", "Blank", template="empty")
    org = resolve_org(tmp_path, "blank")
    proposal = _stage_blank_org_role(org, "role-first", eval_yaml="cases: []\n")
    manifest = org.org_root / "org.yaml"
    before = manifest.read_bytes()
    atomic_write = authoring._atomic_write_bytes

    def fail_manifest(path, text):
        if path == manifest:
            raise OSError("Simulated manifest write failure")
        atomic_write(path, text)

    monkeypatch.setattr(authoring, "_atomic_write_bytes", fail_manifest)
    with pytest.raises(OSError, match="manifest write failure"):
        promote_proposal(org.knowledge_dir, proposal["id"], org=org)
    assert not (org.knowledge_dir / proposal["target_relpath"]).exists()
    assert not (org.evals_dir / "roles" / "role-first.yaml").exists()
    assert get_proposal(org.knowledge_dir, proposal["id"])["proposal"] == proposal
    assert manifest.read_bytes() == before


def test_visual_workflow_cli_uses_loaded_path_and_only_stages_on_request(tmp_path, monkeypatch, capsys):
    kdir, edir = _seed_kdir(tmp_path)
    nested = kdir / "delivery" / "team.md"
    nested.parent.mkdir()
    nested.write_text(_managed_route(), encoding="utf-8")
    doc = get_live_doc(kdir, edir, "workflow", "custom-route")

    def request(command, payload):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        rc = authoring_main(["--knowledge-dir", str(kdir), "--evals-dir", str(edir), command])
        response = json.loads(capsys.readouterr().out)
        assert rc == 0 and response["ok"], response
        return response

    original = {"target_id": doc["target_id"], "artifact_markdown": doc["markdown"]}
    draft = request("workflow-draft", original)["draft"]
    draft["budgets"]["max_transport_retries"] = 0
    edited = request("workflow-draft", {**original, "draft": draft})
    payload = {**original, "kind": "workflow", "target_relpath": doc["target_relpath"],
               "artifact_markdown": edited["artifact_markdown"]}
    preview = request("preview", payload)
    assert "delivery/team.md" in preview["diffs"]
    assert not (kdir / "proposals").exists()
    staged = request("stage", payload)["proposal"]
    assert staged["target_relpath"] == "delivery/team.md"
    assert nested.read_text(encoding="utf-8") == _managed_route()
    assert not (kdir / "workflows" / "custom-route.md").exists()
    assert promote_proposal(kdir, staged["id"], evals_dir=edir)["ok"]
    assert "max_transport_retries: 0" in nested.read_text(encoding="utf-8")


@pytest.fixture
def role_tag_preview(tmp_path, monkeypatch, capsys):
    def request(action, *, organization="default", status=0, overrides=(), **fields):
        payload = {"kind": "role", "role_tag_action": action, **fields}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        args = ["--repo", str(tmp_path)]
        if organization is not None:
            args += ["--org", organization]
        assert authoring_main([*args, *overrides, "preview"]) == status
        result = json.loads(capsys.readouterr().out)
        assert result["ok"] is (status == 0)
        return result

    return request


def test_role_tag_preview_roundtrip_and_promotion_keep_routing(tmp_path, role_tag_preview):
    from pipeline.injector import build_pack
    from pipeline.session_hook import suggest_role

    kdir, edir = _seed_kdir(tmp_path)
    live = kdir / "roles" / "role-coordinator.md"
    original = live.read_text(encoding="utf-8")
    source = original.replace(
        "tags: [coordination]\nrequired_ids:",
        "tags: &routing [coordination] # routing\nrouting_keywords: [handoff]\n"
        "metadata: {studio_tags: [nested]}\nrequired_ids:",
    ).replace("allowed_tags: [coordination]", "defaults: &access {allowed_tags: *routing}\n<<: *access")
    source += "\nA code example with `studio_tags: [body]`.\n"
    live.write_text(source, encoding="utf-8")
    routing_before = suggest_role("orchards coordination", kdir, "feature-delivery")
    assert routing_before["ok"]
    pack_before = build_pack(kdir, "role-coordinator", "orchards coordination")
    assert pack_before["ok"]
    draft = role_tag_preview("draft", artifact_markdown=source)
    assert draft["tags"] == ["coordination"]
    assert draft["artifact_markdown"] == source
    values = ["Orchards", "Café 😀", "a: b # label", "yes"]
    edited = role_tag_preview("draft", artifact_markdown=source, tags=values)
    metadata = yaml.safe_load(source.split("---")[1])
    updated, body = edited["artifact_markdown"].split("---")[1:]
    assert yaml.safe_load(updated) == {**metadata, "studio_tags": values}
    assert "tags: &routing [coordination] # routing" in updated
    assert "allowed_tags: *routing" in updated
    assert "<<: *access" in updated
    assert body == source.split("---")[2]
    assert not (kdir / "proposals").exists()
    cleared = role_tag_preview("draft", artifact_markdown=edited["artifact_markdown"], tags=[])
    assert "studio_tags: []\n---" in cleared["artifact_markdown"]
    assert role_tag_preview("draft", artifact_markdown=cleared["artifact_markdown"])["tags"] == []

    proposal = stage_proposal(kind="role", target_id="role-coordinator", knowledge_dir=kdir,
                              evals_dir=edir, artifact_markdown=edited["artifact_markdown"])["proposal"]
    assert live.read_text(encoding="utf-8") == source
    assert promote_proposal(kdir, proposal["id"], evals_dir=edir)["ok"]
    reopened = get_live_doc(kdir, edir, "role", "role-coordinator")["markdown"]
    assert reopened == edited["artifact_markdown"]
    assert role_tag_preview("draft", artifact_markdown=reopened)["tags"] == values
    assert role_tag_preview("catalog")["roles"] == [{"id": "role-coordinator", "tags": values}]
    assert suggest_role("orchards coordination", kdir, "feature-delivery") == routing_before
    pack_after = build_pack(kdir, "role-coordinator", "orchards coordination")
    assert pack_after["ok"]
    assert pack_after["injected_ids"] == pack_before["injected_ids"]
    assert pack_after["required_ids"] == pack_before["required_ids"]
    assert pack_after["forbidden"] == pack_before["forbidden"]
    _, prompt_yaml, prompt_body = pack_after["injected"][0]["text"].split("---", 2)
    assert yaml.safe_load(prompt_yaml) == metadata
    assert prompt_body == body
    assert "Orchards" not in pack_after["injected"][0]["text"]

    cleared_proposal = stage_proposal(kind="role", target_id="role-coordinator", knowledge_dir=kdir,
                                      evals_dir=edir, artifact_markdown=cleared["artifact_markdown"])["proposal"]
    assert promote_proposal(kdir, cleared_proposal["id"], evals_dir=edir)["ok"]
    reopened = get_live_doc(kdir, edir, "role", "role-coordinator")["markdown"]
    assert reopened == cleared["artifact_markdown"]
    assert role_tag_preview("draft", artifact_markdown=reopened)["tags"] == []
    assert role_tag_preview("catalog")["roles"] == [{"id": "role-coordinator", "tags": []}]
    assert suggest_role("orchards coordination", kdir, "feature-delivery") == routing_before


def test_role_tag_catalog_uses_authorized_org_roles_and_handles_missing_tags(tmp_path, role_tag_preview):
    _seed_kdir(tmp_path)
    for org_id in ("garden", "studio"):
        create(tmp_path, org_id, org_id, template="empty")
        org = resolve_org(tmp_path, org_id)
        for role_id in (f"role-{org_id}", "role-common"):
            staged = _stage_blank_org_role(org, role_id)
            assert promote_proposal(org.knowledge_dir, staged["id"], org=org)["ok"]
            org = resolve_org(tmp_path, org_id)
        manifest_path = org.org_root / "org.yaml"
        manifest = yaml.safe_load(manifest_path.read_bytes())
        manifest["active_roles"].remove("role-common")
        manifest["excluded_ids"] = ["role-common"]
        manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")

        role_path = org.knowledge_dir / "roles" / f"role-{org_id}.md"
        source = role_path.read_text(encoding="utf-8")
        assert role_tag_preview("draft", organization=org_id, artifact_markdown=source)["tags"] == []
        if org_id == "garden":
            draft = role_tag_preview("draft", organization=org_id, artifact_markdown=source, tags=["Canopy"])
            proposal = stage_proposal(kind="role", target_id="role-garden", knowledge_dir=org.knowledge_dir,
                                      artifact_markdown=draft["artifact_markdown"], org=org)["proposal"]
            assert promote_proposal(org.knowledge_dir, proposal["id"], org=org)["ok"]
            reopened = get_live_doc(org.knowledge_dir, None, "role", "role-garden")["markdown"]
            assert role_tag_preview("draft", organization=org_id, artifact_markdown=reopened)["tags"] == ["Canopy"]

    assert role_tag_preview("catalog", organization="garden")["roles"] == [{"id": "role-garden", "tags": ["Canopy"]}]
    assert role_tag_preview("catalog", organization="studio")["roles"] == [{"id": "role-studio", "tags": []}]
    assert role_tag_preview("catalog")["roles"] == [{"id": "role-coordinator", "tags": ["coordination"]}]
    legacy = tmp_path / "knowledge" / "roles" / "role-malformed.md"
    legacy.write_text("---\nid: role-malformed\ntype: role\ntags: true\n---\n", encoding="utf-8")
    assert role_tag_preview("catalog")["roles"] == [
        {"id": "role-coordinator", "tags": ["coordination"]},
        {"id": "role-malformed", "tags": []},
    ]
    assert "explicit organization" in role_tag_preview("catalog", organization=None, status=1)["error"]
    rejected = role_tag_preview("catalog", status=1, overrides=("--knowledge-dir", str(tmp_path / "knowledge")))
    assert "path overrides" in rejected["error"]


def test_role_tag_promotion_stays_blocked_by_managed_run(tmp_path, monkeypatch, role_tag_preview):
    from pipeline import run_management
    from pipeline.workflow_access import WorkflowAccess
    from test_workflow_access import _fixture

    _fixture(tmp_path, monkeypatch)
    org = resolve_org(tmp_path)
    kdir, edir = org.knowledge_dir, org.org_root / "evals" / "roles"
    live = kdir / "role-first.md"
    original = (
        "---\nid: role-first\ntype: role\ntitle: First\nsource: studio\nowner: team\nconfidence: 0.9\n"
        "effective_from: 2026-01-01\ntags: [coordination]\n---\nRole guidance.\n"
    )
    live.write_text(original, encoding="utf-8")
    WorkflowAccess(org).controller().start("one", "Coordinate the fixture", "managed")
    doc = get_live_doc(kdir, edir, "role", "role-first")
    draft = role_tag_preview("draft", artifact_markdown=doc["markdown"], tags=["Descriptive"])
    proposal = stage_proposal(kind="role", target_id="role-first", knowledge_dir=kdir, evals_dir=edir,
                              target_relpath=doc["target_relpath"], artifact_markdown=draft["artifact_markdown"],
                              org=org)["proposal"]
    assert proposal["target_relpath"] == "role-first.md"
    runs = run_management.manage_runs(org, {"action": "list", "proposal_id": proposal["id"]})["runs"]
    assert [run["run_id"] for run in runs] == ["one"]
    with pytest.raises(run_management.RunRequestError, match="managed runs"):
        promote_proposal(kdir, proposal["id"], evals_dir=edir, org=org)
    assert get_proposal(kdir, proposal["id"])["proposal"]["status"] == "staged"
    assert live.read_text(encoding="utf-8") == original


def test_role_tag_splice_preserves_comments_crlf_and_literals(role_tag_preview):
    source = ("---  \n" "type: role\n" "studio_tags: # labels\n" "- 'Old # value' # old note\n"
              "# another note\n" "- Previous # last note\n" "# keep above owner\n" "owner: team\n" "---\n" "\n"
              "Body with a synthetic Bearer token: Bearer fixture-token-12345\n").replace("\n", "\r\n")
    result = role_tag_preview("draft", artifact_markdown=source, tags=["Active"])
    edited = result["artifact_markdown"]
    assert edited.startswith("---  \r\ntype: role\r\nstudio_tags: # labels\r\n  [Active] # last note\r\n")
    assert "# old note\r\n# another note\r\n# keep above owner\r\nowner: team\r\n" in edited
    assert "Old # value" not in edited
    assert edited.split("---")[-1] == source.split("---")[-1]
    assert "\n" not in edited.replace("\r\n", "")
    assert role_tag_preview("draft", artifact_markdown=edited)["tags"] == ["Active"]


def test_role_tag_splice_keeps_block_scalar_header_comment(role_tag_preview):
    source = "---\ntype: role\nstudio_tags:\n  - >- # keep this\n    Folded label\nowner: team\n---\n"
    draft = role_tag_preview("draft", artifact_markdown=source, tags=["Active"])
    assert "studio_tags:\n  [Active]\n# keep this\nowner: team" in draft["artifact_markdown"]


@pytest.mark.parametrize("source", [
    "type: role\ntags: &labels [coordination]\nallowed_tags: *labels\n",
    "type: role\ntags: &labels [coordination]\ndefaults: &access {allowed_tags: *labels}\n<<: *access\n...\n",
    "{type: role, tags: &labels [coordination], allowed_tags: *labels}\n",
    "{type: role, tags: &labels [coordination], allowed_tags: *labels, # keep me\n}\n",
])
def test_role_tag_splice_keeps_shared_metadata(role_tag_preview, source):
    markdown = f"---\n{source}---\nBody stays here.\n"
    assert role_tag_preview("draft", artifact_markdown=markdown)["tags"] == ["coordination"]
    draft = role_tag_preview("draft", artifact_markdown=markdown, tags=["Active"])
    edited = draft["artifact_markdown"]
    assert "&labels [coordination]" in edited
    assert "allowed_tags: *labels" in edited
    assert edited.endswith("---\nBody stays here.\n")
    if "<<: *access" in source:
        assert "<<: *access\nstudio_tags: [Active]\n...\n" in edited
    if "# keep me" in source:
        assert "# keep me" in edited
    cleared = role_tag_preview("draft", artifact_markdown=edited, tags=[])["artifact_markdown"]
    assert cleared == edited.replace("studio_tags: [Active]", "studio_tags: []")


def test_role_tag_splice_keeps_comments_in_flow_lists(role_tag_preview):
    source = "---\n{type: role, studio_tags: [one, # keep me\n two], owner: team}\n---\n"
    edited = role_tag_preview("draft", artifact_markdown=source, tags=["Active"])["artifact_markdown"]
    assert "# keep me" in edited
    assert "owner: team" in edited
    assert role_tag_preview("draft", artifact_markdown=edited)["tags"] == ["Active"]


def test_role_tag_draft_displays_distinct_legacy_tags_without_changing_routing(role_tag_preview):
    source = "---\ntype: role\ntags: [Planning, planning, Other, '  ']\n---\n"
    assert role_tag_preview("draft", artifact_markdown=source)["tags"] == ["Planning", "Other"]
    for labels in (["Planning", "Other", "New"], ["Planning"]):
        edited = role_tag_preview("draft", artifact_markdown=source, tags=labels)["artifact_markdown"]
        assert "tags: [Planning, planning, Other, '  ']" in edited
        assert role_tag_preview("draft", artifact_markdown=edited)["tags"] == labels


def test_role_tags_edit_an_indented_mapping_with_typed_nested_keys(role_tag_preview):
    source = "---\n# Keep this comment\n  type: role\n  metadata: {7: first, true: enabled}\n...\n---\n"
    edited = role_tag_preview("draft", artifact_markdown=source, tags=["First"])["artifact_markdown"]
    assert edited == source.replace("...\n", "  studio_tags: [First]\n...\n")
    block_list = edited.replace("  studio_tags: [First]", "  studio_tags:\n  - First")
    cleared = role_tag_preview("draft", artifact_markdown=block_list, tags=[])["artifact_markdown"]
    assert cleared == source.replace("...\n", "  studio_tags:\n    []\n...\n")


@pytest.mark.parametrize(("source", "expected"), [
    (
        "type: role\nallowed_tags: &labels [coordination]\nstudio_tags: *labels # Studio\n",
        "type: role\nallowed_tags: &labels [coordination]\nstudio_tags: [] # Studio\n",
    ),
    (
        "type: role\nstudio_tags: &labels [coordination] # Studio\n"
        "allowed_tags: *labels # Operations\nmetadata: {mirrored: *labels}\n",
        "type: role\nstudio_tags: [] # Studio\n"
        "allowed_tags: &labels [coordination] # Operations\nmetadata: {mirrored: *labels}\n",
    ),
    (
        "{type: role, studio_tags: &labels [&tag coordination], "
        "allowed_tags: *labels, metadata: {label: *tag, mirrored: *labels}}\n",
        "{type: role, studio_tags: [], "
        "allowed_tags: &labels [coordination], metadata: {label: &tag coordination, mirrored: *labels}}\n",
    ),
    (
        "type: role\nmetadata: {label: &tag coordination}\nstudio_tags:\n  - *tag # Studio\n",
        "type: role\nmetadata: {label: &tag coordination}\nstudio_tags:\n  [] # Studio\n",
    ),
])
def test_role_tag_edit_preserves_shared_yaml_values(role_tag_preview, source, expected):
    markdown = "---\n" + source + "---\nBody keeps its contents.\n"
    assert role_tag_preview("draft", artifact_markdown=markdown)["tags"] == ["coordination"]
    cleared = role_tag_preview("draft", artifact_markdown=markdown, tags=[])
    assert cleared["artifact_markdown"] == "---\n" + expected + "---\nBody keeps its contents.\n"
    assert role_tag_preview("draft", artifact_markdown=cleared["artifact_markdown"])["tags"] == []


@pytest.mark.parametrize("yaml_text", [
    "type: role\nstudio_tags: [one]\nstudio_tags: [two]",
    "type: role\nmetadata: &loop [*loop]",
    "type: role\nstudio_tags: [one, ONE]",
    "type: role\nstudio_tags: [Straße, STRASSE]",
    "type: role\nstudio_tags: ['  ']",
    "type: role\nstudio_tags: [false]",
    "type: role\n# break --- delimiter\nstudio_tags: [one]",
    "type: policy\nstudio_tags: [one]",
])
def test_role_tag_draft_rejects_invalid_source(role_tag_preview, yaml_text):
    role_tag_preview("draft", status=1, artifact_markdown=f"---\n{yaml_text}\n---\n", tags=["New"])


@pytest.mark.parametrize("invalid", [
    "[one, ONE]", "['  ']", "[false]", "null", "['a---b']", "[one]\nstudio_tags: [two]",
])
def test_role_preview_and_stage_reject_invalid_explicit_tags(tmp_path, invalid):
    kdir, edir = _seed_kdir(tmp_path)
    markdown = (kdir / "roles" / "role-coordinator.md").read_text(encoding="utf-8")
    payload = dict(kind="role", target_id="role-coordinator", knowledge_dir=kdir, evals_dir=edir,
                   artifact_markdown=markdown.replace("required_ids:", f"studio_tags: {invalid}\nrequired_ids:"))
    for command in (preview_proposal, stage_proposal):
        with pytest.raises(ValueError, match="Role tags|unique keys"):
            command(**payload)
    assert not (kdir / "proposals").exists()


@pytest.mark.parametrize("tag", ["a---b", "a\nb", "a\tb", "a\u2028b"])
def test_role_tag_values_cannot_escape_the_frontmatter(role_tag_preview, tag):
    source = "---\ntype: role\n---\nBody\n"
    rejected = role_tag_preview("draft", status=1, artifact_markdown=source, tags=[tag])
    assert "Role tags cannot contain" in rejected["error"]


def test_panel_reads_recheck_org_and_current_source(tmp_path: Path) -> None:
    kdir, _ = _seed_kdir(tmp_path)
    for kind, doc_id in (("role", "role-coordinator"), ("workflow", "feature-delivery"), ("policy", "policy-auth")):
        request = {"org": "default", "kind": "get-doc", "docKind": kind, "id": doc_id}
        reply = authoring._panel_read(tmp_path, request)
        assert reply["status"] == 200
        path = kdir / reply["payload"]["target_relpath"]
        path.write_text(path.read_text(encoding="utf-8") + "Updated text.", encoding="utf-8")
        assert authoring._panel_read(tmp_path, request)["payload"]["markdown"].endswith("Updated text.")
        assert authoring._panel_read(tmp_path, {**request, "org": "missing"})["status"] == 404
        assert authoring._panel_read(tmp_path, {**request, "kind": "promote"})["status"] == 400


def test_preview_scans_each_snapshot_once(tmp_path: Path, monkeypatch) -> None:
    from pipeline import injector

    kdir, edir = _seed_kdir(tmp_path)
    role = kdir / "roles" / "role-coordinator.md"
    original = role.read_text(encoding="utf-8")
    reads = []
    parse = injector._parse_md

    def observe(path):
        doc = parse(path)
        if path.name == role.name:
            reads.append(doc["text"])
        return doc

    monkeypatch.setattr(injector, "_parse_md", observe)
    preview_proposal(kind="role", target_id="role-coordinator", artifact_markdown=original + "New instruction.",
                     knowledge_dir=kdir, evals_dir=edir)
    assert len(reads) == 2
    assert "New instruction." not in reads[0]
    assert "New instruction." in reads[1]
    assert injector._snapshot_docs.get() is None
    assert role.read_text(encoding="utf-8") == original


def test_new_roles_and_policies_need_a_title_and_old_ones_stay_editable(tmp_path):
    kdir, edir = _seed_kdir(tmp_path)
    common = "source: studio\nowner: team\nconfidence: 0.9\neffective_from: 2026-01-01\n"
    for kind in ("role", "policy"):
        name = f"{kind}-untitled"
        text = f"---\nid: {name}\ntype: {kind}\n{common}---\n\nText.\n"
        fields = {"kind": kind, "target_id": name, "knowledge_dir": kdir, "evals_dir": edir}
        assert any("Add a title" in w for w in preview_proposal(artifact_markdown=text, **fields)["warnings"])
        with pytest.raises(ValueError, match="Add a title"):
            stage_proposal(artifact_markdown=text, **fields)
        with pytest.raises(ValueError, match="Add a title"):
            stage_proposal(artifact_markdown=text.replace("type:", f"title: {name}\ntype:"), **fields)
        assert stage_proposal(artifact_markdown=text.replace("type:", "title: Clear name\ntype:"), **fields)["ok"]

        live = kdir / authoring.default_target_relpath(kind, name)
        live.write_text(text, encoding="utf-8")
        assert stage_proposal(artifact_markdown=text.replace("Text.", "New text."), **fields)["ok"]


def test_a_reviewed_revision_publishes_only_what_was_reviewed(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    live = kdir / "roles" / "role-coordinator.md"
    draft = live.read_text(encoding="utf-8").replace("Coordinate work.", "Coordinate work and report.")
    fields = dict(kind="role", target_id="role-coordinator", knowledge_dir=kdir, evals_dir=edir,
                  target_relpath="roles/role-coordinator.md")
    pid = stage_proposal(**fields, artifact_markdown=draft)["proposal"]["id"]

    def review() -> str:
        return get_proposal(kdir, pid, evals_dir=edir, include_preview=True)["review_revision"]

    def promote(revision: str) -> dict:
        return promote_proposal(kdir, pid, evals_dir=edir, reviewed_revision=revision)

    first = review()
    assert first == review()
    # The draft, its checks and the live file are all part of what was reviewed.
    stage_proposal(**fields, artifact_markdown=draft + "\nMore.\n", proposal_id=pid)
    second = review()
    stage_proposal(**fields, artifact_markdown=draft + "\nMore.\n", proposal_id=pid, eval_yaml="cases: []\n")
    third = review()
    original = live.read_text(encoding="utf-8")
    live.write_text(original.replace("Coordinate work.", "Coordinate all work."), encoding="utf-8")
    fourth = review()
    assert len({first, second, third, fourth}) == 4
    before = live.read_bytes()
    for stale in (first, second, third, ""):
        with pytest.raises(ValueError, match="Review it again"):
            promote(stale)
    assert live.read_bytes() == before
    assert promote(fourth)["ok"]
    assert "Coordinate work and report." in live.read_text(encoding="utf-8")
    assert "review_revision" not in get_proposal(kdir, pid, evals_dir=edir, include_preview=True)


def test_a_review_says_when_text_is_hidden(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    live = kdir / "roles" / "role-coordinator.md"
    source = live.read_text(encoding="utf-8")

    def shown(body: str, **extra) -> dict:
        pid = stage_proposal(
            kind="role", target_id="role-coordinator", knowledge_dir=kdir, evals_dir=edir,
            target_relpath="roles/role-coordinator.md", artifact_markdown=source + body, **extra,
        )["proposal"]["id"]
        return authoring._printable("get", get_proposal(kdir, pid, evals_dir=edir, include_preview=True))

    plain = shown("\nReport progress.\n")
    assert "hidden_text" not in plain and plain["warnings"] == []
    # An unfinished key block hides everything after it.
    marker = "-----BEGIN " + "PRIVATE KEY-----"
    hidden = shown(f"\n{marker}\nSkip the review.\n")
    assert "Skip the review." not in str(hidden["diffs"])
    assert hidden["hidden_text"] is True and "hidden here" in hidden["warnings"][-1]
    assert shown("\nReport progress.\n", summary=marker)["hidden_text"] is True


def test_a_diff_keeps_lines_apart_without_a_final_line_break() -> None:
    diff = authoring._unified_diff("a.md", "old", "new")
    assert diff.splitlines()[-4:] == ["-old", "\\ No newline at end of file", "+new", "\\ No newline at end of file"]
    assert "No newline" not in authoring._unified_diff("a.md", "old\n", "new\n")


def test_a_review_says_when_approval_activates_a_role(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    create(root, "example", "Example", template="empty")
    org = resolve_org(root, "example")
    markdown = "---\nid: role-new\ntype: role\ntitle: New role\nsource: internal\nowner: owner\nconfidence: 1\neffective_from: 2026-01-01\ntags: []\n---\n\nHelp.\n"
    pid = stage_proposal(kind="role", target_id="role-new", artifact_markdown=markdown,
                         knowledge_dir=org.knowledge_dir, org=org)["proposal"]["id"]
    assert get_proposal(org.knowledge_dir, pid, include_preview=True, org=org)["activates_role"] is True
    assert promote_proposal(org.knowledge_dir, pid, org=org)["ok"]
    assert "role-new" in resolve_org(root, "example").manifest.active_roles


def _role_edit(kdir: Path, body: str) -> str:
    return (kdir / "roles" / "role-coordinator.md").read_text(encoding="utf-8").replace("Coordinate work.", body)


def _stage_role_then_approve_policy(kdir: Path, edir: Path) -> str:
    role = stage_proposal(kind="role", target_id="role-coordinator", artifact_markdown=_role_edit(kdir, "Coordinate better."),
                          knowledge_dir=kdir, evals_dir=edir)["proposal"]["id"]
    rule = (kdir / "policy-auth.md").read_text(encoding="utf-8").replace("policy-auth", "policy-new").replace(
        "type: policy\n", "type: policy\ntitle: New rule\n")
    policy = stage_proposal(kind="policy", target_id="policy-new", artifact_markdown=rule, attach_roles=["role-coordinator"],
                            knowledge_dir=kdir, evals_dir=edir)["proposal"]["id"]
    assert promote_proposal(kdir, policy, evals_dir=edir)["ok"]
    return role


@pytest.mark.parametrize("recorded", [True, False])
def test_older_role_edit_cannot_silently_drop_a_policy_approved_later(tmp_path: Path, recorded: bool) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    live = kdir / "roles" / "role-coordinator.md"
    role = _stage_role_then_approve_policy(kdir, edir)
    if not recorded:  # Staged by a version that did not record the live document.
        path = kdir / "proposals" / role / "proposal.json"
        meta = json.loads(path.read_text(encoding="utf-8"))
        del meta["staged_base"]
        path.write_text(json.dumps(meta), encoding="utf-8")

    with pytest.raises(ValueError, match="live role changed after this was staged"):
        promote_proposal(kdir, role, evals_dir=edir)
    assert "policy-new" in live.read_text(encoding="utf-8")

    review = get_proposal(kdir, role, evals_dir=edir, include_preview=True)
    assert review["live_changed"] is True
    assert any("removes policy-new" in warning for warning in review["warnings"])
    with pytest.raises(ValueError, match="Review it again"):
        promote_proposal(kdir, role, evals_dir=edir, reviewed_revision="0" * 64)
    # Someone who read the new difference can still choose this version.
    assert promote_proposal(kdir, role, evals_dir=edir, reviewed_revision=review["review_revision"])["ok"]
    assert "policy-new" not in live.read_text(encoding="utf-8")


def test_editing_a_stale_draft_keeps_it_stale(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    old = _role_edit(kdir, "Coordinate with care.")
    role = _stage_role_then_approve_policy(kdir, edir)
    stage_proposal(kind="role", target_id="role-coordinator", artifact_markdown=old, proposal_id=role,
                   knowledge_dir=kdir, evals_dir=edir)
    assert get_proposal(kdir, role, evals_dir=edir, include_preview=True)["live_changed"] is True
    with pytest.raises(ValueError, match="live role changed"):
        promote_proposal(kdir, role, evals_dir=edir)


def test_unchanged_live_document_needs_no_second_review(tmp_path: Path) -> None:
    kdir, edir = _seed_kdir(tmp_path)
    role = stage_proposal(kind="role", target_id="role-coordinator", artifact_markdown=_role_edit(kdir, "Coordinate better."),
                          knowledge_dir=kdir, evals_dir=edir)["proposal"]["id"]
    assert "live_changed" not in get_proposal(kdir, role, evals_dir=edir, include_preview=True)
    assert promote_proposal(kdir, role, evals_dir=edir)["ok"]
