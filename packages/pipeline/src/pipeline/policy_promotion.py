"""Bind reviewed policy edits to a unique live definition and its role attachments."""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

from . import authoring
from .injector import _parse_frontmatter
from .operator_store import _stat
from .org_resolver import OrgPaths
from .policy_metadata import validate_changes
from .redaction import redact_text
from .role_injection_export import discover_active_docs
from .workflow_draft import _parse_sections

CHAT_POLICY_PREFIX = "policy-feedback-"
REVISION_PREFIX = "policy-revision-"
_METADATA = {"title", "description", "tags"}


def mandatory_ids(org: OrgPaths | None) -> set[str]:
    from .workflow_access import _BASE_POLICIES

    pins = org.manifest.shared_policies if org and org.manifest else ()
    return set(_BASE_POLICIES) | {pin.id for pin in pins if pin.mode == "mandatory"}


def _active_docs(kdir: Path, org: OrgPaths | None) -> dict:
    manifest = org.manifest if org else None
    org_id = org.org_id if org else "default"
    return {
        doc["id"]: doc for doc in discover_active_docs(kdir)
        if doc["effective_from"] <= date.today().isoformat()
        and doc["frontmatter"].get("active", True) is True
        and doc["frontmatter"].get("preview_only") is not True
        and doc["frontmatter"].get("organization_id", org_id) == org_id
        and (not manifest or doc["id"] not in manifest.excluded_ids)
        and (not manifest or doc["type"] != "role" or doc["id"] in manifest.active_roles)
    }


def _unique_paths(kdir: Path, identifiers: set[str]) -> dict[str, Path]:
    paths = {}
    for path in kdir.rglob("*.md"):
        if "proposals" in path.relative_to(kdir).parts:
            continue
        _stat(path)
        identifier = _parse_frontmatter(path.read_text(encoding="utf-8")).get("id")
        if isinstance(identifier, str) and identifier.casefold() in identifiers:
            if identifier.casefold() in paths:
                raise ValueError(f"Multiple live documents define {identifier}")
            paths[identifier.casefold()] = path
    return paths


def policy_role_bases(
    kdir: Path, policy_id: str, attach_roles: list[str], org: OrgPaths | None,
) -> dict[str, dict[str, str]]:
    # Existing required roles are affected by edits to the shared policy as well.
    active = _active_docs(kdir, org)
    roles = {key: doc for key, doc in active.items() if doc["type"] == "role"}
    if unknown := set(attach_roles) - roles.keys():
        from .proposal_order import proposed_ids

        if waiting := sorted(role for role in unknown if ("role", role) in proposed_ids(kdir)):
            raise ValueError(
                f"The role {waiting[0]} is still a proposal. Add this policy to that role's required policies instead."
            )
        raise ValueError("Attachments must use active roles in the selected organization")
    required = set(attach_roles) | {key for key, doc in roles.items() if policy_id in doc["required_ids"]}
    paths = _unique_paths(kdir, required) if required else {}
    return {
        role: {"path": paths[role].relative_to(kdir).as_posix(), "base": authoring._manager_base(paths[role])}
        for role in sorted(required)
    }


def chat_policy_path(kdir: Path, policy_id: str, org: OrgPaths | None) -> Path:
    """Require the initial approved chat proposal and its original live path."""
    if not re.fullmatch(r"policy-feedback-[a-f0-9]{32}", policy_id):
        raise ValueError("Chat policy IDs are reserved for owner review")
    pid = policy_id.removeprefix("policy-")
    relpath = authoring.default_target_relpath("policy", policy_id)
    try:
        kdir = kdir.resolve()
        for folder in (kdir / "proposals", kdir / "proposals" / pid):
            _stat(folder, directory=True)
        meta_path = kdir / "proposals" / pid / "proposal.json"
        _stat(meta_path)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        scope = meta["feedback_scope"]
        if (meta["id"] != pid or meta["status"] != "promoted" or meta["kind"] != "policy"
                or meta["target_id"] != policy_id or meta["target_relpath"] != relpath
                or (org and scope["organization_id"] != org.org_id)
                or not any(item.get("action") == "owner-approved" for item in meta["revision_history"])):
            raise ValueError("Invalid approval history")
        path = _unique_paths(kdir, {policy_id}).get(policy_id)
        if path != kdir / relpath or _active_docs(kdir, org).get(policy_id, {}).get("type") != "policy":
            raise ValueError("Invalid live policy")
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        raise ValueError("Chat policy IDs are reserved. Only an active, owner-approved chat policy can be revised.") from exc
    return path


def validate_chat_edit(path: Path, artifact: str) -> None:
    """Allow ordinary policy text and display metadata edits while preserving provenance."""
    if len(artifact.encode("utf-8")) > 128 * 1024 or redact_text(artifact) != artifact:
        raise ValueError("The draft exceeds the size limit or contains sensitive text")
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", artifact, re.DOTALL)
    if not match:
        raise ValueError("Provide markdown with YAML frontmatter")
    new, _ = _parse_sections(match[1])
    _, body = authoring._parse_doc(artifact)
    old = _parse_frontmatter(path.read_text(encoding="utf-8"))
    if old.get("source") != "role-feedback" or not body:
        raise ValueError("The revision must retain chat provenance and include a policy rule")
    previous = {key: value for key, value in old.items() if key not in _METADATA}
    current = {key: value for key, value in new.items() if key not in _METADATA}
    previous.setdefault("injection_tags", [])
    current.setdefault("injection_tags", [])
    if previous != current:
        raise ValueError("The revision must preserve chat policy identity, provenance, and injection settings")
    validate_changes(old, new)


def validate_policy_path(kdir: Path, path: Path, policy_id: str) -> None:
    """Prevent writing a reserved policy through another ID or a superseding document."""
    if os.path.lexists(path) and _parse_frontmatter(path.read_text(encoding="utf-8")).get("id") != policy_id:
        raise ValueError("The target contains another knowledge definition")
    found = _unique_paths(kdir, {policy_id}).get(policy_id)
    if found is not None and found != path:
        raise ValueError("The policy already has a live definition at another path")


def policy_write_bytes(path: Path, artifact: str) -> bytes:
    """Keep the raw bytes of unchanged policy instructions."""
    new = artifact.encode("utf-8")
    old = authoring._manager_read_base(path)
    if old is None:
        return new
    normalized_old = old.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if normalized_old == new:
        return old
    header = rb"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*\r?\n"
    old_header = re.match(header, old, re.DOTALL)
    new_header = re.match(header, new, re.DOTALL)
    if old_header and new_header:
        old_body = old[old_header.end():]
        new_body = new[new_header.end():]
        if old_body.replace(b"\r\n", b"\n").replace(b"\r", b"\n") == new_body:
            return new[:new_header.end()] + old_body
    return new
