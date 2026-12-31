"""Mark a session as ended, so that the next one records its work.

Claude Code and Grok Build stop this hook after 1.5 seconds. On a slow Windows computer, loading a
whole adapter can take that long. So this module imports as little as possible.
"""
from __future__ import annotations

from pathlib import Path


def mark(folder: Path) -> None:
    """Leave the mark in a session's draft folder. A session that was never admitted has none."""
    if (folder / "state.json").is_file():
        (folder / "ended").touch()
