"""Private, single-role feedback bundles and revision-bound local Studio approval."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import textwrap
from datetime import date
from pathlib import Path
from uuid import uuid4

import yaml

from . import authoring
from .injector import _parse_frontmatter
from .operator_store import _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
from .organization_manager import _validate_tree
from .policy_metadata import validate_metadata
from .policy_injection import no_affected_runs, verify_policy
from .records_location import MARKER
from .redaction import redact_obj
from .role_feedback import Target, active_attached_policies, locked_org, resolve_target, role_evals, validate_rule
from .workflow_controller import PACK_BYTES


def _policy(identifier: str, rule: str, effective: str, metadata: dict | None = None) -> str:
    # Pending bundles from the previous format still need to match exactly.
    fields = {} if metadata is None else {
        "injection_tags": [], **{k: v for k, v in validate_metadata(metadata).items() if v},
    }
    return authoring._render_doc({
        "id": identifier, "type": "policy", "source": "role-feedback", "owner": "team",
        "confidence": 1.0, "effective_from": effective, "tags": [], **fields,
    }, rule)


def _default_title(rule: str) -> str:
    """Name an untitled rule after its opening words. The owner can change it before approval."""
    title = textwrap.shorten(rule, 80, placeholder="…").rstrip(".")
    if title == "…":  # Text without spaces, such as Japanese, has no word to stop at.
        title = rule[:79].rstrip() + "…"
    try:
        return validate_metadata({"title": title})["title"] or "Rule from chat"
    except ValueError:
        return "Rule from chat"


def _receipt(org: OrgPaths, meta: dict, *, duplicate: bool) -> dict:
    pid = meta["id"]
    return {
        "ok": True, "id": pid, "status": meta["status"], "role_id": meta["feedback_scope"]["role_id"],
        "duplicate": duplicate,
        "review_url": f"http://127.0.0.1:5173/o/{org.org_id}/studio?tab=proposals&proposal={pid}",
    }


def _same_rule(a: str, b: str) -> bool:
    return a.split() == b.split()


_DIRECT_RULE = re.compile(r"\s*(?:[-*+]\s+)?(always|never)\s+(.+)", re.IGNORECASE)


def _direct_rule(line: str) -> tuple[str, str] | None:
    match = _DIRECT_RULE.fullmatch(line) if len(line) <= 600 else None
    if match:
        return match[1].casefold(), " ".join(match[2].strip().rstrip(".!?").casefold().split())
    return None


def _opposes_rule(rule: str, guidance: list[str]) -> bool:
    candidate = _direct_rule(rule)
    if candidate is None:
        return False
    directive, action = candidate
    opposite = "never" if directive == "always" else "always"
    return bool(action) and any(
        _direct_rule(line) == (opposite, action)
        for body in guidance for line in body.splitlines()
    )


def _role_text(content: bytes) -> str:
    return content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def _review_revision(meta: dict, artifact: str, check: dict, role: bytes) -> str:
    # Retrying an identical correction does not invalidate the owner's open review.
    return authoring._manager_revision({
        **meta, "feedback_scope": {k: v for k, v in meta["feedback_scope"].items() if k != "retries"},
        "reviewed_base": hashlib.sha256(role).hexdigest(),
        "reviewed_warnings": check["warnings"],
        "shared_policy": check.get("shared_policy"),
    }, artifact, check["diffs"])


def _check_new_policy(kdir: Path, policy: str, role: str) -> None:
    if os.path.lexists(kdir / f"{policy}.md"):
        raise ValueError("The proposed policy already exists")
    # Reserve inactive IDs too. A second role definition can resolve differently
    # in the injector and in the dashboard's active catalog.
    count = 0
    for path in kdir.rglob("*.md"):
        if "proposals" in path.relative_to(kdir).parts:
            continue
        fm = _parse_frontmatter(path.read_text(encoding="utf-8"))
        count += fm.get("id") == role
        if (fm.get("id") == policy or policy in (fm.get("required_ids") or [])
                or fm.get("supersedes") == policy):
            raise ValueError("The proposed policy ID is already in use")
    if count != 1:
        raise ValueError("The role must have exactly one definition")


def stage_feedback(org: OrgPaths, target: Target, scope: dict, rule: str, retry: str,
                   *, metadata: dict | None = None) -> dict:
    """Called under the organization lock. A retry never reopens a closed proposal."""
    kdir = org.knowledge_dir
    metadata = validate_metadata({} if metadata is None else metadata)
    scope = {**scope, "role_id": target.role_id, "workflows": target.workflows}
    pending = None
    for folder in (kdir / "proposals").glob("feedback-*"):
        if not re.fullmatch(r"feedback-[a-f0-9]{32}", folder.name):
            continue
        _stat(folder, directory=True)
        path = folder / "proposal.json"
        if not os.path.lexists(path):
            continue
        _stat(path)
        meta = json.loads(path.read_text(encoding="utf-8"))
        prior = meta["feedback_scope"]
        if meta["id"] != folder.name or prior["organization_id"] != org.org_id:
            raise ValueError("Invalid feedback proposal")
        same_scope = all(prior[key] == scope[key] for key in (
            "organization_id", "team_id", "directory", "workflow_id", "managed", "role_id",
        ))
        same = same_scope and _same_rule(meta["summary"], rule)
        if retry in prior["retries"]:
            if not same:
                raise ValueError("The feedback request ID was already used for another change")
            return _receipt(org, meta, duplicate=True)
        if same and meta["status"] == "staged":
            pending = (path, meta)
    if pending:
        path, meta = pending
        meta["feedback_scope"]["retries"].append(retry)
        authoring._atomic_write_text(path, json.dumps(meta, indent=2) + "\n")
        return _receipt(org, meta, duplicate=True)

    required_ids = target.docs[target.role_id]["required_ids"]
    for required, body in active_attached_policies(org, required_ids).items():
        if _same_rule(body, rule):
            return {"ok": True, "id": required, "status": "active", "role_id": target.role_id,
                    "duplicate": True, "review_url": None}

    policy = "policy-feedback-" + uuid4().hex
    _check_new_policy(kdir, policy, target.role_id)
    effective = date.today().isoformat()
    if not metadata.get("title"):
        metadata["title"] = _default_title(rule)
    scope.update(
        retries=[retry], effective=effective, metadata=metadata, role_path=target.path.relative_to(kdir).as_posix(),
        base=authoring._manager_base(target.path),
    )
    bundle = authoring.stage_proposal(
        kind="policy", target_id=policy, artifact_markdown=_policy(policy, rule, effective, metadata),
        attach_roles=[target.role_id], knowledge_dir=kdir, evals_dir=role_evals(org),
        feedback_scope=scope, author="Chat feedback", summary=rule, org=org,
    )
    return _receipt(org, bundle["proposal"], duplicate=False)


def _review_org(kdir: Path, scope: dict) -> OrgPaths:
    org_id = scope["organization_id"]
    if org_id != "default" and (kdir.parent.name != org_id or kdir.parent.parent.name != "orgs"):
        raise ValueError("Proposal belongs to another organization")
    root = kdir.parent if org_id == "default" else kdir.parents[2]
    if org_id != "default" and (root / MARKER).is_file():
        root = find_code_root()  # The check below confirms that this checkout uses the folder.
    org = resolve_org(root, org_id)
    if org.knowledge_dir != kdir or (org.manifest and org.manifest.status != "active"):
        raise ValueError("The organization is unavailable")
    return org


def _shared_policy(org: OrgPaths, target: Target, scope: dict, rule: str) -> dict | None:
    """Offer an exact match only from a reviewed, active rule in this team."""
    from .policy_promotion import chat_policy_path

    required = target.docs[target.role_id]["required_ids"]
    for key, doc in target.docs.items():
        if (key in required or doc["type"] != "policy" or doc["frontmatter"].get("source") != "role-feedback"
                or not re.fullmatch("policy-feedback-[0-9a-f]{32}", key)):
            continue
        fm, body = authoring._parse_doc(doc["text"])
        if not _same_rule(body, rule):
            continue
        try:
            chat_policy_path(org.knowledge_dir, key, org)
            prior = authoring.get_proposal(org.knowledge_dir, key[7:])["proposal"]["feedback_scope"]
            if any(prior.get(field) != scope.get(field) for field in ("team_id", "organization_id")):
                continue
            source = resolve_target(org, prior["role_id"], scope)
            if key not in source.docs[source.role_id]["required_ids"]:
                continue
        except (KeyError, OSError, ValueError, yaml.YAMLError):
            continue
        return {"id": key, "title": fm.get("title") or rule[:100]}
    return None


def review_detail(kdir: Path, pid: str, result: dict, preview: bool) -> dict:
    """Build an owner review from the exact attachment, policy and live role bytes."""
    meta, artifact = result["proposal"], result["artifact_markdown"]
    scope = meta.get("feedback_scope")
    policy = "policy-" + pid
    if (not isinstance(scope, dict) or not re.fullmatch(r"feedback-[a-f0-9]{32}", pid)
            or meta["id"] != pid or meta["kind"] != "policy" or meta["target_id"] != policy
            or meta["target_relpath"] != policy + ".md" or meta["attach_roles"] != [scope.get("role_id")]
            or result["eval_yaml"] is not None or "manager_scope" in meta):
        raise ValueError("Invalid chat proposal")
    result["feedback_metadata"] = {"title": "", "description": "", "tags": [],
                                   **validate_metadata(scope.get("metadata", {}))}
    if not preview or meta["status"] != "staged":
        return result
    try:
        if (date.fromisoformat(scope["effective"]) > date.today()
                or artifact != _policy(policy, validate_rule(meta["summary"]), scope["effective"], scope.get("metadata"))):
            raise ValueError("The proposed rule changed. Discard it and request a new proposal.")
        org = _review_org(kdir, scope)
        _validate_tree(kdir, skip_proposals=True)
        target = resolve_target(org, scope["role_id"], scope)
        role_path = target.path.relative_to(kdir).as_posix()
        if target.role_id != scope["role_id"] or target.workflows != scope["workflows"] or role_path != scope["role_path"]:
            raise ValueError("The target role or its workflow membership changed. Request a new proposal.")
        _check_new_policy(kdir, policy, target.role_id)
        old_role = authoring._manager_read_base(target.path)
        if old_role is None:
            raise ValueError("The target role is unavailable")
        check = authoring.preview_proposal(
            kind="policy", target_id=policy, artifact_markdown=artifact, knowledge_dir=kdir,
            evals_dir=role_evals(org), attach_roles=[target.role_id], org=org,
        )
        if (check["security_weakening_detected"] or set(check["diffs"]) != {policy + ".md", role_path}
                or authoring._manager_read_base(target.path) != old_role):
            raise ValueError("The proposed changes are unavailable. Refresh the review.")
        if hashlib.sha256(old_role).hexdigest() != scope["base"]:
            check["warnings"].append("The role changed since capture. Review the updated role diff before approving.")
        fm, role_body = authoring._parse_doc(_role_text(old_role))
        attached = active_attached_policies(org, fm.get("required_ids") or [])
        if _opposes_rule(meta["summary"], [role_body, *attached.values()]):
            check["warnings"].append(
                "The proposed rule may contradict the role guidance or an active attached policy. "
                "Review the existing instructions before approving."
            )
        if shared := _shared_policy(org, target, scope, meta["summary"]):
            check["shared_policy"] = shared
            check["warnings"].append(
                "Another role already requires this rule. You can share its existing policy instead of creating a copy."
            )
        revision = _review_revision(meta, artifact, check, old_role)
        reviewed = {**result, **check, "feedback_review_revision": revision}
        authoring._add_order(reviewed, kdir, org)
        return reviewed
    except (KeyError, OSError, ValueError, yaml.YAMLError) as exc:
        return {**result, "feedback_review_error": str(exc) or "The target is unavailable."}


def _verify_pack_sizes(org: OrgPaths, target: Target, policy: str, artifact: str, role_text: str) -> None:
    from tempfile import TemporaryDirectory

    # Exercise the same sealed assignment format and mandatory budget as dispatch.
    with TemporaryDirectory(prefix="rr-feedback-pack-") as tmp:
        kdir = Path(tmp) / "knowledge"
        authoring._copy_knowledge_without_proposals(org.knowledge_dir, kdir)
        (kdir / (policy + ".md")).write_text(artifact, encoding="utf-8")
        (kdir / target.path.relative_to(org.knowledge_dir)).write_text(role_text, encoding="utf-8")
        verify_policy(kdir, policy, [target.role_id], org=org, max_pack_bytes=PACK_BYTES)


def revise_metadata(org: OrgPaths, pid: str, revision: str, fields: dict, *, reuse_policy_id: str | None = None) -> dict:
    """Re-render a pending chat rule, invalidate the previous approval and preview again."""
    authoring._require_host_authoring()
    kdir = org.knowledge_dir
    initial = authoring.get_proposal(kdir, pid)["proposal"]["feedback_scope"]
    with locked_org(org, routed=bool(initial["directory"])) as current:
        bundle = authoring.get_proposal(kdir, pid, include_preview=True)
        meta = bundle["proposal"]
        scope = meta["feedback_scope"]
        if (scope["organization_id"] != current.org_id or scope["directory"] != initial["directory"]
                or meta["status"] != "staged" or not isinstance(revision, str)
                or revision != bundle.get("feedback_review_revision")):
            raise ValueError("The proposal changed. Review the latest version before editing metadata.")
        if reuse_policy_id is not None:
            if not reuse_policy_id or reuse_policy_id != bundle.get("shared_policy", {}).get("id"):
                raise ValueError("Review an exact matching policy in the current team")
            existing = authoring.get_live_doc(kdir, role_evals(org), "policy", reuse_policy_id)
            shared = authoring.stage_proposal(
                kind="policy", target_id=reuse_policy_id, artifact_markdown=existing["markdown"],
                knowledge_dir=kdir, evals_dir=role_evals(org), org=current,
                attach_roles=[scope["role_id"]], summary=f"Share the existing rule with {scope['role_id']}",
            )["proposal"]
            try:
                authoring.discard_proposal(kdir, pid, reason=f"Replaced by shared assignment {shared['id']}")
            except Exception:
                authoring.discard_proposal(kdir, shared["id"], reason="Could not close the original draft")
                raise
            return {"ok": True, "proposals": [shared]}
        scope["metadata"] = validate_metadata({**scope.get("metadata", {}), **fields})
        if not scope["metadata"].get("title"):
            scope["metadata"]["title"] = _default_title(meta["summary"])
        artifact = _policy(meta["target_id"], meta["summary"], scope["effective"], scope["metadata"])
        if artifact == bundle["artifact_markdown"]:
            raise ValueError("No metadata changes")
        meta["updated_at"] = authoring._utc_now()
        meta["revision_history"].append({
            "action": "metadata-edited", "ts": meta["updated_at"], "author": "Studio owner",
            "revision": revision, "summary": "Edited proposed policy metadata",
        })
        candidate = {"ok": True, "proposal": meta, "artifact_markdown": artifact, "eval_yaml": None}
        preview = review_detail(kdir, pid, candidate, True)
        if "feedback_review_revision" not in preview:
            raise ValueError(preview.get("feedback_review_error", "Cannot review updated policy"))
        meta.update(warnings=preview["warnings"], dry_run_summary=preview["dry_run_summary"])
        folder = authoring._proposal_dir(kdir, pid)
        authoring._apply_promotion([
            (folder / "artifact.md", artifact.encode("utf-8")),
            (folder / "proposal.json", (json.dumps(meta, indent=2) + "\n").encode("utf-8")),
        ], None)
        return authoring.get_proposal(kdir, pid, include_preview=True)


def approve_feedback(org: OrgPaths, payload: dict) -> dict:
    """Host-side operation for authenticated Studio. There is no session approval command."""
    authoring._require_host_authoring()
    if (not isinstance(payload, dict) or payload.keys() != {"id", "revision"}
            or not isinstance(payload["id"], str) or not re.fullmatch(r"feedback-[a-f0-9]{32}", payload["id"])
            or not isinstance(payload["revision"], str) or not re.fullmatch(r"[a-f0-9]{64}", payload["revision"])):
        raise ValueError("Approve a reviewed chat proposal revision")
    pid = payload["id"]
    kdir = org.knowledge_dir
    initial = authoring.get_proposal(kdir, pid)["proposal"]["feedback_scope"]
    with locked_org(org, routed=bool(initial["directory"])) as current:
        bundle = authoring.get_proposal(kdir, pid, include_preview=True)
        meta = bundle["proposal"]
        scope = meta["feedback_scope"]
        if (scope["organization_id"] != current.org_id or scope["directory"] != initial["directory"]
                or meta["status"] != "staged" or payload["revision"] != bundle.get("feedback_review_revision")):
            raise ValueError(bundle.get("feedback_review_error") or "Proposal changed. Review it again in Studio.")
        target = resolve_target(current, scope["role_id"], scope)
        with no_affected_runs(current, meta["target_id"], [target.role_id], target.workflows):
            policy, artifact = meta["target_id"], bundle["artifact_markdown"]
            old_role = authoring._manager_read_base(target.path)
            if (old_role is None or target.path.relative_to(kdir).as_posix() != scope["role_path"]
                    or _review_revision(meta, artifact, bundle, old_role) != payload["revision"]):
                raise ValueError("The role changed. Review it again in Studio.")
            old_text = _role_text(old_role)
            role_text = authoring._attached_role_text(old_text, policy)
            role_diff = authoring._unified_diff(scope["role_path"], old_text, role_text)
            if role_diff != bundle["diffs"].get(scope["role_path"]):
                raise ValueError("The role changed. Review it again in Studio.")
            _verify_pack_sizes(current, target, policy, artifact, role_text)
            now = authoring._utc_now()
            meta.update(status="promoted", updated_at=now, dry_run_summary=bundle["dry_run_summary"])
            meta["revision_history"].append({
                "action": "owner-approved", "ts": now, "author": "Studio owner",
                "summary": "Approved chat policy and role attachment", "revision": payload["revision"],
            })
            policy_path = kdir / meta["target_relpath"]
            writes = [
                (policy_path, artifact.encode("utf-8")),
                (target.path, role_text.encode("utf-8")),
                (kdir / "proposals" / pid / "proposal.json", (json.dumps(meta, indent=2) + "\n").encode()),
            ]
            if os.path.lexists(policy_path) or authoring._manager_read_base(target.path) != old_role:
                raise ValueError("Live knowledge changed during approval")
            authoring._apply_promotion(writes, None, verify=lambda: verify_policy(kdir, policy, [target.role_id], org=current))
    return {"ok": True, "proposal": meta, "attached_role_files": [scope["role_path"]]}


def studio_approve_feedback() -> int:
    """Stdio bridge used only by the local Studio authoring plugin."""
    try:
        root = find_code_root()
        if len(sys.argv) != 2 or Path.cwd().resolve() != root:
            raise ValueError("Chat proposals require local Studio")
        result = approve_feedback(resolve_org(root, sys.argv[1]), authoring._read_stdin_json())
    except (KeyError, OSError, ValueError, RuntimeError, sqlite3.Error, yaml.YAMLError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(redact_obj(result)))
    return 0 if result["ok"] else 1
