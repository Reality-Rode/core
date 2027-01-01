"""Local Studio onboarding and preview-bound AGENTS.md and CLAUDE.md edits."""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

import yaml

from . import project_runtime
from .operator_store import _canonical_org, _stat
from .org_context import resolve_org
from .org_resolver import OrgPaths
from .orgs import validate_git_checkout_root
from .records_location import overlaps_engine
from .team_directories import directory_lock, ensure_project_team, match_team
from .team_setup import _team_data_lock

_LIMIT = 1024 * 1024
_VERSION = 1
_LEGACY = """For a new local session, use the RealityRode interpreter and package paths configured for this client."""
_BODY = """## RealityRode project workflow

{setup}
From the assigned project directory, check `{hook} --help`.
If Python cannot find pipeline, ask the owner to check Project instructions in Studio. Do not search other checkouts.
For local sessions, run `{hook} admit --session <unique-id> --task "<short non-sensitive summary>" --auto-role --provider <name>`.
The summary chooses the role. Start it with the user's own verb and keep any limit they set, such as "dry run only".
Add `--feature "<name or ID>"` with the feature this work belongs to. `{hook} features` lists them.
Only when none fits, start one with `--feature "<new name>" --new-feature`. When you review another session's work, add `--reviews "<its session ID>"`.
In Claude Code, also add `--claude-session=<chat ID>`. The chat ID is in the `CLAUDE_CODE_SESSION_ID` environment variable.
Use the provider name for the application you are running in:
- Codex: `openai`
- Claude Code: `anthropic`
- Another host: the provider of the model in use, such as `xai`
Check the returned organization, team, workflow, role, required policies and forbidden actions before working.
If admission fails, do not record that attempt. For a missing or unexpected team, check Team directories in Studio with the owner.

For a managed assignment or `REFUSE_MANAGED`, follow the existing Studio run and its handoffs. Do not start another session.
For a new managed run, ask an authorized operator to use `workflow preview --workflow <id> --task "<summary>"`
with the same session hook from the assigned project. Only after review may the operator use `workflow start`
with the same workflow and task plus `--run <unique-id>`.
Stay within the assigned project, paths and permissions. For missing documents, request the exact paths and
revision through Studio document access. Wait for operator approval before dispatch. Never expand your own access.

Report checks, results and blockers through the assigned workflow. For admitted local sessions, finish with
`{hook} record --session <same-id> --actions <comma-separated-actions> --outcome <passed|failed|unknown>`.
Include `--shell-ran` if you ran shell commands. Keep credentials and private configuration outside the repository.
"""
# Claude Code skips AGENTS.md when a CLAUDE.md does not import it.
# The blank line ends any HTML the file finishes with, where imports are ignored.
_CLAUDE_BODY = "\n@AGENTS.md\n"
_CLAUDE_ACTIONS = {"install-claude": "install", "update-claude": "update", "remove-claude": "remove"}
_FENCE = re.compile(r"\s*(`{3,}(?=[^`]*$)|~{3,})")
_RAW_HTML = re.compile(r"<(?:pre|script|style|textarea)\b", re.IGNORECASE)
_OPEN_HTML = re.compile(r"<(pre|script|style|textarea)\b(?!.*</\1)", re.IGNORECASE | re.DOTALL)
_START = "<!-- RealityRode:begin"
_END = "<!-- RealityRode:end -->"
_SECTION = re.compile(
    rf"^{re.escape(_START)} v([1-9][0-9]*) (new|append|line) ([a-f0-9]{{64}}) -->\r?\n"
    rf"(.*?)^{re.escape(_END)}(?:\r?\n|\Z)", re.MULTILINE | re.DOTALL,
)


def _hook(org: OrgPaths) -> str:
    # Only the opaque project key appears in a shareable checkout. The local
    # harness path and dependency paths belong to the private environment.
    folder = f".reality-rode/project-runtimes/{project_runtime.runtime_key(org)}"
    if os.name == "nt":
        python = f'& "$HOME/{folder}/Scripts/python.exe"'
    else:
        python = f'"$HOME/{folder}/bin/python"'
    return f"{python} -I -B -m pipeline.session_hook"


