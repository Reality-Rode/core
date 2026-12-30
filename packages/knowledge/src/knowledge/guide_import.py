"""Break supplied documents into editable Guide steps and reference sections."""
from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import quote, unquote_plus, urldefrag, urljoin, urlsplit, urlunsplit

from .guides import json_size, split_markdown

MAX_SOURCES = 50
MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_SECTIONS = 5000
MAX_STEPS = 5000
_MAX_DRAFT_BYTES = 8 * 1024 * 1024
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_STEP = re.compile(r"^ {0,3}(?:\d{1,6}[.)]|step\s+\d{1,6}\s*[:.)–—-]?)\s+(.+)", re.I)
_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)")
_ACTION = re.compile(
    r"^(?:add|adjust|align|apply|approve|attach|build|change|check|choose|clean|click|close|collect|"
    r"compare|configure|connect|copy|create|cut|download|drag|draw|edit|enable|enter|expand|"
    r"export|fill|find|fold|follow|gather|import|insert|install|keep|label|load|locate|make|"
    r"measure|mix|move|navigate|open|paint|paste|place|position|press|record|remove|rename|"
    r"repeat|replace|review|rotate|run|save|select|set|start|stop|test|tighten|turn|type|"
    r"upload|use(?!\s+of\b)|validate|verify|wait|wash|watch|write)\b",
    re.I,
)
_FIELD = re.compile(
    r"(success(?: check)?|check|expected(?: result)?|verify|pass|"
    r"failure(?: guidance)?|on failure|on mismatch|if it fails|if needed|troubleshooting|"
    r"action|instruction|title)\s*(?::|[–—])\s*(.*)",
    re.I,
)
_FIELDS = {
    **dict.fromkeys(("success", "success check", "check", "expected", "expected result", "verify", "pass"), "success_check"),
    **dict.fromkeys(("failure", "failure guidance", "on failure", "on mismatch", "if it fails", "if needed",
                     "troubleshooting"), "failure_guidance"),
    "action": "action", "instruction": "action", "title": "title",
}
_REFERENCE_LINE = ("Source location:", "Image:", "Video:", "Audio:", "Media:", "Poster:", "Captions:")
_STANDALONE_LINK = re.compile(r"\[[^\]\n]+\]\([^ \n]+\)[.!]?")
_SEQUENCE = re.compile(r"^(?:first|next|then|after that)[,:]?\s+", re.I)
_CHECK_SENTENCE = re.compile(r"^(?:check|confirm|verify|make sure)\s+that\b", re.I)
_FAILURE_SENTENCE = re.compile(r"^if (?:.+?\s+)?(?:fails?|does not|doesn['’]t|is not|isn['’]t|cannot|"
                               r"can['’]t|missing|mismatch)\b.+[,;]", re.I)
_URL_CREDENTIAL = re.compile(
    r"^(?:x-amz-|x-goog-)(?:algorithm|credential|date|expires|security-token|signature|signedheaders)$"
    r"|^(?:(?:access|auth|id|refresh)[_\s-]?)?token$|^sig(?:nature)?$"
    r"|^(?:api[_\s-]?key|awsaccesskeyid|client[_\s-]?secret|jwt|password)$",
    re.I,
)
_STAMP = r"(?:\d{2,6}:)?[0-5]\d:[0-5]\d[.,]\d{3}"
_TIMING = re.compile(rf"^({_STAMP})[ \t]+-->[ \t]+({_STAMP})(?:[ \t]+.*)?$")
_CUE_MARKUP = re.compile(rf"</?(?:[bciu]|lang|ruby|rt|v)(?:[. ][^>]+)?>|<{_STAMP}>", re.I)
_OPEN_CUE = re.compile(r"\b(?:a|an|and|by|for|from|or|than|the|to|with)$", re.I)
_SKIP = {"script", "style", "template", "head", "nav", "footer", "aside", "form", "noscript", "svg", "iframe"}
_DISCOVERY_SKIP = _SKIP - {"nav"}
_CONTENT = {"main", "main-content", "content-main", "container-main", "article-content"}
_PAGE_CHROME = re.compile(
    r"^(?:nav-global|global-nav|site-nav|site-header|site-footer|breadcrumbs?|sidebar|"
    r"recommendations|related-(?:articles|courses|posts)|comments?)(?:$|[-_])",
    re.I,
)
_METRIC_HEADING = re.compile(r"^(?:\d+|(?:chapter|section|lesson)s?|\$\s*\d+.*|join today!?)$", re.I)
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
         "track", "wbr"}
