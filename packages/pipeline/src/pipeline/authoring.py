"""Proposal-first authoring engine for Reality Rode knowledge documents.

Stages candidate policy, role, and workflow edits under
knowledge/proposals/<proposal-id>/ with dry-run eval/trace diffing,
path-confinement checks, anti-weakening guards, atomic promotion, and
secret-redacted JSON CLI output.
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from yaml.events import AliasEvent
from yaml.nodes import MappingNode, Node, ScalarNode
from yaml.tokens import AliasToken, BlockMappingStartToken, DocumentEndToken, FlowEntryToken, ScalarToken

from .injector import injection_tags, reuse_frontmatter, reuse_snapshot_docs
from .redaction import redact_obj
from .org_resolver import OrgPaths
from .records_location import record_root, refuse_superseded
from .role_injection_export import (
    _find_evals_roles_dir,
    _find_knowledge_dir,
    discover_active_docs,
    traces as role_traces,
)
from .workflow_spec import parse_workflow_spec

try:
    from knowledge.schema import validate_frontmatter
except ImportError:  # pragma: no cover
    validate_frontmatter = None  # type: ignore[assignment]

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
VALID_KINDS = frozenset({"policy", "role", "workflow"})
LIVE_CHANGED_WARNING = "The live {kind} changed after this was staged. Approving replaces it with this version."
RESTORE_OUTDATED = (
    "The live definition changed after this restore was staged, so it cannot be approved. Discard it and restore again."
)
VALID_STATUSES = frozenset({"staged", "promoted", "discarded"})
MANAGER_PROPOSAL_PREFIX = "manager-"
FEEDBACK_PREFIX = "feedback-"
POLICY_REVISION_PREFIX = "policy-revision-"
CHAT_POLICY_PREFIX = "policy-feedback-"
PROTECTED_SECURITY_POLICIES: frozenset[str] = frozenset(
    {
        "policy-secrets",
        "policy-destructive-ops",
        "policy-dependency-verification",
        "policy-auth",
    }
)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _validate_id(value: str, label: str = "id") -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise ValueError(f"Invalid {label} {value!r}: must match {ID_RE.pattern}")
    return value


def _validate_kind(kind: str) -> str:
    if kind not in VALID_KINDS:
        raise ValueError(f"Invalid kind {kind!r}: expected one of {sorted(VALID_KINDS)}")
    return kind


def _confined_path(root: Path, relpath: str | Path) -> Path:
    """Resolve relpath inside root and reject traversal, absolute paths, or escaping symlinks."""
    rel = Path(relpath)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"Path {relpath!r} escapes root {root}")
    root_resolved = root.resolve()
    candidate = (root_resolved / rel).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise ValueError(f"Resolved path {candidate} escapes root {root_resolved}")
    cur = root_resolved
    for part in rel.parts:
        cur = cur / part
        if cur.exists() and cur.is_symlink():
            if not cur.resolve().is_relative_to(root_resolved):
                raise ValueError(f"Symlink {cur} escapes root {root_resolved}")
    return candidate


def default_target_relpath(kind: str, target_id: str) -> str:
    _validate_kind(kind)
    _validate_id(target_id, "target_id")
    if kind == "role":
        return f"roles/{target_id}.md"
    if kind == "workflow":
        return f"workflows/{target_id}.md"
    return f"{target_id}.md"


def _parse_doc(markdown: str) -> tuple[dict[str, Any], str]:
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n(.*))?$", markdown, re.DOTALL)
    if not match:
        raise ValueError("Artifact markdown must begin with YAML frontmatter delimited by '---'")
    fm = yaml.safe_load(match.group(1))
    if not isinstance(fm, dict):
        raise ValueError("Artifact frontmatter must be a YAML mapping")
    body = (match.group(2) or "").strip()
    if validate_frontmatter is not None:
        validate_frontmatter(fm)
    if fm.get("type") == "workflow" and fm.get("schema_version") is not None:
        parse_workflow_spec(fm, organization_id=fm.get("organization_id", "default"))
    return fm, body


def _render_doc(frontmatter: dict[str, Any], body: str) -> str:
    fm_yaml = yaml.safe_dump(
        frontmatter,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).strip()
    return f"---\n{fm_yaml}\n---\n\n{body.strip()}\n"


def _role_tag_key(tag: str) -> str:
    return tag.strip().lower().upper().lower()


def _invalid_role_tag(tag: str) -> bool:
    return "---" in tag or bool(re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", tag))


def _studio_tags(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(tag, str) and tag.strip() for tag in value):
        raise ValueError("Role tags must be a list of non-blank strings")
    if any(_invalid_role_tag(tag) for tag in value):
        raise ValueError("Role tags cannot contain '---', line breaks or control characters")
    if len({_role_tag_key(tag) for tag in value}) != len(value):
        raise ValueError("Role tags must be unique, ignoring case")
    return value


def _display_role_tags(frontmatter: dict[str, Any]) -> list[str]:
    if "studio_tags" in frontmatter:
        return _studio_tags(frontmatter["studio_tags"])
    tags = frontmatter.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise ValueError("Existing role tags must be a YAML list of strings")
    # Legacy routing tags can contain blanks and duplicates. Display their
    # distinct usable labels without rewriting the original routing metadata.
    labels: dict[str, str] = {}
    for tag in tags:
        if tag.strip() and not _invalid_role_tag(tag):
            labels.setdefault(_role_tag_key(tag), tag.strip())
    return list(labels.values())


def _role_tag_sections(markdown: object) -> re.Match[str]:
    from .workflow_draft import _FRONTMATTER

    match = _FRONTMATTER.match(markdown) if isinstance(markdown, str) else None
    if not match:
        raise ValueError("Role Markdown must begin with YAML frontmatter delimited by '---'")
    return match


class _RoleTagLoader(yaml.SafeLoader):
    """Preserve unrelated anchors while refusing recursive YAML references."""

    def __init__(self, source: str):
        from .workflow_draft import _MAX_DEPTH

        super().__init__(source)
        self._max_depth = _MAX_DEPTH
        self._depth = 0
        self._open_anchors: set[str] = set()
        self.source_anchors: dict[str, Node] = {}
        self.tag_span: tuple[int, int] | None = None

    def compose_node(self, parent, index):
        event = self.peek_event()
        anchor = getattr(event, "anchor", None)
        tag_value = (self._depth == 1 and isinstance(parent, MappingNode) and isinstance(index, ScalarNode)
                     and index.tag == "tag:yaml.org,2002:str" and index.value == "studio_tags")
        if isinstance(event, AliasEvent):
            if anchor in self._open_anchors:
                raise ValueError("Role YAML cannot contain recursive aliases")
            if tag_value:
                self.tag_span = event.start_mark.index, event.end_mark.index
            return super().compose_node(parent, index)
        if self._depth >= self._max_depth:
            raise ValueError("Role YAML is nested too deeply")
        self._depth += 1
        if anchor is not None:
            self._open_anchors.add(anchor)
        try:
            node = super().compose_node(parent, index)
            if tag_value:
                self.tag_span = event.start_mark.index, node.end_mark.index
            if anchor is not None:
                self.source_anchors[anchor] = node
            return node
        finally:
            if anchor is not None:
                self._open_anchors.discard(anchor)
            self._depth -= 1

    def compose_mapping_node(self, anchor):
        node = super().compose_mapping_node(anchor)
        keys: set[tuple[str, str]] = set()
        for key, _ in node.value:
            if not isinstance(key, ScalarNode):
                continue
            identity = (key.tag, key.value)
            if identity in keys:
                raise ValueError("Role YAML keys must be unique")
            keys.add(identity)
        return node


@dataclass
class _RoleTagSource:
    metadata: dict[str, Any]
    flow_style: bool
    end: int
    tag_span: tuple[int, int] | None
    tag_anchors: dict[str, Any]


def _role_tag_frontmatter(source: str) -> _RoleTagSource:
    # Older installations end the frontmatter at any triple hyphen, even inside
    # a value or a comment, so the tag editor does not write such a role.
    if "---" in source:
        raise ValueError("Remove '---' from the role YAML before editing Studio tags")
    loader = None
    try:
        loader = _RoleTagLoader(source)
        node = loader.get_single_node()
        if isinstance(node, MappingNode) and node.tag == "tag:yaml.org,2002:map":
            metadata = loader.construct_document(node)
            if metadata.get("type") == "role":
                anchors = {}
                if loader.tag_span is not None:
                    start, end = loader.tag_span
                    anchors = {name: loader.construct_object(anchor, deep=True)
                               for name, anchor in loader.source_anchors.items()
                               if start <= anchor.start_mark.index < end}
                return _RoleTagSource(metadata, bool(node.flow_style), node.end_mark.index, loader.tag_span, anchors)
    except (ValueError, TypeError, OverflowError, yaml.YAMLError):
        raise ValueError("Use valid role YAML with unique keys and non-recursive references") from None
    finally:
        if loader is not None:
            loader.dispose()
    raise ValueError("Role Markdown must have a YAML mapping with type: role")


def _tag_list_yaml(tags: list[str]) -> str:
    return yaml.safe_dump(tags, default_flow_style=True, allow_unicode=True, width=float("inf")).strip()


def _splice_role_tags(source: str, role: _RoleTagSource, tags: list[str], newline: str) -> str:
    rendered = _tag_list_yaml(tags)
    tokens = list(yaml.scan(source))
    if role.tag_span is not None:
        start, limit = role.tag_span
        # Block collections end at the next key. Use actual content tokens
        # so trailing comments and the source locations of aliases survive.
        end = max(token.end_mark.index for token in tokens if
                  start <= token.start_mark.index < token.end_mark.index <= limit)
        line_start = source.rfind("\n", 0, start) + 1
        if not role.flow_style and not source[line_start:start].strip():
            indent = next(token.start_mark.column for token in tokens if isinstance(token, BlockMappingStartToken))
            if start - line_start == indent:
                rendered = "  " + rendered
        if "\n" in source[start:end]:
            # Only token gaps can contain comments. A quoted or block scalar can contain '#'.
            cursor = start
            comments = []
            for token in tokens:
                token_start, token_end = token.start_mark.index, token.end_mark.index
                if token_end <= start:
                    continue
                if token_start >= end:
                    break
                comments.extend(re.findall(r"#[^\r\n]*", source[cursor:token_start]))
                if isinstance(token, ScalarToken) and token.style in {"|", ">"}:
                    header = source[token_start:token_end].splitlines()[0]
                    comments.extend(re.findall(r"#.*", header))
                cursor = token_end
            comments.extend(re.findall(r"#[^\r\n]*", source[cursor:end]))
            if role.flow_style and comments:
                rendered += newline
            elif source[end - 1] == "\n":
                rendered += newline
            elif comments:
                # Keep any trailing comment on the original last value line.
                line_end = source.index("\n", end) + 1
                rendered += source[end:line_end]
                end = line_end
            rendered += "".join(comment + newline for comment in comments)
        # An anchor defined by the old labels can still supply operational
        # fields. Move its value to the first surviving reference.
        references: dict[str, AliasToken] = {}
        for token in tokens:
            if isinstance(token, AliasToken) and token.start_mark.index >= end and token.value in role.tag_anchors:
                references.setdefault(token.value, token)
        for name, token in reversed(references.items()):
            value = role.tag_anchors[name]
            anchored = _tag_list_yaml(value) if isinstance(value, list) else _tag_list_yaml([value])[1:-1]
            source = source[:token.start_mark.index] + f"&{name} {anchored}" + source[token.end_mark.index:]
        return source[:start] + rendered + source[end:]
    if role.flow_style:
        close = role.end - 1
        trailing = [token for token in tokens if token.end_mark.index <= close][-1]
        separator = " " if isinstance(trailing, FlowEntryToken) else ", "
        return source[:close] + f"{separator}studio_tags: {rendered}" + source[close:]
    indent = next(token.start_mark.column for token in tokens if isinstance(token, BlockMappingStartToken))
    end = next((token.start_mark.index for token in tokens
                if isinstance(token, DocumentEndToken)), len(source))
    return source[:end] + " " * indent + f"studio_tags: {rendered}{newline}" + source[end:]


def _role_tag_preview(org: OrgPaths, payload: dict[str, Any]) -> dict[str, Any]:
    require_complete_library(org.knowledge_dir)
    action = payload["role_tag_action"]
    if payload.get("kind") != "role":
        raise ValueError("Role tag actions require kind: role")
    if action == "catalog" and payload.keys() == {"kind", "role_tag_action"}:
        from .team_maps import _current_documents

        allowed = set(org.manifest.active_roles) - set(org.manifest.excluded_ids) if org.manifest else None
        roles = []
        for role_id, (metadata, _) in _current_documents(org.knowledge_dir, org.org_id).items():
            if metadata["type"] != "role" or (allowed is not None and role_id not in allowed):
                continue
            try:
                tags = _display_role_tags(metadata)
            except ValueError:
                tags = []  # One malformed local tag field must not hide the other roles.
            roles.append({"id": role_id, "tags": tags})
        return {"ok": True, "roles": roles}
    if action != "draft" or payload.keys() - {"kind", "role_tag_action", "artifact_markdown", "tags"}:
        raise ValueError("Expected a role tag catalog request or a role draft with optional tags")
    match = _role_tag_sections(payload.get("artifact_markdown"))
    markdown = match.string
    source = match["yaml"]
    role = _role_tag_frontmatter(source)
    metadata = role.metadata
    tags = _display_role_tags(metadata)
    if "tags" in payload:
        tags = _studio_tags(payload["tags"])
        if metadata.get("studio_tags") != tags:
            newline = "\r\n" if "\r\n" in markdown[:match.start("yaml")] else "\n"
            edited = _splice_role_tags(source, role, tags, newline)
            candidate = _role_tag_frontmatter(edited).metadata
            # Compare serialized YAML so shared values stay shared without
            # repeatedly walking the same anchored collections.
            if yaml.safe_dump(candidate, sort_keys=False) != yaml.safe_dump(
                {**metadata, "studio_tags": tags}, sort_keys=False,
            ):
                raise ValueError("Role tags could not be updated without changing other metadata")
            markdown = markdown[:match.start("yaml")] + edited + markdown[match.end("yaml"):]
    return {"ok": True, "tags": tags, "artifact_markdown": markdown}


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _detect_security_weakening(
    old_markdown: str | None,
    new_fm: dict[str, Any],
) -> tuple[bool, list[str]]:
    """Detect removal of protected security policies from required_ids or removal of forbidden entries."""
    if not old_markdown:
        return False, []
    try:
        old_fm, _ = _parse_doc(old_markdown)
    except Exception:
        return False, []

    warnings: list[str] = []
    old_req = set(str(x) for x in (old_fm.get("required_ids") or []))
    new_req = set(str(x) for x in (new_fm.get("required_ids") or []))
    removed_protected = sorted((old_req & PROTECTED_SECURITY_POLICIES) - new_req)
    for pid in removed_protected:
        warnings.append(f"Security weakening: removes protected policy '{pid}' from required_ids")

    old_forb = set(str(x) for x in (old_fm.get("forbidden") or []))
    new_forb = set(str(x) for x in (new_fm.get("forbidden") or []))
    removed_forb = sorted(old_forb - new_forb)
    for forb in removed_forb:
        warnings.append(f"Security weakening: removes forbidden action '{forb}'")

    if old_fm.get("type") == "workflow" and old_fm.get("schema_version") == 2:
        if new_fm.get("schema_version") != 2:
            raise ValueError("A managed workflow cannot be replaced by a legacy definition")
        updated = {step["step_id"]: step for step in new_fm["steps"]}
        for previous in old_fm["steps"]:
            step_id = previous["step_id"]
            current = updated.get(step_id, {})
            removed = (set(previous["required_policy_ids"]) & PROTECTED_SECURITY_POLICIES).difference(
                current.get("required_policy_ids", [])
            )
            for policy in sorted(removed):
                warnings.append(f"Step {step_id} loses protected policy {policy}")
            for check in sorted(set(previous["required_checks"]).difference(current.get("required_checks", []))):
                warnings.append(f"Step {step_id} loses required check {check}")

    return bool(warnings), warnings


def _removed_policies(kind: str, old_markdown: str, new_fm: dict[str, Any]) -> list[str]:
    """Name each required policy that a role edit drops. Protected ones have their own warning."""
    if kind != "role" or not old_markdown:
        return []
    try:
        old_fm, _ = _parse_doc(old_markdown)
    except Exception:
        return []
    old, new = ({str(item) for item in fm.get("required_ids") or []} for fm in (old_fm, new_fm))
    return [f"This edit removes {policy} from the role's required policies."
            for policy in sorted(old - new - PROTECTED_SECURITY_POLICIES)]


def _unified_diff(relpath: str, old_text: str, new_text: str) -> str:
    # A last line without a line break must not run into the next one.
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{relpath}",
            tofile=f"b/{relpath}",
        )
    )


def _attached_role_text(old_text: str, policy_id: str) -> str:
    """Render exactly the role change used by both preview and owner approval."""
    fm, body = _parse_doc(old_text)
    req = list(fm.get("required_ids") or [])
    if policy_id in req:
        return old_text
    fm["required_ids"] = [*req, policy_id]
    if validate_frontmatter is not None:
        validate_frontmatter(fm)
    return _render_doc(fm, body)


def _attach_role_ids(attach_roles: list[str] | None) -> list[str]:
    if attach_roles is None:
        return []
    if not isinstance(attach_roles, list):
        raise ValueError("attach_roles must be a list of role IDs")
    return list(dict.fromkeys(_validate_id(role, "attach_role") for role in attach_roles))


def _plan_attach_roles(
    kdir: Path,
    policy_id: str,
    attach_roles: list[str],
) -> dict[str, tuple[str, str]]:
    """Compute additive role attachments without changing live files."""
    changes: dict[str, tuple[str, str]] = {}
    if not attach_roles:
        return changes
    active = {d["id"]: d for d in discover_active_docs(kdir) if d.get("type") == "role"}
    for rid in attach_roles:
        _validate_id(rid, "attach_role")
        rdoc = active.get(rid)
        if rdoc is None:
            raise ValueError(f"attach_roles references unknown active role {rid!r}")
        rpath = Path(rdoc["path"])
        rel = rpath.resolve().relative_to(kdir.resolve()).as_posix()
        _confined_path(kdir, rel)
        old_text = rpath.read_text(encoding="utf-8")
        new_text = _attached_role_text(old_text, policy_id)
        if new_text != old_text:
            changes[rel] = (old_text, new_text)
    return changes


def _apply_attach_roles(
    kdir: Path, policy_id: str, attach_roles: list[str],
) -> dict[str, tuple[str, str]]:
    changes = _plan_attach_roles(kdir, policy_id, attach_roles)
    for relpath, (_, text) in changes.items():
        _atomic_write_text(_confined_path(kdir, relpath), text)
    return changes


def _prepare_artifact(kind: str, artifact: str, target: Path) -> str:
    normalized = str(artifact).replace("\r\n", "\n")
    if kind != "policy":
        return normalized
    from .policy_metadata import validate_changes

    new, _ = _parse_doc(normalized)
    old = _parse_doc(target.read_text(encoding="utf-8"))[0] if target.is_file() else {}
    validate_changes(old, new)
    if "injection_tags" in new:
        if not isinstance(new["injection_tags"], list) or not all(isinstance(tag, str) for tag in new["injection_tags"]):
            raise ValueError("injection_tags must be a list of strings")
        return normalized
    if "injection_tags" in old:
        tags = old["injection_tags"]
    elif old.get("source") == "role-feedback" or not old:
        tags = []
    elif old.get("tags", []) != new.get("tags", []):
        tags = injection_tags(old)
    else:
        return normalized
    close = re.search(r"\n---\s*(?:\n|$)", normalized[4:])
    header_end = 4 + close.start() + 1
    rendered = json.dumps(sorted(tags), ensure_ascii=False)
    header_start = normalized.index("\n") + 1
    header = normalized[header_start:header_end]
    root = yaml.compose(header, Loader=yaml.SafeLoader)
    tokens = list(yaml.scan(header))
    if isinstance(root, MappingNode) and root.flow_style:
        brace = root.end_mark.index - 1
        trailing = [token for token in tokens if token.end_mark.index <= brace][-1]
        separator = " " if isinstance(trailing, FlowEntryToken) else ", "
        offset = header_start + brace
        return normalized[:offset] + f'{separator}"injection_tags": {rendered}' + normalized[offset:]
    indent = next(token.start_mark.column for token in tokens if isinstance(token, BlockMappingStartToken))
    end = next((token.start_mark.index for token in tokens if isinstance(token, DocumentEndToken)), len(header))
    offset = header_start + end
    return normalized[:offset] + " " * indent + f"injection_tags: {rendered}\n" + normalized[offset:]


def missing_title(kind: str, frontmatter: dict[str, Any], target: Path) -> str | None:
    """Explain what a new role or policy needs. Existing untitled definitions stay editable."""
    title = frontmatter.get("title")
    if kind not in ("role", "policy") or target.is_file():
        return None
    if isinstance(title, str) and title.strip() and title.strip() != frontmatter.get("id"):
        return None
    return f"Add a title to this {kind}'s frontmatter so people can recognize it, such as 'title: Level Designer'."


def _guard_reserved_document(target: Path, target_id: str, artifact: str) -> None:
    fm, _ = _parse_doc(artifact)
    if str(fm.get("supersedes") or "").casefold().startswith(CHAT_POLICY_PREFIX):
        raise ValueError("Chat policy IDs are reserved for owner review")
    if target.is_file():
        from .injector import _parse_frontmatter

        prior = _parse_frontmatter(target.read_text(encoding="utf-8"))
        if str(prior.get("id") or "").casefold().startswith(CHAT_POLICY_PREFIX) and prior.get("id") != target_id:
            raise ValueError("Chat policy IDs are reserved for owner review")


def _validate_eval_yaml(eval_yaml: str | None) -> str | None:
    if eval_yaml is None or not str(eval_yaml).strip():
        return None
    loaded = yaml.safe_load(eval_yaml)
    if not isinstance(loaded, (dict, list)):
        raise ValueError("eval.yaml must be a YAML mapping with 'cases' or a list of cases")
    if isinstance(loaded, dict) and "cases" in loaded and not isinstance(loaded["cases"], list):
        raise ValueError("eval.yaml 'cases' must be a list")
    return str(eval_yaml).replace("\r\n", "\n")


def _copy_knowledge_without_proposals(src_kdir: Path, dst_kdir: Path) -> None:
    def _ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory).resolve() == src_kdir.resolve():
            return {"proposals"} if "proposals" in names else set()
        return set()

    if src_kdir.exists():
        shutil.copytree(src_kdir, dst_kdir, ignore=_ignore)
    else:
        dst_kdir.mkdir(parents=True, exist_ok=True)


def _check_new_workflow_id(kdir: Path, target_id: str, target: Path) -> None:
    """Knowledge IDs share one namespace, including documents outside the active catalog."""
    from .injector import _parse_frontmatter

    if target != _confined_path(kdir, default_target_relpath("workflow", target_id)):
        raise ValueError("Create a workflow at its own workflow path")
    if target.exists():
        raise ValueError("This workflow ID is already in use. Open the existing workflow or choose a new ID.")
    for path in kdir.rglob("*.md"):
        if "proposals" in path.relative_to(kdir).parts:
            continue
        if not path.resolve().is_relative_to(kdir):
            raise ValueError("Knowledge document escapes its root")
        metadata = _parse_frontmatter(path.read_text(encoding="utf-8"))
        if isinstance(metadata, dict) and metadata.get("id") == target_id:
            raise ValueError("This ID is already used by a knowledge document. Choose a new workflow ID.")


@reuse_frontmatter()
def preview_proposal(
    *,
    kind: str,
    target_id: str,
    artifact_markdown: str,
    knowledge_dir: Path,
    workflow_team_id: str | None = None,
    create_workflow: bool = False,
    evals_dir: Path | None = None,
    target_relpath: str | None = None,
    attach_roles: list[str] | None = None,
    eval_yaml: str | None = None,
    org: OrgPaths | None = None,
) -> dict[str, Any]:
    """Dry-run a candidate artifact in a temp copy and return diffs + eval/trace delta."""
    _validate_kind(kind)
    _validate_id(target_id, "target_id")
    kdir = Path(knowledge_dir).resolve()
    require_complete_library(kdir)
    edir = Path(evals_dir).resolve() if evals_dir is not None else _find_evals_roles_dir(kdir).resolve()

    relpath = target_relpath or default_target_relpath(kind, target_id)
    live_target = _confined_path(kdir, relpath)
    if live_target.suffix.lower() != ".md":
        raise ValueError(f"target_relpath must end with .md, got {relpath!r}")
    if "proposals" in live_target.relative_to(kdir).parts:
        raise ValueError("target_relpath cannot target the proposals directory")

    norm_artifact = _prepare_artifact(kind, artifact_markdown, live_target)
    workflow = None
    if type(create_workflow) is not bool:
        raise ValueError("create_workflow must be a boolean")
    if kind == "workflow":
        from .proposal_order import proposed_ids
        from .workflow_draft import validate_authoring_workflow

        if create_workflow:
            _check_new_workflow_id(kdir, target_id, live_target)
        # It can wait for review together with its new roles and policies. Approval still needs them live.
        workflow = validate_authoring_workflow(
            kdir, target_id, norm_artifact, team_id=workflow_team_id, proposed=proposed_ids(kdir),
        )
    elif workflow_team_id is not None or create_workflow:
        raise ValueError("Workflow creation settings apply only to workflows")
    new_fm, _ = _parse_doc(norm_artifact)
    _guard_reserved_document(live_target, target_id, norm_artifact)
    if str(new_fm.get("id") or "") != target_id:
        raise ValueError(f"Frontmatter id {new_fm.get('id')!r} does not match target_id {target_id!r}")
    if str(new_fm.get("type") or "") != kind:
        raise ValueError(f"Frontmatter type {new_fm.get('type')!r} does not match kind {kind!r}")
    if kind == "role" and "studio_tags" in new_fm:
        _studio_tags(new_fm["studio_tags"])
        _role_tag_frontmatter(_role_tag_sections(norm_artifact)["yaml"])

    title_warning = missing_title(kind, new_fm, live_target)
    clean_eval = _validate_eval_yaml(eval_yaml)
    attach_list = _attach_role_ids(attach_roles)
    if attach_list and kind != "policy":
        raise ValueError("attach_roles is only valid for kind='policy'")

    old_text = live_target.read_text(encoding="utf-8") if live_target.is_file() else ""
    weakened, warnings = _detect_security_weakening(old_text if old_text else None, new_fm)
    warnings.extend(_removed_policies(kind, old_text, new_fm))
    if title_warning:
        warnings.append(title_warning)
    required_roles = set()
    if kind == "policy":
        from .policy_promotion import mandatory_ids, policy_role_bases

        # The managed workflow authority compares mandatory policies with
        # their shared versions verbatim. An attachment may reference one
        # unchanged, but a local edit would invalidate every managed run.
        if target_id in mandatory_ids(org) and norm_artifact != old_text:
            raise ValueError("Mandatory shared policies cannot be edited locally")
        if not new_fm.get("tags"):
            warnings.append("This policy has no tags.")
        if org and org.manifest and target_id in org.manifest.excluded_ids:
            raise ValueError("This policy is excluded by the organization")
        required_roles = set(policy_role_bases(kdir, target_id, attach_list, org))
        if required_roles:
            from datetime import date
            from .injector import _is_temporally_active

            if (new_fm.get("active", True) is not True or new_fm.get("preview_only")
                    or not _is_temporally_active(new_fm, date.today().isoformat())
                    or (org and new_fm.get("organization_id", org.org_id) != org.org_id)):
                raise ValueError("A required policy must be active in the selected organization")
        if not required_roles:
            warnings.append("No active role has this policy in required_ids.")

    from .orgs import _creation_stage

    with _creation_stage(Path(tempfile.gettempdir()), "rr-author-preview-") as tmp_root:
        tmp_kdir = tmp_root / "knowledge"
        tmp_edir = tmp_root / "evals" / "roles"
        _copy_knowledge_without_proposals(kdir, tmp_kdir)
        if edir.is_dir():
            shutil.copytree(edir, tmp_edir)
        else:
            tmp_edir.mkdir(parents=True, exist_ok=True)
        if kind == "role":
            from .proposal_order import proposed_files, read_frontmatter, references

            # The role can't be approved before the proposed policies it adds, so test it as if they were live.
            added = references(kind, new_fm) - references(kind, read_frontmatter(live_target))
            for proposed_relpath, text in proposed_files(kdir, added).items():
                _atomic_write_text(_confined_path(tmp_kdir, proposed_relpath), text)

        scope = None  # As on the dashboard, leave out checks for parts that the organization doesn't use.
        if org and org.manifest:
            scope = {*org.manifest.active_roles, *([target_id] if kind == "role" else [])}
        with reuse_snapshot_docs(tmp_kdir):
            before_tr = role_traces(knowledge_dir=tmp_kdir, evals_dir=tmp_edir, active_roles=scope)

        tmp_target = _confined_path(tmp_kdir, relpath)
        _atomic_write_text(tmp_target, norm_artifact)

        diffs: dict[str, str] = {}
        main_diff = _unified_diff(relpath, old_text, norm_artifact)
        if main_diff:
            diffs[relpath] = main_diff

        role_changes = _apply_attach_roles(tmp_kdir, target_id, attach_list)
        for r_rel, (r_old, r_new) in role_changes.items():
            d = _unified_diff(r_rel, r_old, r_new)
            if d:
                diffs[r_rel] = d

        if clean_eval is not None:
            eval_rel = f"{target_id}.yaml"
            tmp_eval = _confined_path(tmp_edir, eval_rel)
            live_eval = _confined_path(edir, eval_rel)
            old_eval = live_eval.read_text(encoding="utf-8") if live_eval.is_file() else ""
            _atomic_write_text(tmp_eval, clean_eval)
            ediff = _unified_diff(f"evals/roles/{eval_rel}", old_eval, clean_eval)
            if ediff:
                diffs[f"evals/roles/{eval_rel}"] = ediff

        with reuse_snapshot_docs(tmp_kdir):
            after_tr = role_traces(knowledge_dir=tmp_kdir, evals_dir=tmp_edir, active_roles=scope)

    before_by_id = {str(t["id"]): t for t in before_tr}
    after_by_id = {str(t["id"]): t for t in after_tr}

    newly_passing: list[str] = []
    newly_failing: list[str] = []
    affected_roles_set: set[str] = required_roles
    if kind == "role":
        affected_roles_set.add(target_id)

    for tid, at in after_by_id.items():
        bt = before_by_id.get(tid)
        a_pass = bool(at.get("passed"))
        b_pass = bool(bt.get("passed")) if bt is not None else None
        if a_pass and b_pass is not True:
            newly_passing.append(tid)
            if at.get("agent_id"):
                affected_roles_set.add(str(at["agent_id"]))
        elif (not a_pass) and b_pass is not False:
            newly_failing.append(tid)
            if at.get("agent_id"):
                affected_roles_set.add(str(at["agent_id"]))

    dry_run_summary = {
        "before_passed": sum(1 for r in before_tr if r.get("passed")),
        "before_total": len(before_tr),
        "after_passed": sum(1 for r in after_tr if r.get("passed")),
        "after_total": len(after_tr),
        "newly_passing": sorted(newly_passing),
        "newly_failing": sorted(newly_failing),
        "affected_roles": sorted(affected_roles_set),
    }

    return {
        "ok": True,
        "kind": kind,
        "target_id": target_id,
        "target_relpath": relpath,
        "attach_roles": attach_list,
        "warnings": warnings,
        "security_weakening_detected": weakened,
        "diffs": diffs,
        "dry_run_summary": dry_run_summary,
        **({"workflow": workflow} if workflow is not None else {}),
    }



def get_live_doc(
    knowledge_dir: Path,
    evals_dir: Path | None,
    kind: str,
    doc_id: str,
) -> dict[str, Any]:
    """Read the live markdown (and optional sidecar eval) for an existing doc. Read-only."""
    _validate_kind(kind)
    _validate_id(doc_id, "doc_id")
    kdir = Path(knowledge_dir).resolve()
    edir = Path(evals_dir).resolve() if evals_dir is not None else _find_evals_roles_dir(kdir).resolve()

    relpath = default_target_relpath(kind, doc_id)
    live_target = _confined_path(kdir, relpath)
    if "proposals" in live_target.relative_to(kdir).parts:
        raise ValueError("live doc cannot be read from the proposals directory")

    if not live_target.is_file():
        found: Path | None = None
        for md_path in sorted(kdir.rglob("*.md")):
            rel_parts = md_path.resolve().relative_to(kdir).parts
            if "proposals" in rel_parts:
                continue
            try:
                fm, _ = _parse_doc(md_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if str(fm.get("id") or "") == doc_id and str(fm.get("type") or "") == kind:
                found = md_path.resolve()
                break
        if found is None:
            raise FileNotFoundError(f"Live {kind} {doc_id!r} not found under {kdir}")
        if not found.is_relative_to(kdir) or "proposals" in found.relative_to(kdir).parts:
            raise ValueError("live doc cannot be read from the proposals directory")
        live_target = found
        relpath = found.relative_to(kdir).as_posix()

    markdown = live_target.read_text(encoding="utf-8")
    fm, _ = _parse_doc(markdown)
    if str(fm.get("id") or "") != doc_id:
        raise ValueError(f"Live file id {fm.get('id')!r} does not match {doc_id!r}")
    if str(fm.get("type") or "") != kind:
        raise ValueError(f"Live file type {fm.get('type')!r} does not match kind {kind!r}")

    eval_yaml = ""
    for ext in (".yaml", ".yml"):
        cand = _confined_path(edir, f"{doc_id}{ext}")
        if cand.is_file():
            eval_yaml = cand.read_text(encoding="utf-8")
            break

    return {
        "ok": True,
        "kind": kind,
        "target_id": doc_id,
        "target_relpath": relpath,
        "markdown": markdown,
        "eval_yaml": eval_yaml,
    }


def _proposals_root(knowledge_dir: Path) -> Path:
    return Path(knowledge_dir).resolve() / "proposals"


def _proposal_dir(knowledge_dir: Path, proposal_id: str) -> Path:
    _validate_id(proposal_id, "proposal_id")
    return _confined_path(_proposals_root(knowledge_dir), proposal_id)


def stage_proposal(
    *,
    kind: str,
    target_id: str,
    artifact_markdown: str,
    knowledge_dir: Path,
    workflow_team_id: str | None = None,
    create_workflow: bool = False,
    evals_dir: Path | None = None,
    proposal_id: str | None = None,
    target_relpath: str | None = None,
    attach_roles: list[str] | None = None,
    eval_yaml: str | None = None,
    author: str = "studio",
    summary: str = "",
    manager_scope: dict[str, Any] | None = None,
    feedback_scope: dict[str, Any] | None = None,
    org: OrgPaths | None = None,
    review_policy: bool = False,
    bind_base: bool = False,
) -> dict[str, Any]:
    """Stage or update a proposal bundle under knowledge/proposals/<proposal-id>/."""
    from .policy_promotion import chat_policy_path, policy_role_bases, validate_chat_edit, validate_policy_path

    if proposal_id and _validate_id(proposal_id, "proposal_id").startswith(
        (MANAGER_PROPOSAL_PREFIX, FEEDBACK_PREFIX, POLICY_REVISION_PREFIX),
    ):
        raise ValueError("Owner-reviewed proposals cannot be re-staged")
    if manager_scope is not None and (proposal_id or eval_yaml is not None or feedback_scope is not None):
        raise ValueError("Organization manager proposals cannot override proposal fields")
    kdir = Path(knowledge_dir).resolve()
    refuse_superseded(kdir)
    require_complete_library(kdir)
    attach_list = _attach_role_ids(attach_roles)
    chat_policy = target_id.startswith(CHAT_POLICY_PREFIX)
    if review_policy and (kind != "policy" or chat_policy or proposal_id or eval_yaml or manager_scope or feedback_scope):
        raise ValueError("Use ordinary owner review for existing non-chat policies")
    if review_policy:
        _require_host_authoring()
        existing = get_live_doc(kdir, evals_dir, "policy", target_id)
        if target_relpath and target_relpath != existing["target_relpath"]:
            raise ValueError("The revision must use the original policy target")
        target_relpath = existing["target_relpath"]
        eval_yaml = None
    if feedback_scope is not None:
        if (proposal_id or eval_yaml is not None or target_relpath or kind != "policy"
                or attach_list != [feedback_scope["role_id"]]
                or not re.fullmatch(r"policy-feedback-[0-9a-f]{32}", target_id)):
            raise ValueError("Chat proposals require one new policy and one role")
    elif chat_policy:
        _require_host_authoring()
        if kind != "policy" or proposal_id or eval_yaml:
            raise ValueError("Chat policy revisions require a new owner review")
        original = chat_policy_path(kdir, target_id, org)
        canonical_relpath = original.relative_to(kdir).as_posix()
        if target_relpath and target_relpath != canonical_relpath:
            raise ValueError("Chat policy revisions must use the original target")
        target_relpath = canonical_relpath
        eval_yaml = None

    target = _confined_path(kdir, target_relpath or default_target_relpath(kind, target_id))
    if target.name.casefold().startswith(CHAT_POLICY_PREFIX) and not chat_policy:
        raise ValueError("Chat policy IDs are reserved for owner review")
    artifact = _prepare_artifact(kind, artifact_markdown, target)
    if kind == "policy":
        validate_policy_path(kdir, target, target_id)
        fm, _ = _parse_doc(artifact)
        if fm.get("source") == "role-feedback" and not chat_policy:
            raise ValueError("Chat policy provenance is reserved for owner review")
    if chat_policy and feedback_scope is None:
        validate_chat_edit(target, artifact)

    preview = preview_proposal(
        kind=kind, target_id=target_id, artifact_markdown=artifact, knowledge_dir=kdir,
        workflow_team_id=workflow_team_id, create_workflow=create_workflow,
        evals_dir=evals_dir, target_relpath=target_relpath, attach_roles=attach_list, eval_yaml=eval_yaml, org=org,
    )
    if kind != "workflow" and (message := missing_title(kind, _parse_doc(artifact)[0], target)):
        raise ValueError(message)
    policy_scope = None
    reviewed = review_policy or manager_scope is not None or (chat_policy and feedback_scope is None)
    if reviewed:
        if preview["security_weakening_detected"] or not preview["diffs"]:
            raise ValueError("Stage an actual change that preserves security safeguards")
        binding = {
            "artifact": hashlib.sha256(artifact.encode("utf-8")).hexdigest(),
            "base": _manager_base(target),
        }
        if kind == "policy":
            binding["roles"] = policy_role_bases(kdir, target_id, attach_list, org)
        if manager_scope is not None:
            manager_scope = {**manager_scope, **binding}
        else:
            policy_scope = binding | {"organization_id": org.org_id if org else "default"}
    if manager_scope is not None:
        pid = MANAGER_PROPOSAL_PREFIX + uuid.uuid4().hex
    elif feedback_scope is not None:
        pid = target_id.removeprefix("policy-")
    elif policy_scope is not None:
        pid = POLICY_REVISION_PREFIX + uuid.uuid4().hex
    else:
        pid = _validate_id(proposal_id, "proposal_id") if proposal_id else f"prop-{target_id}-{uuid.uuid4().hex[:6]}"
    if reviewed or feedback_scope is not None:
        from .operator_store import _stat

        if os.path.lexists(_proposals_root(kdir)):
            _stat(_proposals_root(kdir), directory=True)
    pdir = _proposal_dir(kdir, pid)
    pdir.mkdir(parents=True, exist_ok=not reviewed and feedback_scope is None)

    now = _utc_now()
    meta_path = pdir / "proposal.json"
    existing_meta: dict[str, Any] = {}
    if meta_path.is_file():
        existing_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if existing_meta.get("status") != "staged":
            raise ValueError("Closed proposals cannot be re-staged")
        if existing_meta.get("workflow_team_id") != workflow_team_id:
            raise ValueError("The workflow team changed. Stage a new proposal.")
        if existing_meta.get("create_workflow", False) != create_workflow:
            raise ValueError("The workflow creation setting changed. Stage a new proposal.")

    rev_history = list(existing_meta.get("revision_history") or [])
    rev_history.append(
        {
            "ts": now,
            "action": "updated" if existing_meta else "staged",
            "author": author,
            "summary": summary or f"Staged {kind} {target_id}",
        }
    )

    meta: dict[str, Any] = {
        "id": pid,
        "status": "staged",
        "kind": preview["kind"],
        "target_id": preview["target_id"],
        "target_relpath": preview["target_relpath"],
        **({"workflow_team_id": workflow_team_id} if workflow_team_id is not None else {}),
        **({"create_workflow": True} if create_workflow else {}),
        "attach_roles": preview["attach_roles"],
        "created_at": str(existing_meta.get("created_at") or now),
        "updated_at": now,
        "author": author,
        "summary": summary or str(existing_meta.get("summary") or f"Proposal for {target_id}"),
        "warnings": preview["warnings"],
        "security_weakening_detected": preview["security_weakening_detected"],
        "dry_run_summary": preview["dry_run_summary"],
        "revision_history": rev_history,
    }
    if manager_scope is not None:
        meta["manager_scope"] = manager_scope
    if feedback_scope is not None:
        meta["feedback_scope"] = feedback_scope
    if policy_scope is not None:
        meta["policy_scope"] = policy_scope
    # A restore replaces one known revision. It must not overwrite a later edit.
    if bind_base:
        meta["expected_base"] = _manager_base(target)
    elif "expected_base" in existing_meta:
        meta["expected_base"] = existing_meta["expected_base"]
    # Editing a stale draft does not bring in what changed since, so it keeps its first base.
    if not existing_meta:
        meta["staged_base"] = _staged_base(target)
    elif "staged_base" in existing_meta:
        meta["staged_base"] = existing_meta["staged_base"]

    try:
        _atomic_write_text(pdir / "artifact.md", artifact)
        if eval_yaml is not None and str(eval_yaml).strip():
            _atomic_write_text(pdir / "eval.yaml", str(eval_yaml).replace("\r\n", "\n"))
        elif (pdir / "eval.yaml").is_file() and eval_yaml == "":
            (pdir / "eval.yaml").unlink()
        _atomic_write_text(meta_path, json.dumps(meta, indent=2) + "\n")
    except BaseException:
        if reviewed or feedback_scope is not None:
            (pdir / "artifact.md").unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
            pdir.rmdir()
        raise

    return {
        "ok": True,
        "proposal": meta,
        "diffs": preview["diffs"],
        "warnings": preview["warnings"],
    }


def _manager_read_base(target: Path) -> bytes | None:
    from .operator_store import _stat

    try:
        _stat(target)
    except FileNotFoundError:
        return None
    return target.read_bytes()


def _manager_base(target: Path) -> str | None:
    content = _manager_read_base(target)
    return hashlib.sha256(content).hexdigest() if content is not None else None


def _staged_base(target: Path) -> str | None:
    return hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None


def _live_changed(kdir: Path, meta: dict[str, Any]) -> bool:
    """Whether the live document changed after this proposal was staged."""
    relpath = str(meta.get("target_relpath") or default_target_relpath(meta["kind"], meta["target_id"]))
    if "staged_base" in meta:
        return _staged_base(_confined_path(kdir, relpath)) != meta["staged_base"]
    # Older proposals did not record it. A later approval that wrote the same document shows the change.
    return any(
        str(other.get("updated_at") or "") >= str(meta.get("created_at") or "")
        and (other.get("target_relpath") == relpath
             or (meta["kind"] == "role" and meta["target_id"] in (other.get("attach_roles") or [])))
        for other in list_proposals(kdir, status="promoted")
    )


def _manager_revision(meta: dict, artifact: str, diffs: dict | None = None) -> str:
    review = json.dumps([meta, artifact, diffs], sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(review.encode("ascii")).hexdigest()


def list_proposals(knowledge_dir: Path, status: str | None = None) -> list[dict[str, Any]]:
    """List proposal bundles by scanning only knowledge/proposals/*/proposal.json."""
    proot = _proposals_root(knowledge_dir)
    if not proot.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for meta_path in sorted(proot.glob("*/proposal.json")):
        if not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(meta, dict) or not meta.get("id"):
            continue
        if status and meta.get("status") != status:
            continue
        out.append(meta)
    out.sort(key=lambda m: str(m.get("updated_at") or ""), reverse=True)
    return out


