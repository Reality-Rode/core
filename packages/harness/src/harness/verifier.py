"""Outcome verifier: prefer system-of-record over model self-report."""
from __future__ import annotations

import json
from collections.abc import Callable, Collection
from copy import deepcopy
from pathlib import Path
from threading import Lock
from typing import Any


class SystemOfRecord:
    """In-memory SOR stub. Agents write side-effects here."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {}

    def record(self, key: str, value: Any) -> bool:
        self.state[key] = value
        return True

    def get(self, key: str) -> Any:
        return self.state.get(key)

    def read_state(self) -> dict[str, Any]:
        """Read current values from the backing store."""
        return self.state.copy()


class FileSystemOfRecord(SystemOfRecord):
    """JSON file SOR. Verifier and later runs share the same file."""

    def __init__(self, path: Path | str) -> None:
        super().__init__()
        self.path = Path(path)
        self._lock = Lock()
        self.state = self.read_state()

    def _read_file(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        except FileNotFoundError:
            return {}
        if not isinstance(raw, dict):
            raise ValueError(f"Expected an object in system of record: {self.path}")
        return raw

    def read_state(self) -> dict[str, Any]:
        with self._lock:
            return self._read_file()

    def record(self, key: str, value: Any) -> bool:
        with self._lock:
            state = self._read_file()
            state[key] = value
            encoded = json.dumps(state, indent=2)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(encoded, encoding="utf-8")
            self.state = state
            return True


class TrialSystemOfRecord(SystemOfRecord):
    """Worker view. Only the runner receives the function that seals the trial."""

    def __init__(self, read: Callable[[], dict[str, Any]], record: Callable[[str, Any], bool]) -> None:
        self._read = read
        self._record = record

    def record(self, key: str, value: Any) -> bool:
        return self._record(key, value)

    @property
    def state(self) -> dict[str, Any]:
        return deepcopy(self._read())

    def get(self, key: str) -> Any:
        return self.state.get(key)

    def read_state(self) -> dict[str, Any]:
        return self.state


def start_trial(
    store: SystemOfRecord, keys: Collection[str],
) -> tuple[TrialSystemOfRecord, Callable[[], dict[str, Any] | None]]:
    """Keep the witness outside the worker handle and reject writes after return."""
    lock = Lock()
    writes: dict[str, Any] = {}
    uncertain: set[str] = set()
    closed = False

    def record(key: str, value: Any) -> bool:
        with lock:
            if closed:
                raise RuntimeError("Trial already closed")
            snapshot = deepcopy(value)
            # A worker may catch a lost acknowledgement. Only a later acknowledged
            # write to the same key can resolve whether its final effect is known.
            if key in keys:
                uncertain.add(key)
            if store.record(key, deepcopy(snapshot)) is not True:
                raise RuntimeError("Backing store did not acknowledge the write")
            if key in keys:
                uncertain.discard(key)
                writes[key] = snapshot
            return True

    def finish() -> dict[str, Any] | None:
        nonlocal closed
        with lock:
            closed = True
            return None if uncertain else writes

    return TrialSystemOfRecord(lambda: store.read_state(), record), finish


def _same_value(actual: Any, expected: Any) -> bool:
    """Compare JSON values without treating booleans as numbers."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual is expected
    if isinstance(actual, dict) and isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            _same_value(actual[key], value) for key, value in expected.items()
        )
    if (isinstance(actual, list) and isinstance(expected, list)) or (
        isinstance(actual, tuple) and isinstance(expected, tuple)
    ):
        return len(actual) == len(expected) and all(
            _same_value(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


class OutcomeVerifier:
    """Verify against SOR (ground truth). Ignores model payload self-report."""

    def __init__(self, sor: SystemOfRecord | None = None) -> None:
        self.sor = sor or SystemOfRecord()

    def verify(self, expected: dict[str, Any]) -> tuple[bool, str]:
        """Compare expected side-effects to current SOR state."""
        if not expected:
            return True, "ok"
        return self._compare(expected, self.sor.read_state(), "missing from system of record")

    def verify_trial(
        self, expected: dict[str, Any], writes: dict[str, Any]
    ) -> tuple[bool, str]:
        """Require the expected values in this trial's writes and in readback."""
        ok, reason = self._compare(expected, writes, "not recorded in this trial")
        if not ok:
            return False, reason
        return self.verify(expected)

    @staticmethod
    def _compare(
        expected: dict[str, Any], actual: dict[str, Any], missing: str
    ) -> tuple[bool, str]:
        mismatches = []
        for k, v in expected.items():
            if k not in actual:
                mismatches.append(f"{k}: {missing}")
            elif not _same_value(actual[k], v):
                mismatches.append(f"{k}: expected {v}, got {actual[k]}")
        if mismatches:
            return False, "; ".join(mismatches)
        return True, "ok"
