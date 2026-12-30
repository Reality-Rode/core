"""Utilities for authoring Guides and returning bounded Markdown pages."""
from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable

_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+?)[ \t]*$")
_UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)$")
READ_LIMIT = 8192
SECTION_TEXT_LIMIT = 6500


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def json_size(value: object) -> int:
    return len(json_text(value).encode("utf-8"))


def split_markdown(markdown: str, existing_sections: Iterable[dict] = ()) -> list[dict]:
    """Split at headings while keeping fenced examples with their section."""
    if not isinstance(markdown, str):
        raise ValueError("Markdown must be text.")
    sections: list[dict] = []
    title = "Overview"
    body: list[str] = []
    active_heading = False
    fence = ""
    for line in markdown.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        marker = _FENCE.fullmatch(content)
        heading = _HEADING.fullmatch(content) if not fence and not marker else None
        underlined = (
            not fence and _UNDERLINE.fullmatch(content) and body and body[-1].strip()
            and not body[-1].startswith(("\t", "    ")) and not _FENCE.match(body[-1].rstrip("\r\n"))
        )
        if heading or underlined:
            heading_title = heading.group(1) if heading else body.pop().strip()
            if active_heading or "".join(body).strip():
                sections.append({"title": title, "body": "".join(body)})
            title = re.sub(r"[ \t]+#+$", "", heading_title).strip() if heading else heading_title
            title = title or "Untitled section"
            body = []
            active_heading = True
            continue
        if marker:
            marker_text, suffix = marker.groups()
            if not fence and (marker_text[0] == "~" or "\x60" not in suffix):
                fence = marker_text
            elif fence and marker_text.startswith(fence) and not suffix.strip():
                fence = ""
        body.append(line)
    if active_heading or "".join(body).strip():
        sections.append({"title": title, "body": "".join(body)})

    previous = list(existing_sections)
    # Preserve moves, renames and edits when either the title or body matches.
    # Keep unmatched locations new so a replacement cannot inherit old links.
    for fields in (("title", "body"), ("title",), ("body",)):
        for section in sections:
            if "section_id" in section or fields == ("body",) and not section["body"]:
                continue
            for index, candidate in enumerate(previous):
                if all(section[field] == candidate.get(field) for field in fields):
                    section["section_id"] = previous.pop(index)["section_id"]
                    break
    for section in sections:
        if "section_id" not in section:
            section["section_id"] = uuid.uuid4().hex
    return sections


def section_pages(body: str) -> Iterable[str]:
    """Keep exact content, preferring paragraph, line or word boundaries."""
    offset = 0
    while offset < len(body):
        low, high = 1, min(SECTION_TEXT_LIMIT, len(body) - offset)
        while low < high:
            middle = (low + high + 1) // 2
            if json_size(body[offset : offset + middle]) <= SECTION_TEXT_LIMIT:
                low = middle
            else:
                high = middle - 1
        end = offset + low
        if end < len(body):
            for separator in ("\n\n", "\n", " ", "\t"):
                boundary = body.rfind(separator, offset + low * 3 // 4, end)
                if boundary >= 0:
                    end = boundary + len(separator)
                    break
        yield body[offset:end]
        offset = end
    if not body:
        yield ""
