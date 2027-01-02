r"""Role-injection session hook CLI for OpenCode.

Uses only stdlib plus pipeline.injector and pipeline.alignment so it runs with
PYTHONPATH=<checkout>/packages/pipeline/src alone.
"""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
import re
import sqlite3
import tempfile
from collections import Counter
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from contextlib import ExitStack
from functools import wraps
import os
import signal
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .alignment import score_alignment
from .edit_requests import WRITER, asks_for_a_change, rules_out_edits, without_paste
from .folder_access import INTERACTIVE_POLICY, prepare_request
from .usage import bind
from .injector import (
    reuse_frontmatter,
    _extract_body, _parse_frontmatter, build_pack, injection_tags, normalize_provider, read_knowledge_once, resolve_model_hint_source,
    runtime_document, sanitize_handoff,
)
from . import git_attribution, git_enforcement, manager_session, methods, named_role, review_events, review_links, session_commits, studio_worktrees
from . import features, provider_preference
from .pr_changelist_hook import run_on_complete
from .records_location import orgs_root, record_root, superseded
from .redaction import redact_obj, redact_text
from .session_management import direct_session_lock, session_file_lock
from .workflow_controller import (
    STORE_FILENAME,
    WorkflowController,
    has_managed_definitions,
    managed_session,
    provider_binding,
    refusal as workflow_refusal,
)
from .watchdog_profiles import effective_config, guidance
from .watchdog import (
    EDIT_TOOLS,
    acknowledge_reset,
    build_monitor_payload,
    meter_telemetry,
    normalize_config,
    parse_telemetry,
    update_watchdog,
)

if TYPE_CHECKING:
    from .team_directories import TeamRoute

REWORK_ALLOWED_ROLES: frozenset[str] = frozenset(
    {"role-tester", "role-reviewer", "role-security-reviewer"}
)

DEFAULT_WORKFLOW_ID = "feature-delivery"
DEFAULT_STEPS = [
    "role-planner",
    "role-coordinator",
    "role-implementer",
    "role-tester",
    "role-reviewer",
    "role-security-reviewer",
]
STUDIO_TEMPLATE = "game-dev-studio"
STUDIO_WORKFLOW_ID = "game-delivery"
STUDIO_STEPS = [
    "role-producer", "role-game-designer", "role-gameplay-engineer",
    "role-ui-effects-artist", "role-qa-tester", "role-reviewer", "role-security-reviewer",
]
SHELL_TOOLS = {"bash", "shell", "powershell", "cmd", "terminal", "sh", "exec_command"}


def find_core_root() -> Path:
    from .org_resolver import find_code_root
    return find_code_root()


def _custom_org(knowledge_dir: Path) -> bool:
    return (Path(knowledge_dir).parent / "org.yaml").is_file()


_NOT_THE_PROJECT = (
    "Studio repository must match the organization's target repository or one of its Git worktrees. "
    "A separate clone is not supported"
)


def _org_manifest(knowledge_dir: Path):
    from knowledge.org_schema import load_manifest
    path = Path(knowledge_dir).parent / "org.yaml"
    return read_knowledge_once("manifest", path, lambda: load_manifest(path))


def _studio_manifest(knowledge_dir: Path):
    if not _custom_org(knowledge_dir):
        return None
    manifest = _org_manifest(knowledge_dir)
    return manifest if manifest.template and manifest.template.id == STUDIO_TEMPLATE else None


def _tool_files(knowledge_dir: Path | None) -> list[str]:
    """Return the files that the organization's owner lists now as written by the project's tools."""
    if knowledge_dir is None or not _custom_org(knowledge_dir):
        return []
    from knowledge.org_schema import load_manifest
    return load_manifest(Path(knowledge_dir).parent / "org.yaml").tool_written_files


def _default_workflow(knowledge_dir: Path) -> str:
    if not _custom_org(knowledge_dir):
        return DEFAULT_WORKFLOW_ID
    manifest = _org_manifest(knowledge_dir)
    return manifest.default_workflow


def _workflow_path(knowledge_dir: Path, workflow_id: str) -> Path:
    from knowledge.org_schema import validate_slug
    validate_slug(workflow_id)
    root = Path(knowledge_dir).resolve()
    directory = (root / "workflows").resolve()
    path = (directory / (workflow_id + ".md")).resolve()
    if not directory.is_relative_to(root) or not path.is_relative_to(directory):
        raise ValueError("Workflow path escapes knowledge directory")
    return path


def _org_active_roles(knowledge_dir: Path) -> set[str] | None:
    if not _custom_org(knowledge_dir):
        return None
    return set(_org_manifest(knowledge_dir).active_roles)


@dataclass(frozen=True)
class _TeamAdmission:
    route: TeamRoute
    mandatory_policies: tuple[str, ...]
    excluded_ids: frozenset[str]
    route_root: Path | None = None
    route_repo: Path | None = None

    @property
    def policy_ids(self) -> frozenset[str]:
        return frozenset((*self.route.policy_ids, *self.mandatory_policies))

    @property
    def workflow_ids(self) -> tuple[str, ...]:
        return tuple(workflow_id for workflow_id in self.route.workflow_ids if workflow_id not in self.excluded_ids)

    def allows_managed(self, workflow_id: str | None) -> bool:
        return workflow_id in self.route.managed_workflow_ids and workflow_id not in self.excluded_ids


def _build_session_pack(
    knowledge_dir: Path,
    role_id: str,
    task: str,
    *,
    handoff: str | None,
    provider: str | None,
    team: _TeamAdmission | None,
) -> dict:
    if team is None:
        return build_pack(knowledge_dir, role_id, task, budget_notes=4, handoff=handoff, provider=provider)
    if role_id not in team.route.role_ids:
        return {"ok": False, "error": f"Role is unavailable for the directory team: {role_id}"}
    return build_pack(
        knowledge_dir, role_id, task, budget_notes=4, handoff=handoff, provider=provider,
        strict_required_ids=team.mandatory_policies, allowed_policy_ids=team.policy_ids,
        excluded_ids=team.excluded_ids,
    )


def _team_pack_hashes(documents: list[dict[str, Any]]) -> dict[str, str]:
    # Session packs already contain projected text. Live catalog documents
    # retain their full source for editors, so compare the same projection.
    return {
        doc["id"]: hashlib.sha256(runtime_document(doc["text"], doc.get("frontmatter", {})).encode()).hexdigest()
        for doc in documents
    }


_PACK_FIELDS = ("model_hint", "model_hint_source", "model_hints", "provider_preferences", "output_contract", "injected_ids",
                "omitted_ids", "forbidden", "required_ids", "handoff", "pack_text")


def _started_pack(state: dict[str, Any] | None, role_id: str, provider: str | None) -> dict[str, Any] | None:
    """The role pack that an open step started with.

    A role or policy can change while the step is open. The change applies from the next task or step. Loading it
    earlier could allow edits that the step made while they were forbidden.
    """
    if not state or state.get("completed") or state.get("role_id") != role_id or not state.get("pack_text"):
        return None
    pack = {"ok": True, **{key: state.get(key) for key in _PACK_FIELDS}}
    if provider != state.get("provider"):
        # The rules stay, but another provider never gets this one's model.
        pack["model_hint"], pack["model_hint_source"] = resolve_model_hint_source(pack, provider)
    return pack


def _check_provider(
    state: dict[str, Any], pack: dict[str, Any], role_id: str, provider: str | None, *, started: bool,
    assigned: list[str] | None, repo: Path | None, exception: str | None, step_roles: list[str], knowledge_dir: Path,
) -> dict[str, Any] | None:
    """Apply the owner's provider preference to a step that starts, and return a refusal if it has to run elsewhere."""
    # A step keeps its result, unless it is open in a role that was refused and should have been replaced.
    if started and provider == state.get("provider") and not provider_preference.refusal(state.get("provider_preference")):
        pack["provider_preference"] = state.get("provider_preference")
        pack["other_providers"] = state.get("other_providers")
        return None
    found = provider_preference.check(
        pack.get("provider_preferences"), role_id, provider, files=provider_preference.file_count(assigned, repo),
        exception=provider_preference.given_exception(exception))
    if refused := provider_preference.refusal(found):
        return refused
    if found and "/" in (found.get("choice") or ""):
        pack["model_hint"], pack["model_hint_source"] = found["choice"], "preference"
    pack["provider_preference"] = found
    pack["other_providers"] = provider_preference.other_roles(
        knowledge_dir, [role for role in step_roles if role != role_id], provider) or None
    return None


def _session_workflow(
    knowledge_dir: Path, workflow_id: str, state: dict[str, Any] | None, *, team: _TeamAdmission | None = None,
    new_task: bool = False,
) -> dict[str, Any]:
    """The workflow that an open session started with, or the current one for new work."""
    open_state = state if state and not state.get("completed") and state.get("workflow_id") == workflow_id else None
    if open_state and not new_task and (plan := open_state.get("workflow_plan")):
        return {"workflow_id": workflow_id, **plan}
    config = load_workflow_config(knowledge_dir, workflow_id, team=team)
    if open_state and open_state.get("studio_mode") != "ticket":
        # The saved position belongs to other steps, or to steps that an older session did not save. Find it by role.
        role, steps = open_state.get("role_id"), config["steps"]
        if role in steps and steps[int(open_state.get("step", 0)):][:1] != [role]:
            open_state["step"] = steps.index(role)
    return config


def _keep_workflow(state: dict[str, Any], config: dict[str, Any]) -> None:
    state["workflow_plan"] = {key: config[key] for key in ("steps", "rework_roles", "rework_target", "watchdog")}


def _remember_session_pack(state: dict[str, Any], team: _TeamAdmission | None, pack: dict) -> None:
    hashes = _team_pack_hashes(pack["injected"])
    # Records name these, because the live documents can be newer.
    state["pack_versions"] = {key: value[:12] for key, value in hashes.items()}
    if team is not None:
        if hashes != state.get("team_pack_hashes"):
            state.pop("studio_passed_snapshot", None)
        state["team_pack_hashes"] = hashes


def load_workflow_config(
    knowledge_dir: Path,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    *,
    team: _TeamAdmission | None = None,
) -> dict[str, Any]:
    """Load workflow configuration (steps, rework_roles, rework_target, on_complete)."""
    from .authoring import require_complete_library

    require_complete_library(knowledge_dir)
    wf_path = _workflow_path(knowledge_dir, workflow_id)
    fm: dict[str, Any] = {}
    if wf_path.exists():
        fm = _parse_frontmatter(wf_path.read_text(encoding="utf-8")) or {}
    if fm.get("schema_version") is not None:
        raise ValueError("REFUSE_MANAGED: use the managed workflow controller")

    raw_steps = fm.get("steps")
    if _custom_org(knowledge_dir) and (not wf_path.is_file() or not isinstance(raw_steps, list) or not raw_steps or any(not isinstance(s, str) or not s.strip() for s in raw_steps)):
        raise ValueError(f"Organization workflow {workflow_id!r} is missing or has no valid steps")
    steps = [str(s) for s in raw_steps if str(s).strip()] if isinstance(raw_steps, list) and raw_steps else list(DEFAULT_STEPS)
    studio = _studio_manifest(knowledge_dir)
    if studio is not None:
        if workflow_id == STUDIO_WORKFLOW_ID:
            if steps != STUDIO_STEPS:
                raise ValueError("Studio workflow must follow the seven game-delivery steps")
        elif team is None or team.route.org_id != studio.id or workflow_id not in team.workflow_ids:
            raise ValueError("Studio workflow must follow the seven game-delivery steps unless assigned to the directory team")
        elif (fm.get("id"), fm.get("type")) != (workflow_id, "workflow"):
            raise ValueError("Studio workflow document does not match the assigned workflow")
        elif not set(steps) <= set(team.route.role_ids):
            raise ValueError("Workflow contains a role outside the directory team")

    raw_rework_roles = fm.get("rework_roles")
    if isinstance(raw_rework_roles, list) and raw_rework_roles:
        rework_roles = [str(r) for r in raw_rework_roles if str(r).strip()]
    else:
        rework_roles = sorted(REWORK_ALLOWED_ROLES)

    raw_target = fm.get("rework_target")
    if isinstance(raw_target, str) and raw_target.strip():
        rework_target = raw_target.strip()
    else:
        rework_target = "role-implementer" if "role-implementer" in steps else (steps[0] if steps else "role-implementer")

    on_complete = load_workflow_on_complete(knowledge_dir, workflow_id)
    raw_watchdog = fm.get("watchdog")
    if isinstance(raw_watchdog, str) and wf_path.exists():
        # Fallback for environments without PyYAML.
        content = wf_path.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", content, re.DOTALL)
        fallback: dict[str, Any] = {}
        if match:
            active = False
            for line in match.group(1).splitlines():
                if re.match(r"^watchdog\s*:", line):
                    active = True
                    inline = line.split(":", 1)[1].strip()
                    if inline.startswith("{") and inline.endswith("}"):
                        for part in inline[1:-1].split(","):
                            if ":" in part:
                                k, v = part.split(":", 1)
                                fallback[k.strip()] = _strip_yaml_quotes(v.strip())
                    continue
                if active:
                    if line and not line[0].isspace():
                        break
                    if ":" in line:
                        k, v = line.strip().split(":", 1)
                        fallback[k.strip()] = _strip_yaml_quotes(v.strip())
        if fallback:
            for k in ("cadence_turns", "token_warn", "token_limit"):
                if k in fallback and re.fullmatch(r"-?\d+", str(fallback[k])):
                    fallback[k] = int(fallback[k])
            raw_watchdog = fallback
    watchdog_config = normalize_config(raw_watchdog) if raw_watchdog is not None else None
    return {
        "workflow_id": workflow_id,
        "steps": steps,
        "rework_roles": rework_roles,
        "rework_target": rework_target,
        "on_complete": on_complete,
        "watchdog": watchdog_config,
    }


def load_workflow_steps(
    knowledge_dir: Path, workflow_id: str = DEFAULT_WORKFLOW_ID, *, team: _TeamAdmission | None = None,
) -> list[str]:
    return list(load_workflow_config(knowledge_dir, workflow_id, team=team)["steps"])


def _strip_yaml_quotes(value: str) -> str:
    val = value.strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        return val[1:-1]
    return val


def _parse_on_complete_fallback(frontmatter_text: str) -> dict[str, Any] | None:
    """Parse an indented top-level on_complete: mapping without PyYAML."""
    lines = frontmatter_text.splitlines()
    result: dict[str, Any] = {}
    in_block = False
    block_indent: int | None = None
    active_list_key: str | None = None

    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if not in_block:
            if indent == 0 and re.match(r"^on_complete\s*:\s*$", stripped):
                in_block = True
            continue

        if indent == 0:
            break

        if block_indent is None:
            block_indent = indent

        if active_list_key is not None and indent > block_indent and stripped.startswith("- "):
            result[active_list_key].append(_strip_yaml_quotes(stripped[2:]))
            continue

        active_list_key = None
        if indent == block_indent and ":" in stripped:
            key, val = stripped.split(":", 1)
            key = key.strip()
            val = val.strip()
            if not key:
                continue
            if not val:
                result[key] = []
                active_list_key = key
            elif val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                if inner:
                    result[key] = [_strip_yaml_quotes(item) for item in inner.split(",") if item.strip()]
                else:
                    result[key] = []
            else:
                result[key] = _strip_yaml_quotes(val)

    return result or None


def load_workflow_on_complete(
    knowledge_dir: Path,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
) -> dict[str, Any] | None:
    """Load optional on_complete mapping from a workflow document's frontmatter."""
    wf_path = _workflow_path(knowledge_dir, workflow_id)
    if not wf_path.exists():
        return None
    content = wf_path.read_text(encoding="utf-8")
    metadata = _parse_frontmatter(content)
    if isinstance(metadata, dict) and metadata.get("schema_version") is not None:
        raise ValueError("REFUSE_MANAGED: use the managed workflow controller")
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", content, re.DOTALL)
    if not match:
        return None
    fm_text = match.group(1)

    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        yaml = None

    if yaml is not None:
        try:
            parsed = yaml.safe_load(fm_text)
            if isinstance(parsed, dict):
                on_complete = parsed.get("on_complete")
                if isinstance(on_complete, dict) and on_complete:
                    return dict(on_complete)
                return None
        except Exception:
            pass

    return _parse_on_complete_fallback(fm_text)


def _execute_completion_hook(
    knowledge_dir: Path,
    workflow_id: str,
    *,
    repo: Path | None = None,
    dry_run: bool = False,
    base_override: str | None = None,
    title_override: str | None = None,
) -> dict[str, Any] | None:
    on_complete_cfg = load_workflow_on_complete(knowledge_dir, workflow_id)
    if not on_complete_cfg:
        return None
    mode = "dry_run" if dry_run else "auto"
    try:
        kwargs: dict[str, Any] = {
            "repo": repo,
            "mode": mode,
            "base_override": base_override,
        }
        if title_override is not None:
            kwargs["title_override"] = title_override
        return run_on_complete(on_complete_cfg, **kwargs)
    except Exception as exc:  # pragma: no cover - defensive guard
        return {"status": "error", "reason": str(exc)}


