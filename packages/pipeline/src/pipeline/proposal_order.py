"""Order staged proposals so that policies come before the roles, and roles before the workflows, that use them.

One exception avoids a conflict. Attaching a policy adds a line to a live role, so an edit of that whole role goes
first. The other way round, the older edit would take the policy off again.

The order is worked out from the staged documents each time, so it can't drift from them. Only the owner's own
moves are saved. Callers that change anything hold the organization's authoring lock.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from . import authoring
from .injector import _parse_frontmatter
from .org_resolver import OrgPaths
from .role_injection_export import _date_iso

ORDER_FILE = "order.json"
_RANK = {"policy": 0, "role": 1, "workflow": 2}
Ref = tuple[str, str]  # Kind and document ID.


def _strings(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, (list, dict)) else []


def references(kind: str, frontmatter: object) -> set[Ref]:
    """The policies and roles that a role or workflow can't work without."""
    if not isinstance(frontmatter, dict) or kind not in ("role", "workflow"):
        return set()
    policies, roles = set(_strings(frontmatter.get("required_ids"))), set()
    if kind == "workflow":
        steps = frontmatter.get("steps")
        for step in steps if isinstance(steps, list) else []:
            if isinstance(step, str):
                roles.add(step)
            elif isinstance(step, dict):
                roles.update(_strings([step.get("role_id")]))
                policies.update(_strings(step.get("required_policy_ids")))
        roles.update(_strings(frontmatter.get("ticket_roles")))
        if isinstance(frontmatter.get("watchdog"), dict):
            roles.update(_strings([frontmatter["watchdog"].get("role")]))
    return {("policy", item) for item in policies} | {("role", item) for item in roles}


def _frontmatter(path: Path) -> object:
    try:
        return _parse_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _live_ids(kdir: Path) -> set[str]:
    """Every defined ID. An inactive document still holds its ID, and the normal checks decide if it can be used."""
    found = set()
    for path in kdir.rglob("*.md"):
        if "proposals" not in path.relative_to(kdir).parts:
            metadata = _frontmatter(path)
            if isinstance(metadata, dict) and isinstance(metadata.get("id"), str):
                found.add(metadata["id"])
    return found


def _new_references(kdir: Path, meta: dict[str, Any]) -> set[Ref]:
    """References that must be live before approval.

    One that the live version already has is not this proposal's doing. But a workflow's steps are checked as a whole
    each time, so those always count.
    """
    draft = _frontmatter(kdir / "proposals" / meta["id"] / "artifact.md")
    wanted = references(meta["kind"], draft)
    if not wanted:
        return wanted
    relpath = meta.get("target_relpath") or authoring.default_target_relpath(meta["kind"], meta["target_id"])
    old = references(meta["kind"], _frontmatter(authoring._confined_path(kdir, relpath)))
    return wanted - (old - references(meta["kind"], {"steps": draft.get("steps")}))


def _staged(kdir: Path) -> list[dict[str, Any]]:
    return [
        meta for meta in authoring.list_proposals(kdir, status="staged")
        if meta.get("kind") in _RANK and isinstance(meta.get("target_id"), str)
        and isinstance(meta["id"], str) and authoring.ID_RE.fullmatch(meta["id"])
    ]


def _active_when_approved(draft: object) -> bool:
    today = date.today().isoformat()
    if not isinstance(draft, dict):
        return False
    start, end = _date_iso(draft.get("effective_from")), _date_iso(draft.get("effective_to"))
    return start <= today and (not end or end >= today)


def proposed_ids(kdir: Path) -> set[Ref]:
    """New documents that are still proposals and can be used as soon as they are approved."""
    staged = {
        (meta["kind"], meta["target_id"]) for meta in _staged(kdir)
        if _active_when_approved(_frontmatter(kdir / "proposals" / meta["id"] / "artifact.md"))
    }
    if not staged:
        return staged
    live = _live_ids(kdir)
    return {ref for ref in staged if ref[1] not in live}


def _saved_order(kdir: Path) -> list[str]:
    try:
        saved = json.loads((kdir / "proposals" / ORDER_FILE).read_text(encoding="utf-8"))
        return list(dict.fromkeys(_strings(saved["order"])))
    except (OSError, ValueError, KeyError, TypeError):
        return []  # Without the owner's moves, the default order still respects every dependency.


def _attaches_after(kdir: Path, policy: dict[str, Any], role: dict[str, Any]) -> bool:
    """Whether the policy adds itself to a role that the other proposal replaces."""
    return (
        policy["kind"] == "policy" and role["kind"] == "role" and role["target_id"] in (policy.get("attach_roles") or [])
        # These are tied to the exact role they were based on, so either order needs a new proposal.
        and not policy.get("manager_scope") and not policy.get("policy_scope")
        and ("policy", policy["target_id"])
        not in references("role", _frontmatter(kdir / "proposals" / role["id"] / "artifact.md"))
    )


