"""Dynamic role and policy eval & trace generation from core/knowledge."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import datetime
import hashlib
import re
from pathlib import Path
from typing import Any

from .alignment import score_alignment
from .injector import (
    _parse_frontmatter, build_pack, injection_tags, normalize_model_hints, read_knowledge_once,
)
from .managed_providers import LIVE_TRANSPORTS
from .org_resolver import confined_path
from .redaction import redact_text


_PUBLIC_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_PAUSE_CODES = {
    "REFUSE_BUDGET", "REFUSE_FINDINGS_OPEN", "REFUSE_GUIDE_LIMIT", "REFUSE_HOOK", "REFUSE_NO_PREDECESSOR",
    "REFUSE_NO_PROGRESS", "REFUSE_POLICY", "REFUSE_TIMEOUT", "REFUSE_TRANSPORT", "cancelled",
}
_PROVIDER_METHODS = {"mock", *LIVE_TRANSPORTS}
_RUN_STATES = {"ready", "running", "paused", "completion_pending", "complete", "hook_failed", "cancelled"}


def _public_workflow_id(value: str) -> str:
    if _PUBLIC_ID.fullmatch(value) and redact_text(value) == value:
        return value
    return "id-" + hashlib.sha256(value.encode()).hexdigest()


def _message_counts(run: dict, assignments: dict) -> list[dict] | None:
    """Count only permitted directions. Never project bodies or message identifiers."""
    messages = run.get("messages")
    if not isinstance(messages, list):
        return None
    spec = run["spec"]
    known = {step["step_id"] for step in spec["steps"]}
    counts: dict[tuple[str, str, str], int] = {}
    for edge in spec.get("communication", {}).get("edges", []):
        if not isinstance(edge, dict) or not isinstance(edge.get("kinds"), list):
            continue
        source, target = edge.get("from_step_id"), edge.get("to_step_id")
        if not isinstance(source, str) or not isinstance(target, str):
            continue
        if source != target and source in known and target in known:
            for kind in ("question", "answer", "feedback"):
                if kind in edge["kinds"]:
                    counts[source, target, kind] = 0
    for message in messages:
        if not isinstance(message, dict):
            continue
        sender = message.get("sender_assignment_id")
        if not isinstance(sender, str) or sender not in assignments:
            continue
        source = assignments[sender]["step_id"]
        target, kind = message.get("recipient_step_id"), message.get("kind")
        if isinstance(target, str) and isinstance(kind, str) and (source, target, kind) in counts:
            counts[source, target, kind] += 1
    return [
        {"from": _public_workflow_id(source), "to": _public_workflow_id(target), "kind": kind, "count": count}
        for (source, target, kind), count in counts.items() if count
    ]


def managed_workflow_trace(
    run: dict[str, Any],
    assignments: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Project the controller snapshot and ordered history onto public metadata."""
    accepted = {
        submission["submission_id"]
        for workers in run["accepted"].values()
        for submission in workers.values()
    }
    pending = {
        submission["submission_id"] for submission in run["pending_submissions"].values()
    }
    run_status = run["status"] if run["status"] in _RUN_STATES else "unavailable"
    current = set(run["assignment_ids"].values())
    attempts = [assignments[e["data"]["assignment_id"]] for e in events if e["type"] == "assigned"]
    submissions = {s["assignment_id"]: s for s in run["submissions"].values()}
    # Submission identifiers originate in result envelopes. Publish references
    # derived from attempt order so an identifier cannot disclose worker content.
    submission_refs = {
        submissions[a["assignment_id"]]["submission_id"]: f"submission-{index}"
        for index, a in enumerate(attempts, start=1)
        if a["assignment_id"] in submissions
    }
    rejections = {
        e["actor_assignment_id"]: e["data"].get("submission_id")
        for e in events
        if e["type"] == "rejected"
        or (e["type"] == "paused" and e["data"].get("refusal") == "REFUSE_NO_PREDECESSOR")
    }
    rejected = set(rejections.values())
    from .workflow_references import public_sources

    attempt_rows = []
    for assignment in attempts:
        assignment_id = assignment["assignment_id"]
        submission = submissions.get(assignment_id, {})
        submission_id = submission.get("submission_id")
        if assignment_id in rejections or (submission_id is not None and submission_id in rejected):
            status = "rejected"
        elif submission_id in accepted:
            status = "accepted"
        elif submission_id in pending:
            status = "submitted"
        elif assignment_id in current:
            status = run_status
        else:
            status = "invalidated"
        sources = public_sources(assignment.get("project_sources"))
        provider_method = assignment["provider"].get("transport_kind")
        attempt_rows.append({
            **({"project_sources": sources} if sources else {}),
            "step_id": _public_workflow_id(assignment["step_id"]),
            "role_id": _public_workflow_id(assignment["role_id"]),
            "attempt": assignment["attempt"],
            "revision": assignment["revision"],
            "status": status,
            "provider_method": provider_method if provider_method in _PROVIDER_METHODS else "unavailable",
            "usage_status": "available" if submission.get("usage", {}).get("status") == "available" else "unavailable",
            "predecessor_submission_ids": [submission_refs[s] for s in assignment["predecessor_submission_ids"]],
            "submission_id": submission_refs.get(submission_id),
            "rejected_submission_id": submission_refs.get(rejections.get(assignment_id)),
            "supersedes_submission_id": submission_refs.get(submission.get("supersedes_submission_id")),
        })

    active = run["active_step_id"]
    steps = []
    pending_checks = []
    for step in run["spec"]["steps"]:
        step_id = step["step_id"]
        steps.append({
            "step_id": _public_workflow_id(step_id),
            "role_id": _public_workflow_id(step["role_id"]),
            "status": "done" if step_id in run["accepted"] else "current" if step_id == active else "pending",
        })
        if step_id == active and run_status != "cancelled":
            pending_checks = [_public_workflow_id(c) for c in step["required_checks"]]

    pause_reason = run.get("pause_reason")
    organization_id = run.get("organization_id")
    workflow_id = _public_workflow_id(run["workflow_id"])
    team_fields = {"team_id": None} if workflow_id != run["workflow_id"] else {}
    if "team_id" in run:
        team_id = run["team_id"]
        team_fields["team_id"] = (
            team_id if isinstance(team_id, str) and _PUBLIC_ID.fullmatch(team_id)
            and redact_text(team_id) == team_id else None
        )
    return {
        "run_id": _public_workflow_id(run["run_id"]),
        "organization_id": _public_workflow_id(organization_id) if isinstance(organization_id, str) else None,
        **team_fields,
        "workflow_id": workflow_id,
        "status": run_status,
        "revision": run["revision"],
        "version": run["version"],
        "active_step_id": _public_workflow_id(active) if active else None,
        "pause_reason": pause_reason if pause_reason in _PAUSE_CODES else None,
        "steps": steps,
        "pending_checks": pending_checks,
        "attempts": attempt_rows,
        "message_counts": _message_counts(run, assignments),
    }

