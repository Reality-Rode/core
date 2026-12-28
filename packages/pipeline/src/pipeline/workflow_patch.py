"""Apply assignment-bound text changes in a private Git checkout."""

from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .git_enforcement import broker_relative_path, inspect_broker_path
from .workflow_guard import inspect_broker_changes, validate_broker_operations
from .workflow_spec import WorkflowContractError

_HEAD = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_MAX_PATCH_BYTES = 256_000
_MAX_OPERATIONS = 128


@dataclass(frozen=True)
class PatchApplication:
    workspace: Path
    changed_paths: tuple[str, ...]
    digest: str
    baseline_head: str


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _directory(path: Path, *, create: bool = False) -> None:
    for directory in (*reversed(path.parents), path):
        try:
            info = directory.lstat()
        except FileNotFoundError:
            if not create:
                raise
            directory.mkdir(mode=0o700, exist_ok=True)
            info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise WorkflowContractError("REFUSE_POLICY: broker storage contains a link or non-directory")


def _git(
    repo: Path, *args: str, data: bytes | None = None, output: BinaryIO | None = None,
    source: BinaryIO | None = None,
) -> bytes:
    # Use only repository-local configuration. The candidate starts with a
    # broker-created config and an empty template, with hooks disabled.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    })
    try:
        result = subprocess.run(
            ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false",
             "-c", "core.autocrlf=false", "-c", "core.protectNTFS=true", "-c", "core.longpaths=true",
             "-C", str(repo), *args],
            cwd=repo.anchor, env=env, input=data, stdin=source, stdout=output or subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorkflowContractError("REFUSE_PATCH: Git operation could not complete") from exc
    if result.returncode:
        raise WorkflowContractError("REFUSE_PATCH: Git operation failed")
    return result.stdout or b""


def _baseline_tree(repo: Path, head: str, *, storage_path: str | None = None) -> None:
    paths = set()
    for entry in _git(repo, "ls-tree", "-r", "-t", "-z", head).decode("utf-8").split("\0"):
        if not entry:
            continue
        metadata, path = entry.split("\t", 1)
        mode = metadata.split(" ", 1)[0]
        key = path.casefold()
        if storage_path and (key == storage_path or key.startswith(storage_path + "/")):
            raise WorkflowContractError("REFUSE_POLICY: patch storage overlaps tracked source")
        if (
            mode not in {"040000", "100644", "100755"}
            or path != broker_relative_path(path)
            or ".git" in key.split("/")
            or key in paths
        ):
            raise WorkflowContractError("REFUSE_PATCH: baseline contains an unsupported Git tree entry")
        paths.add(key)