_BLOCK = {"address", "article", "blockquote", "dd", "details", "div", "dl", "dt", "figcaption",
          "figure", "header", "hr", "main", "ol", "p", "section", "summary", "table", "tr", "ul"}
_MEDIA = {"img": "Image", "audio": "Audio", "video": "Video", "source": "Media", "track": "Captions"}
_CHAPTER_SUFFIX = {"", ".html", ".htm", ".xhtml", ".md", ".txt", ".php", ".aspx"}
_UTILITY_PATH = re.compile(r"(?:^|/)(?:about|account|cart|contact|help|login|logout|privacy|search|signin|"
                           r"signup|support|terms)(?:[./]|$)", re.I)


def _byte_size(value: str, label: str) -> int:
    if "\x00" in value:
        raise ValueError(f"{label} contains an unsupported character.")
    try:
        return len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError(f"{label} contains invalid Unicode.") from None


def _excerpt(value: str, limit: int) -> str:
    raw = value.encode("utf-8")
    if len(raw) <= limit:
        return value
    snippet = raw[: limit - 3].decode("utf-8", "ignore").rstrip()
    boundary = snippet.rfind(" ")
    if boundary >= len(snippet) * 3 // 4:
        snippet = snippet[:boundary]
    return snippet + "…"


def _strip_credentials(fields: str, *, fragment: bool = False) -> str:
    original = fields
    route = ""
    if fragment:
        prefix, separator, remainder = fields.partition("?")
        if separator and "=" not in prefix and "&" not in prefix and ";" not in prefix:
            route, fields = prefix, remainder
    pieces = re.split(r"([&;])", fields)
    retained = []
    stripped = False
    for index in range(0, len(pieces), 2):
        field = pieces[index]
        key, separator, _ = field.partition("=")
        if (separator or not fragment) and _URL_CREDENTIAL.fullmatch(unquote_plus(key)):
            stripped = True
            continue
        if retained:
            retained.append(pieces[index - 1])
        retained.append(field)
    if not stripped:
        return original
    query = "".join(retained)
    return f"{route}?{query}" if route and query else route or query