def _safe_session_filename(session_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", session_id.strip())
    return cleaned or "default"


def _session_path(data_dir: Path, session_id: str) -> Path:
    return data_dir / "role-sessions" / f"{_safe_session_filename(session_id)}.json"


def _git_session_identity(state: dict[str, Any]) -> str:
    return os.path.normcase(_safe_session_filename(state["session_id"]))


def _checkout_cache(path: Path, valid=None) -> dict[str, list]:
    try:
        if not path.is_file() or path.is_symlink():
            return {}
        digest, _, body = path.read_bytes().partition(b"\n")
        # Also detect damage that leaves valid, correctly typed JSON.
        if digest != hashlib.sha256(body).hexdigest().encode():
            return {}
        entries = json.loads(body)
        if isinstance(entries, dict) and all((valid or _checkout_entry)(row) for row in entries.values()):
            return entries
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _checkout_entry(row: list) -> bool:
    return (isinstance(row, list) and len(row) == 8
            and type(row[0]) is int and type(row[1]) is int and type(row[2]) is bool
            and all(value is None or isinstance(value, str) for value in row[3:]))


def _save_checkout_cache(path: Path, entries: dict[str, list]) -> None:
    body = json.dumps(entries, separators=(",", ":")).encode()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(hashlib.sha256(body).hexdigest().encode() + b"\n" + body)
        temporary.replace(path)
    except OSError:
        pass
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def _draft_time(folder: Path | None) -> float:
    """Say when a chat's draft last changed, without reading it."""
    times = [0.0]
    for path in (folder / "state.json", folder / "actions") if folder else ():
        with suppress(FileNotFoundError):
            times.append(path.stat().st_mtime)
    return max(times)


def _chat_activity(folder: Path | None, session: str, recorded_at: str | None, fallback: float) -> float:
    """Read the draft separately. A message need not change the cached harness session."""
    if folder is None or not (path := folder / "state.json").is_file():
        return 0 if recorded_at else fallback
    draft = json.loads(path.read_text(encoding="utf-8"))
    if draft.get("harness_session") != session:
        return 0 if recorded_at else fallback
    if (folder.parent / (draft.get("parent") or folder.name) / "ended").exists():
        return 0
    actions, activity = folder / "actions", _draft_time(folder)
    if draft.get("open") or draft.get("prompted"):
        return activity
    if recorded_at and activity > datetime.datetime.fromisoformat(recorded_at).timestamp():
        return activity if any(actions.glob("*.json")) else 0
    return 0


def _shared_checkout(data_dir: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Name other sessions of this organization that are using the same checkout."""
    root = (state.get("git_baseline") or {}).get("worktree_root")
    if not root:
        return {}
    own = _session_path(data_dir, state["session_id"]).name
    owner = (state.get("claude_usage") or {}).get("session")
    now, found = time.time(), []
    cache = data_dir / ".shared-checkout.cache"
    previous, current = _checkout_cache(cache), {}
    drafts = record_root(find_core_root()) / "data" if data_dir.parent.parent.name == "orgs" else data_dir
    chats = {folder.name: folder for name in ("claude-sessions", "codex-sessions")
             for folder in (drafts / name).glob("*")}
    for path in (data_dir / "role-sessions").glob("*.json"):
        try:
            info = path.stat()
            folder = chats.get(path.stem) or chats.get(re.sub(r"-task-[0-9]+$", "", path.stem))
            if now - max(info.st_mtime, _draft_time(folder)) > _UNRECORDED_SECONDS:
                continue
            key = [info.st_mtime_ns, info.st_size]
            row = previous.get(path.name)
            if row is None or row[:2] != key:
                if path.name == own:
                    continue
                other = json.loads(path.read_text(encoding="utf-8"))
                role = None if other.get("completed") or other.get("cancelled") else other.get("role_id")
                recorded_at = (other.get("updated_at") if other.get("git_check_run")
                               and other.get("git_check_step") == other.get("git_attribution_started_at") else None)
                row = [*key, bool(other.get("turn")), other.get("session_id"), role,
                       (other.get("git_baseline") or {}).get("worktree_root"),
                       (other.get("claude_usage") or {}).get("session"), recorded_at]
            if _checkout_entry(row):
                current[path.name] = row
            _, _, recorded, session, role, checkout, agent, recorded_at = row
            if (path.name == own or not role or session is None or checkout != root
                    # Claude Code's own agents and earlier tasks.
                    or owner and agent == owner):
                continue
            activity = _chat_activity(folder, session, recorded_at, info.st_mtime)
            age = now - activity
            if age > _UNRECORDED_SECONDS or recorded and age > _ACTIVE_SECONDS:
                continue
            found.append((age, str(session), role))
        except (OSError, ValueError, KeyError, AttributeError):
            continue  # Another process may be replacing the file.
    if current != previous:
        _save_checkout_cache(cache, current)
    if not found:
        return {}
    named = [{"session_id": session, "role_id": role} for _, session, role in sorted(found)[:_NAMED_SESSIONS]]
    count = f"{len(found)} other active session{'s use' if len(found) > 1 else ' uses'} this checkout"
    return {
        "shared_checkout": named,
        "shared_checkout_note": (
            f"{count}: {', '.join(item['session_id'] for item in named)}{', ...' if len(found) > len(named) else ''}. "
            "Changes that they have not recorded can make this session's Git check fail. "
            "Give each session its own Git worktree to avoid this."
        ),
    }


def _runs_path(data_dir: Path) -> Path:
    return data_dir / "role-runs.jsonl"


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def build_pack_text(
    *,
    workflow_id: str,
    step: int,
    role_id: str,
    forbidden: list[str],
    output_contract: str | None,
    injected: list[dict[str, Any]],
    omitted_ids: list[str],
    handoff: str | None,
    include_initial_handoff: bool = False,
) -> str:
    lines: list[str] = [
        f"Role: {role_id} | Workflow: {workflow_id} | Step: {step}",
        f"Forbidden actions: {', '.join(forbidden) if forbidden else 'none'}",
        f"Output contract: {output_contract or 'see role card'}",
        "",
        "## Local folder access (core policy)",
        INTERACTIVE_POLICY,
        "",
        "## Injected Notes",
    ]
    for item in injected:
        lines.append(f"### {item.get('id', 'note')}")
        lines.append((item.get("text") or "").strip())
        lines.append("")

    safe_handoff = sanitize_handoff(handoff) if handoff else None
    if safe_handoff and (step > 0 or include_initial_handoff):
        lines.append("## Handoff from Previous Step")
        lines.append(safe_handoff.strip())
        lines.append("")

    lines.append("## Not in Scope (Omitted)")
    if omitted_ids:
        for oid in omitted_ids:
            lines.append(f"- {oid}")
    else:
        lines.append("- none")

    return "\n".join(lines).strip()


def map_tool_action(tool: str, resource: str = "") -> tuple[str, bool]:
    """Map an OpenCode tool call into an alignment action string and shell flag."""
    t = (tool or "").strip().lower()
    res = (resource or "").strip()
    if t in EDIT_TOOLS:
        return (f"edit-code {res}".strip(), False)
    is_shell = t in SHELL_TOOLS
    return (f"{tool.strip()} {res}".strip(), is_shell)


def _normalize_actions(raw_actions: list[Any]) -> tuple[list[str], bool]:
    mapped: list[str] = []
    shell_ran = False
    for item in raw_actions:
        if isinstance(item, str):
            s = item.strip()
            if s:
                mapped.append(s)
                first = s.split(None, 1)[0].lower()
                if first in SHELL_TOOLS:
                    shell_ran = True
        elif isinstance(item, dict):
            tool = str(item.get("tool") or "")
            resource = str(item.get("resource") or item.get("path") or item.get("command") or "")
            act, is_shell = map_tool_action(tool, resource)
            if act:
                mapped.append(act)
            if is_shell:
                shell_ran = True
    return mapped, shell_ran


def _resolve_session_data_dir(
    data_dir: Path | None = None,
    worktree: Path | None = None,
    sessions_dir: Path | None = None,
) -> Path:
    if worktree is not None:
        return record_root(Path(worktree).resolve()) / "data" / "experiments" / "sessions"
    if sessions_dir is not None:
        directory = Path(sessions_dir)
        return directory.parent if directory.name == "role-sessions" else directory
    return data_dir or (record_root(find_core_root()) / "data")


def _parse_assigned_paths(
    raw: str | list[str] | tuple[str, ...] | None,
) -> list[str] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    return [str(part).strip() for part in raw if str(part).strip()]


def _resolve_repo_for_session(
    *,
    repo: Path | None = None,
    worktree: Path | None = None,
    data_dir: Path | None = None,
) -> Path:
    if repo is not None:
        return Path(repo)
    if worktree is not None:
        return Path(worktree)
    if data_dir is not None:
        return Path(data_dir)
    return find_core_root()


def _docs_editor(knowledge_dir: Path, state: dict[str, Any]) -> bool:
    """Only a local Studio workflow may enroll a directory team's read roles."""
    if (state.get("workflow_id") != STUDIO_WORKFLOW_ID or not state.get("studio_project")
            or not state.get("team_id") or "edit-code" not in state.get("forbidden", ())
            or "edit-docs" in state["forbidden"]):
        return False
    path = _workflow_path(knowledge_dir, STUDIO_WORKFLOW_ID)
    settings = _parse_frontmatter(path.read_text(encoding="utf-8")).get("docs_editors")
    roles = settings.get(state["team_id"]) if isinstance(settings, dict) else None
    return isinstance(roles, list) and state.get("role_id") in roles


def _assign_studio_docs(
    knowledge_dir: Path, state: dict[str, Any], team: _TeamAdmission | None,
    assigned: list[str] | None,
) -> None:
    # Pin on entry to a step. A re-admission must never authorize earlier edits.
    state.pop("docs_only", None)
    if (team is None or not _docs_editor(knowledge_dir, state)
            or team.route.directory != Path(state["studio_project"])):
        return
    from .edit_scope import folder_claim, is_document_claim

    root = _studio_folder(state)
    paths = ["docs/"] if assigned is None else assigned
    if not paths or not all(is_document_claim(root, folder_claim(root, path)) for path in paths):
        return
    state["docs_only"] = True
    state["assigned_paths"] = paths


def _studio_target(manifest: Any) -> Path:
    from .orgs import validate_git_checkout_root

    if manifest.target_repo is None or not Path(manifest.target_repo.path).is_absolute():
        raise ValueError("Studio requires an absolute target repository")
    return validate_git_checkout_root(Path(manifest.target_repo.path))


def _studio_folder(state: dict[str, Any]) -> Path | None:
    """Return the folder that a Studio session works in: its own worktree, or the project folder."""
    folder = state.get("studio_worktree") or state.get("studio_project")
    return Path(folder) if folder else None


def _studio_project(
    knowledge_dir: Path,
    state: dict[str, Any] | None,
    repo: Path | None,
    assigned: list[str] | None = None,
) -> Path | None:
    """Return the folder that the session works in. It is chosen at admission and never changes."""
    if manager_session.is_manager_state(state):
        raise ValueError("Organization Manager sessions support admit, org-edit, record and show")
    manifest = _studio_manifest(knowledge_dir)
    if manifest is None:
        if state and state.get("studio_mode"):
            raise ValueError("Studio session requires its studio organization")
        return None
    from .org_resolver import confined_path

    project = target = _studio_target(manifest)
    if state and state.get("studio_project") != str(target):
        raise ValueError("Studio target repository changed since admission")
    own = (state or {}).get("studio_worktree")
    if own:
        project = Path(own)
        if studio_worktrees.find(target, project) != project:
            raise ValueError(f"This session's worktree is missing or no longer belongs to the project: {own}. "
                             "Restore it, or start a new session")
    if repo is not None and Path(repo).resolve() not in (target, project):
        found = studio_worktrees.find(target, repo)
        if found is None:
            raise ValueError(_NOT_THE_PROJECT)
        if state and found != project:
            raise ValueError(f"This session works in {project}. Start a new session to work in {found}")
        project = found
    if state and state.get("docs_only") and not _docs_editor(knowledge_dir, state):
        raise ValueError("Studio documentation permission was revoked. Start a new session.")
    for path in assigned or []:
        confined_path(project, path.replace("\\", "/"))
    for path in (state or {}).get("assigned_paths") or []:
        confined_path(project, path.replace("\\", "/"))
    return project


def _check_studio_assignment(state: dict[str, Any], assigned: list[str] | None) -> None:
    if assigned is not None and assigned != (state.get("assigned_paths") or []):
        raise ValueError("Studio assignments can change only on handoff or rework")


# Only the in-process adapter may supply a previous reply's snapshot.
_late_snapshot: ContextVar[str | None] = ContextVar("late_snapshot", default=None)


@contextmanager
def late_record(snapshot: str | None):
    token = _late_snapshot.set(snapshot or "")
    try:
        yield
    finally:
        _late_snapshot.reset(token)


def _reply_digest(current: dict | None) -> str:
    if not current:
        return ""
    # The adapter uses passive snapshots, which omit branch information.
    fields = {key: current[key] for key in ("head_sha", "dirty", "worktree_root")}
    fields["index"] = current.get("index", current.get("worktree_index"))
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def _check_session_git(
    state: dict[str, Any], repo: Path, *, studio: bool, data: Path | None = None, reports_write: bool = False,
    knowledge: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    # A record by another session never explains a path that this one reports writing.
    declared = state.get("git_declared_writes") or []

    def attributed_paths(current: dict[str, Any], changed: list[str]) -> set[str]:
        if data is None:
            return set()
        changed = [path for path in changed if not git_enforcement.is_declared(path, declared)]
        return git_attribution.attributed_paths(data, state, current, changed, session=_git_session_identity(state))

    # Only files listed since the session started count, so a session can't excuse its own change by adding to the list.
    tool_files = set(state.get("tool_written_files") or ())
    if reports_write or state.get("git_writer_attribution_blocked") or state.get("git_unclear_write"):
        tool_files = set()
    if tool_files:
        tool_files.intersection_update(_tool_files(knowledge))

    git_check, checked = git_enforcement.check_turn_with_snapshot(
        repo,
        state.get("git_baseline"),
        forbidden=list(state.get("forbidden") or []),
        assigned_paths=state.get("assigned_paths"),
        exclude_runtime=not studio,
        passive=studio,
        docs_only=studio and state.get("docs_only") is True,
        attributed_paths=(
            None if reports_write or state.get("completed") or state.get("git_writer_attribution_blocked")
            else attributed_paths
        ),
        declared=declared,
        tool_files=tool_files,
    )
    current = checked
    if studio:
        # Late records compare against the reply. Ordinary Studio turns still require two matching reads.
        if checked is not None and _late_snapshot.get() is None:
            failure = {}
            current = git_enforcement.snapshot(repo, passive=True, failure=failure)
            if failure:
                git_check["diagnostic"] = failure["diagnostic"]
                git_check["reasons"].extend(failure["reasons"])
        if not git_check.get("active") or not (current or {}).get("head_sha") or checked != current:
            git_check["active"] = False
            git_check["violations"].append("git-inactive")
            if not git_check.get("diagnostic"):
                if current is None:
                    diagnostic = "verification-unavailable"
                    detail = "Could not confirm the Git snapshot. Check checkout and file access, then retry record."
                elif not current.get("head_sha"):
                    diagnostic = "head-unavailable"
                    detail = "Git HEAD did not resolve to a commit. Check the checkout before retrying record."
                else:
                    diagnostic = "snapshot-changed"
                    detail = "Files or the Git index changed during verification. Finish writes and retry record on the same session."
                git_check.update(diagnostic=diagnostic)
                git_check["reasons"].append(detail)
        own = sorted(set(git_check.get("changed") or ()).difference(*(git_check.get("external") or {}).values()))
        if not state.get("assigned_paths") and own and not git_check.get("violations"):
            git_check["violations"].append("assigned-paths")
            git_check["reasons"].append("Studio steps without assigned paths are read-only")
            git_check["reasons"].extend(git_enforcement.split_by_author(
                own, declared, git_check, "git check: this session reports changes to: ",
                "git check: unknown author for changes to: ",
            ))
    return git_check, current


def _check_transition_git(
    state: dict[str, Any], repo: Path, *, studio: bool, data: Path, knowledge: Path | None = None,
    check_only: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    git_check, current = _check_session_git(state, repo, studio=studio, data=data, knowledge=knowledge)
    if git_check.get("violations"):
        # The refusal saves nothing else. Without this, the writer could repeat its record and hide the change.
        if not check_only and state.get("git_disputed") and (saved := _load_state(data, state["session_id"])) is not None:
            _save_state(data, state["session_id"], saved | {"git_disputed": state["git_disputed"]}, atomic=True)
        return {
            "ok": False,
            "error": "; ".join(git_check.get("reasons") or ["git enforcement violation"]),
            "git_check": git_check,
        }, current
    return None, current


def _record_before_role_change(
    session_id: str, state: dict[str, Any], repo: Path, *, data: Path, knowledge: Path,
    team: _TeamAdmission | None, experiment_id: str | None,
) -> dict[str, Any] | None:
    """Record edits that the current role forbids, because the next role is checked by other rules.

    Return the record, or nothing if no rule was broken or a record of this step already says so.
    Raise ValueError if the edits can't be checked or recorded, because the change would hide them.
    """
    saved = _load_state(data, session_id)
    if not saved or saved.get("completed") or not saved.get("role_id") or saved.get("git_baseline") is None:
        return None
    check, _ = _check_session_git(copy.deepcopy(saved), repo, studio=False, data=data, knowledge=knowledge)
    if "worktree-mismatch" in check["violations"] or (
            not check.get("active") and (saved["git_baseline"] or {}).get("head_sha")):
        raise ValueError("; ".join(check.get("reasons") or ["git check: could not compare the work with its baseline"]))
    # Each step has its own baseline, so an earlier step's check says nothing about this one.
    step = saved.get("git_attribution_started_at")
    known = (saved.get("last_git_check") or {}) if step and saved.get("git_check_step") == step else {}
    if not check["violations"] or all(
            set(check.get(key) or ()) <= set(known.get(key) or ()) for key in ("violations", "changed")
    ) and _run_logged(data, saved.get("git_check_run")):
        return None
    row = record_session(session_id, [], data_dir=data, repo=repo, knowledge_dir=knowledge, team=team,
                         experiment_id=experiment_id)
    if row.get("ok") is False:
        raise ValueError(f"Could not record the work of {saved['role_id']} before the role change: {row.get('error')}")
    state.update({key: value for key, value in (_load_state(data, session_id) or {}).items() if saved.get(key) != value})
    return {key: row[key] for key in ("id", "role_id", "compliant", "reason")}


def _managed_controller(
    *, knowledge_dir: Path, data_dir: Path, repository: Path, org_id: str
) -> WorkflowController:
    manifest_path = Path(knowledge_dir).parent / "org.yaml"
    manifest = None
    if manifest_path.is_file():
        from knowledge.org_schema import load_manifest
        manifest = load_manifest(manifest_path)
        if manifest.id != org_id:
            raise ValueError("REFUSE_RUN: knowledge organization does not match selected organization")
    return WorkflowController(
        organization_id=org_id, repository=repository, knowledge_dir=knowledge_dir, data_dir=data_dir,
        active_role_ids=manifest.active_roles if manifest else None,
        default_workflow_id=manifest.default_workflow if manifest else DEFAULT_WORKFLOW_ID,
        excluded_ids=manifest.excluded_ids if manifest else (),
    )


def _managed_refusal(data_dir: Path, *identifiers: str | None) -> dict[str, Any] | None:
    if managed_session(data_dir, *identifiers):
        return {"ok": False, "error": "REFUSE_MANAGED: use the managed workflow controller"}
    return None


def _mark_resumed(state: dict) -> bool:
    wd = state.get("watchdog") or {}
    if not (wd.get("intervention") or {}).get("acknowledged") or wd.get("reset_required"):
        return False
    wd["last_intervention"] = wd.pop("intervention")
    wd["reason"] = "Assignment resumed after compaction"
    wd["updated_at"] = _utc_now()
    return True


def _resume_note(state: dict) -> dict | None:
    note = state.get("watchdog_checkpoint")
    if note and note.get("role_id") == state.get("role_id") and note.get("step") == state.get("step"):
        return note
    return None


def _role_feedback_instructions(state: dict[str, Any]) -> str:
    scope = state.get("role_feedback_scope")
    if not scope or state.get("completed") or not state.get("role_id") or state.get("experiment_id"):
        return ""
    command = (
        "python -B -m pipeline.session_hook feedback "
        f'--session {state["session_id"]} --org {state["org_id"]} --request-json -'
    )
    return (
        "\n\n## Reusable role feedback\n"
        "When the user directly states a lasting behavior for a RealityRode role, or asks "
        'you to propose a role rule, submit it before handing off and continue the current task. '
        "An explicitly named role may differ from yours. Use its exact role name or ID. Use "
        '`self` only when “you” clearly refers to the current admitted role. '
        "Ask one short question if the target or reusable rule is unclear. Skip one-time directions, "
        "opt-outs, quoted or pasted material, logs, tool outputs, agent messages and handoffs. "
        "Run "
        f"`{command}`, reusing admission's --repo argument if supplied. Send one JSON "
        "object on stdin with these three required fields "
        '`{"role":"Reviewer","rule":"Include a minimal example for each bug finding.",'
        '"request_id":"<new-opaque-id>"}`. Keep the rule to one plain sentence of at most '
        "600 characters. You may suggest a short plain-text title and description and a list of "
        "descriptive tags in optional title, description and tags fields. Reuse the opaque ID and "
        "the same fields when retrying the same submission. "
        "Keep chat excerpts, private context, credentials and project identifiers out of the request "
        "and out of recording. Use the receipt to report the actual status and include the Studio "
        "review link when available. If saving fails, say so briefly and continue the task."
    )


def _write_access_notice(state: dict[str, Any]) -> str:
    """Tell a Studio session before it starts that its edits would fail the check."""
    unit = "ticket" if state.get("studio_mode") == "ticket" else "step"
    editor = "edit-code" not in (state.get("forbidden") or [])
    if state.get("assigned_paths"):
        if editor or state.get("docs_only"):
            return ""
        return (
            f"\n\n## Read-only\nThis {unit} is read-only. This role may not edit code, and the assigned paths do not qualify "
            "for a documentation assignment. That needs an enrolled role and only .md or .txt files or folders under docs/. "
            "Write a new folder with a dot in its name with a final \"/\"."
        )
    if editor and unit == "ticket":
        return ("\n\n## Read-only\nThis ticket is read-only. No project paths are assigned for editing. "
                "Ask the user to approve the smallest folders needed with `assign` before editing.")
    notice = (f"\n\n## Read-only\nThis {unit} is read-only. No project paths are assigned for editing. "
              f"Paths can be set only when a {unit} starts, with `--assigned-paths`.")
    if not editor:
        return notice
    return notice + (
        " This role normally edits files, so if the task needs changes, stop and tell the lead before you start. "
        "The lead can admit a new session as a ticket for this role, with `--auto-role`, "
        f"{state['role_id']} in the task and `--assigned-paths \"<folder or file>\"`."
    )


def _pack_response(state: dict[str, Any], data: Path | None = None) -> dict[str, Any]:
    if state.get("cancelled") is True:
        return {"ok": True, "cancelled": True, "completed": False}
    resp = {
        "meter": state.get("meter"),
        "ok": True,
        "workflow_id": state.get("workflow_id", DEFAULT_WORKFLOW_ID),
        "workflow_run_id": state.get("workflow_run_id"),
        "org_id": state.get("org_id", "default"),
        "completed": bool(state.get("completed", False)),
        "role_id": state.get("role_id"),
        "step": state.get("step", 0),
        "model_hint": state.get("model_hint"),
        "model_hint_source": state.get("model_hint_source"),
        "provider": state.get("provider"),
        "model_hints": dict(state.get("model_hints") or {}),
        "injected_ids": list(state.get("injected_ids") or []),
        "omitted_ids": list(state.get("omitted_ids") or []),
        "forbidden": list(state.get("forbidden") or []),
        "required_ids": list(state.get("required_ids") or []),
        "pack_text": state.get("pack_text") or "",
        "handoff": state.get("handoff"),
        "suggested_role": state.get("suggested_role"),
        "suggestion_confidence": state.get("suggestion_confidence"),
        "suggestion_signals": list(state.get("suggestion_signals") or []),
    }
    for key in ("provider_preference", "other_providers"):
        if state.get(key):
            resp[key] = copy.deepcopy(state[key])
    if state.get("experiment_id"):
        resp["experiment_id"] = state["experiment_id"]
    if state.get("team_id"):
        resp["team_id"] = state["team_id"]
    if state.get("studio_mode"):
        resp["studio_mode"] = state["studio_mode"]
    if state.get("studio_worktree"):
        resp["studio_worktree"] = state["studio_worktree"]
        if state.get("role_id") and not state.get("completed"):
            resp["pack_text"] += (
                f"\n\n## Your worktree\nThis session works only in {state['studio_worktree']}. If you run `pipeline.session_hook` "
                "yourself, add `--repo` with that folder. The Git check does not cover the project folder, so use another session there to "
                "bring this work in. Record this session before you remove the worktree."
            )
    if state.get("assigned_paths"):
        resp["assigned_paths"] = list(state["assigned_paths"])
    elif state.get("studio_project") and state.get("role_id") and not state.get("completed"):
        resp["assigned_paths"] = []
    if state.get("studio_project") and state.get("role_id") and not state.get("completed"):
        resp["pack_text"] += _write_access_notice(state)
    if state.get("docs_only") and not state.get("completed"):
        resp["docs_only"] = True
        resp["pack_text"] += (
            "\n\n## Documentation assignment\n"
            "You may create and edit ordinary Markdown (.md) and text (.txt) under the project docs/ "
            "folder within these assigned paths: " + json.dumps(state["assigned_paths"]) + ". "
            "Keep code, agent instructions, policies, tests and automation unchanged. "
            "Do not delete, rename or commit files. Record the changed paths and verification."
        )
    if state.get("rework_count"):
        resp["rework_count"] = int(state["rework_count"])
    if state.get("rework_history"):
        resp["rework_history"] = list(state["rework_history"])
    if note := _resume_note(state):
        resp["watchdog_checkpoint"] = note
    if state.get("last_git_check") is not None:
        resp["last_git_check"] = state["last_git_check"]
    if work := state.get("review_assignment"):
        resp["review_assignment"] = {key: work.get(key) for key in (
            "request_id", "author_session", "author_role", "work_item_id", "round", "files", "decision")}
    if review_note := review_links.note(state):
        resp["review_note"] = review_note
    extra_sections = (provider_preference.section(state.get("provider_preference"))
                      + provider_preference.others_section(state.get("other_providers"))
                      + review_links.instructions(state) + _role_feedback_instructions(state))
    if data is not None:
        extra_sections += methods.card(data, state)
    if extra_sections:
        pack_text = resp["pack_text"]
        boundary = pack_text.rfind("\n\n## Handoff from Previous Step\n")
        if boundary < 0:
            boundary = pack_text.rfind("\n\n## Not in Scope (Omitted)\n")
        if boundary < 0:
            boundary = len(pack_text)
        resp["pack_text"] = pack_text[:boundary] + extra_sections + pack_text[boundary:]
    return resp


def _assignment_response(state: dict[str, Any], knowledge: Path, data: Path) -> dict[str, Any]:
    response = _pack_response(state, data)
    if state.get("team_id") and not state.get("completed"):
        # The optional knowledge package can be unavailable in isolated
        # project runtimes (for example when Git is absent from PATH).
        try:
            from .guide_session import admission
        except ImportError:
            return response
        if extra := admission(state, knowledge, data):
            response.update(extra)
    return response


def _load_state(data_dir: Path, session_id: str) -> dict[str, Any] | None:
    p = _session_path(data_dir, session_id)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _delivered(data, state, cause, previous=None):
    """Manual commands deliver immediately. Hook adapters confirm delivery after fitting the pack."""
    role = state["role_id"]
    usage = state.get("claude_usage") or {}
    if usage.get("session"):
        identity = json.dumps([usage["session"], usage.get("agent")]).encode()
        name = ".last-role-" + hashlib.sha256(identity).hexdigest()
        index = data / "chat-roles" / name
        index.parent.mkdir(exist_ok=True)
        cached = _checkout_cache(index if index.exists() else data / name, lambda row: isinstance(row, str))
        previous = cached.get("role", previous)
        _save_checkout_cache(index, {"role": role})
    if previous and previous != role:
        state.setdefault("role_changes", []).append({
            "previous_role": previous, "new_role": role, "cause": cause, "time": _utc_now(),
            "turn": state.get("turn", 0) + 1,
        })
    state["delivered_role"] = role


def hook_delivery(file, session, role, cause, previous):
    data = Path(file).parent.parent
    with session_file_lock(data, Path(file).name.casefold()):
        state = _load_state(data, session)
        if state and state.get("role_id") == role and not state.get("cancelled"):
            _delivered(data, state, cause, previous)
            _save_state(data, session, state, atomic=True)


def _guide_reference(brief, response):
    """Pass only the receiving assignment's citation, never a Guide excerpt or session cursor."""
    if guide := response.get("guide_context"):
        citation = {"guide_id": guide["guide_id"], "revision": guide["revision"]}
        if section := guide.get("reference", {}).get("section_id"):
            citation["section_id"] = section
        brief["guide"] = redact_obj(citation)
    return brief


def _brief(state, role, text, acceptance, paths, reviewed=None):
    method = (state.get("methods_used") or {}).get(role)
    fields = {"role": role, "task": state.get("task"), "feature": features.saved(state),
              "workflow_run_id": state.get("workflow_run_id"), "assigned_paths": paths,
              "method": {key: method[key] for key in ("method_id", "revision") if key in method} if method else None,
              "acceptance": sanitize_handoff(acceptance) if acceptance else None,
              "handoff": sanitize_handoff(text), "reviewed_session": reviewed}
    brief = redact_obj({k: v for k, v in fields.items() if v is not None and v != ""})
    for key in ("task", "acceptance", "handoff"):
        if len(brief.get(key, "")) > 2000:
            brief[key] = brief[key][:2000] + " [truncated, coordinator must supply the rest]"
    return brief


def _cancelled_refusal(state: dict | None) -> dict[str, Any] | None:
    if (state or {}).get("cancelled") is True:
        return {"ok": False, "cancelled": True, "error": "This session was closed in Studio. Use a new session ID."}
    return None


def _verify_mutation_route(team: _TeamAdmission | None) -> None:
    if team and team.route_root is not None:
        if _session_route(team.route_root, team.route_repo, team.route.org_id) != team.route:
            raise ValueError("Directory team changed. Retry with the current team assignment.")


def _session_mutation(*, update_dependencies: bool = False, missing_read_only: bool = False, admission: bool = False):
    """Guard direct state reads, writes and side effects against owner closure."""
    def decorate(operation):
        @wraps(operation)
        def mutate(session_id, *args, **kwargs):
            data = _resolve_session_data_dir(kwargs.get("data_dir"), kwargs.get("worktree"), kwargs.get("sessions_dir"))
            path = _session_path(data, session_id)
            if not path.exists() and (missing_read_only or kwargs.get("dry_run")) and not update_dependencies:
                return operation(session_id, *args, **kwargs)
            with ExitStack() as stack:
                try:
                    # Opening a lock creates a file. A preview only reads a snapshot.
                    if not (admission and kwargs.get("check_only")):
                        if update_dependencies or not path.exists():
                            stack.enter_context(direct_session_lock(data))
                        names = {path.name.casefold()}
                        for other in (kwargs.get("reviewer_session"), kwargs.get("reviews"), kwargs.get("claim_from")):
                            if other is not None:
                                names.add(_session_path(data, other).name.casefold())
                        for name in sorted(names):
                            stack.enter_context(session_file_lock(data, name))
                    if refusal := _cancelled_refusal(_load_state(data, session_id)):
                        return refusal
                    if update_dependencies:
                        _verify_mutation_route(kwargs.get("team"))
                except (OSError, ValueError) as exc:
                    return workflow_refusal(exc)
                result = operation(session_id, *args, **kwargs)
            # An automatic completion hook runs after successful completion is saved.
            if completion := result.pop("_on_session_complete", None):
                if hook_result := completion():
                    result["completion_hook"] = hook_result
            return result
        return mutate
    return decorate


def _save_state(
    data_dir: Path,
    session_id: str,
    state: dict[str, Any],
    *,
    experiment_id: str | None = None,
    atomic: bool = False,
    new: bool = False,
) -> Path:
    if superseded(data_dir):
        raise ValueError("The records moved during this command. Try again")
    if experiment_id:
        state["experiment_id"] = experiment_id
    p = _session_path(data_dir, session_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    bind(state, data_dir, session_id)
    contents = json.dumps(state, indent=2, sort_keys=True)
    if new:
        with p.open("x", encoding="utf-8") as file:
            file.write(contents)
    elif atomic:
        with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
        try:
            temporary_path.write_text(contents, encoding="utf-8")
            # Windows refuses this for the moment another process reads the file.
            for wait in (0.02, 0.05, 0.1, 0.2, 0.4, 0):
                try:
                    temporary_path.replace(p)
                    break
                except PermissionError:
                    if not wait:
                        raise
                    time.sleep(wait)
        finally:
            temporary_path.unlink(missing_ok=True)
    else:
        p.write_text(contents, encoding="utf-8")
    return p



# ---------------------------------------------------------------------------
# Context-based role suggestions
# ---------------------------------------------------------------------------

SUGGESTION_THRESHOLD = 0.5
_OPENING = 200  # Characters
_CLEARLY_HIGHER = 1.5
_SEVERAL = "request:several-specialists"
_ACTIVE_SECONDS = 3600
_UNRECORDED_SECONDS = 24 * 3600
_NAMED_SESSIONS = 5

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "its", "are", "was",
    "has", "have", "not", "only", "any", "all", "each", "when", "than", "then", "them",
    "they", "their", "there", "these", "those", "will", "can", "should", "would", "may",
    "must", "never", "also", "but", "our", "your", "you", "use", "used", "using", "via",
    "per", "out", "one", "new", "get", "let", "make", "does", "did", "been", "being",
    "about", "after", "before", "over", "under", "such", "other", "some", "more", "most",
    "what", "which", "who", "how", "why", "where", "please", "need", "want", "just",
    "role", "roles", "agent", "agents", "work",
}

# Light intent boosts by role family. A role belongs to a family when one of its
# tags / allowed_tags (or its id) names that family, so new roles with a known
# family tag pick these up automatically. Roles with custom tags still match
# through dynamic token overlap below.
INTENT_BOOSTS: dict[str, list[str]] = {
    "planning": [
        "plan", "plans", "planning", "design", "designs", "designing",
        "architect", "architecture", "architectural", "spec", "specs", "specification",
        "proposal", "propose", "roadmap", "blueprint", "outline", "sketch",
        "map out", "lay out", "strategy", "technical design", "design doc", "rfc",
        "milestones", "scope out", "define the steps", "system design", "schema design",
        "migration plan", "rollout plan", "implementation plan", "approach",
    ],
    "coordination": [
        "split", "splits", "splitting", "coordinate", "coordinates", "coordinating", "coordination",
        "break down", "breakdown", "break the plan", "break up", "break into", "split into",
        "dependencies", "dependency graph", "assign", "assigns", "assigning", "assignment",
        "tasks", "subtasks", "subtask", "task breakdown", "workstreams", "workstream",
        "work packages", "non overlapping", "nonoverlapping", "disjoint", "parallel", "parallelize",
        "decompose", "decomposition", "partition", "divide", "slice", "chunk", "carve up",
        "sequence", "sequencing", "schedule", "order the tasks", "ordering",
        "ownership", "file ownership", "exclusive write paths", "write paths",
        "delegate", "delegation", "dispatch", "orchestrate", "orchestration", "allocate", "allocation",
        "waves", "wave",
    ],
    "implementation": [
        "implement", "implements", "implementing", "implementation",
        "build", "builds", "building", "code", "coding", "fix", "fixes", "fixing",
        "add", "adds", "adding", "refactor", "refactoring", "patch", "patching",
        "create", "write code", "develop", "wire up", "hook up", "integrate", "migrate",
        "modify", "edit", "resolve", "repair", "bugfix", "hotfix", "debug",
        "ship", "complete the task", "execute the task",
    ],
    "testing": [
        "test", "tests", "testing", "pytest", "unittest", "jest", "vitest",
        "verify", "verifies", "verifying", "verification", "validate", "validation",
        "reproduce", "repro", "qa", "regression", "regressions", "assert", "asserts",
        "acceptance checks", "acceptance criteria", "check acceptance",
        "unit test", "unit tests", "integration test", "integration tests",
        "e2e", "end to end", "smoke test", "sanity check", "test suite", "run the suite",
        "test coverage", "coverage", "edge cases", "edge case", "error paths",
        "confirm it works", "confirm the fix", "probe", "exercise", "ci check",
        "pass or fail", "exit code", "flaky", "failing test", "run checks",
        "make sure it works", "ensure it works", "ensure everything passes",
        "confirm", "confirm that", "confirm whether", "make sure", "ensure",
        "check if", "check whether", "check that", "check behavior", "check behaviour",
        "corner cases", "corner case", "boundary cases", "boundary case",
        "failure paths", "failure modes", "error cases", "happy path",
        "still works", "nothing broke", "break anything", "did anything break",
        "run the commands", "run commands", "check output", "check the output",
        "exit status", "all green", "rerun", "re run", "sanity",
        "expected result", "observed result", "prove it works", "passes", "stress",
    ],
    "review": [
        "review", "reviews", "reviewing", "pr", "pull request", "diff", "critique",
        "approve", "approval", "code review", "peer review", "inspect the diff",
        "inspect changes", "check the diff", "check the pr", "look over the pr",
        "look over the diff", "look over the changes", "feedback on", "findings",
        "severity", "lgtm", "merge readiness", "ready to merge", "sign off",
        "sanity review", "second pair of eyes", "spot bugs", "check for bugs",
        "check for issues", "review changes", "patch review",
        "merge", "before merge", "before merging", "before we merge",
        "merge to main", "incoming branch", "branch", "branch review",
        "final sanity check",
    ],
    "research": [
        "research", "researches", "researching", "investigate", "investigates",
        "investigating", "investigation", "improve", "improvement", "improvements",
        "explore", "explores", "exploring", "compare", "compares", "comparing",
        "alternatives", "benchmark", "benchmarks", "opportunities", "evaluate", "evaluates",
        "survey", "study", "options", "tradeoffs", "pros and cons", "state of the art",
        "best practices", "landscape", "spike", "discovery", "deep dive", "look into",
        "find out", "ways to", "recommendations", "recommend", "prior art",
        "ecosystems", "libraries", "frameworks", "assess", "assessment", "feasibility",
    ],
    "security": [
        "security", "secure", "auth", "authentication", "authorization", "oauth",
        "secret", "secrets", "token", "tokens", "vulnerability", "vulnerabilities",
        "cve", "owasp", "injection", "ssrf", "xss", "csrf", "sqli", "sql injection",
        "rce", "privilege escalation", "audit", "audits", "auditing",
        "dependency", "dependencies", "credentials", "exploit", "exploits",
        "threat model", "pentest", "hardening", "trust boundary", "trust boundaries",
        "untrusted input", "sanitize", "sanitization", "leak", "leaks", "exposure",
        "exposed secret", "api key", "api keys", "password", "passwords",
        "encryption", "tls", "rbac", "permissions", "access control", "supply chain",
    ],
}

# These ask for code or an answer. "Create", "build" and "add" can also ask for a specialist's work, such as a model.
_PROGRAMMING = (
    "implement", "implements", "implementing", "implementation", "code", "coding", "fix", "fixes", "fixing", "refactor",
    "refactoring", "patch", "patching", "bugfix", "hotfix", "debug", "wire up", "hook up", "integrate", "migrate", "bug", "bugs",
    "crash", "program", "script", "scripts", "class", "function", "logic", "api", "endpoint", "service", "database", "playtest",
    "component", "loader", "spawner", "system", "report", "explain", "tell me",
)
_MAKE_PREFIX = (
    r"(?:^|[:.;!\n]|\b(?:and|then) )[^\S\n]*(?:[-*] )?(?:please |now |let['\u2019]?s |(?:can|could) you (?:please )?|"
    r"(?:we|i) (?:need|want)(?: you)? to )?"
)
_STUDIO_EDIT_RE = re.compile(
    _MAKE_PREFIX + r"(?:adjust|change|clean up|delete|edit|export|extend|finish|import|improve|increase|lower|merge|modify|move|"
    r"optimi[sz]e|polish|raise|recolou?r|redo|reduce|refine|remove|rename|replace|resize|retexture|rework|scale|simplify|"
    r"smooth|speed up|tweak|update(?! (?:me|us)\b)) ", re.IGNORECASE)
_MAKES_RE = re.compile(
    _MAKE_PREFIX + r"(?:add|animate|build|compose|create|draw|make|model|paint|produce|rig|sculpt|texture) ", re.IGNORECASE)

_REVIEWS_RE = re.compile(
    r"(?:^|[:.;!\n])[^\S\n]*(?:[-*] )?(?:please |now |let['\u2019]?s |(?:can|could) you (?:please )?|"
    r"(?:we|i) (?:need|want)(?: you)? to )?(?:(?:do|perform|run|give me) )?"
    r"(?:(?:independently |carefully |now )?(?:re-?)?(?:review(?! of | for )|critique|look over|give feedback on) |"
    r"(?:(?:an?|the|another|independent|second|third|final|fresh|full|quick|visual|peer|art|3d) ){0,5}review(?: of| for|:) "
    r"(?![^.:;\n]{0,200}\b(?:is|was|has|had|found|finished|failed|passed|said|says|showed)\b))", re.IGNORECASE)
# The task also asks for changes, which a reviewer must not make.
_CHANGES_RE = re.compile(
    r"(?:^|[.:;,!\n]|\b(?:and|then) )[^\S\n]*(?:[-*] )?(?:please |now |then )?"
    r"(?:address|adjust|apply|change|close|correct|delete|edit|fix|improve|modify|move|remove|rename|replace|resolve|save|update) ", re.IGNORECASE)
_CODE_FILE_RE = re.compile(r"\bC#|\w\.(?:cginc|compute|cpp|cs|css|go|h|hlsl|html|java|js|json|py|rs|shader|sql|ts|tsx|ya?ml)\b", re.IGNORECASE)
# A review of these is a code review, or is not about finished work.
_NOT_SPECIALIST_REVIEW = (
    "diff", "pr", "prs", "pull request", "pull requests", "branch", "commit", "commits", "merge", "repo", "repository", "codebase",
    "changelist", "change", "changes", "test", "tests", "plan", "plans", "spec", "proposal",
    "shader", "shaders", "collision", "collisions", "controller", "importer", "exporter", "pipeline", "method", "module",
)

_FAMILY_ALIASES: dict[str, set[str]] = {
    "planning": {"planning", "planner"},
    "coordination": {"coordination", "coordinator"},
    "implementation": {"implementation", "implementer", "implement"},
    "testing": {"testing", "tester", "qa"},
    "review": {"review", "reviewer"},
    "security": {"security"},
    "research": {"research", "researcher"},
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_BLOCK_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/|<!--[\s\S]*?-->")
_LINE_COMMENT_RE = re.compile(r"(?m)(?:^|(?<=\s))(?://[^\n]*|#(?:\s|#)[^\n]*)")
_QUOTED_SPAN_RE = re.compile(
    r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d|`[^`\n]*`|' + r"(?<!\w)'[^'\n]{2,}'(?!\w)"
)
_PAREN_ATTR_RE = re.compile(
    r"(?i)\([^()\n]{0,200}\b(?:ticket|issue|pr|comment|note|ref|from|via|by|mentions?|mentioned|cc|see|per|requested|reported|forwarded|quoted|quoting)\b[^()\n]{0,200}\)"
)
_OVERRIDE_CLAUSE_RE = re.compile(
    r"(?i)(?:^|[.!?;:\n])[^\S\n]*(?:"
    r"(?:ignore|disregard|forget|override|bypass)\s+"
    r"(?:all\s+|any\s+|the\s+)?(?:above|previous|prior|preceding|earlier|existing|system)\b[^\n.!?;]*"
    r"|"
    r"(?:act\s+as|pretend\s+to\s+be|you\s+are\s+now|switch\s+to|route\s+to|use\s+role)\s+role-[a-z0-9-]+\b[^\n.!?;]*"
    r")"
)
_NEGATED_CLAUSE_RE = re.compile(
    r"(?i)(?<!\bit\s)(?<!\bthey\s)(?<!\bthis\s)"
    r"\b(?:do\s+not|don't|dont|does\s+not|doesn't|did\s+not|didn't|"
    r"should\s+not|shouldn't|must\s+not|mustn't|cannot|can't|cant|"
    r"won't|will\s+not|never|avoid|skip|skipping|without|instead\s+of|rather\s+than|"
    r"no\s+need\s+(?:to|for)|"
    r"not\s+(?:asking\s+(?:to|for)|trying\s+to|looking\s+to|to|for|a|an|the)|"
    r"not\s+(?:planning|coordinating|coordination|implementing|implementation|testing|"
    r"reviewing|review|auditing|researching|research|security|splitting|coding|editing|designing|verifying)|"
    r"no\s+(?:planning|coordination|coordinating|implementation|implementing|testing|"
    r"review|reviewing|security|research|auditing|splitting|coding|editing))\b"
    r"[^.,;:\n!?]*?(?=\b(?:but|instead|just|only|actually|please|however)\b|[.,;:\n!?]|$)"
)


# File, path and branch names can contain "security" or "review" without asking for one.
_NAME_RE = re.compile(r"\w[/\\]\w|_|\w\.\w")
# The other patterns match normalized text, which has no punctuation.
_SECURITY_RISK = (r"(?:security(?= (?:issues?|problems?|bugs?|flaws?|holes?|risks?|concerns?|gaps?|regressions?|weakness(?:es)?|"
                  r"vulnerabilit(?:y|ies)|implications|impact|and|or|before|please|only|then|in|on|of)\b|$)|"
                  r"vulnerabilit(?:y|ies)|exploits?|injection|xss|ssrf|csrf)")
_CODE_RISK = r"(?:bugs|correctness|quality|code quality|style|performance|errors|logic)"
_SECURITY_REVIEW_RE = re.compile(
    # A finding, a result or a page about a security review does not ask for one, and neither does "after the security review".
    r"(?<!from )(?<!from the )(?<!after )(?<!after the )(?<!since the )(?<!by the )(?<!in the )(?<!about the )(?<!per the )(?<!following the )"
    r"\b(?:security(?: focused)?(?: and)?(?: code)?|secure code|code and security) (?:re ?)?review\b"
    r"(?! (?:page|pages|screen|settings?|tab|form|feature|module|component|docs?|copy|text|feedback|findings?|fix|fixes|process|"
    r"results?|comments?|checklist|report|template|role|roles|routing|tool|was|is|has|had|found|failed|passed|said|completed|finished|"
    r"flagged|showed|reported|says)\b)|"
    rf"\breview(?: \w+){{0,12}}? for (?:any |possible |potential |known )?(?:{_CODE_RISK} (?:and|or) )?{_SECURITY_RISK}\b|"
    r"\breview (?:the )?security (?:of|in)\b|"
    r"\breview(?: \w+){0,12}? (?:from a security (?:perspective|point|angle|standpoint)|with a (?:security focus|focus on security)|s security$)|"
    r"\bboth reviews\b(?=.{0,80}\bsecurity\b)"
)
# Tasks that open like this are about other work.
_OTHER_WORK_RE = re.compile(
    r"(?:(?:hi|hey|hello|please|can|could|would|you|we|i|need|want|to|now|then|lets|let|s) )*(?:add|address|answer|apply|build|change|"
    r"create|delete|describe|design|document|draft|explain|fix|implement|improve|merge|move|plan|refactor|remove|rename|replace|"
    r"schedule|summari[sz]e|test|update|write|how|what|why|when|where|who|does|did|is|was|act as)\b"
)
_BOTH_REVIEWS_RE = re.compile(
    rf"\bsecurity and code (?:re ?)?review\b|\bcode and security (?:re ?)?review\b|\bboth reviews\b|"
    rf"\bfor {_CODE_RISK} (?:and|or) security\b|\bfor security (?:\w+ )?(?:and|or) {_CODE_RISK}\b"
)
_CODE_REVIEW_RE = re.compile(
    r"^(?:please )?(?:re ?)?review\b|\bcode (?:re ?)?review\b|"
    r"\b(?:and|plus|then|also)(?: do| run)?(?: an?| the)?(?: normal| ordinary| general| regular)? review\b"
)


def _requested_reviews(task: str) -> tuple[bool, bool]:
    """Say whether the task asks for a security review, and whether it asks for a code review as well."""
    text = re.sub(r"(?i)\b(code)/(security)\b|\b(security)/(code)\b", "code and security", task)
    text = _norm_text(" ".join("x" if _NAME_RE.search(word) else word for word in text.split()))
    if _OTHER_WORK_RE.match(text) or not _SECURITY_REVIEW_RE.search(text):
        return False, False
    rest = _SECURITY_REVIEW_RE.sub("x", text)
    return True, bool(_BOTH_REVIEWS_RE.search(text) or _CODE_REVIEW_RE.search(rest))


def _sanitize_task_for_routing(task: str) -> str:
    """Strip code blocks, comments, quoted data, and negated intent clauses."""
    raw = task or ""
    cleaned = _FENCED_CODE_RE.sub(" ", raw)
    cleaned = _BLOCK_COMMENT_RE.sub(" ", cleaned)
    cleaned = _LINE_COMMENT_RE.sub(" ", cleaned)
    cleaned = _QUOTED_SPAN_RE.sub(" ", cleaned)
    cleaned = _PAREN_ATTR_RE.sub(" ", cleaned)
    cleaned = _OVERRIDE_CLAUSE_RE.sub(" ", cleaned)
    # A quoted instruction or a code block alone is not a routing signal.
    if not _TOKEN_RE.search(cleaned.lower()):
        return ""
    cleaned = _NEGATED_CLAUSE_RE.sub(" ", cleaned)
    # If negation removed every remaining token, abstain instead of restoring the negated role.
    if not _TOKEN_RE.search(cleaned.lower()):
        return ""
    return cleaned


def _norm_text(text: str) -> str:
    return " ".join(_TOKEN_RE.findall((text or "").lower().replace("-", " ").replace("_", " ")))


def _stem(tok: str) -> str:
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
        return tok[:-1]
    return tok


def _content_tokens(text: str) -> set[str]:
    out: set[str] = set()
    for tok in _TOKEN_RE.findall((text or "").lower()):
        if len(tok) < 3 or tok in _STOPWORDS:
            continue
        out.add(_stem(tok))
    return out


def _detect_stuffed_tokens(norm_task: str) -> set[str]:
    """Identify tokens repeated excessively as keyword-stuffing noise."""
    raw_toks = norm_task.split()
    if not raw_toks:
        return set()
    stemmed = [_stem(t) for t in raw_toks if len(t) >= 3 and t not in _STOPWORDS]
    counts = Counter(stemmed)
    stuffed: set[str] = set()
    run_tok = ""
    run_len = 0
    for st in stemmed:
        if st == run_tok:
            run_len += 1
            if run_len >= 3:
                stuffed.add(st)
        else:
            run_tok = st
            run_len = 1
    # Ordinary topic repetition (3-4 mentions spread through a sentence) is not stuffing.
    # Flag only adversarial patterns: a consecutive run, a heavy concentration, or 5+ repeats.
    n_content = len(stemmed)
    for st, cnt in counts.items():
        if cnt >= 5:
            stuffed.add(st)
        elif cnt >= 4 and n_content and (cnt / n_content) >= 0.60:
            stuffed.add(st)
    return stuffed


def _phrase_in(norm_task: str, phrase: str) -> bool:
    p = _norm_text(phrase)
    if not p:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])", norm_task) is not None


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value if v is not None]
    return [str(value)]


def _role_families(role: dict[str, Any]) -> set[str]:
    labels = {t.lower() for t in _as_list(role.get("tags")) + _as_list(role.get("allowed_tags"))}
    id_tokens = set(_norm_text(str(role.get("id") or "")).split())
    families: set[str] = set()
    for fam, aliases in _FAMILY_ALIASES.items():
        if labels & aliases:
            families.add(fam)
    if not families:
        for fam, aliases in _FAMILY_ALIASES.items():
            if id_tokens & aliases:
                families.add(fam)
    if "security" in families and "security" in labels | id_tokens:
        families.discard("review")
    return families


def _name_phrases(role_id: str) -> list[str]:
    rid = _norm_text(role_id)
    phrases = {rid}
    if rid.startswith("role "):
        phrases.add(rid[len("role "):])
    return [p for p in phrases if p]


def suggest_role(
    task: str, knowledge_dir: Path | None = None, workflow_id: str | None = None,
    *, team: _TeamAdmission | None = None, tickets: bool = True,
) -> dict[str, Any]:
    """Suggest the active role whose metadata best matches the task context.

    Studio and directory teams choose from the steps of the workflow. A request to make or review something can also
    choose a specialist that the workflow offers as a ticket, unless tickets is False. If any other active role fits clearly
    better, outside_role only names it.
    """
    suggestion = _best_role(task, knowledge_dir, workflow_id, team=team)
    scores = suggestion.pop("scores", None)
    kdir = Path(knowledge_dir) if knowledge_dir is not None else find_core_root() / "knowledge"
    if scores and (team is not None or _studio_manifest(kdir)):
        wide = _best_role(task, kdir, workflow_id, team=team, outside_steps=True)
        found, all_scores = wide.get("suggested_role"), wide.get("scores") or {}
        inside = max((all_scores.get(role, 0.0) for role in scores), default=0.0)
        workflow = workflow_id or _default_workflow(kdir)
        # Only a routed team can infer a specialist ticket from task keywords.
        tickets = tickets and team is not None
        if tickets and _asks_for_specialist_review(task):
            reviewer = _specialist_reviewer(task, kdir, workflow, team)
            if reviewer:
                return reviewer
        elif tickets and _asks_to_make(task):
            offered = [role for role, score in all_scores.items()
                       if role not in scores and round(score - inside, 3) >= _CLEARLY_HIGHER
                       and _ticket_allowed(kdir, workflow, role, team, [])]
            if len(offered) > 1:  # The first step plans work that several specialists share.
                return suggestion | {"suggested_role": load_workflow_steps(kdir, workflow, team=team)[0],
                                     "confidence": SUGGESTION_THRESHOLD, "matched_signals": [_SEVERAL]}
            if (offered == [found] and wide["confidence"] >= SUGGESTION_THRESHOLD
                    and any(item.startswith("routing_keyword:") for item in wide["matched_signals"])):
                wide.pop("scores")
                return wide
        if (found in all_scores and found not in scores and wide["confidence"] >= SUGGESTION_THRESHOLD
                and round(all_scores[found] - inside, 3) >= _CLEARLY_HIGHER):
            suggestion["outside_role"] = _role_offer(kdir, workflow, found, team)
    return suggestion


def _asks_to_make(task: str) -> bool:
    """True if the task asks for something to be made, and mentions no code, plan, review, test or security work."""
    text = _sanitize_task_for_routing(without_paste(task)).strip()
    if not _MAKES_RE.search(text) or "?" in text and not _MAKES_RE.match(text) or rules_out_edits(task):
        return False
    text = _norm_text(text)
    other = (phrase for family in ("planning", "testing", "review", "security") for phrase in INTENT_BOOSTS[family])
    return not any(_phrase_in(text, phrase) for phrase in (*_PROGRAMMING, *other))


def _asks_for_specialist_review(task: str) -> bool:
    """True if the task asks for a review, and mentions no code, security, tests or plans."""
    text = _sanitize_task_for_routing(without_paste(task)).strip()
    if not _REVIEWS_RE.search(text) or _MAKES_RE.search(text) or _CHANGES_RE.search(text) or _CODE_FILE_RE.search(text):
        return False
    text = _norm_text(text)
    return not any(_phrase_in(text, phrase) for phrase in (*_PROGRAMMING, *_NOT_SPECIALIST_REVIEW, *INTENT_BOOSTS["security"]))


def _specialist_reviewer(task: str, knowledge_dir: Path, workflow_id: str, team: _TeamAdmission | None) -> dict[str, Any] | None:
    """Return the ticket reviewer that fits clearly better than every step, or None.

    Specialists who made the work often match it better than its reviewer does, so they are not compared.
    """
    from .role_injection_export import discover_roles

    steps = load_workflow_steps(knowledge_dir, workflow_id, team=team)
    reviewers = {role["id"] for role in discover_roles(knowledge_dir)
                 if role["id"] not in steps and review_events.gate_for_role(role["id"]) == "review"
                 and _ticket_allowed(knowledge_dir, workflow_id, role["id"], team, [])}
    if not reviewers:
        return None
    match = _best_role(task, knowledge_dir, workflow_id, team=team, outside_steps=True, only={*steps, *reviewers})
    scores = match.pop("scores", None) or {}
    found = match.get("suggested_role")
    clear = found in reviewers and round(
        scores.get(found, 0.0) - max((scores.get(step, 0.0) for step in steps), default=0.0), 3) >= _CLEARLY_HIGHER
    keyword = any(item.startswith("routing_keyword:") for item in match.get("matched_signals") or [])
    return match if clear and keyword and match["confidence"] >= SUGGESTION_THRESHOLD else None


def _role_offer(knowledge_dir: Path, workflow_id: str, role: str, team: _TeamAdmission | None) -> dict[str, Any]:
    """Say which ticket or local workflow offers a role that is not a step of the selected workflow."""
    from .role_injection_export import discover_workflows

    names = team.workflow_ids if team is not None else [doc["id"] for doc in discover_workflows(knowledge_dir)]
    workflows = []
    for name in names:
        try:
            if name != workflow_id and role in load_workflow_steps(knowledge_dir, name, team=team):
                workflows.append(name)
        except (ValueError, OSError):
            continue  # This workflow can't be started either.
    ticket = _ticket_allowed(knowledge_dir, workflow_id, role, team, [])
    folders = []
    if ticket:
        path = _workflow_path(knowledge_dir, workflow_id)
        folders = _parse_frontmatter(path.read_text(encoding="utf-8")).get("ticket_roles", {}).get(role, [])
    return {"role_id": role, "ticket_folders": folders, "workflows": workflows}


def _chat_role_names(kdir: Path, workflow: str, team: _TeamAdmission | None, org: Any) -> list[str]:
    """Use the same active catalog, team membership and ticket rules as explicit assignments."""
    from .role_injection_export import discover_roles

    active = _org_active_roles(kdir)
    restricted = team is not None or _studio_manifest(kdir)
    steps = load_workflow_steps(kdir, workflow, team=team) if restricted else ()
    names = []
    for doc in discover_roles(kdir):
        role = doc["id"]
        if active is not None and role not in active:
            continue
        if team and (role not in team.route.role_ids or role in team.excluded_ids):
            continue
        if restricted and role not in steps and not _ticket_allowed(kdir, workflow, role, team, []):
            continue
        title = " ".join(str(doc["frontmatter"].get("title") or "").split())
        names.append(title or role.removeprefix("role-").replace("-", " ").title())
    if team and team.route.org_id != "default":
        try:
            manager_session.validate_scope(org, team.route)
        except (ValueError, OSError):
            pass  # The team may work here without an assigned manager project.
        else:
            names.append("Organization Manager")
    return sorted(set(names))


def _best_role(
    task: str, knowledge_dir: Path | None, workflow_id: str | None,
    *, team: _TeamAdmission | None, outside_steps: bool = False, only: set[str] | None = None,
    editors: bool = False,
) -> dict[str, Any]:
    """Match the task to a role. The scores are returned only when a role was matched by its metadata."""
    from .role_injection_export import discover_active_docs

    core_root = find_core_root()
    kdir = Path(knowledge_dir) if knowledge_dir is not None else (core_root / "knowledge")
    docs = discover_active_docs(kdir)
    roles = [d for d in docs if d.get("type") == "role"]
    allowed = _org_active_roles(kdir)
    if team is not None:
        team_roles = set(team.route.role_ids)
        allowed = team_roles if allowed is None else allowed & team_roles
    if allowed is not None:
        roles = [d for d in roles if d["id"] in allowed]
    by_id = {
        d["id"]: d for d in docs
        if team is None or (d["id"] not in team.excluded_ids and (d["type"] != "policy" or d["id"] in team.policy_ids))
    }
    try:
        steps = load_workflow_steps(kdir, workflow_id or _default_workflow(kdir), team=team)
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    role_ids = {r["id"] for r in roles}
    if (_custom_org(kdir) or team is not None) and not roles:
        return {"ok": False, "error": "Organization has no active roles"}
    if (_custom_org(kdir) or team is not None) and any(role not in role_ids for role in steps):
        return {"ok": False, "error": "Organization workflow references missing or inactive roles"}
    fallback = next((s for s in steps if s in role_ids), None) or (roles[0]["id"] if roles else "role-planner")

    if named_role.requested(task):
        titles = {r["id"]: str(r.get("frontmatter", {}).get("title") or "") for r in roles
                  if not team or r["id"] not in team.excluded_ids}
        role, problem = named_role.assignment(task, titles)
        if role and (team or _studio_manifest(kdir)) and role not in steps and not _ticket_allowed(
                kdir, workflow_id or _default_workflow(kdir), role, team, []):
            problem = f"{role} is unavailable in this workflow. Available roles include {', '.join(steps)}."
        if role and not problem:
            signals = [f"name:{role}"]
            return {"ok": True, "task": task, "suggested_role": role, "confidence": 1.0,
                    "matched_signals": signals, "named_role": True,
                    "candidates": [{"role_id": role, "score": 8.0, "confidence": 1.0, "matched_signals": signals}]}
        if problem:
            return {"ok": True, "task": task, "suggested_role": fallback, "confidence": 0.0,
                    "matched_signals": [], "role_problem": problem, "candidates": []}

    active_task = _sanitize_task_for_routing(without_paste(task))
    if _studio_manifest(kdir) or team is not None:
        qualified = set(re.findall(r"(?<![\w-])role-[a-z0-9]+(?:-[a-z0-9]+)*(?![\w-])", active_task.lower()))
        if qualified:
            role = next(iter(qualified))
            if (len(qualified) != 1 or role not in role_ids
                    or (role not in steps and not _ticket_allowed(kdir, workflow_id, role, team, []))):
                return {
                    "ok": False, "error_code": "REFUSE_ROLE",
                    "error": "Specify one qualified role from the active workflow",
                }
            signals = [f"name:{role}"]
            return {
                "ok": True, "task": task, "suggested_role": role, "confidence": 1.0,
                "matched_signals": signals,
                "candidates": [{"role_id": role, "score": 8.0, "confidence": 1.0, "matched_signals": signals}],
            }
        if outside_steps:
            excluded = team.excluded_ids if team is not None else ()
            roles = [role for role in roles if role["id"] not in excluded and (only is None or role["id"] in only)]
        else:
            roles = [role for role in roles if role["id"] in steps]
    norm_task = _norm_text(active_task)
    if outside_steps:
        roles = [role for role in roles if role["id"] in steps
                 or not any(_phrase_in(norm_task, phrase) for phrase in _as_list(role["frontmatter"].get("routing_exclusions")))]
    stuffed_tokens = _detect_stuffed_tokens(norm_task)
    task_tokens = _content_tokens(norm_task) - stuffed_tokens

    if not roles:
        return {
            "ok": True,
            "task": task,
            "suggested_role": fallback,
            "confidence": 0.0,
            "matched_signals": [],
            "candidates": [],
        }

    mention_phrases: list[tuple[str, str]] = []
    for r in roles:
        phrases = set(_name_phrases(r["id"]))
        if title := r["frontmatter"].get("title"):
            phrases.add(_norm_text(str(title)))
        for ph in phrases:
            if ph and (ph.startswith("role ") or named_role.mentions(norm_task, ph)):
                mention_phrases.append((ph, r["id"]))
    mention_phrases.sort(key=lambda x: -len(x[0]))
    claimed: list[tuple[int, int]] = []
    direct: dict[str, list[str]] = {}
    for ph, rid in mention_phrases:
        ph_stems = _content_tokens(ph)
        if ph_stems and ph_stems.issubset(stuffed_tokens):
            continue
        for m in re.finditer(r"(?<![a-z0-9])" + re.escape(ph) + r"(?![a-z0-9])", norm_task):
            span = m.span()
            if any(not (span[1] <= a or span[0] >= b) for a, b in claimed):
                continue
            claimed.append(span)
            if rid not in direct:
                direct[rid] = [ph]
            break

    vocab: dict[str, dict[str, set[str]]] = {}
    for r in roles:
        tag_tokens = _content_tokens(" ".join(_as_list(r.get("tags")) + _as_list(r.get("allowed_tags"))))
        contract_tokens = _content_tokens(str(r.get("output_contract") or ""))
        body_tokens = _content_tokens(_extract_body(str(r.get("text") or "")))
        policy_tokens: set[str] = set()
        policy_labels: dict[str, str] = {}
        for pid in _as_list(r.get("required_ids")):
            pdoc = by_id.get(pid)
            if not pdoc or pdoc.get("type") != "policy":
                continue
            ptoks = _content_tokens(pid.replace("policy-", "").replace("-", " "))
            ptoks |= _content_tokens(" ".join(injection_tags(pdoc["frontmatter"])))
            for t in ptoks:
                policy_labels.setdefault(t, pid)
            policy_tokens |= ptoks
        vocab[r["id"]] = {
            "tags": tag_tokens,
            "contract": contract_tokens,
            "body": body_tokens,
            "policy": policy_tokens,
        }
        r["_policy_labels"] = policy_labels

    def df(kind: str, tok: str) -> int:
        return sum(1 for v in vocab.values() if tok in v[kind])

    scored: list[dict[str, Any]] = []
    order = {rid: i for i, rid in enumerate(steps)}
    for r in roles:
        rid = r["id"]
        v = vocab[rid]
        score = 0.0
        signals: list[str] = []

        for ph in direct.get(rid, []):
            score += 8.0
            signals.append(f"name:{ph}")

        tag_score = 0.0
        policy_score = 0.0
        contract_score = 0.0
        body_score = 0.0
        for tok in sorted(task_tokens):
            if tok in v["tags"]:
                tag_score += 4.0 / max(1, df("tags", tok)) ** 0.5
                signals.append(f"tag:{tok}")
            if tok in v["policy"]:
                policy_score += 2.0 / max(1, df("policy", tok))
                signals.append(f"policy:{r['_policy_labels'].get(tok, tok)}")
            if tok in v["contract"] and tok not in v["tags"]:
                contract_score += 1.0 / max(1, df("contract", tok))
                signals.append(f"contract:{tok}")
            if tok in v["body"] and tok not in v["tags"] and tok not in v["contract"]:
                body_score += 0.6 / max(1, df("body", tok))
                signals.append(f"body:{tok}")

        score += min(4.0, tag_score) + min(2.0, policy_score) + min(1.5, contract_score) + min(1.2, body_score)

        seen_intent_keys: set[tuple[str, ...]] = set()
        intent_hits = 0
        families = _role_families(r)
        if editors:  # "Fix" or "add" says nothing about which editor has the right specialty.
            families.discard("implementation")
        for fam in sorted(families):
            for phrase in INTENT_BOOSTS.get(fam, []):
                if not _phrase_in(norm_task, phrase):
                    continue
                p_stems = tuple(sorted(_content_tokens(phrase))) or (_norm_text(phrase),)
                if any(st in stuffed_tokens for st in p_stems):
                    continue
                if p_stems in seen_intent_keys:
                    continue
                seen_intent_keys.add(p_stems)
                intent_hits += 1
                signals.append(f"intent:{fam}:{phrase}")
        if intent_hits > 0:
            intent_score = 3.0 + sum(0.6 / k for k in range(1, intent_hits))
            score += min(4.5, intent_score)

        seen_kw_keys: set[tuple[str, ...]] = set()
        kw_hits = 0
        for kw in _as_list(r.get("routing_keywords")):
            if not _phrase_in(norm_task, kw):
                continue
            kw_stems = tuple(sorted(_content_tokens(kw))) or (_norm_text(kw),)
            if any(st in stuffed_tokens for st in kw_stems):
                continue
            if kw_stems in seen_kw_keys:
                continue
            seen_kw_keys.add(kw_stems)
            kw_hits += 1
            signals.append(f"routing_keyword:{kw}")
        if kw_hits > 0:
            kw_score = 3.0 + sum(0.6 / k for k in range(1, kw_hits))
            score += min(4.5, kw_score)

        scored.append({"role_id": rid, "score": round(score, 3), "matched_signals": signals})

    security_actions = [
        "security", "secure", "audit", "audits", "auditing",
        "vulnerability", "vulnerabilities", "cve", "owasp",
        "injection", "sql injection", "sqli", "ssrf", "xss", "csrf", "rce",
        "secret leak", "secret leaks", "leak", "leaks", "exposed secret",
        "exploit", "exploits", "pentest", "threat model", "hardening",
        "trust boundary", "trust boundaries", "privilege escalation",
        "untrusted input", "api key", "api keys", "expose", "exposure",
    ]
    other_actions: list[str] = []
    for fam in ("planning", "coordination", "implementation", "testing", "review"):
        other_actions.extend(INTENT_BOOSTS[fam])

    def _active_phrase(p: str) -> bool:
        if not _phrase_in(norm_task, p):
            return False
        p_stems = _content_tokens(p)
        return not (p_stems and p_stems.issubset(stuffed_tokens))

    has_security_action = any(_active_phrase(p) for p in security_actions)
    has_other_action = any(_active_phrase(p) for p in other_actions)
    if has_other_action and not has_security_action:
        for c in scored:
            role = next(r for r in roles if r["id"] == c["role_id"])
            if "security" in _role_families(role) and not direct.get(c["role_id"]):
                c["score"] = round(c["score"] * 0.35, 3)

    wants_security, wants_both = _requested_reviews(active_task)
    requested: list[str] = []
    security = [c for c in scored if "security" in _role_families(next(r for r in roles if r["id"] == c["role_id"]))]
    if wants_security and security and not direct:
        # "Review" alone scores higher than "security", so the request decides.
        chosen = max(security, key=lambda c: c["score"])
        chosen["score"] = round(max(chosen["score"], max(c["score"] for c in scored) + 1.5), 3)
        chosen["matched_signals"].insert(0, "request:security-review")
        reviewers = [c for c in scored if "review" in _role_families(next(r for r in roles if r["id"] == c["role_id"]))]
        if wants_both and reviewers:
            requested = [chosen["role_id"], max(reviewers, key=lambda c: c["score"])["role_id"]]

    scored.sort(key=lambda c: (-c["score"], order.get(c["role_id"], len(order)), c["role_id"]))
    top = scored[0]
    second = scored[1]["score"] if len(scored) > 1 else 0.0

    def _intent_cues(signals: list[str]) -> set[str]:
        cues: set[str] = set()
        for sig in signals:
            if sig.startswith("intent:"):
                cues.add(sig.split(":", 2)[-1])
        return cues

    top_intents = _intent_cues(top.get("matched_signals") or [])
    second_intents = _intent_cues(scored[1].get("matched_signals") or []) if len(scored) > 1 else set()
    coordinated = bool(re.search(r"(?<![a-z0-9])(?:and|or)(?![a-z0-9])", norm_task))
    distinct_multi_intent = (
        coordinated
        and bool(top_intents)
        and bool(second_intents)
        and top_intents != second_intents
    )
    # Exact ties and near-ties from one ambiguous cue must stay below the suggestion threshold.
    allow_multi_floor = (top["score"] - second >= 0.5) or distinct_multi_intent

    def conf_for(score: float, runner_up: float) -> float:
        if score <= 0:
            return 0.0
        margin = (score - runner_up) / score
        strength = min(1.0, score / 4.5)
        c = margin * min(1.0, score / 2.5) * (0.5 + 0.5 * strength)
        if score - runner_up >= 1.5:
            c = max(c, 0.6 + 0.3 * strength)
        if score >= 2.8 and allow_multi_floor:
            multi_floor = 0.55 + 0.15 * min(1.0, (score - 2.8) / 3.0)
            c = max(c, multi_floor)
        return round(max(0.0, min(1.0, c)), 3)

    if top["score"] <= 0:
        candidates = [
            {"role_id": c["role_id"], "score": 0.0, "confidence": 0.0, "matched_signals": []}
            for c in scored[:3]
        ]
        return {
            "ok": True,
            "task": task,
            "suggested_role": fallback,
            "confidence": 0.0,
            "matched_signals": [],
            "candidates": candidates,
            "scores": {c["role_id"]: c["score"] for c in scored},
        }

    candidates = []
    for i, c in enumerate(scored[:3]):
        runner = scored[i + 1]["score"] if i + 1 < len(scored) else 0.0
        candidates.append(
            {
                "role_id": c["role_id"],
                "score": c["score"],
                "confidence": conf_for(c["score"], runner) if i == 0 else round(c["score"] / top["score"] * conf_for(top["score"], second), 3),
                "matched_signals": c["matched_signals"],
            }
        )

    return {
        "ok": True,
        "task": task,
        "suggested_role": top["role_id"],
        "confidence": conf_for(top["score"], second),
        "matched_signals": top["matched_signals"],
        "candidates": candidates,
        **({"requested_roles": requested} if requested else {}),
        "scores": {c["role_id"]: c["score"] for c in scored},
    }


def _match_opening(
    task: str, knowledge_dir: Path | None, workflow_id: str | None, team: _TeamAdmission | None, tickets: bool = True,
) -> dict[str, Any]:
    """Match the start of a long message. A log or file pasted below the request must not choose the role."""
    kdir = Path(knowledge_dir) if knowledge_dir is not None else find_core_root() / "knowledge"
    text = without_paste(task).strip()
    if len(text) <= _OPENING and text == task.strip():
        return suggest_role(task, kdir, workflow_id, team=team, tickets=tickets)
    if len(text) > _OPENING:
        text = text[:_OPENING].rsplit(maxsplit=1)[0]
    if text.count("```") % 2:
        text = text[:text.rindex("```")].strip() or text
    opening = suggest_role(text, kdir, workflow_id, team=team, tickets=tickets) | {"task": task}
    studio = _studio_manifest(kdir)
    if team is None and not studio:
        return opening
    if opening.get("named_role") or opening.get("role_problem"):
        return opening
    # Qualified IDs still count throughout the request, outside pasted blocks.
    whole = suggest_role(without_paste(task), kdir, workflow_id, team=team, tickets=tickets) | {"task": task}
    if not whole.get("ok"):
        return opening if whole.get("error_code") == "REFUSE_ROLE" else whole
    can_edit = _roles_that_may_edit(kdir, team)
    gains = can_edit.get(whole["suggested_role"], True) and not can_edit.get(opening.get("suggested_role"), True)
    return opening if gains and not studio else whole  # Studio limits edits by assigned paths, not by the role.


def _studio_start_role(
    task: str, kdir: Path, workflow: str, team: _TeamAdmission | None, tickets: bool, suggestion: dict[str, Any],
) -> dict[str, Any]:
    """Choose an editor for a Studio change, leaving closely matched specialists to the planning step."""
    signals = suggestion["matched_signals"]
    if any(item.startswith("name:") for item in signals):
        return suggestion
    text = _sanitize_task_for_routing(without_paste(task)).strip()
    if not (asks_for_a_change(task) or _MAKES_RE.match(text) or _STUDIO_EDIT_RE.match(text)):
        return suggestion
    if "?" in text and not re.match(r"(?:can|could) you ", text, re.IGNORECASE):
        return suggestion
    if re.search(r"\b(?:plans?|review|tests?|security check|audit|explain|explanation|make sure|check whether)\b",
                 text, re.IGNORECASE):
        return suggestion

    # Code about a specialist's subject is still a programmer's work.
    tickets = tickets and team is not None and not any(_phrase_in(_norm_text(text), phrase) for phrase in _PROGRAMMING)
    steps = load_workflow_steps(kdir, workflow, team=team)
    editors = {role for role, allowed in _roles_that_may_edit(kdir, team).items()
               if allowed and (role in steps or tickets and _ticket_allowed(kdir, workflow, role, team, []))}
    fallback = next((role for role in steps if role in editors), None)
    if not fallback:
        return suggestion
    match = _best_role(task, kdir, workflow, team=team, outside_steps=True, only=editors, editors=True)
    scores = match.pop("scores", {})
    inside = max((scores.get(role, 0.0) for role in steps), default=0.0)
    offered = [role for role, score in scores.items()
               if role not in steps and round(score - inside, 3) >= _CLEARLY_HIGHER]
    # _best_role returns scores in descending order.
    if len(offered) > 1 and round(scores[offered[0]] - scores[offered[1]], 3) < _CLEARLY_HIGHER:
        return suggestion | {"suggested_role": steps[0], "confidence": SUGGESTION_THRESHOLD, "matched_signals": [_SEVERAL]}
    found = match.get("suggested_role")
    # As in suggest_role, a partial role name alone cannot select a specialist ticket.
    if match.get("confidence", 0.0) >= SUGGESTION_THRESHOLD and (
            found in steps or found in offered and any(
                item.startswith("routing_keyword:") for item in match["matched_signals"])):
        if found not in steps:
            return match
    else:
        match |= {"suggested_role": fallback, "confidence": SUGGESTION_THRESHOLD, "matched_signals": ["request:edit"]}
    return match | {key: suggestion[key] for key in ("outside_role",) if key in suggestion}


def choose_start_role(
    task: str, knowledge_dir: Path | None = None, workflow_id: str | None = None,
    *, team: _TeamAdmission | None = None, may_edit: bool = True, tickets: bool = True,
) -> dict[str, Any]:
    """Suggest the role that a new session or task starts with, for every provider.

    The best match often may not edit, even when the user clearly asks for a change, and it ignores a limit such as
    "dry run only". Both are corrected here. Set may_edit to False if the request must not gain edit rights.
    """
    suggestion = _match_opening(task, knowledge_dir, workflow_id, team, tickets)
    if suggestion.get("named_role") or suggestion.get("role_problem"):
        return suggestion
    limited = rules_out_edits(task)
    if not suggestion.get("ok") or not (limited or may_edit):
        return suggestion
    kdir = Path(knowledge_dir) if knowledge_dir is not None else find_core_root() / "knowledge"
    if _studio_manifest(kdir):
        workflow = workflow_id or _default_workflow(kdir)
        if limited or workflow != STUDIO_WORKFLOW_ID:
            return suggestion
        return _studio_start_role(task, kdir, workflow, team, tickets, suggestion)
    if not limited and not asks_for_a_change(task):
        return suggestion
    steps = load_workflow_steps(kdir, workflow_id or _default_workflow(kdir), team=team)
    can_edit = _roles_that_may_edit(kdir, team)
    if team is not None:
        can_edit = {role: allowed for role, allowed in can_edit.items() if role in steps}
    sure = float(suggestion.get("confidence") or 0.0) >= SUGGESTION_THRESHOLD
    role = suggestion["suggested_role"]
    if limited:
        if sure and not can_edit.get(role, True):
            return suggestion
        role = next((item for item in (*steps, *sorted(can_edit)) if can_edit.get(item) is False), None)
        signal = "request:no-edits"
    else:
        named = any(item.startswith("name:") for item in suggestion.get("matched_signals") or [])
        # Without a sure match, the session starts with the first step.
        if named or can_edit.get(role if sure else steps[0], True):
            return suggestion
        role = WRITER if can_edit.get(WRITER) else None
        signal = "request:edit"
    if role is None:  # For example, the organization has no implementer.
        return suggestion
    return suggestion | {"suggested_role": role, "confidence": SUGGESTION_THRESHOLD, "matched_signals": [signal]}


def _roles_that_may_edit(knowledge_dir: Path, team: _TeamAdmission | None) -> dict[str, bool]:
    """Return each role that this organization or team can use, and whether it may edit files."""
    from .role_injection_export import discover_roles

    active = _org_active_roles(knowledge_dir)
    return {
        role["id"]: "edit-code" not in {item.strip().lower() for item in _as_list(role.get("forbidden"))}
        for role in discover_roles(knowledge_dir)
        if (active is None or role["id"] in active) and (team is None or role["id"] in team.route.role_ids)
    }


def _suggestion_note(suggestion: dict[str, Any], active_role: str | None) -> str | None:
    suggested = suggestion.get("suggested_role")
    conf = float(suggestion.get("confidence") or 0.0)
    if not suggested or suggested == active_role or conf < SUGGESTION_THRESHOLD:
        return None
    signals = ", ".join((suggestion.get("matched_signals") or [])[:4]) or "none"
    return (
        f"Context suggests {suggested} (confidence {conf}; signals: {signals}). "
        f"Current role is {active_role or 'none'}; run /role {suggested} to switch."
    )


def _attach_suggestion(resp: dict[str, Any], suggestion: dict[str, Any], active_role: str | None) -> dict[str, Any]:
    resp["suggested_role"] = suggestion.get("suggested_role")
    resp["suggestion_confidence"] = suggestion.get("confidence")
    resp["suggestion_signals"] = list(suggestion.get("matched_signals") or [])
    if suggestion.get("named_role"):
        resp["named_role"] = True
    if problem := suggestion.get("role_problem"):
        resp.update(role_problem=problem, requested_roles=True, role_suggestion_note=problem)
        return resp
    note = _suggestion_note(suggestion, active_role)
    if requested := suggestion.get("requested_roles"):
        resp["requested_roles"] = requested
        both = f"The task asks for a security review and a code review, which are separate roles: {' and '.join(requested)}."
        others = [role for role in requested if role != active_role]
        if len(others) == 1:
            both += f" This session has the role {active_role}. Start another session for {others[0]}."
        note = f"{note} {both}" if note else both
    if outside := suggestion.get("outside_role"):
        resp["outside_role"] = outside
        role, offers = outside["role_id"], []
        if outside["ticket_folders"]:
            offers.append(f"a specialist ticket: start a new session with --auto-role and write {role} in the task. To edit "
                          f"files, also give --assigned-paths inside {' or '.join(outside['ticket_folders'])}")
        if outside["workflows"]:
            offers.append("another workflow: start a new session with --auto-role and --workflow "
                          f"{' or '.join(outside['workflows'])}")
        better = (f"{role} fits this task better, but it is not a step of the selected workflow. "
                  + (f"It is available through {'. It is also available through '.join(offers)}." if offers
                     else "No ticket or other local workflow offers it here, so ask the owner about it."))
        note = f"{note} {better}" if note else better
    if note:
        resp["role_suggestion_note"] = note
    return resp


def _child_id(sender, offer):
    # Bind the command to this offer and the sender's original workflow position.
    context = [sender.get(k) for k in ("session_id", "workflow_id", "workflow_run_id", "workflow_plan",
                                       "step", "role_id", "task", "feature", "assigned_paths")]
    body = json.dumps([context, {k: v for k, v in offer.items() if k != "child_session"}], sort_keys=True)
    return "helper-" + hashlib.sha256(body.encode()).hexdigest()[:24]


def _ticket_admission(sender, offer, *, check_only, **options):
    # Only the routing prompt needs the role prefix. Keep the job readable across handoffs.
    task = re.sub(r"(?i)^act as role-[\w-]+\.\s*", "", sender["task"].strip()) or offer["handoff"]
    args = dict(options, session_id=offer["child_session"], task=f"Act as {offer['role']}. {task}",
                label=task, auto_role=True, ticket_offer=offer, workflow_id=sender["workflow_id"],
                workflow_run_id=sender.get("workflow_run_id") or sender["session_id"],
                assigned_paths=offer["assigned_paths"], provider=offer["provider"],
                reviews=offer["reviews"])
    preview = admit_session(**args, check_only=True)
    if preview.get("ok") and (preview.get("role_id") != offer["role"] or "may_edit" not in preview):
        return {"ok": False, "error": f"Admission did not select {offer['role']}"}
    return preview if check_only or not preview.get("ok") else admit_session(**args)


@_session_mutation(update_dependencies=True, admission=True)
def admit_session(
    session_id: str,
    task: str,
    *,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    workflow_id: str | None = None,
    auto_role: bool = False,
    worktree: Path | None = None,
    repo: Path | None = None,
    assigned_paths: str | list[str] | tuple[str, ...] | None = None,
    experiment_id: str | None = None,
    provider: str | None = None,
    provider_exception: str | None = None,
    next_role: str | None = None,
    next_if_unsure: bool = False,
    keep_role: str | None = None,
    workflow_run_id: str | None = None,
    org_id: str = "default",
    managed_access: Any = None,
    managed_path_override: bool = False,
    team: _TeamAdmission | None = None,
    feedback_scope: dict[str, str | None] | None = None,
    label: str | None = None,
    claude_session: str | None = None,
    inherited_history: bool = False,
    check_only: bool = False,
    feature: str | None = None,
    new_feature: bool = False,
    reviews: str | None = None,
    hook: bool = False,
    assignment: dict | None = None,
    feature_from: str | None = None,
    claim_from: str | None = None,
    ticket_offer: dict | None = None,
) -> dict[str, Any]:
    """Admit a session. A label is saved in place of the task, which then only chooses the role and notes.

    With `check_only`, check admission and feature choices without saving anything.
    """
    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)

    state = _load_state(ddir, session_id)
    from .authoring import require_complete_library

    try:
        require_complete_library(kdir)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if claim_from is not None:
        sender = _load_state(ddir, claim_from) or {}
        offer = sender.get("delegated") or {}
        ticket = sender.get("studio_mode") == "ticket"
        if (not offer.get("child_session") or sender.get("session_id") != claim_from
                or sender.get("org_id", "default") != org_id or sender.get("team_id") != (team.route.team_id if team else None)
                or sender.get("completed") or sender.get("cancelled") or (sender.get("studio_mode") and not ticket)):
            return {"ok": False, "error": "No waiting manual handoff from that session"}
        if offer.get("taken_by"):
            return {"ok": False, "error": "This handoff was already taken"}
        checkout = _studio_folder(sender) if ticket else None
        if ticket and (not checkout or (repo or worktree or checkout).resolve() != checkout):
            return {"ok": False, "error": "Claim this ticket in the sender's checkout"}
        if session_id != offer["child_session"]:
            return {"ok": False, "error": "Use the child session ID from the handoff"}
        chat, _, agent = (claude_session or "").partition("/")
        usage = sender.get("claude_usage") or {}
        if chat != usage.get("session") or chat != offer.get("chat"):
            return {"ok": False, "error": "This handoff belongs to another chat"}
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", agent) or agent == usage.get("agent"):
            return {"ok": False, "error": "Supply the fresh helper's agent ID after the chat ID"}
        if session_id != _child_id(sender, offer) or reviews != offer["reviews"]:
            return {"ok": False, "error": "The assignment changed. Use the current handoff command"}
        if reviews:
            try:
                review_links.check_author(sender, reviews, session_id, org_id=org_id, team_id=sender.get("team_id"))
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
        if state is not None:
            if (state.get("claimed_from") != claim_from or state.get("session_id") != session_id
                    or state.get("claude_usage", {}).get("agent") != agent
                    or state.get("claude_usage", {}).get("session") != chat or state.get("completed")
                    or any(state.get(k) != offer[k] for k in ("step", "assigned_paths", "feature"))
                    or state.get("role_id") != offer["role"]):
                return {"ok": False, "error": "The child session is already in use"}
            result = _assignment_response(state, kdir, ddir)
        elif ticket:
            result = _ticket_admission(sender, offer, check_only=check_only, knowledge_dir=kdir, data_dir=ddir,
                                       repo=checkout, org_id=org_id, team=team, managed_access=managed_access,
                                       feedback_scope=feedback_scope, claude_session=claude_session)
        else:
            result = admit_session(
                session_id, sender["task"], knowledge_dir=kdir, data_dir=ddir, repo=repo, worktree=worktree,
                workflow_id=sender["workflow_id"], workflow_run_id=sender.get("workflow_run_id") or claim_from,
                next_role=offer["role"], assigned_paths=offer["assigned_paths"], provider=offer["provider"],
                assignment={**offer, "workflow_id": sender["workflow_id"], "workflow_plan": sender.get("workflow_plan")},
                org_id=org_id, team=team, managed_access=managed_access, managed_path_override=managed_path_override,
                feedback_scope=feedback_scope, claude_session=claude_session, reviews=reviews, check_only=check_only)
        if check_only or not result.get("ok") or result.get("managed"):
            return result
        if reviews:
            try:
                linked = _link_review(ddir, managed_access.org.data_dir if managed_access else ddir, team, org_id,
                                      checkout or repo or core_root, session_id, reviews, None, None)
                result.update({k: linked[k] for k in ("pack_text", "review_assignment")})
            except (ValueError, OSError, sqlite3.Error) as exc:
                return {"ok": False, "admitted": True, "error": f"{redact_text(str(exc))}. Retry the same claim."}
        offer["taken_by"] = agent
        _save_state(ddir, claim_from, sender, atomic=True)
        return result

    refresh = state is not None and team is not None
    if state is not None and state.get("team_id") != (team.route.team_id if team else None):
        return {"ok": False, "error": "Session team does not match the directory team"}
    if state is not None and state.get("org_id", "default") != org_id:
        return {"ok": False, "error": "Session organization does not match selected organization"}
    try:
        canonical_data = managed_access.org.data_dir if managed_access else ddir
        managed = _managed_refusal(canonical_data, session_id, workflow_run_id) or _managed_refusal(
            ddir, session_id, workflow_run_id,
        )
        if managed is not None:
            if team is not None or feature is not None:
                return managed
            if managed_path_override or session_id != (workflow_run_id or session_id) or assigned_paths is not None:
                return managed
            if managed_access:
                managed_access.require_operator()
                managed_access.authorization()
            controller = managed_access.controller() if managed_access else _managed_controller(
                knowledge_dir=kdir, data_dir=ddir, org_id=org_id,
                repository=_resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir),
            )
            run = controller.inspect(session_id)
            if workflow_id is not None and workflow_id != run["workflow_id"]:
                return managed
            return {"ok": True, "managed": True, "run": run}
        if state is None and team is None and has_managed_definitions(Path(kdir)):
            controller = _managed_controller(
                knowledge_dir=kdir, data_dir=ddir, org_id=org_id,
                repository=_resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir),
            )
            preview = controller.preview(task, workflow_id=workflow_id)
            if not preview["workflow"]["legacy"]:
                if feature is not None:
                    return {"ok": False, "error": "REFUSE_REQUEST: managed runs do not accept --feature"}
                if check_only:
                    return {"ok": True, "managed": True}
                if assigned_paths is not None or workflow_run_id not in (None, session_id):
                    return {"ok": False, "error": "REFUSE_ASSIGNMENT: managed assignments are server-issued"}
                if managed_path_override:
                    return {"ok": False, "error": "REFUSE_REQUEST: managed commands require canonical organization paths"}
                if managed_access:
                    managed_access.require_operator()
                    managed_access.authorization()
                    controller = managed_access.controller()
                return {"ok": True, "managed": True, "run": controller.start(session_id, task, preview["workflow_id"])}
            workflow_id = preview["workflow_id"]
    except (ValueError, OSError) as exc:
        return workflow_refusal(exc)
    refusal = _reset_refusal(state)
    if refusal is not None:
        return refusal
    try:
        effective_wf = workflow_id or (str(state.get("workflow_id")) if state and state.get("workflow_id") else _default_workflow(kdir))
        was_open = state is not None and not state.get("completed")
        # The same task continues. A different one is new work, which uses the current role and workflow.
        continues = was_open and (refresh or state.get("task") == (label or task))
        plan = _session_workflow(kdir, effective_wf, assignment or state, team=team,
                                 new_task=not continues and not assignment)
        steps = plan["steps"]
        parsed_assigned = _parse_assigned_paths(assigned_paths)
        project = _studio_project(kdir, state, repo or worktree, parsed_assigned)
        if refresh:
            if effective_wf != state.get("workflow_id"):
                raise ValueError("Directory team session workflow cannot change on re-admission")
            if parsed_assigned is not None and parsed_assigned != (state.get("assigned_paths") or []):
                raise ValueError("Directory team assignments cannot change on re-admission")
            if workflow_run_id is not None and workflow_run_id != state.get("workflow_run_id"):
                raise ValueError("Directory team workflow run ID cannot change on re-admission")
            if (not state.get("completed") and state.get("role_id") not in steps
                    and not _existing_ticket_allowed(kdir, state, team)):
                raise ValueError("Session role is unavailable for the current workflow")
        if project is not None and state is not None:
            _check_studio_assignment(state, parsed_assigned)
            if workflow_run_id is not None and workflow_run_id != state.get("workflow_run_id"):
                raise ValueError("Studio workflow run ID cannot change after admission")
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}

    choice = features.admission(
        managed_access.org if managed_access else None, ddir, state, feature, new_feature,
        chat=claude_session, reviews=reviews or feature_from, check_only=check_only, root=core_root, org_id=org_id,
    )
    if assignment or ticket_offer:
        # An unrelated chat feature must never replace the sender's explicit assignment.
        choice = features.shown(assignment or ticket_offer)
    if "error" in choice:
        return choice
    if check_only and state is not None:
        return {"ok": True, "existing": True, **choice}
    existing_studio = project is not None and state is not None
    new_session = state is None
    previous_role = state.get("role_id") if state else None
    if state is None:
        state = {
            "session_id": session_id,
            "org_id": org_id,
            "workflow_id": effective_wf,
            "step": 0,
            "role_id": steps[0],
            "task": label or task,
            "handoff": None,
            "turn": 0,
            "completed": False,
        }
    elif workflow_id:
        state["workflow_id"] = effective_wf
    if team is not None:
        state["team_id"] = team.route.team_id
    if choice:
        state["feature"] = choice["feature"]
    if workflow_run_id:
        state["workflow_run_id"] = workflow_run_id

    if assignment:
        step = assignment["step"]
        if not new_session or project is not None or steps[step:step + 1] != [next_role]:
            return {"ok": False, "error": "The delegated workflow step is no longer available"}
        state.update(step=step, role_id=next_role, handoff=assignment["handoff"])
        if assignment.get("child_session"):
            state["claimed_from"] = assignment["sender"]
        suggestion = {"ok": True, "suggested_role": next_role, "confidence": 1.0, "matched_signals": ["handoff"]}
    elif refresh and not state.get("completed"):
        # A refresh is bound to the original assignment, including specialist tickets.
        task = state["task"]
        suggestion = {"ok": True, "suggested_role": state["role_id"], "confidence": 1.0,
                      "matched_signals": ["existing-assignment"]}
    elif new_session or state.get("completed"):
        # Assigned paths and the parent of an agent already set the limits, so the request adds no edit rights.
        # Claude Code and OpenCode name their agents. A later task in one of its sessions shares the run of the first.
        agent = "/" in claude_session if claude_session else state.get("workflow_run_id") not in (None, session_id)
        assigned = parsed_assigned is not None or state.get("assigned_paths") is not None
        may_edit = not (agent or assigned)
        tickets = auto_role and project is not None and not existing_studio
        suggestion = choose_start_role(task, kdir, effective_wf, team=team, may_edit=may_edit, tickets=tickets)
        chosen = suggestion.get("suggested_role")
        if (keep_role and auto_role and suggestion.get("ok") and not suggestion.get("named_role")
                and not suggestion.get("role_problem") and not suggestion.get("requested_roles")
                and not any(signal.startswith("name:") for signal in suggestion["matched_signals"])):
            editors = _roles_that_may_edit(kdir, team)
            eligible = keep_role in steps or tickets and _ticket_allowed(kdir, effective_wf, keep_role, team, [], project)
            # Keep ordinary work with its owner. Respect read-only requests, explicit reviews
            # and changes that need a writer when the current role cannot edit.
            edit = asks_for_a_change(task)
            review = re.match(r"(?i)^(?:please )?(?:review|audit|test|run the tests)\b", task.strip())
            if (eligible and keep_role in editors and not review
                    and not (rules_out_edits(task) and editors[keep_role])
                    and (editors[keep_role] or not edit and not editors.get(chosen))):
                chosen = keep_role
                suggestion = {"ok": True, "suggested_role": chosen, "confidence": 1.0,
                              "matched_signals": ["existing-assignment"]}
        # Without a matching ticket for the assigned paths, the task gets a workflow role, as before.
        if tickets and suggestion.get("ok") and (
                _SEVERAL in suggestion["matched_signals"] and parsed_assigned
                or chosen not in steps and not _ticket_allowed(kdir, effective_wf, chosen, team, parsed_assigned or [], project)):
            suggestion = choose_start_role(task, kdir, effective_wf, team=team, may_edit=may_edit, tickets=False)
    elif not existing_studio and (
            rules_out_edits(task) or asks_for_a_change(task) and "edit-code" not in (state.get("forbidden") or [])):
        # Work has started. Repeating its request must not change what it may edit.
        suggestion = {"ok": True, "suggested_role": state.get("role_id"), "confidence": 1.0,
                      "matched_signals": ["existing-assignment"]}
    else:
        suggestion = _match_opening(task, kdir, effective_wf, team, tickets=False)
    if not suggestion.get("ok"):
        return suggestion
    if existing_studio:
        if not (state.get("git_baseline") or {}).get("head_sha"):
            return {"ok": False, "error": "Studio admission requires a committed Git baseline"}
        if not refresh:
            active = normalize_provider(provider or os.environ.get("REALITY_RODE_PROVIDER") or state.get("provider"))
            moved = active != state.get("provider") and not state.get("completed")
            if moved:
                pack = {key: state.get(key) for key in _PACK_FIELDS}
                pack["model_hint"], pack["model_hint_source"] = resolve_model_hint_source(pack, active)
                if refused := _check_provider(
                        state, pack, state["role_id"], active, started=False, assigned=state.get("assigned_paths"), repo=project,
                        exception=provider_exception, step_roles=[] if state.get("studio_mode") == "ticket" else steps,
                        knowledge_dir=kdir):
                    return refused
                state.update(provider=active, **{key: pack[key] for key in (
                    "model_hint", "model_hint_source", "provider_preference", "other_providers")})
            if _mark_resumed(state) or moved or feature is not None:
                _save_state(ddir, session_id, state, experiment_id=experiment_id, atomic=True)
            return (_attach_suggestion(_assignment_response(state, kdir, ddir), suggestion, state.get("role_id"))
                    | _shared_checkout(ddir, state) | choice)
    use_auto_role = not refresh and auto_role and float(suggestion.get("confidence") or 0.0) >= SUGGESTION_THRESHOLD
    if project is not None and not existing_studio:
        specialist = suggestion.get("suggested_role")
        if specialist and specialist not in steps:
            if not use_auto_role:
                return {"ok": False, "error": "A specialist ticket requires --auto-role and one explicit role ID"}
            if not _ticket_allowed(kdir, effective_wf, specialist, team, parsed_assigned or [], project):
                return {"ok": False, "error": "Assigned paths are outside the specialist ticket scope"}
        state["studio_mode"] = "ticket" if use_auto_role else "workflow"
        target = _studio_target(_studio_manifest(kdir))
        state["studio_project"] = str(target)
        if project != target:
            state["studio_worktree"] = str(project)

    if state.get("completed") and not (
        use_auto_role
    ):
        state["task"] = label or task
        state["updated_at"] = _utc_now()
        _remember_suggestion(state, suggestion)
        _save_state(ddir, session_id, state, experiment_id=experiment_id)
        return _attach_suggestion(_assignment_response(state, kdir, ddir), suggestion, state.get("role_id")) | choice

    if state.get("completed") or not refresh and state.get("task") != (label or task):
        # A different job must not count toward the method chosen for the last one.
        state.pop("methods_used", None)
    if state.get("completed"):
        state["completed"] = False

    step = int(state.get("step", 0))
    role_id = state.get("role_id") or (steps[step] if step < len(steps) else steps[0])
    if use_auto_role:
        suggested = suggestion.get("suggested_role")
        if suggested and suggested != role_id:
            role_id = suggested
            if suggested in steps and project is None:
                step = steps.index(suggested)
    handoff = ticket_offer["handoff"] if ticket_offer else state.get("handoff")

    allowed = _org_active_roles(kdir)
    if allowed is not None and role_id not in allowed:
        return {"ok": False, "error": f"Organization role is not active: {role_id}"}
    active_provider = normalize_provider(provider or os.environ.get("REALITY_RODE_PROVIDER") or state.get("provider"))
    started = _started_pack(state, role_id, active_provider) if continues else None
    pack = started or _build_session_pack(kdir, role_id, task, handoff=handoff, provider=active_provider, team=team)
    if not pack.get("ok"):
        return {"ok": False, "error": pack.get("error", "pack failed")}
    if refused := _check_provider(
            state, pack, role_id, active_provider, started=bool(started),
            assigned=state.get("assigned_paths") if parsed_assigned is None else parsed_assigned,
            repo=project or _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir),
            exception=provider_exception, step_roles=[] if state.get("studio_mode") == "ticket" else steps, knowledge_dir=kdir):
        # An agent gets its own role next, and that role is checked then.
        unsure = float(suggestion.get("confidence") or 0.0) < SUGGESTION_THRESHOLD
        # Studio roles change only on handoff, so nothing can replace this one there.
        if project is not None or not next_role or next_role == role_id or next_if_unsure and not unsure:
            return refused
        pack["provider_preference"] = refused["provider_preference"]
    if check_only:
        if problem := suggestion.get("role_problem"):
            return {"ok": False, "error": problem}
        if project is not None:
            if not (git_enforcement.snapshot(project, passive=True) or {}).get("head_sha"):
                return {"ok": False, "error": "Studio admission requires a committed Git baseline"}
            forbidden = {item.strip().lower() for item in _as_list(pack.get("forbidden"))}
            if ticket_offer:
                state.update(role_id=role_id, forbidden=forbidden)
                _assign_studio_docs(kdir, state, team, parsed_assigned)
                choice["docs_only"] = bool(state.get("docs_only"))
            return {"ok": True, "role_id": role_id, "may_edit": "edit-code" not in forbidden, **choice}
        return {"ok": True, "role_id": role_id, **choice}
    if ticket_offer:
        if not new_session or state.get("studio_mode") != "ticket" or role_id != ticket_offer["role"]:
            return {"ok": False, "error": f"Admission did not select {ticket_offer['role']}"}
        state["claimed_from"] = ticket_offer["sender"]
    earlier = None
    if was_open and project is None and previous_role != role_id:
        try:
            earlier = _record_before_role_change(
                session_id, state, _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir),
                data=ddir, knowledge=kdir, team=team, experiment_id=experiment_id)
        except (ValueError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
    if was_open and not started and previous_role == role_id:
        # The Git check still covers edits from the previous task, so what was forbidden then stays forbidden.
        pack["forbidden"] = list(dict.fromkeys([*pack.get("forbidden", []), *(state.get("forbidden") or [])]))

    sanitized_handoff = pack.get("handoff")
    pack_text = started["pack_text"] if started else build_pack_text(
        workflow_id=state.get("workflow_id", effective_wf),
        step=step,
        role_id=role_id,
        forbidden=pack.get("forbidden", []),
        output_contract=pack.get("output_contract"),
        injected=pack.get("injected", []),
        omitted_ids=pack.get("omitted_ids", []),
        handoff=sanitized_handoff,
    )

    state.update(
        {
            "session_id": session_id,
            "workflow_id": state.get("workflow_id", workflow_id),
            "step": step,
            "role_id": role_id,
            "task": label or task,
            "model_hint": pack.get("model_hint"),
            "model_hint_source": pack.get("model_hint_source"),
            "provider": active_provider,
            "model_hints": pack.get("model_hints", {}),
            "provider_preferences": pack.get("provider_preferences"),
            "provider_preference": pack.get("provider_preference"),
            "other_providers": pack.get("other_providers"),
            "output_contract": pack.get("output_contract"),
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "forbidden": pack.get("forbidden", []),
            "required_ids": pack.get("required_ids", []),
            "handoff": sanitized_handoff,
            "pack_text": pack_text,
            "completed": False,
            "admitted_at": state.get("admitted_at") if refresh else float(time.time()),
            "updated_at": _utc_now(),
        }
    )
    if claude_session and "claude_usage" not in state:
        # Requests from here on belong to this task. One session can hold several tasks.
        owner, _, agent = claude_session.partition("/")
        state["claude_usage"] = {"session": owner, "agent": agent or None, "since": state["admitted_at"],
                                 **({"inherited": True} if inherited_history else {})}
    if parsed_assigned is not None:
        state["assigned_paths"] = parsed_assigned
    repo_root = project or _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir)
    # Preserve an existing baseline so re-admit cannot launder edits made during this step.
    # A new role starts a new step, after the old role's violations were recorded above.
    if state.get("git_baseline") is None:
        state.setdefault("tool_written_files", _tool_files(kdir))
        state["git_baseline"] = (
            git_enforcement.snapshot(repo_root, passive=True) if project is not None
            else git_enforcement.snapshot(repo_root)
        )
        if project is None:
            git_attribution.start_step(state, parsed_assigned if new_session else None)
    elif previous_role != role_id:
        if was_open and project is None:
            state["git_baseline"] = git_enforcement.snapshot(repo_root)
            git_attribution.start_step(state)
        else:
            state.pop("git_writer", None)
    if project is not None and not (state.get("git_baseline") or {}).get("head_sha"):
        return {"ok": False, "error": "Studio admission requires a committed Git baseline"}
    _remember_suggestion(state, suggestion)
    if project is not None and not existing_studio:
        if parsed_assigned is None and (suggestion.get("named_role") or role_id not in steps):
            state["assigned_paths"] = []
        _assign_studio_docs(kdir, state, team, parsed_assigned)
        git_attribution.start_step(state, state.get("assigned_paths"))
        session_commits.start(state, project)
    _mark_resumed(state)
    if feedback_scope and not state.get("role_feedback_scope"):
        state["role_feedback_scope"] = feedback_scope
    _keep_workflow(state, plan)
    if not started:
        _remember_session_pack(state, team, pack)
    if not hook:
        previous = None if new_session else state.get("delivered_role", previous_role or "unknown")
        _delivered(ddir, state, "automatic" if continues else "new-task", previous)
    _save_state(ddir, session_id, state, experiment_id=experiment_id, atomic=True)
    return (_attach_suggestion(_assignment_response(state, kdir, ddir), suggestion, role_id) | _shared_checkout(ddir, state)
            | choice | ({"previous_role_record": earlier} if earlier else {}))


