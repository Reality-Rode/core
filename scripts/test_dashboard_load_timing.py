import json
from pathlib import Path

import pytest

import dashboard_load_timing as timing
from pipeline import live_catalog, usage


class Clock:
    def __init__(self):
        self.now = 0.0
        self.waits = []

    def read(self):
        self.now += 0.001
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


def _run(clock):
    return timing.run_baseline(session_counts=(1, 2), evidence_entries=(3,), clock=clock.read, sleep=clock.sleep)


def test_baseline_uses_real_projections_and_one_shared_return_wait(monkeypatch):
    clock = Clock()
    roots = set()
    original = timing.project_request

    def project(root, request):
        roots.add(root)
        return original(root, request)

    def unexpected_usage(*args, **kwargs):
        pytest.fail("The offline baseline entered the usage collection path")

    monkeypatch.setattr(timing, "project_request", project)
    monkeypatch.setattr(live_catalog, "_generated_at", lambda: timing.STAMP)
    monkeypatch.setattr(usage, "collect", unexpected_usage)
    report = _run(clock)

    assert clock.waits == [120]
    assert 120 <= report["return_wait_seconds"] < 120.01
    assert all(report["checks"].values())
    assert len(roots) == 4
    assert all(not root.exists() for root in roots)

    small_full, small_reduced, large_full, large_reduced = report["cases"]
    assert [case["sessions"] for case in report["cases"]] == [1, 1, 2, 2]
    assert small_full["records"]["min_bytes"] > small_reduced["records"]["max_bytes"]
    assert large_full["records"]["min_bytes"] > large_reduced["records"]["max_bytes"]
    workflow_sizes = [case["samples"]["workflow"]["first"]["raw_bytes"] for case in report["cases"]]
    assert workflow_sizes[0] == workflow_sizes[1] < workflow_sizes[2] == workflow_sizes[3]
    for case in report["cases"]:
        for measurements in case["samples"].values():
            assert list(measurements) == ["first", "repeat", "return"]
            assert measurements["return"]["seconds_since_repeat"] >= 120
            for sample in measurements.values():
                assert sample["elapsed_ms"] == pytest.approx(1)
                assert sample["raw_bytes"] > sample["gzip_bytes"] > 0

        export = case["samples"]["report_export"]["first"]
        assert {"metrics.json", "workflow.json", "traces.json", "evals.json"} <= export["files"].keys()
        assert "usage.json" not in export["files"]
        for key in ("raw_bytes", "gzip_bytes"):
            assert export[key] == sum(file[key] for file in export["files"].values())


def test_fixture_sizes_and_reduced_session_contents(tmp_path):
    full = timing._make_fixture(tmp_path / "full", 3, "full", timing.EVIDENCE_ENTRIES)
    reduced = timing._make_fixture(tmp_path / "reduced", 3, "reduced", timing.EVIDENCE_ENTRIES)
    for index in range(full.session_count):
        relative = Path("role-sessions") / f"{timing._session_id(index)}.json"
        path = full.data_dir / relative
        assert 1_000_000 <= path.stat().st_size <= 3_000_000
        record = json.loads(path.read_bytes())
        baseline = record.pop("git_baseline")
        passed = record.pop("studio_passed_snapshot")
        assert len(baseline["head_sha"]) == len(passed["head_sha"]) == 40
        assert baseline["dirty"].keys() == passed["index"].keys()
        assert baseline["dirty"] != passed["dirty"]
        assert record == json.loads((reduced.data_dir / relative).read_bytes())


def test_baseline_rejects_foreign_sessions_and_cleans_up(monkeypatch):
    roots = set()
    original = timing.project_request

    def project(root, request):
        roots.add(root)
        result = original(root, request)
        if request["kind"] == "workflow":
            result["sessions"][0]["session_id"] = "foreign"
        return result

    monkeypatch.setattr(timing, "project_request", project)
    with pytest.raises(ValueError, match="Unexpected session IDs"):
        _run(Clock())
    assert roots and all(not root.exists() for root in roots)


def test_baseline_rejects_fixture_modification(monkeypatch):
    original = timing.project_request

    def project(root, request):
        (root / "unexpected-write.txt").write_text("changed", encoding="utf-8")
        return original(root, request)

    monkeypatch.setattr(timing, "project_request", project)
    with pytest.raises(ValueError, match="Fixture files changed"):
        _run(Clock())
