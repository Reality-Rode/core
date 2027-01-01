"""Which provider and model an owner wants for a role's work."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

PROVIDERS = ("anthropic", "google", "openai", "opencode", "openrouter", "xai")
ALIASES = {"codex": "openai", "claude": "anthropic", "claude-code": "anthropic", "grok": "xai", "grok-build": "xai"}
MAX_RULES = 8
MAX_REASON = 300
_FIELDS = {"use", "max_files", "require", "reason", "decided"}
_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._:-]*[A-Za-z0-9])?"
_MODEL = re.compile(rf"(?!.*---){_NAME}(?:/{_NAME})?(?:\[1m\])?")
_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
# Role agents need an effort that their application knows.
_NOT_OFFERED = {"anthropic": {"none", "minimal"}, "openai": {"max"}}


def split_choice(choice: str) -> tuple[str, str, str]:
    """Split `provider`, `provider/model` or `provider/model#effort`. The provider's other names become one."""
    name, _, rest = choice.strip().partition("/")
    model, _, effort = rest.partition("#")
    name = name.strip().lower()
    return ALIASES.get(name, name), model, effort


def _choice(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Write each provider preference as provider or provider/model")
    provider, model, effort = split_choice(value)
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider in provider_preferences: {value[:80]!r}. Use one of: {', '.join(PROVIDERS)}")
    if ("/" in value or "#" in value) and (len(model) > 128 or not _MODEL.fullmatch(model)) or (
            "#" in value and effort not in _EFFORTS - _NOT_OFFERED.get(provider, set())):
        raise ValueError(f"Badly formed model in provider_preferences: {value[:80]!r}. Write provider/model or provider/model#effort")
    return provider + (f"/{model}" if model else "") + (f"#{effort}" if effort else "")


def normalize(value: Any) -> list[dict[str, Any]]:
    """Check the `provider_preferences` of a role and return them in one form. The first rule that fits a job applies."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_RULES:
        raise ValueError(f"provider_preferences must be a list of at most {MAX_RULES} rules")
    rules: list[dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict) or raw.keys() - _FIELDS:
            raise ValueError(f"Each rule in provider_preferences can have only: {', '.join(sorted(_FIELDS))}")
        if rules and rules[-1]["max_files"] is None:
            raise ValueError("A rule without max_files fits every job, so it must be the last one in provider_preferences")
        use = raw.get("use")
        if not isinstance(use, list) or not use:
            raise ValueError("Each rule in provider_preferences needs a `use` list, with the preferred provider first")
        use = [_choice(item) for item in use]
        if len({split_choice(item)[0] for item in use}) != len(use):
            raise ValueError("Name each provider once in a provider_preferences rule")
        limit, require, reason, decided = (raw.get(key) for key in ("max_files", "require", "reason", "decided"))
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 100):
            raise ValueError("max_files in provider_preferences must be a whole number from 1 to 100")
        if limit is not None and rules and limit <= rules[-1]["max_files"]:
            raise ValueError("Order provider_preferences from the smallest max_files to the largest")
        if require not in (None, True, False) or type(require) is int:
            raise ValueError("require in provider_preferences must be true or false")
        if reason is not None and (not isinstance(reason, str) or len(reason) > MAX_REASON or not reason.isprintable()
                                   or "---" in reason):
            # Older installations read a role by splitting at `---`. They would lose every field after one, such as forbidden actions.
            raise ValueError(f"reason in provider_preferences must be one line of at most {MAX_REASON} characters, without ---")
        if decided is not None:
            try:
                decided = date.fromisoformat(str(decided)).isoformat()
            except ValueError:
                raise ValueError("decided in provider_preferences must be a date such as 2026-12-31") from None
        rules.append({"use": use, "max_files": limit, "require": bool(require), "reason": reason or None, "decided": decided})
    return rules
