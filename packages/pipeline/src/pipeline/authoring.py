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
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any

import yaml

from .injector import reuse_frontmatter, reuse_snapshot_docs
from .redaction import redact_obj
from .org_resolver import OrgPaths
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
VALID_STATUSES = frozenset({"staged", "promoted", "discarded"})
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
    if not isinstance(value, str) or not ID_RE.match(value):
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


def _unified_diff(relpath: str, old_text: str, new_text: str) -> str:
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{relpath}",
            tofile=f"b/{relpath}",
        )
    )


def _apply_attach_roles(
    kdir: Path,
    policy_id: str,
    attach_roles: list[str],
) -> dict[str, tuple[str, str]]:
    """Apply policy_id to each role's required_ids inside kdir. Returns {relpath: (old, new)}."""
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
        fm, body = _parse_doc(old_text)
        req = list(fm.get("required_ids") or [])
        if policy_id not in req:
            req.append(policy_id)
            fm["required_ids"] = req
            if validate_frontmatter is not None:
                validate_frontmatter(fm)
            new_text = _render_doc(fm, body)
            _atomic_write_text(rpath, new_text)
            changes[rel] = (old_text, new_text)
    return changes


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


@reuse_frontmatter()
def preview_proposal(
    *,
    kind: str,
    target_id: str,
    artifact_markdown: str,
    knowledge_dir: Path,
    evals_dir: Path | None = None,
    target_relpath: str | None = None,
    attach_roles: list[str] | None = None,
    eval_yaml: str | None = None,
) -> dict[str, Any]:
    """Dry-run a candidate artifact in a temp copy and return diffs + eval/trace delta."""
    _validate_kind(kind)
    _validate_id(target_id, "target_id")
    kdir = Path(knowledge_dir).resolve()
    edir = Path(evals_dir).resolve() if evals_dir is not None else _find_evals_roles_dir(kdir).resolve()

    relpath = target_relpath or default_target_relpath(kind, target_id)
    live_target = _confined_path(kdir, relpath)
    if live_target.suffix.lower() != ".md":
        raise ValueError(f"target_relpath must end with .md, got {relpath!r}")
    if "proposals" in live_target.relative_to(kdir).parts:
        raise ValueError("target_relpath cannot target the proposals directory")

    norm_artifact = str(artifact_markdown).replace("\r\n", "\n")
    new_fm, _ = _parse_doc(norm_artifact)
    if str(new_fm.get("id") or "") != target_id:
        raise ValueError(f"Frontmatter id {new_fm.get('id')!r} does not match target_id {target_id!r}")
    if str(new_fm.get("type") or "") != kind:
        raise ValueError(f"Frontmatter type {new_fm.get('type')!r} does not match kind {kind!r}")

    workflow = None
    if kind == "workflow" and "schema_version" in new_fm:
        from .workflow_draft import validate_candidate

        workflow = validate_candidate(kdir, new_fm)

    clean_eval = _validate_eval_yaml(eval_yaml)
    attach_list = [_validate_id(r, "attach_role") for r in (attach_roles or [])]
    if attach_list and kind != "policy":
        raise ValueError("attach_roles is only valid for kind='policy'")

    old_text = live_target.read_text(encoding="utf-8") if live_target.is_file() else ""
    weakened, warnings = _detect_security_weakening(old_text if old_text else None, new_fm)

    with tempfile.TemporaryDirectory(prefix="rr-author-preview-") as tmp:
        tmp_root = Path(tmp)
        tmp_kdir = tmp_root / "knowledge"
        tmp_edir = tmp_root / "evals" / "roles"
        _copy_knowledge_without_proposals(kdir, tmp_kdir)
        if edir.is_dir():
            shutil.copytree(edir, tmp_edir)
        else:
            tmp_edir.mkdir(parents=True, exist_ok=True)

        with reuse_snapshot_docs(tmp_kdir):
            before_tr = role_traces(knowledge_dir=tmp_kdir, evals_dir=tmp_edir)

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
            after_tr = role_traces(knowledge_dir=tmp_kdir, evals_dir=tmp_edir)

    before_by_id = {str(t["id"]): t for t in before_tr}
    after_by_id = {str(t["id"]): t for t in after_tr}

    newly_passing: list[str] = []
    newly_failing: list[str] = []
    affected_roles_set: set[str] = set(attach_list)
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
    evals_dir: Path | None = None,
    proposal_id: str | None = None,
    target_relpath: str | None = None,
    attach_roles: list[str] | None = None,
    eval_yaml: str | None = None,
    author: str = "studio",
    summary: str = "",
) -> dict[str, Any]:
    """Stage or update a proposal bundle under knowledge/proposals/<proposal-id>/."""
    preview = preview_proposal(
        kind=kind,
        target_id=target_id,
        artifact_markdown=artifact_markdown,
        knowledge_dir=knowledge_dir,
        evals_dir=evals_dir,
        target_relpath=target_relpath,
        attach_roles=attach_roles,
        eval_yaml=eval_yaml,
    )
    pid = _validate_id(proposal_id, "proposal_id") if proposal_id else f"prop-{target_id}-{uuid.uuid4().hex[:6]}"
    pdir = _proposal_dir(knowledge_dir, pid)
    pdir.mkdir(parents=True, exist_ok=True)

    now = _utc_now()
    meta_path = pdir / "proposal.json"
    existing_meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            existing_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            existing_meta = {}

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

    _atomic_write_text(pdir / "artifact.md", str(artifact_markdown).replace("\r\n", "\n"))
    if eval_yaml is not None and str(eval_yaml).strip():
        _atomic_write_text(pdir / "eval.yaml", str(eval_yaml).replace("\r\n", "\n"))
    elif (pdir / "eval.yaml").is_file() and eval_yaml == "":
        (pdir / "eval.yaml").unlink()

    _atomic_write_text(meta_path, json.dumps(meta, indent=2) + "\n")

    return {
        "ok": True,
        "proposal": meta,
        "diffs": preview["diffs"],
    }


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
) -> dict[str, Any]:
    """Load a single proposal bundle (metadata + artifact + optional eval.yaml + optional live diff)."""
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
    if include_preview and meta["kind"] == "workflow" and not artifact.strip():
        raise ValueError("The workflow proposal has no definition to validate")
    if include_preview and artifact:
        prev = preview_proposal(
            kind=meta["kind"],
            target_id=meta["target_id"],
            artifact_markdown=artifact,
            knowledge_dir=knowledge_dir,
            evals_dir=evals_dir,
            target_relpath=meta.get("target_relpath"),
            attach_roles=meta.get("attach_roles") or [],
            eval_yaml=eval_yaml,
        )
        result["diffs"] = prev["diffs"]
        result["dry_run_summary"] = prev["dry_run_summary"]
        result["warnings"] = prev["warnings"]
        result["security_weakening_detected"] = prev["security_weakening_detected"]
        if "workflow" in prev:
            result["workflow"] = prev["workflow"]
    return result


