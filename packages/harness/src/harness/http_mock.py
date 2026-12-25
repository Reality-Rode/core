"""HTTP mock server for harness tests using stdlib only."""
from __future__ import annotations

import contextlib
import json
import socketserver
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


def fetch(url: str) -> tuple[int, str]:
    """Fetch URL and return (status_code, body_text)."""
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read().decode("utf-8")
            return resp.getcode(), body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8") if e.fp else ""
        return e.code, body
    except Exception as e:
        return 0, str(e)


class _MockHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/ok":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok"}).encode())
        elif self.path == "/limited":
            self.send_response(429)
            self.end_headers()
        elif self.path == "/drift":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"unexpected": "drift"}).encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        pass  # silence logs


@contextlib.contextmanager
def mock_http_server():
    """Context manager starting a local HTTP server on 127.0.0.1:0."""
    with socketserver.TCPServer(("127.0.0.1", 0), _MockHandler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever)
        thread.daemon = True
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            httpd.shutdown()
            thread.join(timeout=1)