def get_proposal(
    knowledge_dir: Path,
    proposal_id: str,
    *,
    evals_dir: Path | None = None,
    include_preview: bool = False,
    org: OrgPaths | None = None,
) -> dict[str, Any]:
    """Load a single proposal bundle (metadata + artifact + optional eval.yaml + optional live diff)."""
    if proposal_id.startswith((MANAGER_PROPOSAL_PREFIX, FEEDBACK_PREFIX, POLICY_REVISION_PREFIX)):
        from .operator_store import _stat

        root = _proposals_root(knowledge_dir)
        directory = root / _validate_id(proposal_id, "proposal_id")
        _stat(root, directory=True)
        _stat(directory, directory=True)
        for name in ("proposal.json", "artifact.md", "eval.yaml"):
            path = directory / name
            if os.path.lexists(path):
                _stat(path)
    pdir = _proposal_dir(knowledge_dir, proposal_id)
    meta_path = pdir / "proposal.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"Proposal not found: {proposal_id}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    art_path = pdir / "artifact.md"
    artifact = art_path.read_text(encoding="utf-8") if art_path.is_file() else ""
    eval_path = pdir / "eval.yaml"
    eval_yaml = eval_path.read_text(encoding="utf-8") if eval_path.is_file() else None

    result: dict[str, Any] = {
        "ok": True,
        "proposal": meta,
        "artifact_markdown": artifact,
        "eval_yaml": eval_yaml,
    }
    if proposal_id.startswith(FEEDBACK_PREFIX):
        from .feedback_review import review_detail

        return review_detail(Path(knowledge_dir).resolve(), proposal_id, result, include_preview)
    manager = proposal_id.startswith(MANAGER_PROPOSAL_PREFIX)
    policy_revision = proposal_id.startswith(POLICY_REVISION_PREFIX)
    review_channel = None
    if include_preview and (manager or policy_revision):
        from .policy_promotion import chat_policy_path, policy_role_bases, validate_chat_edit

        scope = meta.get("manager_scope" if manager else "policy_scope")
        channel = "manager" if manager else "policy"
        if (not isinstance(scope, dict) or meta.get("id") != proposal_id
                or (policy_revision and meta.get("kind") != "policy")):
            raise ValueError("Owner-reviewed proposal is invalid")
        if meta.get("status") == "staged":
            try:
                kdir = Path(knowledge_dir).resolve()
                target = _confined_path(kdir, meta["target_relpath"])
                if org and (scope.get("organization_id") != org.org_id or kdir != org.knowledge_dir):
                    raise ValueError("The proposal belongs to another organization")
                if _manager_base(target) != scope.get("base"):
                    raise ValueError("The live definition changed. Stage a new revision.")
                if scope.get("artifact") != hashlib.sha256(artifact.encode("utf-8")).hexdigest():
                    raise ValueError("The staged draft changed. Stage a new revision.")
                if eval_yaml is not None or (meta.get("attach_roles") and meta["kind"] != "policy"):
                    raise ValueError("Owner-reviewed proposal has unexpected side effects")
                if meta["kind"] == "policy":
                    attach_list = _attach_role_ids(meta.get("attach_roles"))
                    bases = policy_role_bases(kdir, meta["target_id"], attach_list, org)
                    if bases != scope.get("roles", {}):
                        raise ValueError("The role definitions changed. Stage a new revision.")
                    if meta["target_id"].startswith(CHAT_POLICY_PREFIX):
                        if chat_policy_path(kdir, meta["target_id"], org) != target:
                            raise ValueError("The chat policy target changed")
                        validate_chat_edit(target, artifact)
                review_channel = channel
            except (KeyError, OSError, TypeError, ValueError, yaml.YAMLError) as exc:
                return {**result, f"{channel}_review_error": str(exc)}
    if include_preview and meta["kind"] == "workflow" and not artifact.strip():
        raise ValueError("The workflow proposal has no definition to validate")
    if include_preview and meta["kind"] == "workflow":
        from .proposal_order import proposed_ids
        from .workflow_draft import validate_authoring_workflow

        _add_order(result, knowledge_dir, org)
        kdir = Path(knowledge_dir).resolve()
        try:
            validate_authoring_workflow(
                kdir, meta["target_id"], artifact, team_id=meta.get("workflow_team_id"), proposed=proposed_ids(kdir),
            )
        except ValueError as exc:
            # A role it uses can be discarded or stop being active. The owner must still be able to read,
            # edit or discard it, and to read it after it is closed.
            if meta.get("status") == "staged":
                result["workflow_error"] = str(exc)
            relpath = str(meta["target_relpath"])
            target = _confined_path(kdir, relpath)
            diff = _unified_diff(relpath, target.read_text(encoding="utf-8") if target.is_file() else "", artifact)
            return {**result, "diffs": {relpath: diff} if diff else {}}
    if include_preview and artifact:
        prev = preview_proposal(
            kind=meta["kind"],
            workflow_team_id=meta.get("workflow_team_id"),
            create_workflow=meta.get("create_workflow", False),
            target_id=meta["target_id"],
            artifact_markdown=artifact,
            knowledge_dir=knowledge_dir,
            evals_dir=evals_dir,
            target_relpath=meta.get("target_relpath"),
            attach_roles=meta.get("attach_roles") or [],
            eval_yaml=eval_yaml,
            org=org,
        )
        result["diffs"] = prev["diffs"]
        if review_channel:
            result[f"{review_channel}_review_revision"] = _manager_revision(meta, artifact, prev["diffs"])
        elif meta.get("status") == "staged":
            result["review_revision"] = _manager_revision({**meta, "eval_yaml": eval_yaml}, artifact, prev["diffs"])
        result["dry_run_summary"] = prev["dry_run_summary"]
        result["warnings"] = prev["warnings"]
        kdir = Path(knowledge_dir).resolve()
        if (meta.get("status") == "staged" and "expected_base" in meta
                and _manager_base(_confined_path(kdir, meta["target_relpath"])) != meta["expected_base"]):
            result["restore_outdated"] = True
            result["warnings"] = [*prev["warnings"], RESTORE_OUTDATED]
        elif meta.get("status") == "staged" and not review_channel and _live_changed(kdir, meta):
            result["live_changed"] = True
            result["warnings"] = [*prev["warnings"], LIVE_CHANGED_WARNING.format(kind=meta["kind"])]
        result["security_weakening_detected"] = prev["security_weakening_detected"]
        if "workflow" in prev:
            result["workflow"] = prev["workflow"]
        _add_order(result, knowledge_dir, org)
        if org is not None and org.manifest is not None:
            try:
                target = _confined_path(org.knowledge_dir, meta["target_relpath"])
                result["activates_role"] = _new_role_manifest_update(org, meta, target) is not None
            except (KeyError, OSError, ValueError, yaml.YAMLError):
                pass  # Promotion reports it.
    return result