def _require_host_authoring() -> None:
    from .workflow_access import _profile_directory

    prefix = Path(sys.prefix).resolve()
    if prefix.parent == _profile_directory() / "project-runtimes":
        raise ValueError("Live authoring requires the local Studio host")


PACK_JOURNAL = ".organization-pack-transaction.json"


def require_complete_library(knowledge_dir: Path) -> None:
    # An interrupted pack may leave only part of a workflow and its roster.
    # Reads must never replay a write. Only the local pack endpoint can recover.
    if os.path.lexists(knowledge_dir.parent / "data" / PACK_JOURNAL):
        raise ValueError("Pack import pending. Reopen Import pack in local Studio to recover.")


def _authoring_lock(org: OrgPaths | None):
    if org is None or org.manifest is None:
        return nullcontext()

    return _authoring_data_lock(org.org_root / "data")


def _authoring_data_lock(data: Path):
    """Serialize named-organization publication with managed run startup."""
    from .operator_store import _stat
    from .orgs import _CreationLock

    data.mkdir(parents=True, exist_ok=True)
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


def _apply_promotion(writes: list[tuple[Path, bytes]], manifest_update: tuple[Path, bytes, bytes]) -> None:
    from .operator_store import _stat

    manifest, original, updated = manifest_update
    snapshots = [(path, path.read_bytes() if path.exists() else None) for path, _ in writes]
    written = 0
    try:
        for path, content in writes:
            _atomic_write_bytes(path, content)
            written += 1
        # Publish the metadata that activates the new files last.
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
) -> dict[str, Any]:
    """Atomically promote a staged proposal into live knowledge/ and evals/."""
    lock = _authoring_data_lock(org.data_dir) if org is not None else nullcontext()
    with lock:
        return _promote_proposal(knowledge_dir, proposal_id, evals_dir, confirm_security_weakening, author, org)


