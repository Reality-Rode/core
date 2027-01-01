"""Read, edit and validate local session and managed workflow drafts."""

from __future__ import annotations

import json
import re
from collections.abc import Set
from datetime import date
from math import isfinite
from pathlib import Path

import yaml
from pydantic import ValidationError
from yaml.nodes import MappingNode, Node, SequenceNode

from knowledge.org_schema import load_manifest, validate_slug
from knowledge.schema import validate_frontmatter

from .role_injection_export import discover_active_docs
from .workflow_engine import validate_execution_constraints
from .workflow_spec import WorkflowContractError, WorkflowSpec, parse_workflow_spec, validate_workflow_spec

_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_FRONTMATTER = re.compile(
    r"\A---[ \t]*\r?\n(?P<yaml>.*?)^---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL | re.MULTILINE,
)
_EDITABLE = ("steps", "communication", "budgets")
_MAX_DEPTH = 64


class _DraftYamlError(ValueError):
    """YAML uses a construct that the draft editor cannot safely preserve."""


class _DraftLoader(yaml.SafeLoader):
    """Accept unambiguous mappings without cross-section YAML references."""

    _depth = 0

    def compose_node(self, parent, index):
        event = self.peek_event()
        if getattr(event, "anchor", None) is not None:
            raise _DraftYamlError("Remove YAML anchors and aliases before editing the workflow draft")
        if self._depth >= _MAX_DEPTH:
            raise _DraftYamlError("Workflow YAML is nested too deeply")
        self._depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def construct_mapping(self, node, deep=False):
        keys: set[str] = set()
        for key, _ in node.value:
            if key.tag != "tag:yaml.org,2002:str":
                raise _DraftYamlError(f"YAML keys must be strings (line {key.start_mark.line + 2})")
            if key.value in keys:
                raise _DraftYamlError(f"Duplicate YAML key on line {key.start_mark.line + 2}")
            keys.add(key.value)
        return super().construct_mapping(node, deep=deep)


def _parse_sections(source: str, *, index_edits: bool = True) -> tuple[dict, dict[str, tuple[int, int]]]:
    """Read strict YAML. Only visual rewrites need block-style source spans."""
    loader = None
    try:
        loader = _DraftLoader(source)
        node = loader.get_single_node()
        if not isinstance(node, MappingNode) or node.tag != "tag:yaml.org,2002:map":
            raise _DraftYamlError("Use a YAML mapping for workflow frontmatter")
        if index_edits and node.flow_style:
            raise _DraftYamlError("Use a block-style YAML mapping for workflow frontmatter")
        frontmatter = loader.construct_document(node)
    except _DraftYamlError:
        raise
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        message = f"Fix workflow YAML on line {mark.line + 2}" if mark else "Fix the workflow YAML"
        raise ValueError(message) from None
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Fix an unsupported scalar in workflow YAML") from None
    finally:
        if loader is not None:
            loader.dispose()

    if not index_edits:
        return frontmatter, {}
    spans = {}
    for key, value in node.value:
        if key.value not in _EDITABLE:
            continue
        if key.start_mark.column != 0 or key.start_mark.line != key.end_mark.line:
            raise ValueError("Use a simple top-level YAML key for each editable workflow section")
        end = _content_end(value)
        if end < len(source) and (not end or source[end - 1] != "\n"):
            newline = source.find("\n", end)
            end = newline + 1 if newline >= 0 else len(source)
        spans[key.value] = key.start_mark.index, end
    return frontmatter, spans


def _content_end(node: Node) -> int:
    # Block collection end marks can be at the next key, after its leading comments.
    if isinstance(node, MappingNode) and not node.flow_style and node.value:
        return _content_end(node.value[-1][1])
    if isinstance(node, SequenceNode) and not node.flow_style and node.value:
        return _content_end(node.value[-1])
    return node.end_mark.index