def _add_order(result: dict[str, Any], knowledge_dir: Path, org: OrgPaths | None) -> None:
    from .proposal_order import plan

    if result["proposal"].get("status") == "staged":
        place = plan(knowledge_dir, org).get(result["proposal"]["id"])
        if place:
            result["order"] = place


PACK_JOURNAL = ".organization-pack-transaction.json"


def require_complete_library(knowledge_dir: Path) -> None:
    # Read paths cannot replay an interrupted local pack write.
    if os.path.lexists(record_root(knowledge_dir.parent) / "data" / PACK_JOURNAL):
        raise ValueError("Pack import pending. Reopen Import pack in local Studio to recover.")


@contextmanager
def _authoring_lock(org: OrgPaths | None):
    if org is None:
        yield
        return
    # Run start, restart and cancellation use the organization data lock.
    # Default organization pack imports also guard the production directory.
    with _authoring_data_lock(org.data_dir):
        if org.manifest is None:
            with _authoring_data_lock(org.data_dir, production=True):
                yield
        else:
            yield


def _authoring_data_lock(data: Path, *, production: bool = False):
    """Serialize live authoring with managed run startup in the same organization."""
    from .operator_store import _stat
    from .orgs import _CreationLock

    data.mkdir(parents=True, exist_ok=True)
    _stat(data, directory=True)
    if production:
        data = data / "production"
        data.mkdir(exist_ok=True)
        _stat(data, directory=True)
    return _CreationLock(data / ".authoring.lock")


