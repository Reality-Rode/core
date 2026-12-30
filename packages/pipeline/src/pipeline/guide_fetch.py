"""Owner-initiated, credential-free imports of public HTTPS training pages."""
from __future__ import annotations

from contextlib import closing
import http.client
from ipaddress import ip_address
import re
import socket
import ssl
from time import monotonic
from urllib.parse import urljoin, urlsplit, urlunsplit

from knowledge.guide_import import url_has_credentials

MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 32
_TYPES = {"text/html": "html", "application/xhtml+xml": "html", "text/plain": "text",
          "text/markdown": "markdown", "text/vtt": "captions", "application/x-subrip": "captions"}
_BAD_URL = "Use a public HTTPS page without credentials or a custom port."
_UNAVAILABLE = "Could not read this public page. Try importing a saved HTML file or pasting the lesson."


def _page_url(value: str) -> str:
    if (not isinstance(value, str) or len(value) > 4096 or not value.isascii()
            or re.search(r"[\x00-\x20\x7f\\]", value)):
        raise ValueError(_BAD_URL)
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if (parts.scheme != "https" or url_has_credentials(value) or parts.netloc.lower() not in (host, host + ":443")
                or "." not in host or len(host) > 253
                or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z][a-z0-9-]*", host)
                or host.endswith((".localhost", ".local", ".internal", ".home.arpa"))):
            raise ValueError
    except ValueError:
        raise ValueError(_BAD_URL) from None
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def _public_addresses(host: str):
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    for family, _, _, _, endpoint in answers:
        addr = ip_address(endpoint[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or not addr.is_global
                or addr.is_multicast or addr.is_reserved or addr.is_loopback
                or getattr(addr, "ipv4_mapped", None) or getattr(addr, "sixtofour", None)
                or getattr(addr, "teredo", None) or endpoint[1] != 443):
            raise ValueError(_BAD_URL)
    if not answers:
        raise ValueError(_UNAVAILABLE)
    return answers


class _PublicConnection(http.client.HTTPSConnection):
    def connect(self):
        # Connect to the checked address itself. TLS still verifies the original
        # hostname. Never retry through a system proxy or a second DNS lookup.
        for family, kind, proto, _, endpoint in _public_addresses(self.host):
            raw = socket.socket(family, kind, proto)
            try:
                raw.settimeout(self.timeout)
                raw.connect(endpoint)
                self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)
                return
            except ssl.SSLError:
                raw.close()
                raise
            except OSError:
                raw.close()
        raise ValueError(_UNAVAILABLE)


def _fetch(url: str, remaining: int, deadline: float) -> dict:
    origin = urlsplit(url).hostname
    for _ in range(4):
        parsed = urlsplit(url)
        if parsed.hostname != origin:
            raise ValueError("The page redirected to another site. Enter the destination URL directly.")
        if deadline <= monotonic():
            raise ValueError(_UNAVAILABLE)
        with closing(_PublicConnection(origin, timeout=min(8, max(1, deadline - monotonic())))) as conn:
            conn.request("GET", parsed.path + ("?" + parsed.query if parsed.query else ""),
                         headers={"Accept": ", ".join(_TYPES), "User-Agent": "RealityRode-GuideImport/1.0"})
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                    url = _page_url(urljoin(url, response.getheader("Location")))
                    continue
                if response.status != 200:
                    raise ValueError(_UNAVAILABLE)
                kind = _TYPES.get(response.headers.get_content_type())
                if not kind or response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("Choose an HTML, text, Markdown or caption page.")
                body = bytearray()
                while chunk := response.read1(min(65536, remaining - len(body) + 1)):
                    body.extend(chunk)
                    if len(body) > remaining:
                        raise ValueError("Choose fewer pages. Source material exceeds 8 MiB.")
                    if deadline <= monotonic():
                        raise ValueError(_UNAVAILABLE)
                text = body.decode("utf-8-sig")
                if not text.strip() or "\x00" in text:
                    raise ValueError(_UNAVAILABLE)
                return {"kind": kind, "name": parsed.path.rstrip("/").split("/")[-1] or origin,
                        "text": text, "url": url}
    raise ValueError("Too many page redirects. Enter the final public URL.")


def fetch_pages(urls: list[str], *, remaining: int = MAX_BYTES) -> list[dict]:
    if not isinstance(urls, list) or not 1 <= len(urls) <= MAX_PAGES:
        raise ValueError("Select between 1 and 32 pages.")
    targets = list(dict.fromkeys(_page_url(value) for value in urls))
    remaining = min(remaining, MAX_BYTES)
    deadline = monotonic() + 75
    result = []
    for target in targets:
        try:
            source = _fetch(target, remaining, deadline)
        except (OSError, http.client.HTTPException, UnicodeError):
            raise ValueError(_UNAVAILABLE) from None
        remaining -= len(source["text"].encode())
        result.append(source)
    return result


def import_sources(local, urls) -> list[dict]:
    if not isinstance(local, list) or not isinstance(urls, list) or not 1 <= len(local) + len(urls) <= 32:
        raise ValueError("Choose between 1 and 32 sources.")
    remaining = MAX_BYTES
    sources = []
    for source in local:
        if (not isinstance(source, dict) or set(source) != {"name", "text", "kind"}
                or not all(isinstance(v, str) for v in source.values())
                or source["kind"] not in {*_TYPES.values(), "image"} or not 0 < len(source["name"]) <= 512
                or not source["text"].strip() or any("\x00" in v for v in source.values())):
            raise ValueError("Choose a named, nonempty Markdown, text, HTML or caption source.")
        remaining -= len(source["text"].encode())
        if remaining < 0:
            raise ValueError("Source material exceeds 8 MiB.")
        sources.append({**source, "url": ""})
    return (fetch_pages(urls, remaining=remaining) if urls else []) + sources
