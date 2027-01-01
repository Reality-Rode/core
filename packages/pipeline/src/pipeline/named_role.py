"""Read a role assignment from the user's opening sentence."""
from __future__ import annotations

from difflib import SequenceMatcher
import re
from collections.abc import Iterable

from .edit_requests import _LEAD, first_line

_GIVE = re.compile(
    r"^(?:(?P<ask>can|could|would) (?:you|we) +)?(?:please +)?"
    r"(?:(?P<start>start|begin|open)(?: (?:(?:this|the|a) )?(?:new )?(?:session|chat))?(?: off)? as|"
    r"start with you as|(?:you are|you're)(?: now)?|you'll be|you should be|be|become|act like|act as|work as|"
    r"i (?:want|need) you (?:to be|as)|(?P<want>i want the)|make yourself|"
    r"(?P<switch>switch|change|go|move)(?: back)?(?: your role| you)? to(?: being)?|"
    r"(?:take(?: on)?|use) the role of|(?P<use>use)|(?P<as>as the)) +"
    r"(?:(?:the|a|an) +)?"
)
_ADDRESS = re.compile(r"^(?:please +)?([\w -]{2,70})\s*[:,]\s*(.*)$")
_REQUEST = re.compile(
    r"(?:please|can|could|would|do|draw|list|show|draft|check|review|fix|create|write|tell|make|help|plan|"
    r"implement|start|confirm|edit|inspect|update|give|design|build|take|explain|what|how|run|prepare|"
    r"add|propose|look|verify|test|read|summarize|set|find|audit|analyze|describe|report|assess)\b"
)
_END = re.compile(r"\.(?= |$)|[,:;!]| +(?:and|then|for|to|in this|instead of)\b")
_SUFFIX = re.compile(r"(?: (?:again|now|here|please|role))+$")


def next_task(key: str, state: dict, limits: dict, role: str) -> dict | None:
    """Studio sessions and the built-in manager can only acquire a different role at admission."""
    from .manager_session import ROLE_ID

    if limits.get("managed") or state.get("managed"):
        return None
    if limits.get("studio_project") or limits.get("studio_mode") or ROLE_ID in (role, limits.get("role_id")):
        number = state["tasks"] + 1
        return {"tasks": number, "harness_session": f"{key}-task-{number}", "turn": 0}
    return None


def _opening(text: str) -> str:
    line = first_line(text)
    original = next((raw for raw in text.splitlines() if raw.strip() == line), "")
    if original.startswith(("    ", "\t")):
        return ""
    line = " ".join(line.lower().replace("\u2019", "'").split())
    if lead := _LEAD.match(line):
        line = line[lead.end():]
    return line


def addressed(text: str) -> bool:
    line = _opening(text)
    return bool(not _GIVE.match(line) and _ADDRESS.match(line))


def requested(text: str) -> str | None:
    request = _request(_opening(text))
    return request[0] if request else None


def _request(line: str, titles: Iterable[str] = ()) -> tuple[str, str, bool] | None:
    """Return the candidate, the opening form and whether it explicitly names a chat role."""
    if match := _GIVE.match(line):
        rest = line[match.end():]
        if match["ask"] or match["start"]:
            rest = rest.removesuffix("?")
        # A conjunction within a title can precede the conjunction introducing the task.
        start = max((len(title) for title in titles if rest.startswith(title.lower())), default=0)
        end = _END.search(rest, start)
        name = rest[:end.start()] if end else rest
        if match["want"]:
            if end and end[0] == " to":
                tail = _END.split(rest[end.end():].strip(), 1)[0]
                if tail not in ("be", "be back"):
                    return None
            name = name.removesuffix(" back")
        suffix = _SUFFIX.search(name)
        explicit = " role " in match[0] or bool(suffix and "role" in suffix[0])
        if not explicit and (match["use"] or match["as"] and "," not in rest):
            return None
        name = _SUFFIX.sub("", name).strip()
        if re.fullmatch(r"[\w -]{2,70}", name) and not re.search(r"\b(?:not|never|no|instead)\b", name):
            return name, match.lastgroup or "give", explicit
    elif match := re.fullmatch(r"([\w -]{2,70}) role please[.!]?", line):
        return match[1], "give", True
    elif match := _ADDRESS.match(line):
        name = match[1].strip()
        if _REQUEST.match(match[2]) and not re.search(
                r"\b(?:log|output|assistant|system|example|user|agent|tool|not|never|no|skip|instead)\b", name):
            return name, "address", False
    return None