def _scope(knowledge_dir: Path, *, editing: str | None = None,
           team_id: str | None = None, proposed: Set[tuple[str, str]] = frozenset()) -> tuple[str, set[str], set[str]]:
    root = Path(knowledge_dir).resolve()
    manifest_path = root.parent / "org.yaml"
    if manifest_path.is_symlink():
        raise ValueError("The organization manifest must be a local file")
    try:
        manifest = load_manifest(manifest_path) if manifest_path.is_file() else None
        today = date.today().isoformat()
        docs = [
            doc for doc in discover_active_docs(root)
            if (not manifest or doc["id"] not in manifest.excluded_ids)
            and doc["effective_from"] <= today
        ]
    except (OSError, ValueError, TypeError, yaml.YAMLError):
        raise ValueError("Check the organization manifest and active knowledge documents") from None
    roles = {doc["id"] for doc in docs if doc["type"] == "role"}
    if manifest:
        roles.intersection_update(manifest.active_roles)
    policies = {doc["id"] for doc in docs if doc["type"] == "policy"}
    usable = {ref for ref in proposed if not manifest or ref[1] not in manifest.excluded_ids}
    roles.update(key for kind, key in usable if kind == "role")
    policies.update(key for kind, key in usable if kind == "policy")
    if editing:
        # A fixed team would lose this workflow from its map if the picker
        # offered a participant outside its roster. Derived teams follow steps.
        from .team_maps import build_team_map, export_teams, installed_teams

        installed, _ = installed_teams(root.parent, manifest)
        teams = {team.id: team for team in installed or []}
        if team_id is not None:
            if not isinstance(team_id, str) or team_id not in teams:
                raise ValueError("Select an installed team for this workflow")
            selected = teams[team_id]
            if selected.derive_roles:
                current = build_team_map(root, active_role_ids=roles,
                                         organization_id=manifest.id if manifest else "default",
                                         excluded_ids=manifest.excluded_ids if manifest else ())
                roster = export_teams([selected], current)
                roles.intersection_update(roster[0]["role_ids"] if roster else [])
            else:
                roles.intersection_update(selected.role_ids)
        for team in teams.values():
            if not team.derive_roles and editing in team.workflow_ids:
                roles.intersection_update(team.role_ids)
    return manifest.id if manifest else "default", roles, policies


def _check_identity(frontmatter: dict, target_id: str, *, session: bool = False) -> None:
    if not isinstance(target_id, str) or len(target_id) > 128 or not _ID.fullmatch(target_id):
        raise ValueError("target_id must be a lowercase workflow slug of up to 128 characters")
    if frontmatter.get("id") != target_id or frontmatter.get("workflow_id", target_id) != target_id:
        raise ValueError("Frontmatter id and workflow_id must match target_id")
    if frontmatter.get("type") != "workflow":
        raise ValueError("Frontmatter type must be workflow")
    validate_slug(target_id)
    if session:
        if "schema_version" in frontmatter or any(key in frontmatter for key in ("communication", "budgets", "completion")):
            raise ValueError("Session workflows use role IDs only. Use managed mode for communication, budgets or completion.")
        return
    if type(frontmatter.get("schema_version")) is not int or frontmatter["schema_version"] != 2:
        raise ValueError("Workflow drafts require schema_version 2")


def _check_organization(frontmatter: dict, organization_id: str) -> None:
    if frontmatter.get("organization_id", organization_id) != organization_id:
        raise ValueError("Workflow organization does not match the selected organization")


def _validate_candidate(frontmatter: dict, scope: tuple[str, set[str], set[str]]) -> WorkflowSpec:
    organization_id, roles, policies = scope
    _check_organization(frontmatter, organization_id)
    for field in ("owner", "source"):
        if not isinstance(frontmatter.get(field), str) or not frontmatter[field].strip():
            raise ValueError(f"Enter a non-empty workflow {field}")
    try:
        spec = parse_workflow_spec(frontmatter, organization_id=organization_id)
        validate_workflow_spec(spec, active_role_ids=roles, known_policy_ids=policies)
        if not spec["legacy"]:
            validate_execution_constraints(spec)
    except WorkflowContractError as exc:
        message = str(exc)
        # These parser errors append untrusted values to the message.
        details = {
            "role is missing or disabled:": "Choose an active role in this organization for each step",
            "unknown policy reference:": "Choose active policies in this organization for each step",
            "duplicate worker id ": "Worker IDs must be unique within each step",
            "conflicting worker path scope:": "Worker path scopes within a step must be disjoint",
        }
        for prefix, safe_message in details.items():
            if message.startswith(prefix):
                raise ValueError(safe_message) from None
        raise ValueError(message) from None
    try:
        validate_frontmatter(frontmatter)
    except ValidationError as exc:
        fields = {
            ".".join(map(str, error["loc"])) or "workflow metadata"
            for error in exc.errors(include_input=False, include_context=False, include_url=False)
        }
        raise ValueError(f"Fix workflow frontmatter fields: {', '.join(sorted(fields))}") from None
    return spec


def _session_steps(frontmatter: dict) -> list[str]:
    steps = frontmatter.get("steps", [])
    if not isinstance(steps, list) or any(not isinstance(role, str) for role in steps):
        raise ValueError("Session steps must be an ordered list of role IDs. Use managed mode for structured steps.")
    return steps


