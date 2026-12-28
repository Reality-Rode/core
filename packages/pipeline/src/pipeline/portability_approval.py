"""Approval checks for the portability harness's synthetic local inboxes."""

from __future__ import annotations

from datetime import datetime
from types import MappingProxyType

from .action_board import _apply


_DESTINATIONS = MappingProxyType({
    "scene": "portable-offline-inbox/scene",
    "appointment": "portable-offline-inbox/appointment",
    "non-code": "portable-offline-inbox/non-code",
})


def apply(state: dict, request: dict, subject: dict | None, now: datetime, *, scope_digest: str) -> dict:
    """Apply an offline approval command to a synthetic journal within its declared scope."""
    return _apply(state, request, subject, now, scope_digest=scope_digest, destinations=_DESTINATIONS)