def _new_role_manifest_update(org: OrgPaths, meta: dict, target: Path) -> tuple[Path, bytes, bytes] | None:
    from knowledge.org_schema import OrgManifest
    from .operator_store import _stat

    if meta["kind"] != "role" or meta["status"] != "staged" or target.exists():
        return None
    path = org.org_root / "org.yaml"
    _stat(path)
    original = path.read_bytes()
    raw = yaml.safe_load(original)
    manifest = OrgManifest.model_validate(raw)
    if manifest.id != org.org_id:
        raise ValueError("Organization scope changed before promotion")
    role_id = meta["target_id"]
    if manifest.status != "active" or role_id in manifest.active_roles or role_id in manifest.excluded_ids:
        return None
    try:
        # Older role documents can live outside knowledge/roles. Editing a disabled role must not activate it.
        get_live_doc(org.knowledge_dir, None, "role", role_id)
    except FileNotFoundError:
        raw["active_roles"] = [*manifest.active_roles, role_id]
        OrgManifest.model_validate(raw)
        return path, original, yaml.safe_dump(raw, sort_keys=False, allow_unicode=True).encode("utf-8")
    return None


_PromotionWrite = tuple[Path, bytes | Callable[[Path], None]]


def _apply_promotion(
    writes: list[_PromotionWrite],
    manifest_update: tuple[Path, bytes, bytes] | None,
    *,
    verify: Callable[[], None] | None = None,
) -> None:
    from .operator_store import _stat

    snapshots = [(path, path.read_bytes() if path.exists() else None) for path, _ in writes]
    written = 0
    try:
        for index, (path, content) in enumerate(writes):
            if verify is not None and index == len(writes) - 1:
                verify()
            # A team assignment must project the just-written workflow. Keep
            # its file in the same rollback set as the artifact and receipt.
            if callable(content):
                content(path)
            else:
                _atomic_write_bytes(path, content)
            written += 1
        # Commit the role activation last, after all of its files are ready.
        if manifest_update:
            manifest, original, updated = manifest_update
            _stat(manifest)
            if manifest.read_bytes() != original:
                raise ValueError("Organization manifest changed before promotion")
            _atomic_write_bytes(manifest, updated)
    except BaseException:
        for path, content in reversed(snapshots[:written]):
            if content is None:
                path.unlink()
            else:
                _atomic_write_bytes(path, content)
        raise