def url_has_credentials(url: str) -> bool:
    """Identify URL user information and known credential fields before fetching."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return True
    return (
        parts.username is not None or parts.password is not None
        or _strip_credentials(parts.query) != parts.query
        or _strip_credentials(parts.fragment, fragment=True) != parts.fragment
    )


def _url(address: str, base: str = "") -> str:
    if not address or "\\" in address or any(ord(char) <= 32 or ord(char) == 127 for char in address):
        return ""
    try:
        resolved = urljoin(base, address)
        parts = urlsplit(resolved)
        if parts.scheme not in {"http", "https", ""} or parts.username is not None or parts.password is not None:
            return ""
        if parts.scheme and not parts.hostname or not parts.scheme and parts.netloc:
            return ""
        # Reject malformed ports even though no connection is made.
        if parts.port == 0:
            return ""
        return urlunsplit(parts._replace(
            query=_strip_credentials(parts.query),
            fragment=_strip_credentials(parts.fragment, fragment=True),
        ))
    except ValueError:
        return ""


@dataclass
class _Element:
    tag: str
    hidden: bool
    content: bool
    heading: list[str] | None = None
    anchor: str = ""
    link_text: list[str] | None = None
    href: str = ""
    ordinal: int = 0
    site_navigation: bool = False
    inline_link: bool = False


class _Page(HTMLParser):
    def __init__(self, url: str, *, discover: bool = False):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.discover = discover
        self.stack: list[_Element] = []
        self.content: list[str] = []
        self.body: list[str] = []
        self.first_h1 = ""
        self.content_h1 = ""
        self.links: list[tuple[str, str, bool]] = []

    def _write(self, value: str) -> None:
        if self.discover or self.stack and self.stack[-1].hidden:
            return
        self.body.append(value)
        if self.stack and self.stack[-1].content:
            self.content.append(value)

    def _nearest(self, tags: set[str]) -> _Element | None:
        return next((element for element in reversed(self.stack) if element.tag in tags), None)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        parent = self.stack[-1] if self.stack else None
        role = (attrs.get("role") or "").lower()
        identifiers = " ".join(filter(None, (attrs.get("id"), attrs.get("class")))).lower().split()
        chrome = role in {"banner", "complementary", "contentinfo", "navigation"} or any(
            _PAGE_CHROME.match(value) for value in identifiers
        )
        hidden = (
            (parent.hidden if parent else False)
            or tag in (_DISCOVERY_SKIP if self.discover else _SKIP)
            or "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true"
            or chrome and not self.discover
        )
        content = (
            tag in {"main", "article"} or role == "main" or bool(_CONTENT.intersection(identifiers))
            or (parent.content if parent else False)
        )
        if len(self.stack) >= 256 and tag not in _VOID:
            raise ValueError("HTML source is nested too deeply.")
        if not hidden:
            # These HTML end tags may be omitted.
            if tag == "li":
                for element in reversed(self.stack):
                    if element.tag in {"ol", "ul"}:
                        break
                    if element.tag == "li":
                        self.handle_endtag("li")
                        break
            elif tag in _BLOCK and parent and parent.tag == "p":
                self.handle_endtag("p")
        element = _Element(tag, hidden, content)
        if tag not in _VOID:
            self.stack.append(element)
        if hidden:
            return
        if self.discover:
            if tag == "a":
                element.link_text = [attrs.get("aria-label") or attrs.get("title") or ""]
                element.href = attrs.get("href") or ""
                element.site_navigation = not content and self._nearest({"nav", "header"}) is not None
            elif tag == "img":
                link = self._nearest({"a"})
                if link and link.link_text is not None:
                    link.link_text.append(attrs.get("alt") or "")
            return
        if re.fullmatch(r"h[1-6]", tag):
            element.heading = []
            element.anchor = attrs.get("id") or ""
        elif tag in _BLOCK and not (tag == "p" and parent and parent.tag == "li"):
            self._write("\n\n")
        elif tag == "br":
            self._write("\n")
        elif tag == "li":
            container = self._nearest({"ol", "ul"})
            prefix = "- "
            if container and container.tag == "ol":
                container.ordinal += 1
                prefix = f"{container.ordinal}. "
            # Nested instructions still belong to their parent list item.
            indent = "    " if sum(item.tag in {"ol", "ul"} for item in self.stack) > 1 else ""
            self._write("\n" + indent + prefix)
        elif tag in {"td", "th"}:
            self._write(" | ")
        elif tag == "pre":
            self._write("\n\n~~~ example\n")
        elif tag == "a":
            element.href = _url(attrs.get("href") or "", self.url)
            element.inline_link = bool(element.href) and not any(item.heading is not None for item in self.stack)
            if element.inline_link:
                self._write("[")
        if tag in _MEDIA:
            label = " ".join((attrs.get("alt") or attrs.get("title") or attrs.get("label") or "").split())
            address = _url(attrs.get("src") or "", self.url)
            poster = _url(attrs.get("poster") or "", self.url)
            if label or address:
                self._write(f"\n{_MEDIA[tag]}: {' — '.join(filter(None, (label, address)))}\n")
            if poster:
                self._write(f"\nPoster: {poster}\n")

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index].tag == tag:
                break
        else:
            return
        while len(self.stack) > index:
            element = self.stack[-1]
            if not element.hidden:
                self._finish(element)
            self.stack.pop()

    def _finish(self, element: _Element) -> None:
        if self.discover:
            if element.link_text is not None and element.href:
                title = " ".join("".join(element.link_text[1:]).split()) or element.link_text[0]
                self.links.append((title, element.href, element.site_navigation))
            return
        if element.heading is not None:
            title = " ".join("".join(element.heading).split())
            if title:
                if element.tag == "h1":
                    self.first_h1 = self.first_h1 or title
                    if element.content:
                        self.content_h1 = self.content_h1 or title
                level = int(element.tag[1])
                prefix = "" if level >= 4 and _METRIC_HEADING.fullmatch(title) else "#" * level + " "
                self._write(f"\n\n{prefix}{title}\n")
                if element.anchor and self.url:
                    self._write(f"Source location: {urldefrag(self.url)[0]}#{quote(element.anchor)}\n")
        elif element.inline_link:
            self._write(f"]({element.href})")
        elif element.tag == "pre":
            self._write("\n~~~\n\n")
        elif element.tag == "li" or element.tag in _BLOCK:
            self._write("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_data(self, data):
        current = self.stack[-1] if self.stack else None
        if current and current.hidden:
            return
        if self.discover:
            link = self._nearest({"a"})
            if link and link.link_text is not None:
                link.link_text.append(data)
            return
        heading = next((item.heading for item in reversed(self.stack) if item.heading is not None), None)
        if heading is not None:
            heading.append(data)
        else:
            self._write(data if self._nearest({"pre"}) else re.sub(r"\s+", " ", data))

    def close(self):
        super().close()
        while self.stack:
            self.handle_endtag(self.stack[-1].tag)


def _origin(address: str) -> tuple:
    parts = urlsplit(address)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.scheme, parts.hostname, port


def discover_links(html: str, url: str) -> list[dict]:
    """Suggest up to 50 same-origin chapter links from the supplied HTML."""
    if not isinstance(html, str) or not isinstance(url, str) or not _url(url) or not urlsplit(url).hostname:
        raise ValueError("Chapter discovery needs HTML and an HTTP or HTTPS source URL.")
    if _byte_size(html, "HTML") > MAX_SOURCE_BYTES:
        raise ValueError("HTML exceeds the source size limit.")
    page = _Page(url, discover=True)
    page.feed(html)
    page.close()
    origin = _origin(url)
    source = urlsplit(url)
    path = source.path or "/"
    tail = path.rsplit("/", 1)[-1]
    prefix = path.rsplit("/", 1)[0] + "/" if "." in tail else path.rstrip("/") + "/"
    near = []
    other = []
    for title, href, site_navigation in page.links:
        address = _url(href, url)
        if not address or _origin(address) != origin or not title:
            continue
        destination = urlsplit(address)
        path = destination.path or "/"
        name = path.rstrip("/").rsplit("/", 1)[-1]
        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        key = (path, destination.query)
        if key == (source.path or "/", source.query) or suffix not in _CHAPTER_SUFFIX or _UTILITY_PATH.search(path):
            continue
        candidate = (key, _excerpt(title, 160), urlunsplit(destination._replace(fragment="")))
        if prefix != "/" and path.startswith(prefix):
            near.append(candidate)
        elif not site_navigation or prefix == "/":
            other.append(candidate)
    seen = set()
    links = []
    for key, title, address in near or other:
        if key not in seen:
            seen.add(key)
            links.append({"title": title, "url": address})
            if len(links) == 50:
                break
    return links


def _seconds(stamp: str) -> float:
    left, milliseconds = stamp.replace(",", ".").split(".")
    total = 0
    for part in left.split(":"):
        total = total * 60 + int(part)
    return total + int(milliseconds) / 1000


def _caption_sections(text: str, name: str) -> list[dict]:
    sections = []
    current = []
    instructions = []
    notes = []
    first, last = "", ""
    end_time = 0.0
    previous_payload = ""

    def finish():
        if current:
            sections.append({
                "title": f"{name} ({first}–{last})",
                "body": "\n\n".join(current),
                "instructions": "".join(instructions),
            })
            current.clear()
            instructions.clear()

    for block in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")):
        lines = block.strip().splitlines()
        if not lines:
            continue
        if re.match(r"^(?:NOTE|STYLE|REGION|WEBVTT)(?:\s|$)", lines[0]):
            notes.append(block)
            continue
        timing_index = next((index for index, line in enumerate(lines[:2]) if "-->" in line), None)
        if timing_index is None:
            notes.append(block)
            continue
        match = _TIMING.fullmatch(lines[timing_index].strip())
        if not match or _seconds(match[2]) < _seconds(match[1]):
            raise ValueError("Caption source contains an invalid time range.")
        payload = _clean(_CUE_MARKUP.sub("", " ".join(lines[timing_index + 1 :])))
        continues = (
            bool(current and previous_payload and payload)
            and not re.search(r"""[.!?…]["'”’)]*$""", previous_payload)
            and not (_STEP.match(payload) or _FIELD.fullmatch(payload))
            and (_OPEN_CUE.search(previous_payload) or not _ACTION.match(_SEQUENCE.sub("", payload)))
        )
        if current and not continues and _seconds(match[2]) - _seconds(first) > 60:
            finish()
        if not current:
            first, last = match[1], match[2]
            end_time = _seconds(last)
        elif _seconds(match[2]) > end_time:
            last, end_time = match[2], _seconds(match[2])
        current.append(block)
        if payload:
            instructions.extend((" " if continues else "\n\n", payload))
        previous_payload = payload
    finish()
    if not sections:
        raise ValueError("Caption source needs at least one WebVTT or SRT time range.")
    if notes:
        sections.insert(0, {"title": f"{name} — caption notes", "body": "\n\n".join(notes), "instructions": ""})
    return sections


