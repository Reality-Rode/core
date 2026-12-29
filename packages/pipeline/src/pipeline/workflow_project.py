"""Prepare immutable, operator-reviewed references outside the target repository.

Only this local command touches Git. A provider can never call it or supply a
path. Preparing a catalog grants no access to it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import NoReturn

from .git_enforcement import inspect_broker_path
from .redaction import redact_text
from .workflow_inputs import _path_key, _read_snapshot
from .workflow_store import canonical_json

TEXT = {".md", ".txt", ".csv", ".json"}
MEDIA = {".docx", ".png"}
RENDITIONS = {".pdf": ".txt", ".webp": ".png"}
REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
HASH = re.compile(r"[0-9a-f]{64}")
MAX_FILES = 64
MAX_FILE = 256 * 1024
MAX_CATALOG = 4 * 1024 * 1024


def refuse(reason: str) -> NoReturn:
    raise ValueError("REFUSE_INPUT: " + reason) from None


def check_path(path: str) -> str:
    if not isinstance(path, str) or len(path) > 240 or redact_text(path) != path:
        refuse("unsafe reference name")
    key = _path_key(path)
    if any(component.startswith(".") for component in key.split("/")) or key.startswith(
        ("orgs/", "knowledge/", "shared/policies/")
    ):
        refuse("protected reference path")
    if Path(key).suffix not in TEXT | MEDIA | RENDITIONS.keys():
        refuse("unsupported reference type")
    return key


def check_text(content: bytes) -> str:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeError:
        refuse("expected a UTF-8 reference")
    if (not text.strip() or "\x00" in text or redact_text(text) != text
            or re.search(r'(?i)["\'](?:password|passwd|(?:access[_-]?|refresh[_-]?)?token|secret|api[_-]?key|authorization|credentials?)["\']\s*:', text)):
        refuse("unsafe or empty reference content")
    return text


def _git(repo: Path, *args: str) -> bytes:
    # No checkout, filters, hooks, alternate work tree, credentials or lazy blob fetching.
    env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")
    try:
        return subprocess.run(
            ["git", "--no-pager", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=env, check=True, timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        refuse("cannot read the pinned local Git revision")


def _save(root: Path, content: bytes) -> str:
    checksum = hashlib.sha256(content).hexdigest()
    if inspect_broker_path(root, checksum):
        _read_snapshot(root, checksum, len(content))
    else:
        with open(root / checksum, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
            out.write(content)
    return checksum


def prepare(repo: Path, root: Path, revision: str, files: list[str], trees: list[str],
            renditions: dict[str, str]) -> dict:
    """Snapshot only explicitly selected tracked blobs from one immutable tree."""
    if not REVISION.fullmatch(revision) or _git(repo, "cat-file", "-t", revision).strip() != b"commit":
        refuse("use a full local commit ID")
    if Path(os.fsdecode(_git(repo, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve() != repo.resolve():
        refuse("choose the configured repository root")
    _git(repo, "merge-base", "--is-ancestor", revision, "HEAD")
    if root.resolve() != root or root.is_relative_to(repo.resolve()):
        refuse("catalog storage must be private and outside the project")
    for name in [*files, *renditions, *renditions.values()]:
        check_path(name)
    for folder in trees:
        check_path(folder + "/index.md")
    entries: dict[str, tuple[int, str]] = {}
    # Literal pathspecs prevent a reviewed filename from becoming a wildcard.
    if not files and not trees:
        refuse("select at least one file or documentation folder")
    listing = _git(repo, "--literal-pathspecs", "ls-tree", "-r", "-l", "-z", revision, "--",
                   *files, *trees, *renditions.values())
    selected = set(files)
    for raw in listing.split(b"\0"):
        if not raw:
            continue
        header, name = raw.split(b"\t", 1)
        path = name.decode("utf-8")
        mode, kind, oid, size = header.decode("ascii").split()
        if kind != "blob" or mode not in ("100644", "100755"):
            continue
        entries[path] = int(size), oid
        if Path(path).suffix.lower() in TEXT and any(path.startswith(tree + "/") for tree in trees):
            selected.add(path)
    if not 1 <= len(selected) <= MAX_FILES or not set(renditions).issubset(selected):
        refuse("check catalog size or rendition selection")

    def blob(path: str) -> bytes:
        if path not in entries or not 0 < entries[path][0] <= MAX_CATALOG:
            refuse("choose a bounded, tracked regular file")
        return _git(repo, "cat-file", "blob", entries[path][1])

    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    records = []
    seen = set()
    total = 0
    for path in sorted(selected):
        key = check_path(path)
        if key in seen:
            refuse("duplicate reference name")
        seen.add(key)
        original = blob(path)
        suffix = Path(key).suffix
        source = renditions.get(path, path)
        if source != path or suffix in RENDITIONS:
            if RENDITIONS.get(suffix) != Path(source).suffix.lower():
                refuse("expected a reviewed rendition in the same commit")
        content = original if source == path else blob(source)
        if Path(source).suffix.lower() in MEDIA:
            from .workflow_media import convert_media
            content = convert_media(source, content)
        total += len(content)
        if len(content) > MAX_FILE or total > MAX_CATALOG:
            refuse("reference budget exceeded")
        if suffix not in {".png", ".webp"}:
            check_text(content)
        records.append({
            "path": path, "sha256": _save(root, content), "source_sha256": hashlib.sha256(original).hexdigest(),
            "rendition": source if source != path else None,
        })
    catalog = {"revision": revision, "files": records}
    return {"catalog_sha256": _save(root, canonical_json(catalog).encode()), **catalog}


def main(argv=None) -> int:
    from .org_context import resolve_org
    from .workflow_access import WorkflowAccess

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--org", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--file", action="append", default=[])
    parser.add_argument("--tree", action="append", default=[])
    parser.add_argument("--rendition", nargs=2, action="append", default=[], metavar=("SOURCE", "REVIEWED"))
    args = parser.parse_args(argv)
    try:
        access = WorkflowAccess(resolve_org(args.repo.resolve(), args.org))
        access.require_operator()
        access.authorization()
        result = prepare(access.org.target_repo_root, access.live_input_root(), args.revision, args.file,
                         args.tree, dict(args.rendition))
    except (ValueError, OSError, OverflowError):
        print(json.dumps({"ok": False, "error": "REFUSE_INPUT: check operator access, paths, revision and size limits"}))
        return 1
    print(json.dumps({"ok": True, **result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