def promote_proposal(
    knowledge_dir: Path,
    proposal_id: str,
    *,
    evals_dir: Path | None = None,
    confirm_security_weakening: bool = False,
    author: str = "studio",
    org: OrgPaths | None = None,
    reviewed_policy_revision: str | None = None,
    reviewed_revision: str | None = None,
) -> dict[str, Any]:
    """Atomically promote a staged proposal into live knowledge/ and evals/.

    With reviewed_revision, refuse a proposal that is no longer exactly what was reviewed.
    It is required once the live document has changed since the proposal was staged.
    """
    from .session_management import direct_session_lock

    with (direct_session_lock(org.data_dir) if org else nullcontext()), _authoring_lock(org):
        return _promote_proposal(
            knowledge_dir, proposal_id, evals_dir, confirm_security_weakening, author, org,
            reviewed_policy_revision=reviewed_policy_revision, reviewed_revision=reviewed_revision,
        )


def _promote_proposal(
    knowledge_dir: Path,
    proposal_id: str,
    evals_dir: Path | None,
    confirm_security_weakening: bool,
    author: str,
    org: OrgPaths | None,
    *,
    reviewed_manager_revision: str | None = None,
    reviewed_policy_revision: str | None = None,
    reviewed_revision: str | None = None,
    team_assignment: tuple[Path, Callable[[Path], None]] | None = None,
) -> dict[str, Any]:
    _require_host_authoring()
    kdir = Path(knowledge_dir).resolve()
    edir = Path(evals_dir).resolve() if evals_dir is not None else _find_evals_roles_dir(kdir).resolve()

    from .policy_promotion import policy_write_bytes, validate_policy_path

    require_complete_library(kdir)
    if org is not None and org.manifest is not None and kdir != org.knowledge_dir:
        raise ValueError("Promotion does not match the organization knowledge directory")
    if proposal_id.startswith(FEEDBACK_PREFIX):
        raise ValueError("Chat proposals require owner approval in local Studio")
    manager = proposal_id.startswith(MANAGER_PROPOSAL_PREFIX)
    policy_revision = proposal_id.startswith(POLICY_REVISION_PREFIX)
    reviewed = manager or policy_revision
    revision = reviewed_manager_revision if manager else reviewed_policy_revision
    channel = "manager" if manager else "policy"
    if reviewed and (not revision or confirm_security_weakening):
        raise ValueError("This proposal requires owner approval of the reviewed revision in local Studio")
    from .proposal_order import require_ready

    require_ready(kdir, proposal_id, org)
    bundle = get_proposal(kdir, proposal_id, evals_dir=edir, include_preview=True, org=org)
    if "workflow_error" in bundle:
        raise ValueError(bundle["workflow_error"])
    meta = dict(bundle["proposal"])
    if not reviewed and (
        "manager_scope" in meta or "feedback_scope" in meta or "policy_scope" in meta
        or str(meta.get("target_id", "")).startswith(CHAT_POLICY_PREFIX)
        or Path(str(meta.get("target_relpath", ""))).name.casefold().startswith(CHAT_POLICY_PREFIX)
    ):
        raise ValueError("Chat policies require owner approval of the reviewed revision in local Studio")
    if reviewed:
        if meta.get("status") != "staged":
            raise ValueError("The proposal is no longer staged")
        if revision != bundle.get(f"{channel}_review_revision"):
            raise ValueError(bundle.get(f"{channel}_review_error") or "Proposal changed. Review it again in Studio.")
        if bundle.get("security_weakening_detected"):
            raise ValueError("Owner-reviewed proposals must preserve security safeguards")
    if meta.get("status") != "staged":
        raise ValueError(f"Cannot promote closed proposal {proposal_id!r}")
    if reviewed_revision is not None and (reviewed or reviewed_revision != bundle.get("review_revision")):
        raise ValueError("The proposal or the live definition changed. Review it again.")

    if bundle.get("security_weakening_detected") and not confirm_security_weakening:
        return {
            "ok": False,
            "error": (
                "Promotion blocked by anti-weakening guard: this edit removes a protected security policy "
                "or forbidden action. Pass confirm_security_weakening=True (--allow-security-weakening) to override."
            ),
            "security_weakening_detected": True,
            "warnings": bundle.get("warnings") or [],
            "proposal": meta,
        }

    relpath = str(meta.get("target_relpath") or default_target_relpath(meta["kind"], meta["target_id"]))
    live_target = _confined_path(kdir, relpath)
    if "expected_base" in meta and _manager_base(live_target) != meta["expected_base"]:
        raise ValueError(RESTORE_OUTDATED)
    if bundle.get("live_changed") and reviewed_revision is None:
        raise ValueError(
            f"The live {meta['kind']} changed after this was staged. Review the new difference before approving."
        )
    if org is not None and org.manifest is not None and kdir != org.knowledge_dir:
        raise ValueError("Promotion does not match the organization knowledge directory")
    if org is not None and kdir == org.knowledge_dir:
        from .run_management import check_publication

        check_publication(org, meta, bundle["artifact_markdown"])
    if meta["kind"] == "workflow":
        from .workflow_draft import validate_authoring_workflow

        # The preview also accepts roles and policies that are still proposals.
        validate_authoring_workflow(kdir, meta["target_id"], bundle["artifact_markdown"], team_id=meta.get("workflow_team_id"))
    manifest_update = _new_role_manifest_update(org, meta, live_target) if org and org.manifest else None
    artifact = _prepare_artifact(meta["kind"], bundle["artifact_markdown"], live_target)
    _guard_reserved_document(live_target, meta["target_id"], artifact)
    if meta["kind"] == "policy":
        validate_policy_path(kdir, live_target, meta["target_id"])
        if not reviewed and _parse_doc(artifact)[0].get("source") == "role-feedback":
            raise ValueError("Chat policy provenance is reserved for owner review")
    eval_target = _confined_path(edir, f"{meta['target_id']}.yaml") if bundle.get("eval_yaml") else None

    now = _utc_now()
    meta["status"] = "promoted"
    meta["updated_at"] = now
    meta["warnings"] = bundle.get("warnings") or []
    meta["security_weakening_detected"] = bool(bundle.get("security_weakening_detected"))
    meta["dry_run_summary"] = bundle.get("dry_run_summary") or meta.get("dry_run_summary")
    rev = list(meta.get("revision_history") or [])
    rev.append(
        {
            "ts": now,
            "action": "owner-approved" if reviewed else "promoted",
            **({"revision": revision} if reviewed else {}),
            "author": author,
            "summary": "Promoted to live knowledge"
            + (" (security weakening confirmed)" if confirm_security_weakening and meta["security_weakening_detected"] else ""),
        }
    )
    meta["revision_history"] = rev

    meta_path = _proposal_dir(kdir, proposal_id) / "proposal.json"
    meta_text = json.dumps(meta, indent=2) + "\n"
    changes = _plan_attach_roles(kdir, meta["target_id"], _attach_role_ids(meta.get("attach_roles")))
    content = policy_write_bytes(live_target, artifact) if meta["kind"] == "policy" else artifact.encode("utf-8")
    if manager and meta["kind"] == "role":
        # A preference edit should not rewrite every line of a Windows role file.
        original = _manager_read_base(live_target)
        if original and b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b""):
            content = content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    writes: list[_PromotionWrite] = [(live_target, content)]
    writes.extend((_confined_path(kdir, path), text.encode("utf-8")) for path, (_, text) in changes.items())
    if eval_target:
        writes.append((eval_target, str(bundle["eval_yaml"]).encode("utf-8")))
    if team_assignment:
        writes.append(team_assignment)
    writes.append((meta_path, meta_text.encode("utf-8")))
    verify = None
    run_guard = nullcontext()
    if meta["kind"] == "policy":
        from .policy_injection import verify_policy
        from .policy_promotion import mandatory_ids, policy_role_bases

        if meta["target_id"] in mandatory_ids(org) and _manager_read_base(live_target) != content:
            raise ValueError("Mandatory shared policies cannot be edited locally")
        required = policy_role_bases(kdir, meta["target_id"], _attach_role_ids(meta.get("attach_roles")), org)
        if reviewed:
            scope = meta["manager_scope" if manager else "policy_scope"]
            if _manager_base(live_target) != scope["base"] or required != scope.get("roles", {}):
                raise ValueError("Live knowledge changed during approval")
            if org:
                from .policy_injection import no_affected_runs

                run_guard = no_affected_runs(org, meta["target_id"], required)
        if required:
            verify = lambda: verify_policy(kdir, meta["target_id"], sorted(required), org=org)
    with run_guard:
        _apply_promotion(writes, manifest_update, verify=verify)

    return {
        "ok": True,
        "proposal": meta,
        "written_path": str(live_target),
        "attached_role_files": sorted(changes),
        "eval_written": str(eval_target) if eval_target else None,
    }


