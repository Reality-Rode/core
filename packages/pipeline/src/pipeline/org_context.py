"""Resolve organization paths using the knowledge package's YAML validator."""
from pathlib import Path

from knowledge.org_schema import load_manifest
from .org_resolver import OrgPaths, resolve_org as _resolve_org


def resolve_org(code_root: Path, org_id: str = "default") -> OrgPaths:
    return _resolve_org(code_root, org_id, manifest_loader=load_manifest)
