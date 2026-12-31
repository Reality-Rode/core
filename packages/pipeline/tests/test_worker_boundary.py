"""Synthetic permission matrix for the worker boundary.

The container tests need Docker and the pinned image. They skip without it, unless RR_REQUIRE_WORKER_BOUNDARY is set.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

from pipeline import worker_boundary
from pipeline.worker_boundary import CONTROLS, IMAGE, OPERATIONS, Broker, Service, run_isolated
from pipeline.workflow_spec import WorkflowContractError

CREDENTIAL = 'synthetic "quoted"\nupstream credential'
REQUESTS = {
    "read_input": {"name": "brief"}, "use_service": {"request": "ping"}, "submit_result": {"content": "Crate"},
    "read_result": {}, "record_evidence": {"digest": "sha256:" + "0" * 64, "passed": True},
    "grant": {"identity": "worker"}, "revoke": {"grant_id": "x"},
}
# Send each request, read each reply, then stop.
CLIENT = "import sys\nfor line in {lines!r}:\n    print(line, flush=True)\n    sys.stdin.readline()\n"


def _available():
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


needs_container = pytest.mark.skipif(
    not os.environ.get("RR_REQUIRE_WORKER_BOUNDARY") and not _available(), reason="Docker or the pinned image is missing")


def program(*requests):
    return CLIENT.format(lines=[json.dumps(request) for request in requests])


def matrix(broker, grant, run):
    """Every operation as this identity. True means the broker allowed it."""
    replies = run(broker, grant, [{"op": op, **fields} for op, fields in REQUESTS.items()])
    return {op: reply["ok"] for op, reply in zip(REQUESTS, replies, strict=True)}


def direct(broker, grant, requests):
    return [broker.handle(grant, json.dumps(request).encode()) for request in requests]


def isolated(broker, grant, requests):
    return run_isolated(broker, grant, program(*requests))


@pytest.fixture
def studio(tmp_path):
    calls = []

    def call(credential, request):
        assert credential == CREDENTIAL
        calls.append(request)
        return credential if request == "leak" else "pong"

    path = tmp_path / "broker.db"
    broker = Broker(path, Service(call, CREDENTIAL))
    broker.calls, broker.path = calls, path
    return broker


@pytest.mark.parametrize("run", [direct, pytest.param(isolated, marks=needs_container)], ids=["broker", "container"])
def test_permission_matrix_before_and_after_revocation_and_restart(studio, run):
    ours = studio.assign("north", "crate", {"brief": "NORTH-BRIEF"})
    theirs = studio.assign("south", "crate", {"brief": "SOUTH-BRIEF", "budget": "SOUTH-BUDGET"})
    worker, writer = studio.grant(ours, "worker"), studio.grant(ours, "evidence-writer")
    neighbor = studio.grant(theirs, "worker")

    allowed = matrix(studio, worker, run)
    assert {op for op, ok in allowed.items() if ok} == set(OPERATIONS["worker"])
    assert studio.calls == ["ping"]
    # The writer sees the result but cannot certify another digest.
    assert {op for op, ok in matrix(studio, writer, run).items() if ok} == {"read_result"}
    result, = run(studio, writer, [{"op": "read_result"}])
    reads = run(studio, worker, [{"op": "read_input", "name": name} for name in ("brief", "budget", "../south/crate/brief")])
    assert [reply.get("content") for reply in reads] == ["NORTH-BRIEF", None, None]

    studio.revoke(worker)
    denied = dict.fromkeys(REQUESTS, False)
    assert matrix(studio, worker, direct) == denied
    restarted = Broker(studio.path, studio._service)
    assert matrix(restarted, worker, direct) == denied
    if run is isolated:
        with pytest.raises(WorkflowContractError, match="REFUSE_GRANT"):
            isolated(restarted, worker, [{"op": "read_input", "name": "brief"}])
    assert studio.calls == ["ping"]
    # Other grants keep working after the restart.
    reply, = run(restarted, neighbor, [{"op": "read_input", "name": "brief"}])
    assert reply["content"] == "SOUTH-BRIEF"
    evidence = {"op": "record_evidence", "digest": result["digest"], "passed": False}
    assert [reply["ok"] for reply in run(restarted, writer, [evidence, evidence])] == [True, False]
    assert restarted.evidence(ours) == {"digest": result["digest"], "passed": False}


def test_a_worker_cannot_choose_its_identity_or_see_the_credential(studio):
    grant = studio.grant(studio.assign("north", "crate", {"brief": "x"}), "worker")
    for extra in ({"identity": "evidence-writer"}, {"assignment": "other"}, {"grant_id": "other"}):
        assert direct(studio, grant, [{"op": "read_input", "name": "brief", **extra}]) == [
            {"ok": False, "error": "REFUSE_REQUEST"}]
    for line in (b"", b"[]", b"{", b'{"op":[]}', b"[" * 60_000, b"\xff\n", b'{"op":"submit_result","content":true}'):
        assert studio.handle(grant, line) == {"ok": False, "error": "REFUSE_REQUEST"}
    assert direct(studio, grant, [{"op": "use_service", "request": "leak"}]) == [{"ok": False, "error": "REFUSE_SERVICE"}]
    assert CREDENTIAL not in repr(studio._service)

    def fail(credential, request):
        raise RuntimeError(credential)

    with closing(sqlite3.connect(studio.path)) as db:
        db.execute("ALTER TABLE grants RENAME TO missing")
        assert direct(studio, grant, [{"op": "read_input", "name": "brief"}]) == [{"ok": False, "error": "REFUSE_STORE"}]
        db.execute("ALTER TABLE missing RENAME TO grants")

    broken = Broker(studio.path, Service(fail, CREDENTIAL))
    assert direct(broken, grant, [{"op": "use_service", "request": "x"}]) == [{"ok": False, "error": "REFUSE_SERVICE"}]


@pytest.mark.skipif(os.name == "nt", reason="Windows folders carry the access rules")
def test_a_store_other_users_can_read_is_refused(studio):
    assert studio.path.stat().st_mode & 0o777 == 0o600
    studio.path.chmod(0o644)
    with pytest.raises(WorkflowContractError, match="REFUSE_STORE"):
        Broker(studio.path)


def test_revocation_during_a_service_call_withholds_the_reply(studio):
    grant = studio.grant(studio.assign("north", "crate", {}), "worker")
    broker = Broker(studio.path, Service(lambda *_: broker.revoke(grant) or "pong", CREDENTIAL))
    assert direct(broker, grant, [{"op": "use_service", "request": "x"}]) == [{"ok": False, "error": "REFUSE_GRANT"}]


def test_grants_expire_and_have_a_limit(studio):
    assignment = studio.assign("north", "crate", {"brief": "x"})
    for identity, lifetime in (("operator", timedelta(hours=1)), ("worker", timedelta(hours=25)), ("worker", timedelta(0))):
        with pytest.raises(WorkflowContractError, match="REFUSE_GRANT"):
            studio.grant(assignment, identity, lifetime)
    grant = studio.grant(assignment, "worker", timedelta(milliseconds=1))
    time.sleep(0.01)
    assert direct(studio, grant, [{"op": "read_input", "name": "brief"}]) == [{"ok": False, "error": "REFUSE_GRANT"}]


@pytest.mark.parametrize("missing", CONTROLS)
def test_a_missing_control_starts_nothing(studio, monkeypatch, capsys, missing):
    grant = studio.grant(studio.assign("north", "crate", {}), "worker")
    monkeypatch.setattr(worker_boundary, "check_boundary", lambda: {control: control != missing for control in CONTROLS})
    monkeypatch.setattr(subprocess, "Popen", lambda *_, **__: pytest.fail("Work started without a required control"))
    with pytest.raises(WorkflowContractError, match=f"REFUSE_BOUNDARY: keep a supervising operator.*{missing}"):
        run_isolated(studio, grant, "")
    assert worker_boundary.main([]) == 1
    assert json.loads(capsys.readouterr().out)["mode"] == "supervised"


def test_a_computer_without_docker_stays_supervised(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert worker_boundary.check_boundary() == dict.fromkeys(CONTROLS, False)


@needs_container
def test_every_control_is_measured_from_inside(monkeypatch, capsys):
    assert worker_boundary.main([]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "isolated-synthetic"
    command = worker_boundary._command
    # Remove one protection at a time. The check must notice.
    for old, new, control in (
        (["--network", "none"], [], "no_network"),
        (["--cap-drop", "ALL"], ["--cap-add", "NET_ADMIN"], "no_privileges"),
        (["--read-only"], [], "no_host_files"),
        (["--read-only"], ["--read-only", "-v", "/usr:/shared:ro"], "no_host_files"),
        (["--read-only"], ["--read-only", "-v", "/usr:/dev/shared:ro"], "no_host_files"),
        (["--read-only"], ["--read-only", "--security-opt", "seccomp=unconfined"], "no_privileges"),
        (["--read-only"], ["--read-only", "--pid", "host"], "no_privileges"),
        (["--workdir", "/tmp"], ["-e", "RR_BOUNDARY_MARKER"], "clean_environment"),
        (["--user", "65531:65531"], ["--user", "0:0"], "separate_identity"),
    ):
        def weakened(*args, old=old, new=new):
            words = command(*args)
            at = next((i for i in range(len(words)) if words[i:i + len(old)] == old), None)
            return words if at is None else words[:at] + new + words[at + len(old):]

        monkeypatch.setattr(worker_boundary, "_command", weakened)
        assert worker_boundary.check_boundary()[control] is False, control


class _Server(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.hits.append(self.path)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_):
        pass


@needs_container
@pytest.mark.skipif(sys.platform != "linux", reason="Docker Desktop has no route from its bridge to this server")
def test_only_the_missing_network_keeps_a_worker_from_a_reachable_server(studio):
    """The same request reaches the server when the container has a network."""
    gateway = subprocess.run(["docker", "network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}"],
                             capture_output=True, text=True, check=True).stdout.strip()
    with ThreadingHTTPServer(("0.0.0.0", 0), _Server) as server:
        server.hits = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        fetch = ("import urllib.request\ntry:\n    urllib.request.urlopen('http://%s:%d/PATH', timeout=3)\n"
                 "except OSError:\n    pass\n" % (gateway, server.server_port))
        try:
            command = worker_boundary._command("rr-open", 65531, fetch.replace("PATH", "open"))
            command[command.index("none")] = "bridge"
            subprocess.run(command, stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=60)
            grant = studio.grant(studio.assign("north", "crate", {"brief": "x"}), "worker")
            ask = program({"op": "read_input", "name": "brief"})
            assert run_isolated(studio, grant, fetch.replace("PATH", "closed") + ask) == [{"ok": True, "content": "x"}]
        finally:
            server.shutdown()
    assert server.hits == ["/open"]


@needs_container
def test_a_running_worker_loses_access_and_a_stuck_one_is_removed(studio, monkeypatch):
    grant = studio.grant(studio.assign("north", "crate", {"brief": "x"}), "worker")
    handle = studio.handle

    def revoke_after_first(grant_id, line):
        reply = handle(grant_id, line)
        studio.revoke(grant_id)
        return reply

    studio.handle = revoke_after_first
    read = {"op": "read_input", "name": "brief"}
    assert [reply["ok"] for reply in isolated(studio, grant, [read, read])] == [True, False]
    studio.handle = handle
    fresh = studio.grant(json.dumps(["north", "crate"]), "worker")
    with pytest.raises(WorkflowContractError, match="REFUSE_TIMEOUT"):
        run_isolated(studio, fresh, "import time; time.sleep(60)", seconds=2)
    with pytest.raises(WorkflowContractError, match="REFUSE_REQUEST"):
        run_isolated(studio, fresh, "print('x' * 100_000, flush=True)")
    with pytest.raises(WorkflowContractError, match="REFUSE_WORKER"):
        run_isolated(studio, fresh, "raise SystemExit(3)")
    with monkeypatch.context() as limited:
        limited.setattr(worker_boundary, "_MAX_REQUESTS", 2)
        assert len(isolated(studio, fresh, [read] * 2)) == 2
        with pytest.raises(WorkflowContractError, match="REFUSE_REQUEST"):
            isolated(studio, fresh, [read] * 3)
    left = subprocess.run(["docker", "ps", "-aq", "--filter", "name=rr-worker-"], capture_output=True, text=True, check=True)
    assert left.stdout == ""


@needs_container
def test_overlapping_cleanups_both_wait_until_the_container_is_gone():
    """The time limit and the end of a run can remove the same container at once."""
    for attempt in range(3):
        name = f"rr-worker-cleanup-{attempt}"
        command = worker_boundary._command(name, 65531, "import time; time.sleep(60)")
        command.insert(command.index("--rm"), "-d")
        subprocess.run(command, check=True, capture_output=True, timeout=60)
        with ThreadPoolExecutor(4) as pool:
            assert list(pool.map(worker_boundary._remove, [name] * 4)) == [True] * 4