def _body(org: OrgPaths, python: Path | None) -> str:
    if python is None:
        return _BODY.format(setup=_LEGACY, hook="python -P -B -m pipeline.session_hook")
    shell = "PowerShell" if os.name == "nt" else "a POSIX shell"
    setup = (
        f"For a new local session in {shell}, use the dedicated interpreter below. "
        f"It connects to the installed Studio harness for `{org.org_id}`. Leave PYTHONPATH and --repo unset.\n"
        "If this interpreter is missing, open Project instructions in Studio and set up Python on this machine."
    )
    return _BODY.format(setup=setup, hook=_hook(org))


def _block(origin: str, newline: str, body: str) -> str:
    checksum = sha256(body.encode()).hexdigest()
    return f"{_START} v{_VERSION} {origin} {checksum} -->\n{body}{_END}\n".replace("\n", newline)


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


def _preview(org: OrgPaths, data: bytes | None, expected: str, name: str = "AGENTS.md") -> tuple[dict, bytes, bytes | None]:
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
        status = "current" if int(version) == _VERSION and body == expected else "outdated"
        before, after = text[:match.start()], text[match.end():]
    else:
        status = "absent"
        origin = "new" if data is None else "append"
        before, after = text, ""
        if text and not text.endswith("\n"):
            origin = "line"
            before += newline
    block = _block(origin, newline, expected)
    updated = bom + (before + block + after).encode()
    if origin == "line" and not after:
        before = before.removesuffix("\r\n") if before.endswith("\r\n") else before.removesuffix("\n")
    removed = bom + (before + after).encode()
    target = str(org.target_repo_root)
    scope = f"{org.org_id}\0{target}\0{name}\0{data is None}\0{block}\0".encode()
    return {
        "target": target, "version": sha256(scope + raw).hexdigest(), "status": status,
        "exists": data is not None, "block": block,
    }, updated, None if origin == "new" and not removed else removed


def _outside_fences(text: str) -> tuple[list[str], bool]:
    """Return the lines outside fenced code, and whether a fence is still open at the end."""
    lines, fence = [], ""
    for line in text.splitlines():
        if fence:
            mark = line.strip()
            if len(mark) >= len(fence) and not mark.strip(fence[0]):
                fence = ""
        elif match := _FENCE.match(line):
            fence = match[1]
            lines.append("")
        else:
            lines.append(line)
    return lines, bool(fence)


def _imports_agents(data: bytes, reference: str) -> bool:
    """Report an import only where Claude Code certainly reads it.

    A missed import costs a duplicate. A false one would hide the problem, so any
    paragraph with code spans or HTML does not count.
    """
    text = "\n".join(_outside_fences(data.decode("utf-8-sig"))[0])
    if _RAW_HTML.search(text):
        return False
    text = re.sub(r"<!--.*?(?:-->|\Z)", "<", text, flags=re.DOTALL)
    return any(
        re.search(rf"^(?!\[[^\]]*\]:)(?:\S.*\s)?@{reference}[.,;:!?]?(?=\s|$)", paragraph, re.MULTILINE)
        for paragraph in re.split(r"\n\s*\n", text) if "`" not in paragraph and "<" not in paragraph
    )


def _claude_edit(org: OrgPaths) -> tuple[Path, bytes | None, dict, bytes, bytes | None]:
    path = _target(org, "CLAUDE.md")
    data = _read(path)
    return path, data, *_preview(org, data, _CLAUDE_BODY, "CLAUDE.md")


