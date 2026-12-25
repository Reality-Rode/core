"""Deterministic checkers and LLMJudge protocol + stub."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Protocol


class DeterministicChecker:
    """Schema, exact field, exception type checks."""

    @staticmethod
    def schema_check(result: Any, required_keys: list[str]) -> tuple[bool, str]:
        if not isinstance(result, dict):
            return False, "not a dict"
        missing = [k for k in required_keys if k not in result]
        if missing:
            return False, f"missing keys: {missing}"
        return True, "ok"

    @staticmethod
    def exact_field(result: Any, field: str, expected: Any) -> tuple[bool, str]:
        if not isinstance(result, dict) or result.get(field) != expected:
            return False, f"{field} != {expected}"
        return True, "ok"

    @staticmethod
    def exception_type(exc: Exception | None, expected_type: type[Exception]) -> tuple[bool, str]:
        if not isinstance(exc, expected_type):
            return False, f"expected {expected_type.__name__}"
        return True, "ok"


class LLMJudge(Protocol):
    """Interface for LLM judges (stub only; no paid API in tests)."""

    def judge(self, task: str, output: str, criteria: str) -> tuple[float, str]:
        ...


class StubLLMJudge:
    """Deterministic stub judge (configurable score for tests)."""

    def __init__(self, fixed_score: float = 0.9) -> None:
        self.fixed_score = fixed_score

    def judge(self, task: str, output: str, criteria: str) -> tuple[float, str]:
        score = self.fixed_score if output else 0.0
        reason = "stub: output present" if output else "stub: empty output"
        return score, reason


class RecordedJudge:
    """Judge that returns pre-recorded scores from a mapping."""

    def __init__(self, mapping: dict[str, float]) -> None:
        self.mapping = mapping

    def judge(self, task: str, output: str, criteria: str) -> tuple[float, str]:
        score = self.mapping.get(task, 0.0)
        return score, "recorded"


import os


def optional_live_judge() -> LLMJudge:
    """Return StubLLMJudge unless REALITYRODE_LIVE_JUDGE=1 and OPENAI_API_KEY set.
    If both set, return object whose judge raises RuntimeError unless explicitly called in test.
    """
    if os.environ.get("REALITYRODE_LIVE_JUDGE") == "1" and os.environ.get("OPENAI_API_KEY"):
        class _LiveGuard:
            def judge(self, task: str, output: str, criteria: str) -> tuple[float, str]:
                raise RuntimeError("live judge not called in tests")
        return _LiveGuard()
    return StubLLMJudge()