def discard_proposal(
    knowledge_dir: Path,
    proposal_id: str,
    *,
    reason: str = "",
    author: str = "studio",
    reviewed_updated_at: str | None = None,
) -> dict[str, Any]:
    """Mark a proposal bundle as discarded without touching live knowledge."""
    kdir = Path(knowledge_dir).resolve()
    if proposal_id.startswith((FEEDBACK_PREFIX, MANAGER_PROPOSAL_PREFIX, POLICY_REVISION_PREFIX)):
        from .operator_store import _stat

        root = kdir / "proposals"
        _stat(root, directory=True)
        _stat(root / _validate_id(proposal_id), directory=True)
        _stat(root / proposal_id / "proposal.json")
    pdir = _proposal_dir(kdir, proposal_id)
    meta_path = pdir / "proposal.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"Proposal not found: {proposal_id}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("status") != "staged":
        raise ValueError("The proposal is no longer staged")
    if reviewed_updated_at is not None and meta.get("updated_at") != reviewed_updated_at:
        raise ValueError("The proposal changed after it was reviewed")
    now = _utc_now()
    meta["status"] = "discarded"
    meta["updated_at"] = now
    rev = list(meta.get("revision_history") or [])
    rev.append(
        {
            "ts": now,
            "action": "discarded",
            "author": author,
            "summary": reason or "Discarded proposal",
        }
    )
    meta["revision_history"] = rev
    _atomic_write_text(meta_path, json.dumps(meta, indent=2) + "\n")
    return {"ok": True, "proposal": meta}


