"""Wave 5 harness tests for http_mock and judges."""
from __future__ import annotations

import os

import pytest

from harness.http_mock import mock_http_server, fetch
from harness.judges import RecordedJudge, optional_live_judge, StubLLMJudge


def test_mock_http_server_routes():
    with mock_http_server() as base:
        status, body = fetch(base + "/ok")
        assert status == 200
        assert "status" in body and "ok" in body

        status, _ = fetch(base + "/limited")
        assert status == 429

        status, body = fetch(base + "/drift")
        assert status == 200
        assert "unexpected" in body
        assert "status" not in body


def test_recorded_judge():
    judge = RecordedJudge({"t": 0.7})
    result = judge.judge("t", "x", "c")
    assert result == (0.7, "recorded")


def test_optional_live_judge_is_stub():
    # ensure env unset for this test
    os.environ.pop("REALITYRODE_LIVE_JUDGE", None)
    os.environ.pop("OPENAI_API_KEY", None)
    j = optional_live_judge()
    assert isinstance(j, StubLLMJudge) or type(j).__name__ == "StubLLMJudge"
