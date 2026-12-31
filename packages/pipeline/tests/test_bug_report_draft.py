from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread

import pytest

from pipeline import bug_report_draft as draft

OBSERVATION = {"task": "run-1", "area": "Dashboard", "impact": "Unsure", "issue": "Refresh does nothing"}


@pytest.fixture
def dashboard(monkeypatch):
    seen, replies = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            status, body, headers = replies.pop(0)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(draft.FLAG, "1")

    def call(status=200, body=b'{"ok": true}', **headers):
        replies.append((status, body, headers))
        return draft.propose("default", OBSERVATION, port=server.server_port)

    call.seen = seen
    call.port = server.server_port
    yield call
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("value", [None, "", "0", "true"])
def test_off_by_default_opens_no_connection(monkeypatch, value):
    monkeypatch.delenv(draft.FLAG, raising=False)
    if value is not None:
        monkeypatch.setenv(draft.FLAG, value)
    monkeypatch.setattr(draft.http.client, "HTTPConnection", lambda *a, **kw: pytest.fail("opened a connection"))
    assert not draft.propose("default", OBSERVATION)["saved"]


def test_posts_once_to_the_local_dashboard_without_a_proxy(dashboard, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://192.0.2.1:9")
    result = dashboard()
    assert result["saved"] and "Nothing was sent" in result["message"]
    (path, headers, body), = dashboard.seen
    assert path == "/api/orgs/default/bug-reports/observations"
    assert body == OBSERVATION
    assert "Authorization" not in headers and "Origin" not in headers


def test_does_not_follow_a_redirect(dashboard):
    assert not dashboard(302, b"", Location=f"http://127.0.0.1:{dashboard.port}/elsewhere")["saved"]
    assert len(dashboard.seen) == 1


def test_tells_the_agent_what_to_remove(dashboard):
    reply = {"ok": False, "error": "Remove private details.", "findings": [{"field": "steps", "reason": "a link"}]}
    result = dashboard(422, json.dumps(reply).encode())
    assert result == {"saved": False, "message": "Remove private details. steps: a link"}


@pytest.mark.parametrize("status,body", [
    (200, b"<html>"), (200, b"[]"), (200, b"{}"), (404, b'{"ok": true}'), (429, b'{"ok": false, "error": "full"}'), (500, b""),
])
def test_never_claims_a_draft_without_confirmation(dashboard, status, body):
    result = dashboard(status, body)
    assert not result["saved"] and "No draft was saved" in result["message"]


def test_reports_a_dashboard_that_is_not_running(dashboard, monkeypatch):
    def refuse(*args, **kwargs):
        raise ConnectionRefusedError

    monkeypatch.setattr(draft.http.client.HTTPConnection, "connect", refuse)
    assert not draft.propose("default", OBSERVATION, port=dashboard.port)["saved"]
