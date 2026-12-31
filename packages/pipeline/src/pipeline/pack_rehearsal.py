"""Compare how a pack behaves for its sender and its recipient, without sharing local material.

Each owner runs `record` on their own installation and sends only that output. Nothing is imported or run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

from .injector import build_pack
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
from .organization_pack import _ORG_LIMIT, _catalog, _load, handle_pack
from .team_maps import build_team_map, export_teams, installed_teams

_TASK = "Rehearse this imported definition with synthetic work."


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("ascii")).hexdigest()


def _role(org: OrgPaths, target: str, original: dict[str, str]) -> dict:
    excluded = frozenset(org.manifest.excluded_ids if org.manifest else ())
    pack = build_pack(org.knowledge_dir, target, _TASK, excluded_ids=excluded)
    if not pack["ok"]:
        return {"ready": False}
    selected = [item for item in pack["injected_ids"] if item != target]
    return {
        "ready": True,
        "definitions": sorted(original[item] for item in selected if item in original),
        "requires": sorted(original.get(item, "local") for item in pack["required_ids"]),
        "forbidden": sorted(pack["forbidden"]), "output_contract": _digest(pack["output_contract"]),
        # Count local guidance the other owner will not have. Never name it.
        "local_guidance": sum(item not in original for item in selected),
    }


def _step_id(step: dict, original: dict[str, str]) -> str:
    """A legacy step takes its ID from its role, so it is renamed with it. Repeats add a number."""
    role, key = step["role"], step["id"]
    if key == role or key.startswith(role + "."):
        return original.get(role, "local") + key[len(role):]
    return key


def _workflow(flow: dict | None, meta: dict, original: dict[str, str]) -> dict:
    if flow is None:
        return {"ready": False}
    return {
        "ready": True,
        # Hooks stay local, so an import can finish differently from the original.
        "local_hook": bool(meta.get("on_complete"))
        or (meta.get("completion") or {}).get("hook_id") not in (None, "none"),
        "steps": [
            {"step": _step_id(step, original), "role": original.get(step["role"], "local"), "checks": step.get("checks", []),
             "policies": sorted(original.get(item, "local") for item in step.get("policies", [])),
             "attempts": step.get("attempts")}
            for step in flow["steps"]
        ],
        "messages": _digest(flow["communication"]),
    }


def record(root: Path, org_id: str, content: str) -> dict:
    """Describe each pack item by its original ID, as this organization would use it now."""
    preview = handle_pack(root, org_id, {"action": "preview", "content": content})
    org = resolve_org(root, org_id)
    installed = [item for item in preview["items"] if item["action"] == "reuse"]
    original = {item["target_id"]: item["id"] for item in installed if item["kind"] != "team"}
    external = [item["id"] for item in _load(content)["external_requirements"]]
    original.update((item, item) for item in external)
    team_map = build_team_map(
        org.knowledge_dir, organization_id=org.org_id,
        active_role_ids=org.manifest.active_roles if org.manifest else None,
        excluded_ids=org.manifest.excluded_ids if org.manifest else (),
    )
    flows = {flow["id"]: flow for flow in team_map["workflows"]}
    teams, _ = installed_teams(org.org_root, org.manifest)
    definitions = _catalog(org).active
    listed = {team.id: team for team in teams or []}
    rosters = {team["id"]: team for team in export_teams(teams or [], team_map)}
    rows = []
    for item in installed:
        row = {"kind": item["kind"], "id": item["id"], "renamed": item["id"] != item["target_id"]}
        if item["kind"] == "role":
            row["behavior"] = _role(org, item["target_id"], original)
        elif item["kind"] == "workflow":
            row["behavior"] = _workflow(
                flows.get(item["target_id"]), definitions[item["target_id"]].meta, original,
            )
        elif item["kind"] == "team":
            team, wanted = rosters[item["target_id"]], listed[item["target_id"]]
            row["behavior"] = {
                "ready": set(wanted.workflow_ids) <= set(team["workflow_ids"])
                and (wanted.derive_roles or set(wanted.role_ids) <= set(team["role_ids"])),
                **{key: sorted(original.get(value, "local") for value in team[key]) for key in ("role_ids", "workflow_ids")},
            }
        rows.append(row)
    return {
        "version": 1, "pack_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "items": rows,
        "not_installed": sorted(
            f"{item['kind']}:{item['id']}" for item in preview["items"]
            if item["action"] != "reuse" and item["id"] not in external
        ),
    }


def compare(sender: dict, recipient: dict) -> dict:
    """List items that are missing or behave differently for the recipient."""
    try:
        if sender["version"] != 1 or recipient["version"] != 1:
            raise ValueError
        if sender["pack_sha256"] != recipient["pack_sha256"]:
            raise ValueError("The records describe different packs")
        left, right = (
            {(row["kind"], row["id"]): row for row in side["items"]} for side in (sender, recipient)
        )
        differences = {}
        for key in sorted(left.keys() | right.keys()):
            before, after = (side.get(key, {}).get("behavior", {}) for side in (left, right))
            fields = sorted(field for field in before.keys() | after.keys() if before.get(field) != after.get(field)
                            # Equal counts can hide different local policies.
                            or field == "local_guidance" and (before.get(field) or after.get(field)))
            if key not in left or key not in right:
                fields = ["not installed"]
            if fields:
                differences[":".join(key)] = fields
        unready = sorted(
            ":".join(key) for key, row in right.items() if row.get("behavior", {}).get("ready") is False
        )
        return {
            "matches": not differences and not unready and not sender["not_installed"] and not recipient["not_installed"],
            "differences": differences, "not_ready": unready,
            "renamed": sorted(":".join(key) for key, row in right.items() if row["renamed"]),
            "not_installed": recipient["not_installed"],
        }
    except (AttributeError, KeyError, TypeError):
        raise ValueError("Supply two complete records from this command") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.pack_rehearsal", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    local = commands.add_parser("record")
    local.add_argument("--org", required=True)
    local.add_argument("--pack", type=Path, required=True)
    both = commands.add_parser("compare")
    both.add_argument("--sender", type=Path, required=True)
    both.add_argument("--recipient", type=Path, required=True)
    args = parser.parse_args(argv)

    def read(path: Path) -> str:
        with path.open("rb") as file:
            data = file.read(_ORG_LIMIT + 1)
        if len(data) > _ORG_LIMIT:
            raise ValueError("The file is too large")
        # Windows PowerShell saves redirected output as UTF-16.
        utf16 = data.startswith((b"\xff\xfe", b"\xfe\xff"))
        return data.decode("utf-16" if utf16 else "utf-8-sig")

    try:
        if args.command == "record":
            out = record(find_code_root(), args.org, read(args.pack))
        else:
            out = compare(json.loads(read(args.sender)), json.loads(read(args.recipient)))
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps({"ok": True, **out}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