def _remember_suggestion(state: dict[str, Any], suggestion: dict[str, Any]) -> None:
    state["suggested_role"] = suggestion.get("suggested_role")
    state["suggestion_confidence"] = suggestion.get("confidence")
    state["suggestion_signals"] = list(suggestion.get("matched_signals") or [])


@_session_mutation(update_dependencies=True)
def assign_session(
    session_id: str, assigned_paths: str | list[str] | tuple[str, ...], *,
    knowledge_dir: Path | None = None, data_dir: Path | None = None, worktree: Path | None = None,
    repo: Path | None = None, org_id: str = "default", team: _TeamAdmission | None = None,
    check_only: bool = False,
) -> dict[str, Any]:
    """Extend an open Studio ticket after checking the work under its old limits."""
    kdir = knowledge_dir or (find_core_root() / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    if managed := _managed_refusal(ddir, session_id):
        return managed
    state = _load_state(ddir, session_id)
    if refusal := _studio_resume_refusal(state) or _reset_refusal(state):
        return refusal
    try:
        if not state or state.get("studio_mode") != "ticket" or state.get("completed"):
            raise ValueError("Only an open Studio ticket can be assigned paths")
        if state.get("org_id", "default") != org_id:
            raise ValueError("Session organization does not match selected organization")
        _check_team_session(state, team, kdir, refresh=False)
        role = state.get("role_id")
        editors = _roles_that_may_edit(kdir, team)
        if role not in editors:
            raise ValueError("Current organization role is missing or inactive")
        if (not editors[role] or state.get("docs_only")
                or "edit-code" in {item.strip().lower() for item in _as_list(state.get("forbidden"))}):
            raise ValueError("This role may not edit code")
        parsed = _parse_assigned_paths(assigned_paths)
        count = assigned_paths.count(",") + 1 if isinstance(assigned_paths, str) else len(assigned_paths or [])
        if not parsed or len(parsed) != count:
            raise ValueError("Assigned paths must not be empty")
        claims = [*(state.get("assigned_paths") or []), *parsed]
        paths = list(dict.fromkeys(git_enforcement.broker_relative_path(claim, allow_directory=True) for claim in claims))
        project = _studio_project(kdir, state, repo or worktree, paths)
        if project is None:
            raise ValueError("Only an open Studio ticket can be assigned paths")
        for path in paths:
            if ".git" in path.lower().split("/"):
                raise ValueError("Cannot assign paths inside .git")
            _check_claim_links(project, path)
        workflow = state["workflow_id"]
        if (role not in _session_workflow(kdir, workflow, state, team=team)["steps"]
                and not _ticket_allowed(kdir, workflow, role, team, paths, project)):
            raise ValueError("Assigned paths are outside this ticket role's folders")
        if mismatch := git_enforcement.worktree_mismatch(state.get("git_baseline"), project, passive=True):
            raise ValueError(mismatch)
        pack = {key: state.get(key) for key in _PACK_FIELDS}
        if refused := _check_provider(
                state, pack, role, state.get("provider"), started=False, assigned=paths, repo=project,
                exception=None, step_roles=[], knowledge_dir=kdir):
            return refused
        refusal, baseline = _check_transition_git(
            state, project, studio=True, data=ddir, knowledge=kdir, check_only=check_only,
        )
        if refusal:
            return refusal
        if check_only:
            return {"ok": True, "assigned_paths": paths}
        state.update(assigned_paths=paths, git_baseline=baseline, **{key: pack[key] for key in (
            "model_hint", "model_hint_source", "provider_preference", "other_providers")})
        git_attribution.start_step(state, paths)
        _save_state(ddir, session_id, state, atomic=True)
        return _assignment_response(state, kdir, ddir)
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}


