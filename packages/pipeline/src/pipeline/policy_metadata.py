"""Validated catalog fields and local Studio edits. Metadata cannot grant access."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

from .redaction import redact_obj, redact_text

_FIELDS = {"title", "description", "tags"}


def validate_metadata(metadata: dict) -> dict:
    """Validate only the fields supplied so partial bulk edits preserve the rest."""
    if not isinstance(metadata, dict) or metadata.keys() - _FIELDS:
        raise ValueError("Only title, description and tags are editable metadata")
    result = {}
    for key, limit in (("title", 120), ("description", 320)):
        if key not in metadata:
            continue
        value = metadata[key]
        if (not isinstance(value, str) or len(value) > limit or not value.isprintable()
                or "---" in value or any(c in value for c in "<>") or value != redact_text(value)):
            raise ValueError(f"Use plain, non-sensitive text up to {limit} characters for {key}")
        result[key] = value.strip()
    if "tags" in metadata:
        tags = metadata["tags"]
        if (not isinstance(tags, list) or len(tags) > 20 or any(
            not isinstance(tag, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", tag)
            or "---" in tag or tag != redact_text(tag) for tag in tags
        ) or len(tags) != len(set(tags))):
            raise ValueError("Supply up to 20 unique lowercase tags, each up to 48 letters, digits, hyphens or underscores")
        result["tags"] = list(tags)
    return result


def validate_changes(previous: dict, candidate: dict) -> None:
    """Legacy metadata outside current authoring limits can remain unchanged."""
    validate_metadata({k: candidate[k] for k in _FIELDS if k in candidate and previous.get(k) != candidate[k]})


def _stage_updates(org, updates: list) -> dict:
    """Stage each change for its own review. Never modify a promoted proposal."""
    from . import authoring
    from .injector import injection_tags
    from .policy_promotion import mandatory_ids
    from .role_feedback import role_evals
    from .team_maps import _current_documents
    from .workflow_draft import _parse_sections

    if not isinstance(updates, list) or not 1 <= len(updates) <= 25:
        raise ValueError("Select 1 to 25 policies")
    kdir, edir = org.knowledge_dir, role_evals(org)
    active = _current_documents(kdir, org.org_id)
    pinned = mandatory_ids(org)
    drafts = {}
    for update in updates:
        if not isinstance(update, dict) or not isinstance(update.get("id"), str):
            raise ValueError("Each update needs a policy ID")
        key = update["id"]
        if isinstance(key, str) and key in pinned:
            raise ValueError(f"{key} is a mandatory shared policy and cannot be edited locally")
        fields = validate_metadata({k: v for k, v in update.items() if k != "id"})
        if not fields or key in drafts or key not in active or (org.manifest and key in org.manifest.excluded_ids):
            raise ValueError("Choose distinct active policies and supply metadata for each")
        doc = authoring.get_live_doc(kdir, edir, "policy", key)
        markdown = doc["markdown"]
        header, separator, body = markdown[4:].partition("\n---\n")
        if not separator or not markdown.startswith("---\n"):
            raise ValueError("Expected policy frontmatter and a Markdown body")
        fm, _ = _parse_sections(header)
        if fm != active[key][0] or fm.get("preview_only") or redact_text(markdown) != markdown:
            raise ValueError("Cannot safely revise this policy")
        if all(fm.get(k) == v for k, v in fields.items()):
            raise ValueError(f"No metadata changes for {key}")
        # A shared list would be written as a YAML alias, which later edits refuse.
        fm.setdefault("injection_tags", list(injection_tags(fm)))
        fm.update(fields)
        rendered = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).rstrip()
        drafts[key] = dict(kind="policy", target_id=key, target_relpath=doc["target_relpath"],
                           artifact_markdown=f"---\n{rendered}\n---\n{body}", knowledge_dir=kdir,
                           evals_dir=edir, org=org, review_policy=not key.startswith(authoring.CHAT_POLICY_PREFIX),
                           summary=f"Update metadata for {key}")
    proposals = []
    try:
        for draft in drafts.values():
            proposals.append(authoring.stage_proposal(**draft)["proposal"])
    except Exception:
        # Only newly allocated proposal folders are ours. No approval can run
        # between these stages because the caller holds the authoring lock.
        for proposal in reversed(proposals):
            folder = authoring._proposal_dir(kdir, proposal["id"])
            (folder / "proposal.json").unlink()
            (folder / "artifact.md").unlink()
            folder.rmdir()
        raise
    return {"ok": True, "proposals": proposals}


def edit_metadata(org, payload: dict) -> dict:
    from . import authoring, feedback_review
    from .role_feedback import locked_org

    authoring._require_host_authoring()
    if not isinstance(payload, dict):
        raise ValueError("Supply a metadata request")
    if payload.keys() == {"updates"}:
        with locked_org(org, routed=False) as current:
            return _stage_updates(current, payload["updates"])
    if not {"id", "revision"} < payload.keys() or not isinstance(payload["id"], str) or not re.fullmatch(
        r"feedback-[0-9a-f]{32}", payload["id"]
    ):
        raise ValueError("Select a staged chat proposal and review its current revision")
    if payload.keys() == {"id", "revision", "reuse_policy_id"} and isinstance(payload["reuse_policy_id"], str):
        return feedback_review.revise_metadata(
            org, payload["id"], payload["revision"], {}, reuse_policy_id=payload["reuse_policy_id"],
        )
    fields = validate_metadata({k: v for k, v in payload.items() if k not in {"id", "revision"}})
    return feedback_review.revise_metadata(org, payload["id"], payload["revision"], fields)


def studio_edit_metadata() -> int:
    from . import authoring
    from .org_context import resolve_org
    from .org_resolver import find_code_root

    try:
        root = find_code_root()
        if len(sys.argv) != 2 or Path.cwd().resolve() != root:
            raise ValueError("Metadata changes require local Studio")
        result = edit_metadata(resolve_org(root, sys.argv[1]), authoring._read_stdin_json())
    except (KeyError, OSError, ValueError, RuntimeError, yaml.YAMLError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(redact_obj(result)))
    return 0 if result["ok"] else 1