def _promote_proposal(
    knowledge_dir: Path,
    proposal_id: str,
    evals_dir: Path | None,
    confirm_security_weakening: bool,
    author: str,
    org: OrgPaths | None,
) -> dict[str, Any]:
    kdir = Path(knowledge_dir).resolve()
    edir = Path(evals_dir).resolve() if evals_dir is not None else _find_evals_roles_dir(kdir).resolve()

    bundle = get_proposal(kdir, proposal_id, evals_dir=edir, include_preview=True)
    meta = dict(bundle["proposal"])
    if meta.get("status") == "discarded":
        raise ValueError(f"Cannot promote discarded proposal {proposal_id!r}")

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
    if org is not None and org.manifest is not None and kdir != org.knowledge_dir:
        raise ValueError("Promotion does not match the organization knowledge directory")
    if org is not None and kdir == org.knowledge_dir:
        from .run_management import check_publication

        check_publication(org, meta, bundle["artifact_markdown"])
    manifest_update = _new_role_manifest_update(org, meta, live_target) if org and org.manifest else None
    artifact = str(bundle["artifact_markdown"])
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
            "action": "promoted",
            "author": author,
            "summary": "Promoted to live knowledge"
            + (" (security weakening confirmed)" if confirm_security_weakening and meta["security_weakening_detected"] else ""),
        }
    )
    meta["revision_history"] = rev

    meta_path = _proposal_dir(kdir, proposal_id) / "proposal.json"
    meta_text = json.dumps(meta, indent=2) + "\n"
    attached: list[str] = []
    if manifest_update:
        if not artifact.strip() or meta.get("attach_roles"):
            raise ValueError("The role proposal has no valid definition to activate")
        writes = [(live_target, artifact.encode("utf-8"))]
        if eval_target:
            writes.append((eval_target, str(bundle["eval_yaml"]).encode("utf-8")))
        writes.append((meta_path, meta_text.encode("utf-8")))
        _apply_promotion(writes, manifest_update)
    else:
        _atomic_write_text(live_target, artifact)
        if meta.get("attach_roles"):
            changes = _apply_attach_roles(kdir, meta["target_id"], list(meta["attach_roles"]))
            attached = sorted(changes.keys())
        if eval_target:
            _atomic_write_text(eval_target, str(bundle["eval_yaml"]))
        _atomic_write_text(meta_path, meta_text)

    return {
        "ok": True,
        "proposal": meta,
        "written_path": str(live_target),
        "attached_role_files": attached,
        "eval_written": str(eval_target) if eval_target else None,
    }


def discard_proposal(
    knowledge_dir: Path,
    proposal_id: str,
    *,
    reason: str = "",
    author: str = "studio",
) -> dict[str, Any]:
    """Mark a proposal bundle as discarded without touching live knowledge."""
    kdir = Path(knowledge_dir).resolve()
    pdir = _proposal_dir(kdir, proposal_id)
    meta_path = pdir / "proposal.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"Proposal not found: {proposal_id}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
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


