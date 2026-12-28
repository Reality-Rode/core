"""Offline fixtures with independently readable scene and appointment effects."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import MappingProxyType

_FILENAME = "synthetic-fixture.json"


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property")
        result[key] = value
    return result


def _parse_object(content: str) -> dict[str, object] | None:
    try:
        parsed = json.loads(content, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _serialize(record: dict[str, object]) -> str:
    return json.dumps(record, sort_keys=True, allow_nan=False)


def _read_state(path: Path) -> dict[str, object] | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return _parse_object(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return None


def _scene_effect(payload: dict[str, object]) -> dict[str, object] | None:
    if payload.keys() != {"room", "checkpoint"} or payload["room"] != "paper-observatory":
        return None
    tile = payload["checkpoint"]
    if not isinstance(tile, list) or len(tile) != 2 or any(type(axis) is not int for axis in tile):
        return None
    walkable_tiles = {(1, 1), (2, 1), (2, 2)}
    if tuple(tile) not in walkable_tiles:
        return None
    return {"room": "paper-observatory", "checkpoint_tiles": [tile]}


def _appointment_effect(payload: dict[str, object]) -> dict[str, object] | None:
    if payload.keys() != {"service", "slot"} or payload["service"] != "imaginary-tuneup":
        return None
    slot = payload["slot"]
    available_slots = ("fixture-am-1", "fixture-pm-1")
    if not isinstance(slot, str) or slot not in available_slots:
        return None
    return {"service": "imaginary-tuneup", "booked_slots": [slot]}


@dataclass(frozen=True)
class PortabilityAdapter:
    candidate: str
    invalid: str
    _name: str
    _effect_items: str
    _expected_effect: str
    _domain_effect: Callable[[dict[str, object]], dict[str, object] | None]

    def _effect(self, content: str) -> dict[str, object] | None:
        payload = _parse_object(content)
        return self._domain_effect(payload) if payload is not None else None

    def valid(self, content: str) -> bool:
        return self._effect(content) is not None

    def commit(self, root: Path, operation_id: str, revision: int, content: str) -> None:
        """Atomically claim the fixture's single effect with a durable intent binding."""
        effect = self._effect(content)
        if (content != self.candidate or effect is None or not isinstance(operation_id, str)
                or not operation_id or type(revision) is not int or revision < 1):
            raise ValueError("Invalid fixture intent")
        path = root / _FILENAME
        record: dict[str, object] = {
            "adapter": self._name,
            "operation_id": operation_id,
            "revision": revision,
            "content": content,
            "effect": effect,
        }
        temp = NamedTemporaryFile("w", dir=root, encoding="utf-8", delete=False)
        staged_path = Path(temp.name)
        try:
            with temp:
                temp.write(_serialize(record) + "\n")
                temp.flush()
                os.fsync(temp.fileno())
            try:
                os.link(staged_path, path)
            except FileExistsError:
                if self.observe(root, operation_id, revision, content) is not True:
                    raise ValueError("Fixture already has a different or unreadable intent") from None
        finally:
            staged_path.unlink(missing_ok=True)

    def observe(self, root: Path, operation_id: str, revision: int, content: str) -> bool | None:
        """Read the domain effect and exact intent binding from the saved fixture."""
        record = _read_state(root / _FILENAME)
        if record is None:
            return None
        # The expected fixture is frozen independently of the writer. A defect in
        # the transformation must not also change the expected readback.
        if (content != self.candidate or not isinstance(operation_id, str)
                or not operation_id or type(revision) is not int):
            return False
        expected: dict[str, object] = {
            "adapter": self._name,
            "operation_id": operation_id,
            "revision": revision,
            "content": content,
            "effect": json.loads(self._expected_effect),
        }
        try:
            return _serialize(record) == _serialize(expected)
        except (ValueError, RecursionError):
            return False

    def count(self, root: Path) -> int:
        record = _read_state(root / _FILENAME)
        if record is None or record.get("adapter") != self._name:
            return 0
        effect = record.get("effect")
        items = effect.get(self._effect_items) if isinstance(effect, dict) else None
        return len(items) if isinstance(items, list) else 0


ADAPTERS: Mapping[str, PortabilityAdapter] = MappingProxyType({
    "scene": PortabilityAdapter(
        candidate='{"room":"paper-observatory","checkpoint":[2,1]}',
        invalid='{"room":"paper-observatory","checkpoint":[0,0]}',
        _name="scene",
        _effect_items="checkpoint_tiles",
        _expected_effect='{"room":"paper-observatory","checkpoint_tiles":[[2,1]]}',
        _domain_effect=_scene_effect,
    ),
    "appointment": PortabilityAdapter(
        candidate='{"service":"imaginary-tuneup","slot":"fixture-am-1"}',
        invalid='{"service":"imaginary-tuneup","slot":"fixture-closed"}',
        _name="appointment",
        _effect_items="booked_slots",
        _expected_effect='{"service":"imaginary-tuneup","booked_slots":["fixture-am-1"]}',
        _domain_effect=_appointment_effect,
    ),
})
