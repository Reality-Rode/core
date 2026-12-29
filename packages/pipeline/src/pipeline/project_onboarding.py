"""Opt-in, preview-bound AGENTS.md edits for local Studio projects."""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

from .operator_store import _canonical_org, _stat
from .org_resolver import OrgPaths
from .orgs import validate_git_checkout_root
from .team_directories import match_team
from .team_setup import _team_data_lock

_LIMIT = 1024 * 1024
_VERSION = 1
_BODY = """## RealityRode project workflow

For a new local session, use the RealityRode interpreter and package paths configured for this client.
From the assigned project directory, check `python -P -B -m pipeline.session_hook --help`.
If Python cannot find pipeline, ask the owner to check Project instructions in Studio. Do not search other checkouts.
Run `python -P -B -m pipeline.session_hook admit --session <unique-id> --task "<short non-sensitive summary>" --auto-role --provider <provider>`.
Check the returned organization, team, workflow, role, required policies and forbidden actions before working.
If admission fails or the team is missing or unexpected, pause and check Team directories in Studio with the owner.

For a managed assignment, follow the existing Studio controller and its handoffs. Do not start another session.
Stay within the assigned project, paths and permissions. For missing documents, request the exact paths and
revision through Studio document access. Wait for operator approval before dispatch. Never expand your own access.

Report checks, results and blockers through the assigned workflow. For local sessions, finish with
`python -P -B -m pipeline.session_hook record --session <same-id> --actions <comma-separated-actions> --outcome <passed|failed|unknown>`.
Include `--shell-ran` if you ran shell commands. Keep credentials and private configuration outside the repository.
"""
_START = "<!-- RealityRode:begin"
_END = "<!-- RealityRode:end -->"
_SECTION = re.compile(
    rf"^{re.escape(_START)} v([1-9][0-9]*) (new|append|line) ([a-f0-9]{{64}}) -->\r?\n"
    rf"(.*?)^{re.escape(_END)}(?:\r?\n|\Z)", re.MULTILINE | re.DOTALL,
)


def _block(origin: str, newline: str) -> str:
    checksum = sha256(_BODY.encode()).hexdigest()
    return f"{_START} v{_VERSION} {origin} {checksum} -->\n{_BODY}{_END}\n".replace("\n", newline)


def _read(path: Path) -> bytes | None:
    try:
        entry = _stat(path)
    except FileNotFoundError:
        return None
    if entry.st_size > _LIMIT:
        raise ValueError("REFUSE_INSTRUCTIONS")
    with path.open("rb") as stream:
        if not os.path.samestat(entry, os.fstat(stream.fileno())):
            raise ValueError("REFUSE_STALE")
        data = stream.read(_LIMIT + 1)
    if len(data) > _LIMIT or b"\x00" in data:
        raise ValueError("REFUSE_INSTRUCTIONS")
    return data


def _preview(org: OrgPaths, data: bytes | None) -> tuple[dict, bytes, bytes | None]:
    # Preserve BOM, line endings, missing final newline and all text outside the block.
    raw = data or b""
    bom = raw[:3] if raw.startswith(b"\xef\xbb\xbf") else b""
    text = raw[len(bom):].decode("utf-8")
    # A trailing standalone CR belongs to the original text. Insert a full
    # separator so removal cannot mistake that CR for part of an added CRLF.
    newline = "\r\n" if "\r\n" in text or text.endswith("\r") else "\n"
    match = _SECTION.search(text)
    if text.count(_START) != int(bool(match)) or text.count(_END) != int(bool(match)):
        raise ValueError("REFUSE_INSTRUCTIONS")
    if match:
        version, origin, checksum, body = match.groups()
        body = body.replace("\r\n", "\n")
        if int(version) > _VERSION or sha256(body.encode()).hexdigest() != checksum:
            raise ValueError("REFUSE_INSTRUCTIONS")
        status = "current" if int(version) == _VERSION and body == _BODY else "outdated"
        before, after = text[:match.start()], text[match.end():]
    else:
        status = "absent"
        origin = "new" if data is None else "append"
        before, after = text, ""
        if text and not text.endswith("\n"):
            origin = "line"
            before += newline
    block = _block(origin, newline)
    updated = bom + (before + block + after).encode()
    if origin == "line" and not after:
        before = before.removesuffix("\r\n") if before.endswith("\r\n") else before.removesuffix("\n")
    removed = bom + (before + after).encode()
    target = str(org.target_repo_root)
    scope = f"{org.org_id}\0{target}\0{data is None}\0{block}\0".encode()
    return {
        "target": target, "version": sha256(scope + raw).hexdigest(), "status": status,
        "exists": data is not None, "block": block,
    }, updated, None if origin == "new" and not removed else removed


