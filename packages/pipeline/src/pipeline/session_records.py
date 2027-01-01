"""Read session records for reports, without the file hashes kept for the Git checks.

Those hashes can be 99% of a record and no report uses them. The Git checks read the whole
record through session_hook, so nothing here can affect them.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
from typing import Any

GIT_EVIDENCE = ("git_baseline", "studio_passed_snapshot")
_record_cache: ContextVar[dict[str, bytes] | None] = ContextVar("session_record_cache", default=None)


@contextmanager
def reuse_session_records() -> Iterator[None]:
    """Read each session file from disk once during one synchronous export."""
    token = _record_cache.set({})
    try:
        yield
    finally:
        _record_cache.reset(token)


def _without_git_evidence(text: bytes) -> bytes:
    """Blank the Git evidence in a record written by session_hook, before the costly parse.

    session_hook writes with indent=2, and a JSON string can't contain a raw line break. So a
    line of exactly two spaces and a brace always closes a top-level value. Any other layout is
    returned unchanged.
    """
    line = b"\r\n" if text.startswith(b"{\r\n") else b"\n"
    if not text.startswith(b"{" + line + b'  "'):
        return text
    for key in GIT_EVIDENCE:
        opening = line + b'  "' + key.encode() + b'": {'
        start = text.find(opening + line)
        if start < 0:
            continue
        end = text.find(line + b"  }", start + len(opening))
        if end < 0:
            continue
        text = text[:start + len(opening)] + text[end + len(line) + 2:]
    return text


def read_session_record(path: Path) -> Any:
    """Return a new copy of a session record without its Git evidence.

    Raises OSError or ValueError when the file can't be read, as a plain read and parse would.
    """
    cache = _record_cache.get()
    text = cache.get(str(path)) if cache is not None else None
    if text is None:
        text = _without_git_evidence(path.read_bytes())
    record = json.loads(text.decode("utf-8"))
    if cache is not None:
        # Kept only once it parses. A file caught in the middle of a save is read again.
        cache[str(path)] = text
    if isinstance(record, dict):
        for key in GIT_EVIDENCE:
            record.pop(key, None)
    return record
