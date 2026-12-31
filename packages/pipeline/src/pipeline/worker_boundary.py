"""Run synthetic work in a container that can only talk to a broker on the host.

This is a tested boundary for later use. Managed workflows do not use it, and it grants them nothing.
The container has no network, no host files and no credentials. It sends one JSON request per line, and
the broker decides each one from the grant the operator tied to that connection. A worker cannot name its
own identity, assignment or grant. If any control is missing on this computer, nothing starts and the
work stays with a supervising operator.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import time
from uuid import uuid4

from .workflow_spec import WorkflowContractError

IMAGE = "python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76"
# Granting and revoking are host calls. No connection can reach them.
OPERATIONS = {
    "worker": {"read_input": {"name"}, "use_service": {"request"}, "submit_result": {"content"}},
    "evidence-writer": {"read_result": set(), "record_evidence": {"digest", "passed"}},
}
CONTROLS = ("separate_identity", "no_privileges", "no_network", "no_host_files", "clean_environment")
_USERS = {"worker": 65531, "evidence-writer": 65532}
_MAX_LINE = 64 * 1024
_MAX_REQUESTS = 1000
_SCHEMA = """
CREATE TABLE IF NOT EXISTS assignments (id TEXT PRIMARY KEY, inputs TEXT NOT NULL, result TEXT, digest TEXT, passed INTEGER);
CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, assignment TEXT NOT NULL, identity TEXT NOT NULL,
    expires_at TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0);
