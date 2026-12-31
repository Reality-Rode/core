"""Organization-local Guides, with team-scoped reads and work-item progress."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from knowledge.guides import READ_LIMIT, json_size, json_text, section_pages

from .guide_images import normalize_png
from .org_resolver import confined_path

LIBRARY_FILENAME = "guide-library.sqlite3"
HINT_LIMIT = 1024
_PAGE_LENGTH = 10
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_UNAVAILABLE = "Guide or location is unavailable."
_RELOAD = "Guide has changed. Reload and retry."

_SCHEMA = """
CREATE TABLE IF NOT EXISTS guide (
    team TEXT, id TEXT, version INTEGER NOT NULL, draft TEXT NOT NULL,
    published INTEGER, withdrawn_through INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(team, id)
);
CREATE TABLE IF NOT EXISTS revision (
    team TEXT, guide TEXT, revision INTEGER, document TEXT NOT NULL, summary TEXT NOT NULL,
    PRIMARY KEY(team, guide, revision)
);
CREATE TABLE IF NOT EXISTS link (
    team TEXT, guide TEXT, revision INTEGER, target TEXT,
    PRIMARY KEY(team, guide, revision, target)
);
CREATE INDEX IF NOT EXISTS link_target ON link(team, target);
CREATE TABLE IF NOT EXISTS step (
    team TEXT, guide TEXT, revision INTEGER, id TEXT, position INTEGER NOT NULL,
    title TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(team, guide, revision, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS step_position ON step(team, guide, revision, position);
CREATE TABLE IF NOT EXISTS section_image (
    team TEXT, guide TEXT, revision INTEGER, id TEXT, png BLOB NOT NULL,
    PRIMARY KEY(team, guide, revision, id)
);
CREATE TABLE IF NOT EXISTS section_page (
    team TEXT, guide TEXT, revision INTEGER, id TEXT, position INTEGER NOT NULL,
    page INTEGER, title TEXT NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY(team, guide, revision, id, page)
);
CREATE INDEX IF NOT EXISTS section_position ON section_page(team, guide, revision, page, position);
CREATE VIRTUAL TABLE IF NOT EXISTS guide_search USING fts5(
    team UNINDEXED, guide UNINDEXED, revision UNINDEXED, kind UNINDEXED,
    location UNINDEXED, page UNINDEXED, heading, body
);
CREATE TABLE IF NOT EXISTS progress (
    team TEXT, run TEXT, work TEXT, guide TEXT, revision INTEGER NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(team, run, work, guide)
);
CREATE TABLE IF NOT EXISTS checkpoint_receipt (
    team TEXT, run TEXT, work TEXT, guide TEXT, request_id TEXT,
    signature TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(team, run, work, guide, request_id)
);
CREATE TABLE IF NOT EXISTS checkpoint_history (
    team TEXT, run TEXT, work TEXT, guide TEXT, recheck_id TEXT,
    version INTEGER NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(team, run, work, guide, recheck_id)
);
CREATE TABLE IF NOT EXISTS checkpoint_completion (
    team TEXT, run TEXT, work TEXT, guide TEXT, owner TEXT, step_id TEXT NOT NULL,
    PRIMARY KEY(team, run, work, guide, owner)
);
CREATE TABLE IF NOT EXISTS guide_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def _text(value: object, name: str, limit: int | None = None, *, required: bool = True) -> str:
    if not isinstance(value, str) or required and not value.strip():
        raise ValueError(f"{name} must be text.")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError(f"{name} contains invalid Unicode.") from None
    if "\x00" in value:
        raise ValueError(f"{name} contains an unsupported character.")
    if limit is not None and size > limit:
        raise ValueError(f"{name} is too long.")
    return value


def _id(value: object, name: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{name} must be a valid ID.")
    return value


def _number(value: object, name: str) -> int:
    if type(value) is not int or not 0 <= value < 2**63 - 1:
        raise ValueError(f"{name} must be a nonnegative integer.")
    return value


def _list(value: object, name: str) -> list:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list.")
    return value


def _dict(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object.")
    return value


def _links(values: list) -> list[dict]:
    links = {}
    for value in values:
        link = _dict(value, "Link")
        names = frozenset(link)
        if names not in (
            {"role_id"}, {"policy_id"}, {"workflow_id", "step_id"},
            {"workflow_id", "workflow_revision", "position", "role_id"},
        ):
            raise ValueError("Choose a role, policy, or workflow step for each link.")
        target = {
            field: _number(link[field], field) if field == "position" else _id(link[field], field)
            for field in sorted(names)
        }
        if "workflow_revision" in target and not re.fullmatch("[a-f0-9]{64}", target["workflow_revision"]):
            raise ValueError("Legacy links require an exact workflow revision.")
        links[json_text(target)] = target
    return list(links.values())


def _document(value: dict, team: str) -> dict:
    value = _dict(value, "Guide")
    if value.get("team_id") != team:
        raise ValueError("Guide team must match the selected team.")
    doc = {
        "guide_id": _id(value.get("guide_id"), "Guide ID"),
        "title": _text(value.get("title"), "Guide title", 160),
        "description": _text(value.get("description"), "When to use this Guide", 300),
        "owner": _text(value.get("owner"), "Owner", 160),
        "team_id": team,
        "tags": list(dict.fromkeys(_text(tag, "Tag", 64) for tag in _list(value.get("tags", []), "Tags"))),
        "steps": [],
        "sections": [],
        "links": _links(_list(value.get("links", []), "Links")),
    }
    step_ids = set()
    for value_step in _list(value.get("steps"), "Steps"):
        step = _dict(value_step, "Step")
        step_id = _id(step.get("step_id"), "Step ID")
        if step_id in step_ids:
            raise ValueError("Step IDs must be unique.")
        step_ids.add(step_id)
        doc["steps"].append({
            "step_id": step_id,
            "title": _text(step.get("title"), "Step title", 160),
            "action": _text(step.get("action"), "Action"),
            "success_check": _text(step.get("success_check"), "Success check"),
            "failure_guidance": _text(step.get("failure_guidance"), "Failure guidance"),
            "section_ids": list(dict.fromkeys(
                _id(location, "Reference section ID")
                for location in _list(step.get("section_ids", []), "Reference section IDs")
            )),
        })
    section_ids = set()
    for value_section in _list(value.get("sections", []), "Sections"):
        section = _dict(value_section, "Section")
        section_id = _id(section.get("section_id"), "Section ID")
        if section_id in section_ids:
            raise ValueError("Section IDs must be unique.")
        section_ids.add(section_id)
        doc["sections"].append({
            **({"image_png": normalize_png(section["image_png"])} if "image_png" in section else {}),
            "section_id": section_id,
            "title": _text(section.get("title"), "Section title", 160),
            "body": _text(section.get("body"), "Section body", required=False),
        })
    if not doc["steps"]:
        raise ValueError("A Guide needs at least one step.")
    return doc


def _summary(document: dict, revision: int) -> dict:
    return {
        "guide_id": document["guide_id"],
        "title": document["title"],
        "description": document["description"],
        "revision": revision,
        "step_count": len(document["steps"]),
        "step_id": document["steps"][0]["step_id"],
    }


def _step_read(guide_id: str, revision: int, step: dict) -> dict:
    return {"guide_id": guide_id, "revision": revision, "step": step}


def _publication_errors(doc: dict, revision: int) -> list[str]:
    errors = []
    section_ids = {section["section_id"] for section in doc["sections"]}
    for position, step in enumerate(doc["steps"]):
        if any(location not in section_ids for location in step["section_ids"]):
            errors.append(f"Step {position + 1} has a broken reference.")
        result = _step_read(doc["guide_id"], revision, {**step, "position": position})
        if json_size(result) > READ_LIMIT:
            errors.append(f"Step {position + 1} exceeds 8 KiB. Move detail into a reference section.")
    return errors


def _targets(context: dict) -> list[str]:
    links = []
    workflow_id = context.get("workflow_id")
    step_id = context.get("step_id")
    role_id = context.get("role_id")
    if workflow_id and step_id:
        links.append({"workflow_id": workflow_id, "step_id": step_id})
    if workflow_id and role_id and context.get("workflow_revision") and type(context.get("position")) is int:
        links.append({
            "workflow_id": workflow_id, "workflow_revision": context["workflow_revision"],
            "position": context["position"], "role_id": role_id,
        })
    links.extend({"policy_id": item} for item in context.get("policy_ids", []) if item)
    if role_id:
        links.append({"role_id": role_id})
    return list(dict.fromkeys(map(json_text, links)))


def _excerpt(value: str, limit: int = 240) -> str:
    raw = value.encode("utf-8")
    if len(raw) <= limit:
        return value
    return raw[: limit - 3].decode("utf-8", "ignore").rstrip() + "…"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class GuideLibrary:
    """Persist Guides in a trusted organization directory for one authorized team."""

    def __init__(self, data_dir: Path, team_id: str):
        self.path = confined_path(data_dir, LIBRARY_FILENAME)
        self.team = _id(team_id, "Team ID")

    @contextmanager
    def _transaction(self, *, write: bool = False):
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=15)
        else:
            db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=15)
        with closing(db), db:
            db.row_factory = sqlite3.Row
            if write:
                db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def _guide(self, db, guide_id: str):
        return db.execute("SELECT * FROM guide WHERE team=? AND id=?", (self.team, guide_id)).fetchone()

    def _detail(self, db, guide_id: str) -> dict:
        row = self._guide(db, guide_id)
        if row is None:
            raise ValueError(_UNAVAILABLE)
        revisions = db.execute(
            "SELECT revision, document FROM revision WHERE team=? AND guide=? ORDER BY revision DESC",
            (self.team, guide_id),
        )
        return {
            "guide_id": guide_id, "version": row["version"], "published_revision": row["published"],
            "draft": json.loads(row["draft"]),
            "revisions": [
                {"revision": item["revision"], "document": json.loads(item["document"])} for item in revisions
            ],
        }

    def get(self, guide_id: str) -> dict:
        _id(guide_id, "Guide ID")
        if not self.path.is_file():
            raise ValueError(_UNAVAILABLE)
        with self._transaction() as db:
            return self._detail(db, guide_id)

    def catalog(self) -> list[dict]:
        if not self.path.is_file():
            return []
        with self._transaction() as db:
            rows = db.execute("SELECT * FROM guide WHERE team=? ORDER BY id", (self.team,))
            return [
                {
                    "guide_id": row["id"], "title": draft["title"], "description": draft["description"],
                    "owner": draft["owner"], "version": row["version"], "published_revision": row["published"],
                }
                for row in rows
                for draft in [json.loads(row["draft"])]
            ]

    def available(self) -> bool:
        if not self.path.is_file():
            return False
        with self._transaction() as db:
            return db.execute(
                "SELECT 1 FROM guide WHERE team=? AND published IS NOT NULL LIMIT 1", (self.team,),
            ).fetchone() is not None

    def save(self, doc: dict, expected_version: int) -> dict:
        doc = _document(doc, self.team)
        guide_id = doc["guide_id"]
        _number(expected_version, "Expected version")
        with self._transaction(write=True) as db:
            current = self._guide(db, guide_id)
            if (current["version"] if current else 0) != expected_version:
                raise ValueError(_RELOAD)
            db.execute(
                "INSERT INTO guide(team,id,version,draft) VALUES(?,?,?,?) "
                "ON CONFLICT(team,id) DO UPDATE SET version=excluded.version,draft=excluded.draft",
                (self.team, guide_id, expected_version + 1, json_text(doc)),
            )
            return self._detail(db, guide_id)

    def preview(self, doc: dict, *, step_id: str | None = None) -> dict:
        doc = _document(doc, self.team)
        revision = 1
        if step_id is not None:
            _id(step_id, "Step ID")
        if self.path.is_file():
            with self._transaction() as db:
                row = self._guide(db, doc["guide_id"])
                if row:
                    revision = (row["published"] or row["withdrawn_through"]) + 1
        for position, step in enumerate(doc["steps"]):
            if step_id is None or step["step_id"] == step_id:
                result = _step_read(doc["guide_id"], revision, {**step, "position": position})
                return {
                    "document": doc, "summary": _summary(doc, revision),
                    "step": result if json_size(result) <= READ_LIMIT else None,
                    "errors": _publication_errors(doc, revision),
                }
        raise ValueError(_UNAVAILABLE)

    def publish(self, guide_id: str, expected_version: int) -> dict:
        _id(guide_id, "Guide ID")
        _number(expected_version, "Expected version")
        if not self.path.is_file():
            raise ValueError(_UNAVAILABLE)
        with self._transaction(write=True) as db:
            row = self._guide(db, guide_id)
            if row is None:
                raise ValueError(_UNAVAILABLE)
            if row["version"] != expected_version:
                raise ValueError(_RELOAD)
            doc = json.loads(row["draft"])
            revision = (row["published"] or row["withdrawn_through"]) + 1
            errors = _publication_errors(doc, revision)
            if errors:
                raise ValueError(" ".join(errors))
            scope = (self.team, guide_id, revision)
            db.execute("INSERT INTO revision VALUES(?,?,?,?,?)", (*scope, row["draft"], json_text(_summary(doc, revision))))
            db.executemany("INSERT INTO link VALUES(?,?,?,?)", ((*scope, json_text(link)) for link in doc["links"]))
            db.execute(
                "INSERT OR IGNORE INTO guide_meta VALUES('cursor-key',?)", (secrets.token_hex(32),),
            )
            self._index(db, scope, doc)
            db.execute(
                "UPDATE guide SET published=?,version=? WHERE team=? AND id=?",
                (revision, expected_version + 1, self.team, guide_id),
            )
            return self._detail(db, guide_id)

    def _index(self, db, scope: tuple, doc: dict) -> None:
        metadata = " ".join([doc["title"], doc["description"], *doc["tags"]])
        db.execute("INSERT INTO guide_search VALUES(?,?,?,?,?,?,?,?)", (*scope, "guide", "", 0, metadata, ""))
        for position, step in enumerate(doc["steps"]):
            step_id, title = step["step_id"], step["title"]
            body = "\n".join(step[field] for field in ("action", "success_check", "failure_guidance"))
            db.execute(
                "INSERT INTO step VALUES(?,?,?,?,?,?,?)",
                (*scope, step_id, position, title, json_text({**step, "position": position})),
            )
            db.execute(
                "INSERT INTO guide_search VALUES(?,?,?,?,?,?,?,?)",
                (*scope, "step", step_id, 0, title, body),
            )
        for position, section in enumerate(doc["sections"]):
            section_id, title = section["section_id"], section["title"]
            if "image_png" in section:
                db.execute("INSERT INTO section_image VALUES(?,?,?,?,?)",
                           (*scope, section_id, base64.b64decode(section["image_png"])))
            for page, body in enumerate(section_pages(section["body"])):
                db.execute("INSERT INTO section_page VALUES(?,?,?,?,?,?,?,?)", (*scope, section_id, position, page, title, body))
                db.execute(
                    "INSERT INTO guide_search VALUES(?,?,?,?,?,?,?,?)",
                    (*scope, "section", section_id, page, title if page == 0 else "", body),
                )

    def withdraw(self, guide_id: str, expected_version: int) -> dict:
        _id(guide_id, "Guide ID")
        _number(expected_version, "Expected version")
        if not self.path.is_file():
            raise ValueError(_UNAVAILABLE)
        with self._transaction(write=True) as db:
            row = self._guide(db, guide_id)
            if row is None or row["published"] is None:
                raise ValueError(_UNAVAILABLE)
            if row["version"] != expected_version:
                raise ValueError(_RELOAD)
            db.execute(
                "UPDATE guide SET published=NULL,withdrawn_through=?,version=? WHERE team=? AND id=?",
                (row["published"], expected_version + 1, self.team, guide_id),
            )
            return self._detail(db, guide_id)

    def is_current(self, guide_id: str, revision: int) -> bool:
        _id(guide_id, "Guide ID")
        _number(revision, "Revision")
        if not self.path.is_file():
            return False
        with self._transaction() as db:
            return db.execute(
                "SELECT 1 FROM revision r JOIN guide g ON g.team=r.team AND g.id=r.guide "
                "WHERE r.team=? AND r.guide=? AND r.revision=? AND r.revision>g.withdrawn_through",
                (self.team, guide_id, revision),
            ).fetchone() is not None


    def _work(self, context: dict) -> tuple:
        context = _dict(context, "Guide context")
        return (
            self.team,
            _text(context.get("run_id"), "Run ID", 256),
            _text(context.get("work_id"), "Work item ID", 256),
        )

    def _task_match(self, db, scope: tuple, task: str, linked: set[str]):
        # Only match literal words, never interpret task text as FTS operators.
        stop = {"about", "after", "agent", "before", "check", "could", "create", "follow",
                "from", "guide", "help", "into", "make", "need", "please", "review", "should",
                "show", "steps", "task", "that", "their", "then", "these", "this", "using",
                "what", "when", "where", "which", "will", "with", "would", "your", "find", "have", "some",
                "example", "source", "section", "reference", "https", "html",
                "change", "changed", "changes",
                # Words that fit any task.
                "all", "also", "and", "any", "are", "been", "being", "between", "both", "but", "can", "did", "does",
                "each", "for", "get", "had", "has", "how", "its", "just", "let", "may", "more", "most", "must", "new", "nor",
                "not", "now", "off", "one", "only", "other", "our", "out", "over", "own", "same", "she", "than", "the",
                "them", "there", "they", "those", "too", "under", "until", "upon", "use", "used", "uses", "very", "was",
                "were", "while", "who", "why", "without", "you", "his", "her", "him"}
        terms = list(dict.fromkeys(
            word for word in re.findall(r"[^\W_]+", task[:4096].casefold())
            if 3 <= len(word) <= 64 and word not in stop and not word.isdecimal()
        ))[:16]
        if not terms:
            return None
        team, run, work = scope
        query = " OR ".join(f'"{term}"' for term in terms)
        rows = db.execute(
            "SELECT s.guide,s.revision,s.kind,s.location,s.page,s.heading,"
            "snippet(guide_search,7,'','','…',48) AS excerpt,r.summary FROM guide_search s "
            "JOIN guide g ON g.team=s.team AND g.id=s.guide AND g.published=s.revision "
            "JOIN revision r ON r.team=s.team AND r.guide=s.guide AND r.revision=s.revision "
            "WHERE guide_search MATCH ? AND s.team=? AND NOT EXISTS "
            "(SELECT 1 FROM progress p WHERE p.team=s.team AND p.run=? AND p.work=? AND p.guide=s.guide) "
            "ORDER BY rank LIMIT 48", (query, team, run, work),
        )
        best, score = None, ()
        for row in rows:
            heading = set(re.findall(r"[^\W_]+", row["heading"].casefold()))
            body = set(re.findall(r"[^\W_]+", row["excerpt"].casefold()))
            matched = set(terms) & (heading | body)
            if not matched:
                continue
            # Avoid suggesting a manual solely because it shares a common verb.
            if len(matched) == 1 and row["guide"] not in linked:
                word = next(iter(matched))
                if len(word) < 5 or (len(terms) > 1 and word not in heading and len(word) < 9):
                    continue
            value = (len(matched), row["guide"] in linked, len(heading & matched),
                     row["kind"] == "step", row["kind"] == "section")
            if value > score:
                best, score = row, value
        return best

    def relevant(self, context: dict, task: str, hints: dict) -> dict | None:
        """Offer one read-only, task-specific excerpt without pinning or advancing work."""
        scope = self._work(context)
        items = hints["items"]
        first = items[0] if items else None
        with self._transaction() as db:
            pinned = first and "status" in first
            match = None if pinned else self._task_match(db, scope, task, {i["guide_id"] for i in items})
            if match:
                item = json.loads(match["summary"])
                reason = "task"
            elif first:
                item = first
                reason = "checkpoint" if pinned else "link"
            else:
                return None
            guide = item["guide_id"]
            revision, progress = self._select(db, (*scope, guide), item)
            if progress and progress["status"] == "completed" and not pinned:
                return None
            key = (self.team, guide, revision)
            step_id = item["step_id"]
            section_id = None
            if match and match["kind"] == "step":
                step_id = match["location"]
            if match and match["kind"] == "section":
                section_id = match["location"]
                owners = db.execute(
                    "SELECT s.id,s.payload FROM step s, json_each(s.payload,'$.section_ids') ref "
                    "WHERE s.team=? AND s.guide=? AND s.revision=? AND ref.value=? "
                    "ORDER BY s.position", (*key, section_id),
                ).fetchall()
                # A section may be an appendix or support multiple steps. Don't
                # guess the first step if the task cannot distinguish them.
                step_id = owners[0]["id"] if len(owners) == 1 else None
                if len(owners) > 1:
                    words = set(re.findall(r"[^\W_]{4,}", task[:4096].casefold()))
                    scores = []
                    for candidate in owners:
                        content = json.loads(candidate["payload"])
                        action = (content["title"] + " " + content["action"]).casefold()
                        scores.append((len(words.intersection(re.findall(r"[^\W_]+", action))), candidate["id"]))
                    scores.sort(reverse=True)
                    if scores[0][0] > scores[1][0]:
                        step_id = scores[0][1]
            result = {"guide_id": guide, "revision": revision, "reason": reason,
                      "title": item["title"], "untrusted_reference": True}
            if step_id:
                step = json.loads(self._step(db, key, step_id)["payload"])
                result["step"] = step
                if section_id is None and step["section_ids"]:
                    section_id = step["section_ids"][0]
            if section_id:
                page = match["page"] if match and match["kind"] == "section" else 0
                row = db.execute(
                    "SELECT title,body FROM section_page WHERE team=? AND guide=? AND revision=? AND id=? AND page=?",
                    (*key, section_id, page),
                ).fetchone()
                if row:
                    text = match["excerpt"] if match and match["kind"] == "section" else row["body"]
                    result["reference"] = {
                        "section_id": section_id, "title": row["title"], "excerpt": _excerpt(text, 1536),
                        "cursor": self._cursor(db, page, (*scope, "section", guide, revision, section_id)),
                    }
                    # Keep attribution and visual cues even when the hit is
                    # deep in a chapter. These strings are never dereferenced.
                    first_page = row if not page else db.execute(
                        "SELECT body FROM section_page WHERE team=? AND guide=? AND revision=? AND id=? AND page=0",
                        (*key, section_id),
                    ).fetchone()
                    source = re.match(r"Source: [^\n]+(?:\nURL: [^\n]+)?", first_page["body"])
                    if source:
                        result["reference"]["source"] = _excerpt(source.group(), 512)
                    cues = [line.strip() for line in row["body"].splitlines()
                            if re.match(r"^\s*(?:Image:|Poster:|Video:|Audio:|Captions:|Media:|!\[)", line)
                            and line.strip() not in result["reference"]["excerpt"]]
                    if cues:
                        result["reference"]["media"] = [_excerpt(cue, 480) for cue in cues[:3]]
            if image_id := self._image_id(db, key, result):
                result["image_section_id"] = image_id
            if json_size(result) > READ_LIMIT:
                result.get("reference", {}).pop("media", None)
            if json_size(result) > READ_LIMIT:
                result.pop("reference", None)
            if json_size(result) > READ_LIMIT:
                result.pop("title")
            return result if json_size(result) <= READ_LIMIT else None

    def cited_section(self, guide_id: str, revision: int, section_id: str, page: int = 0) -> dict:
        """Read one exact revision, which can be older than the published one."""
        _id(guide_id, "Guide ID")
        _id(section_id, "Section ID")
        _number(revision, "Revision")
        if not self.path.is_file():
            raise ValueError(_UNAVAILABLE)
        with self._transaction() as db:
            guide = self._guide(db, guide_id)
            if guide is None or revision <= guide["withdrawn_through"]:
                raise ValueError(_UNAVAILABLE)
            rows = db.execute(
                "SELECT title,body FROM section_page WHERE team=? AND guide=? AND revision=? AND id=? AND page>=? "
                "ORDER BY page LIMIT 2", (self.team, guide_id, revision, section_id, page),
            ).fetchall()
        if not rows:
            raise ValueError(_UNAVAILABLE)
        return {"guide_id": guide_id, "revision": revision, "section_id": section_id, "title": rows[0]["title"],
                "body": rows[0]["body"], "next_page": page + 1 if len(rows) > 1 else None}

    @staticmethod
    def _image_id(db, key: tuple, result: dict) -> str | None:
        candidates = list(result.get("step", {}).get("section_ids", []))
        for field in ("section", "reference"):
            if field in result:
                candidates.insert(0, result[field]["section_id"])
        if not candidates or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='section_image'"
        ).fetchone():
            return None
        row = db.execute(
            "SELECT i.id FROM json_each(?) ids JOIN section_image i ON i.id=ids.value "
            "WHERE i.team=? AND i.guide=? AND i.revision=? ORDER BY ids.key LIMIT 1",
            (json_text(candidates), *key),
        ).fetchone()
        return row["id"] if row else None

    def image(self, context: dict, result: dict) -> bytes | None:
        """Resolve one approved still for a server-selected result at delivery time."""
        if not result.get("image_section_id"):
            return None
        scope = (*self._work(context), result["guide_id"])
        with self._transaction() as db:
            revision, _ = self._select(db, scope, result)
            row = db.execute(
                "SELECT png FROM section_image WHERE team=? AND guide=? AND revision=? AND id=?",
                (self.team, result["guide_id"], revision, result["image_section_id"]),
            ).fetchone()
            if not row:
                raise ValueError(_UNAVAILABLE)
            return row["png"]

    def hints(self, context: dict) -> dict:
        result = {"items": [], "truncated": False}
        if not self.path.is_file():
            return result
        team, run, work = self._work(context)
        with self._transaction() as db:
            recheck_id = context.get("recheck_id")
            owner = context.get("recheck_owner")
            has_completions = owner and recheck_id and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='checkpoint_completion'",
            ).fetchone()
            checkpoint_query = (
                "FROM progress p "
                "JOIN guide g ON g.team=p.team AND g.id=p.guide AND p.revision>g.withdrawn_through "
                "JOIN revision r ON r.team=p.team AND r.guide=p.guide AND r.revision=p.revision "
            )
            scope = (team, run, work)
            if has_completions:
                checkpoints = db.execute(
                    "SELECT p.payload,r.summary,CASE WHEN h.recheck_id IS NULL THEN c.step_id END AS recheck_step "
                    + checkpoint_query +
                    "LEFT JOIN checkpoint_completion c ON c.team=p.team AND c.run=p.run AND c.work=p.work "
                    "AND c.guide=p.guide AND c.owner=? "
                    "LEFT JOIN checkpoint_history h ON h.team=p.team AND h.run=p.run AND h.work=p.work "
                    "AND h.guide=p.guide AND h.recheck_id=? "
                    "WHERE p.team=? AND p.run=? AND p.work=? ORDER BY recheck_step IS NULL,p.guide",
                    (_text(owner, "Rework owner", 256), _text(recheck_id, "Rework ID", 256), *scope),
                )
            else:
                checkpoints = db.execute(
                    "SELECT p.payload,r.summary,NULL AS recheck_step " + checkpoint_query +
                    "WHERE p.team=? AND p.run=? AND p.work=? ORDER BY p.guide",
                    scope,
                )
            seen = set()
            for row in checkpoints:
                checkpoint = json.loads(row["payload"])
                recheck_step = row["recheck_step"]
                if checkpoint["status"] == "completed" and not recheck_step:
                    continue
                summary = json.loads(row["summary"])
                seen.add(summary["guide_id"])
                summary.update(
                    step_id=recheck_step or checkpoint["step_id"],
                    status="retry" if recheck_step else checkpoint["status"],
                )
                if not self._add_hint(result, summary):
                    return result
            for target in _targets(context):
                matches = db.execute(
                    "SELECT r.summary FROM link l "
                    "JOIN guide g ON g.team=l.team AND g.id=l.guide AND g.published=l.revision "
                    "LEFT JOIN progress p ON p.team=l.team AND p.run=? AND p.work=? AND p.guide=l.guide "
                    "JOIN revision r ON r.team=l.team AND r.guide=l.guide AND r.revision=COALESCE(p.revision,l.revision) "
                    "WHERE l.team=? AND l.target=? AND r.revision>g.withdrawn_through ORDER BY l.guide",
                    (run, work, team, target),
                )
                for row in matches:
                    summary = json.loads(row["summary"])
                    if summary["guide_id"] in seen:
                        continue
                    seen.add(summary["guide_id"])
                    if not self._add_hint(result, summary):
                        return result
        return result

    @staticmethod
    def _add_hint(result: dict, summary: dict) -> bool:
        items = result["items"]
        if len(items) < 3 and json_size({"items": [*items, summary], "truncated": False}) <= HINT_LIMIT:
            items.append(summary)
            return True
        result["truncated"] = True
        return False

    def _cursor(self, db, offset: int, binding: tuple) -> str:
        key = db.execute("SELECT value FROM guide_meta WHERE key='cursor-key'").fetchone()
        if key is None:
            raise ValueError(_UNAVAILABLE)
        encoded_offset = offset.to_bytes(8, "big")
        signature = hmac.digest(bytes.fromhex(key["value"]), encoded_offset + json_text(binding).encode("utf-8"), "sha256")
        return base64.urlsafe_b64encode(encoded_offset + signature).decode("ascii").rstrip("=")

    def _offset(self, db, cursor: object, binding: tuple) -> int:
        if cursor is None:
            return 0
        if not isinstance(cursor, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{54}", cursor):
            raise ValueError("Guide cursor is invalid or expired.")
        offset = int.from_bytes(base64.urlsafe_b64decode(cursor + "==")[:8], "big")
        if offset >= 2**63 - 1 or not hmac.compare_digest(cursor, self._cursor(db, offset, binding)):
            raise ValueError("Guide cursor is invalid or expired.")
        return offset

    def _page(self, db, items: list[dict], offset: int, binding: tuple, base: dict) -> dict:
        result = {**base, "items": [], "next_cursor": None}
        for item in items[:_PAGE_LENGTH]:
            proposed = [*result["items"], item]
            if json_size({**result, "items": proposed, "next_cursor": "0" * 54}) > READ_LIMIT:
                break
            result["items"].append(item)
        count = len(result["items"])
        if count < len(items):
            result["next_cursor"] = self._cursor(db, offset + count, binding)
        return result

    def _list_guides(self, db, work: tuple, request: dict) -> dict:
        team, run, item = work
        binding = (*work, "list")
        offset = self._offset(db, request.get("cursor"), binding)
        rows = db.execute(
            "SELECT r.summary FROM guide g "
            "LEFT JOIN progress p ON p.team=g.team AND p.run=? AND p.work=? AND p.guide=g.id "
            "JOIN revision r ON r.team=g.team AND r.guide=g.id AND r.revision=COALESCE(p.revision,g.published) "
            "WHERE g.team=? AND r.revision>g.withdrawn_through "
            "ORDER BY g.id LIMIT ? OFFSET ?",
            (run, item, team, _PAGE_LENGTH + 1, offset),
        )
        return self._page(db, [json.loads(row["summary"]) for row in rows], offset, binding, {})

    def _search(self, db, work: tuple, request: dict) -> dict:
        team, run, item = work
        query = _text(request.get("query"), "Search query", 256)
        terms = re.findall(r"[^\W_]+", query)
        if not terms:
            raise ValueError("Search needs at least one word.")
        if len(terms) > 16:
            raise ValueError("Search supports at most 16 words.")
        match = " AND ".join(f'"{term}"' for term in terms)
        guide_id = request.get("guide_id")
        if guide_id is not None:
            _id(guide_id, "Guide ID")
        binding = (*work, "search", guide_id, query)
        offset = self._offset(db, request.get("cursor"), binding)
        rows = db.execute(
            "SELECT s.guide,s.revision,s.kind,s.location,s.page,r.summary,"
            "snippet(guide_search,-1,'','','…',14) AS excerpt FROM guide_search s "
            "JOIN guide g ON g.team=s.team AND g.id=s.guide AND s.revision>g.withdrawn_through "
            "LEFT JOIN progress p ON p.team=s.team AND p.run=? AND p.work=? AND p.guide=s.guide "
            "JOIN revision r ON r.team=s.team AND r.guide=s.guide AND r.revision=COALESCE(p.revision,g.published) "
            "WHERE guide_search MATCH ? AND s.team=? AND s.revision=r.revision AND (? IS NULL OR s.guide=?) "
            "ORDER BY CASE s.kind WHEN 'guide' THEN 0 WHEN 'step' THEN 1 ELSE 2 END, s.guide, s.location, s.page "
            "LIMIT ? OFFSET ?",
            (run, item, match, team, guide_id, guide_id, _PAGE_LENGTH + 1, offset),
        )
        items = []
        for row in rows:
            summary = json.loads(row["summary"])
            hit = {
                "guide_id": row["guide"], "revision": row["revision"], "title": summary["title"],
                "excerpt": _excerpt(row["excerpt"]),
            }
            if row["kind"] == "step":
                hit["step_id"] = row["location"]
            elif row["kind"] == "section":
                hit.update(section_id=row["location"], page=row["page"])
                section_binding = (*work, "section", row["guide"], row["revision"], row["location"])
                hit["cursor"] = self._cursor(db, row["page"], section_binding)
            items.append(hit)
        return self._page(db, items, offset, binding, {})

    def _progress(self, db, scope: tuple) -> dict | None:
        row = db.execute(
            "SELECT payload FROM progress WHERE team=? AND run=? AND work=? AND guide=?", scope,
        ).fetchone()
        return json.loads(row["payload"]) if row else None

    @staticmethod
    def _save_progress(db, scope: tuple, checkpoint: dict) -> None:
        db.execute(
            "INSERT INTO progress Values(?,?,?,?,?,?) "
            "ON CONFLICT(team,run,work,guide) DO UPDATE SET payload=excluded.payload",
            (*scope, checkpoint["revision"], json_text(checkpoint)),
        )

    def _select(self, db, scope: tuple, request: dict) -> tuple[int, dict | None]:
        guide_id = scope[-1]
        current = db.execute(
            "SELECT published,withdrawn_through FROM guide WHERE team=? AND id=?",
            (self.team, guide_id),
        ).fetchone()
        if current is None or current["published"] is None:
            raise ValueError(_UNAVAILABLE)
        checkpoint = self._progress(db, scope)
        revision = checkpoint["revision"] if checkpoint else current["published"]
        if revision <= current["withdrawn_through"]:
            raise ValueError(_UNAVAILABLE)
        cited = request.get("revision")
        if cited is not None and _number(cited, "Revision") != revision:
            raise ValueError(_UNAVAILABLE)
        return revision, checkpoint

    def _pin(self, db, scope: tuple, revision: int, actor: str) -> dict:
        first = db.execute(
            "SELECT id FROM step WHERE team=? AND guide=? AND revision=? AND position=0",
            (self.team, scope[-1], revision),
        ).fetchone()
        checkpoint = {
            "revision": revision, "version": 0, "step_id": first["id"], "last_completed_step_id": None,
            "status": "pending", "section_id": None, "actor": actor, "updated_at": _now(),
        }
        self._save_progress(db, scope, checkpoint)
        return checkpoint

    def _recheck(self, db, scope: tuple, checkpoint: dict, context: dict, actor: str) -> dict:
        recheck_id = context.get("recheck_id")
        if not recheck_id:
            return checkpoint
        _text(recheck_id, "Rework ID", 256)
        owner = context.get("recheck_owner")
        step_id = context.get("recheck_step_id")
        if owner is not None:
            completed = db.execute(
                "SELECT step_id FROM checkpoint_completion WHERE team=? AND run=? AND work=? AND guide=? AND owner=?",
                (*scope, _text(owner, "Rework owner", 256)),
            ).fetchone()
            if completed is None:
                return checkpoint
            step_id = completed["step_id"]
        if step_id is None:
            return checkpoint
        _id(step_id, "Recheck step ID")
        if db.execute(
            "SELECT 1 FROM checkpoint_history WHERE team=? AND run=? AND work=? AND guide=? AND recheck_id=?",
            (*scope, recheck_id),
        ).fetchone():
            return checkpoint
        db.execute(
            "INSERT INTO checkpoint_history VALUES(?,?,?,?,?,?,?)",
            (*scope, recheck_id, checkpoint["version"], json_text(checkpoint)),
        )
        revision_scope = (self.team, scope[-1], checkpoint["revision"])
        row = self._step(db, revision_scope, step_id)
        previous = None
        if row["position"]:
            previous = db.execute(
                "SELECT id FROM step WHERE team=? AND guide=? AND revision=? AND position=?",
                (*revision_scope, row["position"] - 1),
            ).fetchone()["id"]
        checkpoint = {
            **checkpoint, "version": checkpoint["version"] + 1, "step_id": step_id,
            "last_completed_step_id": previous, "status": "retry", "section_id": None,
            "actor": actor, "updated_at": _now(),
        }
        self._save_progress(db, scope, checkpoint)
        return checkpoint

    @staticmethod
    def _step(db, revision_scope: tuple, step_id: str):
        row = db.execute(
            "SELECT position,title,payload FROM step WHERE team=? AND guide=? AND revision=? AND id=?",
            (*revision_scope, step_id),
        ).fetchone()
        if row is None:
            raise ValueError(_UNAVAILABLE)
        return row

    def _outline(self, db, work: tuple, revision_scope: tuple, request: dict) -> dict:
        _, guide_id, revision = revision_scope
        binding = (*work, "outline", guide_id, revision)
        offset = self._offset(db, request.get("cursor"), binding)
        rows = db.execute(
            "SELECT 0 AS kind,id,title,position FROM step WHERE team=? AND guide=? AND revision=? "
            "UNION ALL SELECT 1 AS kind,id,title,position FROM section_page WHERE team=? AND guide=? AND revision=? "
            "AND page=0 ORDER BY kind,position LIMIT ? OFFSET ?",
            (*revision_scope, *revision_scope, _PAGE_LENGTH + 1, offset),
        )
        items = [
            {"step_id": row["id"], "title": row["title"], "position": row["position"]}
            if row["kind"] == 0 else {"section_id": row["id"], "title": row["title"]}
            for row in rows
        ]
        result = self._page(db, items, offset, binding, {
            "guide_id": guide_id, "revision": revision, "steps": [], "sections": [],
        })
        returned = result.pop("items")
        result["steps"] = [item for item in returned if "step_id" in item]
        result["sections"] = [item for item in returned if "section_id" in item]
        return result

    def _read(self, db, work: tuple, revision_scope: tuple, checkpoint: dict, request: dict) -> dict:
        _, guide_id, revision = revision_scope
        section_id = request.get("section_id")
        if section_id is None:
            if request.get("cursor") is not None:
                raise ValueError("Guide cursor needs a section.")
            step_id = _id(request.get("step_id", checkpoint["step_id"]), "Step ID")
            step = json.loads(self._step(db, revision_scope, step_id)["payload"])
            return _step_read(guide_id, revision, step)
        _id(section_id, "Section ID")
        if request.get("step_id") is not None:
            raise ValueError("Choose a step or a reference section.")
        binding = (*work, "section", guide_id, revision, section_id)
        offset = self._offset(db, request.get("cursor"), binding)
        pages = db.execute(
            "SELECT page,title,body FROM section_page WHERE team=? AND guide=? AND revision=? AND id=? "
            "AND page>=? ORDER BY page LIMIT 2",
            (*revision_scope, section_id, offset),
        ).fetchall()
        if not pages:
            raise ValueError(_UNAVAILABLE)
        page = pages[0]
        return {
            "guide_id": guide_id, "revision": revision,
            "section": {**dict(page), "section_id": section_id},
            "next_cursor": self._cursor(db, offset + 1, binding) if len(pages) == 2 else None,
        }

    def _checkpoint(self, db, scope: tuple, checkpoint: dict, request: dict, actor: str, owner: str | None) -> dict:
        request_id = _id(request.get("request_id"), "Request ID")
        version = _number(request.get("expected_version"), "Expected version")
        status = request.get("status", "pending")
        if status not in ("pending", "completed", "blocked", "retry"):
            raise ValueError("Choose pending, completed, blocked or retry.")
        step_id = request.get("step_id")
        if step_id is not None:
            _id(step_id, "Step ID")
        section = request.get("section_id")
        if section is not None:
            _id(section, "Section ID")
        signature = json_text([actor, version, status, step_id, section, request.get("revision")])
        receipt = db.execute(
            "SELECT signature,result FROM checkpoint_receipt "
            "WHERE team=? AND run=? AND work=? AND guide=? AND request_id=?", (*scope, request_id),
        ).fetchone()
        if receipt:
            if receipt["signature"] == signature:
                return json.loads(receipt["result"])
            raise ValueError("Guide request ID has already been used.")
        if checkpoint["version"] != version:
            raise ValueError(_RELOAD)
        guide_id = scope[-1]
        revision_scope = (self.team, guide_id, checkpoint["revision"])
        current_step = checkpoint["step_id"]
        if (step_id is not None and step_id != current_step) or checkpoint["status"] == "completed":
            raise ValueError("Reload the active Guide step before saving.")
        if section is not None and not db.execute(
            "SELECT 1 FROM section_page WHERE team=? AND guide=? AND revision=? AND id=? AND page=0",
            (*revision_scope, section),
        ).fetchone():
            raise ValueError(_UNAVAILABLE)
        last = checkpoint["last_completed_step_id"]
        if status == "completed":
            if owner is not None:
                db.execute(
                    "INSERT OR IGNORE INTO checkpoint_completion VALUES(?,?,?,?,?,?)",
                    (*scope, owner, current_step),
                )
            position = self._step(db, revision_scope, current_step)["position"]
            next_step = db.execute(
                "SELECT id FROM step WHERE team=? AND guide=? AND revision=? AND position=?",
                (*revision_scope, position + 1),
            ).fetchone()
            last = current_step
            if next_step:
                current_step, status, section = next_step["id"], "pending", None
        checkpoint = {
            **checkpoint, "version": version + 1, "step_id": current_step, "last_completed_step_id": last,
            "status": status, "section_id": section, "actor": actor, "updated_at": _now(),
        }
        self._save_progress(db, scope, checkpoint)
        result = {"guide_id": guide_id, "checkpoint": checkpoint}
        db.execute("INSERT INTO checkpoint_receipt VALUES(?,?,?,?,?,?,?)", (*scope, request_id, signature, json_text(result)))
        return result

    def request(self, context: dict, request: dict) -> dict:
        """Serve a host request with trusted work scope and optional write authorization."""
        work = self._work(context)
        request = _dict(request, "Guide request")
        action = request.get("action")
        if action not in ("list", "search", "outline", "read", "checkpoint", "resume"):
            raise ValueError("Unknown Guide action.")
        if not self.path.is_file():
            if action in ("list", "search") and request.get("cursor") is None:
                return {"items": [], "next_cursor": None}
            raise ValueError(_UNAVAILABLE)
        if action in ("list", "search"):
            with self._transaction() as db:
                return self._list_guides(db, work, request) if action == "list" else self._search(db, work, request)
        guide_id = _id(request.get("guide_id"), "Guide ID")
        actor = _text(context.get("actor"), "Actor", 256)
        scope = (*work, guide_id)
        with self._transaction(write=True) as db:
            authorize_write = context.get("authorize_write")
            if authorize_write is not None and (not callable(authorize_write) or authorize_write() is not True):
                raise ValueError(_UNAVAILABLE)
            revision, checkpoint = self._select(db, scope, request)
            if checkpoint is None:
                if action == "resume":
                    raise ValueError("No checkpoint is available for this Guide.")
                checkpoint = self._pin(db, scope, revision, actor)
            checkpoint = self._recheck(db, scope, checkpoint, context, actor)
            if action == "checkpoint":
                owner = context.get("checkpoint_owner")
                if owner is not None:
                    _text(owner, "Checkpoint owner", 256)
                return self._checkpoint(db, scope, checkpoint, request, actor, owner)
            if action == "resume":
                result = {"guide_id": guide_id, "checkpoint": checkpoint}
                if context.get("recheck_id"):
                    row = db.execute(
                        "SELECT payload FROM checkpoint_history "
                        "WHERE team=? AND run=? AND work=? AND guide=? AND recheck_id=?",
                        (*scope, context["recheck_id"]),
                    ).fetchone()
                    if row:
                        result["history"] = json.loads(row["payload"])
                return result
            revision_scope = (self.team, guide_id, revision)
            if action == "outline":
                result = self._outline(db, work, revision_scope, request)
            else:
                result = self._read(db, work, revision_scope, checkpoint, request)
                if image_id := self._image_id(db, revision_scope, result):
                    with_image = {**result, "image_section_id": image_id}
                    if json_size(with_image) <= READ_LIMIT:
                        result = with_image
            if json_size(result) > READ_LIMIT:
                raise ValueError("Guide response exceeds the read limit.")
            return result
