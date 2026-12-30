"""Materialize a reviewed guided project plan in the private organization stage."""

from collections.abc import Iterable
from datetime import date
import os
from pathlib import Path

from knowledge.org_schema import OrgTeam, TeamDirectory
from knowledge.schema import validate_frontmatter
import yaml

from .authoring import _render_doc, default_target_relpath
from .operator_store import _stat
from .org_resolver import confined_path
from .team_maps import build_team_map, export_teams
from .wizard_plan import WizardPlan
from .workflow_access import _BASE_POLICIES
from .workflow_controller import PACK_BYTES, provider_binding
from .workflow_draft import _validate_candidate
from .workflow_engine import _assignment_record
from .workflow_guard import build_assignment_pack
from .workflow_proposal import managed_workflow_fields


def _card_frontmatter(org_id: str, kind: str, card_id: str, name: str, **metadata: object) -> dict:
    return {
        "id": card_id,
        "type": kind,
        "name": name,
        "source": "guided-setup",
        "owner": "local",
        "confidence": 1.0,
        "effective_from": date.today().isoformat(),
        "organization_id": org_id,
        **metadata,
    }


def _write_card(knowledge: Path, frontmatter: dict, body: str) -> None:
    validate_frontmatter(frontmatter)
    path = knowledge / default_target_relpath(frontmatter["type"], frontmatter["id"])
    path.write_text(_render_doc(frontmatter, body), encoding="utf-8")


def managed_frontmatter(org_id: str, plan: WizardPlan) -> dict:
    """Compile and validate the guided plan through the Studio workflow gates."""
    flow = plan.workflow
    roles = {role.id: role for role in plan.roles}
    steps = [
        {"step_id": role_id, "role_id": role_id,
         "required_policy_ids": [*_BASE_POLICIES, *roles[role_id].required_ids],
         "output_contract": roles[role_id].output_contract}
        for role_id in flow.steps
    ]
    edges = [channel.model_dump() for channel in flow.channels]
    frontmatter = _card_frontmatter(
        org_id, "workflow", f"{flow.id}-v2", f"{flow.name[:86].rstrip()} (managed)",
        tags=["workflow"], **managed_workflow_fields(steps, edges),
    )
    policies = set(_BASE_POLICIES) | {policy.id for policy in plan.policies}
    _validate_candidate(frontmatter, (org_id, set(roles), policies))
    return frontmatter


def validate_managed_packs(
    knowledge: Path, managed: dict, *, mandatory_policy_ids: Iterable[str] = (),
) -> None:
    """Check each step's required knowledge with a representative first-attempt dispatch."""
    restrictions = [{"required_policy_ids": sorted(set(_BASE_POLICIES).union(mandatory_policy_ids))}]
    org_id = managed["organization_id"]
    run = {
        "organization_id": org_id, "team_id": org_id, "run_id": "0" * 32,
        "version": 1, "revision": 1, "snapshot_digest": "sha256:" + "0" * 64,
    }
    provider = provider_binding(org_id, "codex-local", "guided-project-model")
    actions = ["read", "submit", "reject"]
    if managed["communication"]["edges"]:
        actions.append("message")
    for step in managed["steps"]:
        paths = step["exclusive_paths"]
        # Guided steps start without project inputs or a corrective handoff.
        # Runtime checks still bound the task and inputs supplied at dispatch.
        assignment = _assignment_record(
            run, step, step["role_id"], provider, 1, predecessor=[], paths=paths,
            actions=[*actions, "propose_patch"] if paths else actions,
        )
        assignment.update(rejected_submissions=[], rejection_findings=[])
        build_assignment_pack(
            knowledge, role_id=step["role_id"], task="", max_pack_bytes=PACK_BYTES, budget_notes=0,
            assignment=assignment, restrictions=restrictions, provider="openai",
        )


def stage_guided_plan(root: Path, stage: Path, manifest: dict, plan: WizardPlan) -> None:
    org_id = manifest["id"]
    knowledge = stage / "knowledge"
    (knowledge / "roles").mkdir()
    (knowledge / "workflows").mkdir()
    (stage / "data").mkdir()
    for policy in plan.policies:
        tags = policy.tags if "tags" in policy.model_fields_set else [policy.id.removeprefix("policy-")]
        _write_card(knowledge, _card_frontmatter(org_id, "policy", policy.id, policy.name, tags=tags, injection_tags=[]), policy.body)
    for policy_id, version in _BASE_POLICIES.items():
        relative = f"shared/policies/{policy_id}/{version}.md"
        source = confined_path(root, relative)
        if source != root / relative:
            raise ValueError("Unsafe mandatory policy source")
        entry = _stat(source)
        with source.open("rb") as stream:
            if not os.path.samestat(entry, os.fstat(stream.fileno())):
                raise ValueError("Mandatory policy source changed while opening")
            content = stream.read(65537)
        if len(content) > 65536:
            raise ValueError("Mandatory policy source exceeds the size limit")
        (knowledge / f"{policy_id}.md").write_bytes(content)
    for role in plan.roles:
        tags = role.tags if "tags" in role.model_fields_set else [role.id.removeprefix("role-")]
        frontmatter = _card_frontmatter(
            org_id, "role", role.id, role.name, tags=tags, allowed_tags=role.allowed_tags,
            required_ids=[*_BASE_POLICIES, *role.required_ids],
            routing_keywords=[role.name], output_contract=role.output_contract,
        )
        _write_card(knowledge, frontmatter, f"# {role.name}\n\n{role.instructions}")
    flow = plan.workflow
    legacy = _card_frontmatter(org_id, "workflow", flow.id, flow.name, tags=["workflow"], steps=flow.steps)
    _write_card(knowledge, legacy, f"# {flow.name}")
    managed = managed_frontmatter(org_id, plan)
    _write_card(knowledge, managed, f"# {managed['name']}")
    validate_managed_packs(knowledge, managed)
    team = OrgTeam(
        id=org_id, name=plan.team_name, derive_roles=True,
        role_ids=flow.steps, workflow_ids=[flow.id, managed["id"]],
    )
    active_roles = [role.id for role in plan.roles]
    current = build_team_map(knowledge, active_role_ids=active_roles, organization_id=org_id)
    actual = export_teams([team], current)[0]
    installed = {role["id"]: set(role["policies"]) for role in current["roles"]}
    expected = {role.id: {*_BASE_POLICIES, *role.required_ids} for role in plan.roles}
    if (actual["workflow_ids"] != team.workflow_ids or actual["role_ids"] != team.role_ids
            or installed != expected or set(active_roles) != set(team.role_ids)):
        raise ValueError("Guided team does not resolve to the reviewed workflow, roles and safeguards")
    directory = TeamDirectory(teams=[team])
    content = yaml.safe_dump(directory.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
    (stage / "data" / "teams.yaml").write_text(content, encoding="utf-8")
    manifest.update(
        default_workflow=flow.id,
        active_roles=active_roles,
        shared_policies=[
            {"id": policy_id, "version": version, "mode": "mandatory"}
            for policy_id, version in _BASE_POLICIES.items()
        ],
    )
