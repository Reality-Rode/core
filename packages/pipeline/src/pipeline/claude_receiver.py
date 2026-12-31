"""Receive Claude Code's telemetry on this computer. Kept apart so that the hooks do not load a web server."""
from __future__ import annotations

import hashlib
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Callable

import yaml

from . import claude_usage
from .claude_usage import PORT, save_events
from .records_location import RecordsLocationError, refuse_superseded

_MAX_BODY = 8 * 1024 * 1024
_STATUS = "/v1/realityrode"
_STOP = _STATUS + "/stop"


def folder_id(data: Path) -> str:
    """Identify a data folder without telling its path to other programs."""
    return hashlib.sha256(os.path.normcase(os.path.realpath(data)).encode("utf-8", "surrogatepass")).hexdigest()


def serving(port: int) -> str | None:
    """Return the ID of the folder that the receiver on this port saves to.

    Return "" if something answers but does not say so. Return None if nothing listens.
    """
    connection = HTTPConnection("127.0.0.1", port, timeout=3)  # Never goes through a proxy.
    try:
        connection.connect()
    except OSError:
        connection.close()
        return None
    try:
        connection.request("GET", _STATUS)
        reply = json.loads(connection.getresponse().read(4096))
        return str(reply.get("folder") or "") if reply.get("app") == "realityrode-claude-usage" else ""
    except (OSError, HTTPException, ValueError, AttributeError):
        return ""
    finally:
        connection.close()


# Run in the background

def _approval(data: Path) -> Path:
    return claude_usage.folder(data) / "autostart.json"


def approved_port(data: Path) -> int | None:
    """Return the port if the owner agreed that the receiver may start by itself."""
    try:
        port = json.loads(_approval(data).read_text(encoding="utf-8"))["port"]
        return port if type(port) is int and 0 < port < 65536 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def approve(data: Path, port: int) -> None:
    from .usage import atomic

    atomic(_approval(data), {"port": port})  # Only the port, so that this file cannot name a program to run.


def withdraw(data: Path) -> None:
    _approval(data).unlink(missing_ok=True)


def start(org: str, port: int, data_dir: Path | None = None) -> None:
    """Start the receiver for one organization. It keeps running after this program ends."""
    from .org_resolver import find_code_root

    root = find_code_root()
    command = [sys.executable, "-B", "-m", "pipeline.claude_usage", f"--org={org}",
               *([f"--data-dir={Path(data_dir).absolute()}"] if data_dir else []), "receive", f"--port={port}"]
    options: dict[str, Any] = {
        "cwd": root, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
        # The packages may be in the checkout only, without being installed.
        "env": {**os.environ, "PYTHONPATH": os.pathsep.join(str(path) for path in sorted(root.glob("packages/*/src")))},
    }
    if os.name != "nt":
        subprocess.Popen(command, start_new_session=True, **options)
        return
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
    except OSError:  # The program that runs this does not let it leave its group.
        subprocess.Popen(command, creationflags=flags, **options)


def wait_until(port: int, wanted: str | None, seconds: float = 15) -> bool:
    """Wait until the receiver saves to the wanted folder, or until it has stopped."""
    end = time.monotonic() + seconds
    while (found := serving(port)) != wanted:
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


def start_if_approved(org: str, data: Path, data_dir: Path | None = None) -> None:
    """Start a stopped receiver if the owner agreed to that. It never waits and never fails the caller."""
    try:
        port = approved_port(data)
        if port is not None and serving(port) is None:
            start(org, port, data_dir)
    except (OSError, ValueError):
        pass


def stop(port: int) -> None:
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("POST", _STOP, b"{}", {"Content-Type": "application/json"})
        connection.getresponse().read()
    finally:
        connection.close()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    server: "Receiver"

    def log_message(self, *args: Any) -> None:
        pass

    def _reply(self, status: int, content: bytes = b"{}") -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        if status != 200:
            self.close_connection = True
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(content)

    def _from_a_web_page(self) -> bool:
        # A web page can reach this port. It cannot leave out Origin when it posts, or fake Host.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return bool(self.headers.get("Origin")) or host not in ("127.0.0.1", "localhost")

    def do_GET(self) -> None:
        """Say which folder this receiver saves to, so that the setup check can compare it."""
        if self._from_a_web_page():
            return self._reply(403)
        if self.path != _STATUS:
            return self._reply(404)
        try:
            found = folder_id(self.server.folder())
        except RecordsLocationError:
            return self._reply(503)
        self._reply(200, json.dumps({"app": "realityrode-claude-usage", "folder": found}).encode())

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or int(length) > _MAX_BODY:
            return self._reply(413)
        content = self.rfile.read(int(length))  # Closing with unread data would reset the connection.
        if self._from_a_web_page():
            return self._reply(403)
        if self.path not in ("/v1/logs", _STOP):
            return self._reply(404)
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json" or self.headers.get("Content-Encoding"):
            return self._reply(415)
        if self.path == _STOP:
            self._reply(200)
            threading.Thread(target=self.server.shutdown).start()  # It waits for the server loop to end.
            return None
        try:
            body = json.loads(content)
            with self.server.saving:
                saved, refused = save_events(self.server.folder(), body)
        except RecordsLocationError as exc:
            print(f"RealityRode: {exc}", file=sys.stderr, flush=True)
            return self._reply(503)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            return self._reply(400)
        except OSError:
            return self._reply(503)  # Claude Code sends it again.
        self.server.report(saved, refused)
        self._reply(200)


class Receiver(ThreadingHTTPServer):
    """Accept telemetry from this computer only."""

    daemon_threads = True
    # On Windows a second receiver would silently share the port. Elsewhere this only allows a quick restart.
    allow_reuse_address = os.name != "nt"

    def __init__(self, data: Path, port: int = PORT, find: Callable[[], Path] | None = None):
        self.data, self.find, self.saving = Path(data), find, threading.Lock()
        super().__init__(("127.0.0.1", port), _Handler)

    def folder(self) -> Path:
        """Return the data folder. The owner can move the records, or go back, while this runs."""
        if self.find is None:
            refuse_superseded(self.data)
            return self.data
        try:
            return self.find()
        except (OSError, ValueError, yaml.YAMLError) as exc:
            raise RecordsLocationError(str(exc)) from exc

    def handle_error(self, *args: Any) -> None:
        if not isinstance(sys.exc_info()[1], ConnectionError):  # Claude Code closes idle connections when it exits.
            super().handle_error(*args)

    def report(self, saved: int, refused: int) -> None:
        if refused:
            print(f"{refused} request(s) had no usable token counts and were not saved.", file=sys.stderr, flush=True)
