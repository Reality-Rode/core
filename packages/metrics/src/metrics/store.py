import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class MetricsStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute("PRAGMA foreign_keys = ON")

    def init(self) -> None:
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY,
                created_at TEXT,
                payload TEXT
            )
        """)
        self.conn.commit()

    def save(self, metrics: dict[str, Any]) -> None:
        created_at = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(metrics)
        self.conn.execute(
            "INSERT INTO snapshots (created_at, payload) VALUES (?, ?)",
            (created_at, payload),
        )
        self.conn.commit()

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        cursor = self.conn.execute(
            "SELECT payload FROM snapshots ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = cursor.fetchall()
        results = [json.loads(row[0]) for row in reversed(rows)]
        return results

    def latest(self) -> dict[str, Any] | None:
        cursor = self.conn.execute(
            "SELECT payload FROM snapshots ORDER BY id DESC LIMIT 1"
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def close(self) -> None:
        self.conn.close()