def _claude_state(org: OrgPaths) -> dict:
    """Report whether Claude Code can reach AGENTS.md. Never returns the user's own text.

    `none`: nothing hides it. `imported`: the user's file already imports it.
    `absent`, `current`, `outdated`: the managed block in CLAUDE.md. `manual`: another
    Claude file hides it, and Studio does not edit that file. `dangling`: the managed
    import remains but AGENTS.md is gone. `refused`: unsafe to manage.
    """
    path = _target(org, "CLAUDE.md")
    managed = None
    try:
        agents = path.with_name("AGENTS.md")
        if path.exists() and agents.exists() and path.samefile(agents):
            return {"status": "imported"}
        _, data, preview, _, _ = _claude_edit(org)
        if data and data.strip():
            managed = {key: preview[key] for key in ("status", "version", "block")}
            before = data.decode("utf-8-sig").split(_START)[0]
            lines, open_fence = _outside_fences(before)
            if open_fence or _OPEN_HTML.search("\n".join(lines)):
                return {"status": "refused"}
            if preview["status"] != "absent":
                return managed if agents.exists() else {**managed, "status": "dangling"}
            if _imports_agents(data, r"(?:\./)?AGENTS\.md"):
                return {"status": "imported"}
    except (OSError, ValueError):
        return {"status": "refused"}
    hiding = None
    for name, line, reference in ((".claude/CLAUDE.md", "@../AGENTS.md", r"\.\./AGENTS\.md"),
                                  ("CLAUDE.local.md", "@AGENTS.md", r"(?:\./)?AGENTS\.md")):
        other = path.parent / name
        try:
            text = _read(other)
            if not text or not text.strip():
                continue
            if _imports_agents(text, reference):
                return {"status": "imported"}
        except (OSError, ValueError):
            pass
        hiding = hiding or {"status": "manual", "file": name, "line": line}
    return managed or hiding or {"status": "none"}


def _target(org: OrgPaths, name: str = "AGENTS.md") -> Path:
    try:
        current = _canonical_org(org)
        target = validate_git_checkout_root(current.target_repo_root, local_only=True)
        if overlaps_engine(current.code_root, target):
            raise ValueError
        return target / name
    except (OSError, ValueError):
        raise ValueError("REFUSE_TARGET") from None


def _response(org: OrgPaths, preview: dict, python: Path | None) -> dict:
    # Local client setup only. Never include the parent's environment or persist
    # these paths in the managed block, exports or workflow submissions.
    try:
        route = match_team(org.code_root, org.target_repo_root)
    except ValueError:
        route = None
    packages = ("pipeline", "knowledge", "harness", "metrics", "closedloop", "runtime")
    runtime = {
        "dedicated": python is not None,
        "python": str(python) if python else sys.executable,
        "python_path": "" if python else os.pathsep.join(str(org.code_root / "packages" / name / "src") for name in packages),
        "check_command": (_hook(org) if python else "python -P -B -m pipeline.session_hook") + " --help",
        "team_id": route.team_id if route and route.org_id == org.org_id else None,
    }
    return {"instructions": {**preview, "runtime": runtime, "claude": _claude_state(org)}}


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
        if _target(org, path.name) != path or _read(path) != previous:
            raise ValueError("REFUSE_STALE")
        path.unlink()
        return
    if previous is None:
        # A new file contains only the public instructions. Create it with the
        # project's normal permissions, without replacing a concurrent edit.
        if _target(org, path.name) != path:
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
        if _target(org, path.name) != path or _read(path) != previous:
            raise ValueError("REFUSE_STALE")
        _replace_existing(path, temporary)


def _check_route(org: OrgPaths) -> None:
    """A second organization targeting the same checkout cannot claim its existing block."""
    try:
        route = match_team(org.code_root, org.target_repo_root)
        if route and (route.org_id != org.org_id or route.directory != org.target_repo_root):
            raise ValueError("REFUSE_ROUTE")
    except (ValueError, OSError, yaml.YAMLError):
        raise ValueError("REFUSE_ROUTE") from None


def _setup(org: OrgPaths) -> Path:
    _check_route(org)
    python = project_runtime.ensure_runtime(org)
    try:
        _target(org)
        ensure_project_team(org.code_root, org.org_id, org.target_repo_root)
    except (ValueError, OSError, yaml.YAMLError):
        raise ValueError("REFUSE_ROUTE") from None
    return python