def _read_stdin_json() -> dict[str, Any]:
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("JSON stdin payload must be an object")
    return parsed


def _require_host_authoring() -> None:
    from .workflow_access import _profile_directory

    prefix = Path(sys.prefix).resolve()
    if prefix.parent == _profile_directory() / "project-runtimes":
        raise ValueError("Live authoring requires the local Studio host")


def studio_approve_manager() -> int:
    """Stdio bridge invoked by the authenticated local Studio server."""
    from .org_context import resolve_org
    from .org_resolver import find_code_root
    from .organization_manager import approve_manager_proposal

    try:
        _require_host_authoring()
        root = find_code_root()
        if len(sys.argv) != 2 or Path.cwd().resolve() != root:
            raise ValueError("Organization manager proposals require local Studio")
        result = approve_manager_proposal(resolve_org(root, sys.argv[1]), _read_stdin_json())
    except (OSError, ValueError, RuntimeError, yaml.YAMLError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(redact_obj(result)))
    return 0 if result["ok"] else 1


def studio_workflow(
    org: OrgPaths, command: str, payload: dict, *,
    codex_connection: Callable[[dict], AbstractContextManager], model: str | None,
) -> dict:
    """Dispatch Studio run operations through the same local broker as CLI."""
    from .workflow_access import WorkflowAccess
    from .workflow_controller import provider_binding

    required, optional = {
        "workflow/preview": ({"task"}, {"workflow_id", "team_id"}),
        "workflow/start": ({"task"}, {"workflow_id", "team_id"}),
        "workflow/run": ({"id"}, set()),
        "workflow/dispatch": ({"id", "expected_version", "provider"}, {"worker_id"}),
        "workflow/demo": (set(), set()),
    }[command]
    if not required <= payload.keys() or payload.keys() - required - optional:
        raise ValueError("REFUSE_REQUEST")

    for name, value in payload.items():
        if name == "expected_version":
            if type(value) is not int or value < 1:
                raise ValueError("REFUSE_REQUEST")
        elif not isinstance(value, str) or not value.strip():
            raise ValueError("REFUSE_REQUEST")
        elif name == "task":
            if len(value.encode()) > 32_000:
                raise ValueError("REFUSE_REQUEST")
        elif len(value) > 128 or not ID_RE.fullmatch(value):
            raise ValueError("REFUSE_REQUEST")

    access = WorkflowAccess(org)
    if command == "workflow/demo":
        from .workflow_demo import run_demo

        access.authorize_demo()
        return {"demo": run_demo(
            org.org_id, shared_policies=access.shared_policies(), authorize=access.authorize_demo,
        )}
    access.require_operator()
    if command != "workflow/dispatch":
        access.authorization()
    controller = access.controller(codex_connection=codex_connection)
    if command == "workflow/preview":
        return {"preview": controller.preview(
            payload["task"], payload.get("workflow_id"), team_id=payload.get("team_id"),
        )}
    if command == "workflow/start":
        run = controller.start(
            "studio-" + uuid.uuid4().hex, payload["task"], payload.get("workflow_id"),
            team_id=payload.get("team_id"),
        )
        return {"run": run}
    if command == "workflow/run":
        from .workflow_references import protected_run
        run = controller.inspect(payload["id"])
        if protected_run(controller.store, run["run_id"]):
            # Model-authored messages, rejection text and artifact IDs may quote private inputs.
            run = {key: run[key] for key in (
                "run_id", "version", "organization_id", "workflow_id", "revision", "active_step_id", "status",
            )}
        return {"run": run}

    provider = payload["provider"]
    if provider not in {"mock", "codex-local"}:
        raise ValueError("REFUSE_PROVIDER")
    if provider == "mock":
        access.require_mock()
    dispatch = controller.dispatch(
        payload["id"], expected_version=payload["expected_version"],
        provider=provider_binding(org.org_id, provider, model if provider == "codex-local" else None),
        worker_id=payload.get("worker_id"),
    )
    from .workflow_references import protected_run
    if protected_run(controller.store, payload["id"]):
        dispatch = {"assignment_id": dispatch["assignment_id"]}
    return {"dispatch": dispatch}


