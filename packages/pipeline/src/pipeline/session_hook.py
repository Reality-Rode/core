r"""Role-injection session hook CLI for OpenCode.

Uses only stdlib plus pipeline.injector and pipeline.alignment so it runs with
PYTHONPATH=D:\reality-rode\core\packages\pipeline\src alone.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any

from .alignment import score_alignment
from .injector import _parse_frontmatter, build_pack
from .pr_changelist_hook import run_on_complete

DEFAULT_WORKFLOW_ID = "feature-delivery"
DEFAULT_STEPS = [
    "role-planner",
    "role-coordinator",
    "role-implementer",
    "role-tester",
    "role-reviewer",
    "role-security-reviewer",
]
SHELL_TOOLS = {"bash", "shell", "powershell", "cmd", "terminal", "sh"}
EDIT_TOOLS = {"write", "edit"}


def find_core_root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "knowledge" / "policy-auth.md").exists():
            return p
    cwd = Path.cwd().resolve()
    for p in [cwd] + list(cwd.parents):
        if (p / "knowledge" / "policy-auth.md").exists():
            return p
    return cwd


def load_workflow_steps(knowledge_dir: Path, workflow_id: str = DEFAULT_WORKFLOW_ID) -> list[str]:
    wf_path = knowledge_dir / "workflows" / f"{workflow_id}.md"
    if wf_path.exists():
        fm = _parse_frontmatter(wf_path.read_text(encoding="utf-8"))
        steps = fm.get("steps")
        if isinstance(steps, list) and steps:
            return [str(s) for s in steps]
    return list(DEFAULT_STEPS)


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
    wf_path = knowledge_dir / "workflows" / f"{workflow_id}.md"
    if not wf_path.exists():
        return None
    content = wf_path.read_text(encoding="utf-8")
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
) -> dict[str, Any] | None:
    on_complete_cfg = load_workflow_on_complete(knowledge_dir, workflow_id)
    if not on_complete_cfg:
        return None
    mode = "dry_run" if dry_run else "auto"
    try:
        return run_on_complete(on_complete_cfg, repo=repo, mode=mode)
    except Exception as exc:  # pragma: no cover - defensive guard
        return {"status": "error", "reason": str(exc)}


def _safe_session_filename(session_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", session_id.strip())
    return cleaned or "default"


def _session_path(data_dir: Path, session_id: str) -> Path:
    return data_dir / "role-sessions" / f"{_safe_session_filename(session_id)}.json"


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
) -> str:
    lines: list[str] = [
        f"Role: {role_id} | Workflow: {workflow_id} | Step: {step}",
        f"Forbidden actions: {', '.join(forbidden) if forbidden else 'none'}",
        f"Output contract: {output_contract or 'see role card'}",
        "",
        "## Injected Notes",
    ]
    for item in injected:
        lines.append(f"### {item.get('id', 'note')}")
        lines.append((item.get("text") or "").strip())
        lines.append("")

    if step > 0 and handoff:
        lines.append("## Handoff from Previous Step")
        lines.append(handoff.strip())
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
) -> Path:
    if worktree is not None:
        return Path(worktree).resolve() / "data" / "experiments" / "sessions"
    return data_dir or (find_core_root() / "data")


def _pack_response(state: dict[str, Any]) -> dict[str, Any]:
    resp = {
        "ok": True,
        "workflow_id": state.get("workflow_id", DEFAULT_WORKFLOW_ID),
        "completed": bool(state.get("completed", False)),
        "role_id": state.get("role_id"),
        "step": state.get("step", 0),
        "model_hint": state.get("model_hint"),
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
    if state.get("experiment_id"):
        resp["experiment_id"] = state["experiment_id"]
    return resp


def _load_state(data_dir: Path, session_id: str) -> dict[str, Any] | None:
    p = _session_path(data_dir, session_id)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _save_state(
    data_dir: Path,
    session_id: str,
    state: dict[str, Any],
    *,
    experiment_id: str | None = None,
) -> Path:
    if experiment_id:
        state["experiment_id"] = experiment_id
    p = _session_path(data_dir, session_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    return p



# ---------------------------------------------------------------------------
# Context-based role suggestions
# ---------------------------------------------------------------------------

SUGGESTION_THRESHOLD = 0.5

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
    "planning": ["plan", "plans", "planning", "design", "designs", "architect", "architecture", "spec", "specs", "proposal", "propose", "roadmap"],
    "coordination": ["split", "splits", "coordinate", "coordination", "break down", "breakdown", "break the plan", "break up", "dependencies", "assign", "assigns", "tasks", "non overlapping", "nonoverlapping", "parallel"],
    "implementation": ["implement", "implements", "implementation", "build", "builds", "code", "coding", "fix", "fixes", "add", "adds", "refactor", "patch", "create", "write code"],
    "testing": ["test", "tests", "testing", "pytest", "verify", "verifies", "verification", "reproduce", "qa", "regression", "regressions", "assert", "asserts", "acceptance checks"],
    "review": ["review", "reviews", "reviewing", "pr", "pull request", "diff", "critique", "approve", "approval"],
    "research": ["research", "researches", "investigate", "investigates", "investigation", "improve", "improvement", "improvements", "explore", "explores", "compare", "compares", "alternatives", "benchmark", "benchmarks", "opportunities", "evaluate", "evaluates"],
    "security": ["security", "secure", "auth", "authentication", "authorization", "oauth", "secret", "secrets", "token", "tokens", "vulnerability", "vulnerabilities", "cve", "owasp", "injection", "ssrf", "audit", "audits", "dependency", "dependencies", "credentials"],
}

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


def _norm_text(text: str) -> str:
    return " ".join(_TOKEN_RE.findall((text or "").lower().replace("-", " ").replace("_", " ")))


def _stem(tok: str) -> str:
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def _content_tokens(text: str) -> set[str]:
    out: set[str] = set()
    for tok in _TOKEN_RE.findall((text or "").lower()):
        if len(tok) < 3 or tok in _STOPWORDS:
            continue
        out.add(_stem(tok))
    return out


def _phrase_in(norm_task: str, phrase: str) -> bool:
    p = _norm_text(phrase)
    if not p:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])", norm_task) is not None


def _body_of(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2]
    return text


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
        # Fall back to the role id only when tags do not name a family.
        for fam, aliases in _FAMILY_ALIASES.items():
            if id_tokens & aliases:
                families.add(fam)
    # A security role named "...-reviewer" is a security role, not a general reviewer.
    if "security" in families and "security" in labels | id_tokens:
        families.discard("review")
    return families


def _name_phrases(role_id: str) -> list[str]:
    rid = _norm_text(role_id)
    phrases = {rid}
    if rid.startswith("role "):
        phrases.add(rid[len("role "):])
    return [p for p in phrases if p]


def suggest_role(task: str, knowledge_dir: Path | None = None) -> dict[str, Any]:
    """Suggest the active role whose metadata best matches the task context."""
    from .role_injection_export import discover_active_docs

    core_root = find_core_root()
    kdir = Path(knowledge_dir) if knowledge_dir is not None else (core_root / "knowledge")
    docs = discover_active_docs(kdir)
    roles = [d for d in docs if d.get("type") == "role"]
    by_id = {d["id"]: d for d in docs}
    steps = load_workflow_steps(kdir)
    role_ids = {r["id"] for r in roles}
    fallback = next((s for s in steps if s in role_ids), None) or (roles[0]["id"] if roles else "role-planner")

    norm_task = _norm_text(task)
    task_tokens = _content_tokens(norm_task)

    if not roles:
        return {
            "ok": True,
            "task": task,
            "suggested_role": fallback,
            "confidence": 0.0,
            "matched_signals": [],
            "candidates": [],
        }

    # Direct role-name mentions, longest phrase first so "security reviewer"
    # does not also credit the plain "reviewer".
    mention_phrases: list[tuple[str, str]] = []
    for r in roles:
        for ph in _name_phrases(r["id"]):
            mention_phrases.append((ph, r["id"]))
    mention_phrases.sort(key=lambda x: -len(x[0]))
    claimed: list[tuple[int, int]] = []
    direct: dict[str, list[str]] = {}
    for ph, rid in mention_phrases:
        for m in re.finditer(r"(?<![a-z0-9])" + re.escape(ph) + r"(?![a-z0-9])", norm_task):
            span = m.span()
            if any(not (span[1] <= a or span[0] >= b) for a, b in claimed):
                continue
            claimed.append(span)
            direct.setdefault(rid, []).append(ph)

    # Build per-role vocabularies.
    vocab: dict[str, dict[str, set[str]]] = {}
    for r in roles:
        tag_tokens = _content_tokens(" ".join(_as_list(r.get("tags")) + _as_list(r.get("allowed_tags"))))
        contract_tokens = _content_tokens(str(r.get("output_contract") or ""))
        body_tokens = _content_tokens(_body_of(str(r.get("text") or "")))
        policy_tokens: set[str] = set()
        policy_labels: dict[str, str] = {}
        for pid in _as_list(r.get("required_ids")):
            pdoc = by_id.get(pid)
            if not pdoc or pdoc.get("type") != "policy":
                continue
            ptoks = _content_tokens(pid.replace("policy-", "").replace("-", " ")) | _content_tokens(" ".join(_as_list(pdoc.get("tags"))))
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

    n_roles = len(roles)
    scored: list[dict[str, Any]] = []
    order = {rid: i for i, rid in enumerate(steps)}
    for r in roles:
        rid = r["id"]
        v = vocab[rid]
        score = 0.0
        signals: list[str] = []

        for ph in direct.get(rid, []):
            score += 12.0
            signals.append(f"name:{ph}")

        for tok in sorted(task_tokens):
            if tok in v["tags"]:
                score += 4.0 / max(1, df("tags", tok)) ** 0.5
                signals.append(f"tag:{tok}")
            if tok in v["policy"]:
                # Policies shared by several roles are weaker evidence.
                score += 2.0 / max(1, df("policy", tok))
                signals.append(f"policy:{r['_policy_labels'].get(tok, tok)}")
            if tok in v["contract"] and tok not in v["tags"]:
                score += 1.0 / max(1, df("contract", tok))
                signals.append(f"contract:{tok}")
            if tok in v["body"] and tok not in v["tags"] and tok not in v["contract"]:
                score += 0.6 / max(1, df("body", tok))
                signals.append(f"body:{tok}")

        for fam in sorted(_role_families(r)):
            for phrase in INTENT_BOOSTS.get(fam, []):
                if _phrase_in(norm_task, phrase):
                    score += 3.0
                    signals.append(f"intent:{fam}:{phrase}")

        # Custom-tag roles: a tag that is itself a task word already scores via tags.
        scored.append({"role_id": rid, "score": round(score, 3), "matched_signals": signals})

    # Topic words such as "auth" or "token" name the subject, not the job.
    # When the task asks for another kind of work (fix, plan, test, review, split)
    # and has no security-review action, do not let the subject pick the security role.
    security_actions = ["security", "secure", "audit", "audits", "vulnerability", "vulnerabilities", "cve", "owasp", "injection", "ssrf", "secret leak", "secret leaks", "leak", "leaks"]
    other_actions = []
    for fam in ("planning", "coordination", "implementation", "testing", "review"):
        other_actions.extend(INTENT_BOOSTS[fam])
    has_security_action = any(_phrase_in(norm_task, p) for p in security_actions)
    has_other_action = any(_phrase_in(norm_task, p) for p in other_actions)
    if has_other_action and not has_security_action:
        for c in scored:
            role = next(r for r in roles if r["id"] == c["role_id"])
            if "security" in _role_families(role) and not direct.get(c["role_id"]):
                c["score"] = round(c["score"] * 0.35, 3)

    scored.sort(key=lambda c: (-c["score"], order.get(c["role_id"], len(order)), c["role_id"]))
    top = scored[0]
    second = scored[1]["score"] if len(scored) > 1 else 0.0

    def conf_for(score: float, runner_up: float) -> float:
        if score <= 0:
            return 0.0
        margin = (score - runner_up) / score
        strength = min(1.0, score / 5.0)
        c = margin * (0.5 + 0.5 * strength)
        # A clear absolute lead also counts even when the runner-up is non-zero.
        if score - runner_up >= 1.5:
            c = max(c, 0.6 + 0.3 * strength)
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
    note = _suggestion_note(suggestion, active_role)
    if note:
        resp["role_suggestion_note"] = note
    return resp

def admit_session(
    session_id: str,
    task: str,
    *,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    auto_role: bool = False,
    worktree: Path | None = None,
    experiment_id: str | None = None,
) -> dict[str, Any]:
    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    steps = load_workflow_steps(kdir, workflow_id)

    state = _load_state(ddir, session_id)
    if state is None:
        state = {
            "session_id": session_id,
            "workflow_id": workflow_id,
            "step": 0,
            "role_id": steps[0],
            "task": task,
            "handoff": None,
            "turn": 0,
            "completed": False,
        }

    suggestion = suggest_role(task, kdir)

    if state.get("completed") and not (
        auto_role and float(suggestion.get("confidence") or 0.0) >= SUGGESTION_THRESHOLD
    ):
        state["task"] = task
        state["updated_at"] = _utc_now()
        _remember_suggestion(state, suggestion)
        _save_state(ddir, session_id, state, experiment_id=experiment_id)
        return _attach_suggestion(_pack_response(state), suggestion, state.get("role_id"))

    if state.get("completed"):
        state["completed"] = False

    step = int(state.get("step", 0))
    role_id = state.get("role_id") or (steps[step] if step < len(steps) else steps[0])
    if auto_role and float(suggestion.get("confidence") or 0.0) >= SUGGESTION_THRESHOLD:
        suggested = suggestion.get("suggested_role")
        if suggested and suggested != role_id:
            role_id = suggested
            if suggested in steps:
                step = steps.index(suggested)
    handoff = state.get("handoff")

    pack = build_pack(kdir, role_id, task, budget_notes=4, handoff=handoff)
    if not pack.get("ok"):
        return {"ok": False, "error": pack.get("error", "pack failed")}

    pack_text = build_pack_text(
        workflow_id=state.get("workflow_id", workflow_id),
        step=step,
        role_id=role_id,
        forbidden=pack.get("forbidden", []),
        output_contract=pack.get("output_contract"),
        injected=pack.get("injected", []),
        omitted_ids=pack.get("omitted_ids", []),
        handoff=handoff,
    )

    state.update(
        {
            "session_id": session_id,
            "workflow_id": state.get("workflow_id", workflow_id),
            "step": step,
            "role_id": role_id,
            "task": task,
            "model_hint": pack.get("model_hint"),
            "output_contract": pack.get("output_contract"),
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "forbidden": pack.get("forbidden", []),
            "required_ids": pack.get("required_ids", []),
            "handoff": handoff,
            "pack_text": pack_text,
            "completed": False,
            "updated_at": _utc_now(),
        }
    )
    _remember_suggestion(state, suggestion)
    _save_state(ddir, session_id, state, experiment_id=experiment_id)
    return _attach_suggestion(_pack_response(state), suggestion, role_id)


def _remember_suggestion(state: dict[str, Any], suggestion: dict[str, Any]) -> None:
    state["suggested_role"] = suggestion.get("suggested_role")
    state["suggestion_confidence"] = suggestion.get("confidence")
    state["suggestion_signals"] = list(suggestion.get("matched_signals") or [])


def switch_session(
    session_id: str,
    role_id: str,
    *,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    sessions_dir: Path | None = None,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    worktree: Path | None = None,
    experiment_id: str | None = None,
) -> dict[str, Any]:
    """Switch a session to an active role without advancing the workflow via /handoff."""
    from .role_injection_export import discover_roles

    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    if worktree is not None:
        ddir = _resolve_session_data_dir(worktree=worktree)
    elif sessions_dir is not None:
        sd = Path(sessions_dir)
        ddir = sd.parent if sd.name == "role-sessions" else sd
        if sd.name != "role-sessions" and (sd / "role-sessions").is_dir():
            ddir = sd
    else:
        ddir = data_dir or (core_root / "data")
    steps = load_workflow_steps(kdir, workflow_id)
    active_roles = {d["id"] for d in discover_roles(kdir)}

    state = _load_state(ddir, session_id)
    if state is None:
        state = {
            "session_id": session_id,
            "workflow_id": workflow_id,
            "step": 0,
            "role_id": steps[0],
            "task": "",
            "handoff": None,
            "turn": 0,
            "completed": False,
        }

    target = (role_id or "").strip()
    if target.lower() == "auto":
        target = str(state.get("suggested_role") or "")
        if not target:
            suggestion = suggest_role(str(state.get("task") or ""), kdir)
            target = str(suggestion.get("suggested_role") or "")
    if target not in active_roles:
        return {"ok": False, "error": f"unknown role: {role_id}", "role_id": state.get("role_id")}

    step = int(state.get("step", 0))
    if target in steps:
        step = steps.index(target)
    task = str(state.get("task") or "")
    handoff = state.get("handoff")

    pack = build_pack(kdir, target, task, budget_notes=4, handoff=handoff)
    if not pack.get("ok"):
        return {"ok": False, "error": pack.get("error", "pack failed")}

    pack_text = build_pack_text(
        workflow_id=state.get("workflow_id", workflow_id),
        step=step,
        role_id=target,
        forbidden=pack.get("forbidden", []),
        output_contract=pack.get("output_contract"),
        injected=pack.get("injected", []),
        omitted_ids=pack.get("omitted_ids", []),
        handoff=handoff,
    )
    state.update(
        {
            "session_id": session_id,
            "step": step,
            "role_id": target,
            "model_hint": pack.get("model_hint"),
            "output_contract": pack.get("output_contract"),
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "forbidden": pack.get("forbidden", []),
            "required_ids": pack.get("required_ids", []),
            "pack_text": pack_text,
            "completed": False,
            "updated_at": _utc_now(),
        }
    )
    _save_state(ddir, session_id, state, experiment_id=experiment_id)
    resp = _pack_response(state)
    resp["switched_to"] = target
    return resp


def handoff_session(
    session_id: str,
    text: str,
    *,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    worktree: Path | None = None,
    experiment_id: str | None = None,
    dry_run: bool = False,
    repo: Path | None = None,
) -> dict[str, Any]:
    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    steps = load_workflow_steps(kdir, workflow_id)

    state = _load_state(ddir, session_id)
    if state is None:
        state = {
            "session_id": session_id,
            "workflow_id": workflow_id,
            "step": 0,
            "role_id": steps[0],
            "task": "",
            "handoff": None,
            "turn": 0,
            "completed": False,
        }

    wf_id = state.get("workflow_id", workflow_id)
    next_step = int(state.get("step", 0)) + 1

    if state.get("completed") or next_step >= len(steps):
        state.update(
            {
                "workflow_id": wf_id,
                "step": len(steps),
                "role_id": None,
                "model_hint": None,
                "output_contract": None,
                "injected_ids": [],
                "omitted_ids": [],
                "forbidden": [],
                "required_ids": [],
                "handoff": text,
                "pack_text": f"Workflow {wf_id} is complete. No further role step is active.",
                "completed": True,
                "updated_at": _utc_now(),
            }
        )
        _save_state(ddir, session_id, state, experiment_id=experiment_id)
        resp = _pack_response(state)
        hook_result = _execute_completion_hook(
            kdir,
            wf_id,
            repo=repo or worktree,
            dry_run=dry_run,
        )
        if hook_result is not None:
            resp["completion_hook"] = hook_result
        return resp

    next_role = steps[next_step]
    pack = build_pack(kdir, next_role, "", budget_notes=4, handoff=text)
    if not pack.get("ok"):
        return {"ok": False, "error": pack.get("error", "pack failed")}

    pack_text = build_pack_text(
        workflow_id=wf_id,
        step=next_step,
        role_id=next_role,
        forbidden=pack.get("forbidden", []),
        output_contract=pack.get("output_contract"),
        injected=pack.get("injected", []),
        omitted_ids=pack.get("omitted_ids", []),
        handoff=text,
    )

    state.update(
        {
            "workflow_id": wf_id,
            "step": next_step,
            "role_id": next_role,
            "model_hint": pack.get("model_hint"),
            "output_contract": pack.get("output_contract"),
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "forbidden": pack.get("forbidden", []),
            "required_ids": pack.get("required_ids", []),
            "handoff": text,
            "pack_text": pack_text,
            "completed": False,
            "updated_at": _utc_now(),
        }
    )
    _save_state(ddir, session_id, state, experiment_id=experiment_id)
    return _pack_response(state)


def record_session(
    session_id: str,
    actions: list[Any],
    *,
    shell_ran: bool = False,
    pack_unavailable: bool = False,
    data_dir: Path | None = None,
    worktree: Path | None = None,
    experiment_id: str | None = None,
) -> dict[str, Any]:
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)

    state = _load_state(ddir, session_id)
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

    mapped_actions, detected_shell = _normalize_actions(actions)
    any_shell = shell_ran or detected_shell

    forbidden = list(state.get("forbidden") or [])
    required_ids = list(state.get("required_ids") or [])
    injected_ids = list(state.get("injected_ids") or [])

    if pack_unavailable:
        alignment = {
            "in_scope": False,
            "reasons": ["role pack unavailable"],
            "missing_required": required_ids,
            "violations": [],
        }
    else:
        alignment = score_alignment(forbidden, mapped_actions, required_ids, injected_ids)

    reasons = list(alignment.get("reasons") or [])
    if any_shell:
        reasons.append("Shell command ran (not classified in this pass).")
    alignment["reasons"] = reasons

    passed = bool(alignment["in_scope"])
    turn = int(state.get("turn", 0)) + 1
    state["turn"] = turn
    state["last_alignment"] = alignment
    state["updated_at"] = _utc_now()
    _save_state(ddir, session_id, state, experiment_id=experiment_id)

    role_id = state.get("role_id") or "workflow-complete"
    task_id = str(state.get("task") or "")[:80]
    run_id = f"run-{_safe_session_filename(session_id)}-{turn}"
    ts = _utc_now()

    row = {
        "id": run_id,
        "name": task_id,
        "agent_id": role_id,
        "task_id": task_id,
        "passed": passed,
        "score": 1.0 if passed else 0.0,
        "faults": [] if passed else ["role-injection"],
        "reason": "; ".join(reasons) if reasons else ("in scope" if passed else "role injection missed"),
        "timestamp": ts,
        "spans": [
            {
                "event": "span_end",
                "name": "role_pack",
                "span_id": f"{run_id}-pack",
                "injected_ids": injected_ids,
            },
            {
                "event": "span_end",
                "name": "scope_check",
                "span_id": f"{run_id}-scope",
            },
        ],
    }

    exp_tag = experiment_id or state.get("experiment_id")
    if exp_tag:
        row["experiment_id"] = exp_tag

    rpath = _runs_path(ddir)
    rpath.parent.mkdir(parents=True, exist_ok=True)
    with rpath.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")

    return row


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
    return _pack_response(state)


def run_completion_hook_session(
    session_id: str,
    *,
    knowledge_dir: Path | None = None,
    data_dir: Path | None = None,
    workflow_id: str = DEFAULT_WORKFLOW_ID,
    worktree: Path | None = None,
    repo: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run the configured workflow on_complete hook for a session."""
    core_root = find_core_root()
    kdir = knowledge_dir or (core_root / "knowledge")
    ddir = _resolve_session_data_dir(data_dir=data_dir, worktree=worktree)
    state = _load_state(ddir, session_id)
    wf_id = str((state or {}).get("workflow_id") or workflow_id)

    hook_result = _execute_completion_hook(
        kdir,
        wf_id,
        repo=repo or worktree,
        dry_run=dry_run,
    )
    if hook_result is None:
        hook_result = {"status": "skipped", "reason": "no on_complete hook configured"}

    return {
        "ok": True,
        "session_id": session_id,
        "workflow_id": wf_id,
        "completion_hook": hook_result,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.session_hook")
    parser.add_argument("--knowledge-dir", type=Path, default=None)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--worktree", type=Path, default=None)
    parser.add_argument("--experiment-id", type=str, default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_admit = sub.add_parser("admit")
    p_admit.add_argument("--session", required=True)
    p_admit.add_argument("--task", required=True)
    p_admit.add_argument("--auto-role", action="store_true")

    p_suggest = sub.add_parser("suggest-role")
    p_suggest.add_argument("--task", required=True)
    p_suggest.add_argument("--knowledge-dir", type=Path, default=None)

    p_switch = sub.add_parser("switch")
    p_switch.add_argument("--session", required=True)
    p_switch.add_argument("--role", required=True)
    p_switch.add_argument("--knowledge-dir", type=Path, default=None)
    p_switch.add_argument("--sessions-dir", type=Path, default=None)

    p_handoff = sub.add_parser("handoff")
    p_handoff.add_argument("--session", required=True)
    p_handoff.add_argument("--text", required=True)
    p_handoff.add_argument("--dry-run", action="store_true")

    p_completion = sub.add_parser("completion-hook")
    p_completion.add_argument("--session", required=True)
    p_completion.add_argument("--dry-run", action="store_true")
    p_completion.add_argument("--repo", type=Path, default=None)

    p_record = sub.add_parser("record")
    p_record.add_argument("--session", required=True)
    p_record.add_argument("--actions", required=True)
    p_record.add_argument("--shell-ran", action="store_true")
    p_record.add_argument("--pack-unavailable", action="store_true")

    p_show = sub.add_parser("show")
    p_show.add_argument("--session", required=True)

    args = parser.parse_args(argv)

    if args.cmd == "admit":
        out = admit_session(
            args.session,
            args.task,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            auto_role=bool(getattr(args, "auto_role", False)),
            worktree=args.worktree,
            experiment_id=args.experiment_id,
        )
    elif args.cmd == "suggest-role":
        out = suggest_role(args.task, knowledge_dir=args.knowledge_dir or args.knowledge_dir)
        print(json.dumps(out, indent=2))
        return 0
    elif args.cmd == "switch":
        out = switch_session(
            args.session,
            args.role,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            sessions_dir=args.sessions_dir,
            worktree=args.worktree,
            experiment_id=args.experiment_id,
        )
    elif args.cmd == "handoff":
        out = handoff_session(
            args.session,
            args.text,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            worktree=args.worktree,
            experiment_id=args.experiment_id,
            dry_run=bool(getattr(args, "dry_run", False)),
        )
    elif args.cmd == "completion-hook":
        out = run_completion_hook_session(
            args.session,
            knowledge_dir=args.knowledge_dir,
            data_dir=args.data_dir,
            worktree=args.worktree,
            repo=args.repo,
            dry_run=bool(getattr(args, "dry_run", False)),
        )
    elif args.cmd == "record":
        try:
            raw_actions = json.loads(args.actions)
            if not isinstance(raw_actions, list):
                raw_actions = [raw_actions]
        except Exception:
            raw_actions = [args.actions]
        out = record_session(
            args.session,
            raw_actions,
            shell_ran=args.shell_ran,
            pack_unavailable=args.pack_unavailable,
            data_dir=args.data_dir,
            worktree=args.worktree,
            experiment_id=args.experiment_id,
        )
    elif args.cmd == "show":
        out = show_session(
            args.session,
            data_dir=args.data_dir,
            worktree=args.worktree,
        )
    else:
        return 2

    print(json.dumps(out))
    return 0 if out.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())