def _clean(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)\n]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)\n]*\)", r"\1", text)
    return " ".join(text.replace("**", "").replace("__", "").replace("\x60", "").split())


def _prose_lines(body: str):
    """Expose actions in continuous prose while preserving labeled and numbered instructions."""
    fence = ""
    for line in body.splitlines():
        marker = _FENCE.fullmatch(line)
        if marker:
            token, suffix = marker.groups()
            if not fence:
                fence = token
            elif token.startswith(fence) and not suffix.strip():
                fence = ""
            yield ""
            continue
        if fence:
            continue
        if (not line or line[0].isspace() or _STEP.match(line) or line.startswith(_REFERENCE_LINE)
                or _FIELD.match(line) or not _ACTION.match(_SEQUENCE.sub("", line))):
            yield line
            continue
        start = 0
        for boundary in re.finditer(r"(?<=[.!?])[ \t]+", line):
            candidate = line[boundary.end():boundary.end() + 100]
            if _ACTION.match(_SEQUENCE.sub("", candidate)) or _CHECK_SENTENCE.match(candidate):
                yield line[start:boundary.start()]
                yield ""
                start = boundary.end()
        yield line[start:]


def _step_fields(body: str, heading: str, *, captions: bool) -> list[dict]:
    """Read numbered and prose instructions in their original order."""
    steps: list[dict] = []
    active = {}
    field = "action"
    line_break = True
    heading_step = _STEP.match(heading)
    if heading_step or not captions and _ACTION.match(heading):
        steps.append(active := {"title": heading_step[1] if heading_step else heading})
    for raw in _prose_lines(body):
        if not raw.strip():
            line_break = True
            continue
        step = _STEP.match(raw)
        if raw.lstrip().startswith(_REFERENCE_LINE) or _STANDALONE_LINK.fullmatch((step[1] if step else raw).strip()):
            line_break = True
            continue
        if step:
            if len(steps) == 1 and set(active) == {"title"}:
                steps.clear()
            steps.append(active := {"action": _clean(step[1])})
            field = "action"
        else:
            candidate = _clean(raw).lstrip("-* ").strip()
            if not candidate:
                continue
            label = _FIELD.fullmatch(candidate)
            if label:
                field = _FIELDS[label[1].lower()]
                if field in {"title", "action"} and not steps:
                    steps.append(active)
                active[field] = label[2]
            elif active and _CHECK_SENTENCE.match(candidate):
                active["success_check"] = candidate
                field = "success_check"
            elif active and _FAILURE_SENTENCE.match(candidate):
                active["failure_guidance"] = candidate
                field = "failure_guidance"
            elif not raw.startswith(("    ", "\t")) and (line_break or not active) and _ACTION.match(
                _SEQUENCE.sub("", candidate)
            ):
                if steps and active.get("title") and "action" not in active:
                    active["action"] = candidate
                else:
                    steps.append(active := {"action": candidate})
                field = "action"
            elif active and not line_break:
                active[field] = " ".join(filter(None, (active.get(field), candidate)))
        line_break = False
    return steps


