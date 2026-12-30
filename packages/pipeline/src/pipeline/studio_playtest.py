"""Operator-supervised Studio Dash replay and its private dashboard evidence."""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import NamedTemporaryFile

from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root, validate_slug
from .records_location import overlaps_engine
from .records_location import orgs_root, record_root


_REPLAY_LIMIT = 256 * 1024
_SNAPSHOT_LIMIT = 4 * ((_REPLAY_LIMIT + 2) // 3) + 4096
_SNAPSHOT_PATH = Path("data/experiments/studio-playtest/latest.json")
_BASE_FIELDS = {"schema", "org_id", "revision", "status"}
_PROOF_FIELDS = {"run_id", "editor_version", "platform", "build_sha256", "report_sha256"}
_RUNNER_FIELDS = _PROOF_FIELDS | {"schema", "revision", "report"}
_JSON_STRING_BODY = r'(?:[^"\\]|\\[\s\S])*+'
_JSON_STRING_OR_KEY = re.compile(rf'(?P<string>"{_JSON_STRING_BODY}"?)(?P<colon>[ \t\r\n]*:)?')
_JSON_STRING_VALUE = re.compile(rf'[ \t\r\n]*(?P<string>"{_JSON_STRING_BODY}")')
_FAULTS = {
    "active": ["Playtest attempt has no final result"],
    "failed": ["Supervised playtest failed"],
    "unverified": ["Replay evidence is unavailable, stale, or invalid"],
    "verified": [],
}


def _hex_id(value: object, width: int) -> bool:
    return type(value) is str and len(value) == width and re.fullmatch(r"[0-9a-f]+", value) is not None


def _plain_entry(path: Path, *, directory: bool) -> os.stat_result:
    info = path.lstat()
    attributes = getattr(info, "st_file_attributes", 0)
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected_type(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("Unsafe playtest filesystem entry")
    return info


def _plain_directory(path: Path, *, create: bool = False) -> None:
    for entry in (*reversed(path.parents), path):
        try:
            _plain_entry(entry, directory=True)
        except FileNotFoundError:
            if not create:
                raise
            try:
                entry.mkdir(mode=0o700)
            except FileExistsError:
                pass
            _plain_entry(entry, directory=True)


def _snapshot_path(code_root: Path, org: OrgPaths | None) -> Path:
    org_id = validate_slug(org.org_id) if org is not None else "default"
    root = code_root if org_id == "default" else orgs_root(code_root) / org_id
    if org is not None and (org.org_root != root or org.data_dir != record_root(root) / "data"):
        raise ValueError("Playtest evidence must stay within the selected organization's data directory")
    return record_root(root) / _SNAPSHOT_PATH


def _read_bytes(path: Path, limit: int) -> bytes:
    info = _plain_entry(path, directory=False)
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(opened, info) or opened.st_nlink != 1:
            raise ValueError("Playtest evidence changed while opening")
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Playtest evidence exceeds the size limit")
    return content


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate playtest evidence field")
    return obj


def _json(content: bytes) -> object:
    return json.loads(content.decode("utf-8"), object_pairs_hook=_unique_object)


def _snapshot_bytes(path: Path) -> bytes | None:
    try:
        _plain_directory(path.parent)
        return _read_bytes(path, _SNAPSHOT_LIMIT)
    except FileNotFoundError:
        return None


def _load_snapshot(path: Path, org_id: str) -> dict | None:
    content = _snapshot_bytes(path)
    if content is None:
        return None
    snapshot = _json(content)
    if (
        type(snapshot) is not dict or type(snapshot.get("schema")) is not int or snapshot["schema"] != 1
        or snapshot.get("org_id") != org_id or not _hex_id(snapshot.get("revision"), 40)
    ):
        raise ValueError("Invalid playtest organization or revision binding")
    status = snapshot.get("status")
    expected = _BASE_FIELDS | _PROOF_FIELDS | {"replay_b64"} if status == "completed" else _BASE_FIELDS
    if status not in ("active", "failed", "completed") or snapshot.keys() != expected:
        raise ValueError("Invalid playtest snapshot fields")
    return snapshot


def _verify(raw: bytes, proof: dict) -> object:
    from realityrode_runtime.studio_playtest import EDITOR_VERSION, verify_replay

    if (
        len(raw) > _REPLAY_LIMIT or not _hex_id(proof["run_id"], 32)
        or not _hex_id(proof["build_sha256"], 64) or not _hex_id(proof["report_sha256"], 64)
        or proof["editor_version"] != EDITOR_VERSION or proof["platform"] != "Win64"
        or hashlib.sha256(raw).hexdigest() != proof["report_sha256"]
    ):
        raise ValueError("Invalid Studio Dash replay metadata or digest")
    report = _json(raw)
    verify_replay(report, proof["run_id"], proof["revision"])
    return report


def _runner_proof(output: Path, revision: str, result: object) -> dict:
    from realityrode_runtime.studio_playtest import verify_replay

    if (
        type(result) is not dict or result.keys() != _RUNNER_FIELDS
        or type(result["schema"]) is not int or result["schema"] != 1 or result["revision"] != revision
    ):
        raise ValueError("Unexpected playtest runner return")
    _plain_directory(output)
    raw = _read_bytes(output / "replay.json", _REPLAY_LIMIT)
    report = _verify(raw, result)
    verify_replay(result["report"], result["run_id"], revision)
    if report != result["report"]:
        raise ValueError("Recorded replay does not match the runner's result")
    return {**{key: result[key] for key in _PROOF_FIELDS}, "replay_b64": base64.b64encode(raw).decode("ascii")}


@contextmanager
def _operator_lock(path: Path):
    # An OS lock is released if an operator's process exits with an active snapshot.
    if os.path.lexists(path):
        _plain_entry(path, directory=False)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "r+b") as stream:
        _plain_entry(path, directory=False)
        if not os.path.samestat(os.fstat(stream.fileno()), path.stat()):
            raise ValueError("Playtest lock changed while opening")
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another playtest attempt is active for this organization") from exc
        yield


def _check_snapshot_owner(content: bytes, org_id: str) -> None:
    text = content.decode("utf-8", errors="surrogateescape")
    try:
        # Retain every top-level claim, and avoid converting unrelated numbers.
        previous = json.loads(text, object_pairs_hook=tuple, parse_int=lambda _: None)
    except (json.JSONDecodeError, RecursionError):
        # A corrupt document may still contain a readable ownership claim. Its
        # nesting can be ambiguous, so check any recognizable ownership key.
        for token in _JSON_STRING_OR_KEY.finditer(text):
            if not token["colon"]:
                continue
            try:
                key = json.loads(token["string"])
            except json.JSONDecodeError:
                continue
            if key != "org_id":
                continue
            value = _JSON_STRING_VALUE.match(text, token.end())
            try:
                owner = json.loads(value["string"]) if value is not None else None
            except json.JSONDecodeError:
                owner = None
            if owner != org_id:
                raise ValueError("Playtest evidence has a different or unreadable organization binding")
    else:
        if type(previous) is tuple and any(key == "org_id" and owner != org_id for key, owner in previous):
            raise ValueError("Playtest evidence has a different or unreadable organization binding")


def _publish(path: Path, snapshot: dict) -> None:
    _plain_directory(path.parent)
    content = _snapshot_bytes(path)
    if content is not None:
        _check_snapshot_owner(content, snapshot["org_id"])
    temp = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    temp_path = Path(temp.name)
    try:
        with temp:
            json.dump(snapshot, temp, sort_keys=True, allow_nan=False)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def eval_rows(code_root: Path, *, org: OrgPaths | None = None) -> list[dict]:
    """Verify only the selected organization's latest local replay, without launching a process."""
    try:
        snapshot = _load_snapshot(_snapshot_path(code_root, org), org.org_id if org else "default")
        if snapshot is None:
            return []
        status = snapshot["status"]
        if status == "completed":
            replay = snapshot["replay_b64"]
            if type(replay) is not str:
                raise ValueError("Invalid replay encoding")
            _verify(base64.b64decode(replay, validate=True), snapshot)
            status = "verified"
    except (ImportError, OSError, RecursionError, ValueError):
        status = "unverified"
    passed = status == "verified"
    return [{
        "task_id": "Studio Dash supervised replay",
        "agent_id": "studio-playtest",
        "passed": passed,
        "score": float(passed),
        "faults": list(_FAULTS[status]),
        "timestamp": None,
    }]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True, help="Select default or a named organization")
    parser.add_argument("--editor", required=True, type=Path, help="Pinned Unity.exe editor")
    parser.add_argument("--revision", required=True, help="Full lowercase Git HEAD commit SHA")
    parser.add_argument("--output", required=True, type=Path, help="New private directory outside the checkout")
    parser.add_argument("--timeout", required=True, type=float, help="Overall time limit in seconds")
    parser.add_argument("--trust-project", required=True, action="store_true",
                        help="Authorize the editor to execute code from the selected committed project")
    args = parser.parse_args(argv)
    try:
        from realityrode_runtime.studio_playtest import run_unity

        if not _hex_id(args.revision, 40) or not 0 < args.timeout <= 24 * 60 * 60:
            raise ValueError("Supply a full lowercase revision and a positive timeout of at most 24 hours")
        org = resolve_org(find_code_root(), args.org)
        if org.org_id != "default" and (org.manifest is None or org.manifest.target_repo is None):
            raise ValueError("A named organization must declare a target repository")
        output = Path(os.path.abspath(args.output))
        if overlaps_engine(org.code_root, output) or output.is_relative_to(org.target_repo_root):
            raise ValueError("Output must be outside the engine and target checkouts")
        _plain_directory(output.parent)
        if os.path.lexists(output):
            raise ValueError("Output must be a new directory")

        path = _snapshot_path(org.code_root, org)
        _plain_directory(path.parent, create=True)
        with _operator_lock(path.with_suffix(".lock")):
            active = {"schema": 1, "org_id": org.org_id, "revision": args.revision, "status": "active"}
            _publish(path, active)
            try:
                result = run_unity(org.target_repo_root, args.revision, args.editor, output, timeout=args.timeout)
                proof = _runner_proof(output, args.revision, result)
            except (OSError, RecursionError, RuntimeError, ValueError):
                _publish(path, {**active, "status": "failed"})
                raise
            _publish(path, {**active, **proof, "status": "completed"})
    except (ImportError, OSError, RecursionError, RuntimeError, ValueError) as exc:
        print(f"Studio Dash playtest failed: {exc}", file=sys.stderr)
        return 1
    print("Studio Dash supervised replay verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
