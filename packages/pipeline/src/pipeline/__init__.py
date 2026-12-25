"""End-to-end offline pipeline: knowledge consult -> harness run -> metrics."""

from __future__ import annotations

__all__ = ["find_knowledge_dir", "knowledge_agent", "run_flow"]


def __getattr__(name: str):
    if name in __all__:
        from . import flow

        return getattr(flow, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
