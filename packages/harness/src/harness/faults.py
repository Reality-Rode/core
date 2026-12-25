"""Fault injection library for eval harness.

Wrappers around agent callables to simulate production faults.
"""
from __future__ import annotations

import random
import time
from typing import Any, Callable


class FaultInjector:
    """Base for fault wrappers."""

    def __call__(self, fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
        return fn


class TimeoutFault(FaultInjector):
    """Simulate timeout by sleeping then raising."""

    def __init__(self, delay: float = 5.0, prob: float = 1.0) -> None:
        self.delay = delay
        self.prob = prob

    def __call__(self, fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if random.random() < self.prob:
                time.sleep(self.delay)
                raise TimeoutError("Simulated timeout")
            return fn(*args, **kwargs)
        return wrapper


class PartialResponseFault(FaultInjector):
    """Truncate or corrupt response."""

    def __init__(self, truncate_ratio: float = 0.5, prob: float = 1.0) -> None:
        self.ratio = truncate_ratio
        self.prob = prob

    def __call__(self, fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = fn(*args, **kwargs)
            if random.random() < self.prob:
                if isinstance(result, str):
                    cut = int(len(result) * self.ratio)
                    return result[:cut] + "... [PARTIAL]"
                if isinstance(result, dict) and "val" in result and isinstance(result["val"], str):
                    val = result["val"]
                    cut = int(len(val) * self.ratio)
                    result = dict(result)
                    result["val"] = val[:cut] + "... [PARTIAL]"
            return result
        return wrapper


class SchemaDriftFault(FaultInjector):
    """Return dict missing expected keys or with wrong types."""

    def __init__(self, prob: float = 1.0) -> None:
        self.prob = prob

    def __call__(self, fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = fn(*args, **kwargs)
            if random.random() < self.prob and isinstance(result, dict):
                result = {k: v for k, v in list(result.items())[:1]}  # drop keys
                result["unexpected"] = "drift"
            return result
        return wrapper


class RateLimitFault(FaultInjector):
    """Raise rate limit error."""

    def __init__(self, prob: float = 1.0) -> None:
        self.prob = prob

    def __call__(self, fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if random.random() < self.prob:
                raise RuntimeError("Rate limit exceeded (simulated)")
            return fn(*args, **kwargs)
        return wrapper


class ToolUnavailableFault(FaultInjector):
    """Simulate tool call failure."""

    def __init__(self, prob: float = 1.0) -> None:
        self.prob = prob

    def __call__(self, fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if random.random() < self.prob:
                raise ConnectionError("Tool unavailable (simulated)")
            return fn(*args, **kwargs)
        return wrapper


def apply_faults(fn: Callable, faults: list[FaultInjector]) -> Callable:
    """Compose faults around fn (outermost first)."""
    wrapped = fn
    for f in reversed(faults):
        wrapped = f(wrapped)
    return wrapped