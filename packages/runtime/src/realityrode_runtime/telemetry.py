"""Basic telemetry export interface and local file backend."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class Exporter(ABC):
    @abstractmethod
    def export(self, data: dict[str, Any]) -> None:
        """Export a telemetry record."""


class LocalFileExporter(Exporter):
    """Writes JSONL records to a local file under traces/."""

    def __init__(self, path: Path | str = "traces/telemetry.jsonl") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, data: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(data) + "\n")
