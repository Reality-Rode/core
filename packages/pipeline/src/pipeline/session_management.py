"""Local Studio controls for legacy role sessions."""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from threading import local

from .org_resolver import OrgPaths, validate_slug
from .records_location import record_root
from .redaction import redact_obj, redact_text


_REFERENCE = re.compile(r"rrsession-[0-9a-f]{32}")
_REVISION = re.compile(r"[0-9a-f]{64}")
_READ_ATTEMPTS = 3
_LOCKS = local()


@contextmanager
def direct_session_lock(data: Path):
    """Serialize direct session mutations and team moves before taking authoring locks."""
    with _session_lock(Path(data).absolute() / ".direct-sessions.lock"):
        yield


@contextmanager
def session_file_lock(data: Path, session_name: str):
    """Keep a single session stable through its turn and external side effects."""
    key = hashlib.sha256(session_name.casefold().encode()).hexdigest()
    with _session_lock(Path(data).absolute() / "role-session-locks" / (key + ".lock")):
        yield


@contextmanager
def _session_lock(path: Path):
    from .operator_store import _stat
    from .orgs import _CreationLock

    held = getattr(_LOCKS, "held", ())
    if path in held:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    _stat(path.parent, directory=True)
    with _CreationLock(path):
        _LOCKS.held = (*held, path)
        try:
            yield
        finally:
            _LOCKS.held = held


def session_reference(org: OrgPaths, session_id: str, team_id: str | None) -> str:
    scope = [org.org_id, str(org.data_dir), str(org.target_repo_root), team_id, session_id]
    return "rrsession-" + hashlib.sha256(json.dumps(scope).encode()).hexdigest()[:32]


def _valid_team(team_id) -> bool:
    try:
        return team_id is None or len(validate_slug(team_id)) <= 128
    except ValueError:
        return False


def _session_directory(org: OrgPaths) -> Path:
    from .operator_store import _plain_directory

    directory = record_root(org.org_root) / "data" / "role-sessions"
    if org.data_dir != directory.parent:
        raise ValueError("Unexpected session directory")
    for entry in (org.org_root, org.data_dir, directory):
        try:
            _plain_directory(entry)
        except FileNotFoundError:
            break
    return directory


def _same_file(current: os.stat_result, previous: os.stat_result) -> bool:
    return os.path.samestat(current, previous) and (
        current.st_mtime_ns, current.st_size
    ) == (previous.st_mtime_ns, previous.st_size)


@dataclass(frozen=True)
class _Session:
    path: Path
    entry: os.stat_result
    payload: bytes
    state: dict
    reference: str

    @property
    def revision(self) -> str:
        identity = [self.reference, self.entry.st_ino, self.entry.st_mtime_ns, self.entry.st_size]
        return hashlib.sha256(json.dumps(identity).encode() + self.payload).hexdigest()

    def summary(self) -> dict:
        def display(value) -> str | None:
            return redact_text(value)[:160] if isinstance(value, str) else None

        return {
            "session_id": display(self.state["session_id"]),
            "reference": self.reference,
            "revision": self.revision,
            "workflow_id": display(self.state.get("workflow_id")),
            "role_id": display(self.state.get("role_id")),
            "team_id": self.state.get("team_id"),
            "updated_at": display(self.state.get("updated_at")),
            "can_cancel": True,
        }


def _read_snapshot(path: Path) -> tuple[os.stat_result, bytes] | None:
    from .operator_store import _stat

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    # Record and Watchdog can replace the file while publication holds authoring.
    # Retry without taking the per-session lock, which can be held by another writer.
    for _ in range(_READ_ATTEMPTS):
        try:
            try:
                entry = _stat(path)
            except ValueError:
                return None  # A link, reparse point or non-regular entry is outside this store.
            with os.fdopen(os.open(path, flags), "rb") as source:
                if not _same_file(os.fstat(source.fileno()), entry):
                    continue
                payload = source.read()
            if _same_file(_stat(path), entry):
                return entry, payload
        except (OSError, ValueError):
            continue
    raise ValueError("Could not read a stable direct session record")


def _read_session(org: OrgPaths, path: Path) -> _Session | None:
    from .session_hook import _safe_session_filename

    snapshot = _read_snapshot(path)
    if snapshot is None:
        return None
    entry, payload = snapshot
    state = json.loads(payload)
    if not isinstance(state, dict):
        raise ValueError("Invalid direct session record")
    if state.get("org_id", "default") != org.org_id:
        return None
    session_id, team_id = state.get("session_id"), state.get("team_id")
    if (not isinstance(session_id, str) or not session_id or path.name != f"{_safe_session_filename(session_id)}.json"
            or not _valid_team(team_id)):
        raise ValueError("Invalid direct session scope")
    for key in ("repository_id", "studio_project", "manager_project"):
        if key in state and state[key] != str(org.target_repo_root):
            return None
    return _Session(path, entry, payload, state, session_reference(org, session_id, team_id))


