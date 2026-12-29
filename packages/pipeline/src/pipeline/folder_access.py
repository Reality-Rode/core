"""Core folder consent instructions and a request formatter. No filesystem authority."""

from __future__ import annotations

import json
import os
from pathlib import PurePath

from .redaction import redact_text


SCOPE = (
    "When a local folder outside current permissions blocks assigned work, stop that operation. "
    "Ask the user for read or write access to the smallest exact folder for this task only. Explain why. "
    "Wait for explicit user approval. Denial or silence keeps access blocked. "
    "Request fresh approval for a wider scope or another task. "
    "Never bypass host controls, role restrictions, assigned paths or secret protections."
)
INTERACTIVE_POLICY = (
    SCOPE + " Use the host permission prompt or ask in chat. Workers without a user channel must relay through the lead. "
    "Prepare a question with python -m pipeline.session_hook request-folder --session <id> "
    "using the same org and repo as admission and stdin JSON {\"folder\":\"<absolute path>\","
    "\"access\":\"read\",\"reason\":\"<purpose>\"}. Present the question to the user. "
    "The command grants nothing. Retry only within approved scope and effective host permissions."
)
MANAGED_POLICY = (
    SCOPE + " Relay through an allowed question route if available. Otherwise use request_folder "
    "to report the blocker to the operator in the dispatch response. Never submit a blocker as completed work. "
    "Do not access the host directly. Only use inputs and actions authorized by the controller."
)


def _fields(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate request field")
    return fields


def _text(value: object, limit: int) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()
            and value.strip() == value and redact_text(value) == value)


def _folder(value: object) -> str:
    # Lexical checks only. Even stat/resolve could contact a share before consent.
    invalid = "Provide one absolute local folder below the root without traversal or wildcards"
    if not _text(value, 4096) or value.startswith(("//", "\\\\")) or any(c in value for c in "*?[]"):
        raise ValueError(invalid)
    path = PurePath(value)
    parts = path.parts[1:]
    if not path.is_absolute() or not parts or ".." in parts:
        raise ValueError(invalid)
    if os.name == "nt":
        is_reserved = getattr(os.path, "isreserved", lambda part: PurePath(part).is_reserved())
        if (len(path.drive) != 2 or path.drive[1] != ":"
                or any(part.endswith((" ", ".")) or set(part).intersection(':<>|"') or is_reserved(part)
                       for part in parts)):
            raise ValueError(invalid)
    return str(path)


def prepare_request(raw: str) -> dict:
    """Build display data for the current interaction, never a reusable approval."""
    try:
        request = json.loads(raw, object_pairs_hook=_fields)
    except (ValueError, RecursionError):
        raise ValueError("Expected a JSON folder request") from None
    if not isinstance(request, dict) or request.keys() != {"folder", "access", "reason"}:
        raise ValueError("Expected only folder, access and reason")
    return folder_question(**request)


def folder_question(*, folder: str, access: str, reason: str) -> dict:
    folder = _folder(folder)
    if access not in ("read", "write") or not _text(reason, 400):
        raise ValueError("Choose read or write and provide a short, single-line reason without secrets")
    question = f"May I have {access} access for this task only?\nFolder: {folder}\nReason: {reason}"
    return {
        "ok": True, "status": "needs_user_approval", "granted": False,
        "question": question, "folder": folder, "access": access, "scope": "current_task",
        "next": "Show the user this request through the host permission prompt or chat. "
                "Stay blocked until the user explicitly approves and the host permits the operation.",
    }
