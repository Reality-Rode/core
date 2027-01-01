"""Read a role assignment from the user's opening sentence."""
from __future__ import annotations

from difflib import SequenceMatcher
import re

from .edit_requests import _LEAD, first_line

_GIVE = re.compile(
    r"^(?:please +)?(?:(?:can|could|would) you +)?(?:please +)?"
    r"(?:(?:start (?:this|the) session as|you are|you're|be|act as|switch to|i want you as|(?P<use>use)) +)"
    r"(?:(?:the|a|an) +)?"
)
_ADDRESS = re.compile(r"^(?:please +)?([\w -]{2,70})\s*[:,]\s*(.*)$")
_REQUEST = re.compile(
    r"(?:please|can|could|would|do|list|show|draft|check|review|fix|create|write|tell|make|help|plan|"
    r"implement|start|confirm|edit|inspect|update|give|design|build|take|explain|what|how|run|prepare|"
    r"add|propose|look|verify|test|read|summarize|set|find|audit|analyze|describe|report|assess)\b"
)
_END = re.compile(r"[.,:;!?]| +(?:and|then|for|to|please|now|in this)\b")


def next_task(key: str, state: dict, limits: dict, role: str) -> dict | None:
    """Tickets and the built-in manager can only acquire a different role at admission."""
    from .manager_session import ROLE_ID

    if limits.get("studio_mode") == "ticket" or ROLE_ID in (role, limits.get("role_id")):
        number = state["tasks"] + 1
        return {"tasks": number, "harness_session": f"{key}-task-{number}", "turn": 0}
    return None


def addressed(text: str) -> bool:
    """A comma or colon may introduce a request about a subject instead of a role."""
    line = first_line(text).lower()
    return bool(not _GIVE.match(line) and _ADDRESS.match(line))


def requested(text: str) -> str | None:
    line = " ".join(first_line(text).lower().replace("\u2019", "'").split())
    if lead := _LEAD.match(line):
        line = line[lead.end():]
    if match := _GIVE.match(line):
        name = _END.split(line[match.end():], 1)[0].strip()
        if match["use"] and not name.endswith(" role"):
            return None
        name = name.removesuffix(" role")
        if re.fullmatch(r"[\w -]{2,70}", name) and not re.search(r"\b(?:not|never|no|instead)\b", name):
            return name
    elif match := _ADDRESS.match(line):
        name = match[1].strip()
        if _REQUEST.match(match[2]) and not re.search(
                r"\b(?:log|output|assistant|system|example|user|tool|not|never|no|skip|instead)\b", name):
            return name
    return None


def _words(name: str) -> list[str]:
    words = re.findall(r"\w+", name.lower().removeprefix("role-").replace("_", " "))
    return ["organization" if word in ("organizational", "organisation", "organisational") else word
            for word in words]


def _near(left: str, right: str) -> bool:
    if left == right:
        return True
    if min(len(left), len(right)) < 4 or abs(len(left) - len(right)) > 1:
        return False
    if len(left) < len(right):
        left, right = right, left
    i = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), len(right))
    if len(left) != len(right):
        return left[i + 1:] == right[i:]
    return (left[i + 1:] == right[i + 1:]
            or left[i:i + 2] == right[i:i + 2][::-1] and left[i + 2:] == right[i + 2:])


def resolve(name: str, titles: dict[str, str], *, heading: bool = False) -> tuple[str | None, str | None]:
    """Prefer an exact ID or name. Never break a tie with routing scores."""
    if name in titles:
        return name, None
    words = _words(name)
    matches = set()
    exact = set()
    scores = {}
    for role, title in titles.items():
        for alias in (role, title):
            other = _words(alias)
            if words == other:
                exact.add(role)
            elif len(words) == len(other) and all(_near(a, b) for a, b in zip(words, other)):
                matches.add(role)
            score = SequenceMatcher(None, " ".join(words), " ".join(other)).ratio()
            scores[role] = max(scores.get(role, 0), score)
    choices = exact or matches
    if len(choices) == 1:
        return next(iter(choices)), None
    # An unknown heading like "Security review: check ..." can just name a topic.
    if heading and not choices:
        return None, None
    reason = "That role name is ambiguous" if choices else "No available role matches that name"
    closest = sorted(choices) or sorted(scores, key=scores.get, reverse=True)[:3]
    return None, f"{reason}. Closest roles are {', '.join(closest)}."