def _fixed_game_order(knowledge_dir: Path, target_id: str) -> list[str] | None:
    from .session_hook import STUDIO_STEPS, STUDIO_WORKFLOW_ID, _studio_manifest

    if target_id == STUDIO_WORKFLOW_ID and _studio_manifest(knowledge_dir):
        return STUDIO_STEPS
    return None


def _validate_session(knowledge_dir: Path, frontmatter: dict, scope: tuple[str, set[str], set[str]]) -> WorkflowSpec:
    steps = _session_steps(frontmatter)
    if not steps:
        raise ValueError("Add at least one role to the session workflow")
    for index, role in enumerate(steps, start=1):
        if role not in scope[1]:
            raise ValueError(f"Choose an active role available to this team for session step {index}")
    if frontmatter.get("rework_target") is not None and frontmatter["rework_target"] not in steps:
        raise ValueError("Choose a rework target from the session steps")
    sources = frontmatter.get("rework_roles")
    if sources is not None and (not isinstance(sources, list) or any(role not in steps for role in sources)):
        raise ValueError("Choose rework roles from the session steps")
    fixed_order = _fixed_game_order(knowledge_dir, frontmatter["id"])
    if fixed_order:
        if steps != fixed_order:
            raise ValueError("Game Delivery requires its seven steps in order. Create a new session workflow for a custom route.")
        if "ticket_roles" in frontmatter:
            _validate_ticket_roles(frontmatter["ticket_roles"], scope[1])
    return _validate_candidate(frontmatter, scope)


def _validate_ticket_roles(tickets: object, roles: set[str]) -> None:
    """Check optional specialist grants with the admission path parser."""
    from .git_enforcement import broker_relative_path

    if not isinstance(tickets, dict):
        raise ValueError("Use a mapping of active specialist roles to directory lists for ticket_roles")
    for role, roots in tickets.items():
        if role not in roles:
            raise ValueError("Choose an active team role for each specialist ticket")
        if not isinstance(roots, list) or not roots:
            raise ValueError("Provide at least one directory for each specialist ticket")
        for root in roots:
            if not broker_relative_path(root, allow_directory=True).endswith("/"):
                raise ValueError("Specialist ticket directories must end with a slash")


def validate_authoring_workflow(knowledge_dir: Path, target_id: str, markdown: str,
                                *, team_id: str | None = None,
                                proposed: Set[tuple[str, str]] = frozenset()) -> WorkflowSpec:
    """Apply the editor's format and roster checks to raw proposals and promotion too."""
    match = _FRONTMATTER.match(markdown)
    if not match:
        raise ValueError("Workflow Markdown must begin with YAML frontmatter delimited by '---'")
    frontmatter, _ = _parse_sections(match["yaml"], index_edits=False)
    session = "schema_version" not in frontmatter
    _check_identity(frontmatter, target_id, session=session)
    scope = _scope(knowledge_dir, editing=target_id, team_id=team_id, proposed=proposed)
    if session:
        return _validate_session(knowledge_dir, frontmatter, scope)
    return _validate_candidate(frontmatter, scope)


def validate_candidate(knowledge_dir: Path, frontmatter: dict) -> WorkflowSpec:
    """Validate a candidate using the same reference and feature gates as the runtime."""
    if not isinstance(frontmatter, dict):
        raise ValueError("Workflow frontmatter must be a mapping")
    _check_identity(frontmatter, frontmatter.get("id"))
    return _validate_candidate(frontmatter, _scope(knowledge_dir))


def _json_value(value: object, depth: int = 0) -> bool:
    if depth >= _MAX_DEPTH:
        return False
    if isinstance(value, dict):
        return all(isinstance(key, str) and _json_value(item, depth + 1) for key, item in value.items())
    if isinstance(value, list):
        return all(_json_value(item, depth + 1) for item in value)
    if type(value) is int:
        return abs(value) < 2**53
    if type(value) is float:
        # The browser serializes integral floats as integers.
        return isfinite(value) and not value.is_integer()
    return value is None or isinstance(value, (str, bool))


def _editable_rows(value: object, label: str, *, strings: tuple[str, ...] = (),
                   lists: tuple[str, ...] = (), numbers: tuple[str, ...] = ()) -> list[dict]:
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"Use a list of mappings for {label}")
    for index, row in enumerate(value):
        for key in strings:
            if not isinstance(row.get(key), str):
                raise ValueError(f"Use text for {label}[{index}].{key}")
        for key in lists:
            items = row.get(key)
            if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
                raise ValueError(f"Use a list of strings for {label}[{index}].{key}")
        for key in numbers:
            if key in row and type(row[key]) not in (int, float):
                raise ValueError(f"Use a number for {label}[{index}].{key}")
    return value


