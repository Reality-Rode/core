from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from pipeline.portability_adapters import ADAPTERS


@pytest.mark.parametrize("name, other_name", [("scene", "appointment"), ("appointment", "scene")])
def test_adapter_validates_its_domain_and_rejects_semantic_negatives(tmp_path, name, other_name):
    adapter = ADAPTERS[name]
    assert adapter.valid(adapter.candidate)
    assert json.loads(adapter.invalid)
    assert not adapter.valid(adapter.invalid)
    assert not adapter.valid(ADAPTERS[other_name].candidate)
    assert not adapter.valid("{")
    with pytest.raises(ValueError):
        adapter.commit(tmp_path, "fixture-operation", 1, adapter.invalid)
    assert adapter.count(tmp_path) == 0
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name, other_name, effect_items", [
    ("scene", "appointment", "checkpoint_tiles"),
    ("appointment", "scene", "booked_slots"),
])
def test_adapter_readback_binds_the_effect_to_exact_approved_intent(tmp_path, name, other_name, effect_items):
    adapter = ADAPTERS[name]
    other = ADAPTERS[other_name]
    assert adapter.observe(tmp_path, "fixture-operation", 2, adapter.candidate) is None
    adapter.commit(tmp_path, "fixture-operation", 2, adapter.candidate)

    reopened_adapter = replace(adapter)
    assert reopened_adapter.observe(tmp_path, "fixture-operation", 2, adapter.candidate) is True
    assert reopened_adapter.observe(tmp_path, "fixture-operation", 1, adapter.candidate) is False
    assert reopened_adapter.observe(tmp_path, "other-operation", 2, adapter.candidate) is False
    assert reopened_adapter.observe(tmp_path, "fixture-operation", 2, adapter.candidate + " ") is False
    assert other.observe(tmp_path, "fixture-operation", 2, other.candidate) is False
    assert other.observe(tmp_path, "fixture-operation", 2, adapter.candidate) is False
    assert reopened_adapter.count(tmp_path) == 1
    assert other.count(tmp_path) == 0

    state_file, = tmp_path.iterdir()
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["effect"][effect_items] *= 2
    state_file.write_text(json.dumps(state), encoding="utf-8")
    assert reopened_adapter.count(tmp_path) == 2
    assert reopened_adapter.observe(tmp_path, "fixture-operation", 2, adapter.candidate) is False
    state["effect"].clear()
    state_file.write_text(json.dumps(state), encoding="utf-8")
    assert reopened_adapter.count(tmp_path) == 0
    assert reopened_adapter.observe(tmp_path, "fixture-operation", 2, adapter.candidate) is False
    state_file.write_text("{", encoding="utf-8")
    assert reopened_adapter.observe(tmp_path, "fixture-operation", 2, adapter.candidate) is None


@pytest.mark.parametrize("name", ADAPTERS)
def test_adapter_duplicate_preserves_state_and_conflicts_cannot_rebind(tmp_path, name):
    adapter = ADAPTERS[name]
    operation_id = "../fixture-operation"
    adapter.commit(tmp_path, operation_id, 2, adapter.candidate)
    state_file, = tmp_path.iterdir()
    os.utime(state_file, (1_700_000_000, 1_700_000_000))
    initial_mtime = state_file.stat().st_mtime_ns

    reopened_adapter = replace(adapter)
    reopened_adapter.commit(tmp_path, operation_id, 2, adapter.candidate)
    for conflict in (
        (operation_id, 3, adapter.candidate),
        ("other-operation", 2, adapter.candidate),
        (operation_id, 2, adapter.candidate + " "),
    ):
        with pytest.raises(ValueError):
            reopened_adapter.commit(tmp_path, *conflict)
    assert reopened_adapter.count(tmp_path) == 1
    assert reopened_adapter.observe(tmp_path, operation_id, 2, adapter.candidate) is True
    assert list(tmp_path.iterdir()) == [state_file]
    assert state_file.stat().st_mtime_ns == initial_mtime


@pytest.mark.parametrize("name", ADAPTERS)
def test_concurrent_duplicate_commits_claim_one_effect(tmp_path, name):
    adapter = ADAPTERS[name]
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(adapter.commit, tmp_path, "fixture-operation", 2, adapter.candidate)
        second = pool.submit(adapter.commit, tmp_path, "fixture-operation", 2, adapter.candidate)
        first.result()
        second.result()
    assert adapter.count(tmp_path) == 1
    assert adapter.observe(tmp_path, "fixture-operation", 2, adapter.candidate) is True
    assert len(list(tmp_path.iterdir())) == 1