def mentions(task: str, phrase: str) -> bool:
    """A title can name the worker in a request or describe a thing like a producer screen."""
    if task == phrase or task.startswith("assign " + phrase):
        return True
    match = re.match(r"(?:have|ask) (?:the )?" + re.escape(phrase) + r" (?:to )?", task)
    return bool(match and _REQUEST.match(task[match.end():]))


def assignment(text: str, titles: dict[str, str]) -> tuple[str | None, str | None]:
    line = _opening(text)
    parts = re.split(r"(?:, | and )(?=(?:actually )?(?:be |act as |become |switch to ))", line)
    choices = set()
    for i, part in enumerate(parts):
        if i and part.startswith("actually "):
            choices.clear()
            part = part.removeprefix("actually ")
        request = _request(part, titles.values())
        if not request:
            break
        name, form, explicit = request
        role, problem = resolve(name, titles, heading=form == "address", explicit=explicit, form=form)
        if problem:
            return None, problem
        if role:
            choices.add(role)
    if len(choices) > 1:
        return None, f"Which role do you want? {', '.join(sorted(choices))}."
    return next(iter(choices), None), None


_ORG = ("organization", "organizational", "organisation", "organisational")


def _words(name: str) -> list[str]:
    words = re.findall(r"\w+", name.lower().removeprefix("role-").replace("_", " "))
    return ["organization" if word == "org" or word in _ORG else word for word in words]


def _near(left: str, right: str, budget: int) -> bool:
    """Allow insertion, deletion, replacement and adjacent transposition."""
    if left == right:
        return True
    if not budget or abs(len(left) - len(right)) > budget:
        return False
    i = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), min(len(left), len(right)))
    a, b = left[i:], right[i:]
    return (_near(a[1:], b, budget - 1) or _near(a, b[1:], budget - 1)
            or _near(a[1:], b[1:], budget - 1)
            or a[:2] == b[:2][::-1] and _near(a[2:], b[2:], budget - 1))


def _fits(word: str, target: str, heading: bool) -> bool:
    if word == target:
        return True
    if min(len(word), len(target)) < (5 if heading else 4):
        return False
    return any(_near(word, alias, 2 if len(alias) >= 9 else 1)
               for alias in (_ORG if target == "organization" else (target,)))


def resolve(name: str, titles: dict[str, str], *, heading: bool = False,
            explicit: bool = False, form: str = "give") -> tuple[str | None, str | None]:
    """Prefer exact names. A shortening must preserve the order of whole title words."""
    if name in titles:
        return name, None
    words = _words(name)
    exact, matches, short = set(), set(), set()
    near_miss = False
    scores = {}
    for role, title in titles.items():
        for alias in (role, title):
            other = _words(alias)
            if words == other:
                exact.add(role)
            elif len(words) == len(other) and all(_fits(a, b, heading) for a, b in zip(words, other)):
                matches.add(role)
            elif alias == title and words and len(words) < len(other) and not heading and form != "want":
                if form == "switch" and words[-1] != other[-1] and not (
                    len(words) == 1 and re.fullmatch("[a-z]{2,4}", name) and name.upper() in title.split()
                ):
                    continue
                remaining = iter(other)
                if all(any(_fits(word, target, heading) for target in remaining) for word in words):
                    short.add(role)
            score = SequenceMatcher(None, " ".join(words), " ".join(other)).ratio()
            near_miss |= len(words) == len(other) and score >= 0.70
            scores[role] = max(scores.get(role, 0), score)
    choices = exact or matches | short
    if len(choices) == 1:
        return next(iter(choices)), None
    if not choices and not explicit and (heading or form in ("want", "switch") or not near_miss):
        return None, None
    reason = "That role name is ambiguous. Which do you want?" if choices else "No available role matches that name."
    closest = sorted(choices) or sorted(scores, key=scores.get, reverse=True)[:3]
    return None, f"{reason} Closest roles are {', '.join(closest)}."
