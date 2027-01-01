"""Reuse built-in control results while the code and fixtures they test stay the same.

Run as `python -m pipeline.control_reuse FOLDER [export_ui options]`. The code is hashed here before any
of it is imported. Hashing later could file the result of old code under the hash of a newer version.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any

Rows = list[dict[str, Any]]


def _digest(head: str, paths: Iterable[Path]) -> str | None:
    found = hashlib.sha256(head.encode())
    try:
        for path in paths:
            found.update(f"{path}\n".encode())
            found.update(hashlib.sha256(path.read_bytes()).digest())
    except OSError:
        return None
    return found.hexdigest()


def code_digest() -> str | None:
    """Identify Python and every package source file, or return None for an installed copy with another layout."""
    packages = Path(__file__).resolve().parents[3]
    sources = sorted(path for path in packages.glob("*/src/**/*") if "__pycache__" not in path.parts and path.is_file())
    return _digest(f"{sys.version}\n", sources) if Path(__file__).resolve() in sources else None


class ControlReuse:
    """Keep passing results in a folder that belongs to one dashboard server. Failed controls always run again."""

    def __init__(self, folder: Path | None = None, code: str | None = None) -> None:
        self._folder = folder
        self._code = code
        self._key: str | None = None

    def for_fixtures(self, fixtures: Iterable[Path]) -> ControlReuse:
        if self._code is not None:
            self._key = _digest(f"{self._code}\n{date.today()}\n", sorted(fixtures))
        return self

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
        # Code that changed since it was hashed may not be the code that ran.
        if rows and all(row["passed"] is True for row in rows) and code_digest() == self._code:
            from .usage import atomic

            try:
                atomic(saved, {"key": self._key, "rows": rows})
            except OSError:
                pass  # The next export runs this control again.
        return rows


def main(argv: Sequence[str] | None = None) -> int:
    # On Windows the dashboard may have the PID of the venv launcher only.
    print(os.getpid(), flush=True)
    folder, *options = sys.argv[1:] if argv is None else argv
    reuse = ControlReuse(Path(folder), code_digest())
    from .export_ui import main as export

    return export(options, control_reuse=reuse)


if __name__ == "__main__":
    raise SystemExit(main())
