"""Reuse built-in control results while the code and fixtures they test stay the same."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from .usage import atomic

Rows = list[dict[str, Any]]


def fingerprint(fixtures: Iterable[Path] = ()) -> str | None:
    """Identify what the controls test: every package source file, the fixtures, Python and the day."""
    packages = Path(__file__).resolve().parents[3]
    sources = sorted(path for path in packages.glob("*/src/**/*") if path.suffix != ".pyc" and path.is_file())
    if Path(__file__).resolve() not in sources:
        return None  # An installed copy has another layout.
    found = hashlib.sha256(f"{sys.version}\n{date.today()}\n".encode())
    try:
        for path in [*sources, *fixtures]:
            found.update(f"{path}\n".encode())
            found.update(hashlib.sha256(path.read_bytes()).digest())
    except OSError:
        return None
    return found.hexdigest()


class ControlReuse:
    """Keep passing results in a folder that belongs to one dashboard server. Failed controls always run again."""

    def __init__(self, folder: Path | None, fixtures: Iterable[Path] = ()) -> None:
        self._folder = folder
        self._key = fingerprint(fixtures) if folder is not None else None

    def rows(self, name: str, run: Callable[[], Rows]) -> Rows:
        if self._folder is None or self._key is None:
            return run()
        saved = self._folder / f"{name}.json"
        try:
            kept = json.loads(saved.read_text(encoding="utf-8"))
            if kept["key"] == self._key:
                return kept["rows"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        rows = run()
        if rows and all(row["passed"] is True for row in rows):
            try:
                atomic(saved, {"key": self._key, "rows": rows})
            except OSError:
                pass  # The next export runs this control again.
        return rows
