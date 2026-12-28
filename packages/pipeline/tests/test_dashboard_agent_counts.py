from pipeline.dashboard_export import build_agents


def _row(source, passed=True, *, agent="role-reviewer", timestamp=None):
    return {"source": source, "task_id": "Artificial private task", "agent_id": agent,
            "passed": passed, "timestamp": timestamp, "score": float(passed)}


def test_role_counts_use_only_the_eligible_source_and_latest_valid_live_time():
    rows = [
        _row("live_run", timestamp="2026-12-27T23:00:00Z"),
        _row("live_run", False, timestamp="2026-12-27T20:00:00-05:00"),
        _row("role_check"),
        _row("role_check"),
        _row("role_check"),
        _row("completion", timestamp="2026-12-30T00:00:00Z"),
        _row("studio", False),
        _row("unknown", False),
        _row("role_check", agent="policy-assigned-paths"),
    ]
    result = build_agents(rows, [rows[0], rows[1], rows[5]])
    role, policy = result
    assert role["id"] == role["name"] == "role-reviewer"
    assert role["display_title"] == "Code reviewer"
    assert role["live_counts"] == {"passed": 1, "total": 2}
    assert role["practice_counts"] == {"passed": 3, "total": 3}
    assert role["latest_live_status"] == "failed"
    assert role["latest_live_at"] == "2026-12-28T01:00:00+00:00"
    assert role["latest_live_title"] == "Recorded run"
    assert role["status"] == "passed"
    assert role["n"] == 8
    assert role["verified_success_rate"] == 5 / 8
    assert policy["live_counts"] == {"passed": 0, "total": 0}
    assert policy["practice_counts"] == {"passed": 1, "total": 1}
    assert "latest_live_at" not in policy


def test_legacy_sources_are_not_inferred_and_invalid_dates_are_not_latest():
    legacy = _row("unknown")
    legacy.pop("source")
    with_legacy = build_agents([legacy], [legacy])[0]
    assert "live_counts" not in with_legacy
    assert "practice_counts" not in with_legacy
    assert with_legacy["n"] == 1
    assert with_legacy["verified_success_rate"] == 1.0

    bad_time = build_agents([_row("live_run", timestamp="2026-02-30T00:00:00Z")], [])[0]
    assert bad_time["live_counts"] == {"passed": 1, "total": 1}
    assert "latest_live_at" not in bad_time
