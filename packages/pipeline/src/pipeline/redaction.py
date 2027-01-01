"""Linear-time secret redaction helpers for telemetry, traces, evals, and harvest."""

from __future__ import annotations

import re
from typing import Any

_PEM_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----")
_PEM_END_RE = re.compile(r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----")

_BEARER_RE = re.compile(
    r"\b(Bearer[ \t]+)[A-Za-z0-9._~+/=-]{8,}",
    re.IGNORECASE,
)

_PROVIDER_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-[A-Za-z0-9_-]{16,}"
    r"|xai-[A-Za-z0-9_-]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r")(?![A-Za-z0-9_-])"
)

_ENV_ASSIGN_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])"
    r"([A-Za-z0-9_.-]{0,64}(?:SECRET|TOKEN|API_KEY|PASSWORD|PASSWD|PRIVATE_KEY|ACCESS_KEY|AUTH_KEY|CLIENT_SECRET)[A-Za-z0-9_.-]{0,32})"
    r"([\x22']?[ \t]*[:=]\s*)"
    r"([\x22']?)"
    r"([^\s\x22',;\]})]{4,})"
    r"(\3)"
)

_PLACEHOLDER_VALUES = {
    "redacted",
    "[redacted]",
    "<redacted>",
    "[redacted_pem_key]",
    "none",
    "null",
    "true",
    "false",
    "placeholder",
    "changeme",
    "example",
}


def _redact_pem_blocks(text: str) -> str:
    """Redact PEM private key blocks in guaranteed O(n) time."""
    if "PRIVATE KEY-----" not in text:
        return text
    out: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m_start = _PEM_BEGIN_RE.search(text, pos)
        if not m_start:
            out.append(text[pos:])
            break
        out.append(text[pos : m_start.start()])
        m_end = _PEM_END_RE.search(text, m_start.end())
        if not m_end:
            out.append("[REDACTED_PEM_KEY]")
            break
        out.append("[REDACTED_PEM_KEY]")
        pos = m_end.end()
    return "".join(out)


def _env_repl(match: re.Match[str]) -> str:
    key, sep, quote, val, end_quote = match.groups()
    low = val.strip().lower()
    if low in _PLACEHOLDER_VALUES or set(val) <= {"*", ".", "x", "X"}:
        return match.group(0)
    # Knowledge doc ids such as policy-secrets: are labels, not secret assignments.
    if key.lower().startswith("policy-") and sep.strip() == ":" and not quote:
        return match.group(0)
    return f"{key}{sep}{quote}[REDACTED]{end_quote}"


def redact_text(text: str) -> str:
    """Redact PEM keys, Bearer tokens, provider keys, and .env-style secret assignments."""
    if not text:
        return text
    s = _redact_pem_blocks(text)
    s = _BEARER_RE.sub(r"\1[REDACTED]", s)
    s = _PROVIDER_KEY_RE.sub("[REDACTED]", s)
    s = re.sub(r"(://[^/\s:@]+:)[^/\s@]+@", r"\1[REDACTED]@", s)
    s = _ENV_ASSIGN_RE.sub(_env_repl, s)
    return s


def redact_obj(obj: Any) -> Any:
    """Recursively redact strings inside dicts, lists, and tuples; preserve primitives."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, list):
        return [redact_obj(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(redact_obj(item) for item in obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    return obj