def capture_patch_baseline(repo: Path, *, storage_root: Path) -> str:
    """Pin the repository's committed HEAD locally without writing to its checkout."""
    repo = Path(repo).resolve()
    storage_root = Path(os.path.abspath(storage_root))
    if repo.is_relative_to(storage_root) or any(part.casefold() == ".git" for part in storage_root.parts):
        raise WorkflowContractError("REFUSE_POLICY: patch storage overlaps the source repository")
    try:
        top = Path(_git(repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
        if top != repo:
            raise WorkflowContractError("REFUSE_PATCH: baseline requires the exact Git worktree root")
        head = _git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
        if not _HEAD.fullmatch(head):
            raise WorkflowContractError("REFUSE_PATCH: baseline requires a full Git commit ID")
        storage_path = None
        if storage_root.is_relative_to(repo):
            storage_path = storage_root.relative_to(repo).as_posix().casefold()
        _baseline_tree(repo, head, storage_path=storage_path)
        baselines = storage_root / "baselines"
        _directory(baselines, create=True)
        destination = baselines / head
        if destination.exists() and inspect_broker_path(baselines, f"{head}/baseline.pack"):
            return head
        with tempfile.TemporaryDirectory(prefix=".pending-", dir=baselines) as temporary:
            pending = Path(temporary) / "baseline"
            pending.mkdir()
            with (pending / "baseline.pack").open("xb") as pack:
                _git(repo, "pack-objects", "--stdout", "--revs", data=f"{head}\n".encode("ascii"), output=pack)
                pack.flush()
                os.fsync(pack.fileno())
            try:
                pending.rename(destination)
            except OSError:
                if not inspect_broker_path(baselines, f"{head}/baseline.pack"):
                    raise
        return head
    except WorkflowContractError:
        raise
    except (OSError, ValueError) as exc:
        raise WorkflowContractError("REFUSE_PATCH: baseline could not be pinned safely") from exc


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _parse(
    payload: bytes, assignment: Mapping[str, object], baseline_head: str,
) -> tuple[list[dict[str, str]], dict[str, bytes]]:
    if not isinstance(payload, bytes) or not 0 < len(payload) <= _MAX_PATCH_BYTES:
        raise WorkflowContractError("REFUSE_PATCH: patch artifact exceeds its limit or is not bytes")
    try:
        patch = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:
        raise WorkflowContractError("REFUSE_PATCH: patch artifact must be unambiguous UTF-8 JSON") from exc
    if not isinstance(patch, dict) or set(patch) != {"version", "assignment_id", "baseline_head", "operations"}:
        raise WorkflowContractError("REFUSE_PATCH: invalid patch artifact fields")
    assigned_id = assignment.get("assignment_id")
    if (
        not isinstance(assigned_id, str) or not assigned_id
        or assignment.get("output_contract") != "patch-v1"
        or patch["version"] != "patch-v1"
        or patch["assignment_id"] != assigned_id
        or not isinstance(baseline_head, str) or not _HEAD.fullmatch(baseline_head)
        or patch["baseline_head"] != baseline_head
    ):
        raise WorkflowContractError("REFUSE_PATCH: patch does not match its assignment and baseline")
    operations = patch["operations"]
    if not isinstance(operations, list) or not 0 < len(operations) <= _MAX_OPERATIONS:
        raise WorkflowContractError("REFUSE_PATCH: invalid number of patch operations")
    write_set = []
    contents = {}
    for operation in operations:
        if not isinstance(operation, dict):
            raise WorkflowContractError("REFUSE_PATCH: patch operation must be an object")
        kind = operation.get("kind")
        fields = {"kind", "path"} if kind == "delete" else {"kind", "path", "content"}
        if kind not in ("create", "modify", "delete") or set(operation) != fields:
            raise WorkflowContractError("REFUSE_PATCH: unsupported patch operation")
        path = broker_relative_path(operation["path"])
        path.encode("utf-8")
        if path != operation["path"]:
            raise WorkflowContractError("REFUSE_PATCH: patch paths must use forward slashes")
        if kind != "delete":
            content = operation["content"]
            if not isinstance(content, str) or "\0" in content:
                raise WorkflowContractError("REFUSE_PATCH: replacement content must be UTF-8 text")
            contents[path] = content.encode("utf-8")
        write_set.append({"kind": kind, "path": path})
    return write_set, contents


def _materialize(workspace: Path, pack: Path, head: str) -> None:
    workspace.mkdir(mode=0o700)
    object_format = "sha1" if len(head) == 40 else "sha256"
    _git(workspace, "init", "--quiet", "--template=", f"--object-format={object_format}")
    with pack.open("rb") as stream:
        _git(workspace, "index-pack", "--stdin", source=stream)
    _baseline_tree(workspace, head)
    _git(workspace, "checkout", "--quiet", "--detach", head)


def _inspect_config(workspace: Path, head: str) -> None:
    if inspect_broker_path(workspace, ".git/commondir"):
        raise WorkflowContractError("REFUSE_PATCH: candidate Git configuration redirects its metadata")
    if not inspect_broker_path(workspace, ".git/config"):
        raise WorkflowContractError("REFUSE_PATCH: candidate Git configuration is missing")
    config = configparser.ConfigParser(interpolation=None)
    with (workspace / ".git/config").open("rb") as stream:
        data = stream.read(4097)
    try:
        if len(data) > 4096:
            raise ValueError("oversize Git configuration")
        config.read_string(data.decode("ascii"))
    except (configparser.Error, ValueError) as exc:
        raise WorkflowContractError("REFUSE_PATCH: candidate Git configuration is invalid") from exc
    expected_sections = {"core"} if len(head) == 40 else {"core", "extensions"}
    optional_flags = {"filemode", "logallrefupdates", "symlinks", "ignorecase", "precomposeunicode"}
    core = dict(config["core"]) if "core" in config else {}
    version = "0" if len(head) == 40 else "1"
    if (
        config.defaults()
        or set(config.sections()) != expected_sections
        or core.pop("repositoryformatversion", None) != version
        or core.pop("bare", None) != "false"
        or not set(core) <= optional_flags
        or any(value not in {"true", "false"} for value in core.values())
        or (len(head) == 64 and dict(config["extensions"]) != {"objectformat": "sha256"})
    ):
        raise WorkflowContractError("REFUSE_PATCH: candidate Git configuration differs from broker settings")


def _observe(workspace: Path, *, baseline_head: str) -> list[str]:
    _directory(workspace / ".git")
    _inspect_config(workspace, baseline_head)
    top = Path(_git(workspace, "rev-parse", "--show-toplevel").decode("utf-8").strip())
    if top.resolve() != workspace or _git(workspace, "rev-parse", "HEAD").decode("ascii").strip() != baseline_head:
        raise WorkflowContractError("REFUSE_PATCH: candidate Git worktree or baseline has changed")
    staged = _git(workspace, "diff-index", "--cached", "--name-only", "-z", baseline_head)
    entries = _git(workspace, "ls-files", "-v", "-z").split(b"\0")
    if staged or any(entry and not entry.startswith(b"H ") for entry in entries):
        raise WorkflowContractError("REFUSE_PATCH: candidate Git index has changed")
    status = _git(
        workspace, "status", "--porcelain=v1", "-z", "-uno", "--no-renames", "--ignore-submodules=none",
    ).decode("utf-8")
    # No exclusions, so an ignored extra is still a postinspection failure.
    extras = _git(workspace, "ls-files", "--others", "-z").decode("utf-8")
    paths = [entry[3:] for entry in status.split("\0") if entry]
    paths.extend(entry for entry in extras.split("\0") if entry)
    return sorted({broker_relative_path(path) for path in paths})


def _write(path: Path, content: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def _application(
    *, storage_root: Path, baseline_head: str, assignment: Mapping[str, object],
    permissions: Mapping[str, object], payload: bytes, create: bool,
    other_assignments: Sequence[Mapping[str, object]],
) -> PatchApplication:
    root = Path(os.path.abspath(storage_root))
    operations, contents = _parse(payload, assignment, baseline_head)
    restrictions = [{
        "allowed_actions": permissions.get("allowed_actions"),
        "allowed_paths": permissions.get("exclusive_paths"),
        "denied_paths": permissions.get("denied_paths"),
    }]
    binding = {
        "assignment_digest": _digest(_canonical(dict(assignment))),
        "patch_digest": _digest(payload),
        "baseline_head": baseline_head,
    }
    candidates = root / "candidates"
    _directory(candidates, create=create)
    # Keep checkout paths short on Windows. The receipt still compares the
    # complete binding, so a directory-name collision cannot return a result.
    destination = candidates / hashlib.sha256(_canonical(binding)).hexdigest()[:32]

    def preflight(workspace: Path, *, applied: bool = False) -> list[str]:
        return validate_broker_operations(
            workspace, assignment=assignment, operations=operations, restrictions=restrictions,
            other_assignments=other_assignments, applied=applied,
        )

    def receipt(workspace: Path, paths: list[str]) -> tuple[bytes, tuple[str, ...]]:
        observed = tuple(inspect_broker_changes(
            workspace, baseline_head=baseline_head, expected_paths=paths, observe=_observe,
        ))
        files = {}
        for path, content in contents.items():
            target = workspace / path
            with target.open("rb") as stream:
                if stream.read(len(content) + 1) != content:
                    raise WorkflowContractError("REFUSE_PATCH: applied file data differs from the validated patch")
            files[path] = {"digest": _digest(content), "mode": stat.S_IMODE(target.stat().st_mode)}
        return _canonical({**binding, "changed_paths": observed, "files": files}), observed

    def verify() -> PatchApplication:
        _directory(destination)
        workspace = destination / "workspace"
        if not inspect_broker_path(destination, "receipt.json"):
            raise WorkflowContractError("REFUSE_PATCH: candidate receipt is missing")
        expected, observed = receipt(workspace, preflight(workspace, applied=True))
        with (destination / "receipt.json").open("rb") as stream:
            if stream.read(len(expected) + 1) != expected:
                raise WorkflowContractError("REFUSE_PATCH: candidate receipt does not match the observed output")
        return PatchApplication(workspace, observed, _digest(expected), baseline_head)

    if destination.exists() or not create:
        return verify()
    pack_path = f"{baseline_head}/baseline.pack"
    if not inspect_broker_path(root / "baselines", pack_path):
        raise WorkflowContractError("REFUSE_PATCH: immutable baseline is missing")
    with tempfile.TemporaryDirectory(prefix=".pending-candidate-", dir=candidates) as temporary:
        pending = Path(temporary) / "candidate"
        pending.mkdir()
        workspace = pending / "workspace"
        _materialize(workspace, root / "baselines" / pack_path, baseline_head)
        inspect_broker_changes(workspace, baseline_head=baseline_head, expected_paths=[], observe=_observe)
        paths = preflight(workspace)
        for operation in operations:
            path = operation["path"]
            target = workspace / path
            if operation["kind"] == "delete":
                target.unlink()
            elif operation["kind"] == "create":
                _write(target, contents[path])
            else:
                with target.open("r+b") as stream:
                    stream.write(contents[path])
                    stream.truncate()
                    stream.flush()
                    os.fsync(stream.fileno())
        value, observed = receipt(workspace, paths)
        _write(pending / "receipt.json", value)
        try:
            pending.rename(destination)
        except OSError:
            if not destination.exists():
                raise
            return verify()
    return PatchApplication(destination / "workspace", observed, _digest(value), baseline_head)


def apply_managed_patch(
    *, storage_root: Path, baseline_head: str, assignment: Mapping[str, object],
    permissions: Mapping[str, object], payload: bytes,
    other_assignments: Sequence[Mapping[str, object]] = (),
) -> PatchApplication:
    """Return the validated existing result or publish one isolated candidate."""
    try:
        return _application(
            storage_root=storage_root, baseline_head=baseline_head, assignment=assignment,
            permissions=permissions, payload=payload, create=True, other_assignments=other_assignments,
        )
    except WorkflowContractError:
        raise
    except (OSError, ValueError) as exc:
        raise WorkflowContractError("REFUSE_PATCH: could not apply and inspect the isolated candidate") from exc


def verify_patch_application(
    *, storage_root: Path, baseline_head: str, assignment: Mapping[str, object],
    permissions: Mapping[str, object], payload: bytes,
    other_assignments: Sequence[Mapping[str, object]] = (),
) -> PatchApplication:
    """Reinspect a published candidate without restoring missing state."""
    try:
        return _application(
            storage_root=storage_root, baseline_head=baseline_head, assignment=assignment,
            permissions=permissions, payload=payload, create=False, other_assignments=other_assignments,
        )
    except WorkflowContractError:
        raise
    except (OSError, ValueError) as exc:
        raise WorkflowContractError("REFUSE_PATCH: could not verify the published candidate") from exc
