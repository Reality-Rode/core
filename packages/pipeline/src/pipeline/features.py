"""Feature choices for manual sessions and their follow-up work."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import re

from .org_resolver import OrgPaths

# Records can be large and slow to open, and every chat start waits for this.
_READ_AT_ONCE = 64
_READERS = 8


def for_data(org: OrgPaths, data: Path) -> OrgPaths:
    return org if org.data_dir == data else replace(org, data_dir=data)


def _index(org):
    from . import project_board as board

    return board.Board(org).index(board._load_board(org.data_dir))


def _rows(index):
    reply = index["reply"]
    projects = {p["id"]: p["name"] for p in reply["projects"]}
    return [{"id": f["id"], "name": f["name"], "project": projects[f["project_id"]],
             "sessions": f["sessions"], "last_activity": f["last_activity"], "done": bool(f["done_at"])}
            for f in reply["features"]]


def listed(org: OrgPaths) -> list[dict]:
    return _rows(_index(org))


def of_sessions(org: OrgPaths) -> dict[str, dict]:
    index = _index(org)
    by_id = {f["id"]: {"id": f["id"], "name": f["name"]} for f in index["reply"]["features"]}
    return {r["sid"]: by_id[r["feature"]] for r in index["records"] if r["sid"] and r["feature"]}


def _key(name):
    return " ".join(name.split()).casefold()


def _words(name):
    return set(re.findall(r"\w+", name.casefold()))


class UnknownFeature(ValueError):
    def __init__(self, index, name):
        super().__init__("Unknown feature. Choose a listed feature or use --new-feature with a name.")
        words = _words(name)
        active = [row for row in _rows(index) if not row["done"]]
        active.sort(key=lambda row: not words.intersection(_words(row["name"])))
        self.features = active[:20]


def _resolve(org, value, new):
    from . import project_board as board

    name = board._name(value)
    if not name:
        raise ValueError("Give the feature a name.")
    key = _key(name)
    index = _index(org)
    rows = {f["id"]: f for f in index["reply"]["features"]}
    by_id, matches = {}, set()
    for fid, row in rows.items():
        for alias in (fid, *row["former"], *(f["id"] for f in row["merged"])):
            by_id[alias] = fid
        if any(_key(f["name"]) == key for f in [row, *row["merged"]]):
            matches.add(fid)
    for record in index["records"]:
        saved = record.get("saved_feature")
        if saved and saved["id"] in by_id and _key(saved["name"]) == key:
            matches.add(by_id[saved["id"]])
    if board._FEATURE_ID.fullmatch(key):
        if key not in by_id:
            raise ValueError("That feature ID is not on the board.")
        matches = {by_id[key]}
    if len(matches) > 1:
        raise ValueError("Several features have that name. Use the feature ID.")
    if not matches:
        if not new:
            raise UnknownFeature(index, name)
        return {"id": board._id("f-", "name:" + key), "name": name}, "new", by_id
    fid, = matches
    return {"id": fid, "name": board._name(rows[fid]["name"])}, "named", by_id


def resolve(org: OrgPaths, value: str, new: bool = False) -> dict:
    return _resolve(org, value, new)[0]


def _valid(value):
    if value:
        from .project_board import _saved_feature

        return _saved_feature(value)
    return None


def saved(state):
    return _valid(state.get("feature")) if state else None


def shown(state):
    return {"feature": feature} if (feature := saved(state)) else {}


def _entry(row):
    return (isinstance(row, list) and len(row) == 5 and type(row[0]) is int and type(row[1]) is int
            and (row[2] is None or isinstance(row[2], str)) and type(row[3]) in (int, float)
            and (row[4] is None or _valid(row[4]) is not None))


def _chat_entry(path, key, mtime):
    # Cache a negative result too, including damaged records until their signature changes.
    empty = [*key, None, 0, None]
    try:
        state = json.loads(Path(path).read_bytes())
    except (ValueError, RecursionError):
        return empty
    usage = state.get("claude_usage") if isinstance(state, dict) else None
    if not isinstance(usage, dict) or usage.get("agent") or not isinstance(usage.get("session"), str):
        return empty
    admitted = state.get("admitted_at")
    return [*key, usage["session"], admitted if type(admitted) in (float, int) else mtime, saved(state)]


def _chat(data, owner, write_cache):
    from .session_hook import _checkout_cache, _save_checkout_cache

    cache = data / ".session-features.cache"
    previous, current, unread = _checkout_cache(cache, _entry), {}, []
    try:
        with os.scandir(data / "role-sessions") as files:
            for file in files:
                try:
                    if not file.name.endswith(".json") or not file.is_file(follow_symlinks=False):
                        continue
                    info = file.stat(follow_symlinks=False)
                except OSError:
                    continue
                key = [info.st_mtime_ns, info.st_size]
                row = previous.get(file.name)
                if row is not None and row[:2] == key:
                    current[file.name] = row
                else:
                    unread.append((info.st_mtime_ns, file.name, file.path, key, info.st_mtime))
    except OSError:
        return None

    def read(item):
        try:
            return item[1], _chat_entry(*item[2:])
        except OSError:
            return None  # Another process may be replacing the file.

    # A chat's last session is among the newest records. Later admissions read the older ones.
    unread = sorted(unread, reverse=True)[:_READ_AT_ONCE]
    if unread:
        with ThreadPoolExecutor(_READERS) as pool:
            current.update(filter(None, pool.map(read, unread)))
    if write_cache and current != previous:
        _save_checkout_cache(cache, current)
    candidates = (r for r in current.values() if r[2] == owner and r[4])
    latest = max(candidates, key=lambda r: (r[3], r[0]), default=None)
    return latest[4] if latest else None


def _author(data, reviews):
    from .session_hook import _load_state

    return saved(_load_state(data, reviews)) if reviews else None


def _inherit(data_dir, claude_session, reviews, write_cache):
    if author := _author(data_dir, reviews):
        return author, "review"
    if claude_session:
        return _chat(data_dir, claude_session.partition("/")[0], write_cache), "chat"
    return None, None


def inherited(data_dir: Path, claude_session: str | None, reviews: str | None) -> dict | None:
    return _inherit(data_dir, claude_session, reviews, True)[0]


def admission(org, data, state, value, new, *, chat=None, reviews=None, check_only=False,
              root=None, org_id="default") -> dict:
    """Return fields for the reply. The caller saves only the feature itself."""
    try:
        if new and value is None:
            raise ValueError("--new-feature requires --feature")
        previous = saved(state)
        if value is not None:
            if org is None:
                from .org_context import resolve_org
                org = resolve_org(root, org_id)
            choice, source, ids = _resolve(for_data(org, data), value, new)

            def differs(other):
                return other and ids.get(other["id"], other["id"]) != choice["id"]

            if differs(_author(data, reviews)):
                raise ValueError("The review must use the author's feature.")
            if state and state.get("turn"):
                if not previous or differs(previous):
                    raise ValueError("Use a new session ID. Recorded turn costs cannot be split across features.")
                # A temporary board merge must not permanently reassign past turns.
                if previous["id"] != choice["id"]:
                    choice = previous
        elif state is not None:
            choice, source = previous, "session"
        else:
            choice, source = _inherit(data, chat, reviews, not check_only)
        return {"feature": choice, "feature_from": source} if choice else {}
    except UnknownFeature as exc:
        return {"ok": False, "error": str(exc), "features": exc.features}
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