def _review_prose(body: str, heading: str) -> list[dict]:
    for raw in _prose_lines(body):
        if raw.lstrip().startswith(_REFERENCE_LINE + ("#", "|", "[", "~~~", "\x60\x60\x60")):
            continue
        line = _clean(raw)
        if len(line.split()) >= 8 and re.search(r"[.!?](?:\s|$)", line):
            return [{
                "title": f"Review {heading}",
                "action": f"Read and apply the source guidance for {heading}.\n\n{_excerpt(line, 500)}",
            }]
    return []


def _bounded_field(value: str) -> str:
    # Reserve room in the 8 KiB read envelope for escaped titles, IDs and metadata.
    if json_size(value) > 2100:
        return _excerpt(value, 300) + " See the linked reference for the full text."
    return value


def _step(fields: dict, heading: str, section_id: str, number: int) -> dict:
    action = fields.get("action") or fields.get("title") or f"Review the {heading} reference."
    title = fields.get("title") or re.split(r"(?<=[.!?])\s", action, maxsplit=1)[0].rstrip(".")
    success = fields.get("success_check") or "Confirm the outcome described in the source before continuing."
    failure = fields.get("failure_guidance") or "Review the linked reference. Mark the step blocked if the outcome cannot be verified."
    return {
        "step_id": f"step-{number}", "title": _excerpt(title, 160), "action": _bounded_field(action),
        "success_check": _bounded_field(success), "failure_guidance": _bounded_field(failure),
        "section_ids": [section_id],
    }


