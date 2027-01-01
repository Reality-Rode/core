"""Build a dashboard team map from one organization's knowledge directory."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from datetime import date, datetime
from html import unescape
import os
from pathlib import Path
import re
import stat
from typing import Any

import yaml
from knowledge.org_schema import OrgTeam, TeamDirectory

from .injector import _load_yaml, _superseded_targets
from .operator_store import _stat
from .records_location import record_root
from .redaction import redact_text
from .session_hook import REWORK_ALLOWED_ROLES
from .watchdog import normalize_config
from .workflow_engine import validate_feature_gates
from .workflow_spec import parse_workflow_spec, validate_workflow_spec


_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_KINDS = {"role", "policy", "workflow"}
TEAM_DIRECTORY_LIMIT = 256 * 1024


def _safe_id(value: object) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None and redact_text(value) == value


def _linked(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


class _TeamDirectoryLoader(yaml.SafeLoader):
    alias_count = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            self.alias_count += 1
            if self.alias_count > 32:
                raise ValueError("Team data contains too many YAML aliases")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise ValueError("Team data must not contain duplicate YAML keys")
        return mapping


def local_team_directory(root: Path, *, require_valid: bool = False) -> TeamDirectory | None:
    """Read local display settings for an organization without following links."""
    path = record_root(root) / "data" / "teams.yaml"
    try:
        _stat(path.parent, directory=True)
        expected = _stat(path)
        with path.open("rb") as stream:
            if not os.path.samestat(os.fstat(stream.fileno()), expected):
                raise ValueError("Team data changed while opening")
            raw = stream.read(TEAM_DIRECTORY_LIMIT + 1)
        if len(raw) > TEAM_DIRECTORY_LIMIT:
            raise ValueError("Team data exceeds the size limit")
        return TeamDirectory.model_validate(yaml.load(raw.decode("utf-8-sig"), Loader=_TeamDirectoryLoader))
    except FileNotFoundError:
        if require_valid and os.path.lexists(path):
            raise ValueError("Team data changed while opening") from None
    except (OSError, ValueError, RecursionError, yaml.YAMLError):
        if require_valid:
            raise ValueError("Local team data is invalid or unsafe") from None
    # Optional display settings must not break the workflow or its history.
    return None


def default_team_directory(root: Path) -> TeamDirectory | None:
    return local_team_directory(root)


def installed_teams(root: Path, manifest: TeamDirectory | None) -> tuple[list[OrgTeam] | None, set[str]]:
    """Return manifest and local teams using the same precedence as the team selector."""
    directory = local_team_directory(root, require_valid=True)
    if manifest is None and directory is None:
        return None, set()
    teams = list(manifest.teams) if manifest is not None else []
    manifest_ids = {team.id for team in teams}
    local = [team for team in directory.teams if team.id not in manifest_ids] if directory else []
    return [*teams, *local], {team.id for team in local if team.derive_roles}


def workflow_team_id(teams: list[dict], workflow_id: str, team_id: str | None = None) -> str | None:
    members = {team["id"] for team in teams if workflow_id in team["workflow_ids"]}
    if team_id is not None:
        if not _safe_id(team_id) or team_id not in members:
            raise ValueError("REFUSE_TEAM: workflow is unavailable for the selected team")
        return team_id
    return next(iter(members)) if len(members) == 1 else None


def _documents(kdir: Path, organization_id: str) -> Iterator[tuple[dict, str]]:
    for directory, subdirs, files in kdir.walk():
        subdirs[:] = sorted(
            name for name in subdirs
            if name.casefold() != "proposals" and not name.startswith(".")
            and not _linked(directory / name)
        )
        for filename in sorted(files):
            path = directory / filename
            try:
                if (path.suffix != ".md" or filename.startswith(".") or _linked(path)
                        or not path.is_file() or not path.resolve().is_relative_to(kdir)):
                    continue
                text = path.read_text(encoding="utf-8")
                match = _FRONTMATTER.match(text)
                if not match:
                    continue
                fm = _load_yaml(match[1])
                if (not isinstance(fm, dict) or not isinstance(fm.get("type"), str)
                        or fm["type"] not in _KINDS or not _safe_id(fm.get("id"))
                        or fm.get("organization_id", organization_id) != organization_id
                        or fm.get("active", True) is not True):
                    continue
                yield fm, text[match.end():]
            except (OSError, ValueError, yaml.YAMLError, RecursionError):
                continue


def _effective_date(value: object, default: date) -> date:
    if value is None:
        return default
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("Invalid knowledge effective date")


def _current_documents(kdir: Path, organization_id: str) -> dict[str, tuple[dict, str]]:
    today = date.today()
    latest: dict[str, tuple[date, dict, str]] = {}
    current: dict[str, tuple[date, dict, str]] = {}
    for fm, body in _documents(kdir, organization_id):
        try:
            start = _effective_date(fm.get("effective_from"), date.min)
            end = _effective_date(fm.get("effective_to"), date.max)
        except ValueError:
            continue
        if start > end:
            continue
        doc_id = fm["id"]
        if doc_id not in latest or latest[doc_id][0] < start:
            latest[doc_id] = start, fm, body
        if start <= today <= end and (doc_id not in current or current[doc_id][0] < start):
            current[doc_id] = start, fm, body

    # An active successor also supersedes older links in its replacement chain.
    pending = [target for _, fm, _ in current.values() for target in _superseded_targets(fm.get("supersedes"))]
    superseded: set[str] = set()
    while pending:
        target = pending.pop()
        if target in superseded:
            continue
        superseded.add(target)
        predecessor = current.get(target) or latest.get(target)
        if predecessor:
            pending.extend(_superseded_targets(predecessor[1].get("supersedes")))
    return {doc_id: (fm, body) for doc_id, (_, fm, body) in sorted(current.items()) if doc_id not in superseded}


def _plain(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = unescape(value)
    text = re.sub(r"<!--.*?(?:-->|\Z)", " ", text, flags=re.DOTALL)
    text = re.sub(r"(?ms)^[ \t]*(?:`{3,}|~{3,}).*?(?:^[ \t]*(?:`{3,}|~{3,})[^\n]*|\Z)", " ", text)
    text = re.sub(r"(?m)^\s*\[[^\]\n]+\]:[^\n]*", " ", text)
    text = re.sub(r"!?\[([^\]\n]*)\](?:\([^\n)]*\)|\[[^\]\n]*\])", r"\1", text)
    text = re.sub(r"\b(?:[a-z][a-z0-9+.-]*://|mailto:)[^\s<>]+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>\n]+>", " ", text)
    text = re.sub(r"(?m)^[ \t]*(?:#{1,6}|>|[-+*]|[0-9]+\.)[ \t]+", "", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]", "", text)
    text = text.replace("`", "").replace("**", "").replace("__", "")
    # Markdown cleanup and line folding can join a credential with its prefix.
    text = redact_text(" ".join(text.split()))
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _ids(value: object) -> list[str]:
    if not isinstance(value, list) or any(not _safe_id(item) for item in value):
        raise ValueError("Expected a list of public identifiers")
    return list(dict.fromkeys(value))


def _legacy_flow(fm: dict, roles: dict[str, dict]) -> dict:
    role_ids = fm.get("steps")
    if (not isinstance(role_ids, list) or not role_ids
            or any(not _safe_id(role) or role not in roles for role in role_ids)):
        raise ValueError("Legacy workflow steps must reference current roles")

    default_target = "role-implementer" if "role-implementer" in role_ids else role_ids[0]
    raw_target = fm.get("rework_target")
    if raw_target is not None and not _safe_id(raw_target):
        raise ValueError("Invalid legacy rework target")
    target = raw_target or default_target
    if target not in role_ids:
        raise ValueError("Legacy rework target is outside the workflow")
    raw_sources = fm.get("rework_roles")
    sources = set(_ids(raw_sources)) if raw_sources is not None else set()
    sources = sources or REWORK_ALLOWED_ROLES

    steps = []
    returns = []
    seen = set(role_ids)
    encountered = set()
    for index, role in enumerate(role_ids, start=1):
        step_id = role
        if role in encountered:
            step_id = f"{role}.{index}"
            while step_id in seen:
                step_id += ".repeat"
        encountered.add(role)
        seen.add(step_id)
        steps.append({"id": step_id, "role": role, "checks": [], "policies": roles[role]["policies"],
                      "output": roles[role]["output"], "attempts": None})
        if role in sources:
            returns.append({"from": step_id, "to": target})

    config = fm.get("watchdog")
    monitor = ""
    if config is not None:
        cfg = normalize_config(config)
        if cfg["role"] in roles:
            monitor = (f'{cfg["role"]} checks every {cfg["cadence_turns"]} turns. '
                       f'Warning at {cfg["token_warn"]:,} tokens and limit at {cfg["token_limit"]:,} tokens.')

    completion = "Completion follows the final handoff."
    on_complete = fm.get("on_complete")
    if on_complete is not None:
        if not isinstance(on_complete, dict):
            raise ValueError("Legacy completion hook must be a mapping")
        hook = on_complete.get("hook")
        if hook is not None:
            if not _safe_id(hook):
                raise ValueError("Invalid legacy completion hook")
            completion = f"Final handoff runs the {hook} completion hook."
    recovery = f"Default rework returns to {target}." if returns else ""
    # A derived team also works with specialists outside the handoff sequence.
    participants = {}
    if fm.get("id") == "game-delivery":
        tickets = fm.get("ticket_roles")
        if isinstance(tickets, dict):
            participants["ticket_roles"] = [role for role in tickets if role in roles]
        editors = fm.get("docs_editors")
        if isinstance(editors, dict):
            participants["docs_editors"] = {
                team: [role for role in names if isinstance(role, str) and role in roles]
                for team, names in editors.items() if _safe_id(team) and isinstance(names, list)
            }
    return {**participants, "steps": steps, "returns": returns, "communication": None,
            "completion": completion, "recovery": recovery, "monitor": monitor}


def _managed_flow(fm: dict, roles: dict[str, dict], policy_ids: Collection[str], organization_id: str) -> dict:
    spec = parse_workflow_spec(fm, organization_id=organization_id)
    validate_workflow_spec(spec, active_role_ids=roles, known_policy_ids=policy_ids)
    validate_feature_gates(spec)
    steps = []
    for step in spec["steps"]:
        if not _safe_id(step["step_id"]):
            raise ValueError("Invalid managed step ID")
        steps.append({"id": step["step_id"], "role": step["role_id"],
                      "checks": _ids(step["required_checks"]), "policies": step["required_policy_ids"],
                      "output": _plain(step["output_contract"], 240), "attempts": step["attempt_limit"]})
    budgets = spec["budgets"]
    hook = spec["completion"]["hook_id"]
    if not _safe_id(hook):
        raise ValueError("Invalid managed completion hook")
    completion = "Completion requires acceptance of every step."
    if hook != "none":
        completion += f" The controller runs the {hook} hook."
    recovery = (
        "A rejection names the exact submission and returns it to its author in a fresh attempt. "
        f'{budgets["max_corrective_retries_per_edge"]} corrective retries per edge, '
        f'{budgets["max_rejection_events"]} rejection events, and '
        f'{budgets["max_transport_retries"]} transport retries.'
    )
    communication = [
        {"from": edge["from_step_id"], "to": edge["to_step_id"], "kinds": list(edge["kinds"]),
         "max_rounds": edge["max_rounds"], "max_body_bytes": edge["max_body_bytes"]}
        for edge in spec["communication"].get("edges", [])
    ]
    return {"steps": steps, "returns": [], "communication": communication,
            "completion": completion, "recovery": recovery, "monitor": ""}


def export_teams(teams: list[OrgTeam], current_map: dict) -> list[dict]:
    current_roles = {role["id"] for role in current_map.get("roles", [])}
    flows = {flow["id"]: flow for flow in current_map.get("workflows", [])}
    workflow_roles = {
        workflow["id"]: [step["role"] for step in workflow["steps"]]
        for workflow in current_map.get("workflows", [])
    }
    exported = []
    for team in teams:
        if not _safe_id(team.id):
            continue
        workflow_ids = [
            workflow_id for workflow_id in team.workflow_ids
            if workflow_id in workflow_roles and current_roles.issuperset(workflow_roles[workflow_id])
        ]
        if team.derive_roles:
            role_ids = list(dict.fromkeys(
                role_id for workflow_id in workflow_ids
                for role_id in (*workflow_roles[workflow_id], *flows[workflow_id].get("ticket_roles", ()),
                                *flows[workflow_id].get("docs_editors", {}).get(team.id, ()))
                if role_id in current_roles
            ))
        else:
            role_ids = [role_id for role_id in team.role_ids if role_id in current_roles]
        role_set = set(role_ids)
        exported.append({
            "id": team.id,
            "name": _plain(team.name, 100) or team.id,
            "role_ids": role_ids,
            "workflow_ids": [
                workflow_id for workflow_id in workflow_ids
                if role_set.issuperset(workflow_roles[workflow_id])
            ],
        })
    return exported


def build_template_map(template: Path) -> dict[str, Any]:
    """Add display-only examples to a validated starter preview, outside installed knowledge."""
    team = build_team_map(template / "knowledge")
    previews = template / "previews"
    if not previews.is_dir() or _linked(previews):
        return team
    roles = {role["id"]: role for role in team["roles"]}
    policies = {policy["id"] for policy in team["policies"]}
    installed = {flow["id"] for flow in team["workflows"]}
    for doc_id, (fm, body) in _current_documents(previews.resolve(), "default").items():
        if (fm["type"] != "workflow" or fm.get("preview_only") is not True or doc_id in installed
                or fm.get("schema_version") != 2 or fm.get("workflow_id", doc_id) != doc_id):
            continue
        try:
            flow = _managed_flow(fm, roles, policies, "default")
        except ValueError:
            continue
        team["workflows"].append({"id": doc_id, "guidance": _plain(body, 1000), "preview_only": True, **flow})
    return team


def build_team_map(
    kdir: Path, *, active_role_ids: Collection[str] | None = None, organization_id: str = "default",
    excluded_ids: Collection[str] = (),
) -> dict[str, Any]:
    """Project public role, policy, and workflow metadata within ``kdir`` only."""
    empty = {"roles": [], "policies": [], "workflows": []}
    try:
        if not kdir.is_dir() or _linked(kdir):
            return empty
        docs = {
            doc_id: doc for doc_id, doc in _current_documents(kdir.resolve(), organization_id).items()
            if doc_id not in excluded_ids
        }
    except OSError:
        return empty

    def saved_name(doc_id: str) -> dict[str, str]:
        fm = docs[doc_id][0]
        name = _plain(fm.get("title"), 120)
        if not name and fm.get("source") == "guided-setup":
            name = _plain(fm.get("name"), 96)
        return {"name": name} if name else {}

    def policy_metadata(doc_id: str) -> dict:
        fm = docs[doc_id][0]
        result = saved_name(doc_id)
        if description := _plain(fm.get("description"), 320):
            result["description"] = description
        if isinstance(fm.get("tags"), list):
            result["tags"] = [text for tag in fm["tags"] if (text := _plain(tag, 64))]
        return result

    policies = {doc_id: _plain(body, 320) for doc_id, (fm, body) in docs.items() if fm["type"] == "policy"}
    roles = {}
    for doc_id, (fm, body) in docs.items():
        if fm["type"] != "role" or (active_role_ids is not None and doc_id not in active_role_ids):
            continue
        try:
            if fm.get("source") == "guided-setup":
                body = body.lstrip().removeprefix(f"# {fm.get('name')}\n")
            roles[doc_id] = {"id": doc_id, **saved_name(doc_id), "responsibility": _plain(body, 400),
                             "policies": [ref for ref in _ids(fm.get("required_ids", [])) if ref in policies],
                             "forbidden": _ids(fm.get("forbidden", [])), "output": _plain(fm.get("output_contract"), 240)}
        except ValueError:
            continue

    flows = []
    for doc_id, (fm, body) in docs.items():
        if fm["type"] != "workflow" or fm.get("preview_only") is True:
            continue
        try:
            version = fm.get("schema_version")
            if version is None:
                flow = _legacy_flow(fm, roles)
            elif type(version) is int and version == 2 and fm.get("workflow_id", doc_id) == doc_id:
                flow = _managed_flow(fm, roles, policies.keys(), organization_id)
            else:
                continue
            if fm.get("source") == "guided-setup" and fm.get("organization_id") == organization_id:
                flow["source"] = "guided-setup"
            flows.append({"id": doc_id, **saved_name(doc_id), "guidance": _plain(body, 1000), **flow})
        except ValueError:
            continue
    return {"roles": list(roles.values()),
            "policies": [{"id": doc_id, **policy_metadata(doc_id), "summary": text} for doc_id, text in policies.items()], "workflows": flows}
