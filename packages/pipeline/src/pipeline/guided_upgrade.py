"""Preview and publish a managed companion for an existing guided project.

The original directory workflow and its ID remain valid for automatic sessions.
Only guided metadata and a new managed definition are written. The client cannot
replace a role, policy, instruction, execution limit or folder assignment.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from knowledge.org_schema import OrgTeam, TeamDirectory
import yaml

from . import authoring, orgs
from .guided_setup import managed_frontmatter, validate_managed_packs
from .injector import injection_tags
from .operator_store import _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths
from .role_injection_export import discover_active_docs
from .team_maps import TEAM_DIRECTORY_LIMIT, build_team_map, export_teams, local_team_directory
from .wizard_plan import GeneratedWizardPlan
from .workflow_access import WorkflowAccess, _BASE_POLICIES
from .workflow_controller import STORE_FILENAME
from .workflow_draft import _DraftLoader, validate_candidate


class UpgradeError(ValueError):
    """Safe guidance for the local setup UI."""


@dataclass
class Preview:
    plan: GeneratedWizardPlan
    managed_id: str
    version: str
    originals: dict[Path, bytes]
    writes: dict[Path, bytes]


def _read(path: Path) -> bytes:
    entry = _stat(path)
    with path.open("rb") as stream:
        if not os.path.samestat(entry, os.fstat(stream.fileno())):
            raise UpgradeError("A project file changed. Preview the upgrade again.")
        data = stream.read(TEAM_DIRECTORY_LIMIT + 1)
    if len(data) > TEAM_DIRECTORY_LIMIT:
        raise UpgradeError("A project definition exceeds the size limit.")
    return data


def _handoff_channels(steps: list[str]) -> list[dict]:
    # A receiving step can clarify or comment on its input. Only the preceding
    # author can answer that request. Never infer an all-to-all grant.
    channels = []
    for author, receiver in zip(steps, steps[1:]):
        channels.extend([
            {"from_step_id": receiver, "to_step_id": author, "kinds": ["question", "feedback"]},
            {"from_step_id": author, "to_step_id": receiver, "kinds": ["answer"]},
        ])
    return channels


@contextmanager
def _protect_runs(org: OrgPaths, change: Preview):
    """Changing even a tag alters the instruction digest pinned by an open run."""
    db_path = org.data_dir / STORE_FILENAME
    if not os.path.lexists(db_path):
        yield
        return
    _stat(db_path)
    changed = {p.stem for p in change.writes if p.suffix == ".md"}
    affected_roles = {
        d["id"] for d in discover_active_docs(org.knowledge_dir)
        if d["type"] == "role" and (d["id"] in changed or changed.intersection(d["required_ids"]))
    }
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for (encoded,) in db.execute("SELECT state FROM runs WHERE organization_id=?", (org.org_id,)):
                run = json.loads(encoded)
                if run.get("revoked") or run["status"] not in {"ready", "running", "paused", "completion_pending"}:
                    continue
                if run["workflow_id"] in changed or any(
                    step["role_id"] in affected_roles or changed.intersection(step.get("required_policy_ids", []))
                    for step in run["spec"]["steps"]
                ):
                    raise UpgradeError("Finish the managed run using these roles or policies before upgrading.")
            yield
    except sqlite3.Error:
        raise UpgradeError("Could not verify the project's managed runs. Try again.") from None


def _add_metadata(raw: bytes, previous: dict, metadata: dict) -> bytes:
    """Keep formatting, comments and the full Markdown body of existing cards."""
    additions = {key: value for key, value in metadata.items() if previous.get(key) != value}
    if not additions:
        return raw
    newline = b"\r\n" if raw.partition(b"\n")[0].endswith(b"\r") else b"\n"
    header, delimiter, body = raw.partition(newline + b"---")
    if not delimiter:
        raise UpgradeError("Check the formatting of the guided definitions.")
    # Use the draft editor's safe loader and YAML source positions. Replace
    # only an empty list's value, preserving inline comments and quoting.
    source = header.decode("utf-8")
    loader = _DraftLoader(source)
    try:
        node = loader.get_single_node()
        if not isinstance(node, yaml.MappingNode) or loader.construct_document(node) != previous:
            raise UpgradeError("Check the formatting of the guided definitions.")
        for key, value in reversed(node.value):
            if key.value in additions:
                replacement = yaml.safe_dump(additions.pop(key.value), default_flow_style=True, width=4096)
                source = source[:value.start_mark.index] + replacement.strip() + source[value.end_mark.index:]
    finally:
        loader.dispose()
    result = source.encode("utf-8")
    if additions:
        fields = yaml.safe_dump(additions, sort_keys=False, allow_unicode=True).rstrip().encode("utf-8")
        result += newline + fields.replace(b"\n", newline)
    result += delimiter + body
    parsed, _ = authoring._parse_doc(result.decode("utf-8").replace("\r\n", "\n"))
    if parsed != {**previous, **metadata}:
        raise UpgradeError("The original guided definition could not be preserved.")
    return result


def _plan(org: OrgPaths, team: OrgTeam, docs: dict, options: dict,
          originals: dict[Path, bytes], writes: dict[Path, bytes]) -> GeneratedWizardPlan:
    """Reconstruct the reviewed plan from the live definitions, preserving local edits."""
    tags = options.get("tags", {})
    allowed = options.get("allowed_tags", {})
    if (not isinstance(tags, dict) or not isinstance(allowed, dict)
            or options.keys() - {"tags", "allowed_tags", "channels"}):
        raise UpgradeError("Only tag lists and communication channels can be customized.")
    cards = {}

    def card(kind: str, key: str):
        doc = docs.get(key)
        if not doc or doc["type"] != kind or key in org.manifest.excluded_ids:
            raise UpgradeError("Check the team's active workflow, roles and policies.")
        path = org.knowledge_dir / authoring.default_target_relpath(kind, key)
        if doc["path"] != path:
            raise UpgradeError("A project definition has moved. Check it in Studio.")
        raw = originals[path] = _read(path)
        fm, body = authoring._parse_doc(raw.decode("utf-8").replace("\r\n", "\n"))
        if (fm.get("id") != key or fm.get("source") != "guided-setup" or fm.get("type") != kind
                or fm.get("organization_id") != org.org_id or not isinstance(fm.get("name"), str)):
            raise UpgradeError("Only definitions created by guided setup can be upgraded.")
        cards[key] = (path, fm)
        return fm, body

    flow, _ = card("workflow", org.manifest.default_workflow)
    steps = flow["steps"]
    if (flow.get("schema_version") is not None or "communication" in flow
            or not set(steps) <= set(org.manifest.active_roles)):
        raise UpgradeError("Choose a guided session workflow with active roles.")
    roles = []
    policy_ids = []
    for rid in steps:
        role, body = card("role", rid)
        required = role.get("required_ids", [])
        if not set(_BASE_POLICIES) <= set(required):
            raise UpgradeError("Restore the mandatory policies before upgrading.")
        linked = [pid for pid in required if pid not in _BASE_POLICIES]
        policy_ids.extend(linked)
        roles.append({
            "id": rid, "name": role["name"],
            "instructions": body.removeprefix(f"# {role['name']}\n").strip(),
            "output_contract": role.get("output_contract"), "required_ids": linked,
            "tags": role.get("tags") or tags.get(rid, [rid.removeprefix("role-")]),
        })
    policies = []
    for pid in dict.fromkeys(policy_ids):
        policy, body = card("policy", pid)
        policies.append({
            "id": pid, "name": policy["name"], "body": body,
            "tags": policy.get("tags") or tags.get(pid, [pid.removeprefix("policy-")]),
        })
    if tags.keys() - {*steps, *policy_ids} or allowed.keys() - set(steps):
        raise UpgradeError("Tag settings must reference this guided team's own definitions.")
    # Infer allowed_tags only from already required policies. A tag shared with
    # another active note would silently widen optional injection, so omit it.
    by_policy = {}
    for pid in policy_ids:
        original = cards[pid][1]
        # Preserve the legacy ID-based suggestion when neither field was present.
        by_policy[pid] = (injection_tags(original) if "injection_tags" in original or "tags" in original
                          else [pid.removeprefix("policy-")])
    for role in roles:
        rid = role["id"]
        fm = cards[rid][1]
        if "allowed_tags" in fm or rid in allowed:
            role["allowed_tags"] = fm.get("allowed_tags", allowed.get(rid))
            continue
        other_tags = {tag for key, doc in docs.items() if doc["type"] not in {"workflow", "role"}
                      and key not in fm["required_ids"] for tag in injection_tags(doc["frontmatter"])}
        role["allowed_tags"] = list(dict.fromkeys(
            tag for pid in role["required_ids"] for tag in by_policy[pid] if tag not in other_tags
        ))[:12]

    plan = GeneratedWizardPlan.model_validate({
        "team_name": team.name, "roles": roles, "policies": policies,
        "workflow": {"id": flow["id"], "name": flow["name"], "steps": steps,
                     "channels": options.get("channels", _handoff_channels(steps))},
    })
    for item in [*plan.roles, *plan.policies, plan.workflow]:
        path, fm = cards[item.id]
        metadata = {"tags": (fm.get("tags") or ["workflow"]) if item is plan.workflow else item.tags}
        if fm["type"] == "role":
            metadata["allowed_tags"] = item.allowed_tags
        elif fm["type"] == "policy" and "injection_tags" not in fm and fm.get("tags") != item.tags:
            metadata["injection_tags"] = injection_tags(fm)
        updated = _add_metadata(originals[path], fm, metadata)
        if updated != originals[path]:
            writes[path] = updated
    return plan


def _prepare(org: OrgPaths, options: dict) -> Preview | str:
    manifest = org.manifest
    if org.knowledge_dir != org.org_root / "knowledge" or org.data_dir != org.org_root / "data":
        raise UpgradeError("Only local guided project directories can be upgraded.")
    directory = local_team_directory(org.org_root, require_valid=True)
    team = next((t for t in directory.teams if t.id == org.org_id), None) if directory else None
    if (not team or not team.derive_roles or manifest.default_workflow not in team.workflow_ids
            or any(t.id == org.org_id for t in manifest.teams)):
        return "unavailable"

    knowledge = org.knowledge_dir
    _stat(knowledge, directory=True)
    orgs.validate_template_tree(knowledge)
    docs = {d["id"]: d for d in discover_active_docs(knowledge)}
    primary_id = manifest.default_workflow
    primary = docs.get(primary_id)
    if not primary or primary["frontmatter"].get("source") != "guided-setup":
        return "unavailable"
    managed_id = f"{primary_id}-v2"
    managed_path = knowledge / authoring.default_target_relpath("workflow", managed_id)
    if managed_id in team.workflow_ids and managed_id in docs:
        existing = docs[managed_id]["frontmatter"]
        if (existing.get("type") == "workflow" and existing.get("source") == "guided-setup"
                and existing.get("organization_id") == org.org_id and existing.get("schema_version") == 2
                and docs[managed_id]["path"] == managed_path):
            validate_candidate(knowledge, existing)
            return "current"
    if (os.path.lexists(managed_path) or managed_id in docs or managed_id in manifest.excluded_ids
            or any(managed_id in t.workflow_ids for t in [*directory.teams, *manifest.teams])):
        raise UpgradeError("A managed workflow with this ID already exists. Check it in Studio.")
    orgs._require_untracked(org.code_root, org.org_root)
    mandatory = WorkflowAccess(org).shared_policies()
    manifest_path = org.org_root / "org.yaml"
    teams_path = org.data_dir / "teams.yaml"
    originals = {path: _read(path) for path in (manifest_path, teams_path)}
    writes = {}
    plan = _plan(org, team, docs, options, originals, writes)
    managed = managed_frontmatter(org.org_id, plan)
    if managed["id"] != managed_id:
        raise UpgradeError("The generated workflow ID changed. Preview again.")
    validate_candidate(knowledge, managed)
    current = build_team_map(knowledge, active_role_ids=manifest.active_roles,
                             excluded_ids=manifest.excluded_ids, organization_id=org.org_id)
    projected = export_teams([team], current)[0]
    if projected["workflow_ids"] != team.workflow_ids or not set(plan.workflow.steps) <= set(projected["role_ids"]):
        raise UpgradeError("Restore the team's active workflows before upgrading.")
    writes[managed_path] = authoring._render_doc(managed, f"# {managed['name']}").encode("utf-8")
    # Check the exact new instructions against the managed dispatch budget.
    # Only local published Markdown goes into this short-lived snapshot.
    with TemporaryDirectory(prefix="guided-review-") as tmp:
        snapshot = Path(tmp)
        for path in [*knowledge.rglob("*.md"), managed_path]:
            relative = path.relative_to(knowledge)
            if "proposals" in relative.parts:
                continue
            target = snapshot / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(writes[path] if path in writes else _read(path))
        validate_managed_packs(snapshot, managed, mandatory_policy_ids=mandatory)
    updated = team.model_copy(update={"workflow_ids": [*team.workflow_ids, managed_id]})
    result = TeamDirectory(teams=[updated if t.id == team.id else t for t in directory.teams])
    writes[teams_path] = yaml.safe_dump(result.model_dump(mode="json"), sort_keys=False,
                                        allow_unicode=True).encode("utf-8")
    if len(writes[teams_path]) > TEAM_DIRECTORY_LIMIT:
        raise UpgradeError("The upgraded team would exceed the team directory size limit.")
    # Bind the preview to both inputs and exact output, including all grants.
    revisions = [[(p.relative_to(org.org_root).as_posix(), hashlib.sha256(b).hexdigest())
                  for p, b in files.items()] for files in (originals, writes)]
    version = hashlib.sha256(json.dumps(revisions).encode()).hexdigest()
    return Preview(plan, managed_id, version, originals, writes)


def upgrade(root: Path, selected_org: str, request: dict) -> dict:
    from .team_setup import _slug, _team_data_lock, _team_scope

    authoring._require_host_authoring()
    action = request.get("action")
    fields = {"action", "team_id"} | ({"version"} if action == "apply" else set())
    if (action not in ("preview", "apply") or request.keys() - {"settings"} != fields
            or not isinstance(request.get("settings", {}), dict)):
        raise UpgradeError("Choose a guided upgrade preview or confirm a reviewed version.")
    if _slug(selected_org) == "default" or _slug(request["team_id"]) != selected_org:
        raise UpgradeError("Select the original team in its own guided organization.")
    org_root, manifest = _team_scope(root, selected_org)
    if (not manifest or manifest.template or not manifest.target_repo or manifest.status != "active"
            or not manifest.default_workflow):
        if action == "preview":
            return {"ok": True, "status": "unavailable"}
        raise UpgradeError("Only an active guided project can be upgraded.")
    settings = request.get("settings", {})
    if action == "preview":
        change = _prepare(resolve_org(root, selected_org), settings)
        if isinstance(change, str):
            return {"ok": True, "status": change}
        return {"ok": True, "status": "available", "version": change.version,
                "managed_id": change.managed_id, "plan": change.plan.model_dump(mode="json")}

    with _team_data_lock(root, org_root) as teams, authoring._authoring_data_lock(org_root / "data"):
        org = resolve_org(root, selected_org)
        if org.manifest != manifest:
            raise UpgradeError("The organization changed. Preview the upgrade again.")
        change = _prepare(org, settings)
        if isinstance(change, str) or change.version != request["version"]:
            raise UpgradeError("The project or settings changed. Preview the upgrade again.")
        if (any(_read(p) != b for p, b in change.originals.items())
                or any(os.path.lexists(p) for p in change.writes if p not in change.originals)):
            raise UpgradeError("A project file changed. Preview the upgrade again.")
        # Publish team membership last under both locks. Studio's promotion
        # transaction restores the original bytes on any failed write.
        with _protect_runs(org, change):
            authoring._apply_promotion(
                [(p, b) for p, b in change.writes.items() if p != teams],
                (teams, change.originals[teams], change.writes[teams]),
            )
    return {"ok": True, "status": "upgraded", "managed_id": change.managed_id}
