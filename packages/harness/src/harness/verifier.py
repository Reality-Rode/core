"""Outcome verifier: prefer system-of-record over model self-report."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SystemOfRecord:
    """In-memory SOR stub. Agents write side-effects here."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {}

    def record(self, key: str, value: Any) -> None:
        self.state[key] = value

    def get(self, key: str) -> Any:
        return self.state.get(key)


class FileSystemOfRecord(SystemOfRecord):
    """JSON file SOR. Verifier and later runs share the same file."""

    def __init__(self, path: Path | str) -> None:
        super().__init__()
        self.path = Path(path)
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8") or "{}")
            if isinstance(raw, dict):
                self.state = raw

    def record(self, key: str, value: Any) -> None:
        super().record(key, value)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state, indent=2), encoding="utf-8")


class OutcomeVerifier:
    """Verify against SOR (ground truth). Ignores model payload self-report."""

    def __init__(self, sor: SystemOfRecord | None = None) -> None:
        self.sor = sor or SystemOfRecord()

    def verify(self, expected: dict[str, Any]) -> tuple[bool, str]:
        """Compare expected side-effects to current SOR state."""
        mismatches = []
        for k, v in expected.items():
            recorded = self.sor.get(k)
            if recorded != v:
                mismatches.append(f"{k}: expected {v}, got {recorded}")
        if mismatches:
            return False, "; ".join(mismatches)
        return True, "ok"