def _chapters(kind: str, name: str, text: str, url: str) -> list[dict]:
    if kind == "captions":
        return _caption_sections(text, name)
    primary_title = ""
    if kind == "html":
        page = _Page(url)
        page.feed(text)
        page.close()
        text = "".join(page.content)
        primary_title = page.content_h1
        if not text.strip():
            text = "".join(page.body)
            primary_title = page.first_h1
    if kind == "text":
        return [{"title": name, "body": text}]
    chapters = [
        {"title": name if item["title"] == "Overview" and index == 0 else item["title"], "body": item["body"]}
        for index, item in enumerate(split_markdown(text))
    ]
    if chapters and primary_title:
        chapters[0]["guide_title"] = primary_title
    return chapters


def build_guide(sources: list[dict], *, guide_id: str, team_id: str) -> dict:
    """Return a Guide draft using only the supplied source text, without I/O."""
    if not isinstance(sources, list) or not 1 <= len(sources) <= MAX_SOURCES:
        raise ValueError(f"Supply between 1 and {MAX_SOURCES} Guide sources.")
    if any(not isinstance(value, str) or not _ID.fullmatch(value) for value in (guide_id, team_id)):
        raise ValueError("Guide and team IDs must be valid IDs.")
    sections = []
    steps = []
    size = 0
    title = ""
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError("Each Guide source must be an object.")
        kind, name, text, url = (source.get(field, "") for field in ("kind", "name", "text", "url"))
        if kind not in ("markdown", "text", "html", "captions"):
            raise ValueError("Guide source must be Markdown, text, HTML, or captions.")
        if any(not isinstance(value, str) for value in (name, text, url)) or not name.strip() or not text.strip():
            raise ValueError("Guide source needs a name and nonempty text.")
        size += sum(_byte_size(value, "Guide source") for value in (name, text, url))
        if size > MAX_SOURCE_BYTES:
            raise ValueError("Guide sources exceed the total size limit.")
        clean_url = _url(url)
        if url and (not clean_url or urlsplit(clean_url).scheme not in {"http", "https"}):
            raise ValueError("Guide source URL must be HTTP or HTTPS.")
        url = clean_url
        chapters = _chapters(kind, name, text, url)
        if not chapters:
            raise ValueError("Guide source has no readable content.")
        if len(sections) + len(chapters) > MAX_SECTIONS:
            raise ValueError("Guide source contains too many reference sections.")
        title = title or chapters[0].get("guide_title", chapters[0]["title"])
        source_step_start = len(steps)
        for chapter in chapters:
            heading, body = chapter["title"], chapter["body"]
            section_id = f"section-{len(sections) + 1}"
            # Full headings, descriptions, cue timing and media stay in the reference,
            # even if fields in the bounded step or outline need excerpts.
            provenance = f"Source: {name}\n" + (f"URL: {url}\n" if url else "")
            sections.append({
                "section_id": section_id, "title": _excerpt(heading, 160),
                "body": f"{provenance}Section: {heading}\n\n{body}",
            })
            aligned_field = _FIELDS.get(heading.lower().rstrip(":"))
            if (
                aligned_field in ("success_check", "failure_guidance") and body.strip()
                and len(steps) > source_step_start and len(steps[-1]["section_ids"]) < 5
            ):
                steps[-1][aligned_field] = _bounded_field(body.strip())
                steps[-1]["section_ids"].append(section_id)
                continue
            # File labels and URL slugs can start with a verb but aren't instructions.
            instruction_heading = "" if heading == name else heading
            fields = _step_fields(chapter.get("instructions", body), instruction_heading, captions=kind == "captions")
            if not fields and (kind == "html" or len(chapters) == 1 and kind in {"markdown", "text"}):
                fields = _review_prose(body, heading)
            if len(steps) + len(fields) > MAX_STEPS:
                raise ValueError("Guide source contains too many procedure steps.")
            steps.extend(_step(item, heading, section_id, len(steps) + 1) for item in fields)
    if not steps:
        for section in sections:
            heading = section["title"]
            steps.append(_step({"title": f"Review {heading}", "action": f"Review {heading} and follow the instructions in the reference."},
                               heading, section["section_id"], len(steps) + 1))
    document = {
        "guide_id": guide_id, "team_id": team_id, "title": _excerpt(title, 160),
        "description": _excerpt(f"Use this Guide to follow the procedures in {title}.", 300),
        "owner": team_id, "tags": [], "links": [], "steps": steps, "sections": sections,
    }
    if json_size(document) > _MAX_DRAFT_BYTES:
        raise ValueError("Guide draft exceeds the size limit. Import the material as separate Guides.")
    return document
