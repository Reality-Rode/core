"""Review and transfer portable teams, workflows, roles and policies between organizations."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml
from knowledge.org_schema import OrgManifest, OrgTeam, TeamDirectory
from knowledge.schema import validate_frontmatter

from . import authoring
from .pack_workflow import portable_workflow, workflow_participants, workflow_refs, remap_workflow
from .team_maps import TEAM_DIRECTORY_LIMIT, installed_teams, local_team_directory
from .team_setup import _team_data_lock
from .injector import _is_temporally_active, _load_frontmatter, _superseded_targets, injection_tags
from .operator_store import _plain_directory, _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths, validate_slug
from .records_location import record_root
from .redaction import redact_text
from .workflow_draft import _parse_sections


_LIMIT = 256 * 1024
_MAX_ITEMS = 64
_ORG_LIMIT = 2 * 1024 * 1024
_ORG_ITEMS = 512
_MAX_ID = 100
_KINDS = {"role", "policy", "workflow", "team", "procedure"}
_FIELDS = {
    "id", "type", "title", "name", "department", "source", "owner", "confidence", "effective_from",
    "effective_to", "tags", "description", "injection_tags", "required_ids", "allowed_tags", "forbidden", "model_hint",
    "model_hints", "provider_preferences", "output_contract", "routing_keywords", "routing_exclusions",
}
_LOCAL_FIELDS = {"organization_id", "active", "preview_only", "supersedes", "private", "portable"}
_FEEDBACK = "policy-feedback-"
_PROTECTED = {*authoring.PROTECTED_SECURITY_POLICIES, "policy-studio-authorization"}
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|\Z)", re.MULTILINE | re.DOTALL)
_HEX = re.compile(r"[0-9a-f]{64}")
_MACHINE_PATH = re.compile(r"(?i)(?<!\w)[a-z]:[\\/]|\\\\[a-z0-9.]|(?:~|/(?:home|users|mnt|volumes|private|var|tmp|opt|etc))/")
_JOURNAL = authoring.PACK_JOURNAL


@dataclass(frozen=True)
class Definition:
    meta: dict
    body: str

    @property
    def id(self) -> str:
        return self.meta["id"]

    @property
    def kind(self) -> str:
        return self.meta.get("type", "")

    @property
    def required(self) -> list[str]:
        raw = self.meta.get("required_ids", [])
        if not isinstance(raw, list) or len(raw) > _MAX_ITEMS:
            raise ValueError("Invalid pack dependency list")
        refs = [_id(value) for value in raw]
        if len(set(refs)) != len(refs):
            raise ValueError("Duplicate pack dependency")
        return refs


@dataclass
class Catalog:
    active: dict[str, Definition]
    reserved: set[str]
    local_only: set[str]
    fingerprint: list


def _id(value: object) -> str:
    if not isinstance(value, str) or len(value) > _MAX_ID or redact_text(value) != value:
        raise ValueError("Invalid pack item ID")
    try:
        return validate_slug(value)
    except ValueError:
        raise ValueError("Invalid pack item ID") from None


def _kind(value: object) -> str:
    if not isinstance(value, str) or value not in _KINDS:
        raise ValueError("Unsupported pack item type")
    return value


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _bytes(value: object, limit: int = _LIMIT) -> bytes:
    if not isinstance(value, str):
        raise ValueError("Pack content must be UTF-8 text")
    try:
        encoded = value.encode("utf-8")
    except UnicodeError:
        raise ValueError("Pack content must be UTF-8 text") from None
    if len(encoded) > limit or "\x00" in value:
        raise ValueError("Pack content is too large or contains invalid text")
    return encoded


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate pack JSON key")
        result[key] = value
    return result


def _constant(_value: str) -> None:
    raise ValueError("Invalid pack JSON number")


def _load(content: object) -> object:
    _bytes(content, _ORG_LIMIT)
    # Count structural delimiters before parsing. JSON strings may contain both.
    depth = 0
    quoted = False
    escaped = False
    for char in content:
        if escaped:
            escaped = False
        elif char == '"':
            quoted = not quoted
        elif quoted:
            escaped = char == "\\"
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
        if depth > 12:
            raise ValueError("Pack JSON is nested too deeply")
    try:
        return json.loads(content, object_pairs_hook=_unique, parse_constant=_constant)
    except (json.JSONDecodeError, RecursionError):
        raise ValueError("Invalid pack JSON") from None


def _shape(value: object, fields: set[str]) -> dict:
    if not isinstance(value, dict) or value.keys() != fields:
        raise ValueError("Invalid pack fields")
    return value


def _items(value: object, limit: int = _MAX_ITEMS) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid pack item list")
    return value


def _document(markdown: str, *, strict: bool = False) -> Definition | None:
    text = markdown.replace("\r\n", "\n")
    match = _FRONTMATTER.match(text)
    if not match:
        return None
    if strict:
        try:
            meta, _ = _parse_sections(match[1])
        except ValueError:
            raise ValueError("Pack definitions need unambiguous YAML frontmatter") from None
    else:
        meta = _load_frontmatter(match[1])
    return Definition(meta, text[match.end():].strip()) if isinstance(meta, dict) else None


def _validate_portable(doc: Definition) -> None:
    try:
        validate_frontmatter(doc.meta)
    except ValueError:
        raise ValueError("Invalid role or policy frontmatter") from None
    for field in ("title", "name", "department", "description"):
        if field in doc.meta and not isinstance(doc.meta[field], str):
            raise ValueError("Invalid document title or department")
    exclusions = doc.meta.get("routing_exclusions", [])
    if not isinstance(exclusions, list) or any(not isinstance(value, str) for value in exclusions):
        raise ValueError("Invalid routing exclusions")
    hints = doc.meta.get("model_hints", {})
    if (not isinstance(hints, dict) or not all(isinstance(key, str) for key in hints)
            or len({key.strip().lower() for key in hints}) != len(hints)):
        raise ValueError("Duplicate or invalid model provider keys")
    doc.required
    if not doc.body or not _is_temporally_active(doc.meta, date.today().isoformat()):
        raise ValueError("Pack definitions must have content and be currently effective")


def _render(doc: Definition) -> str:
    markdown = authoring._render_doc(dict(sorted(doc.meta.items())), doc.body)
    frontmatter = _FRONTMATTER.match(markdown)
    # An older installation that imports the pack ends the frontmatter at any triple hyphen.
    if frontmatter is None or "---" in frontmatter[1]:
        raise ValueError("Pack frontmatter cannot contain a triple hyphen")
    return markdown


def _scan(markdown: str, *, workflow: bool = False) -> None:
    _bytes(markdown)
    if workflow and "token_" in markdown and (header := _FRONTMATTER.match(markdown)):
        # Only actual integer watchdog budgets can bypass the generic credential
        # heuristic. Identical text in a multiline scalar or the body still scans.
        tree = yaml.compose(header[1], Loader=yaml.SafeLoader)
        if isinstance(tree, yaml.MappingNode):
            for key, config in tree.value:
                if key.value != "watchdog" or not isinstance(config, yaml.MappingNode):
                    continue
                for field, value in config.value:
                    if (field.value in ("token_warn", "token_limit")
                            and isinstance(value, yaml.ScalarNode)
                            and value.tag == "tag:yaml.org,2002:int" and value.value.isdecimal()):
                        start = header.start(1) + field.start_mark.index
                        end = header.start(1) + field.end_mark.index
                        markdown = markdown[:start] + "x" * (end - start) + markdown[end:]
    if redact_text(markdown) != markdown or _MACHINE_PATH.search(markdown):
        raise ValueError("Pack definitions contain detected sensitive text or a machine path")


def _portable(doc: Definition) -> Definition:
    if doc.kind == "workflow":
        if _superseded_targets(doc.meta.get("supersedes")) or not _is_temporally_active(doc.meta, date.today().isoformat()):
            raise ValueError("Workflow must be active without supersession")
        workflow = Definition(portable_workflow(doc.meta), doc.body)
        _scan(_render(workflow), workflow=True)
        return workflow
    if doc.meta.keys() - _FIELDS - _LOCAL_FIELDS or _superseded_targets(doc.meta.get("supersedes")):
        raise ValueError(f"{doc.id} contains unsupported metadata or supersession")
    meta = {key: value for key, value in doc.meta.items() if key in _FIELDS and value is not None}
    # The portable source and ID no longer identify chat feedback.
    if doc.kind == "policy" and (doc.id.startswith(_FEEDBACK) or meta.get("source") == "role-feedback"):
        meta["injection_tags"] = injection_tags(meta)
    # Author and system provenance belong to the source organization.
    meta.update(source="organization-pack", owner="organization")
    portable = Definition(meta, doc.body)
    _validate_portable(portable)
    _scan(_render(portable))
    return portable


def _protected(org: OrgPaths) -> set[str]:
    pins = org.manifest.shared_policies if org.manifest else []
    return _PROTECTED | {pin.id for pin in pins if pin.mode == "mandatory"}


def _protected_match(org: OrgPaths, doc: Definition) -> None:
    pins = org.manifest.shared_policies if org.manifest else []
    matches = [pin for pin in pins if pin.id == doc.id and pin.mode == "mandatory"]
    if not matches:
        return
    if len(matches) != 1 or not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]{0,63}", matches[0].version):
        raise ValueError(f"Invalid mandatory policy pin: {doc.id}")
    path = org.code_root / "shared" / "policies" / doc.id / f"{matches[0].version}.md"
    _plain_directory(path.parent)
    _stat(path)
    pinned = _document(path.read_text(encoding="utf-8-sig"))
    if pinned != doc:
        raise ValueError(f"Mandatory policy differs from its pin: {doc.id}")


def _local_exclusions(org: OrgPaths, paths: dict[str, str], fingerprint: list) -> set[str]:
    config = record_root(org.org_root) / "data" / "pack-exclusions.txt"
    local = set()
    if os.path.lexists(config):
        _plain_directory(config.parent)
        _stat(config)
        content = config.read_text(encoding="utf-8-sig")
        fingerprint.append(["/pack-exclusions.txt", _digest(_bytes(content))])
        local.update(_id(line.strip()) for line in content.splitlines() if line.strip() and not line.lstrip().startswith("#"))
    # The default library uses local Git exclusions for personal definitions.
    # A named organization's whole tree can be ignored and owns its own list.
    if org.manifest is None and paths and (org.code_root / ".git").exists():
        result = subprocess.run(
            ["git", "check-ignore", "-z", "--stdin"], cwd=org.code_root,
            input=b"\x00".join(path.encode("utf-8") for path in paths) + b"\x00",
            capture_output=True, timeout=10, check=False,
        )
        if result.returncode not in {0, 1}:
            raise ValueError("Unable to check library publication exclusions")
        local.update(paths[path] for path in result.stdout.decode("utf-8").split("\x00") if path in paths)
    fingerprint.append(["/local-only", sorted(local)])
    return local


def _catalog(org: OrgPaths) -> Catalog:
    knowledge = org.org_root / "knowledge"
    if knowledge != org.knowledge_dir:
        raise ValueError("Organization knowledge directory must be local")
    _plain_directory(knowledge)
    manifest = org.manifest
    excluded = set(manifest.excluded_ids) if manifest else set()
    role_ids = set(manifest.active_roles) if manifest else set()
    reserved = excluded | role_ids
    fingerprint = []
    docs = {}
    paths = {}
    duplicates = set()
    today = date.today().isoformat()
    for directory, folders, filenames in knowledge.walk():
        folders[:] = sorted(name for name in folders
                            if name.casefold() != "proposals" and not name.startswith("."))
        for folder in folders:
            _stat(directory / folder, directory=True)
        for filename in sorted(filenames):
            if not filename.endswith(".md") or filename.startswith("."):
                continue
            path = directory / filename
            _stat(path)
            reserved.add(path.stem.casefold())
            content = path.read_bytes()
            fingerprint.append([path.relative_to(knowledge).as_posix(), _digest(content)])
            doc = _document(content.decode("utf-8-sig"))
            if doc is None or not isinstance(doc.meta.get("id"), str):
                continue
            reserved.add(doc.id.casefold())
            paths[path.relative_to(org.org_root).as_posix()] = doc.id
            if doc.id in docs:
                duplicates.add(doc.id)
            docs[doc.id] = doc
    superseded = set()
    pending = [ref for doc in docs.values() if _is_temporally_active(doc.meta, today)
               for ref in _superseded_targets(doc.meta.get("supersedes"))]
    while pending:
        ref = pending.pop()
        if ref not in superseded:
            superseded.add(ref)
            if ref in docs:
                pending.extend(_superseded_targets(docs[ref].meta.get("supersedes")))
    reserved.update(ref.casefold() for ref in superseded)
    active = {
        key: doc for key, doc in docs.items()
        if key not in excluded | superseded | duplicates
        and _is_temporally_active(doc.meta, today) and doc.meta.get("active", True) is True
        and doc.meta.get("preview_only") is not True and doc.meta.get("organization_id", org.org_id) == org.org_id
        and (not manifest or doc.kind != "role" or key in role_ids)
    }
    if manifest:
        path = org.org_root / "org.yaml"
        _stat(path)
        fingerprint.append(["/org.yaml", _digest(path.read_bytes())])
    local_only = _local_exclusions(org, paths, fingerprint)
    local_only.update(doc.id for doc in docs.values() if doc.meta.get("private") is True or doc.meta.get("portable") is False)
    return Catalog(active, reserved | local_only, local_only, sorted(fingerprint))


def _roots(kind: str, key: str, team: OrgTeam | None) -> list[tuple[str, str]]:
    if team is None:
        return [(kind, key)]
    return [("workflow", flow) for flow in team.workflow_ids] + [("role", role) for role in team.role_ids]


def _roster(team: OrgTeam, docs: dict[str, Definition], *, exporting: bool, allow_empty: bool = False) -> OrgTeam:
    # Stored derived rosters can lag behind a workflow edit. Match export_teams.
    participants = {}
    for workflow_id in team.workflow_ids:
        doc = docs.get(workflow_id)
        if not doc or doc.kind != "workflow":
            raise ValueError(f"Missing team workflow: {workflow_id}")
        participants.update(dict.fromkeys(workflow_participants(doc.meta)))
    if team.derive_roles and exporting:
        team = team.model_copy(update={"role_ids": list(participants)})
    if ((not team.role_ids and not allow_empty) or not participants.keys() <= set(team.role_ids)
            or team.derive_roles and team.role_ids != list(participants)):
        raise ValueError("Team roster is incomplete or inconsistent with workflow participants")
    return team


def _team_item(team: OrgTeam) -> dict:
    markdown = json.dumps(team.model_dump(mode="json"), ensure_ascii=False, indent=2)
    _scan(markdown)
    return {"kind": "team", "id": team.id, "markdown": markdown, "sha256": _digest(_bytes(markdown))}


def _read_team(item: object, key: str) -> OrgTeam:
    row = _shape(item, {"kind", "id", "markdown", "sha256"})
    if row["kind"] != "team" or row["id"] != key or row["sha256"] != _digest(_bytes(row["markdown"])):
        raise ValueError("Invalid team identity or digest")
    team = _parse_team(row["markdown"])
    if team.id != key:
        raise ValueError("Team does not match the selected root")
    return team


def _parse_team(markdown: str) -> OrgTeam:
    try:
        team = OrgTeam.model_validate(_load(markdown), strict=True)
    except ValueError:
        raise ValueError("Invalid team definition") from None
    for key in [team.id, *team.role_ids, *team.workflow_ids]:
        _id(key)
    if len(team.name) > 100 or not team.name.isprintable():
        raise ValueError("Enter a printable team name of at most 100 characters")
    _scan(team.name)
    return team


def _map_team(team: OrgTeam, mapped: dict[str, str], existing: dict[str, OrgTeam], reserved: set[str]) -> dict:
    candidate = team.model_copy(update={
        "role_ids": [mapped[key] for key in team.role_ids],
        "workflow_ids": [mapped[key] for key in team.workflow_ids],
    })
    first_free = None
    for index in range(1000):
        key = team.id if index == 0 else team.id[:_MAX_ID - 14].rstrip("-") + "-imported" + (f"-{index}" if index > 1 else "")
        if key in reserved:
            continue
        proposed = candidate.model_copy(update={"id": key})
        current = existing.get(key)
        if current is None:
            if first_free is None:
                first_free = proposed
            if not index:
                break
        elif current == proposed or (current.derive_roles and proposed.derive_roles
                                    and current.name == proposed.name and current.workflow_ids == proposed.workflow_ids):
            return {"kind": "team", "id": team.id, "target_id": key, "action": "reuse",
                    "markdown": _team_item(proposed)["markdown"]}
    if first_free is None:
        raise ValueError("No free team ID")
    return {"kind": "team", "id": team.id, "target_id": first_free.id,
            "action": "create" if first_free.id == team.id else "rename",
            "markdown": _team_item(first_free)["markdown"]}


def _ordered(
    roots: list[tuple[str, str]], docs: dict[str, Definition], external: set[str],
    blocked: frozenset | set = frozenset(), *, with_tags: bool = False, limit: int = _MAX_ITEMS,
) -> tuple[list[Definition], set[str]]:
    ordered = []
    visited = set()
    visiting = set()
    needed = set()

    def visit(doc_id: str, kind: str) -> None:
        if doc_id in blocked or doc_id.startswith("feedback-"):
            raise ValueError("A required definition is outside the portable library")
        if doc_id in external:
            if kind != "policy":
                raise ValueError("Only policies can be external requirements")
            needed.add(doc_id)
            return
        doc = docs.get(doc_id)
        if not doc or doc.kind != kind:
            raise ValueError(f"Unavailable or unsupported pack dependency: {doc_id}")
        if doc_id in visiting:
            raise ValueError(f"Cyclic pack dependency: {doc_id}")
        if doc_id in visited:
            return
        if len(visited) + len(visiting) >= limit:
            raise ValueError("Pack item limit exceeded")
        visiting.add(doc_id)
        if kind == "workflow":
            for ref_kind, ref in workflow_refs(portable_workflow(doc.meta)):
                visit(_id(ref), ref_kind)
        else:
            for ref in doc.required:
                target = docs.get(ref)
                visit(ref, "procedure" if target and target.kind == "procedure" else "policy")
            if with_tags and kind == "role":
                tags = set(doc.meta.get("allowed_tags") or [])
                for policy in docs.values():
                    if (policy.kind == "policy" and policy.id not in blocked and policy.id not in external
                            and tags.intersection(injection_tags(policy.meta))):
                        visit(policy.id, "policy")
        visiting.remove(doc_id)
        visited.add(doc_id)
        ordered.append(doc)

    for kind, key in roots:
        visit(key, kind)
    return ordered, needed


def _local_requirement(org: OrgPaths, catalog: Catalog, key: str) -> None:
    existing = catalog.active.get(key)
    if existing is None or existing.kind != "policy":
        raise ValueError(f"Required local policy is unavailable: {key}")
    _protected_match(org, existing)


def _learned_id(doc: Definition) -> str:
    definition = _render(Definition(dict(doc.meta, id="policy-learned"), doc.body))
    return f"policy-learned-{_digest(_bytes(definition))[:20]}"


def _export(org: OrgPaths, catalog: Catalog, kind: str, key: str) -> dict:
    protected = _protected(org)
    if kind == "procedure":
        raise ValueError("Procedures can only travel as required dependencies")
    organization = kind == "organization"
    if kind not in {"team", "organization"} and key in protected:
        raise ValueError("Protected policies are local requirements and cannot be exported")
    if organization and key != org.org_id:
        raise ValueError("Export must match the selected organization")
    teams = []
    if kind in {"team", "organization"}:
        installed, _ = installed_teams(org.org_root, org.manifest)
        teams = [_roster(t, catalog.active, exporting=True, allow_empty=organization)
                 for t in installed or [] if (organization or t.id == key) and t.id not in catalog.local_only]
        if not organization and not teams:
            raise ValueError("The selected team is unavailable")
    if organization:
        # Include unassigned workflows, unstaffed roles and standalone policies too.
        roots = [(doc.kind, doc.id) for doc in catalog.active.values()
                 if doc.kind in {"workflow", "role", "policy"} and doc.id not in catalog.local_only]
        roots.extend(ref for team in teams for ref in _roots("team", team.id, team))
    else:
        roots = _roots(kind, key, teams[0] if teams else None)
    ordered, needed = _ordered(roots, catalog.active, protected, catalog.local_only,
                               with_tags=kind in {"workflow", "team"},
                               limit=_ORG_ITEMS if organization else _MAX_ITEMS)
    for ref in sorted(needed):
        _local_requirement(org, catalog, ref)
    portable = [_portable(doc) for doc in ordered]
    mapped = {doc.id: _learned_id(doc) for doc in portable if doc.id.startswith(_FEEDBACK)}
    items = {}
    for original in portable:
        doc = _candidate(original, mapped.get(original.id, original.id), mapped)
        markdown = _render(doc)
        item = {"kind": doc.kind, "id": doc.id, "markdown": markdown, "sha256": _digest(_bytes(markdown))}
        if doc.id in items and item != items[doc.id]:
            raise ValueError("A portable policy ID conflicts with another definition in the pack")
        items[doc.id] = item
    if kind in {"role", "policy"}:
        key = mapped.get(key, key)
    version = 3 if organization else 2 if kind in {"workflow", "team"} else 1
    pack = {"schema_version": version, "pack_id": key, "revision": 1, "roots": [{"kind": kind, "id": key}],
            "items": list(items.values()), "external_requirements": [{"kind": "policy", "id": ref} for ref in sorted(needed)]}
    pack["items"].extend(_team_item(team) for team in teams)
    # Studio falls back to compact JSON when indentation alone exceeds the limit.
    _read_pack(_json(pack).decode("utf-8"))
    warnings = [f"Supply this protected policy in the destination: {ref}." for ref in sorted(needed)]
    if organization:
        warnings.append("Includes active portable definitions and team rosters. Private and excluded items, "
                        "project bindings, completion hooks and permission grants stay local.")
    if mapped:
        warnings.append("Attached feedback instructions use portable policy IDs in the pack.")
    if kind in {"workflow", "team"}:
        warnings.append("Includes required policies and portable policies matching the roles’ allowed tags. "
                        "Project bindings, completion hooks and permission grants stay local.")
    if any(doc.kind == "workflow" and doc.meta.get("schema_version") == 2
           and any(step["exclusive_paths"] for step in doc.meta["steps"]) for doc in portable):
        warnings.append("This pack includes relative path assignments that require destination approval.")
    if kind == "role":
        selected = ordered[-1]
        optional = sorted(doc.id for doc in catalog.active.values() if doc.kind != "role" and doc.kind != "workflow"
                          and doc.id not in needed | {item.id for item in ordered}
                          and set(injection_tags(doc.meta)) & set(selected.meta.get("allowed_tags", [])))
        if optional:
            warnings.append("The source has optional matching material. Review it separately before transferring it.")
    return {"pack": pack, "warnings": warnings}


def _reference(value: object) -> tuple[str, str]:
    fields = _shape(value, {"kind", "id"})
    return _kind(fields["kind"]), _id(fields["id"])


def _read_pack(content: object) -> tuple[list[Definition], set[str], list[OrgTeam], bool]:
    pack = _shape(_load(content), {"schema_version", "pack_id", "revision", "roots", "items", "external_requirements"})
    if type(pack["schema_version"]) is not int or pack["schema_version"] not in (1, 2, 3):
        raise ValueError("Unsupported pack schema version")
    organization = pack["schema_version"] == 3
    if not organization:
        _bytes(content)
    _id(pack["pack_id"])
    if type(pack["revision"]) is not int or not 1 <= pack["revision"] <= 2**31 - 1:
        raise ValueError("Invalid pack revision")
    roots = _items(pack["roots"])
    if len(roots) != 1:
        raise ValueError("A pack must contain one selected root")
    if organization:
        root_kind, root_id = "organization", pack["pack_id"]
        if roots[0] != {"kind": root_kind, "id": root_id}:
            raise ValueError("Invalid organization root")
    else:
        root_kind, root_id = _reference(roots[0])
        if root_kind == "procedure" or pack["pack_id"] != root_id or (pack["schema_version"] == 2) != (root_kind in {"workflow", "team"}):
            raise ValueError("Invalid root or pack version")
    external = set()
    for ref in _items(pack["external_requirements"]):
        kind, key = _reference(ref)
        if kind != "policy" or key in external or key.startswith(("feedback-", _FEEDBACK)):
            raise ValueError("Invalid external policy requirement")
        external.add(key)
    docs = {}
    limit = _ORG_ITEMS if organization else _MAX_ITEMS
    entries = _items(pack["items"], limit)
    teams = {}
    if organization and not entries:
        raise ValueError("No portable organization definitions")
    for item in entries:
        fields = _shape(item, {"kind", "id", "markdown", "sha256"})
        kind, key = _reference({"kind": fields["kind"], "id": fields["id"]})
        if kind == "team":
            if not (organization or root_kind == "team" and key == root_id) or key in teams:
                raise ValueError("Invalid or duplicate team definition")
            teams[key] = _read_team(item, key)
            continue
        if teams:
            raise ValueError("Teams must follow all definitions")
        markdown = fields["markdown"]
        digest = _digest(_bytes(markdown))
        if fields["sha256"] != digest or key in docs or key in external or key.startswith(_FEEDBACK):
            raise ValueError("Invalid pack digest or duplicate document")
        _scan(markdown, workflow=kind == "workflow")
        doc = _document(markdown, strict=True)
        if doc is None or doc.meta.get("id") != key or doc.kind != kind or (kind != "workflow" and doc.meta.keys() - _FIELDS):
            raise ValueError("Unexpected fields or mismatched pack definition identity")
        docs[key] = _portable(doc)
        if kind == "workflow" and docs[key].meta != doc.meta:
            raise ValueError("Workflow includes non-portable settings")
    if root_kind == "team" and not teams:
        raise ValueError("Team definition missing")
    for team in teams.values():
        _roster(team, docs, exporting=False, allow_empty=organization)
    if organization:
        dependencies = [(doc.kind, doc.id) for doc in docs.values() if doc.kind != "procedure"]
        dependencies.extend(ref for team in teams.values() for ref in _roots("team", team.id, team))
        dependencies.extend(("policy", key) for key in sorted(external))
    else:
        dependencies = _roots(root_kind, root_id, teams.get(root_id))
    ordered, needed = _ordered(dependencies, docs, external, with_tags=pack["schema_version"] == 2, limit=limit)
    if list(docs) != [doc.id for doc in ordered] or needed != external:
        raise ValueError("Pack dependencies must be complete and in dependency order")
    return ordered, needed, list(teams.values()), organization


def _target(org: OrgPaths, kind: str, key: str) -> Path:
    if kind == "team":
        raise ValueError("Teams are stored only in the local team directory")
    # Required procedures are inert knowledge, stored alongside policy definitions.
    path = org.knowledge_dir / authoring.default_target_relpath(
        "policy" if kind == "procedure" else _kind(kind), _id(key)
    )
    if os.path.lexists(path.parent):
        _plain_directory(path.parent)
    return path


def _candidate(doc: Definition, key: str, mapped: dict[str, str]) -> Definition:
    if doc.kind == "workflow":
        return Definition(remap_workflow(doc.meta, {**mapped, doc.id: key}), doc.body)
    meta = dict(doc.meta, id=key)
    if "required_ids" in meta:
        meta["required_ids"] = list(dict.fromkeys(mapped.get(ref, ref) for ref in doc.required))
    return Definition(meta, doc.body)


def _identical(org: OrgPaths, existing: Definition | None, incoming: Definition) -> bool:
    if existing is None or existing.kind != incoming.kind:
        return False
    try:
        left = _portable(existing)
    except ValueError:
        return False
    if incoming.kind == "workflow":
        # A project-specific definition is not equivalent to an unbound import.
        return existing.meta.get("repository_id") in (None, str(org.target_repo_root)) and left == incoming
    # Ignore field order, omitted defaults and YAML scalar formatting.
    def normalized(doc: Definition) -> dict:
        model = validate_frontmatter(doc.meta).model_dump()
        if doc.kind == "policy":
            model["injection_tags"] = injection_tags(doc.meta)
        model.update({field: doc.meta.get(field) for field in ("title", "name", "department", "routing_exclusions")})
        return model

    return left.body == incoming.body and normalized(left) == normalized(incoming)


def _map_item(org: OrgPaths, catalog: Catalog, doc: Definition, mapped: dict[str, str], incoming: set[str]) -> tuple[str, Definition]:
    base = _candidate(doc, doc.id, mapped)
    if _identical(org, catalog.active.get(doc.id), base):
        return "reuse", base
    if doc.kind == "policy" and doc.id.startswith("policy-learned-"):
        for key, existing in sorted(catalog.active.items()):
            if key.startswith(_FEEDBACK) and key not in catalog.local_only and key not in mapped.values():
                candidate = _candidate(doc, key, mapped)
                if _identical(org, existing, candidate) and _learned_id(_portable(existing)) == doc.id:
                    return "reuse", candidate
    if doc.id not in catalog.reserved and not os.path.lexists(_target(org, doc.kind, doc.id)):
        return "create", base

    if doc.kind == "workflow" and doc.id == "feature-delivery-v2":
        raise ValueError("Cannot rename a workflow with built-in feature gates")
    prefix = f"{doc.id[:_MAX_ID - 12].rstrip('-')}-imported"
    # Consider surviving aliases before allocating an earlier vacated suffix.
    first_free = None
    for index in range(1, 1000):
        key = prefix if index == 1 else f"{prefix}-{index}"
        if key in incoming or key in mapped.values() or key in catalog.local_only or key in _protected(org):
            continue
        if first_free is not None and key not in catalog.active:
            continue
        candidate = _candidate(doc, key, mapped)
        if _identical(org, catalog.active.get(key), candidate):
            return "reuse", candidate
        if first_free is None and key not in catalog.reserved and not os.path.lexists(_target(org, doc.kind, key)):
            first_free = candidate
    if first_free is None:
        raise ValueError("No available ID for a conflicting definition")
    return "rename", first_free


def _bundled_policy(org: OrgPaths, key: str) -> dict:
    # A file may request a built-in safeguard, but can never supply its contents.
    # Only a fresh destination with no installation or pin may bootstrap it.
    if (not org.manifest or key not in _PROTECTED or key in org.manifest.excluded_ids
            or any(pin.id == key for pin in org.manifest.shared_policies)
            or os.path.lexists(_target(org, "policy", key))):
        raise ValueError(f"Required local policy is unavailable: {key}")
    if key in {"policy-destructive-ops", "policy-secrets"}:
        path = org.code_root / "shared" / "policies" / key / "1.0.0.md"
    else:
        path = org.code_root / "templates" / "game-dev-studio" / "knowledge" / f"{key}.md"
    if not path.is_file():
        raise ValueError(f"Required local policy is unavailable: {key}")
    _plain_directory(path.parent)
    _stat(path)
    markdown = path.read_text(encoding="utf-8-sig")
    doc = _document(markdown, strict=True)
    if not doc or doc.id != key or doc.kind != "policy" or doc.required:
        raise ValueError("Invalid built-in policy")
    _validate_portable(doc)
    _scan(markdown)
    return {"kind": "policy", "id": key, "target_id": key, "action": "create", "markdown": markdown}


def _preview(org: OrgPaths, catalog: Catalog, content: str) -> dict:
    docs, external, teams, organization = _read_pack(content)
    protected = _protected(org)
    blocked = protected | catalog.local_only | set(org.manifest.excluded_ids if org.manifest else ())
    incoming = {doc.id for doc in docs}
    if incoming & blocked:
        raise ValueError("Pack cannot install protected or excluded IDs")
    items = []
    warnings = []
    path_scopes = []
    includes_workflows = organization or bool(teams) or any(doc.kind == "workflow" for doc in docs)
    for key in sorted(external):
        if includes_workflows and key in _PROTECTED and key not in catalog.reserved:
            items.append(_bundled_policy(org, key))
            warnings.append(f"Installs {key} from this installation’s trusted defaults.")
        else:
            _local_requirement(org, catalog, key)
            warnings.append(f"Uses an existing local policy: {key}.")

    mapped = {}
    active_roles = [doc for doc in catalog.active.values() if doc.kind == "role"]
    for doc in docs:
        action, candidate = _map_item(org, catalog, doc, mapped, incoming)
        mapped[doc.id] = candidate.id
        item = {"kind": doc.kind, "id": doc.id, "target_id": candidate.id,
                "action": action, "markdown": _render(candidate)}
        items.append(item)
        if candidate.kind == "workflow":
            if action == "reuse":
                current = catalog.active[candidate.id].meta
                if current.get("on_complete") or (current.get("completion") or {}).get("hook_id") not in (None, "none"):
                    # The operator must see the hook which will actually run on reuse.
                    field = "on_complete" if current.get("on_complete") else "completion"
                    retained = Definition({**candidate.meta, field: current[field]}, candidate.body)
                    item["markdown"] = _render(retained)
                    _scan(item["markdown"], workflow=True)
                    hook = current[field]
                    hook_id = hook.get("hook", hook.get("hook_id")) if isinstance(hook, dict) else None
                    label = hook_id if isinstance(hook_id, str) and re.fullmatch(r"[a-z0-9-]+", hook_id) else "configured"
                    warnings.append(f"{candidate.id} retains its existing local completion hook ({label}).")
            elif candidate.meta.get("schema_version") == 2:
                # At dispatch these fields become live path assignments. A pack
                # cannot approve them on behalf of the receiving operator.
                for step in candidate.meta["steps"]:
                    label = f"{candidate.id} / {step['step_id']} / {step['role_id']}"
                    path_scopes.extend(f"{label} → {path}" for path in step["exclusive_paths"])
                    for worker in step.get("workers") or []:
                        path_scopes.extend(f"{label} / {worker['id']} → {path}" for path in worker.get("assigned_paths", []))
        if doc.kind == "policy" and action != "reuse":
            tags = set(injection_tags(candidate.meta))
            for role in active_roles:
                if tags & set(role.meta.get("allowed_tags") or ()):
                    warnings.append(f"{candidate.id} may be selected as optional guidance for existing role {role.id}.")
                if candidate.id in (role.meta.get("required_ids") or ()):
                    warnings.append(f"{candidate.id} supplies an existing requirement of role {role.id}.")
    for doc in docs:
        prose = doc.body + "\n" + str(doc.meta.get("output_contract", ""))
        for source, target in mapped.items():
            if source != target and re.search(r"(?<![\w-])" + re.escape(source) + r"(?![\w-])", prose):
                warnings.append(f"Review the mention of {source} in {mapped[doc.id]}. The mapped ID is {target}.")
    if includes_workflows:
        warnings.append("Review local workflow permissions and completion settings before running.")
    if teams:
        installed, _ = installed_teams(org.org_root, org.manifest)
        existing = {t.id: t for t in installed or []}
        catalog.fingerprint.append(["teams", [t.model_dump(mode="json") for t in existing.values()]])
        reserved = {t.id for t in teams}
        for team in teams:
            item = _map_team(team, mapped, existing, (reserved - {team.id}) | catalog.local_only)
            reserved.add(item["target_id"])
            items.append(item)
        _updated_team_directory(org, items)
    if len(items) > (_ORG_ITEMS if organization else _MAX_ITEMS):
        raise ValueError("Too many definitions and local requirements")
    token = _digest(_json([str(org.org_root), org.org_id, _digest(_bytes(content, _ORG_LIMIT)),
                           catalog.fingerprint, items, warnings, path_scopes]))
    return {"items": items, "warnings": warnings, "token": token, "path_scopes": path_scopes}


def _journal_path(org: OrgPaths) -> Path:
    path = record_root(org.org_root) / "data" / _JOURNAL
    if os.path.lexists(path.parent):
        _plain_directory(path.parent)
    return path


def _rollback(org: OrgPaths) -> None:
    path = _journal_path(org)
    _stat(path)
    journal = json.loads(path.read_text(encoding="utf-8"))
    # Version-one role packs may have left an interrupted write before the upgrade.
    journal.setdefault("teams", None)
    journal.setdefault("new_workflows_directory", False)
    # Checkouts can share these records, but each has its own default definitions.
    if (started := journal.pop("checkout", None)) and Path(started) != org.org_root and Path(started).is_dir():
        raise ValueError(f"Finish the interrupted pack import from the checkout that started it: {started}")
    _shape(journal, {"writes", "manifest", "teams", "new_roles_directory", "new_workflows_directory"})
    if journal["teams"] is not None:
        entry = _shape(journal["teams"], {"before", "after"})
        teams_path = record_root(org.org_root) / "data" / "teams.yaml"
        before = entry["before"].encode("utf-8") if entry["before"] is not None else None
        if os.path.lexists(teams_path):
            _stat(teams_path)
            current = teams_path.read_bytes()
            if _digest(current) == entry["after"]:
                if before is None:
                    teams_path.unlink()
                else:
                    authoring._atomic_write_bytes(teams_path, before)
            elif current != before:
                raise ValueError("Team directory changed after the interrupted pack import")
        elif before is not None:
            raise ValueError("Missing team directory during recovery")
    manifest = journal["manifest"]
    if manifest is not None:
        record = _shape(manifest, {"before", "after"})
        manifest_path = org.org_root / "org.yaml"
        _stat(manifest_path)
        previous = record["before"].encode("utf-8")
        restored = OrgManifest.model_validate(yaml.safe_load(previous))
        if not org.manifest or restored.id != org.org_id:
            raise ValueError("Pack recovery manifest does not belong to this organization")
        current = manifest_path.read_bytes()
        if _digest(current) == record["after"]:
            authoring._atomic_write_bytes(manifest_path, previous)
        elif current != previous:
            raise ValueError("Organization manifest changed after the interrupted pack import")
    for entry in reversed(_items(journal["writes"], _ORG_ITEMS)):
        fields = _shape(entry, {"kind", "id", "sha256"})
        target = _target(org, fields["kind"], fields["id"])
        if os.path.lexists(target):
            _stat(target)
            if fields["sha256"] != _digest(target.read_bytes()):
                raise ValueError("An interrupted pack target changed before recovery")
            target.unlink()
    flow_dir = org.knowledge_dir / "workflows"
    if journal["new_workflows_directory"] and flow_dir.is_dir() and not any(flow_dir.iterdir()):
        flow_dir.rmdir()
    roles_dir = org.knowledge_dir / "roles"
    if journal["new_roles_directory"] is True and roles_dir.is_dir() and not any(roles_dir.iterdir()):
        roles_dir.rmdir()
    path.unlink()


def _updated_team_directory(org: OrgPaths, items: list[dict]) -> bytes | None:
    teams = [_parse_team(item["markdown"]) for item in items
             if item["kind"] == "team" and item["action"] != "reuse"]
    if not teams:
        return None
    directory = local_team_directory(org.org_root, require_valid=True) or TeamDirectory()
    updated = TeamDirectory(teams=[*directory.teams, *teams])
    content = yaml.safe_dump(updated.model_dump(mode="json", exclude_defaults=True),
                             sort_keys=False, allow_unicode=True).encode("utf-8")
    if len(content) > TEAM_DIRECTORY_LIMIT:
        raise ValueError("Imported teams exceed the team directory size limit")
    return content


def _apply(org: OrgPaths, preview: dict) -> None:
    new_items = [item for item in preview["items"] if item["action"] != "reuse"]
    if not new_items:
        return
    team_update = None
    team_bytes = _updated_team_directory(org, new_items)
    if team_bytes is not None:
        new_items = [item for item in new_items if item["kind"] != "team"]
        teams_path = record_root(org.org_root) / "data" / "teams.yaml"
        original = teams_path.read_bytes().decode("utf-8") if teams_path.exists() else None
        team_update = {"before": original, "after": _digest(team_bytes)}
    writes = []
    manifest_update = None
    for item in new_items:
        target = _target(org, item["kind"], item["target_id"])
        if os.path.lexists(target):
            raise ValueError("A pack target changed before import")
        writes.append((target, _bytes(item["markdown"])))
    new_roles = [item["target_id"] for item in new_items if item["kind"] == "role"]
    if new_roles and org.manifest:
        manifest_path = org.org_root / "org.yaml"
        _stat(manifest_path)
        original = manifest_path.read_bytes()
        raw = yaml.safe_load(original)
        current = OrgManifest.model_validate(raw)
        if current != org.manifest:
            raise ValueError("The organization manifest changed before import")
        raw["active_roles"] = [*current.active_roles, *new_roles]
        OrgManifest.model_validate(raw)
        updated = yaml.safe_dump(raw, sort_keys=False, allow_unicode=True).encode("utf-8")
        manifest_update = {"before": original.decode("utf-8"), "after": _digest(updated)}
    path = _journal_path(org)
    journal = {"writes": [{"kind": item["kind"], "id": item["target_id"], "sha256": _digest(content)}
                          for item, (_, content) in zip(new_items, writes)],
               "manifest": manifest_update, "teams": team_update,
               "new_workflows_directory": any(i["kind"] == "workflow" for i in new_items)
                                          and not (org.knowledge_dir / "workflows").exists(),
               "new_roles_directory": bool(new_roles) and not (org.knowledge_dir / "roles").exists()}
    if org.org_id == "default":
        journal["checkout"] = str(org.org_root)
    authoring._atomic_write_bytes(path, _json(journal))
    try:
        for target, content in writes:
            authoring._atomic_write_bytes(target, content)
        if manifest_update:
            authoring._atomic_write_bytes(manifest_path, updated)
        if team_update:
            authoring._atomic_write_bytes(teams_path, team_bytes)
        path.unlink()
    except BaseException:
        _rollback(org)
        raise


def _organization(root: Path, org_id: str) -> OrgPaths:
    org = resolve_org(root, _id(org_id))
    if org.manifest and org.manifest.status != "active":
        raise ValueError("Pack operations require an active organization")
    return org


def _lock_path(org: OrgPaths) -> Path:
    data = record_root(org.org_root) / "data"
    return (data if org.manifest else data / "production") / ".authoring.lock"


@contextmanager
def _pack_lock(org: OrgPaths):
    # Match guided_upgrade's lock order, including when recovering a prior import.
    data = record_root(org.org_root) / "data"
    with _team_data_lock(org.code_root, org.org_root, create=True):
        if not org.manifest:
            data = data / "production"
        with authoring._authoring_data_lock(data):
            yield


def _recover(root: Path, org_id: str) -> OrgPaths:
    org = _organization(root, org_id)
    if os.path.lexists(_journal_path(org)):
        _rollback(org)
        org = _organization(root, org_id)
    return org


def _read_snapshot(root: Path, org: OrgPaths) -> tuple[OrgPaths, Catalog]:
    if not any(os.path.lexists(path) for path in (_lock_path(org), _journal_path(org))):
        catalog = _catalog(org)
        if not os.path.lexists(_lock_path(org)):
            return org, catalog
    with _pack_lock(org):
        current = _recover(root, org.org_id)
        return current, _catalog(current)


def handle_pack(root: Path, org_id: str, request: dict) -> dict:
    """Handle an owner-authorized pack request in a single organization."""
    action = request.get("action") if isinstance(request, dict) else None
    if action == "export":
        _shape(request, {"action", "kind", "id"})
    elif action == "preview":
        _shape(request, {"action", "content"})
    elif action == "apply":
        fields = {"action", "content", "token"}
        if "confirm_paths" in request:
            fields.add("confirm_paths")
            if request["confirm_paths"] is not True:
                raise ValueError("Invalid path approval")
        _shape(request, fields)
        if not isinstance(request["token"], str) or not _HEX.fullmatch(request["token"]):
            raise ValueError("An approved pack preview is required")
    else:
        raise ValueError("Unknown pack action")
    try:
        org = _organization(root, org_id)
        if action == "apply":
            with _pack_lock(org):
                org = _recover(root, org_id)
                preview = _preview(org, _catalog(org), request["content"])
                if preview["token"] != request["token"]:
                    raise ValueError("The pack preview is stale. Review the pack again before importing.")
                if preview["path_scopes"] and request.get("confirm_paths") is not True:
                    raise ValueError("Review and approve destination path assignments before importing")
                _apply(org, preview)
                return preview
        org, catalog = _read_snapshot(root, org)
        if action == "export":
            kind = "organization" if request["kind"] == "organization" else _kind(request["kind"])
            return _export(org, catalog, kind, _id(request["id"]))
        return _preview(org, catalog, request["content"])
    except (OSError, UnicodeError, yaml.YAMLError, subprocess.TimeoutExpired, RecursionError):
        raise ValueError("Pack storage is unavailable or contains invalid data") from None
