"""Trace the commits of a Studio session's step to the sessions that made them.

Git keeps a log of how each checkout reached its commits. A commit counts as made by a session if that log shows
it being made in the session's folder during its step. That is a record of where work happened, not proof of who
did it. Nothing here changes whether a record passes.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from .git_enforcement import _GitInspectionError, _run_git
from .orgs import _git_directory_pointer
from .redaction import redact_text

_MOST = 20_000  # Commits looked at in one step.
_KEPT = 2_000  # Commits remembered for one session.
_NAMED = 20
_BATCH = 300  # Commits named in one Git command. Windows limits its length.
_ENTRY = re.compile(r"([0-9a-f]{40,64}) ([0-9a-f]{40,64}) [^\t]*(?:\t(.*))?")


def _log_path(root: Path) -> Path | None:
    marker = root / ".git"
    folder = marker if marker.is_dir() else _git_directory_pointer(marker, "gitdir: ")
    return None if folder is None else folder / "logs" / "HEAD"


def start(state: dict[str, Any], root: Path) -> None:
    """Remember where the folder's log ends when a step begins."""
    state.pop("head_log", None)
    try:
        if path := _log_path(root):
            state["head_log"] = path.stat().st_size
    except OSError:
        pass


def _entries(state: dict[str, Any], root: Path, before: str, head: str) -> list[tuple[str, str]] | None:
    """Return the commit and message of each move since the step began, or None if the log can't show them all."""
    offset, path = state.get("head_log"), _log_path(root)
    if type(offset) is not int or path is None:
        return None
    try:
        with path.open("rb") as file:
            file.seek(offset)
            lines = file.read().decode("utf-8", "replace").split("\n")
    except OSError:
        return None
    found = [_ENTRY.fullmatch(line) for line in lines if line]
    # Git rewrites the log when it drops old entries. The moves then no longer lead from one commit to the other.
    if not found or not all(found) or found[0][1] != before or found[-1][2] != head:
        return None
    return [(entry[2], entry[3] or "") for entry in found]


def _kind(message: str) -> str:
    """Tell a new commit from a copy of another one, and from a move to an existing commit."""
    action, _, detail = message.partition(": ")
    verb = action.split(" ", 1)[0]
    if action == "cherry-pick" and detail == "fast-forward":
        return "moved"
    if verb in ("cherry-pick", "am") or action == "commit (cherry-pick)":
        return "copied"
    if verb in ("commit", "revert"):
        return "made"
    if verb in ("rebase", "pull") and (step := re.search(r"\((\w+)\)$", action)):
        return "moved" if step[1] in ("start", "finish", "abort", "reset") else "copied"
    if verb in ("merge", "pull") and detail.startswith(("Merge made by", "In-index merge")):
        return "made"
    return "moved"


def _read(root: Path, *args: str) -> str | None:
    try:
        result = _run_git(root, list(args), passive=True)
    except _GitInspectionError:
        return None
    return None if result is None or result.returncode else result.stdout


def _makers(data: Path, shas: set[str]) -> dict[str, list[dict[str, Any]]]:
    """Find the sessions of this organization that made these commits."""
    found: dict[str, list[dict[str, Any]]] = {}
    for path in sorted((data / "role-sessions").glob("*.json")):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            maker = {"session_id": str(state["session_id"]), "role_id": state.get("role_id")}
            for sha in shas.intersection(state.get("commits_made") or []):
                found.setdefault(sha, []).append(maker)
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            continue  # Another process may be replacing the file.
    return found


def _authorship(root: Path, shas: list[str]) -> dict[str, str]:
    """Return who wrote each commit and when. Git keeps both when it copies a commit."""
    found: dict[str, str] = {}
    for first in range(0, len(shas), _BATCH):
        log = _read(root, "log", "--ignore-missing", "--no-walk=unsorted", "--no-show-signature", "--format=%H %at %ae",
                    *shas[first:first + _BATCH])
        found.update(line.split(" ", 1) for line in (log or "").splitlines())
    return found


def _subject(root: Path, sha: str) -> str:
    # Read one at a time, so that a subject in another encoding affects only itself.
    return redact_text((_read(root, "log", "-1", "--no-show-signature", "--format=%s", sha) or "").strip())[:120]


def inspect(data: Path, state: dict[str, Any], root: Path, head: str) -> dict[str, Any] | None:
    """Describe the commits since the step began, and remember the ones made here on the session."""
    before = (state.get("git_baseline") or {}).get("head_sha")
    if not before or before == head:
        return None
    entries = _entries(state, root, before, head)
    listed = _read(root, "rev-list", f"--max-count={_MOST + 1}", f"{before}..{head}")
    if entries is None or listed is None:
        return {"unavailable": True}
    present = listed.split()
    more, present = len(present) > _MOST, present[:_MOST]
    if not present:
        return None  # The folder only went back to an older commit.
    kinds: dict[str, set[str]] = {}
    for sha, message in entries:
        kinds.setdefault(sha, set()).add(_kind(message))
    made = {sha for sha, kind in kinds.items() if "made" in kind}
    copied = [sha for sha in present if "copied" in kinds.get(sha, ()) and sha not in made]
    if copied:
        # A rebase copies the session's own commits too. Those are not news.
        own = [*made, *(state.get("commits_made") or [])[-200:]]
        written = _authorship(root, [*own, *copied][:3_000])
        mine = {written[sha] for sha in own if sha in written}
        copied = [sha for sha in copied if written.get(sha) not in mine]
    kept = state.get("commits_made") or []
    here = [sha for sha in reversed(present) if kinds.get(sha, set()) & {"made", "copied"}]
    if here:
        state["commits_made"] = [*kept, *(sha for sha in here if sha not in kept)][-_KEPT:]
    imported = [sha for sha in present if sha not in here]
    # Commits from an earlier step of this session are only in its unsaved state.
    makers = _makers(data, set(imported)) if imported else {}
    unknown = [*copied, *(sha for sha in imported if sha not in makers and sha not in kept)]
    sessions: dict[str, dict[str, Any]] = {}
    for sha in imported:
        for maker in makers.get(sha, []):
            sessions.setdefault(maker["session_id"], {**maker, "commits": 0})["commits"] += 1
    return {
        "made": len(here) - len(copied), "copied": len(copied), "imported": len(imported),
        "from_sessions": list(sessions.values())[:_NAMED], "without_session": len(unknown),
        "without_session_commits": [{"commit": sha, "subject": _subject(root, sha)} for sha in unknown[:_NAMED]],
        **({"more": True} if more else {}),
    }


def note(found: dict[str, Any] | None) -> str | None:
    """Say what the owner should know, or nothing if every commit has a session."""
    if not found:
        return None
    if found.get("unavailable"):
        return "Could not tell which commits other sessions made, because Git's log for this step is incomplete"
    if not (count := found["without_session"]):
        return None
    named = ", ".join(item["commit"][:10] for item in found["without_session_commits"][:5])
    return (f"{'At least ' if found.get('more') else ''}{count} commit{'s' if count > 1 else ''} could not be traced to a "
            f"session: {named}{', ...' if count > 5 else ''}")