def _check_editable(draft: dict) -> None:
    if not _json_value(draft):
        raise ValueError("Use JSON-compatible values in steps, communication and budgets")
    for index, step in enumerate(_editable_rows(
        draft["steps"], "steps", strings=("step_id", "role_id", "output_contract"),
        lists=("required_policy_ids", "exclusive_paths", "required_checks"), numbers=("attempt_limit",),
    )):
        if step.get("workers") is not None:
            _editable_rows(step["workers"], f"steps[{index}].workers", strings=("id",))
    communication = draft["communication"]
    if not isinstance(communication, dict):
        raise ValueError("Use a mapping for communication")
    if communication.get("default", "deny") != "deny":
        raise ValueError("Set communication.default to deny in the workflow Markdown before editing the draft")
    _editable_rows(
        communication.get("edges", []), "communication.edges", strings=("from_step_id", "to_step_id"),
        lists=("kinds",), numbers=("max_rounds", "max_body_bytes"),
    )
    budgets = draft["budgets"]
    if not isinstance(budgets, dict):
        raise ValueError("Use a mapping for budgets")
    for key in ("max_corrective_retries_per_edge", "max_rejection_events", "max_transport_retries"):
        if key in budgets and type(budgets[key]) not in (int, float):
            raise ValueError(f"Use a number for budgets.{key}")


def _read_editable(frontmatter: dict) -> dict:
    communication = frontmatter.get("communication", {})
    if isinstance(communication, dict):
        communication = {"default": "deny", "edges": [], **communication}
    draft = {
        "steps": frontmatter.get("steps", []),
        "communication": communication,
        "budgets": frontmatter.get("budgets", {}),
    }
    _check_editable(draft)
    return draft


def workflow_draft(knowledge_dir: Path, payload: dict) -> dict:
    """Load or apply a structured workflow draft without writing to disk."""
    from .proposal_order import proposed_ids

    if not isinstance(payload, dict) or payload.keys() - {"target_id", "artifact_markdown", "draft"}:
        raise ValueError("Expected target_id, artifact_markdown and optional draft")
    markdown = payload.get("artifact_markdown")
    match = _FRONTMATTER.match(markdown) if isinstance(markdown, str) else None
    if not match:
        raise ValueError("Workflow Markdown must begin with YAML frontmatter delimited by '---'")

    source = match["yaml"]
    frontmatter, spans = _parse_sections(source)
    target_id = payload.get("target_id")
    session = "schema_version" not in frontmatter
    _check_identity(frontmatter, target_id, session=session)
    proposed = proposed_ids(Path(knowledge_dir))
    scope = _scope(knowledge_dir, editing=target_id, proposed=proposed)
    organization_id, roles, policies = scope
    _check_organization(frontmatter, organization_id)
    draft = {"steps": _session_steps(frontmatter)} if session else _read_editable(frontmatter)

    if "draft" in payload:
        edited = payload["draft"]
        if not isinstance(edited, dict) or edited.keys() != draft.keys():
            raise ValueError("Provide only session steps" if session else
                             "Provide JSON-compatible draft steps, communication and budgets")
        edited = {"steps": _session_steps(edited)} if session else _read_editable(edited)

        newline = "\r\n" if "\r\n" in markdown[:match.start("yaml")] else "\n"
        updates = []
        for key in draft:
            if json.dumps(edited[key], sort_keys=True) == json.dumps(draft[key], sort_keys=True):
                continue
            start, end = spans.get(key, (len(source), len(source)))
            rendered = yaml.safe_dump({key: edited[key]}, sort_keys=False, allow_unicode=True, line_break=newline)
            updates.append((start, end, rendered))
        # Apply the source edits backwards so earlier ranges retain their offsets.
        for start, end, rendered in reversed(sorted(updates, key=lambda edit: edit[0])):
            source = source[:start] + rendered + source[end:]
        candidate, _ = _parse_sections(source)
        _check_identity(candidate, target_id, session=session)
        if session:
            _validate_session(knowledge_dir, candidate, scope)
            serialized = {"steps": _session_steps(candidate)}
        else:
            _validate_candidate(candidate, scope)
            serialized = _read_editable(candidate)
        if serialized != edited:
            raise ValueError("The workflow draft could not be serialized without changing its values")
        markdown = markdown[:match.start("yaml")] + source + markdown[match.end("yaml"):]
        draft = edited

    mode = {"mode": "session", "fixed_order": bool(_fixed_game_order(knowledge_dir, target_id))} if session else {}
    return {"ok": True, **mode, "artifact_markdown": markdown, "draft": draft,
            "roles": sorted(roles), "policies": sorted(policies),
            "proposed_roles": sorted(roles & {key for kind, key in proposed if kind == "role"})}