def _require_host_authoring() -> None:
    from .workflow_access import _profile_directory

    prefix = Path(sys.prefix).resolve()
    if prefix.parent == _profile_directory() / "project-runtimes":
        raise ValueError("Live authoring requires the local Studio host")


def _printable(command: str, out: dict[str, Any]) -> dict[str, Any]:
    # Local editor round trips must preserve the owner's source verbatim.
    if command in ("workflow-draft", "pack"):
        return out
    if command == "get-doc" and out.get("ok") is not False:
        return {
            **redact_obj({k: v for k, v in out.items() if k not in ("markdown", "eval_yaml")}),
            "markdown": out.get("markdown", ""),
            "eval_yaml": out.get("eval_yaml", ""),
        }
    return redact_obj(out)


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
            out = get_proposal(kdir, request["id"], evals_dir=edir, include_preview=request.get("preview") is True)
        elif command == "list":
            out = {"ok": True, "proposals": list_proposals(kdir, status=request.get("status"))}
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

    sub.add_parser("pack")
    sub.add_parser("workflow-draft")
    sub.add_parser("preview")
    sub.add_parser("stage")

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

    p_discard = sub.add_parser("discard")
    p_discard.add_argument("--id", default=None)
    p_discard.add_argument("--reason", default="")

    args = parser.parse_args(argv)
    try:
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
            _require_host_authoring()
            from .organization_pack import handle_pack

            if not args.org or args.knowledge_dir is not None or args.evals_dir is not None:
                raise ValueError("Select an explicit organization without path overrides")
            out = {"ok": True, **handle_pack(org.code_root, org.org_id, _read_stdin_json())}
        elif args.cmd == "workflow-draft":
            from .workflow_draft import workflow_draft

            out = workflow_draft(kdir, _read_stdin_json())
        elif args.cmd == "preview":
            payload = _read_stdin_json()
            out = preview_proposal(
                kind=str(payload["kind"]),
                target_id=str(payload["target_id"]),
                artifact_markdown=str(payload["artifact_markdown"]),
                knowledge_dir=kdir,
                evals_dir=edir,
                target_relpath=payload.get("target_relpath"),
                attach_roles=payload.get("attach_roles"),
                eval_yaml=payload.get("eval_yaml"),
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
                    attach_roles=payload.get("attach_roles"),
                    eval_yaml=payload.get("eval_yaml"),
                    author=str(payload.get("author") or "studio"),
                    summary=str(payload.get("summary") or ""),
                )
        elif args.cmd == "list":
            out = {"ok": True, "proposals": list_proposals(kdir, status=args.status)}
        elif args.cmd == "get":
            out = get_proposal(kdir, args.id, evals_dir=edir, include_preview=bool(args.preview))
        elif args.cmd == "get-doc":
            out = get_live_doc(kdir, edir, args.kind, args.id)
        elif args.cmd == "promote":
            payload = _read_stdin_json() if not args.id else {}
            pid = args.id or str(payload["id"])
            allow_weak = bool(args.allow_security_weakening or payload.get("confirm_security_weakening"))
            out = promote_proposal(
                kdir,
                pid,
                evals_dir=edir,
                confirm_security_weakening=allow_weak,
                author=str(payload.get("author") or "studio"),
                org=org,
            )
        elif args.cmd == "discard":
            payload = _read_stdin_json() if not args.id else {}
            pid = args.id or str(payload["id"])
            reason = args.reason or str(payload.get("reason") or "")
            with _authoring_lock(org):
                out = discard_proposal(kdir, pid, reason=reason, author=str(payload.get("author") or "studio"))
        else:
            return 2
    except Exception as exc:
        print(json.dumps(redact_obj({"ok": False, "error": str(exc)})))
        return 1

    print(json.dumps(_printable(args.cmd, out)))
    return 0 if out.get("ok", True) is not False else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["panel-reads"]:
        _serve_reads()
    else:
        raise SystemExit(main())
