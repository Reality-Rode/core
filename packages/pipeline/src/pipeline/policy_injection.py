"""Check the actual mandatory policy pack after writing role attachments."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterable
from contextlib import closing, contextmanager
from pathlib import Path

from .operator_store import _stat
from .org_resolver import OrgPaths
from .role_injection_export import discover_active_docs
from .workflow_controller import DISPATCH_ACTIONS, PACK_BYTES, STORE_FILENAME
from .workflow_guard import build_assignment_pack


@contextmanager
def no_affected_runs(org: OrgPaths | None, policy_id: str, role_ids: Iterable[str], workflows=()):
    """Serialize approval with workflow writes and protect pinned instructions."""
    if org is None or not os.path.lexists(db_path := org.data_dir / STORE_FILENAME):
        yield
        return
    roles = set(role_ids)
    _stat(db_path)
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for (encoded,) in db.execute("SELECT state FROM runs WHERE organization_id=?", (org.org_id,)):
            run = json.loads(encoded)
            if run.get("revoked") or run["status"] not in {"ready", "running", "paused", "completion_pending"}:
                continue
            if run["workflow_id"] in workflows or any(
                step["role_id"] in roles or policy_id in step.get("required_policy_ids", [])
                for step in run["spec"]["steps"]
            ):
                raise ValueError("Finish or cancel the affected managed runs before approving this proposal.")
        yield


def verify_policy(kdir: Path, policy_id: str, role_ids: Iterable[str], *, org: OrgPaths | None = None,
                  max_pack_bytes: int = PACK_BYTES) -> None:
    """Required means present once even with optional guidance disabled."""
    roles = set(role_ids)
    if not roles:
        return
    manifest = org.manifest if org else None
    docs = discover_active_docs(kdir)
    mandatory = {pin.id for pin in manifest.shared_policies if pin.mode == "mandatory"} if manifest else set()
    restrictions = [{"required_policy_ids": sorted(mandatory)}]
    if org:
        from .workflow_access import WorkflowAccess, _BASE_POLICIES, _rollout_record

        try:
            managed = _rollout_record(org).get("enabled") is True
        except ValueError:
            managed = False
        if managed:
            # Includes pinned sources and protected paths used by actual dispatch.
            restrictions = WorkflowAccess(org).authorization()["restrictions"]
        elif _BASE_POLICIES.keys() <= {doc["id"] for doc in docs}:
            # Exercise the baseline budget even in offline organizations with both pins.
            restrictions = [{"required_policy_ids": sorted(mandatory | _BASE_POLICIES.keys())}]
    steps = {role: [dict(required_policy_ids=[], exclusive_paths=[])] for role in roles}
    for doc in docs:
        if doc["type"] == "workflow" and not doc["frontmatter"].get("preview_only"):
            for step in doc["steps"]:
                if isinstance(step, dict) and step.get("role_id") in steps:
                    steps[step["role_id"]].append(step)
    for role, assignments in steps.items():
        for step in assignments:
            pack = build_assignment_pack(
                kdir, role_id=role, task="", max_pack_bytes=max_pack_bytes, budget_notes=0, provider="openai",
                restrictions=restrictions,
                assignment={"allowed_actions": list(DISPATCH_ACTIONS), "exclusive_paths": step.get("exclusive_paths", []),
                            "required_policy_ids": step.get("required_policy_ids", [])},
            )
            if manifest and set(manifest.excluded_ids).intersection(pack["injected_ids"]):
                raise ValueError("A required document is excluded by the organization")
            if policy_id not in pack["required_ids"] or pack["injected_ids"].count(policy_id) != 1:
                raise ValueError(f"{policy_id} was not injected exactly once for {role}")