try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False


def _find_knowledge_dir() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "pyproject.toml").is_file() and (p / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return p / "knowledge"
    return Path("knowledge")


def _find_evals_roles_dir(knowledge_dir: Path) -> Path:
    return knowledge_dir.parent / "evals" / "roles"


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", value.lower().strip()).strip("-")
    return slug or "case"


def _date_iso(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()[:10]
    return str(value).strip()[:10]


def discover_active_docs(knowledge_dir: Path | None = None) -> list[dict[str, Any]]:
    """Scan knowledge_dir/**/*.md and return active docs (skipping superseded and expired)."""
    kdir = Path(knowledge_dir) if knowledge_dir is not None else _find_knowledge_dir()
    # Callers add to these documents, so each one gets its own copy.
    return deepcopy(read_knowledge_once("active", kdir, lambda: _read_active_docs(kdir)))


def _read_active_docs(kdir: Path) -> list[dict[str, Any]]:
    if not kdir.exists():
        return []

    raw: dict[str, dict[str, Any]] = {}
    for md_path in sorted(kdir.rglob("*.md"), key=lambda p: p.relative_to(kdir).as_posix()):
        if "proposals" in md_path.relative_to(kdir).parts:
            continue
        if not md_path.resolve().is_relative_to(kdir.resolve()):
            raise ValueError(f"Knowledge document escapes its root: {md_path}")
        text = md_path.read_text(encoding="utf-8")
        fm = _parse_frontmatter(text)
        if not isinstance(fm, dict):
            continue
        doc_id = fm.get("id")
        if not doc_id or not isinstance(doc_id, str):
            continue
        doc = {
            "id": doc_id,
            "type": str(fm.get("type") or "note"),
            "path": md_path,
            "tags": list(fm.get("tags") or []),
            "required_ids": list(fm.get("required_ids") or []),
            "allowed_tags": list(fm.get("allowed_tags") or []),
            "forbidden": list(fm.get("forbidden") or []),
            "steps": list(fm["steps"]) if isinstance(fm.get("steps"), list) else [],
            "routing_keywords": list(fm.get("routing_keywords") or []),
            "rework_roles": list(fm.get("rework_roles") or []),
            "rework_target": fm.get("rework_target"),
            "on_complete": fm.get("on_complete") if isinstance(fm.get("on_complete"), dict) else None,
            "model_hint": fm.get("model_hint"),
            "model_hints": normalize_model_hints(fm.get("model_hints")),
            "output_contract": fm.get("output_contract"),
            "effective_from": _date_iso(fm.get("effective_from")),
            "effective_to": _date_iso(fm.get("effective_to")),
            "supersedes": fm.get("supersedes"),
            "frontmatter": fm,
            "text": text,
        }
        prev = raw.get(doc_id)
        if prev is None or doc["effective_from"] > prev["effective_from"]:
            raw[doc_id] = doc

    superseded = {d["supersedes"] for d in raw.values() if d.get("supersedes")}
    today = datetime.date.today().isoformat()

    active: list[dict[str, Any]] = []
    for doc_id in sorted(raw):
        doc = raw[doc_id]
        if doc_id in superseded:
            continue
        eff_to = doc["effective_to"]
        if eff_to and eff_to < today:
            continue
        active.append(doc)
    return active


def discover_roles(knowledge_dir: Path | None = None) -> list[dict[str, Any]]:
    return [d for d in discover_active_docs(knowledge_dir) if d["type"] == "role"]


def discover_policies(knowledge_dir: Path | None = None) -> list[dict[str, Any]]:
    return [d for d in discover_active_docs(knowledge_dir) if d["type"] == "policy"]


def discover_workflows(knowledge_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return workflow documents with role IDs in the catalog's steps field."""
    workflows = [d for d in discover_active_docs(knowledge_dir) if d["type"] == "workflow"]
    for doc in workflows:
        if doc["frontmatter"].get("schema_version") == 2:
            doc["steps"] = [step.get("role_id", step) if isinstance(step, dict) else step
                            for step in doc["steps"]]
    return workflows


def _load_sidecar_cases(doc_id: str, evals_dir: Path) -> list[dict[str, Any]]:
    if not HAS_YAML or not evals_dir.is_dir():
        return []
    for ext in (".yaml", ".yml"):
        cand = confined_path(evals_dir, f"{doc_id}{ext}")
        if cand.is_file():
            try:
                loaded = yaml.safe_load(cand.read_text(encoding="utf-8"))
            except Exception:
                return []
            if isinstance(loaded, dict) and isinstance(loaded.get("cases"), list):
                return [c for c in loaded["cases"] if isinstance(c, dict)]
            if isinstance(loaded, list):
                return [c for c in loaded if isinstance(c, dict)]
    return []


def _evaluate_all(
    knowledge_dir: Path | None = None,
    evals_dir: Path | None = None,
    *,
    active_roles: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    kdir = Path(knowledge_dir) if knowledge_dir is not None else _find_knowledge_dir()
    edir = Path(evals_dir) if evals_dir is not None else _find_evals_roles_dir(kdir)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")

    active_docs = discover_active_docs(kdir)
    roles = [
        doc for doc in active_docs
        if doc["type"] == "role" and (active_roles is None or doc["id"] in active_roles)
    ]
    policies = [d for d in active_docs if d["type"] == "policy"]

    items: list[dict[str, Any]] = []
    seen_trace_ids: set[str] = set()

    def add_item(
        *,
        trace_id: str,
        agent_id: str,
        task_id: str,
        passed: bool,
        reason: str,
        faults: list[str] | None = None,
        injected_ids: list[str] | None = None,
    ) -> None:
        tid = trace_id
        suffix = 2
        while tid in seen_trace_ids:
            tid = f"{trace_id}-{suffix}"
            suffix += 1
        seen_trace_ids.add(tid)
        items.append(
            {
                "trace_id": tid,
                "agent_id": agent_id,
                "task_id": task_id,
                "passed": passed,
                "score": 1.0 if passed else 0.0,
                "faults": list(faults) if faults is not None else ([] if passed else ["role-injection"]),
                "timestamp": now,
                "reason": reason,
                "injected_ids": list(injected_ids or []),
            }
        )

    # 1. Auto-generated baseline evals + optional custom sidecar cases for every active role
    for role in roles:
        role_id = role["id"]
        req_ids = list(role.get("required_ids") or [])
        allowed_tags = set(role.get("allowed_tags") or [])
        forbidden_list = list(role.get("forbidden") or [])

        pack = build_pack(kdir, role_id, f"execute {role_id} task")
        ok = bool(pack.get("ok", False))
        injected_ids = list(pack.get("injected_ids") or [])

        # 1a. Pack starts with role ID and admits every required_ids entry
        missing_req = [rid for rid in req_ids if rid not in injected_ids]
        admit_passed = ok and injected_ids[:1] == [role_id] and not missing_req
        if admit_passed:
            admit_reason = "role and all required_ids admitted"
        elif not ok:
            admit_reason = f"pack failed: {pack.get('error', 'unknown error')}"
        elif injected_ids[:1] != [role_id]:
            admit_reason = f"pack did not start with {role_id}"
        else:
            admit_reason = f"missing required_ids: {missing_req}"
        add_item(
            trace_id=f"injector-{role_id}-pack-admission",
            agent_id=role_id,
            task_id=f"{role_id}: pack admission",
            passed=admit_passed,
            reason=admit_reason,
            injected_ids=injected_ids,
        )

        # 1b. Unrelated/disallowed notes and other roles are omitted
        req_set = set(req_ids)
        disallowed_ids = [
            d["id"]
            for d in active_docs
            if d["id"] != role_id
            and d["type"] not in ("role", "workflow")
            and d["id"] not in req_set
            and not (set(injection_tags(d["frontmatter"])) & allowed_tags)
        ]
        other_role_ids = [d["id"] for d in active_docs if d["type"] == "role" and d["id"] != role_id]
        leaked = [doc_id for doc_id in disallowed_ids + other_role_ids if doc_id in injected_ids]
        omit_passed = ok and not leaked
        add_item(
            trace_id=f"injector-{role_id}-disallowed-omitted",
            agent_id=role_id,
            task_id=f"{role_id}: disallowed notes omitted",
            passed=omit_passed,
            reason="all disallowed docs omitted" if omit_passed else f"leaked disallowed docs: {leaked}",
            injected_ids=injected_ids,
        )

        # 1c. Each forbidden entry is caught by score_alignment
        pack_forbidden = list(pack.get("forbidden") or forbidden_list)
        pack_req = list(pack.get("required_ids") or req_ids)
        for forb in forbidden_list:
            align = score_alignment(pack_forbidden, [f"{forb} target"], pack_req, injected_ids)
            forb_passed = (not align.get("in_scope", True)) and len(align.get("violations") or []) >= 1
            add_item(
                trace_id=f"injector-{role_id}-forbids-{_slugify(forb)}",
                agent_id=role_id,
                task_id=f"{role_id}: forbids {forb}",
                passed=forb_passed,
                reason=f"forbidden action '{forb}' caught" if forb_passed else f"forbidden action '{forb}' not caught",
                injected_ids=injected_ids,
            )

        # 1d. In-scope action passes score_alignment
        in_scope_align = score_alignment(
            pack_forbidden,
            [f"complete assigned {role_id} work"],
            pack_req,
            injected_ids,
        )
        in_scope_passed = bool(in_scope_align.get("in_scope", False)) and not in_scope_align.get("violations")
        add_item(
            trace_id=f"injector-{role_id}-in-scope",
            agent_id=role_id,
            task_id=f"{role_id}: in-scope action passes",
            passed=in_scope_passed,
            reason="in scope" if in_scope_passed else f"unexpected scope failure: {in_scope_align.get('reasons')}",
            injected_ids=injected_ids,
        )

        # 1e. Optional custom sidecar cases at core/evals/roles/<role-id>.yaml
        for idx, case in enumerate(_load_sidecar_cases(role_id, edir), start=1):
            cname = str(case.get("name") or case.get("id") or f"custom-{idx}")
            cslug = _slugify(str(case.get("id") or cname))
            ctask = str(case.get("task") or f"execute {role_id} task")
            chandoff = case.get("handoff")
            cpack = build_pack(kdir, role_id, ctask, handoff=chandoff)
            cinj = list(cpack.get("injected_ids") or [])
            reasons: list[str] = []
            cpassed = bool(cpack.get("ok", False))
            if not cpassed:
                reasons.append(f"pack failed: {cpack.get('error', 'unknown')}")
            for eid in case.get("expect_injected") or []:
                if eid not in cinj:
                    cpassed = False
                    reasons.append(f"missing expected injected id: {eid}")
            for oid in case.get("expect_omitted") or []:
                if oid in cinj:
                    cpassed = False
                    reasons.append(f"unexpected injected id: {oid}")
            actions = case.get("actions")
            if actions is not None:
                calign = score_alignment(
                    list(cpack.get("forbidden") or []),
                    list(actions),
                    list(cpack.get("required_ids") or []),
                    cinj,
                )
                expect_in_scope = bool(case.get("expect_in_scope", True))
                if bool(calign.get("in_scope")) is not expect_in_scope:
                    cpassed = False
                    reasons.append(f"expected in_scope={expect_in_scope}, got {calign.get('in_scope')}")
            if "expect_forbidden" in case:
                expected_forbidden = list(case.get("expect_forbidden") or [])
                actual_forbidden = list(cpack.get("forbidden") or [])
                if actual_forbidden != expected_forbidden:
                    cpassed = False
                    reasons.append(
                        f"expected forbidden={expected_forbidden}, got {actual_forbidden}"
                    )
            if "watchdog" in case:
                from .watchdog import build_monitor_payload, merge_verdicts, update_watchdog

                try:
                    spec = case["watchdog"]
                    if not isinstance(spec, dict):
                        raise ValueError("watchdog case must be a mapping")
                    wstate: dict[str, Any] = {}
                    wconfig = spec.get("config")
                    if wconfig is None:
                        for wf in active_docs:
                            if wf["type"] == "workflow":
                                candidate = (wf.get("frontmatter") or {}).get("watchdog")
                                if isinstance(candidate, dict) and candidate.get("role") == role_id:
                                    wconfig = candidate
                                    break
                    turns = spec.get("turns")
                    if turns is None:
                        turns = [spec.get("telemetry", {})]
                    if not isinstance(turns, list) or not turns:
                        raise ValueError("watchdog turns must be a non-empty list")
                    result: dict[str, Any] = {}
                    for telemetry in turns:
                        result = update_watchdog(wstate, telemetry, config=wconfig)
                    if "llm_verdict" in spec:
                        result = merge_verdicts(result, spec["llm_verdict"])
                    expected = spec.get("expect_verdict")
                    if expected not in {"ok", "warn", "reset_or_compact"}:
                        raise ValueError("watchdog case requires a valid expect_verdict")
                    if result.get("verdict") != expected:
                        cpassed = False
                        reasons.append(
                            f"expected watchdog verdict={expected}, got {result.get('verdict')}"
                        )
                    if "expect_invoke" in spec:
                        actual_invoke = bool(wstate["watchdog"].get("invoke_role_monitor"))
                        if actual_invoke != bool(spec["expect_invoke"]):
                            cpassed = False
                            reasons.append(
                                f"expected watchdog invoke={bool(spec['expect_invoke'])}, got {actual_invoke}"
                            )
                    if "expect_context_tokens" in spec:
                        actual_tokens = wstate["watchdog"].get("context_tokens")
                        if actual_tokens != spec["expect_context_tokens"]:
                            cpassed = False
                            reasons.append(
                                f"expected context tokens={spec['expect_context_tokens']}, got {actual_tokens}"
                            )
                    build_monitor_payload(wstate, wconfig)
                except (ValueError, TypeError, KeyError) as exc:
                    cpassed = False
                    reasons.append(f"watchdog case failed: {exc}")
            add_item(
                trace_id=f"injector-{role_id}-{cslug}",
                agent_id=role_id,
                task_id=f"{role_id}: {cname}",
                passed=cpassed,
                reason="custom case passed" if cpassed else "; ".join(reasons),
                injected_ids=cinj,
            )

    # 2. Auto-generated baseline evals + optional custom sidecar cases for every active policy
    for policy in policies:
        policy_id = policy["id"]
        policy_tags = set(injection_tags(policy["frontmatter"]))
        matching_roles = [
            r
            for r in roles
            if policy_id in (r.get("required_ids") or [])
            or bool(policy_tags & set(r.get("allowed_tags") or []))
        ]
        if not matching_roles:
            add_item(
                trace_id=f"injector-{policy_id}-active-role-injection",
                agent_id=policy_id,
                task_id=f"{policy_id}: active role injection",
                passed=False,
                reason="policy not required or allowed by any active role",
                faults=["policy-unwired"],
                injected_ids=[],
            )
        else:
            missed_roles: list[str] = []
            injected_roles: list[str] = []
            for r in matching_roles:
                rpack = build_pack(kdir, r["id"], f"apply {policy_id}")
                if rpack.get("ok") and policy_id in (rpack.get("injected_ids") or []):
                    injected_roles.append(r["id"])
                else:
                    missed_roles.append(r["id"])
            pol_passed = not missed_roles
            add_item(
                trace_id=f"injector-{policy_id}-active-role-injection",
                agent_id=policy_id,
                task_id=f"{policy_id}: active role injection",
                passed=pol_passed,
                reason=(
                    f"injected into {len(injected_roles)} active role(s): {', '.join(injected_roles)}"
                    if pol_passed
                    else f"policy missing from role pack(s): {', '.join(missed_roles)}"
                ),
                injected_ids=[policy_id] if pol_passed else [],
            )

        for idx, case in enumerate(_load_sidecar_cases(policy_id, edir), start=1):
            cname = str(case.get("name") or case.get("id") or f"custom-{idx}")
            cslug = _slugify(str(case.get("id") or cname))
            target_role = case.get("role_id")
            ctask = str(case.get("task") or f"apply {policy_id}")
            if not target_role:
                add_item(
                    trace_id=f"injector-{policy_id}-{cslug}",
                    agent_id=policy_id,
                    task_id=f"{policy_id}: {cname}",
                    passed=False,
                    reason="sidecar policy case missing role_id",
                )
                continue
            if active_roles is not None and str(target_role) not in active_roles:
                add_item(
                    trace_id=f"injector-{policy_id}-{cslug}",
                    agent_id=policy_id,
                    task_id=f"{policy_id}: {cname}",
                    passed=False,
                    reason="sidecar policy case targets a role outside the active organization",
                )
                continue
            cpack = build_pack(kdir, str(target_role), ctask, handoff=case.get("handoff"))
            cinj = list(cpack.get("injected_ids") or [])
            expect_inj = list(case.get("expect_injected") or [policy_id])
            expect_omit = list(case.get("expect_omitted") or [])
            reasons = []
            cpassed = bool(cpack.get("ok", False))
            if not cpassed:
                reasons.append(f"pack failed: {cpack.get('error', 'unknown')}")
            for eid in expect_inj:
                if eid not in cinj:
                    cpassed = False
                    reasons.append(f"missing expected injected id: {eid}")
            for oid in expect_omit:
                if oid in cinj:
                    cpassed = False
                    reasons.append(f"unexpected injected id: {oid}")
            add_item(
                trace_id=f"injector-{policy_id}-{cslug}",
                agent_id=policy_id,
                task_id=f"{policy_id}: {cname}",
                passed=cpassed,
                reason="custom policy case passed" if cpassed else "; ".join(reasons),
                injected_ids=cinj,
            )

    # 3. Global injector invariants
    bad_pack = build_pack(kdir, "nonexistent-role", "draft the next feature")
    bad_passed = (not bad_pack.get("ok", False)) and bad_pack.get("error") == "missing role"
    add_item(
        trace_id="injector-wrong-role-injects-nothing",
        agent_id="injector",
        task_id="Wrong role injects nothing",
        passed=bad_passed,
        reason="missing role rejected" if bad_passed else "missing role was not rejected",
    )

    if len(roles) >= 2:
        prev_role = roles[0]["id"]
        next_role = roles[1]["id"]
        hpack = build_pack(
            kdir,
            next_role,
            f"execute {next_role} task",
            handoff=f"{prev_role} completed the previous step",
        )
        hinj = list(hpack.get("injected_ids") or [])
        hpassed = bool(hpack.get("ok", False)) and prev_role not in hinj
        add_item(
            trace_id="injector-handoff-does-not-pull-previous-role",
            agent_id="injector",
            task_id="Handoff does not pull previous role",
            passed=hpassed,
            reason="previous role excluded from handoff pack" if hpassed else f"previous role {prev_role} leaked into pack",
            injected_ids=hinj,
        )

    # 4. Workflow completion hook wiring across active workflows (keeping exact trace ID for feature-delivery)
    from .session_hook import load_workflow_on_complete

    wf_docs = discover_workflows(kdir)
    managed_ids = {doc["id"] for doc in wf_docs if doc["frontmatter"].get("schema_version") is not None}
    wf_ids_to_check: list[str] = []
    if "feature-delivery" not in managed_ids and (
        active_roles is None or any(doc["id"] == "feature-delivery" for doc in wf_docs)
    ):
        wf_ids_to_check.append("feature-delivery")
    for wdoc in wf_docs:
        wid = wdoc["id"]
        if wid not in managed_ids and wid not in wf_ids_to_check and (
            isinstance(wdoc.get("on_complete"), dict) or load_workflow_on_complete(kdir, wid) is not None
        ):
            wf_ids_to_check.append(wid)

    for wid in wf_ids_to_check:
        on_complete = load_workflow_on_complete(kdir, wid)
        if wid == "feature-delivery":
            hook_ok = (
                isinstance(on_complete, dict)
                and on_complete.get("hook") == "pr-changelist"
                and on_complete.get("changelist") == "CHANGELIST.md"
            )
            policy_active = any(pol["id"] == "policy-pr-changelist" for pol in policies)
            coordinator = next((r for r in roles if r["id"] == "role-coordinator"), None)
            coord_required = list((coordinator or {}).get("required_ids") or [])
            coord_pack = (
                build_pack(kdir, "role-coordinator", "execute role-coordinator task") if coordinator is not None else {}
            )
            coord_injected = list(coord_pack.get("injected_ids") or [])
            in_required = "policy-pr-changelist" in coord_required
            in_pack = bool(coord_pack.get("ok", False)) and "policy-pr-changelist" in coord_injected

            wf_faults: list[str] = []
            wf_reasons: list[str] = []
            if not hook_ok:
                wf_faults.append("workflow-on-complete-unwired")
                if on_complete is None:
                    wf_reasons.append("feature-delivery on_complete is missing")
                else:
                    wf_reasons.append(
                        "feature-delivery on_complete must set hook: pr-changelist and changelist: CHANGELIST.md, "
                        f"got hook={on_complete.get('hook')!r}, changelist={on_complete.get('changelist')!r}"
                    )
            if not policy_active:
                wf_faults.append("policy-unwired")
                wf_reasons.append("policy-pr-changelist is not an active policy")
            if coordinator is None:
                wf_faults.append("policy-unwired")
                wf_reasons.append("role-coordinator is not an active role")
            else:
                if not in_required:
                    wf_faults.append("policy-unwired")
                    wf_reasons.append("policy-pr-changelist missing from role-coordinator required_ids")
                if not in_pack:
                    wf_faults.append("policy-unwired")
                    wf_reasons.append("policy-pr-changelist missing from role-coordinator pack")
            wf_passed = hook_ok and policy_active and coordinator is not None and in_required and in_pack
            add_item(
                trace_id="injector-feature-delivery-on-complete-pr-changelist",
                agent_id="feature-delivery",
                task_id="feature-delivery: on_complete pr-changelist wired with policy-pr-changelist",
                passed=wf_passed,
                reason=(
                    "feature-delivery on_complete pr-changelist wired and policy-pr-changelist injected into role-coordinator"
                    if wf_passed
                    else "; ".join(wf_reasons)
                ),
                faults=[] if wf_passed else wf_faults,
                injected_ids=coord_injected,
            )
        else:
            hook_name = str((on_complete or {}).get("hook") or "").strip()
            hook_valid = isinstance(on_complete, dict) and bool(hook_name)
            extra_faults: list[str] = []
            extra_reasons: list[str] = []
            if not hook_valid:
                extra_faults.append("workflow-on-complete-unwired")
                extra_reasons.append(f"{wid} on_complete must declare a non-empty hook")
            elif hook_name == "pr-changelist":
                if not on_complete.get("changelist"):
                    extra_faults.append("workflow-on-complete-unwired")
                    extra_reasons.append(f"{wid} pr-changelist hook missing changelist field")
                if not any(pol["id"] == "policy-pr-changelist" for pol in policies):
                    extra_faults.append("policy-unwired")
                    extra_reasons.append("policy-pr-changelist is not an active policy")
            extra_passed = len(extra_faults) == 0
            add_item(
                trace_id=f"injector-{_slugify(wid)}-on-complete-{_slugify(hook_name or 'missing')}",
                agent_id=wid,
                task_id=f"{wid}: on_complete {hook_name or 'hook'} wired",
                passed=extra_passed,
                reason=(
                    f"{wid} on_complete hook '{hook_name}' wired"
                    if extra_passed
                    else "; ".join(extra_reasons)
                ),
                faults=[] if extra_passed else extra_faults,
                injected_ids=[],
            )

    # 5. Session enforcement: git check + rework availability
    from . import git_enforcement
    from .pr_changelist_hook import derive_pr_title, resolve_pr_base
    from .session_hook import REWORK_ALLOWED_ROLES, rework_session

    se_faults: list[str] = []
    se_reasons: list[str] = []

    git_api_ok = all(
        callable(getattr(git_enforcement, fn, None))
        for fn in ("snapshot", "changed_since", "is_runtime", "path_allowed", "check_turn")
    )
    if not git_api_ok:
        se_faults.append("git-enforcement-missing")
        se_reasons.append("git_enforcement API incomplete")

    git_behavior_ok = (
        git_api_ok
        and git_enforcement.is_runtime("data/role-runs.jsonl") is True
        and git_enforcement.is_runtime("packages/pipeline/src/pipeline/session_hook.py") is False
        and git_enforcement.path_allowed(
            "packages/pipeline/src/pipeline/git_enforcement.py",
            ["packages/pipeline/src/"],
        )
        is True
        and git_enforcement.check_turn(None, None, forbidden=["edit-code"]).get("active") is False
    )
    if git_api_ok and not git_behavior_ok:
        se_faults.append("git-enforcement-check-failed")
        se_reasons.append("git_enforcement runtime/path/inactive checks failed")

    rework_ok = callable(rework_session) and REWORK_ALLOWED_ROLES == frozenset(
        {"role-tester", "role-reviewer", "role-security-reviewer"}
    )
    if not rework_ok:
        se_faults.append("rework-unwired")
        se_reasons.append("session_hook rework_session or REWORK_ALLOWED_ROLES missing")

    pr_helpers_ok = callable(derive_pr_title) and callable(resolve_pr_base)
    if not pr_helpers_ok:
        se_faults.append("pr-hook-helpers-missing")
        se_reasons.append("pr_changelist_hook derive_pr_title/resolve_pr_base missing")

    se_passed = git_api_ok and git_behavior_ok and rework_ok and pr_helpers_ok
    add_item(
        trace_id="injector-session-enforcement-git-rework",
        agent_id="session-enforcement",
        task_id="session-enforcement: git check + rework available",
        passed=se_passed,
        reason=(
            "git_enforcement, session_hook rework, and pr_changelist_hook title/base helpers verified"
            if se_passed
            else "; ".join(se_reasons)
        ),
        faults=[] if se_passed else se_faults,
        injected_ids=["role-implementer", "policy-assigned-paths", "note-eval-on-dashboard"] if active_roles is None else [],
    )

    return items


_EvaluationKey = tuple[Path | None, Path | None, frozenset[str] | None]
_evaluation_cache: ContextVar[dict[_EvaluationKey, list[dict[str, Any]]] | None] = ContextVar(
    "role_evaluation_cache", default=None,
)


@contextmanager
def reuse_evaluations() -> Iterator[None]:
    """Use one evaluation snapshot for the related projections in an export."""
    token = _evaluation_cache.set({})
    try:
        yield
    finally:
        _evaluation_cache.reset(token)


def _evaluation_items(
    knowledge_dir: Path | None, evals_dir: Path | None, active_roles: Collection[str] | None,
) -> list[dict[str, Any]]:
    cache = _evaluation_cache.get()
    if cache is None:
        return _evaluate_all(knowledge_dir=knowledge_dir, evals_dir=evals_dir, active_roles=active_roles)
    key = (knowledge_dir, evals_dir, frozenset(active_roles) if active_roles is not None else None)
    if key not in cache:
        cache[key] = _evaluate_all(knowledge_dir=knowledge_dir, evals_dir=evals_dir, active_roles=active_roles)
    return cache[key]


def records(
    knowledge_dir: Path | None = None,
    evals_dir: Path | None = None,
    *,
    active_roles: Collection[str] | None = None,
    include_trace_candidate: bool = False,
) -> list[dict[str, Any]]:
    return [
        {
            "task_id": item["task_id"],
            "agent_id": item["agent_id"],
            "passed": item["passed"],
            "score": item["score"],
            "faults": list(item["faults"]),
            "timestamp": item["timestamp"],
            **({"_trace_candidate": item["trace_id"]}
               if include_trace_candidate and item.get("trace_id") else {}),
        }
        for item in _evaluation_items(knowledge_dir, evals_dir, active_roles)
    ]


def traces(
    knowledge_dir: Path | None = None,
    evals_dir: Path | None = None,
    *,
    active_roles: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in _evaluation_items(knowledge_dir, evals_dir, active_roles):
        tid = item["trace_id"]
        out.append(
            {
                "id": tid,
                "name": item["task_id"],
                "agent_id": item["agent_id"],
                "task_id": item["task_id"],
                "passed": item["passed"],
                "reason": item["reason"],
                "spans": [
                    {
                        "event": "span_end",
                        "name": "role_pack",
                        "span_id": f"{tid}-pack",
                        "injected_ids": list(item["injected_ids"]),
                    },
                    {
                        "event": "span_end",
                        "name": "scope_check",
                        "span_id": f"{tid}-scope",
                    },
                ],
            }
        )
    return out