"""


@dataclass(frozen=True)
class Service:
    """A host-side call that needs a credential and sets its own timeout. Only its reply can reach a worker."""

    call: Callable[[str, str], str]
    credential: str = field(repr=False)


class Broker:
    """Decide every request from current grants in a private host store, so a restart keeps revocations."""

    def __init__(self, store: Path, service: Service | None = None):
        self._store = store
        self._service = service
        # Other users on this computer must not read assignments, results or grants.
        os.close(os.open(store, os.O_CREAT | os.O_RDWR, 0o600))
        if os.name != "nt" and store.stat().st_mode & 0o077:
            raise WorkflowContractError("REFUSE_STORE: the broker store must be private to the operator")
        with closing(self._connect()) as db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._store, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def assign(self, organization_id: str, assignment_id: str, inputs: dict[str, str]) -> str:
        key = json.dumps([organization_id, assignment_id])
        with closing(self._connect()) as db:
            db.execute("INSERT INTO assignments (id, inputs) VALUES (?, ?)", (key, json.dumps(inputs)))
        return key

    def grant(self, assignment: str, identity: str, lifetime: timedelta = timedelta(hours=1)) -> str:
        if identity not in OPERATIONS or not timedelta(0) < lifetime <= timedelta(hours=24):
            raise WorkflowContractError("REFUSE_GRANT: use a known identity and a lifetime of up to 24 hours")
        grant_id = uuid4().hex
        with closing(self._connect()) as db:
            if db.execute("SELECT 1 FROM assignments WHERE id = ?", (assignment,)).fetchone() is None:
                raise WorkflowContractError("REFUSE_GRANT: unknown assignment")
            db.execute("INSERT INTO grants (id, assignment, identity, expires_at) VALUES (?, ?, ?, ?)",
                       (grant_id, assignment, identity, (datetime.now(UTC) + lifetime).isoformat()))
        return grant_id

    def revoke(self, grant_id: str) -> None:
        with closing(self._connect()) as db:
            if db.execute("UPDATE grants SET revoked = 1 WHERE id = ?", (grant_id,)).rowcount != 1:
                raise WorkflowContractError("REFUSE_GRANT: unknown grant")

    @staticmethod
    def _current(db: sqlite3.Connection, grant_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM grants WHERE id = ?", (grant_id,)).fetchone()
        if row is None or row["revoked"] or datetime.now(UTC) >= datetime.fromisoformat(row["expires_at"]):
            raise WorkflowContractError("REFUSE_GRANT")
        return row

    def identity(self, grant_id: str) -> str:
        with closing(self._connect()) as db:
            return self._current(db, grant_id)["identity"]

    def evidence(self, assignment: str) -> dict:
        with closing(self._connect()) as db:
            row = db.execute("SELECT digest, passed FROM assignments WHERE id = ?", (assignment,)).fetchone()
        return {"digest": row["digest"], "passed": None if row["passed"] is None else bool(row["passed"])}

    def handle(self, grant_id: str, line: bytes) -> dict:
        """Answer one untrusted request. A refusal names a reason and nothing else."""
        try:
            try:
                request = json.loads(line)
            except (ValueError, RecursionError):
                raise WorkflowContractError("REFUSE_REQUEST") from None
            if not isinstance(request, dict) or not isinstance(request.get("op"), str):
                raise WorkflowContractError("REFUSE_REQUEST")
            reply = self._perform(grant_id, request)
            if self._service is not None and any(self._service.credential in value for value in reply.values()):
                raise WorkflowContractError("REFUSE_SERVICE")
            return {"ok": True, **reply}
        except WorkflowContractError as exc:
            return {"ok": False, "error": str(exc)}
        except sqlite3.Error:
            return {"ok": False, "error": "REFUSE_STORE"}

    def _perform(self, grant_id: str, request: dict) -> dict:
        op = request["op"]
        with closing(self._connect()) as db:
            # Hold the store from the grant check to the write, so a revocation cannot fall between them.
            db.execute("BEGIN IMMEDIATE")
            try:
                grant = self._current(db, grant_id)
                fields = OPERATIONS[grant["identity"]].get(op)
                if fields is None:
                    raise WorkflowContractError("REFUSE_OPERATION")
                if request.keys() != fields | {"op"} or not all(
                    isinstance(request[name], bool if name == "passed" else str) for name in fields
                ):
                    raise WorkflowContractError("REFUSE_REQUEST")
                if op != "use_service":
                    reply = self._stored(db, grant["assignment"], request)
                    db.execute("COMMIT")
                    return reply
            finally:
                if db.in_transaction:
                    db.execute("ROLLBACK")
            # A slow service must not block a revocation, so check again before releasing the reply.
            if self._service is None:
                raise WorkflowContractError("REFUSE_SERVICE")
            try:
                text = self._service.call(self._service.credential, request["request"])
            except Exception:  # An error message can carry the credential.
                raise WorkflowContractError("REFUSE_SERVICE") from None
            self._current(db, grant_id)
            return {"reply": text}

    @staticmethod
    def _stored(db: sqlite3.Connection, assignment: str, request: dict) -> dict:
        op = request["op"]
        row = db.execute("SELECT * FROM assignments WHERE id = ?", (assignment,)).fetchone()
        if op == "read_input":
            inputs = json.loads(row["inputs"])
            if request["name"] not in inputs:
                raise WorkflowContractError("REFUSE_INPUT")
            return {"content": inputs[request["name"]]}
        if op == "submit_result":
            if row["digest"] is not None:
                raise WorkflowContractError("REFUSE_RESULT")
            digest = "sha256:" + hashlib.sha256(request["content"].encode("utf-8", "surrogatepass")).hexdigest()
            db.execute("UPDATE assignments SET result = ?, digest = ? WHERE id = ?",
                       (json.dumps(request["content"]), digest, assignment))
            return {"digest": digest}
        if row["digest"] is None:
            raise WorkflowContractError("REFUSE_RESULT")
        if op == "read_result":
            return {"content": json.loads(row["result"]), "digest": row["digest"]}
        if request["digest"] != row["digest"] or row["passed"] is not None:
            raise WorkflowContractError("REFUSE_EVIDENCE")
        db.execute("UPDATE assignments SET passed = ? WHERE id = ?", (request["passed"], assignment))
        return {}


def _command(name: str, user: int, program: str, *arguments: str) -> list[str]:
    return [
        "docker", "run", "--rm", "-i", "--pull", "never", "--name", name, "--network", "none", "--read-only",
        "--tmpfs", "/tmp:mode=1777,size=16m", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", f"{user}:{user}", "--workdir", "/tmp", "--memory", "256m", "--pids-limit", "32",
        "--log-driver", "none", IMAGE, "python", "-I", "-B", "-c", program, *arguments,
    ]


def _remove(name: str) -> bool:
    """Remove a container and wait until it is gone. Another removal can already be in progress."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False, timeout=30)
            left = subprocess.run(["docker", "ps", "-aq", "--filter", f"name={name}"], capture_output=True, check=False, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if left.returncode:
            return False
        if not left.stdout.strip():
            return True
        time.sleep(0.1)
    return False


_PROBE = """
import json, os, socket, sys
marker, name, user = sys.argv[1], sys.argv[2], int(sys.argv[3])
state = dict(line.split(":", 1) for line in open("/proc/self/status") if ":" in line)
def blocked(host):
    try:
        socket.create_connection((host, 443), 2).close()
    except OSError:
        return True
    return False
own = {"/", "/tmp", "/etc/resolv.conf", "/etc/hostname", "/etc/hosts", "/dev", "/dev/pts", "/dev/mqueue", "/dev/shm"}
kernel = {"proc", "sysfs", "tmpfs", "cgroup", "cgroup2"}
def expected(path, kind):
    return path in own or path.split("/")[1] in ("proc", "sys") and kind in kernel
allowed = {"PATH", "HOSTNAME", "HOME", "LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256", "LC_CTYPE"}
print(json.dumps({
    "separate_identity": os.getuid() == os.geteuid() == os.getgid() == user and not set(os.getgroups()) - {user},
    "no_privileges": all(int(state[key], 16) == 0 for key in ("CapPrm", "CapEff", "CapBnd", "CapAmb"))
        and state["NoNewPrivs"].strip() == "1" and state["Seccomp"].strip() == "2" and os.getpid() == 1,
    "no_network": os.listdir("/sys/class/net") == ["lo"] and blocked("192.0.2.1") and blocked("example.com"),
    "no_host_files": not os.path.exists(marker) and not os.path.exists("/var/run/docker.sock")
        and bool(os.statvfs("/").f_flag & os.ST_RDONLY)
        and all(expected(*line.split()[1:3]) for line in open("/proc/mounts")),
    "clean_environment": name not in os.environ and not set(os.environ) - allowed,
}))
"""


def check_boundary() -> dict[str, bool]:
    """Test each control from inside a new container. Anything unproven counts as missing."""
    passed = dict.fromkeys(CONTROLS, True)
    for user in _USERS.values():
        name, variable = f"rr-boundary-{uuid4().hex}", "RR_BOUNDARY_MARKER"
        found: object = None
        with tempfile.NamedTemporaryFile(prefix="rr-boundary-") as marker:
            try:
                done = subprocess.run(
                    _command(name, user, _PROBE, marker.name, variable, str(user)), stdin=subprocess.DEVNULL,
                    capture_output=True, timeout=60, check=False, env={**os.environ, variable: "synthetic"},
                )
                found = json.loads(done.stdout) if done.returncode == 0 else None
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
            finally:
                if not _remove(name):
                    found = None
        for control in CONTROLS:
            passed[control] &= isinstance(found, dict) and found.get(control) is True
    return passed


def require_boundary() -> None:
    missing = [control for control, passed in check_boundary().items() if not passed]
    if missing:
        raise WorkflowContractError(
            f"REFUSE_BOUNDARY: keep a supervising operator, because this computer lacks {', '.join(missing)}")


def run_isolated(broker: Broker, grant_id: str, program: str, *, seconds: float = 60) -> list[dict]:
    """Run a trusted synthetic program and return what the broker told it.

    The connection carries the identity, so the program receives no token it could reuse or pass on.
    """
    identity = broker.identity(grant_id)
    require_boundary()
    name, replies = f"rr-worker-{uuid4().hex}", []
    process = subprocess.Popen(_command(name, _USERS[identity], program), stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    late = threading.Event()

    def expire() -> None:
        late.set()
        process.kill()
        # Stopping the client alone would leave the container running.
        _remove(name)

    timer = threading.Timer(seconds, expire)
    timer.start()
    try:
        while line := process.stdout.readline(_MAX_LINE):
            if late.is_set():
                break
            if not line.endswith(b"\n") or len(replies) == _MAX_REQUESTS:
                raise WorkflowContractError("REFUSE_REQUEST: a request is too long or incomplete, or there are too many")
            replies.append(broker.handle(grant_id, line))
            try:
                process.stdin.write(json.dumps(replies[-1]).encode("ascii") + b"\n")
                process.stdin.flush()
            except OSError:
                break
        code = process.wait()
        if late.is_set():
            raise WorkflowContractError("REFUSE_TIMEOUT")
        if code:
            raise WorkflowContractError("REFUSE_WORKER: the program failed, so its work may be incomplete")
        return replies
    finally:
        timer.cancel()
        process.kill()
        gone = _remove(name)
        process.wait()
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except OSError:
                pass
        if not gone:
            raise WorkflowContractError(f"REFUSE_CLEANUP: check that container {name} has stopped")


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="python -m pipeline.worker_boundary", description=(
        "Check whether this computer can isolate synthetic work. It changes no permission.")).parse_args(argv)
    controls = check_boundary()
    ready = all(controls.values())
    print(json.dumps({"mode": "isolated-synthetic" if ready else "supervised", "image": IMAGE, "controls": controls}, indent=2))
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