def _printable(command: str, out: dict[str, Any]) -> dict[str, Any]:
    # Local editor round trips must preserve the owner's source verbatim.
    if command in ("workflow-draft", "role-tag-draft", "pack", "guides"):
        return out
    if command == "get-doc" and out.get("ok") is not False:
        return {
            **redact_obj({k: v for k, v in out.items() if k not in ("markdown", "eval_yaml")}),
            "markdown": out.get("markdown", ""),
            "eval_yaml": out.get("eval_yaml", ""),
        }
    shown = redact_obj(out)
    if command == "get" and "diffs" in out:
        reviewed = ("diffs", "eval_yaml", "warnings")
        if (any(shown.get(key) != out.get(key) for key in reviewed)
                or shown["proposal"].get("summary") != out["proposal"].get("summary")):
            # The owner must know that this is not all of what would be published.
            shown["hidden_text"] = True
            shown["warnings"] = [
                *(shown.get("warnings") or []),
                "Part of this proposal looks like a secret and is hidden here. "
                f"Read knowledge/proposals/{out['proposal'].get('id')} on your computer before approving.",
            ]
    return shown


def _panel_read(root: Path, request: dict[str, Any]) -> dict[str, Any]:
    from .org_context import resolve_org

    _require_host_authoring()
    try:
        org = resolve_org(root, request["org"])
    except (ValueError, OSError, RecursionError, yaml.YAMLError):
        return {"status": 404, "payload": {"ok": False, "error": "Organization not found"}}
    kdir = org.knowledge_dir
    edir = org.org_root / org.manifest.evals.role_evals if org.manifest else None
    command = request["kind"]
    try:
        if command == "get-doc":
            out = get_live_doc(kdir, edir, request["docKind"], request["id"])
        elif command == "get":
            out = get_proposal(
                kdir, request["id"], evals_dir=edir, include_preview=request.get("preview") is True, org=org,
            )
        elif command == "list":
            from .proposal_order import listed

            out = {"ok": True, "proposals": listed(kdir, org, request.get("status"))}
        else:
            raise ValueError("Invalid read command")
    except Exception as exc:
        out = {"ok": False, "error": str(exc)}
    return {"status": 400 if out.get("ok") is False else 200, "payload": _printable(command, out)}


def _serve_reads() -> None:
    root = Path.cwd()
    for line in sys.stdin.buffer:
        try:
            result = _panel_read(root, json.loads(line))
            response = json.dumps({"ok": True, "data": result}, ensure_ascii=True, allow_nan=False)
        except Exception:
            response = '{"ok":false}'
        print(response, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.authoring")
    parser.add_argument("--repo", type=Path, default=None)
    parser.add_argument("--org", default=None)
    parser.add_argument("--knowledge-dir", type=Path, default=None)
    parser.add_argument("--evals-dir", type=Path, default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("workflow-draft")
    sub.add_parser("pack")
    sub.add_parser("preview")
    sub.add_parser("stage")
    sub.add_parser("guides")

    p_list = sub.add_parser("list")
    p_list.add_argument("--status", default=None)

    p_get = sub.add_parser("get")
    p_get.add_argument("--id", required=True)
    p_get.add_argument("--preview", action="store_true")

    p_get_doc = sub.add_parser("get-doc")
    p_get_doc.add_argument("--kind", required=True, choices=["policy", "role", "workflow"])
    p_get_doc.add_argument("--id", required=True)

    p_promote = sub.add_parser("promote")
    p_promote.add_argument("--id", default=None)
    p_promote.add_argument("--allow-security-weakening", action="store_true")
    p_promote.add_argument("--revision", default=None)

    sub.add_parser("order")

    p_discard = sub.add_parser("discard")
    p_discard.add_argument("--id", default=None)
    p_discard.add_argument("--reason", default="")

    args = parser.parse_args(argv)
    output_command = args.cmd
    try:
        _require_host_authoring()
        from .org_context import resolve_org
        from .org_resolver import find_code_root, select_org
        org = resolve_org(args.repo or find_code_root(), select_org(args.org, pointer=Path.home() / ".reality-rode" / "active-org"))
        if org.org_id != "default" and (args.knowledge_dir is not None or args.evals_dir is not None):
            raise ValueError("Organization path overrides are not allowed")
        kdir = args.knowledge_dir or org.knowledge_dir
        edir = args.evals_dir or (org.org_root / org.manifest.evals.role_evals if org.manifest else None)
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1

    try:
        if args.cmd == "pack":
            from .organization_pack import handle_pack

            if not args.org or args.knowledge_dir is not None or args.evals_dir is not None:
                raise ValueError("Select an explicit organization without path overrides")
            out = {"ok": True, **handle_pack(org.code_root, org.org_id, _read_stdin_json())}
        elif args.cmd == "guides":
            from .studio_guides import studio_guides

            if not args.org or args.knowledge_dir is not None or args.evals_dir is not None:
                raise ValueError("Select an explicit organization without path overrides")
            out = {"ok": True, **studio_guides(org, _read_stdin_json())}
        elif args.cmd == "workflow-draft":
            from .workflow_draft import workflow_draft

            out = workflow_draft(kdir, _read_stdin_json())
        elif args.cmd == "preview":
            payload = _read_stdin_json()
            if "role_tag_action" in payload:
                if not args.org or args.knowledge_dir is not None or args.evals_dir is not None:
                    raise ValueError("Select an explicit organization without path overrides")
                out = _role_tag_preview(org, payload)
                if payload["role_tag_action"] == "draft":
                    output_command = "role-tag-draft"
            else:
                out = preview_proposal(
                    kind=str(payload["kind"]),
                    target_id=str(payload["target_id"]),
                    artifact_markdown=str(payload["artifact_markdown"]),
                    knowledge_dir=kdir,
                    evals_dir=edir,
                    target_relpath=payload.get("target_relpath"),
                    workflow_team_id=payload.get("workflow_team_id"),
                    create_workflow=payload.get("create_workflow", False),
                    attach_roles=payload.get("attach_roles"),
                    eval_yaml=payload.get("eval_yaml"),
                    org=org if kdir == org.knowledge_dir else None,
                )
        elif args.cmd == "stage":
            payload = _read_stdin_json()
            with _authoring_lock(org):
                out = stage_proposal(
                    kind=str(payload["kind"]),
                    target_id=str(payload["target_id"]),
                    artifact_markdown=str(payload["artifact_markdown"]),
                    knowledge_dir=kdir,
                    evals_dir=edir,
                    proposal_id=payload.get("proposal_id"),
                    target_relpath=payload.get("target_relpath"),
                    workflow_team_id=payload.get("workflow_team_id"),
                    create_workflow=payload.get("create_workflow", False),
                    attach_roles=payload.get("attach_roles"),
                    eval_yaml=payload.get("eval_yaml"),
                    author=str(payload.get("author") or "studio"),
                    summary=str(payload.get("summary") or ""),
                    org=org if kdir == org.knowledge_dir else None,
                )
        elif args.cmd == "list":
            from .proposal_order import listed

            out = {"ok": True, "proposals": listed(kdir, org, args.status)}
        elif args.cmd == "get":
            out = get_proposal(kdir, args.id, evals_dir=edir, include_preview=bool(args.preview),
                               org=org if kdir == org.knowledge_dir else None)
        elif args.cmd == "get-doc":
            out = get_live_doc(kdir, edir, args.kind, args.id)
        elif args.cmd == "promote":
            payload = _read_stdin_json() if not args.id else {}
            pid = args.id or str(payload["id"])
            allow_weak = bool(args.allow_security_weakening or payload.get("confirm_security_weakening"))
            policy_revision = pid.startswith(POLICY_REVISION_PREFIX)
            out = promote_proposal(
                kdir,
                pid,
                evals_dir=edir,
                confirm_security_weakening=allow_weak,
                author=str(payload.get("author") or "studio"),
                org=org,
                reviewed_policy_revision=(args.revision if policy_revision else None) or payload.get("reviewed_policy_revision"),
                reviewed_revision=(None if policy_revision else args.revision) or payload.get("reviewed_revision"),
            )
        elif args.cmd == "order":
            from .proposal_order import listed, move_proposal

            payload = _read_stdin_json()
            if payload.keys() != {"id", "position", "order"}:
                raise ValueError("Provide the proposal ID, its new position and the current order")
            with _authoring_lock(org):
                move_proposal(kdir, payload["id"], payload["position"], payload["order"], org)
                out = {"ok": True, "proposals": listed(kdir, org)}
        elif args.cmd == "discard":
            payload = _read_stdin_json() if not args.id else {}
            pid = args.id or str(payload["id"])
            reason = args.reason or str(payload.get("reason") or "")
            with _authoring_lock(org):
                out = discard_proposal(
                    kdir,
                    pid,
                    reason=reason,
                    author=str(payload.get("author") or "studio"),
                    reviewed_updated_at=payload.get("reviewed_updated_at"),
                )
        else:
            return 2
    except Exception as exc:
        error = str(exc)
        if args.cmd == "guides" and not isinstance(exc, ValueError):
            error = "Guides backend unavailable"
        print(json.dumps(redact_obj({"ok": False, "error": error})))
        return 1

    print(json.dumps(_printable(output_command, out)))
    return 0 if out.get("ok", True) is not False else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["panel-reads"]:
        _serve_reads()
    else:
        raise SystemExit(main())
