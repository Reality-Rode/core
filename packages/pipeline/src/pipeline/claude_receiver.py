"""Receive Claude Code's telemetry on this computer. Kept apart so that the hooks do not load a web server."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from typing import Any, Callable

import yaml

from .claude_usage import PORT, save_events
from .records_location import RecordsLocationError, refuse_superseded

_MAX_BODY = 8 * 1024 * 1024


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    server: "Receiver"

    def log_message(self, *args: Any) -> None:
        pass

    def _reply(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        if status != 200:
            self.close_connection = True
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or int(length) > _MAX_BODY:
            return self._reply(413)
        content = self.rfile.read(int(length))  # Closing with unread data would reset the connection.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        # A web page can reach this port. It cannot leave out Origin or fake Host.
        if self.headers.get("Origin") or host not in ("127.0.0.1", "localhost"):
            return self._reply(403)
        if self.path != "/v1/logs":
            return self._reply(404)
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json" or self.headers.get("Content-Encoding"):
            return self._reply(415)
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
    allow_reuse_address = False  # On Windows a second receiver would silently share the port.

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
