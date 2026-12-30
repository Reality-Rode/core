"""Verify origin and size checks without opening external connections."""
from email.message import Message
from io import BytesIO
import socket

import pytest

from pipeline import guide_fetch as fetch


@pytest.mark.parametrize("url", [
    "http://example.org", "file:///etc/hosts", "https://127.0.0.1/", "https://[::1]/",
    "https://example.org:8080/", "https://user:pass@example.org/", "https://example.org\\@localhost/",
    "https://example.org/\nheader", "https://dev.local/", "https://host.internal/",
    "https://example.org:443@other.org", "https://example.org/?%74oken=synthetic",
    "https://example.org/?x=1&API_KEY=synthetic", "https://example.org/#access_token=synthetic", None,
])
def test_reject_unsafe_target_before_lookup(monkeypatch, url):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("unexpected DNS lookup"))
    with pytest.raises(ValueError):
        fetch.fetch_pages([url])


@pytest.mark.parametrize("private", ["10.1.1.3", "192.168.1.45", "127.0.0.1", "169.254.169.254",
                                     "::1", "::ffff:127.0.0.1", "ff02::1", "fc00::1"])
def test_mixed_resolution_never_connects(monkeypatch, private):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, 1, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET6 if ":" in private else socket.AF_INET, 1, 6, "", (private, 443)),
    ])
    monkeypatch.setattr(socket, "socket", lambda *a: pytest.fail("unexpected connect"))
    with pytest.raises(ValueError, match="public HTTPS"):
        fetch.fetch_pages(["https://example.org/"])


def test_connect_pins_numeric_peer_and_verifies_domain(monkeypatch):
    connected = []

    class Peer:
        def settimeout(self, timeout):
            pass

        def connect(self, endpoint):
            connected.append(endpoint)

    class TLS:
        def wrap_socket(self, sock, server_hostname):
            connected.append(server_hostname)
            return sock

    conn = fetch._PublicConnection("lesson.example.org", timeout=1)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 1, 6, "", ("8.8.8.8", 443))])
    monkeypatch.setattr(socket, "socket", lambda *a: Peer())
    monkeypatch.setattr(fetch.ssl, "create_default_context", TLS)
    conn.connect()
    assert connected == [("8.8.8.8", 443), "lesson.example.org"]


class Response(BytesIO):
    def __init__(self, body, mime="text/html", redirect=None):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = mime
        self.status = 200
        if redirect:
            self.status = 302
            self.headers["Location"] = redirect

    def getheader(self, key, default=None):
        return self.headers.get(key, default)


def test_redirects_mime_and_total_limit(monkeypatch):
    calls = []
    replies = iter([Response(b"", redirect="/lesson"), Response(b"Lesson"),
                    Response(b"", redirect="https://other.org/"), Response(b"binary", "image/png"),
                    Response(b"plain"), Response(b"second")])

    class Connection:
        def __init__(self, name, timeout):
            assert name == "example.org"

        def request(self, method, path, headers):
            assert method == "GET" and set(headers) == {"Accept", "User-Agent"}
            calls.append(path)

        def getresponse(self):
            return next(replies)

        def close(self):
            pass

    monkeypatch.setattr(fetch, "_PublicConnection", Connection)
    url = "https://example.org/intro"
    page, = fetch.fetch_pages([url + "#fragment", url])
    assert calls == ["/intro", "/lesson"]
    assert page["text"] == "Lesson" and page["url"] == "https://example.org/lesson"
    with pytest.raises(ValueError, match="redirected"):
        fetch.fetch_pages([url])
    with pytest.raises(ValueError, match="caption"):
        fetch.fetch_pages([url])
    monkeypatch.setattr(fetch, "MAX_BYTES", 10)
    with pytest.raises(ValueError, match="8 MiB"):
        fetch.fetch_pages([url, url + "-2"])


def test_local_source_cannot_supply_a_path_to_fetch_or_team(monkeypatch):
    src = {"name": "intro", "kind": "markdown", "text": "Prepare a draft"}
    for extra in [{"path": "other"}, {"url": "https://example.org"}, {"team_id": "other"}]:
        with pytest.raises(ValueError):
            fetch.import_sources([{**src, **extra}], [])
    with pytest.raises(ValueError):
        fetch.import_sources([src] * 32, ["https://example.org"])
    with pytest.raises(ValueError):
        fetch.import_sources([], [])
    monkeypatch.setattr(fetch, "MAX_BYTES", 24)
    with pytest.raises(ValueError):
        fetch.import_sources([src, src], [])