def _target(org: OrgPaths) -> Path:
    try:
        current = _canonical_org(org)
        target = validate_git_checkout_root(current.target_repo_root, local_only=True)
        if target.is_relative_to(current.code_root) or current.code_root.is_relative_to(target):
            raise ValueError
        return target / "AGENTS.md"
    except (OSError, ValueError):
        raise ValueError("REFUSE_TARGET") from None


def _response(org: OrgPaths, preview: dict) -> dict:
    # Local client setup only. Never include the parent's environment or persist
    # these paths in the managed block, exports or workflow submissions.
    try:
        route = match_team(org.code_root, org.target_repo_root)
    except ValueError:
        route = None
    packages = ("pipeline", "knowledge", "harness", "metrics", "closedloop", "runtime")
    runtime = {
        "python": sys.executable,
        "python_path": os.pathsep.join(str(org.code_root / "packages" / name / "src") for name in packages),
        "team_id": route.team_id if route and route.org_id == org.org_id else None,
    }
    return {"instructions": {**preview, "runtime": runtime}}


def _replace_existing(path: Path, temporary: Path) -> None:
    if os.name == "nt":
        # Preserve the original DACL and alternate streams. Never request the
        # flags that allow Windows to ignore merge errors or ACL failures.
        import ctypes
        from ctypes import wintypes

        replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
        replace.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                            wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID)
        replace.restype = wintypes.BOOL
        # ReplaceFileW computes inherited permissions using the replacement's
        # parent. Move the private stage beside the target first. On Windows a
        # same-volume rename retains its private DACL and refuses collisions.
        sibling = temporary.parent.with_name(temporary.parent.name + ".tmp")
        temporary.rename(sibling)
        try:
            _stat(sibling, private=True)
            if not replace(str(path), str(sibling), None, 0, None, None):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            sibling.unlink(missing_ok=True)
        return
    original = _stat(path)
    staged = _stat(temporary)
    # Reject metadata we cannot reproduce using portable chmod.
    if (original.st_uid != staged.st_uid or original.st_gid != staged.st_gid
            or original.st_mode & 0o7000 or not hasattr(os, "listxattr")
            or os.listxattr(path) or os.listxattr(temporary)):
        raise ValueError("REFUSE_INSTRUCTIONS")
    temporary.chmod(stat.S_IMODE(original.st_mode))
    os.replace(temporary, path)


def _write(org: OrgPaths, path: Path, previous: bytes | None, content: bytes | None) -> None:
    if content is not None and len(content) > _LIMIT:
        raise ValueError("REFUSE_INSTRUCTIONS")
    if content is None:
        if _target(org) != path or _read(path) != previous:
            raise ValueError("REFUSE_STALE")
        path.unlink()
        return
    if previous is None:
        # A new file contains only the public instructions. Create it with the
        # project's normal permissions, without replacing a concurrent edit.
        if _target(org) != path:
            raise ValueError("REFUSE_STALE")
        with path.open("xb") as stream:
            stream.write(content)
        return
    # Keep the merged contents private even when the parent checkout is shared.
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".rr-instructions-") as folder:
        staging = Path(folder)
        _stat(staging, directory=True, private=True)
        temporary = staging / "instructions"
        with open(temporary, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            _stat(temporary, private=True)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if _target(org) != path or _read(path) != previous:
            raise ValueError("REFUSE_STALE")
        _replace_existing(path, temporary)


def studio_instructions(org: OrgPaths, payload: dict) -> dict:
    action = payload.get("action")
    if action not in ("preview", "install", "update", "remove") or set(payload) != (
        {"action"} if action == "preview" else {"action", "version"}
    ):
        raise ValueError("REFUSE_REQUEST")
    path = _target(org)
    try:
        if action == "preview":
            return _response(org, _preview(org, _read(path))[0])
        with _team_data_lock(org.code_root, org.org_root, create=True):
            original = _read(path)
            preview, updated, removed = _preview(org, original)
            if payload["version"] != preview["version"] or (action == "install") != (preview["status"] == "absent"):
                raise ValueError("REFUSE_STALE")
            result = removed if action == "remove" else updated
            if result != original:
                _write(org, path, original, result)
            return _response(org, _preview(org, result)[0])
    except (OSError, ValueError) as exc:
        if str(exc) in ("REFUSE_STALE", "REFUSE_TARGET"):
            raise
        raise ValueError("REFUSE_INSTRUCTIONS") from None