def _sessions(org: OrgPaths, *, require_verified: bool = False):
    from .run_management import RunRequestError

    directory = _session_directory(org)
    try:
        paths = list(directory.iterdir())
    except FileNotFoundError:
        return
    except OSError:
        raise RunRequestError("Could not verify direct session storage. Refresh and check the organization setup.") from None
    for path in paths:
        if path.suffix.casefold() != ".json":
            continue
        try:
            session = _read_session(org, path)
        except (OSError, ValueError, RecursionError):
            if require_verified:
                raise RunRequestError("Could not verify a direct session. Refresh and check the organization setup.") from None
            # Recovery must still be available for other well-formed sessions.
            continue
        if session is not None:
            yield session


def _managed_ids(org: OrgPaths) -> set[str]:
    from .run_management import _store_path

    path = _store_path(org)
    if not path.exists():
        return set()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return {key for key, in db.execute(
            "SELECT run_id FROM runs UNION SELECT json_extract(snapshot, '$.session_id') FROM assignments"
        ) if isinstance(key, str)}


def _is_managed(state: dict, managed_ids: set[str]) -> bool:
    return any(isinstance(key, str) and key in managed_ids for key in (
        state["session_id"], state.get("workflow_run_id"),
    ))


def _is_ended(state: dict) -> bool:
    return bool(state.get("cancelled") or state.get("completed"))


def iter_direct_sessions(org: OrgPaths, *, require_verified: bool = True):
    """Yield a safe summary and private state for live direct-session dependency checks."""
    managed_ids = _managed_ids(org)
    for session in _sessions(org, require_verified=require_verified):
        if not _is_ended(session.state) and not _is_managed(session.state, managed_ids):
            yield session.summary(), session.state


def _list(org: OrgPaths, payload: dict) -> list[dict]:
    rows = [
        row for row, _ in iter_direct_sessions(org, require_verified=False)
        if "team_id" not in payload or row["team_id"] == payload["team_id"]
    ]
    return sorted(rows, key=lambda row: (row["updated_at"] or "", row["reference"]), reverse=True)


def _cancel(org: OrgPaths, request: dict) -> None:
    from .authoring import _atomic_write_text, _authoring_data_lock
    from .operator_store import _stat
    from .run_management import RunRequestError
    from .workflow_access import WorkflowAccess

    _session_directory(org)
    with direct_session_lock(org.data_dir):
        matches = [session for session in _sessions(org) if session.reference == request["reference"]
                   and session.state.get("team_id") == request["team_id"]]
        if len(matches) != 1:
            raise RunRequestError("The session is unavailable. Refresh the list.")
        path = matches[0].path
        with session_file_lock(org.data_dir, path.name), _authoring_data_lock(org.data_dir):
            current = WorkflowAccess(org)._organization()
            _session_directory(current)
            session = _read_session(current, path)
            if session is None or session.reference != request["reference"]:
                raise RunRequestError("The session is unavailable. Refresh the list.")
            if _is_managed(session.state, _managed_ids(current)):
                raise RunRequestError("This session belongs to a managed run. Use managed run cancellation.")
            if _is_ended(session.state):
                raise RunRequestError("This session already ended. Refresh the list.")
            if session.revision != request["expected_revision"] or not _same_file(_stat(path), session.entry):
                raise RunRequestError("The session changed. Refresh and review it before closing.")
            now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            # Some legacy readers use completed as a terminal-state guard.
            state = {**session.state, "completed": True, "cancelled": True, "cancelled_at": now, "updated_at": now}
            _atomic_write_text(path, json.dumps(state, indent=2, sort_keys=True))


def manage_sessions(org: OrgPaths, payload: dict) -> dict:
    from .authoring import _require_host_authoring
    from .run_management import RunRequestError

    _require_host_authoring()
    if org.manifest and org.manifest.status != "active":
        raise RunRequestError("This organization is inactive.")
    if not isinstance(payload, dict) or not _valid_team(payload.get("team_id")):
        raise RunRequestError("Invalid session request.")
    if payload.get("action") == "list_sessions" and payload.keys() in ({"action"}, {"action", "team_id"}):
        return {"ok": True, "sessions": _list(org, payload)}
    if (payload.get("action") == "cancel_session"
            and payload.keys() == {"action", "reference", "team_id", "expected_revision", "confirmed"}
            and payload["confirmed"] is True
            and isinstance(payload["reference"], str) and _REFERENCE.fullmatch(payload["reference"])
            and isinstance(payload["expected_revision"], str) and _REVISION.fullmatch(payload["expected_revision"])):
        _cancel(org, payload)
        return {"ok": True}
    raise RunRequestError("Invalid session request. Select a session and confirm closure.")


def studio_manage_sessions() -> int:
    """Stdio bridge for the authenticated local Studio host."""
    import yaml

    from .authoring import _read_stdin_json
    from .org_context import resolve_org
    from .org_resolver import find_code_root
    from .run_management import RunRequestError

    try:
        root = find_code_root()
        if len(sys.argv) != 2 or Path.cwd().resolve() != root:
            raise RunRequestError("Session management requires local Studio.")
        result = manage_sessions(resolve_org(root, sys.argv[1]), _read_stdin_json())
    except RunRequestError as exc:
        result = {"ok": False, "error": str(exc)}
    except (OSError, ValueError, RuntimeError, sqlite3.Error, yaml.YAMLError):
        result = {"ok": False, "error": "Could not verify sessions. Refresh and check the organization setup."}
    print(json.dumps(redact_obj(result)))
    return 0 if result["ok"] else 1
