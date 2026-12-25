import json
from pathlib import Path

import pytest

from metrics.store import MetricsStore


def test_store_init_creates_table(tmp_path: Path) -> None:
    db_path = tmp_path / "metrics.db"
    store = MetricsStore(db_path)
    store.init()
    cursor = store.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='snapshots'"
    )
    assert cursor.fetchone() is not None
    store.close()


def test_store_save_and_latest(tmp_path: Path) -> None:
    db_path = tmp_path / "metrics.db"
    store = MetricsStore(db_path)
    store.init()
    metrics = {"accuracy": 0.95, "loss": 0.05}
    store.save(metrics)
    latest = store.latest()
    assert latest == metrics
    store.close()


def test_store_history_newest_last(tmp_path: Path) -> None:
    db_path = tmp_path / "metrics.db"
    store = MetricsStore(db_path)
    store.init()
    m1 = {"step": 1}
    m2 = {"step": 2}
    m3 = {"step": 3}
    store.save(m1)
    store.save(m2)
    store.save(m3)
    hist = store.history(limit=10)
    assert len(hist) == 3
    assert hist[0] == m1
    assert hist[-1] == m3
    store.close()


def test_store_history_limit(tmp_path: Path) -> None:
    db_path = tmp_path / "metrics.db"
    store = MetricsStore(db_path)
    store.init()
    for i in range(5):
        store.save({"i": i})
    hist = store.history(limit=2)
    assert len(hist) == 2
    assert hist[0]["i"] == 3
    assert hist[1]["i"] == 4
    store.close()


def test_store_latest_none_when_empty(tmp_path: Path) -> None:
    db_path = tmp_path / "metrics.db"
    store = MetricsStore(db_path)
    store.init()
    assert store.latest() is None
    store.close()
