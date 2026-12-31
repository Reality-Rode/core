"""Recipes that a role owns, with every revision and the sessions that used each one.

A role writes and revises its own methods without approval. Its team and role come from the
admitted session, never from the request. Nothing here is ever updated or deleted, so later
scoring can rely on it. A method is reference text and grants no permission.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import uuid

from .org_resolver import confined_path
from .records_location import refuse_superseded
from .redaction import redact_text

FILENAME = "methods.sqlite3"
REQUEST_LIMIT = 32 * 1024
CARD_LIMIT = 1_000
MAX_STEPS = 12
MAX_METHODS = 20
RESULTS = ("passed", "failed", "skipped")
_ID = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?")
_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_TABLES = {
    "revision": "team TEXT, role TEXT, method TEXT, revision INTEGER, document TEXT NOT NULL, session TEXT NOT NULL, "
                "turn INTEGER NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL, "
                "PRIMARY KEY (team, role, method, revision)",
    "use": "id TEXT PRIMARY KEY, team TEXT NOT NULL, role TEXT NOT NULL, method TEXT NOT NULL, "
           "revision INTEGER NOT NULL, session TEXT NOT NULL, turn INTEGER NOT NULL, created_at TEXT NOT NULL",
    "step": "id INTEGER PRIMARY KEY, use TEXT NOT NULL, step TEXT NOT NULL, result TEXT NOT NULL, "
            "evidence TEXT NOT NULL, turn INTEGER NOT NULL, created_at TEXT NOT NULL",
}
_SCHEMA = "".join(
    f"CREATE TABLE IF NOT EXISTS {name} ({columns});\n" + "".join(
        f"CREATE TRIGGER IF NOT EXISTS {name}_no_{event} BEFORE {event} ON {name} "
        f"BEGIN SELECT RAISE(ABORT, 'Method records are permanent'); END;\n"
        for event in ("update", "delete"))
    for name, columns in _TABLES.items()
)
_FIELDS = {
    "list": set(),
    "read": {"method_id", "revision"},
    "history": {"method_id"},
    "create": {"method_id", "method"},
    "revise": {"method_id", "method", "expected_revision", "reason"},
    "use": {"method_id"},
    "step": {"step_id", "result", "evidence"},
    "guide": {"guide_id", "revision", "section_id", "page"},
}
_OPTIONAL = {"revision", "evidence", "page"}


@contextmanager
def _open(data: Path, *, write: bool = False):
    path = confined_path(data, FILENAME)
    if write:
        refuse_superseded(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, timeout=15)
    else:
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)
    with closing(db), db:
        db.row_factory = sqlite3.Row
        if write:
            db.executescript(_SCHEMA)
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def _exists(data: Path) -> bool:
    return confined_path(data, FILENAME).is_file()


def _scope(state: dict) -> tuple[str, str]:
    return state.get("team_id") or "", state["role_id"]


def _turn(state: dict) -> int:
    """The turn that the current work will be recorded as."""
    return int(state.get("turn", 0)) + 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Validation


def _text(value: object, name: str, limit: int, *, line: bool = False) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"{name} must be text")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{name} is longer than {limit} characters")
    if line and not value.isprintable():
        raise ValueError(f"{name} must be one line")
    if redact_text(value) != value:
        raise ValueError(f"{name} looks like it contains a credential")
    return value


def _id(value: object, name: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{name} must use lowercase letters, digits and hyphens")
    return value


def _number(value: object, name: str, minimum: int = 1) -> int:
    if type(value) is not int or not minimum <= value < 2**31:
        raise ValueError(f"{name} must be a whole number of at least {minimum}")
    return value


def _object(value: object, name: str, required: set[str], optional: set[str] = frozenset()) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    if missing := required - value.keys():
        raise ValueError(f"{name} needs {', '.join(sorted(missing))}")
    if unknown := value.keys() - required - optional:
        raise ValueError(f"{name} has unknown fields: {', '.join(sorted(map(str, unknown)))[:200]}")
    return value


def _list(value: object, name: str, limit: int) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"{name} must be a list of at most {limit}")
    return value


def _document(data: Path, state: dict, value: object) -> dict:
    value = _object(value, "method", {"title", "use_when", "steps"}, {"avoid_when", "traps"})
    document = {
        "title": _text(value["title"], "title", 80, line=True),
        "use_when": _text(value["use_when"], "use_when", 200, line=True),
        "steps": [],
        "traps": [],
    }
    if value.get("avoid_when") is not None:
        document["avoid_when"] = _text(value["avoid_when"], "avoid_when", 200, line=True)
    for raw in _list(value["steps"], "steps", MAX_STEPS):
        raw = _object(raw, "Each step", {"step_id", "title", "action", "check", "evidence"}, {"guides"})
        document["steps"].append({
            "step_id": _id(raw["step_id"], "step_id"),
            "title": _text(raw["title"], "Step title", 80, line=True),
            "action": _text(raw["action"], "Step action", 1_500),
            "check": _text(raw["check"], "Step check", 600),
            "evidence": _text(raw["evidence"], "Step evidence", 300),
            "guides": [_guide_link(data, state, link) for link in _list(raw.get("guides", []), "guides", 5)],
        })
    ids = [step["step_id"] for step in document["steps"]]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("A method needs at least one step, and each step_id must be different")
    returns = None
    for raw in _list(value.get("traps", []), "traps", 20):
        raw = _object(raw, "Each trap", {"text"}, {"review_request"})
        trap = {"text": _text(raw["text"], "Trap text", 300)}
        if raw.get("review_request") is not None:
            returns = _returns(data, state) if returns is None else returns
            if not isinstance(raw["review_request"], str) or raw["review_request"] not in returns:
                raise ValueError("A trap's review_request must be a review that returned this role's work")
            trap["review_request"] = raw["review_request"]
        document["traps"].append(trap)
    return document


def _returns(data: Path, state: dict) -> set[str]:
    from .review_events import load_reviews

    return {
        row["request_id"] for row in load_reviews(data, state.get("org_id", "default"))
        if row["decision"] == "return" and row["author_role"] == state["role_id"]
        and row["team_id"] == (state.get("team_id") or "default")
    }


def _library(data: Path, state: dict):
    if not state.get("team_id"):
        raise ValueError("Guides need a team directory")
    from .guide_library import GuideLibrary

    return GuideLibrary(data, state["team_id"])


def _guide_link(data: Path, state: dict, value: object) -> dict:
    """Pin the exact text, because a Guide can be republished after the method is written."""
    value = _object(value, "Each Guide link", {"guide_id", "revision", "section_id"})
    _library(data, state).cited_section(value["guide_id"], value["revision"], value["section_id"])
    return {key: value[key] for key in ("guide_id", "revision", "section_id")}


# Reading


def _latest(db, scope: tuple[str, str]) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT method, max(revision) AS revision, document FROM revision WHERE team=? AND role=? "
        "GROUP BY method ORDER BY method", scope,
    ).fetchall()


def _row(db, scope: tuple[str, str], method: str, revision: int | None = None) -> sqlite3.Row:
    row = db.execute(
        "SELECT * FROM revision WHERE team=? AND role=? AND method=? AND (? IS NULL OR revision=?) "
        "ORDER BY revision DESC LIMIT 1", (*scope, method, revision, revision),
    ).fetchone()
    if row is None:
        raise ValueError("This role has no such method or revision")
    return row


def _view(row: sqlite3.Row) -> dict:
    return {"method_id": row["method"], "revision": row["revision"], **json.loads(row["document"])}


def _summary(row: sqlite3.Row) -> dict:
    document = _view(row)
    return {**{key: document[key] for key in ("method_id", "revision", "title", "use_when", "avoid_when")
               if key in document}, "steps": len(document["steps"])}


def current(state: dict) -> dict | None:
    """The method this session chose for its present role."""
    return (state.get("methods_used") or {}).get(state.get("role_id"))


def _progress(db, use_id: str) -> dict[str, dict]:
    """The latest result of each step. Earlier results stay in the table."""
    return {row["step"]: {"result": row["result"], "evidence": row["evidence"], "turn": row["turn"]}
            for row in db.execute("SELECT * FROM step WHERE use=? ORDER BY id", (use_id,))}


def _unfinished(document: dict, progress: dict) -> list[dict]:
    return [step for step in document["steps"] if progress.get(step["step_id"], {}).get("result") not in ("passed", "skipped")]


def card(data: Path, state: dict) -> str:
    """A short section for the role pack. A role without methods gets nothing."""
    if (state.get("completed") or state.get("experiment_id") or not state.get("role_id")
            or not _SESSION.fullmatch(str(state.get("session_id") or ""))):
        return ""
    try:
        if not _exists(data):
            return ""
        with _open(data) as db:
            rows = _latest(db, _scope(state))
            if not rows:
                return ""
            head = (
                "\n\n## Methods\nThese are your role's own recipes. Policies and your assignment outrank them, "
                "and they grant no permissions.\n"
            )
            command = (
                f"python -B -m pipeline.session_hook method --session {state['session_id']} "
                f"--org {state.get('org_id', 'default')} --request-json -"
            )
            used = current(state)
            if used:
                document = _view(_row(db, _scope(state), used["method_id"], used["revision"]))
                left = _unfinished(document, _progress(db, used["use_id"]))
                following = f"Next is step {left[0]['step_id']}: {left[0]['title']}." if left else "Every step has a result."
                return (
                    f"{head}In use: {document['title']} ({used['method_id']}, revision {used['revision']}). {following}\n"
                    f"Run `{command}` with one JSON object on stdin. "
                    f'`{{"action":"read","method_id":"{used["method_id"]}","revision":{used["revision"]}}}` opens the steps. '
                    'After checking a step, send `{"action":"step","step_id":"...","result":"passed","evidence":"..."}`.'
                )
            tail = (
                f"Run `{command}` with one JSON object on stdin. If one fits this job, choose it before you start with "
                '`{"action":"use","method_id":"..."}`. It returns the steps.'
            )
            lines = []
            for index, row in enumerate(rows):
                item = _summary(row)
                line = f"- {item['method_id']}: {item['title']}. Use when: {item['use_when']}"
                line += f" Not when: {item['avoid_when']}\n" if "avoid_when" in item else "\n"
                more = f'- {len(rows) - index} more. Send `{{"action":"list"}}`.\n'
                if len(head) + len("".join(lines)) + len(line) + len(more) + len(tail) > CARD_LIMIT:
                    lines.append(more)
                    break
                lines.append(line)
            return head + "".join(lines) + tail
    except (ValueError, OSError, sqlite3.Error):
        # Optional advice must never stop the required role pack from being delivered.
        return ""


def note(data: Path, state: dict) -> str | None:
    """Name the steps that a recorded turn left without a result."""
    used = current(state)
    if not used:
        return None
    try:
        with _open(data) as db:
            document = _view(_row(db, _scope(state), used["method_id"], used["revision"]))
            left = _unfinished(document, _progress(db, used["use_id"]))
    except (ValueError, OSError, sqlite3.Error):
        return None
    if not left:
        return None
    return f"Method {used['method_id']} has no passed or skipped result for: {', '.join(step['step_id'] for step in left)}"


# Requests


def request(data: Path, state: dict, payload: dict) -> dict:
    """Serve one request. The caller holds the session lock and saves the state after `use`."""
    action = payload.get("action")
    if not isinstance(action, str) or action not in _FIELDS:
        raise ValueError(f"action must be one of {', '.join(_FIELDS)}")
    allowed = _FIELDS[action]
    _object(payload, "The request", {"action", *(allowed - _OPTIONAL)}, allowed & _OPTIONAL)
    if "method_id" in allowed:
        _id(payload["method_id"], "method_id")
    if payload.get("revision") is not None:
        _number(payload["revision"], "revision")
    return {"ok": True, **_ACTIONS[action](data, state, payload)}


def _list_methods(data: Path, state: dict, payload: dict) -> dict:
    if not _exists(data):
        return {"methods": []}
    with _open(data) as db:
        return {"methods": [_summary(row) for row in _latest(db, _scope(state))]}


def _read(data: Path, state: dict, payload: dict) -> dict:
    _require(data)
    with _open(data) as db:
        return {"method": _view(_row(db, _scope(state), payload["method_id"], payload.get("revision")))}


def _history(data: Path, state: dict, payload: dict) -> dict:
    _require(data)
    scope, method = _scope(state), payload["method_id"]
    with _open(data) as db:
        _row(db, scope, method)
        revisions = [
            {key: row[key] for key in ("revision", "session", "turn", "reason", "created_at")}
            for row in db.execute("SELECT * FROM revision WHERE team=? AND role=? AND method=? ORDER BY revision",
                                  (*scope, method))
        ]
        uses = [
            {**{key: row[key] for key in ("revision", "session", "turn", "created_at")}, "steps": _progress(db, row["id"])}
            for row in db.execute(
                "SELECT * FROM use WHERE team=? AND role=? AND method=? ORDER BY created_at DESC, id LIMIT 20",
                (*scope, method)).fetchall()
        ]
    return {"method_id": method, "revisions": revisions, "recent_uses": uses}


def _create(data: Path, state: dict, payload: dict) -> dict:
    document = _document(data, state, payload["method"])
    scope, method = _scope(state), payload["method_id"]
    with _open(data, write=True) as db:
        rows = {row["method"]: row for row in _latest(db, scope)}
        if method in rows:
            return _same(rows[method], document) or _refuse(
                f"{method} already exists at revision {rows[method]['revision']}. Read it, then use revise")
        if len(rows) >= MAX_METHODS:
            raise ValueError(f"A role can own at most {MAX_METHODS} methods")
        return _insert(db, state, method, 1, document, "Created")


def _revise(data: Path, state: dict, payload: dict) -> dict:
    expected = _number(payload["expected_revision"], "expected_revision")
    reason = _text(payload["reason"], "reason", 600)
    document = _document(data, state, payload["method"])
    _require(data)
    method = payload["method_id"]
    with _open(data, write=True) as db:
        row = _row(db, _scope(state), method)
        if same := _same(row, document):
            return same
        if row["revision"] != expected:
            raise ValueError(f"{method} is now at revision {row['revision']}. Read it again before revising")
        kept = {step["step_id"] for step in document["steps"]}
        removed = [step["step_id"] for step in json.loads(row["document"])["steps"] if step["step_id"] not in kept]
        if removed:
            raise ValueError(
                f"A revision cannot remove a step and its check yet: {', '.join(removed)}. "
                "Keep each step_id, and change or reorder the steps instead")
        return _insert(db, state, method, expected + 1, document, reason)


def _refuse(message: str):
    raise ValueError(message)


def _require(data: Path) -> None:
    if not _exists(data):
        raise ValueError("This role has no such method or revision")


def _same(row: sqlite3.Row, document: dict) -> dict | None:
    """Repeating a request that already succeeded changes nothing."""
    if json.loads(row["document"]) != document:
        return None
    return {"method_id": row["method"], "revision": row["revision"], "duplicate": True}


def _insert(db, state: dict, method: str, revision: int, document: dict, reason: str) -> dict:
    db.execute("INSERT INTO revision VALUES (?,?,?,?,?,?,?,?,?)", (
        *_scope(state), method, revision, json.dumps(document, ensure_ascii=False, sort_keys=True),
        state["session_id"], _turn(state), reason, _now(),
    ))
    return {"method_id": method, "revision": revision, "duplicate": False}


def _use(data: Path, state: dict, payload: dict) -> dict:
    _require(data)
    scope, used = _scope(state), current(state)
    with _open(data, write=True) as db:
        row = _row(db, scope, payload["method_id"])
        chosen = {"method_id": row["method"], "revision": row["revision"]}
        if not used or {key: used[key] for key in chosen} != chosen:
            used = {**chosen, "use_id": uuid.uuid4().hex}
            db.execute("INSERT INTO use VALUES (?,?,?,?,?,?,?,?)", (
                used["use_id"], *scope, row["method"], row["revision"], state["session_id"], _turn(state), _now()))
        method = _view(row)
    state.setdefault("methods_used", {})[state["role_id"]] = used
    return {"method": method, "use_id": used["use_id"],
            "note": "Policies and your assignment outrank this method, and it grants no permissions."}


def _step(data: Path, state: dict, payload: dict) -> dict:
    used = current(state)
    if not used:
        raise ValueError("Choose a method with use before saving a step")
    if payload["result"] not in RESULTS:
        raise ValueError(f"result must be one of {', '.join(RESULTS)}")
    if payload["result"] == "passed" and not payload.get("evidence"):
        raise ValueError("A passed step needs evidence, such as a file path or a measurement")
    evidence = _text(payload["evidence"], "evidence", 600) if payload.get("evidence") else ""
    with _open(data, write=True) as db:
        document = _view(_row(db, _scope(state), used["method_id"], used["revision"]))
        if payload["step_id"] not in [step["step_id"] for step in document["steps"]]:
            raise ValueError(f"{used['method_id']} has no such step")
        entry = {"result": payload["result"], "evidence": evidence, "turn": _turn(state)}
        progress = _progress(db, used["use_id"])
        if progress.get(payload["step_id"]) != entry:
            db.execute("INSERT INTO step (use, step, result, evidence, turn, created_at) VALUES (?,?,?,?,?,?)",
                       (used["use_id"], payload["step_id"], entry["result"], evidence, entry["turn"], _now()))
            progress[payload["step_id"]] = entry
    left = _unfinished(document, progress)
    return {"method_id": used["method_id"], "revision": used["revision"], "next_step": left[0] if left else None}


def _guide(data: Path, state: dict, payload: dict) -> dict:
    page = _number(payload.get("page", 0), "page", 0)
    return {"section": _library(data, state).cited_section(
        payload["guide_id"], payload.get("revision"), payload["section_id"], page)}


_ACTIONS = {
    "list": _list_methods, "read": _read, "history": _history, "create": _create,
    "revise": _revise, "use": _use, "step": _step, "guide": _guide,
}