def _apply_claude(org: OrgPaths, action: str, version: str) -> None:
    """Edit only the managed import in an existing CLAUDE.md."""
    # Removal stays available after later edits elsewhere in the file.
    if action != "remove" and _claude_state(org)["status"] == "refused":
        raise ValueError("REFUSE_INSTRUCTIONS")
    path, original, preview, updated, removed = _claude_edit(org)
    if original is None or version != preview["version"] or (action == "install") != (preview["status"] == "absent"):
        raise ValueError("REFUSE_STALE")
    # An import needs a file to point at.
    if action != "remove" and _read(path.with_name("AGENTS.md")) is None:
        raise ValueError("REFUSE_STALE")
    result = removed if action == "remove" else updated
    if result != original:
        with directory_lock(org.code_root):
            _check_route(org)
            _write(org, path, original, result)


def onboard_project(root: Path, org_id: str) -> dict:
    """Run after an explicit project creation request. Never replace an existing managed block silently."""
    try:
        org = resolve_org(root, org_id)
        preview = studio_instructions(org, {"action": "preview"})["instructions"]
        prepared = studio_instructions(org, {"action": "setup", "version": preview["version"]})["instructions"]
        if prepared["status"] == "absent":
            prepared = studio_instructions(org, {"action": "install", "version": prepared["version"]})["instructions"]
        if prepared["status"] != "current":
            raise ValueError("REFUSE_INSTRUCTIONS")
        if not prepared["runtime"]["team_id"]:
            raise ValueError("REFUSE_ROUTE")
        if not prepared["runtime"]["dedicated"]:
            raise ValueError("REFUSE_RUNTIME")
        return {"ready": True}
    except (ValueError, OSError, RuntimeError, yaml.YAMLError) as exc:
        message = {
            "REFUSE_ROUTE": "Check the checkout assignment in Team directories before retrying.",
            "REFUSE_TARGET": "Check that the target is a separate, local Git checkout.",
            "REFUSE_RUNTIME": "Check Studio’s Python installation and private profile permissions, then retry Python setup.",
            "REFUSE_RUNTIME_CONFLICT": "An existing project environment failed verification. Have the operator inspect it before retrying.",
            "REFUSE_STALE": "The project changed during setup. Preview the instructions again.",
        }.get(str(exc), "Check AGENTS.md and review the instructions in Project instructions.")
        return {"ready": False, "error": message}


def studio_instructions(org: OrgPaths, payload: dict) -> dict:
    action = payload.get("action")
    if action not in ("preview", "setup", "install", "update", "remove", *_CLAUDE_ACTIONS) or set(payload) != (
        {"action"} if action == "preview" else {"action", "version"}
    ):
        raise ValueError("REFUSE_REQUEST")
    path = _target(org)
    try:
        if action == "preview":
            python = project_runtime.runtime_python(org)
            return _response(org, _preview(org, _read(path), _body(org, python))[0], python)
        with _team_data_lock(org.code_root, org.org_root, create=True):
            original = _read(path)
            python = project_runtime.runtime_python(org)
            if action in _CLAUDE_ACTIONS:
                _apply_claude(org, _CLAUDE_ACTIONS[action], payload["version"])
                return _response(org, _preview(org, original, _body(org, python))[0], python)
            preview, updated, removed = _preview(org, original, _body(org, python))
            if payload["version"] != preview["version"]:
                raise ValueError("REFUSE_STALE")
            if action == "setup":
                python = _setup(org)
                if _target(org) != path or _read(path) != original:
                    raise ValueError("REFUSE_STALE")
                return _response(org, _preview(org, original, _body(org, python))[0], python)
            if (action == "install") != (preview["status"] == "absent"):
                raise ValueError("REFUSE_STALE")
            result = removed if action == "remove" else updated
            if result != original:
                with directory_lock(org.code_root):
                    _check_route(org)
                    _write(org, path, original, result)
            return _response(org, _preview(org, result, _body(org, python))[0], python)
    except (OSError, ValueError) as exc:
        if str(exc) in ("REFUSE_STALE", "REFUSE_TARGET", "REFUSE_ROUTE", "REFUSE_RUNTIME", "REFUSE_RUNTIME_CONFLICT"):
            raise
        raise ValueError("REFUSE_INSTRUCTIONS") from None