def _arrange(kdir: Path, staged: list[dict[str, Any]], waits: dict[str, list[str]]) -> list[str]:
    def default(meta):
        return _RANK[meta["kind"]], str(meta.get("created_at") or ""), meta["id"]

    metas = {meta["id"]: meta for meta in staged}
    order = [pid for pid in _saved_order(kdir) if pid in metas]
    saved = {pid: index for index, pid in enumerate(order)}
    for meta in sorted(staged, key=default):
        if meta["id"] not in saved:
            rank = _RANK[meta["kind"]]
            after = [index for index, pid in enumerate(order)
                     if _RANK[metas[pid]["kind"]] <= rank or _attaches_after(kdir, meta, metas[pid])]
            before = [index for index, pid in enumerate(order) if _attaches_after(kdir, metas[pid], meta)]
            order.insert(before[0] if before else after[-1] + 1 if after else 0, meta["id"])
    # Role edits that should go before the policy attached to them, unless the owner put the policy first.
    edits = {pid: {
        other for other in order if _attaches_after(kdir, metas[pid], metas[other])
        and not (pid in saved and other in saved and saved[pid] < saved[other])
    } for pid in order}
    # A later edit can add a dependency that the saved order does not respect.
    result: list[str] = []
    while order:
        ready = [pid for pid in order if set(result).issuperset(waits[pid])] or order
        result.append(next((pid for pid in ready if edits[pid].issubset(result)), ready[0]))
        order.remove(result[-1])
    return result


def _changed(kdir: Path, meta: dict[str, Any]) -> bool:
    """Whether the live document is no longer the one this proposal was based on."""
    scope = meta.get("manager_scope") or meta.get("policy_scope")
    if meta.get("feedback_scope"):
        return False  # A rule from chat adds itself to the current role.
    target = authoring._confined_path(kdir, meta["target_relpath"])
    if scope:
        return authoring._staged_base(target) != scope.get("base")
    if "expected_base" in meta:
        return authoring._staged_base(target) != meta["expected_base"]
    return authoring._live_changed(kdir, meta)


def plan(kdir: Path, org: OrgPaths | None = None) -> dict[str, dict[str, Any]]:
    """Each staged proposal's place, in order, with what it waits for and what is missing."""
    from .policy_promotion import mandatory_ids

    kdir = Path(kdir).resolve()
    staged = _staged(kdir)
    unmet: dict[str, set[Ref]] = {}
    for meta in staged:
        try:
            unmet[meta["id"]] = _new_references(kdir, meta)
        except (KeyError, OSError, ValueError):
            unmet[meta["id"]] = set()  # Opening or approving the proposal reports it.
    if any(unmet.values()):
        live = _live_ids(kdir) | mandatory_ids(org)
        unmet = {pid: {ref for ref in refs if ref[1] not in live} for pid, refs in unmet.items()}

    # If two proposals create the same document, either can satisfy the reference. Name the older one.
    providers: dict[Ref, dict[str, Any]] = {}
    for meta in sorted(staged, key=lambda item: (str(item.get("created_at") or ""), item["id"])):
        providers.setdefault((meta["kind"], meta["target_id"]), meta)
    waits = {pid: sorted({providers[ref]["id"] for ref in refs if ref in providers}) for pid, refs in unmet.items()}
    metas = {meta["id"]: meta for meta in staged}
    order = _arrange(kdir, staged, waits)
    result = {}
    for position, pid in enumerate(order, 1):
        try:
            changed = _changed(kdir, metas[pid])
        except (KeyError, OSError, ValueError):
            changed = False
        result[pid] = {
            "position": position, "total": len(order), "changed": changed,
            "waiting_on": [{key: metas[other][key] for key in ("id", "kind", "target_id")} for other in waits[pid]],
            "missing": [{"kind": kind, "target_id": key} for kind, key in sorted(unmet[pid]) if (kind, key) not in providers],
        }
    return result


def _names(items: list[dict[str, str]]) -> str:
    return ", ".join(f"{item['kind']} {item['target_id']}" for item in items)


def require_ready(kdir: Path, proposal_id: str, org: OrgPaths | None = None) -> None:
    """Refuse a proposal whose policies or roles are not live yet. Called under the authoring lock."""
    place = plan(kdir, org).get(proposal_id)
    if place and place["missing"]:
        raise ValueError(f"This proposal needs something that is neither live nor proposed: {_names(place['missing'])}.")
    if place and place["waiting_on"]:
        raise ValueError(f"Approve what this proposal needs first: {_names(place['waiting_on'])}.")


def move_proposal(kdir: Path, proposal_id: str, position: int, seen: list[str], org: OrgPaths | None = None) -> list[str]:
    """Save the owner's order. Called under the authoring lock with the order that the owner was looking at."""
    kdir = Path(kdir).resolve()
    places = plan(kdir, org)
    order = list(places)
    if seen != order:
        raise ValueError("The order changed. Refresh the proposals and try again.")
    if proposal_id not in places or type(position) is not int or not 1 <= position <= len(order):
        raise ValueError("Choose a staged proposal and a position in the list")
    order.remove(proposal_id)
    order.insert(position - 1, proposal_id)
    for pid in order:
        for other in places[pid]["waiting_on"]:
            if order.index(other["id"]) > order.index(pid):
                raise ValueError(f"The {_names([other])} must stay first, because a later proposal needs it.")
    authoring._atomic_write_text(kdir / "proposals" / ORDER_FILE, json.dumps({"order": order}, indent=2) + "\n")
    return order


def listed(kdir: Path, org: OrgPaths | None = None, status: str | None = None) -> list[dict[str, Any]]:
    """Staged proposals in order with their place, then the closed ones, newest first."""
    places = plan(kdir, org)
    rows = [{**meta, "order": places[meta["id"]]} if meta["id"] in places else meta
            for meta in authoring.list_proposals(kdir, status=status)]
    return sorted(rows, key=lambda row: row["order"]["position"] if "order" in row else len(places) + 1)
