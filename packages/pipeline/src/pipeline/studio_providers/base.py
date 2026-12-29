"""Small managed generation interface. Providers own their OAuth sessions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol
from uuid import uuid4


class GenerationProvider(Protocol):
    @property
    def revision(self) -> str: ...

    def status(self) -> dict: ...

    def close(self) -> None: ...

    def probe(self, *, model: str, expected_revision: str, timeout_seconds: int) -> dict: ...

    def run_turn(self, *, model: str, expected_revision: str, **turn) -> dict: ...


@dataclass
class ModelChoice:
    provider: str
    model: str
    revision: str
    choice: str = field(default_factory=lambda: uuid4().hex)
    verified: bool = False
    checked_schemas: set[bytes] = field(default_factory=set)

    def invalidate(self) -> None:
        self.verified = False
        self.checked_schemas.clear()

    @property
    def source(self) -> dict[str, str]:
        return {"provider": self.provider, "model": self.model}

    @property
    def selection(self) -> dict[str, str]:
        return {**self.source, "revision": self.revision, "choice": self.choice}
