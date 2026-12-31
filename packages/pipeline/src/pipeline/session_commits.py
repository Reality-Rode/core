"""Show which commits arrived during a Studio session's step, and which of them no session made.

A commit counts as made by a session if it was created in the session's folder during its step. That is a record
of where work happened, not proof of who did it. Nothing here changes whether a record passes.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .git_enforcement import _GitInspectionError, _run_git
from .redaction import redact_text

_MOST = 500  # Commits looked at in one step.
_KEPT = 2_000  # Commits remembered for one session.
_NAMED = 20


def _read(root: Path, *args: str) -> str | None:
    try:
        result = _run_git(root, list(args), passive=True)
    except _GitInspectionError:
        return None
    return None if result is None or result.returncode else result.stdout


def _created_here(root: Path) -> dict[str, set[str]] | None:
    """Return what Git's own log of this folder did to reach each commit, or None without a log."""
    # Without a log of its own, Git silently shows the branch's, which every worktree adds to.
    place = _read(root, "rev-parse", "--git-path", "logs/HEAD")
    if not place or not (root / place.rstrip("\r\n")).is_file():
        return None
    log = _read(root, "reflog", "show", "--no-show-signature", "--format=%H%x00%gs", "HEAD")
    if not log:
        return None
    found: dict[str, set[str]] = {}
    for line in log.splitlines():
        sha, _, message = line.partition("\0")
        # Fast-forwarding to someone else's merge commit is not making one.
        action = "moved" if message.endswith("Fast-forward") else message.split(":", 1)[0].split(" ", 1)[0]
        found.setdefault(sha, set()).add(action)
    return found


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


def inspect(data: Path, state: dict[str, Any], root: Path, head: str) -> dict[str, Any] | None:
    """Describe the commits since the step began, and remember the ones made here on the session."""
    start = (state.get("git_baseline") or {}).get("head_sha")
    if not start or start == head:
        return None
    log = _read(root, "log", "--no-show-signature", "-z", f"--max-count={_MOST + 1}", "--format=%H%x1f%P%x1f%s", f"{start}..{head}")
    actions = _created_here(root)
    if log is None or actions is None:
        return {"unavailable": True}
    rows = [entry.split("\x1f", 2) for entry in log.split("\0") if entry]
    more, rows = len(rows) > _MOST, rows[:_MOST]
    made, imported = [], {}
    for sha, parents, subject in rows:
        done = actions.get(sha, set())
        if "commit" in done or " " in parents and done & {"merge", "pull"}:
            made.append(sha)
        else:
            imported[sha] = subject
    if made:
        kept = state.get("commits_made") or []
        state["commits_made"] = [*kept, *(sha for sha in reversed(made) if sha not in kept)][-_KEPT:]
    if not made and not imported:
        return None
    makers = _makers(data, set(imported)) if imported else {}
    # The session's own file is saved later, so look at its commits here too.
    unknown = [sha for sha in imported if sha not in makers and sha not in (state.get("commits_made") or [])]
    sessions: dict[str, dict[str, Any]] = {}
    for sha in imported:
        for maker in makers.get(sha, []):
            entry = sessions.setdefault(maker["session_id"], {**maker, "commits": 0})
            entry["commits"] += 1
    return {
        "made": len(made), "imported": len(imported), "from_sessions": list(sessions.values())[:_NAMED],
        "without_session": len(unknown),
        "without_session_commits": [{"commit": sha, "subject": redact_text(imported[sha])[:120]} for sha in unknown[:_NAMED]],
        **({"more": True} if more else {}),
    }


def note(found: dict[str, Any] | None) -> str | None:
    """Say what the owner should know, or nothing if every imported commit has a session."""
    if not found:
        return None
    if found.get("unavailable"):
        return "Could not tell which commits arrived from elsewhere during this step"
    count = found["without_session"]
    if not count:
        return None
    named = ", ".join(item["commit"][:10] for item in found["without_session_commits"][:5])
    return (f"{count} commit{'s' if count > 1 else ''} arrived from elsewhere with no session behind "
            f"{'them' if count > 1 else 'it'}: {named}{', ...' if count > 5 else ''}")