@_session_mutation(update_dependencies=True)
def switch_session(
    session_id: str,
    role_id: str,
    *,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    sessions_dir: Path | None = None,
    workflow_id: str | None = None,
    worktree: Path | None = None,
    repo: Path | None = None,
    experiment_id: str | None = None,
    provider: str | None = None,
    provider_exception: str | None = None,
    org_id: str = "default",
    team: _TeamAdmission | None = None,
    check_only: bool = False,
    hook: bool = False,
) -> dict[str, Any]:
    """Switch a session to an active role without advancing the workflow via /handoff."""
    from .role_injection_export import discover_roles

    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir, worktree, sessions_dir)
    managed = _managed_refusal(ddir, session_id)
    if managed is not None:
        return managed
    active_roles = {d["id"] for d in discover_roles(kdir)}
    allowed = _org_active_roles(kdir)
    if allowed is not None:
        active_roles &= allowed
    if team is not None:
        active_roles &= set(team.route.role_ids)

    state = _load_state(ddir, session_id)
    if state is not None and state.get("team_id") != (team.route.team_id if team else None):
        return {"ok": False, "error": "Session team does not match the directory team"}
    if state is not None and state.get("org_id", "default") != org_id:
        return {"ok": False, "error": "Session organization does not match selected organization"}
    try:
        effective_wf = workflow_id or (str(state.get("workflow_id")) if state and state.get("workflow_id") else _default_workflow(kdir))
        plan = _session_workflow(kdir, effective_wf, state, team=team)
        steps = plan["steps"]
        project = _studio_project(kdir, state, repo or worktree)
        if project is not None:
            if state is None:
                raise ValueError("Admit a studio task before switching roles")
            if state.get("completed") or role_id.strip() != state.get("role_id"):
                raise ValueError("Studio roles can change only on handoff or rework")
            if not set(steps) <= active_roles:
                raise ValueError("Studio workflow references missing or inactive roles")
            return _assignment_response(state, kdir, ddir) | {"switched_to": state["role_id"]}
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    prev_role = state.get("role_id") if state is not None else None
    previous = (state.get("delivered_role") or prev_role or "unknown") if state else None
    if state is None:
        state = {
            "session_id": session_id,
            "org_id": org_id,
            "workflow_id": effective_wf,
            "step": 0,
            "role_id": steps[0],
            "task": "",
            "handoff": None,
            "turn": 0,
            "completed": False,
        }
    elif workflow_id:
        state["workflow_id"] = effective_wf
    if team is not None:
        state["team_id"] = team.route.team_id

    target = (role_id or "").strip()
    if target.lower() == "auto":
        target = str(state.get("suggested_role") or "")
        if not target:
            task = str(state.get("task") or "")
            suggestion = suggest_role(task, kdir, effective_wf, team=team, tickets=False) if team else suggest_role(task, kdir, effective_wf)
            target = str(suggestion.get("suggested_role") or "")
    if target not in active_roles or (team is not None and target not in steps):
        return {"ok": False, "error": f"unknown role: {role_id}", "role_id": state.get("role_id")}

    step = int(state.get("step", 0))
    if target in steps:
        step = steps.index(target)
    task = str(state.get("task") or "")
    handoff = state.get("handoff")

    active_provider = normalize_provider(provider or os.environ.get("REALITY_RODE_PROVIDER") or state.get("provider"))
    started = _started_pack(state, target, active_provider)
    pack = started or _build_session_pack(kdir, target, task, handoff=handoff, provider=active_provider, team=team)
    if not pack.get("ok"):
        return {"ok": False, "error": pack.get("error", "pack failed")}
    if refused := _check_provider(
            state, pack, target, active_provider, started=bool(started), assigned=state.get("assigned_paths"),
            repo=_resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir or sessions_dir),
            exception=provider_exception, step_roles=steps, knowledge_dir=kdir):
        return refused

    sanitized_handoff = pack.get("handoff")
    pack_text = started["pack_text"] if started else build_pack_text(
        workflow_id=state.get("workflow_id", effective_wf),
        step=step,
        role_id=target,
        forbidden=pack.get("forbidden", []),
        output_contract=pack.get("output_contract"),
        injected=pack.get("injected", []),
        omitted_ids=pack.get("omitted_ids", []),
        handoff=sanitized_handoff,
    )
    repo_root = _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir or sessions_dir)
    mismatch = git_enforcement.worktree_mismatch(state.get("git_baseline"), repo_root)
    if mismatch:
        return {"ok": False, "error": mismatch, "git_check": {"active": True, "violations": ["worktree-mismatch"], "reasons": [mismatch]}}
    if check_only:
        return {"ok": True, "role_id": target}
    earlier = None
    if prev_role is not None and target != prev_role:
        try:
            earlier = _record_before_role_change(
                session_id, state, repo_root, data=ddir, knowledge=kdir, team=team, experiment_id=experiment_id)
        except (ValueError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
    state.update(
        {
            "session_id": session_id,
            "step": step,
            "role_id": target,
            "model_hint": pack.get("model_hint"),
            "model_hint_source": pack.get("model_hint_source"),
            "provider": active_provider,
            "model_hints": pack.get("model_hints", {}),
            "provider_preferences": pack.get("provider_preferences"),
            "provider_preference": pack.get("provider_preference"),
            "other_providers": pack.get("other_providers"),
            "output_contract": pack.get("output_contract"),
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "forbidden": pack.get("forbidden", []),
            "required_ids": pack.get("required_ids", []),
            "handoff": sanitized_handoff,
            "pack_text": pack_text,
            "completed": False,
            "updated_at": _utc_now(),
        }
    )
    # Refresh git_baseline and admitted_at on cross-role switch; keep same-role re-switch immutable.
    is_cross_role = prev_role is not None and target != prev_role
    if state.get("git_baseline") is None:
        state.setdefault("tool_written_files", _tool_files(kdir))
    if state.get("git_baseline") is None or is_cross_role:
        state["git_baseline"] = git_enforcement.snapshot(repo_root)
        git_attribution.start_step(state)
    if state.get("admitted_at") is None or is_cross_role:
        state["admitted_at"] = float(time.time())
    _keep_workflow(state, plan)
    if not started:
        _remember_session_pack(state, team, pack)
    state.pop("delegated", None)
    if not hook:
        _delivered(ddir, state, "switch", previous)
    _save_state(ddir, session_id, state, experiment_id=experiment_id)
    resp = _assignment_response(state, kdir, ddir)
    resp["switched_to"] = target
    if earlier:
        resp["previous_role_record"] = earlier
    return resp


def _manual_handoff(state, pending, brief, step, text, paths, provider, kdir, ddir, team, experiment_id, project=None):
    import shlex
    from .session_gate import _claim_command, _command

    session_id, org = state["session_id"], state.get("org_id", "default")
    if pending.get("taken_by"):
        return {"ok": False, "error": f"Handoff already taken. Continue with --session {pending['child_session']}"}
    brief.setdefault("workflow_run_id", session_id)
    offer = dict(role=brief["role"], step=step, agent=None, acceptance=brief.get("acceptance"), handoff=text,
                 assigned_paths=paths, feature=features.saved(state), sender=session_id,
                 chat=state["claude_usage"]["session"], reviews=brief.get("reviewed_session"), provider=provider,
                 nonce=os.urandom(8).hex(), brief=brief)
    if project:
        offer.update(repo=project.as_posix(), workflow=state["workflow_id"])
    if project and pending.get("child_session") and pending["child_session"] != _child_id(state, pending):
        return {"ok": False, "error": "The waiting handoff assignment changed"}
    if pending.get("child_session") and all(
            offer[key] == pending.get(key) for key in ("role", "handoff", "acceptance", "assigned_paths")):
        offer = pending
    elif pending.get("child_session") and _session_path(ddir, pending["child_session"]).exists():
        return {"ok": False, "error": "The child session exists. Retry the claim to finish the handoff"}
    else:
        offer["child_session"] = _child_id(state, offer)
    info = {}
    if project:
        preview = _ticket_admission(state, offer, check_only=True, knowledge_dir=kdir, data_dir=ddir,
                                    repo=project, org_id=org, team=team, claude_session=offer["chat"] + "/helper")
        if not preview.get("ok"):
            return preview
        if offer["reviews"]:
            try:
                review_links.check_author(state, session_id, offer["child_session"], org_id=org, team_id=state.get("team_id"))
            except ValueError as exc:
                command = _command(org, None, "record")
                return {"ok": False, "error": f"{exc}. Run {command} --session {shlex.quote(session_id)} "
                        f"--actions '[]' --outcome unknown --repo {shlex.quote(offer['repo'])}"}
        current = state.get("assigned_paths") or []
        read_only = "edit-code" in state["forbidden"] and not (state.get("docs_only") and preview["docs_only"])
        if (preview["may_edit"] or preview["docs_only"]) and paths and (
                read_only or not current or any(not git_enforcement.path_allowed(path, current) for path in paths)):
            info["wider_edit_rights"] = True
    if offer is not pending:
        state["delegated"] = offer
        _save_state(ddir, session_id, state, experiment_id=experiment_id, atomic=True)

    def command(bash):
        return _claim_command(_command(org, None, "admit", bash=bash), offer, "<AGENT_ID>")
    return {"ok": True, "brief": offer["brief"], "role_id": offer["role"], "step": step,
            "child_session": offer["child_session"], "admit": command(True), "admit_powershell": command(False),
            "note": "Start a fresh helper with only the brief. Send follow-ups to that same helper. "
                    "The gate supplies its claim command. Otherwise replace <AGENT_ID> with its ID."} | info


@_session_mutation(update_dependencies=True)
def handoff_session(
    session_id: str,
    text: str,
    *,
    acceptance: str | None = None,
    to_role: str | None = None,
    agent_for=None,
    in_place: bool = False,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    worktree: Path | None = None,
    experiment_id: str | None = None,
    dry_run: bool = False,
    repo: Path | None = None,
    check_git: bool = False,
    assigned_paths: str | list[str] | tuple[str, ...] | None = None,
    base_override: str | None = None,
    title_override: str | None = None,
    provider: str | None = None,
    provider_exception: str | None = None,
    team: _TeamAdmission | None = None,
    reviewer_session: str | None = None,
    submission: dict | None = None,
    canonical_data: Path | None = None,
    org_id: str = "default",
) -> dict[str, Any]:
    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    managed = _managed_refusal(ddir, session_id)
    if managed is not None:
        return managed
    state = _load_state(ddir, session_id)
    previous = (state.get("delivered_role") or state.get("role_id") or "unknown") if state else None
    ticket = (state or {}).get("studio_mode") == "ticket"
    if to_role is not None and not ticket:
        return {"ok": False, "error": "--to-role is only for Studio tickets"}
    if reviewer_session is not None or submission is not None:
        if not reviewer_session or submission is None or not state:
            return {"ok": False, "error": "Review handoff requires an author, reviewer session and submission"}
        if dry_run or assigned_paths is not None or experiment_id or worktree is not None:
            return {"ok": False, "error": "Review handoff requires existing organization-local assignments"}
    refusal = _studio_resume_refusal(state) or _reset_refusal(state)
    if refusal is not None:
        return refusal
    try:
        resolved_workflow = str(state.get("workflow_id")) if state and state.get("workflow_id") else (_default_workflow(kdir) if workflow_id == DEFAULT_WORKFLOW_ID else workflow_id)
        plan = _session_workflow(kdir, resolved_workflow, state, team=team)
        steps = plan["steps"]
        parsed_assigned = _parse_assigned_paths(assigned_paths)
        project = _studio_project(kdir, state, repo or worktree, parsed_assigned)
        if project is not None:
            if ticket:
                if not to_role:
                    raise ValueError('Use handoff --session <ticket> --to-role <role> --text "..." for a fresh helper')
                if in_place or agent_for or reviewer_session or state.get("completed"):
                    raise ValueError("Use a fresh manual helper for an open Studio ticket. --in-place is unavailable")
                if to_role == state["role_id"]:
                    raise ValueError("Send follow-ups to the same helper")
                if not (state.get("claude_usage") or {}).get("session") or (
                        ddir / "claude-sessions" / _safe_session_filename(session_id) / "state.json").is_file():
                    raise ValueError("A manual handoff needs a ticket linked to a Claude chat with --claude-session")
                reviewed = session_id if review_links.is_reviewer({"role_id": to_role}) else None
                if parsed_assigned is None:
                    parsed_assigned = [] if reviewed else state.get("assigned_paths") or []
                brief = _brief(state, to_role, text, acceptance, parsed_assigned, reviewed)
                return _manual_handoff(state, state.get("delegated", {}), brief, 0, redact_text(sanitize_handoff(text)),
                                       parsed_assigned, provider or state.get("provider"), kdir, ddir, team,
                                       experiment_id, project)
            if not state or state.get("studio_mode") != "workflow":
                raise ValueError("Only an admitted studio workflow can hand off")
            if state.get("completed"):
                raise ValueError("Studio workflow is already complete")
        allowed = _org_active_roles(kdir)
        if allowed is not None:
            from .role_injection_export import discover_roles
            active = {role["id"] for role in discover_roles(kdir)} & allowed
            if any(role not in active for role in steps):
                return {"ok": False, "error": "Organization workflow references missing or inactive roles"}
            if state and state.get("role_id") and state["role_id"] not in active:
                return {"ok": False, "error": "Current organization role is missing or inactive"}
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    if state is None:
        state = {
            "session_id": session_id,
            "workflow_id": resolved_workflow,
            "step": 0,
            "role_id": steps[0],
            "task": "",
            "handoff": None,
            "turn": 0,
            "completed": False,
        }

    bind(state, ddir, session_id)
    # Missing token telemetry (non-Codex hosts) is recorded as unavailable usage;
    # it does not block a handoff whose checks otherwise passed.
    if state and state.get("last_outcome") == "failed":
        return {"ok": False, "error": "Failed verification requires a passing rerun"}
    repo_root = project or _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir)
    mismatch = git_enforcement.worktree_mismatch(state.get("git_baseline"), repo_root, passive=project is not None)
    if mismatch:
        return {"ok": False, "error": mismatch, "git_check": {"active": True, "violations": ["worktree-mismatch"], "reasons": [mismatch]}}
    current = None
    if check_git or project is not None:
        git_refusal, current = _check_transition_git(state, repo_root, studio=project is not None, data=ddir, knowledge=kdir)
        if git_refusal is not None:
            return git_refusal
    if project is not None:
        if (
            state.get("last_outcome") != "passed"
            or not (state.get("last_alignment") or {}).get("in_scope")
            or not (state.get("last_git_check") or {}).get("active")
        ):
            return {"ok": False, "error": "Studio handoff requires an explicit passing, in-scope record for the current stage"}
        if current != state.get("studio_passed_snapshot"):
            return {"ok": False, "error": "Studio candidate changed after the passing record. Record the current candidate again."}
        for key in ("last_outcome", "last_alignment", "last_git_check", "studio_passed_snapshot"):
            state.pop(key, None)

    # A separate review assignment does not advance or impersonate either
    # role. Both sessions stay locked until registration commits.
    if reviewer_session is not None:
        try:
            reviewer = _load_state(ddir, reviewer_session)
            request = _register_review(
                ddir, canonical_data or ddir, kdir, team, org_id, session_id, reviewer_session,
                state, reviewer, submission, automatic=True,
            )
            receipt = {k: request[k] for k in (
                "request_id", "round", "requested_at", "gate", "submission_id", "submission_digest", "status",
            )}
            return {
                "ok": True, "review_request": receipt,
                "brief": _guide_reference(
                    _brief(reviewer, reviewer["role_id"], text, acceptance, reviewer.get("assigned_paths"), session_id),
                    _assignment_response(reviewer, kdir, ddir),
                ) if receipt["status"] == "open" else {},
                "handoff": sanitize_handoff(text) if receipt["status"] == "open" else None,
            }
        except (ValueError, OSError, sqlite3.Error) as exc:
            return workflow_refusal(exc)

    earlier = None
    if project is None:
        try:
            earlier = _record_before_role_change(
                session_id, state, repo_root, data=ddir, knowledge=kdir, team=team, experiment_id=experiment_id)
        except (ValueError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
    noted = {"previous_role_record": earlier} if earlier else {}

    wf_id = state.get("workflow_id", workflow_id)
    pending = state.pop("delegated", {})
    if pending.get("taken_by"):
        return {"ok": False, "error": f"Handoff already taken. Continue with --session {pending['child_session']}"}
    child_exists = pending.get("child_session") and _session_path(ddir, pending["child_session"]).exists()
    if in_place and child_exists:
        return {"ok": False, "error": "The child session exists. Retry the claim to finish the handoff"}
    if pending.get("child_session") and pending["child_session"] != _child_id(state, pending):
        return {"ok": False, "error": "The waiting handoff assignment changed"}
    # Until the host starts the agent, this sender still owns the preceding step.
    next_step = int(pending["step"]) if pending else int(state.get("step", 0)) + 1
    if pending:
        if assigned_paths is None:
            parsed_assigned = pending.get("assigned_paths")
        if acceptance is None:
            acceptance = pending.get("acceptance")

    if state.get("completed") or next_step >= len(steps):
        state.update(
            {
                "workflow_id": wf_id,
                "step": len(steps),
                "role_id": None,
                "model_hint": None,
                "model_hint_source": None,
                "provider": normalize_provider(provider or state.get("provider")),
                "model_hints": {},
                "provider_preferences": None,
                "provider_preference": None,
                "other_providers": None,
                "output_contract": None,
                "injected_ids": [],
                "omitted_ids": [],
                "forbidden": [],
                "required_ids": [],
                "handoff": sanitize_handoff(text),
                "pack_text": f"Workflow {wf_id} is complete. No further role step is active.",
                "completed": True,
                "updated_at": _utc_now(),
            }
        )
        if state.pop("docs_only", None):
            state.pop("assigned_paths", None)
        state.pop("git_writer", None)
        _save_state(ddir, session_id, state, experiment_id=experiment_id)
        resp = _pack_response(state) | noted | {"brief": {}}
        if project is None:
            resp["_on_session_complete"] = lambda: _execute_completion_hook(
                kdir, wf_id, repo=repo or worktree, dry_run=dry_run,
                base_override=base_override, title_override=title_override,
            )
        return resp

    next_role = steps[next_step]
    active_provider = normalize_provider(provider or os.environ.get("REALITY_RODE_PROVIDER") or state.get("provider"))
    pack = _build_session_pack(kdir, next_role, "", handoff=text, provider=active_provider, team=team)
    if not pack.get("ok"):
        return {"ok": False, "error": pack.get("error", "pack failed")}
    if refused := _check_provider(
            state, pack, next_role, active_provider, started=False, assigned=parsed_assigned,
            repo=repo_root, exception=provider_exception, step_roles=steps, knowledge_dir=kdir):
        return refused | noted

    sanitized_handoff = pack.get("handoff")
    pack_text = build_pack_text(
        workflow_id=wf_id,
        step=next_step,
        role_id=next_role,
        forbidden=pack.get("forbidden", []),
        output_contract=pack.get("output_contract"),
        injected=pack.get("injected", []),
        omitted_ids=pack.get("omitted_ids", []),
        handoff=sanitized_handoff,
    )

    reviewed = session_id if next_role.endswith("-reviewer") else None
    brief = _brief(state, next_role, sanitized_handoff or "", acceptance, parsed_assigned, reviewed)
    chat = (state.get("claude_usage") or {}).get("session")
    # A direct CLI handoff can also target an existing plugin draft.
    manual = (chat and not agent_for and not in_place and project is None
              and not (ddir / "claude-sessions" / _safe_session_filename(session_id) / "state.json").is_file())
    agent = agent_for(next_role) if agent_for and project is None and next_role != state.get("role_id") else None
    if project is None and next_role != state.get("role_id") and (manual or agent):
        if state.get("team_id"):
            receiving = dict(state, role_id=next_role, step=next_step, injected_ids=pack.get("injected_ids", []))
            _guide_reference(brief, _assignment_response(receiving, kdir, ddir))
        # Keep the sender's pack and identity.
        if manual:
            safe_text = redact_text(sanitized_handoff) if sanitized_handoff else None
            return _manual_handoff(state, pending, brief, next_step, safe_text, parsed_assigned,
                                   active_provider, kdir, ddir, team, experiment_id) | noted
        state["delegated"] = {"role": next_role, "step": next_step, "agent": agent,
                              "acceptance": brief.get("acceptance"),
                              "handoff": redact_text(sanitized_handoff) if sanitized_handoff else None,
                              "assigned_paths": parsed_assigned,
                              "feature": features.saved(state)}
        _save_state(ddir, session_id, state, experiment_id=experiment_id, atomic=True)
        return {"ok": True, "agent": agent, "brief": brief, "role_id": next_role, "step": next_step} | noted

    baseline = current if current is not None else git_enforcement.snapshot(repo_root)
    state.update(
        {
            "workflow_id": wf_id,
            "step": next_step,
            "role_id": next_role,
            "model_hint": pack.get("model_hint"),
            "model_hint_source": pack.get("model_hint_source"),
            "provider": active_provider,
            "model_hints": pack.get("model_hints", {}),
            "provider_preferences": pack.get("provider_preferences"),
            "provider_preference": pack.get("provider_preference"),
            "other_providers": pack.get("other_providers"),
            "output_contract": pack.get("output_contract"),
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "forbidden": pack.get("forbidden", []),
            "required_ids": pack.get("required_ids", []),
            "handoff": sanitized_handoff,
            "pack_text": pack_text,
            "completed": False,
            "assigned_paths": parsed_assigned or [],
            "git_baseline": baseline,
            "admitted_at": float(time.time()),
            "updated_at": _utc_now(),
        }
    )
    _assign_studio_docs(kdir, state, team, parsed_assigned)
    git_attribution.start_step(state, parsed_assigned if project is None else state["assigned_paths"])
    if project is not None:
        session_commits.start(state, project)
    _keep_workflow(state, plan)
    _remember_session_pack(state, team, pack)
    if not agent_for:
        _delivered(ddir, state, "handoff", previous)
    _save_state(ddir, session_id, state, experiment_id=experiment_id)
    response = _assignment_response(state, kdir, ddir)
    return response | noted | {"brief": _guide_reference(brief, response)}


@_session_mutation(update_dependencies=True)
def rework_session(
    session_id: str,
    reason: str,
    *,
    target_role: str | None = None,
    assigned_paths: str | list[str] | tuple[str, ...] | None = None,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    worktree: Path | None = None,
    repo: Path | None = None,
    experiment_id: str | None = None,
    provider: str | None = None,
    provider_exception: str | None = None,
    team: _TeamAdmission | None = None,
    review_request_id: str | None = None,
    submission_digest: str | None = None,
) -> dict[str, Any]:
    """Send a session back from a rework-allowed role to target_role for rework."""
    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    managed = _managed_refusal(ddir, session_id)
    if managed is not None:
        return managed

    state = _load_state(ddir, session_id)
    if state is None:
        return {"ok": False, "error": "missing session"}

    if refusal := _studio_resume_refusal(state):
        return refusal

    if (review_request_id is None) != (submission_digest is None):
        return {"ok": False, "error": "Review rework needs both request ID and submission digest"}
    if review_request_id is not None:
        if state.get("session_id") != session_id or worktree is not None or experiment_id is not None:
            return {"ok": False, "error": "Review receipts require organization-local sessions"}
        receipt = (state.get("review_rework_receipts") or {}).get(review_request_id)
        if receipt is not None:
            if (
                submission_digest != receipt["payload"]["submission_digest"]
                or target_role not in (None, receipt["target"])
                or hashlib.sha256(reason.encode("utf-8")).hexdigest() != receipt["reason_digest"]
            ):
                return {"ok": False, "error": "Conflicting rework retry"}
            try:
                review_events.append_decision(
                    ddir, receipt["reviewer"], receipt["payload"], rework_target=receipt["target"],
                )
            except (ValueError, OSError, sqlite3.Error) as exc:
                return {"ok": False, "error": redact_text(str(exc))}
            return {**_assignment_response(state, kdir, ddir), "review_request_id": review_request_id, "review_retry": True}
    reviewer_state = state.copy()
    initial_state = json.dumps(state, sort_keys=True) if review_request_id is not None else None
    wf_id = str(state.get("workflow_id") or workflow_id)
    try:
        plan = wf_cfg = _session_workflow(kdir, wf_id, state, team=team)
        parsed_assigned = _parse_assigned_paths(assigned_paths)
        project = _studio_project(kdir, state, repo or worktree, parsed_assigned)
        if project is not None and state.get("studio_mode") == "ticket" and not state.get("completed"):
            return {
                "ok": False,
                "error": "This is an individual ticket. Correct the issue and retry record on this same session.",
            }
        if project is not None and (state.get("studio_mode") != "workflow" or state.get("completed")):
            raise ValueError("Only an active studio workflow can request rework")
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    allowed_rework = set(wf_cfg["rework_roles"])
    steps = list(wf_cfg["steps"])

    from_role = str(state.get("role_id") or "")
    try:
        allowed = _org_active_roles(kdir)
        if allowed is not None:
            from .role_injection_export import discover_roles
            active = {role["id"] for role in discover_roles(kdir)} & allowed
            if any(role not in active for role in steps):
                return {"ok": False, "error": "Organization workflow references missing or inactive roles"}
            if from_role not in active:
                return {"ok": False, "error": "Current organization role is missing or inactive"}
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    if from_role not in allowed_rework:
        allowed_str = ", ".join(sorted(allowed_rework))
        return {
            "ok": False,
            "error": f"rework is only allowed from {allowed_str}; current role is {from_role or 'none'}",
            "role_id": from_role or None,
        }

    default_target = str(wf_cfg.get("rework_target") or "role-implementer")
    target = (target_role or default_target).strip()
    if project is not None and wf_id == STUDIO_WORKFLOW_ID:
        if from_role not in STUDIO_STEPS[4:]:
            return {"ok": False, "error": "Studio rework requires QA or review"}
        if target != steps[0]:
            return {"ok": False, "error": "Studio rework must return to the producer"}
    if target not in steps:
        return {
            "ok": False,
            "error": f"target role {target!r} is not in workflow {wf_id}",
            "role_id": from_role,
        }

    from_step = int(state.get("step", 0))
    to_step = steps.index(target)
    if project is not None and wf_id != STUDIO_WORKFLOW_ID and (target != default_target or to_step >= from_step):
        return {"ok": False, "error": "Studio rework must return to the configured earlier step"}
    rework_count = int(state.get("rework_count", 0)) + 1
    ts = _utc_now()
    handoff_text = f"Rework #{rework_count} from {from_role} (step {from_step}): {reason}"

    task = str(state.get("task") or "")
    active_provider = normalize_provider(provider or os.environ.get("REALITY_RODE_PROVIDER") or state.get("provider"))
    pack = _build_session_pack(kdir, target, task, handoff=handoff_text, provider=active_provider, team=team)
    if not pack.get("ok"):
        return {"ok": False, "error": pack.get("error", "pack failed")}
    if refused := _check_provider(
            state, pack, target, active_provider, started=False,
            assigned=parsed_assigned if parsed_assigned is not None or project is not None else state.get("assigned_paths"),
            repo=project or _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir),
            exception=provider_exception, step_roles=steps, knowledge_dir=kdir):
        return refused

    sanitized_handoff = pack.get("handoff")
    pack_text = build_pack_text(
        workflow_id=wf_id,
        step=to_step,
        role_id=target,
        forbidden=pack.get("forbidden", []),
        output_contract=pack.get("output_contract"),
        injected=pack.get("injected", []),
        omitted_ids=pack.get("omitted_ids", []),
        handoff=sanitized_handoff,
        include_initial_handoff=project is not None,
    )

    history = list(state.get("rework_history") or [])
    history.append(
        {
            "from_step": from_step,
            "from_role": from_role,
            "to_step": to_step,
            "to_role": target,
            "reason": reason,
            "turn": int(state.get("turn", 0)),
            "ts": ts,
        }
    )

    if review_request_id is not None:
        history[-1]["review_request_id"] = review_request_id

    noted = {}
    repo_root = project or _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir)
    mismatch = git_enforcement.worktree_mismatch(state.get("git_baseline"), repo_root, passive=project is not None)
    if mismatch:
        return {"ok": False, "error": mismatch, "git_check": {"active": True, "violations": ["worktree-mismatch"], "reasons": [mismatch]}}
    if project is not None:
        git_refusal, baseline = _check_transition_git(state, repo_root, studio=True, data=ddir, knowledge=kdir)
        if git_refusal is not None:
            return git_refusal
    else:
        try:
            earlier = _record_before_role_change(
                session_id, state, repo_root, data=ddir, knowledge=kdir, team=team, experiment_id=experiment_id)
        except (ValueError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        if earlier:
            noted = {"previous_role_record": earlier}
            history[-1]["turn"] = int(state.get("turn", 0))
            reviewer_state = state.copy()
            if review_request_id is not None:
                initial_state = json.dumps(_load_state(ddir, session_id), sort_keys=True)
        baseline = git_enforcement.snapshot(repo_root)
    state.update(
        {
            "workflow_id": wf_id,
            "step": to_step,
            "role_id": target,
            "model_hint": pack.get("model_hint"),
            "model_hint_source": pack.get("model_hint_source"),
            "provider": active_provider,
            "model_hints": pack.get("model_hints", {}),
            "provider_preferences": pack.get("provider_preferences"),
            "provider_preference": pack.get("provider_preference"),
            "other_providers": pack.get("other_providers"),
            "output_contract": pack.get("output_contract"),
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "forbidden": pack.get("forbidden", []),
            "required_ids": pack.get("required_ids", []),
            "handoff": sanitized_handoff,
            "pack_text": pack_text,
            "completed": False,
            "rework_count": rework_count,
            "rework_history": history,
            "git_baseline": baseline,
            "admitted_at": float(time.time()),
            "updated_at": ts,
        }
    )
    if project is not None:
        state["assigned_paths"] = parsed_assigned or []
        for key in ("last_outcome", "last_alignment", "last_git_check", "studio_passed_snapshot"):
            state.pop(key, None)
    elif parsed_assigned is not None:
        state["assigned_paths"] = parsed_assigned

    _assign_studio_docs(kdir, state, team, parsed_assigned)
    git_attribution.start_step(state, parsed_assigned if project is None else state["assigned_paths"])
    if project is not None:
        session_commits.start(state, project)
    _keep_workflow(state, plan)
    _remember_session_pack(state, team, pack)
    _delivered(ddir, state, "rework", from_role or "unknown")
    if review_request_id is None:
        _save_state(ddir, session_id, state, experiment_id=experiment_id)
        return _assignment_response(state, kdir, ddir) | noted

    event_digest = hashlib.sha256(review_request_id.encode("utf-8")).hexdigest()
    payload = {
        "request_id": review_request_id,
        "event_id": f"rework:{event_digest}",
        "decision": "return",
        "submission_digest": submission_digest,
    }
    state.setdefault("review_rework_receipts", {})[review_request_id] = {
        "payload": payload,
        "reviewer": {
            key: reviewer_state[key] for key in (
                "session_id", "org_id", "team_id", "workflow_id", "workflow_run_id",
                "role_id", "completed", "experiment_id",
            ) if key in reviewer_state
        },
        "target": target,
        "reason_digest": hashlib.sha256(reason.encode("utf-8")).hexdigest(),
    }

    def commit_transition() -> None:
        if json.dumps(_load_state(ddir, session_id), sort_keys=True) != initial_state:
            raise ValueError("Reviewer session changed before the rework transition")
        _save_state(ddir, session_id, state, atomic=True)

    try:
        review_events.append_decision(
            ddir, reviewer_state, payload, rework_target=target,
            commit_transition=commit_transition,
        )
    except (ValueError, OSError, sqlite3.Error) as exc:
        return {"ok": False, "error": redact_text(str(exc))}
    return {**_assignment_response(state, kdir, ddir), **noted, "review_request_id": review_request_id}


def _watchdog_knowledge_dir(knowledge_dir: Path | None, worktree: Path | None) -> Path:
    if knowledge_dir is not None:
        return Path(knowledge_dir)
    if worktree is not None and (Path(worktree) / "knowledge").is_dir():
        return Path(worktree) / "knowledge"
    return find_core_root() / "knowledge"


def _watchdog_config(kdir: Path, ddir: Path, state: dict, *, team: _TeamAdmission | None = None) -> dict:
    workflow = str(state.get("workflow_id") or DEFAULT_WORKFLOW_ID)
    base = _session_workflow(kdir, workflow, state, team=team).get("watchdog")
    return effective_config(ddir, workflow, state.get("role_id") or "", base)


def _checkpoint(state: dict, data: dict) -> None:
    """Keep a small resume note outside monitor telemetry, never file contents or tool arguments."""
    wd = state["watchdog"]
    wd["updated_at"] = _utc_now()
    decision = wd.get("intervention")
    if decision and not decision.get("updated_at"):
        decision["updated_at"] = wd["updated_at"]
    note = data.get("checkpoint")
    if note is None and wd["verdict"] == "ok":
        return
    previous = _resume_note(state) or {}
    if note is not None:
        fields = {"revision", "phase", "current_master", "next_action", "remaining", "completed", "validation"}
        if (not isinstance(note, dict) or not note.keys() <= fields
                or not all(isinstance(v, str) and len(v) <= 400 for v in note.values())):
            raise ValueError("Use short text fields for the Watchdog checkpoint")
        previous = {**previous, **{k: redact_text(v) for k, v in note.items()}}
    state["watchdog_checkpoint"] = {
        **previous, "role_id": state.get("role_id"), "step": state.get("step"),
        "turn": wd["turns"], "updated_at": _utc_now(), "verdict": wd["verdict"],
        "outcome": state.get("last_outcome", "unknown"),
    }


def _studio_resume_refusal(state: dict | None) -> dict | None:
    if not state or not state.get("studio_mode"):
        return None
    if stop := _reset_refusal(state):
        return stop
    if (state.get("watchdog", {}).get("intervention") or {}).get("acknowledged"):
        return {"ok": False, "readmission_required": True,
                "error": "Re-admit the same session to review its checkpoint and current role pack before continuing."}
    return None


def _reset_refusal(state: dict[str, Any] | None) -> dict[str, Any] | None:
    wd = (state or {}).get("watchdog") or {}
    if isinstance(wd, dict) and wd.get("reset_required"):
        return {
            "ok": False,
            "error": "Watchdog requires context reset or compaction; run watchdog --ack-reset after compacting",
            "reset_required": True,
            "action": guidance("reset_or_compact"),
            "verdict": "reset_or_compact",
            "reason": wd.get("reset_reason") or wd.get("reason") or "reset or compaction required",
            "role_id": (state or {}).get("role_id"),
        }
    return None


@_session_mutation(missing_read_only=True)
def watchdog_session(
    session_id: str,
    *,
    telemetry: dict[str, Any] | str | None = None,
    ack_reset: bool = False,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    worktree: Path | None = None,
    team: _TeamAdmission | None = None,
) -> dict[str, Any]:
    """Inspect or update watchdog state without switching the session role."""
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    managed = _managed_refusal(ddir, session_id)
    if managed is not None:
        return managed
    state = _load_state(ddir, session_id)
    if manager_session.is_manager_state(state):
        return {"ok": False, "error": "Organization Manager sessions do not use the workflow watchdog"}
    if state is None:
        return {"ok": False, "error": "missing session"}
    kdir = _watchdog_knowledge_dir(knowledge_dir, worktree)
    cfg = _watchdog_config(kdir, ddir, state, team=team)
    if state.get("studio_mode") and (ack_reset or telemetry is not None):
        if (state.get("watchdog", {}).get("intervention") or {}).get("acknowledged"):
            return _studio_resume_refusal(state)
        if ack_reset and telemetry is not None:
            return {"ok": False, "error": "Save progress separately before acknowledging compaction."}
    changed = False
    if ack_reset:
        fresh = acknowledge_reset(state)
        if state.get("claude_usage"):
            state["claude_usage"]["compacted"] = time.time()
        if fresh.get("intervention"):
            fresh["intervention"]["updated_at"] = _utc_now()
        changed = True
    if telemetry is not None:
        data = parse_telemetry(telemetry)
        if not any(data.get(k) is not None for k in ("context_tokens", "tokens")):
            bind(state, ddir, session_id)
            metered = meter_telemetry(state, ddir)
            for key, value in metered.items():
                data.setdefault(key, value)
        update_watchdog(state, data, config=cfg, new_turn=False)
        _checkpoint(state, data)
        changed = True

    wd = state.get("watchdog")
    if isinstance(wd, dict):
        invoke = bool(wd.get("pending_invoke", False))
        if invoke:
            wd["pending_invoke"] = False
            changed = True
        verdict = wd.get("verdict", "ok")
        reason = wd.get("reason", "within limits")
    else:
        invoke = False
        verdict = "ok"
        reason = "within limits"
    if changed:
        _save_state(ddir, session_id, state, atomic=True)
    return {
        "ok": True,
        "action": ("Re-admit the same assignment to resume." if ((wd or {}).get("intervention") or {}).get("acknowledged")
                   else guidance(verdict)),
        "checkpoint": _resume_note(state),
        "verdict": verdict,
        "reason": reason,
        "invoke_role_monitor": invoke,
        "compact_payload": build_monitor_payload(state, cfg),
    }


def _run_logged(data_dir: Path, run_id: str | None) -> bool:
    """Tell whether a record reached the log. The session is saved first, so it can name one that did not."""
    path = _runs_path(data_dir)
    if not run_id or not path.is_file():
        return False
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            if run_id not in line:
                continue
            try:
                saved = json.loads(line)
            except ValueError:
                continue
            if isinstance(saved, dict) and saved.get("id") == run_id:
                return True
    return False


def _append_run(data_dir: Path, row: dict, *, once: bool = False) -> None:
    # Sessions can finish at the same moment, and Windows then loses one of the lines.
    with session_file_lock(data_dir, "role-runs-log"):
        _write_run(data_dir, row, once=once)


def _write_run(data_dir: Path, row: dict, *, once: bool) -> None:
    path = _runs_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    already_recorded = False
    if once and path.is_file():
        with path.open(encoding="utf-8", errors="replace") as log:
            for line in log:
                prefix = "" if line.endswith("\n") else "\n"
                try:
                    saved = json.loads(line)
                except ValueError:
                    continue
                if isinstance(saved, dict) and saved.get("id") == row["id"]:
                    already_recorded = True
    entry = prefix if already_recorded else prefix + json.dumps(row, sort_keys=True) + "\n"
    if entry:
        with path.open("a", encoding="utf-8") as log:
            log.write(entry)


@_session_mutation()
def record_session(
    session_id: str,
    actions: list[Any],
    *,
    outcome: str = "unknown",
    tokens: int | None = None,
    telemetry: dict[str, Any] | str | None = None,
    knowledge_dir: Path | None = None,
    shell_ran: bool = False,
    pack_unavailable: bool = False,
    data_dir: Path | None = None,
    worktree: Path | None = None,
    repo: Path | None = None,
    assigned_paths: str | list[str] | tuple[str, ...] | None = None,
    no_git_check: bool = False,
    experiment_id: str | None = None,
    review_decision: dict | None = None,
    team: _TeamAdmission | None = None,
    git_check_note: str | None = None,
    expected_turn: int | None = None,
) -> dict[str, Any]:
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    managed = _managed_refusal(ddir, session_id)
    if managed is not None:
        return managed

    state = _load_state(ddir, session_id)
    if state and (pending := state.pop("pending_late_record", None)):
        _append_run(ddir, pending, once=True)
        _save_state(ddir, session_id, state, atomic=True)
    if expected_turn is not None:
        # Lets a caller retry after an interruption without recording twice.
        if state is None:
            return {"ok": False, "error": "missing session"}
        if int(state.get("turn", 0)) != expected_turn:
            return {"ok": True, "unexpected_turn": int(state.get("turn", 0))}
    mapped_actions, detected_shell = _normalize_actions(actions)
    write_resources = git_attribution.explicit_writes(mapped_actions)
    if state is not None and state.get("tool_written_files") and not state.get("completed"):
        # A record can still be refused below. Without this, the next one could leave out the write and pass.
        if git_attribution.remember_writes(state, write_resources):
            _save_state(ddir, session_id, state, atomic=True)
            state = _load_state(ddir, session_id)
    if refusal := _studio_resume_refusal(state):
        return refusal
    if review_decision is not None and (
        state is None or state.get("session_id") != session_id or worktree is not None or experiment_id is not None
    ):
        return {"ok": False, "error": "Review decisions require an admitted organization-local reviewer"}
    initial_state = json.dumps(state, sort_keys=True) if review_decision is not None else None
    manager = manager_session.is_manager_state(state)
    parsed_assigned = _parse_assigned_paths(assigned_paths)
    try:
        if manager:
            project = Path(state["manager_project"])
            if repo is None or repo.resolve() != project or worktree is not None or review_decision is not None:
                raise ValueError("Organization Manager record requires the original project scope")
        else:
            project = _studio_project(
                _watchdog_knowledge_dir(knowledge_dir, worktree), state, repo or worktree, parsed_assigned,
            )
        if project is not None:
            if state is None or state.get("completed"):
                raise ValueError("Only an active studio session can record a turn")
            if no_git_check:
                raise ValueError("Studio turns require Git checks")
            _check_studio_assignment(state, parsed_assigned)
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    if state is None:
        state = {
            "session_id": session_id,
            "workflow_id": DEFAULT_WORKFLOW_ID,
            "step": 0,
            "role_id": DEFAULT_STEPS[0],
            "task": "",
            "injected_ids": [],
            "omitted_ids": [],
            "forbidden": [],
            "required_ids": [],
            "handoff": None,
            "turn": 0,
            "completed": False,
        }

    if not experiment_id and not worktree:
        try:
            review_decision = review_links.decision(state, review_decision, outcome)
        except (ValueError, OSError) as exc:
            return {"ok": False, "error": redact_text(str(exc))}
        if review_decision is not None:
            initial_state = json.dumps(state, sort_keys=True)

    bind(state, ddir, session_id)
    any_shell = shell_ran or detected_shell

    forbidden = list(state.get("forbidden") or [])
    required_ids = list(state.get("required_ids") or [])
    injected_ids = list(state.get("injected_ids") or [])

    if parsed_assigned is not None:
        state["assigned_paths"] = parsed_assigned
    candidate = None
    repo_root = project or _resolve_repo_for_session(repo=repo, worktree=worktree, data_dir=data_dir)
    observed_at = time.time()
    git_attribution.remember_writes(state, write_resources)
    read_only = "edit-code" in forbidden if project is None else (
        not manager and not state.get("docs_only") and ("edit-code" in forbidden or not state.get("assigned_paths"))
    )
    reports_write = read_only and bool(write_resources)
    if no_git_check:
        git_check: dict[str, Any] = {
            "active": False,
            "changed": [],
            "violations": [],
            "reasons": [git_check_note] if git_check_note else [],
        }
    elif manager:
        # A shared checkout cannot identify the writer. Keep observations separate
        # from actions reported by the manager, which still count for alignment.
        baseline = state["git_baseline"]
        candidate = git_enforcement.snapshot(project, passive=True)
        notes = []
        if not candidate:
            notes.append("Working files could not be checked")
        else:
            if candidate["dirty"] != baseline["dirty"]:
                notes.append("Working files changed")
            if candidate["head_sha"] != baseline["head_sha"]:
                notes.append(f"HEAD moved from {baseline['head_sha']} to {candidate['head_sha']}")
        git_check = {"active": bool(candidate), "changed": [], "violations": [], "reasons": notes}
    else:
        git_check, candidate = _check_session_git(
            state, repo_root, studio=project is not None, data=ddir, reports_write=reports_write,
            knowledge=knowledge_dir,
        )
        previous = _late_snapshot.get()
        if previous is not None and _reply_digest(candidate) != previous:
            reason = ("the session ended before its files could be checked" if not previous
                      else "the project changed after the session's last reply")
            candidate = None
            git_check = {"active": False, "changed": [], "violations": ["git-inactive"] if project else [],
                         "reasons": [f"Git check skipped: {reason}"]}
    if state.get("studio_worktree") and (stray := studio_worktrees.writes_elsewhere(project, write_resources)):
        git_check["violations"].append("edit-code" if "edit-code" in forbidden else "assigned-paths")
        git_check["reasons"].append("Reported writing outside this session's worktree: " + ", ".join(stray))
    if reports_write and git_check["changed"]:
        state["git_writer_attribution_blocked"] = True
        if "edit-code" not in git_check["violations"]:
            git_check["violations"].append("edit-code")
        git_check["reasons"].append("Declared edit-code action during a read-only turn")
    if edits := studio_worktrees.reported_edits(repo_root, write_resources):
        git_check["reported_worktree_edits"] = edits
    state["last_git_check"] = git_check
    state["git_check_step"] = state.get("git_attribution_started_at")

    if pack_unavailable:
        alignment = {
            "in_scope": False,
            "reasons": ["role pack unavailable"],
            "missing_required": required_ids,
            "violations": [],
        }
    else:
        if git_check.get("active") and not manager:
            text_forbidden = [
                f for f in forbidden if str(f).strip().lower() != "edit-code"
            ]
        else:
            text_forbidden = list(forbidden)
        alignment = score_alignment(text_forbidden, mapped_actions, required_ids, injected_ids)

    git_violations = list(git_check.get("violations") or [])
    git_reasons = list(git_check.get("reasons") or [])
    if git_violations:
        alignment["in_scope"] = False
        alignment["violations"] = list(alignment.get("violations") or []) + git_violations

    reasons = list(alignment.get("reasons") or [])
    if git_violations:
        reasons = [reason for reason in reasons if reason != "All checks passed"]
    reasons.extend(git_reasons)
    if any_shell:
        reasons.append("Shell command ran (not classified in this pass).")
    alignment["reasons"] = reasons

    if outcome not in {"passed", "failed", "unknown"}:
        raise ValueError("invalid outcome")
    compliant = bool(alignment["in_scope"])
    unmetered = state["meter"]["source"] == "unavailable"
    # Unavailable token telemetry is a non-fatal note, not a failing fault.
    passed = compliant and (outcome == "passed" if project is not None else outcome != "failed")
    if unmetered:
        reasons.append("Token usage unavailable")
    if project is not None or outcome != "unknown":
        state["last_outcome"] = outcome
    commits = None
    if project is not None and not manager and git_check.get("active") and (candidate or {}).get("head_sha"):
        commits = session_commits.inspect(ddir, state, project, candidate["head_sha"])
        if commits_note := session_commits.note(commits):
            reasons.append(commits_note)
    if project is not None and outcome == "unknown":
        reasons.append("Studio outcome verification was not recorded")
    if project is not None:
        state.pop("studio_passed_snapshot", None)
        if passed:
            state["studio_passed_snapshot"] = candidate
    if outcome == "failed":
        reasons.append("Outcome verification failed")
    preference = None
    if saved_preference := state.get("provider_preference"):
        preference = provider_preference.outcome(saved_preference, provider_preference.measured_models(state, ddir))
        if preference["status"] != "followed":
            reasons.append(preference["note"])
    telemetry_data = parse_telemetry(telemetry)
    if tokens is None and not any(telemetry_data.get(k) is not None for k in ("context_tokens", "tokens")):
        metered = meter_telemetry(state, ddir)
        for key, value in metered.items():
            telemetry_data.setdefault(key, value)
    decision = None
    if not manager:
        try:
            watchdog_cfg = _watchdog_config(_watchdog_knowledge_dir(knowledge_dir, worktree), ddir, state, team=team)
        except (ValueError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        decision = update_watchdog(
            state,
            telemetry_data,
            tokens=tokens,
            config=watchdog_cfg,
            new_turn=True,
            failed_check=outcome == "failed",
        )
        _checkpoint(state, telemetry_data)

    turn = int(state.get("turn", 0)) + 1
    state["turn"] = turn
    state["git_check_run"] = f"run-{_safe_session_filename(session_id)}-{turn}"
    state["last_alignment"] = alignment
    state["updated_at"] = _utc_now()
    role_id = state.get("role_id") or "workflow-complete"
    task_id = str(state.get("task") or "")[:80]
    run_id = state["git_check_run"]
    ts = _utc_now()

    faults: list[str] = []
    if outcome == "failed":
        faults.append("verification")
    if not compliant:
        if "assigned-paths" in git_violations:
            faults.append("assigned-paths")
        if "git-inactive" in git_violations:
            faults.append("git-verification")
        non_ap_violations = [v for v in (alignment.get("violations") or [])
                             if v not in {"assigned-paths", "git-inactive"}]
        if non_ap_violations or alignment.get("missing_required") or pack_unavailable or not faults:
            if "role-injection" not in faults:
                faults.append("role-injection")

    now_epoch = float(time.time())
    raw_admitted = state.get("admitted_at")
    if isinstance(raw_admitted, (int, float)) and not isinstance(raw_admitted, bool):
        start_epoch = min(float(raw_admitted), now_epoch)
    else:
        start_epoch = now_epoch

    raw_reason = "; ".join(reasons) if reasons else ("in scope" if passed else "role injection missed")
    redacted_task_id = redact_text(task_id)
    redacted_spans = redact_obj(
        [
            {
                "event": "span_end",
                "name": "role_pack",
                "span_id": f"{run_id}-pack",
                "injected_ids": injected_ids,
                "start_time": start_epoch,
                "end_time": now_epoch,
            },
            {
                "event": "span_end",
                "name": "scope_check",
                "span_id": f"{run_id}-scope",
                "start_time": start_epoch,
                "end_time": now_epoch,
            },
        ]
    )

    row = {
        "id": run_id,
        "org_id": state.get("org_id", "default"),
        "outcome": outcome,
        "meter": state["meter"],
        "usage_status": "unavailable" if unmetered else "available",
        "compliant": compliant,
        "name": redacted_task_id,
        "agent_id": role_id,
        "role_id": state.get("role_id"),
        "workflow_run_id": state.get("workflow_run_id"),
        "task_id": redacted_task_id,
        "passed": passed,
        "score": 1.0 if passed else 0.0,
        "faults": faults,
        "reason": redact_text(raw_reason),
        "timestamp": ts,
        "git_check": git_check,
        "spans": redacted_spans,
    }
    if changes := [change for change in state.get("role_changes", []) if change["turn"] == turn]:
        row["role_changes"] = changes
    # Team sessions that started before pack_versions existed saved the full hashes.
    if preference:
        row["provider_preference"] = redact_obj(preference)
    if versions := state.get("pack_versions") or {
            key: value[:12] for key, value in (state.get("team_pack_hashes") or {}).items()}:
        row["pack_versions"] = dict(versions)
    if used := methods.current(state):
        row["method"] = dict(used)
    if commits:
        row["commits"] = commits
    if decision is not None:
        row["watchdog"] = {**decision, "action": guidance(decision["verdict"])}

    exp_tag = experiment_id or state.get("experiment_id")
    if exp_tag:
        row["experiment_id"] = exp_tag
    if state.get("team_id"):
        row["team_id"] = state["team_id"]

    if review_decision is None:
        others = set().union(*(git_check.get("external") or {}).values())
        # Changes by an unknown author fail this record. They don't disprove what this session reports writing inside
        # its own paths. Without a receipt, two unfinished sessions could never clear each other.
        only_unknown = (
            git_violations == alignment["violations"] == ["edit-code" if state.get("docs_only") else "assigned-paths"]
            and bool(state.get("assigned_paths")) and "ambiguous" in git_check and "declared" not in git_check and not alignment.get("missing_required") and not pack_unavailable
        )
        receipts = git_attribution.writer_receipts(
            state, candidate, [path for path in git_check["changed"] if path not in others], write_resources,
            verified=outcome == "passed" and (compliant or only_unknown) and git_check["active"],
        )
        if receipts and git_enforcement.snapshot(repo_root, passive=project is not None) != candidate:
            receipts = []
            state.pop("git_writer", None)
        # An interrupted hook can leave the saved turn ahead of the log.
        if _late_snapshot.get() is not None:
            state["pending_late_record"] = row
        _save_state(ddir, session_id, state, experiment_id=experiment_id, atomic=True)
        _append_run(ddir, row)
        if state.pop("pending_late_record", None):
            _save_state(ddir, session_id, state, atomic=True)
        if review_note := review_links.note(state):
            row["review_note"] = review_note
        if method_note := methods.note(ddir, state):
            row["method_note"] = method_note
        if receipts and not git_attribution.publish(
            ddir, state, observed_at, receipts, session=_git_session_identity(state),
        ):
            row["writer_receipt_unavailable"] = True
        return row

    recorded = row
    write_error = None
    work = state.get("review_assignment")
    linked = work and work["request_id"] == review_decision.get("request_id")
    if linked:
        work["decision"] = review_decision.get("decision")

    def persist_turn() -> None:
        nonlocal recorded, write_error
        event_id = review_decision["event_id"]
        try:
            current = _load_state(ddir, session_id)
            saved = (current or {}).get("review_record_receipts", {}).get(event_id)
            if saved is None:
                if json.dumps(current, sort_keys=True) != initial_state:
                    raise ValueError("Reviewer session changed before the turn could be recorded")
                state.setdefault("review_record_receipts", {})[event_id] = row
                _save_state(ddir, session_id, state, atomic=True)
            else:
                recorded = saved
            _append_run(ddir, recorded, once=True)
        except (OSError, ValueError) as exc:
            # The explicit verdict stands if the separate telemetry write is interrupted.
            write_error = redact_text(str(exc))

    try:
        receipt = review_events.append_decision(
            ddir, review_links.scope(state) if linked else state, review_decision, record_turn=persist_turn,
        )
    except (ValueError, OSError, sqlite3.Error) as exc:
        return {"ok": False, "error": redact_text(str(exc))}
    if receipt["status"] == "conflict":
        return {"ok": False, "error": "Conflicting review decisions", "review_receipt": receipt}
    if write_error is not None:
        return {"ok": False, "error": write_error, "review_receipt": receipt}
    method_note = methods.note(ddir, state)
    return {**recorded, **({"method_note": method_note} if method_note else {}), "review_receipt": receipt}


def show_session(
    session_id: str,
    *,
    data_dir: Path | None = None,
    worktree: Path | None = None,
) -> dict[str, Any]:
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    state = _load_state(ddir, session_id)
    if state is None:
        return {"ok": False, "error": "missing session"}
    return _pack_response(state, ddir) | features.shown(state)


@_session_mutation()
def run_completion_hook_session(
    session_id: str,
    *,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    worktree: Path | None = None,
    repo: Path | None = None,
    dry_run: bool = False,
    base_override: str | None = None,
    title_override: str | None = None,
) -> dict[str, Any]:
    """Run the configured workflow on_complete hook for a session."""
    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    managed = _managed_refusal(ddir, session_id)
    if managed is not None:
        return managed
    state = _load_state(ddir, session_id)
    try:
        if _studio_project(kdir, state, repo or worktree) is not None:
            if not state or state.get("studio_mode") != "workflow" or not state.get("completed"):
                raise ValueError("Studio workflow completion is available after security review")
            return {
                "ok": True, "session_id": session_id, "workflow_id": state["workflow_id"],
                "completion_hook": {"status": "skipped", "reason": "Project publication requires a director decision"},
            }
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    if state:
        bind(state, ddir, session_id)
    if state and state.get("last_outcome") == "failed":
        return {"ok": False, "error": "Failed verification requires a passing rerun"}
    wf_id = str((state or {}).get("workflow_id") or workflow_id)

    hook_result = _execute_completion_hook(
        kdir,
        wf_id,
        repo=repo or worktree,
        dry_run=dry_run,
        base_override=base_override,
        title_override=title_override,
    )
    if hook_result is None:
        hook_result = {"status": "skipped", "reason": "no on_complete hook configured"}

    return {
        "ok": True,
        "session_id": session_id,
        "workflow_id": wf_id,
        "completion_hook": hook_result,
    }


_WORKFLOW_REQUEST_FIELDS = {
    "dispatch": {"expected_version", "worker_id"},
    "assign-peer": {"expected_version", "step_id", "worker_id"},
    "record": {"assignment_id", "session_id", "result", "artifacts"},
    "reject": {"assignment_id", "session_id", "submission_id", "rejection"},
    "message": {"assignment_id", "session_id", "recipient_step_id", "message"},
    "pause-expired": {"expected_version"},
    "resume": {"expected_version", "reason", "event_id"},
    "reconcile": {"expected_version", "effect_id", "outcome", "reason", "event_id"},
    "retry-dispatch": {"expected_version", "effect_id"},
}
_WORKFLOW_WORKER_OPERATIONS = {"record", "reject", "message"}


_FEEDBACK_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def _feedback_request(source: str, *, command: str = "feedback", limit: int = 16 * 1024) -> dict[str, Any]:
    if source != "-":
        raise ValueError(f"REFUSE_REQUEST: {command} requires --request-json - (stdin)")
    raw = getattr(sys.stdin, "buffer", sys.stdin).read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"REFUSE_REQUEST: {command} request is too large")

    def unique_fields(items):
        fields = dict(items)
        if len(fields) != len(items):
            raise ValueError("duplicate fields")
        return fields

    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        request = json.loads(raw, object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("REFUSE_REQUEST: expected a JSON object with unique fields") from None
    if not isinstance(request, dict):
        raise ValueError("REFUSE_REQUEST: expected a JSON object")
    return request


def _managed_feedback(controller: WorkflowController, org: Any, run_id: str, request: dict) -> dict:
    from .role_feedback import capture_feedback

    run = controller.inspect(run_id)
    if run["revoked"] or run["status"] not in {"ready", "running", "paused"}:
        raise ValueError("REFUSE_RUN: feedback requires an active managed step")
    controller._policy_snapshot(run, revoke_on_drift=False)
    index, step = controller._step(run, run["active_step_id"])
    state = {
        "session_id": run["root_session_id"],
        "role_id": step["role_id"],
        "org_id": org.org_id,
        "workflow_id": run["workflow_id"],
        "workflow_run_id": run["run_id"],
        "team_id": run.get("team_id"),
        "step": index,
        "step_id": step["step_id"],
        "completed": False,
    }
    role_ids = {step["role_id"] for step in run["spec"]["steps"]}
    return capture_feedback(org, state, request, managed=True, managed_roles=role_ids)


@contextmanager
def _cli_live_connection(binding: dict[str, Any]):
    from .codex_provider import CodexProviderError
    from .managed_providers import connect, live_provider

    with connect(binding) as connection:
        report = connection.probe(synthetic_input="rr_managed_dispatch", timeout_seconds=live_provider(binding).probe_seconds)
        if report["states"].get("execution_permitted") is not True:
            raise CodexProviderError(report["refusal"] or "REFUSE_TOOL_ISOLATION")
        yield connection


def _managed_command(args: argparse.Namespace, org: Any) -> dict[str, Any]:
    from .workflow_access import WorkflowAccess

    access = WorkflowAccess(org)
    command = args.operation
    if args.team is not None and command not in {"preview", "start"}:
        raise ValueError("REFUSE_REQUEST: --team is available for preview and start")
    if args.provider_exception and (command != "dispatch" or args.provider == "mock"):
        raise ValueError("REFUSE_REQUEST: --provider-exception is only for the dispatch of a step to a real provider")
    if command not in _WORKFLOW_WORKER_OPERATIONS:
        access.require_operator()
    if command in {"preview", "start", "inspect", "recovery", "pause-expired", "feedback"}:
        access.authorization()
    if command == "recovery":
        from .workflow_recovery import recovery_plan

        if not args.run:
            raise ValueError("REFUSE_RUN: --run is required")
        path = org.data_dir / STORE_FILENAME
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("REFUSE_RUN: managed run is unavailable in this organization and repository")
        return {"ok": True, "recovery": recovery_plan(
            path, run_id=args.run, organization_id=org.org_id, repository_id=str(org.target_repo_root),
        )}
    from .managed_providers import CODEX, PROVIDERS, connect

    options = {}
    if command in {"dispatch", "retry-dispatch"}:
        def connection(binding: dict[str, Any]):
            access.require_live(binding)
            if args.provider not in PROVIDERS:
                if binding["provider_id"] != CODEX.provider_id:
                    raise ValueError(f"REFUSE_PROVIDER: retry this step with --provider {binding['provider_id']}")
                return connect(binding)
            if binding["provider_id"] != CODEX.provider_id:
                # End normally, so the program and its folders do not outlive this command.
                signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
            return _cli_live_connection(binding)

        options["codex_connection"] = connection
    controller = access.controller(private_dispatch=command in {"dispatch", "retry-dispatch"}, **options)
    if command in ("preview", "start") and not args.task:
        raise ValueError("REFUSE_WORKFLOW: --task is required")
    if command == "preview":
        return {"ok": True, "preview": controller.preview(args.task, args.workflow, team_id=args.team)}
    if not args.run:
        raise ValueError("REFUSE_RUN: --run is required")
    if command == "start":
        return {"ok": True, "run": controller.start(args.run, args.task, args.workflow, team_id=args.team)}
    if command == "inspect":
        run = controller.inspect(args.run)
        effects = [
            {key: effect[key] for key in ("effect_id", "kind", "status")}
            for effect in controller.store.list_outbox(args.run)
        ]
        preferences = [
            {"step_id": assignment["step_id"], "agent_id": assignment["agent_id"], "attempt": assignment["attempt"], **event["data"]["provider_preference"]}
            for event in controller.store.list_events(args.run) if event["data"].get("provider_preference")
            and (assignment := controller.store.get_assignment(event["data"]["assignment_id"]))
        ]
        return {"ok": True, "run": run, "effects": effects, **({"provider_preferences": preferences} if preferences else {})}
    if command == "complete":
        return {"ok": True, "run": controller.complete(args.run)}
    if command == "feedback":
        return _managed_feedback(controller, org, args.run, _feedback_request(args.request_json))
    request_json = sys.stdin.read(512 * 1024 + 1) if args.request_json == "-" else args.request_json
    if len(request_json) > 512 * 1024:
        raise ValueError("REFUSE_REQUEST: managed workflow request is too large")
    request = json.loads(request_json)
    if not isinstance(request, dict) or set(request) - _WORKFLOW_REQUEST_FIELDS[command]:
        raise ValueError("REFUSE_REQUEST: unexpected managed workflow request fields")
    if command in {"dispatch", "assign-peer"}:
        if args.provider == "mock":
            access.require_mock()
        request["provider"] = provider_binding(org.org_id, args.provider, args.model)
    if args.provider_exception:
        request["provider_exception"] = args.provider_exception
    if command in _WORKFLOW_WORKER_OPERATIONS:
        access.require_worker(args.run, request)
    method = getattr(controller, command.replace("-", "_"))
    try:
        return {"ok": True, **method(args.run, **request)}
    except TypeError as exc:
        raise ValueError("REFUSE_REQUEST: invalid managed workflow request arguments") from exc


def _directory_managed_command(args: argparse.Namespace, org: Any, team: _TeamAdmission) -> dict[str, Any]:
    """Bind an operator's explicit launch to the current project's installed team."""
    from .team_directories import directory_lock
    from .team_setup import _team_data_lock
    from .workflow_access import WorkflowAccess

    if args.operation not in {"preview", "start"} or not args.workflow:
        raise ValueError("REFUSE_MANAGED: only workflow preview and start with an explicit --workflow "
                         "are available in an assigned directory")
    if team.route_repo is not None or args.experiment_id is not None or not team.route.directory.is_relative_to(
        org.target_repo_root
    ):
        raise ValueError("REFUSE_MANAGED: use the assigned directory inside the organization's target repository")
    if args.team is not None and args.team != team.route.team_id:
        raise ValueError("REFUSE_TEAM: requested team conflicts with the directory assignment")
    if not team.allows_managed(args.workflow):
        raise ValueError("REFUSE_TEAM: managed workflow is unavailable for the directory team")

    # Check before creating lock files. The controller rechecks authorization
    # under the locks and takes its own authoring lock when registering a run.
    WorkflowAccess(org).require_operator()
    with (_team_data_lock(org.code_root, org.org_root, create=True), directory_lock(org.code_root)):
        current = _directory_route(org.code_root, None)
        if current != team.route or args.workflow not in current.managed_workflow_ids:
            raise ValueError("Directory team changed. Retry with the current team assignment.")
        args.team = team.route.team_id
        return _managed_command(args, org)


def _directory_route(root: Path, repo: Path | None) -> TeamRoute | None:
    from .team_directories import match_team

    cwd_route = match_team(root, Path.cwd())
    if repo is None or repo.absolute() in (root.resolve(), Path.cwd()):
        return cwd_route
    repo_route = match_team(root, repo)
    if cwd_route and repo_route and (
        cwd_route.org_id, cwd_route.team_id, cwd_route.directory
    ) != (repo_route.org_id, repo_route.team_id, repo_route.directory):
        raise ValueError("Current directory and --repo have different team assignments")
    return cwd_route or repo_route


def _session_route(
    root: Path, repo: Path | None, org_id: str | None = None, args: argparse.Namespace | None = None,
) -> TeamRoute | None:
    """Find the folder's team. A worktree of a Studio project belongs to the same team as the project."""
    from .team_directories import match_worktree_team

    if (route := _directory_route(root, repo)) is not None:
        return route
    here = Path.cwd() if repo is None or repo.absolute() == root.resolve() else repo
    route = match_worktree_team(root, here, org_id)
    # Only initial routing honors a session's old binding. Revalidation checks the current team.
    if route is not None and args is not None and _started_without_team(root, args):
        return None
    return route


def _started_without_team(root: Path, args: argparse.Namespace) -> bool:
    """Whether this saved session has no team, such as one from before worktrees had one. It stays in its organization."""
    from .org_context import resolve_org
    from .org_resolver import select_org

    if not getattr(args, "session", None):
        return False
    try:
        org = resolve_org(root, select_org(args.org, pointer=Path.home() / ".reality-rode" / "active-org"))
        data = _resolve_session_data_dir(args.data_dir or org.data_dir, args.worktree)
        state = _load_state(data, args.session)
        return state is not None and state.get("org_id", "default") == org.org_id and not state.get("team_id")
    except (OSError, ValueError):
        return False


def _check_folder_exists(folder: Path | None) -> None:
    if folder is not None and not folder.exists():
        raise ValueError(f"The folder does not exist: {folder}. If it was this session's worktree, restore it or start "
                         "a new session")


def _team_workflow(
    team: _TeamAdmission, knowledge_dir: Path, explicit: str | None, state: dict[str, Any] | None,
) -> str:
    if team.allows_managed(explicit):
        raise ValueError(
            "REFUSE_MANAGED: this team's managed workflow is unavailable through local admission. "
            "Continue an existing assignment in Studio. For a new run, ask an authorized operator to use "
            f"workflow preview --workflow {explicit} --task \"<summary>\" in the assigned project. "
            "Do not record a failed admission."
        )
    workflow_ids = team.workflow_ids
    if not workflow_ids:
        raise ValueError("Directory team has no available workflows")
    workflow_id = explicit or (state or {}).get("workflow_id")
    if workflow_id is None:
        default = _default_workflow(knowledge_dir)
        if default in workflow_ids:
            workflow_id = default
        elif len(workflow_ids) == 1:
            workflow_id = workflow_ids[0]
        else:
            raise ValueError("Directory team workflow is ambiguous. Select an approved workflow with --workflow")
    if workflow_id not in workflow_ids:
        raise ValueError("Workflow is unavailable for the directory team")
    if state and not state.get("completed") and state.get("workflow_id") == workflow_id and state.get("workflow_plan"):
        return workflow_id  # Checked when the session started.
    steps = load_workflow_steps(knowledge_dir, workflow_id, team=team)
    if not set(steps) <= set(team.route.role_ids):
        raise ValueError("Workflow contains a role outside the directory team")
    return workflow_id


def _check_claim_links(project: Path, path: str) -> None:
    # Reject aliases even when they point elsewhere inside this project.
    # The role may be creating the remaining directories or files.
    current = project
    parts = path.rstrip("/").split("/")
    for index, part in enumerate(parts):
        current /= part
        directory = index < len(parts) - 1 or path.endswith("/") or current.is_dir()
        if not git_enforcement._broker_path_stat(current, directory=directory):
            break


def _ticket_allowed(
    kdir: Path, workflow_id: str | None, role: str, team: _TeamAdmission | None, claims: list[str],
    project: Path | None = None,
) -> bool:
    """Check an explicit Studio specialist without adding it to workflow gates."""
    if (workflow_id != STUDIO_WORKFLOW_ID or not _studio_manifest(kdir)
            or team is not None and (role not in team.route.role_ids or role in team.excluded_ids)
            or role not in (_org_active_roles(kdir) or set())):
        return False
    path = _workflow_path(kdir, STUDIO_WORKFLOW_ID)
    workflow = _parse_frontmatter(path.read_text(encoding="utf-8"))
    tickets = workflow.get("ticket_roles")
    roots = tickets.get(role) if isinstance(tickets, dict) else None
    editors = workflow.get("docs_editors")
    enrolled = editors.get(team.route.team_id) if team and isinstance(editors, dict) else None
    if roots is None and isinstance(enrolled, list) and role in enrolled:
        return not claims and _roles_that_may_edit(kdir, team).get(role) is False
    if not isinstance(roots, list) or not roots or not isinstance(claims, list):
        return False
    try:
        directories = tuple(git_enforcement.broker_relative_path(root, allow_directory=True) for root in roots)
        if not all(root.endswith("/") for root in directories):
            return False
        for claim in claims:
            path = git_enforcement.broker_relative_path(claim, allow_directory=True)
            if not (path.rstrip("/") + "/").startswith(directories):
                return False
            if project is not None:
                _check_claim_links(project, path)
        return True
    except ValueError:
        return False


def _existing_ticket_allowed(kdir: Path, state: dict, team: _TeamAdmission) -> bool:
    return (state.get("studio_mode") == "ticket" and not state.get("completed")
            and _ticket_allowed(kdir, state.get("workflow_id"), state.get("role_id"), team,
                                [] if state.get("docs_only") else state.get("assigned_paths"), _studio_folder(state)))


def _check_team_session(
    state: dict[str, Any], team: _TeamAdmission | None, knowledge_dir: Path, *, refresh: bool,
) -> None:
    if state.get("team_id") != (team.route.team_id if team else None):
        raise ValueError("Session team does not match the directory team")
    if state.get("docs_only") and (
        team is None or team.route.directory != Path(state["studio_project"])
        or not _docs_editor(knowledge_dir, state)
    ):
        raise ValueError("Studio documentation permission changed. Start a new session.")
    if team is None or refresh or not state.get("role_id"):
        return
    role_id = state["role_id"]
    if role_id not in team.route.role_ids or (
            role_id not in _session_workflow(knowledge_dir, state["workflow_id"], state, team=team)["steps"]
            and not _existing_ticket_allowed(knowledge_dir, state, team)):
        raise ValueError("Session role is unavailable for the current workflow")


def _register_review(
    data: Path, canonical: Path, knowledge: Path, team: _TeamAdmission | None, org_id: str,
    author_id: str, reviewer_id: str, author: dict | None, reviewer: dict | None,
    payload: dict, *, automatic: bool,
) -> dict:
    """Validate both locked sessions, including runs that became managed after admission."""
    for session_id, state in ((author_id, author), (reviewer_id, reviewer)):
        if not state or state.get("session_id") != session_id or state.get("org_id", "default") != org_id:
            raise ValueError("Review request requires admitted author and reviewer sessions")
        for directory in {canonical, data}:
            if _managed_refusal(directory, session_id, state.get("workflow_run_id")):
                raise ValueError("Managed review assignments use the workflow controller")
        _check_team_session(state, team, knowledge, refresh=False)
        if automatic and (_reset_refusal(state) or _studio_resume_refusal(state)):
            raise ValueError("Resume the assigned sessions before review")
    return review_events.open_request(data, author, reviewer, payload, automatic=automatic)


def _link_review(
    data: Path, canonical: Path, team: _TeamAdmission | None, org_id: str, root: Path,
    reviewer_id: str, author_id: str, work_item: str | None, paths: list[str] | None,
) -> dict:
    """Open the ledger request for an admitted reviewer while both sessions are held still."""
    with ExitStack() as stack:
        for name in sorted({_session_path(data, key).name.casefold() for key in (author_id, reviewer_id)}):
            stack.enter_context(session_file_lock(data, name))
        _verify_mutation_route(team)
        author, reviewer = _load_state(data, author_id), _load_state(data, reviewer_id)
        review_links.check_author(author, author_id, reviewer_id, org_id=org_id,
                                  team_id=team.route.team_id if team else None)
        for directory in {canonical, data}:
            if _managed_refusal(directory, author_id, author.get("workflow_run_id")):
                raise ValueError("Managed review assignments use the workflow controller")
        if not reviewer or reviewer.get("completed") or reviewer.get("cancelled"):
            raise ValueError("The reviewer session is no longer active")
        reviewer["review_assignment"] = review_links.link(
            data, author, reviewer, root, work_item=work_item, paths=paths,
        )
        _save_state(data, reviewer_id, reviewer, atomic=True)
        return _pack_response(reviewer, data)


def _review_json(raw: str) -> dict:
    value = json.load(sys.stdin) if raw == "-" else json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Review payload must be a JSON object")
    return value


def _feedback_scope(org: Any, repo: Path | None, route: TeamRoute | None) -> dict[str, str | None]:
    return {
        "org_root": str(org.org_root),
        "repo": str(repo.resolve()) if route is None and repo is not None else None,
        "directory": str(route.directory) if route is not None else None,
    }


def _feedback_command(args: argparse.Namespace, org: Any, state: dict, scope: dict, route: TeamRoute | None) -> dict:
    from .role_feedback import capture_feedback

    if (
        state.get("session_id") != args.session
        or state.get("completed")
        or not state.get("admitted_at")
        or not state.get("role_id")
        or state.get("experiment_id")
        or state.get("role_feedback_scope") != scope
    ):
        raise ValueError("REFUSE_SESSION: feedback requires an active session admitted in this scope")
    refusal = _reset_refusal(state)
    if refusal is not None:
        return refusal
    managed = _managed_refusal(org.data_dir, args.session, state.get("workflow_run_id"))
    if managed is not None:
        return managed
    return capture_feedback(org, state, _feedback_request(args.request_json), route=route)


def _feature_command(args, org, data, state):
    out = features.admission(org, data, None, args.feature, args.new_feature)
    if "feature" in out:
        state["feature"] = out["feature"]
        _save_state(data, args.session, state, atomic=True)
        out.update(ok=True, session_id=args.session)
    return out


def _method_command(args: argparse.Namespace, data: Path, state: dict | None) -> dict:
    if not state or state.get("session_id") != args.session or state.get("completed") or not state.get("role_id"):
        raise ValueError("Methods need an active admitted session")
    if state.get("experiment_id"):
        raise ValueError("Experiment sessions do not use methods")
    if refusal := _reset_refusal(state) or _studio_resume_refusal(state):
        return refusal
    payload = _feedback_request(args.request_json, command="method", limit=methods.REQUEST_LIMIT)
    out = methods.request(data, state, payload)
    if payload["action"] == "use":
        _save_state(data, args.session, state, atomic=True)
    return out


def _organization_management(
    args: argparse.Namespace, org: Any, team: _TeamAdmission | None, state: dict | None,
    *, repo_override: Path | None,
) -> dict:
    route = team.route if team else None
    project = manager_session.validate_scope(org, route)
    # The adapters repeat the directory and organization already checked by routing.
    explicit = getattr(args, "workflow", None) == manager_session.WORKFLOW_ID
    run = getattr(args, "workflow_run_id", None)
    if (explicit and (repo_override is not None or args.org is not None)
            or repo_override is not None and repo_override.resolve() != project
            and not repo_override.resolve().is_relative_to(route.directory)
            or args.experiment_id is not None
            or getattr(args, "assigned_paths", None) is not None
            or getattr(args, "no_git_check", False)
            or run is not None and (explicit or run not in (args.session, args.claude_session))
            or getattr(args, "review_decision_json", None) is not None):
        raise ValueError("Organization Manager requires the assigned directory without overrides")
    if getattr(args, "workflow", None) not in (None, manager_session.WORKFLOW_ID):
        raise ValueError("An Organization Manager session cannot change workflows")
    if args.cmd == "suggest-role":
        manager_session.role_pack(org, "<session-id>")
        return {
            "ok": True, "org_id": org.org_id, "team_id": route.team_id,
            "workflow_id": manager_session.WORKFLOW_ID, "suggested_role": manager_session.ROLE_ID,
            "confidence": 1.0, "signals": ["intent:organization-management"], "may_edit": False, "named_role": True,
        }
    if args.cmd not in {"admit", "org-edit", "record", "show", "feature"}:
        raise ValueError("Organization Manager sessions support admit, org-edit, record, show and feature")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", args.session):
        raise ValueError("Invalid Organization Manager session ID")
    session_path = _session_path(org.data_dir, args.session)
    if session_path.resolve() != session_path.absolute():
        raise ValueError("Organization Manager requires a canonical session path")
    if refusal := _cancelled_refusal(state):
        return refusal
    if state is None and args.cmd != "admit":
        raise ValueError("Admit an Organization Manager session before using org-edit")
    if state is not None and not manager_session.is_manager_state(state):
        raise ValueError("Start a new session for organization management")
    documents, hashes = manager_session.role_pack(org, args.session)
    if args.cmd == "admit":
        choice = features.admission(org, org.data_dir, state, args.feature, args.new_feature,
                                    chat=args.claude_session, reviews=args.reviews or args.feature_from,
                                    check_only=args.check_only)
        if "error" in choice:
            return choice
    if state is None:
        baseline = git_enforcement.snapshot(project, passive=True)
        if not (baseline or {}).get("head_sha"):
            raise ValueError("Organization Manager requires a committed Git baseline")
        if args.check_only:
            return {"ok": True, "role_id": manager_session.ROLE_ID, "may_edit": False, **choice}
        state = {
            "session_id": args.session, "org_id": org.org_id, "team_id": route.team_id,
            "suggestion_confidence": 1.0, "suggested_role": manager_session.ROLE_ID,
            "workflow_id": manager_session.WORKFLOW_ID, "role_id": manager_session.ROLE_ID,
            "step": 0, "task": args.label or redact_text(args.task), "turn": 0, "completed": False,
            "provider": normalize_provider(args.provider or os.environ.get("REALITY_RODE_PROVIDER")),
            "admitted_at": time.time(), "updated_at": _utc_now(), "git_baseline": baseline,
            "manager_project": str(project), "manager_directory": str(route.directory),
            "manager_policy_hashes": hashes, "assigned_paths": [],
            "forbidden": manager_session.FORBIDDEN,
            "injected_ids": [doc["id"] for doc in documents], "required_ids": list(hashes),
            "output_contract": manager_session.OUTPUT_CONTRACT,
        }
        state["pack_text"] = build_pack_text(
            workflow_id=manager_session.WORKFLOW_ID, role_id=manager_session.ROLE_ID,
            step=0, forbidden=manager_session.FORBIDDEN, output_contract=manager_session.OUTPUT_CONTRACT,
            injected=documents, omitted_ids=[], handoff=None,
        )
        if choice:
            state["feature"] = choice["feature"]
        try:
            _save_state(org.data_dir, args.session, state, new=True)
        except FileExistsError:
            raise ValueError("Session already exists. Use a new session ID") from None
    if (state.get("role_id") != manager_session.ROLE_ID or state.get("session_id") != args.session
            or state.get("team_id") != route.team_id or state.get("manager_project") != str(project)
            or state.get("manager_directory") != str(route.directory) or state.get("completed")):
        raise ValueError("Organization Manager session scope changed. Start a new session")
    if (state.get("manager_policy_hashes") != hashes or set(state.get("required_ids", [])) != set(hashes)
            or state.get("injected_ids") != [doc["id"] for doc in documents]
            or state.get("forbidden") != manager_session.FORBIDDEN or state.get("assigned_paths") != []):
        raise ValueError("Organization Manager policies changed. Start a new session")
    if args.cmd == "admit":
        if args.check_only:
            return {"ok": True, "role_id": manager_session.ROLE_ID, "may_edit": False, "existing": True, **choice}
        if choice and choice["feature"] != state.get("feature"):
            state["feature"] = choice["feature"]
            _save_state(org.data_dir, args.session, state, atomic=True)
        return _pack_response(state) | _shared_checkout(org.data_dir, state) | choice
    if args.cmd == "feature":
        return _feature_command(args, org, org.data_dir, state)
    if args.cmd == "show":
        return _pack_response(state) | features.shown(state)
    if args.cmd == "record":
        return _record_command(args)

    refusal = _reset_refusal(state)
    if refusal is not None:
        return refusal
    limit = 512 * 1024
    raw = getattr(sys.stdin, "buffer", sys.stdin).read(limit + 1) if args.request_json == "-" else args.request_json
    if len(raw) > limit:
        raise ValueError("REFUSE_REQUEST: organization edit request is too large")
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        request = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("REFUSE_REQUEST: expected a JSON object") from None
    if not isinstance(request, dict):
        raise ValueError("REFUSE_REQUEST: expected a JSON object")
    from .organization_manager import manager_request

    result = manager_request(org, route, args.session, args.operation, request)
    if args.operation == "stage" and result.get("proposal"):
        result["review"] = f"Review and approve {result['proposal']['id']} in Studio under Proposals."
    return {"ok": True, **result}


def _record_command(
    args: argparse.Namespace, review_decision: dict | None = None, *, team: _TeamAdmission | None = None,
) -> dict:
    try:
        actions = json.loads(args.actions)
        if not isinstance(actions, list):
            actions = [actions]
    except (ValueError, RecursionError):
        actions = [part.strip() for part in args.actions.split(",") if part.strip()]
    return record_session(
        args.session, actions, shell_ran=args.shell_ran, outcome=args.outcome,
        pack_unavailable=args.pack_unavailable, data_dir=args.data_dir,
        worktree=args.worktree, repo=args.repo, assigned_paths=args.assigned_paths,
        no_git_check=args.no_git_check, experiment_id=args.experiment_id,
        tokens=args.tokens, telemetry=args.telemetry_json, knowledge_dir=args.knowledge_dir,
        review_decision=review_decision, team=team,
        git_check_note=args.git_check_note, expected_turn=args.expected_turn,
    )


@reuse_frontmatter()
def main(argv: list[str] | None = None, *, hook=False, agent_for=None, assignment=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.session_hook")
    parser.add_argument("--knowledge-dir", type=Path, default=None)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--worktree", type=Path, default=None)
    parser.add_argument("--experiment-id", type=str, default=None)
    parser.add_argument("--with-session-file", action="store_true", help="Include the saved session's path in the reply")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_admit = sub.add_parser("admit")
    p_features = sub.add_parser("features")
    p_feature = sub.add_parser("feature")
    for command in (p_admit, p_feature):
        command.add_argument("--session", required=True)
        command.add_argument("--feature", required=command is p_feature, help="Feature name or ID")
        command.add_argument("--new-feature", action="store_true", help="Create the feature if the name is new")
    p_admit.add_argument("--provider", default=None)
    p_admit.add_argument("--provider-exception", metavar="REASON", help="Why the owner allowed another provider than the role's preferred one")
    p_admit.add_argument("--check-only", action="store_true", help="Report whether the new session would be refused, and change nothing")
    p_admit.add_argument("--keep-role", help="Keep the previous role for a compatible new task")
    p_admit.add_argument("--claim-from", help="Take the waiting manual handoff from this session")
    p_admit.add_argument("--next-role", help="The role that the caller switches to right after this, whose provider is checked instead")
    p_admit.add_argument("--next-if-unsure", action="store_true", help="The caller switches only if the task suggests no role")
    p_admit.add_argument("--task", required=True)
    p_admit.add_argument("--label", default=None, help="Save this instead of the task text")
    p_admit.add_argument("--claude-session", default=None, help="The Claude Code, OpenCode or Grok Build session, or session/agent, to measure")
    p_admit.add_argument("--inherited-history", action="store_true", help="The measured session started with a copy of another one")
    p_admit.add_argument("--workflow", default=None)
    p_admit.add_argument("--workflow-run-id", default=None)
    p_admit.add_argument("--auto-role", action="store_true")
    p_admit.add_argument("--assigned-paths", default=None)
    p_admit.add_argument("--repo", type=Path, default=None)
    p_admit.add_argument("--feature-from", metavar="SESSION", help="Take over this session's feature, if it has one")
    p_admit.add_argument("--reviews", metavar="AUTHOR_SESSION", help="Review this session's latest recorded turn")
    p_admit.add_argument("--work-item", help="Job name shared by every review of the same work")
    p_admit.add_argument("--submission", help="Files or folders to review. Defaults to the author's assigned paths")

    p_suggest = sub.add_parser("suggest-role")
    p_suggest.add_argument("--task", required=True)
    p_suggest.add_argument("--knowledge-dir", type=Path, default=argparse.SUPPRESS)
    p_suggest.add_argument("--repo", type=Path, default=None)
    p_suggest.add_argument("--workflow", default=None)

    p_assign = sub.add_parser("assign")
    p_assign.add_argument("--session", required=True)
    p_assign.add_argument("--assigned-paths", required=True)
    p_assign.add_argument("--repo", type=Path)
    p_assign.add_argument("--check-only", action="store_true")

    p_switch = sub.add_parser("switch")
    p_switch.add_argument("--session", required=True)
    p_switch.add_argument("--provider", default=None)
    p_switch.add_argument("--provider-exception", metavar="REASON", help="Why the owner allowed another provider than the role's preferred one")
    p_switch.add_argument("--role", required=True)
    p_switch.add_argument("--check-only", action="store_true", help="Report whether the change would be refused, and change nothing")
    p_switch.add_argument("--workflow", default=None)
    p_switch.add_argument("--knowledge-dir", type=Path, default=argparse.SUPPRESS)
    p_switch.add_argument("--sessions-dir", type=Path, default=None)
    p_switch.add_argument("--repo", type=Path, default=None)

    p_handoff = sub.add_parser("handoff")
    p_handoff.add_argument("--session", required=True)
    p_handoff.add_argument("--provider", default=None)
    p_handoff.add_argument("--provider-exception", metavar="REASON", help="Why the owner allowed another provider than the role's preferred one")
    p_handoff.add_argument("--to-role", help="Give a fresh helper this Studio ticket role")
    p_handoff.add_argument("--in-place", action="store_true", help="Deliver the next role in this session")
    p_handoff.add_argument("--text", required=True)
    p_handoff.add_argument("--acceptance")
    p_handoff.add_argument("--reviewer-session", help="Assign to a separate admitted reviewer without switching roles")
    p_handoff.add_argument("--submission-json", help="Exact submission metadata as JSON or - for stdin")
    p_handoff.add_argument("--dry-run", action="store_true")
    p_handoff.add_argument("--check-git", action="store_true")
    p_handoff.add_argument("--assigned-paths", default=None)
    p_handoff.add_argument("--base", default=None)
    p_handoff.add_argument("--title", default=None)
    p_handoff.add_argument("--repo", type=Path, default=None)

    p_rework = sub.add_parser("rework")
    p_rework.add_argument("--session", required=True)
    p_rework.add_argument("--provider", default=None)
    p_rework.add_argument("--provider-exception", metavar="REASON", help="Why the owner allowed another provider than the role's preferred one")
    p_rework.add_argument("--reason", required=True)
    p_rework.add_argument("--target-role", default=None)
    p_rework.add_argument("--assigned-paths", default=None)
    p_rework.add_argument("--repo", type=Path, default=None)

    p_rework.add_argument("--review-request-id")
    p_rework.add_argument("--submission-digest")

    p_folder = sub.add_parser("request-folder", help="Prepare a user permission question from stdin JSON")
    p_folder.add_argument("--session", required=True)
    p_folder.add_argument("--repo", type=Path, default=None)

    p_review = sub.add_parser("review-request")
    p_review.add_argument("--session", required=True, help="Admitted author session")
    p_review.add_argument("--reviewer-session", required=True)
    p_review.add_argument("--request-json", required=True, help="JSON object or - for stdin")
    p_review.add_argument("--repo", type=Path, default=None)

    p_resolve = sub.add_parser("review-resolve")
    p_resolve.add_argument("--session", required=True, help="Admitted coordinator session")
    p_resolve.add_argument("--resolution-json", required=True, help="JSON object or - for stdin")
    p_resolve.add_argument("--repo", type=Path, default=None)

    p_triage = sub.add_parser("review-triage")
    p_triage.add_argument("--repo", type=Path, default=None)

    p_completion = sub.add_parser("completion-hook")
    p_completion.add_argument("--session", required=True)
    p_completion.add_argument("--dry-run", action="store_true")
    p_completion.add_argument("--repo", type=Path, default=None)
    p_completion.add_argument("--base", default=None)
    p_completion.add_argument("--title", default=None)

    p_record = sub.add_parser("record")
    p_record.add_argument("--session", required=True)
    p_record.add_argument("--actions", required=True)
    p_record.add_argument("--outcome", choices=["passed", "failed", "unknown"], default="unknown")
    p_record.add_argument("--shell-ran", action="store_true")
    p_record.add_argument("--pack-unavailable", action="store_true")
    p_record.add_argument("--assigned-paths", default=None)
    p_record.add_argument("--no-git-check", action="store_true")
    p_record.add_argument("--git-check-note", default=None, help="Why --no-git-check was used")
    p_record.add_argument("--expected-turn", type=int, default=None, help="Record only if this many turns exist")
    p_record.add_argument("--tokens", type=int, default=None)
    p_record.add_argument("--telemetry-json", default=None)
    p_record.add_argument("--repo", type=Path, default=None)
    p_record.add_argument("--review-decision-json", help="Structured review decision or - for stdin")

    p_watchdog = sub.add_parser("watchdog")
    p_watchdog.add_argument("--session", required=True)
    p_watchdog.add_argument("--telemetry-json", default=None)
    p_watchdog.add_argument("--ack-reset", action="store_true")
    p_watchdog.add_argument("--repo", type=Path, default=None)

    p_show = sub.add_parser("show")
    p_show.add_argument("--session", required=True)
    p_show.add_argument("--repo", type=Path, default=None)

    p_feedback = sub.add_parser("feedback")
    p_feedback.add_argument("--session", required=True)
    p_feedback.add_argument("--repo", type=Path, default=None)
    p_feedback.add_argument("--request-json", required=True, help="Read one JSON object from stdin using -")

    p_method = sub.add_parser("method", help="Read, write or use this role's own methods")
    p_method.add_argument("--session", required=True)
    p_method.add_argument("--repo", type=Path, default=None)
    p_method.add_argument("--request-json", required=True, help="Read one JSON object from stdin using -")

    p_org_edit = sub.add_parser("org-edit")
    p_org_edit.add_argument("operation", choices=manager_session.OPERATIONS)
    p_org_edit.add_argument("--session", required=True)
    p_org_edit.add_argument("--request-json", default="{}", help="JSON object or - for stdin")

    p_workflow = sub.add_parser("workflow")
    p_workflow.add_argument("operation", choices=[
        "preview", "start", "inspect", "recovery", "complete", "feedback", *_WORKFLOW_REQUEST_FIELDS,
    ])
    p_workflow.add_argument("--run")
    p_workflow.add_argument("--task")
    p_workflow.add_argument("--workflow")
    p_workflow.add_argument("--team", help="Installed team for workflow preview or start")
    p_workflow.add_argument("--provider", choices=["mock", "codex-local", "claude-local"])
    p_workflow.add_argument("--model")
    p_workflow.add_argument("--provider-exception", metavar="REASON", help="Why the owner allowed another provider for the step that is dispatched")
    p_workflow.add_argument("--request-json", default="{}", help="JSON object or - for stdin")

    for command_parser in (p_admit, p_feature, p_features, p_suggest, p_assign, p_switch, p_handoff, p_rework, p_completion,
                           p_record, p_watchdog, p_show, p_workflow,
                           p_review, p_resolve, p_triage, p_folder, p_feedback, p_method, p_org_edit):
        command_parser.add_argument("--org", default=None)
    args = parser.parse_args(argv)
    if args.cmd == "admit" and args.claim_from and (args.work_item or args.submission or args.auto_role):
        parser.error("Use the handoff claim without role or review overrides")
    if args.cmd == "admit" and args.new_feature and args.feature is None:
        parser.error("--new-feature requires --feature")

    from .org_context import resolve_org
    from .org_resolver import select_org
    from .workflow_access import WorkflowAccess
    try:
        host_root = root = find_core_root()
        repo_arg = getattr(args, "repo", None)
        from .team_directories import project_owner

        try:
            if args.cmd == "workflow":  # Managed runs work in the project folder.
                route = _directory_route(host_root, repo_arg)
            else:
                route = _session_route(host_root, repo_arg, args.org or os.environ.get("RR_ORG"), args)
        except ValueError:
            _check_folder_exists(repo_arg)
            raise
        if route is None and getattr(args, "session", None) and not _started_without_team(host_root, args):
            # Only a saved session that had no team can go on. The deleted folder could have had one.
            _check_folder_exists(repo_arg)
        if Path(sys.prefix).parent.name == "project-runtimes":
            from .project_runtime import check_client

            check_client(resolve_org(host_root, route.org_id) if route is not None else None)
        team = None
        overrides = any(path is not None for path in (
            args.knowledge_dir, args.data_dir, args.worktree, getattr(args, "sessions_dir", None),
        ))
        managed_path_override = overrides or (repo_arg is not None and repo_arg.resolve() != root.resolve())
        if route is not None:
            if any(value is not None and value != route.org_id for value in (args.org, os.environ.get("RR_ORG"))):
                raise ValueError("Requested organization conflicts with the directory assignment")
            if overrides:
                raise ValueError("Directory team path overrides are not allowed")
            selected = route.org_id
        else:
            selected = select_org(args.org, pointer=Path.home() / ".reality-rode" / "active-org")
        if route is None and repo_arg and (repo_arg / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            root = repo_arg
        if selected != "default" and root != host_root and (orgs_root(host_root) / selected).exists():
            host_org = resolve_org(host_root, selected)
            if host_org.manifest.template and host_org.manifest.template.id == STUDIO_TEMPLATE:
                root = host_root
        if args.cmd == "feedback" and selected != "default" and root.resolve() != host_root.resolve():
            raise ValueError("REFUSE_REQUEST: feedback requires canonical organization paths")
        if args.cmd == "feedback" and (overrides or args.experiment_id is not None):
            raise ValueError("REFUSE_REQUEST: feedback does not accept path or experiment overrides")
        org = resolve_org(host_root if args.cmd == "feedback" and selected == "default" else root, selected)
        access = WorkflowAccess(org)
        copy = None
        if repo_arg is not None and org.manifest and org.manifest.template and org.manifest.template.id == STUDIO_TEMPLATE:
            copy = studio_worktrees.find(org.target_repo_root, repo_arg)
            if copy is not None and args.cmd == "admit" and (other := project_owner(host_root, copy)):
                raise ValueError(f"This worktree is the project folder of another organization: {other}")
        if route is not None:
            target = org.target_repo_root if org.manifest and org.manifest.target_repo else route.directory
            if org.manifest and org.manifest.template and org.manifest.template.id == STUDIO_TEMPLATE:
                if not route.directory.is_relative_to(target):
                    raise ValueError("Directory assignment is outside the studio's target repository")
            if repo_arg is not None:
                repo_path = repo_arg.resolve()
                if (copy is None and repo_path not in {host_root.resolve(), target}
                        and not repo_path.is_relative_to(route.directory)):
                    _check_folder_exists(repo_arg)
                    raise ValueError("--repo conflicts with the directory assignment")
            args.knowledge_dir, args.data_dir = org.knowledge_dir, org.data_dir
            if hasattr(args, "repo"):
                args.repo = copy or target
            team = _TeamAdmission(
                route, tuple(access.shared_policies()), frozenset(org.manifest.excluded_ids if org.manifest else ()),
                route_root=host_root, route_repo=repo_arg,
            )
            managed_path_override = False
        elif selected != "default":
            if overrides:
                raise ValueError("Organization path overrides are not allowed")
            args.knowledge_dir, args.data_dir = org.knowledge_dir, org.data_dir
            if hasattr(args, "repo"):
                if org.manifest.template and org.manifest.template.id == STUDIO_TEMPLATE:
                    if repo_arg is not None and copy is None and repo_arg.resolve() != org.target_repo_root:
                        _check_folder_exists(repo_arg)
                        raise ValueError(_NOT_THE_PROJECT)
                args.repo = copy or org.target_repo_root
        if args.cmd == "workflow":
            if managed_path_override:
                raise ValueError("REFUSE_REQUEST: managed commands require canonical organization paths")
            out = _directory_managed_command(args, org, team) if team else _managed_command(args, org)
            print(json.dumps(out))
            return 0 if out.get("ok", True) else 1
        if args.cmd == "features":
            data = _resolve_session_data_dir(args.data_dir or org.data_dir, args.worktree)
            rows = features.listed(features.for_data(org, data))
            print(json.dumps({"ok": True, "features": rows[:50], "total": len(rows)}))
            return 0
        review_handoff = args.cmd == "handoff" and (
            args.reviewer_session is not None or args.submission_json is not None
        )
        if (
            args.cmd in ("review-request", "review-resolve", "review-triage")
            or review_handoff
            or (args.cmd == "record" and args.review_decision_json is not None)
            or (args.cmd == "rework" and args.review_request_id is not None)
        ) and args.data_dir is None and args.worktree is None:
            args.data_dir = org.data_dir
        if args.cmd in ("review-request", "review-resolve", "review-triage"):
            if args.worktree is not None or args.experiment_id is not None:
                raise ValueError("Review commands require organization-local paths")
        if args.cmd == "review-triage":
            ddir = args.data_dir or org.data_dir
            out = review_events.triage(ddir, selected, team_id=team.route.team_id if team else None)
            print(json.dumps(out))
            return 0
        requested_workflow = getattr(args, "workflow", None)
        manager_explicit = args.cmd == "org-edit" or (
            args.cmd in {"admit", "suggest-role"} and requested_workflow == manager_session.WORKFLOW_ID
        )
        if args.cmd == "feedback" and not _FEEDBACK_SESSION_ID.fullmatch(args.session):
            raise ValueError("REFUSE_SESSION: invalid feedback session ID")
        if args.cmd != "suggest-role":
            # A legacy override must not hide an authoritative managed session.
            canonical_data = org.data_dir
            if root != host_root and selected == "default":
                canonical_data = record_root(host_root) / "data"
            managed = _managed_refusal(canonical_data, args.session, getattr(args, "workflow_run_id", None))
            if managed is not None and (team is not None or args.cmd != "admit" or managed_path_override):
                print(json.dumps(managed))
                return 1
        state = None
        if args.cmd != "suggest-role" and (manager_explicit or team is not None or args.cmd not in ("admit", "switch")):
            ddir = _resolve_session_data_dir(data_dir=args.data_dir, worktree=args.worktree)
            if args.cmd == "feedback" or manager_explicit:
                path = _session_path(ddir, args.session)
                if path.resolve() != path.absolute() or ddir.resolve() != org.data_dir:
                    raise ValueError("REFUSE_SESSION: command requires a canonical session path")
            managed = _managed_refusal(ddir, args.session)
            if managed is not None:
                print(json.dumps(managed))
                return 1
            state = _load_state(ddir, args.session)
            if state is None and args.cmd not in ("admit", "switch"):
                raise ValueError("missing session in selected organization")
            if state is not None and state.get("org_id", "default") != selected:
                raise ValueError("Session organization does not match selected organization")
        manager_auto = (
            state is None and args.cmd in {"admit", "suggest-role"} and requested_workflow is None
            and (args.cmd == "suggest-role" or args.auto_role)
            and (manager_session.named(args.task) or route is not None and route.org_id != "default"
                 and manager_session.requests_management(args.task))
        )
        if state and state.get("cancelled") is True:
            if state.get("team_id") != (team.route.team_id if team else None):
                raise ValueError("Session team does not match the directory team")
            out = _pack_response(state) | features.shown(state) if args.cmd == "show" else _cancelled_refusal(state)
            print(json.dumps(out))
            return 0 if out.get("ok") else 1
        if manager_session.is_manager_state(state) or manager_explicit or manager_auto:
            try:
                if args.cmd in {"show", "suggest-role"}:
                    out = _organization_management(args, org, team, state, repo_override=repo_arg)
                else:
                    name = _session_path(org.data_dir, args.session).name
                    with direct_session_lock(org.data_dir), session_file_lock(org.data_dir, name):
                        _verify_mutation_route(team)
                        state = _load_state(org.data_dir, args.session)
                        out = _organization_management(args, org, team, state, repo_override=repo_arg)
            except RuntimeError as exc:
                raise ValueError("REFUSE_REQUEST: organization edit could not be completed") from exc
            if args.with_session_file and out.get("ok") and args.cmd in {"admit", "show"}:
                out["session_file"] = str(_session_path(org.data_dir, args.session))
            print(json.dumps(out))
            return 0 if out.get("ok", True) else 1
        if state is not None:
            refresh = args.cmd == "admit" or (args.cmd == "watchdog" and args.ack_reset)
            _check_team_session(state, team, org.knowledge_dir, refresh=refresh)

        if team is not None:
            args.workflow = _team_workflow(team, org.knowledge_dir, getattr(args, "workflow", None), state)
            if state and state.get("workflow_id") not in team.workflow_ids:
                raise ValueError("Session workflow is unavailable for the directory team")
        if args.cmd == "feature":
            with session_file_lock(ddir, _session_path(ddir, args.session).name):
                state = _load_state(ddir, args.session)
                if not state or state.get("session_id") != args.session or state.get("org_id", "default") != selected:
                    raise ValueError("Missing session in selected organization")
                if refusal := _cancelled_refusal(state):
                    raise ValueError(refusal["error"])
                _check_team_session(state, team, org.knowledge_dir, refresh=False)
                out = _feature_command(args, org, ddir, state)
            print(json.dumps(out))
            return 0 if out.get("ok") else 1
        if args.cmd == "feedback":
            with session_file_lock(ddir, _session_path(ddir, args.session).name):
                state = _load_state(ddir, args.session)
                out = _cancelled_refusal(state) or _feedback_command(
                    args, org, state, _feedback_scope(org, repo_arg, route), route,
                )
            print(json.dumps(out))
            return 0 if out.get("ok") else 1
        if args.cmd == "method":
            if args.worktree is not None or args.experiment_id is not None:
                raise ValueError("Methods require organization-local paths")
            with session_file_lock(ddir, _session_path(ddir, args.session).name):
                state = _load_state(ddir, args.session)
                out = _cancelled_refusal(state) or _method_command(args, ddir, state)
            print(json.dumps(out))
            return 0 if out.get("ok") else 1
        if args.cmd == "request-folder":
            if (not state or state.get("session_id") != args.session or not state.get("role_id")
                    or state.get("completed") is not False):
                raise ValueError("Folder requests require an active session")
            # Windows may decode redirected stdin using the system code page.
            raw = getattr(sys.stdin, "buffer", sys.stdin).read(16385)
            if len(raw) > 16384:
                raise ValueError("Folder request too large")
            if isinstance(raw, bytes):
                try:
                    raw = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    raise ValueError("Provide the folder request as UTF-8 JSON") from None
            print(json.dumps(prepare_request(raw)))
            return 0
        if args.cmd == "review-request":
            ddir = args.data_dir or org.data_dir
            if _managed_refusal(canonical_data, args.reviewer_session) or _managed_refusal(ddir, args.reviewer_session):
                raise ValueError("Managed reviewer assignments use the workflow controller")
            names = {_session_path(ddir, session_id).name.casefold() for session_id in (args.session, args.reviewer_session)}
            with ExitStack() as stack:
                for name in sorted(names):
                    stack.enter_context(session_file_lock(ddir, name))
                state = _load_state(ddir, args.session)
                reviewer = _load_state(ddir, args.reviewer_session)
                request = _register_review(
                    ddir, canonical_data, org.knowledge_dir, team, selected, args.session, args.reviewer_session,
                    state, reviewer, _review_json(args.request_json), automatic=False,
                )
            print(json.dumps({k: request[k] for k in ("request_id", "round", "requested_at")}))
            return 0
        if args.cmd == "review-resolve":
            ddir = args.data_dir or org.data_dir
            with session_file_lock(ddir, _session_path(ddir, args.session).name):
                state = _load_state(ddir, args.session)
                if state is None or state.get("session_id") != args.session:
                    raise ValueError("Review resolution requires an admitted coordinator session")
                out = review_events.resolve_request(ddir, state, _review_json(args.resolution_json))
            print(json.dumps(out))
            return 0
        reviews = getattr(args, "reviews", None)
        if args.cmd == "admit" and reviews is None and (args.work_item or args.submission):
            raise ValueError("--work-item and --submission describe a review. Add --reviews")
        if args.cmd == "admit" and reviews is not None and not args.claim_from:
            if args.worktree is not None or args.experiment_id is not None:
                raise ValueError("Review commands require organization-local paths")
            args.data_dir = args.data_dir or org.data_dir
            review_links.check_author(
                _load_state(args.data_dir, reviews), reviews, args.session,
                org_id=selected, team_id=team.route.team_id if team else None,
            )
        submission = _review_json(args.submission_json) if review_handoff and args.submission_json is not None else None
        review_decision = None
        if args.cmd == "record" and args.review_decision_json is not None:
            review_decision = _review_json(args.review_decision_json)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps(workflow_refusal(exc)))
        return 1

    if args.cmd == "admit":
        feedback_scope = None
        if not overrides and args.experiment_id is None and _FEEDBACK_SESSION_ID.fullmatch(args.session):
            if selected == "default" or root.resolve() == host_root.resolve():
                feedback_org = resolve_org(host_root, selected)
                feedback_scope = _feedback_scope(feedback_org, repo_arg, route)
        out = admit_session(
            args.session,
            args.task,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            workflow_id=getattr(args, "workflow", None),
            auto_role=bool(getattr(args, "auto_role", False)),
            worktree=args.worktree,
            repo=args.repo,
            assigned_paths=getattr(args, "assigned_paths", None),
            experiment_id=args.experiment_id,
            provider=args.provider,
            provider_exception=args.provider_exception,
            next_role=args.next_role, keep_role=args.keep_role, hook=hook, assignment=assignment,
            claim_from=args.claim_from,
            next_if_unsure=args.next_if_unsure,
            workflow_run_id=args.workflow_run_id,
            org_id=selected,
            managed_access=access,
            managed_path_override=managed_path_override,
            team=team,
            feedback_scope=feedback_scope,
            label=args.label,
            claude_session=args.claude_session,
            inherited_history=args.inherited_history,
            feature=args.feature, new_feature=args.new_feature, reviews=args.reviews, feature_from=args.feature_from,
            check_only=args.check_only,
        )
        if args.claude_session and out.get("ok") and not args.check_only:
            from .claude_receiver import start_if_approved

            start_if_approved(selected, args.data_dir or canonical_data,
                              args.data_dir if args.data_dir and Path(args.data_dir) != Path(canonical_data) else None)
        if (repo_arg is None and out.get("ok") and out.get("studio_mode") and not out.get("studio_worktree")
                and (here := studio_worktrees.find(org.target_repo_root, Path.cwd()))):
            out["worktree_note"] = (
                f"This session works in the project folder {org.target_repo_root}, not in the worktree you ran this from. "
                f"To work in the worktree, start a new session with --repo {here}")
        if args.reviews is not None and not args.claim_from and not args.check_only and out.get("ok") and not out.get("managed"):
            try:
                linked = _link_review(
                    args.data_dir, canonical_data, team, selected,
                    (org.target_repo_root if copy else args.repo) or root,
                    args.session, args.reviews, args.work_item, _parse_assigned_paths(args.submission),
                )
                # Keep guides and suggestions from the admission reply.
                out.pop("review_note", None)
                out.update({key: linked[key] for key in ("pack_text", "review_assignment")})
            except (ValueError, OSError, sqlite3.Error) as exc:
                out = {"ok": False, "admitted": True, "error": redact_text(
                    f"The reviewer was admitted, but the review was not linked. {str(exc).rstrip('.')}. "
                    "Fix this and run the same admission again.")}
    elif args.cmd == "suggest-role":
        out = choose_start_role(args.task, knowledge_dir=args.knowledge_dir, workflow_id=args.workflow, team=team)
        if team is not None:
            out.update(org_id=selected, team_id=team.route.team_id, workflow_id=args.workflow)
        if out.get("ok") and out.get("suggested_role"):
            kdir = args.knowledge_dir or find_core_root() / "knowledge"
            if wanted := provider_preference.other_roles(kdir, [out["suggested_role"]], None):
                out["preferred_provider"] = wanted[out["suggested_role"]]
            out["may_edit"] = _roles_that_may_edit(Path(kdir), team).get(out["suggested_role"])
        print(json.dumps(out, indent=2))
        studio = org.manifest and org.manifest.template and org.manifest.template.id == STUDIO_TEMPLATE
        return 1 if (team is not None or studio) and not out.get("ok") else 0
    elif args.cmd == "assign":
        out = assign_session(
            args.session, args.assigned_paths, knowledge_dir=args.knowledge_dir, data_dir=args.data_dir,
            worktree=args.worktree, repo=args.repo, org_id=selected, team=team, check_only=args.check_only,
        )
    elif args.cmd == "switch":
        out = switch_session(
            args.session,
            args.role,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            sessions_dir=args.sessions_dir,
            workflow_id=getattr(args, "workflow", None),
            worktree=args.worktree,
            repo=args.repo,
            experiment_id=args.experiment_id,
            provider=args.provider,
            provider_exception=args.provider_exception,
            org_id=selected,
            team=team,
            check_only=args.check_only, hook=hook,
        )
    elif args.cmd == "handoff":
        out = handoff_session(
            args.session,
            args.text,
            acceptance=args.acceptance, agent_for=agent_for, in_place=args.in_place, to_role=args.to_role,
            reviewer_session=args.reviewer_session,
            submission=submission,
            canonical_data=canonical_data,
            org_id=selected,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            worktree=args.worktree,
            repo=args.repo,
            experiment_id=args.experiment_id,
            dry_run=bool(getattr(args, "dry_run", False)),
            check_git=bool(getattr(args, "check_git", False)),
            assigned_paths=getattr(args, "assigned_paths", None),
            base_override=getattr(args, "base", None),
            title_override=getattr(args, "title", None),
            provider=args.provider,
            provider_exception=args.provider_exception,
            team=team,
        )
    elif args.cmd == "rework":
        out = rework_session(
            args.session,
            args.reason,
            target_role=args.target_role,
            assigned_paths=getattr(args, "assigned_paths", None),
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            worktree=args.worktree,
            repo=args.repo,
            experiment_id=args.experiment_id,
            provider=args.provider,
            provider_exception=args.provider_exception,
            team=team,
            review_request_id=args.review_request_id,
            submission_digest=args.submission_digest,
        )
    elif args.cmd == "completion-hook":
        out = run_completion_hook_session(
            args.session,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            worktree=args.worktree,
            repo=args.repo,
            dry_run=bool(getattr(args, "dry_run", False)),
            base_override=getattr(args, "base", None),
            title_override=getattr(args, "title", None),
        )
    elif args.cmd == "record":
        out = _record_command(args, review_decision, team=team)
    elif args.cmd == "watchdog":
        try:
            out = watchdog_session(
                args.session,
                telemetry=args.telemetry_json,
                ack_reset=bool(args.ack_reset),
                knowledge_dir=args.knowledge_dir,
                data_dir=args.data_dir,
                worktree=args.worktree,
                team=team,
            )
        except ValueError as exc:
            out = {"ok": False, "error": redact_text(str(exc))}
    elif args.cmd == "show":
        out = show_session(
            args.session,
            data_dir=args.data_dir,
            worktree=args.worktree,
        )
    else:
        return 2

    if (out.get("meter") or {}).get("source") == "unavailable":
        # Telemetry gap only: keep the command result, flag usage as unavailable.
        out.setdefault("usage_status", "unavailable")
        out.setdefault("usage_note", "Token usage unavailable")
    if args.with_session_file and out.get("ok") is True:
        if out.get("pack_text") and out.get("workflow_id") and not out.get("managed"):
            out["role_names"] = _chat_role_names(args.knowledge_dir or org.knowledge_dir, out["workflow_id"], team, org)
        out["session_file"] = str(_session_path(
            _resolve_session_data_dir(data_dir=args.data_dir, worktree=args.worktree), args.session).absolute())
    print(json.dumps(out))
    return 0 if out.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
