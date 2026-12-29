"""Operator-authorized project reads for isolated live Codex turns."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .workflow_inputs import _expiry, _read_snapshot
from .workflow_project import HASH, MAX_CATALOG, MAX_FILE, MAX_FILES, REVISION, check_path, check_text, refuse

_BIND = ("run_id", "step_id", "role_id", "agent_id", "revision", "attempt")
_FIELDS = {*_BIND, "team_id", "workflow_id", "snapshot_digest", "catalog_sha256", "model", "expires_at", "selection"}
_MAX_TEXT = 256 * 1024
_MAX_IMAGES = 220 * 1024


@dataclass(frozen=True)
class Grant:
    root: Path
    checksum: str
    selection: str
    expires: datetime
    team_id: str
    accept_project_handoffs: bool = False


def select_grant(raw: object, run: dict, assignment: dict, root: Path, resolve_team) -> Grant | None:
    # Organization and canonical repository are verified by WorkflowAccess.
    if not isinstance(raw, list) or len(raw) > 128:
        refuse("invalid live read permissions")
    matches = []
    for item in raw:
        if (not isinstance(item, dict) or set(item) - {"accept_project_handoffs"} != _FIELDS
                or type(item.get("accept_project_handoffs", False)) is not bool
                or any(type(item[k]) is not int or item[k] < 1 for k in ("revision", "attempt"))
                or any(not isinstance(item[k], str) or not item[k] for k in _FIELDS - {"revision", "attempt"})
                or (item["selection"] == "handoff" and (
                    item["catalog_sha256"] != "none" or not item.get("accept_project_handoffs")
                ))
                or (item["selection"] != "handoff" and not HASH.fullmatch(item["catalog_sha256"]))
                or item["selection"] not in ("all", "search", "handoff")):
            refuse("invalid live read permission")
        if all(item[k] == assignment[k] for k in _BIND):
            matches.append(item)
    if not matches:
        return None
    if len(matches) != 1:
        refuse("ambiguous live read permission")
    item = matches[0]
    provider = assignment["provider"]
    expires = _expiry(item["expires_at"])
    if (run["run_id"] != assignment["run_id"] or run["organization_id"] != assignment["organization_id"]
            or item["workflow_id"] != run["workflow_id"] or item["snapshot_digest"] != run["snapshot_digest"]
            or provider.get("provider_id") != "codex-local" or provider.get("transport_kind") != "app_server_stdio"
            or provider.get("auth_mode") != "managed_oauth" or provider.get("requested_model") != item["model"]
            or expires <= datetime.now(UTC)):
        refuse("live read permission does not match the current assignment")
    # A display-only inference is never a grant. For pre-team runs require
    # BOTH an explicit snapshot-bound operator grant and a unique live owner.
    team = item["team_id"]
    if "team_id" in run:
        if run["team_id"] != team or assignment.get("team_id") != team or resolve_team(run["workflow_id"], team) != team:
            refuse("live read team does not match the run")
    elif resolve_team(run["workflow_id"]) != team:
        refuse("legacy workflow needs a unique matching team")
    return Grant(root, item["catalog_sha256"], item["selection"], expires, team, item.get("accept_project_handoffs", False))


def _public_source(row: dict) -> dict:
    check_path(row["path"])
    if not REVISION.fullmatch(row["revision"]) or not HASH.fullmatch(row["sha256"]):
        refuse("invalid project reference")
    record = {key: row[key] for key in ("path", "revision", "sha256")}
    if "lines" in row:
        if not re.fullmatch(r"[1-9][0-9]{0,6}-[1-9][0-9]{0,6}", row["lines"]):
            refuse("invalid source lines")
        record["lines"] = row["lines"]
    return record


def public_sources(value: object) -> list[dict]:
    """Project an allowlist even when reading local telemetry back from SQLite."""
    if not isinstance(value, list) or len(value) > MAX_FILES:
        return []
    try:
        return [_public_source(row) for row in value]
    except (KeyError, TypeError, ValueError):
        return []


@dataclass
class Reference:
    source: dict
    content: str | bytes


def catalog(grant: Grant, permissions: dict) -> list[Reference]:
    if grant.expires <= datetime.now(UTC):
        refuse("expired project permission")
    if "read" not in permissions["allowed_actions"]:
        refuse("read is disabled for this assignment")
    try:
        manifest = json.loads(_read_snapshot(grant.root, grant.checksum, 64 * 1024))
        rows = manifest["files"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_FILES:
            refuse("invalid file count")
        remaining = MAX_CATALOG
        documents = []
        seen = set()
        for item in rows:
            name = item["path"]
            key = check_path(name)
            paths = [key]
            if item.get("rendition") is not None:
                paths.append(check_path(item["rendition"]))
            if key in seen or any(
                candidate == path.casefold().rstrip("/") or candidate.startswith(path.casefold().rstrip("/") + "/")
                for candidate in paths for path in permissions["denied_paths"]
            ):
                refuse("reference outside allowed scope")
            seen.add(key)
            source = _public_source({"path": name, "sha256": item["sha256"], "revision": manifest["revision"]})
            content = _read_snapshot(grant.root, source["sha256"], min(remaining, MAX_FILE))
            remaining -= len(content)
            if key.endswith((".png", ".webp")):
                if not content.startswith(b"\x89PNG\r\n\x1a\n"):
                    refuse("invalid visual reference")
                documents.append(Reference(source, content))
            else:
                documents.append(Reference(source, check_text(content)))
        return documents
    except (ValueError, KeyError, TypeError, RecursionError, UnicodeError):
        refuse("check the approved catalog, integrity and path permissions")


# Discovery exposes names and Markdown headings only to the approved provider.
# It can select an index and literal query, never submit paths or regular expressions.
SEARCH_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["reads"],
    "properties": {"reads": {
        "type": "array", "minItems": 1, "maxItems": 8,
        "items": {"type": "object", "additionalProperties": False, "required": ["index", "query"],
                  "properties": {"index": {"type": "integer", "minimum": 0},
                                 "query": {"type": "string", "maxLength": 100}}},
    }},
}


def index_for(documents: list[Reference]) -> list[dict]:
    result = []
    for i, doc in enumerate(documents):
        headings = []
        if isinstance(doc.content, str) and doc.source["path"].lower().endswith(".md"):
            headings = [s[:100] for s in doc.content.splitlines() if s.startswith("#")][:10]
        result.append({"index": i, "path": doc.source["path"], "headings": headings})
    return result


def selection(result: dict, count: int) -> dict:
    reads = result.get("reads")
    if set(result) != {"reads"} or not isinstance(reads, list) or not 1 <= len(reads) <= min(8, count):
        refuse("invalid project selection")
    seen = set()
    for request in reads:
        if not isinstance(request, dict) or set(request) != {"index", "query"}:
            refuse("invalid selection fields")
        number, query = request["index"], request["query"]
        if (type(number) is not int or not 0 <= number < count or number in seen
                or not isinstance(query, str) or len(query) > 100 or "\n" in query):
            refuse("invalid project selection")
        seen.add(number)
    return result


def retrieve(documents: list[Reference], reads: list[dict] | None) -> tuple[list[dict], list[bytes]]:
    """Return bounded excerpts with actual 1-based source coordinates."""
    references, images = [], []
    remaining = _MAX_TEXT
    if reads is None:
        reads = [{"index": i, "query": ""} for i in range(len(documents))]
    for request in reads:
        document = documents[request["index"]]
        content = document.content
        row = dict(document.source)
        if isinstance(content, bytes):
            images.append(content)
            if sum(map(len, images)) > _MAX_IMAGES:
                refuse("image selection exceeds the delivery budget")
            row["image_number"] = len(images)
        else:
            lines = content.splitlines()
            term = request["query"].strip().casefold()
            start, end = 0, len(lines)
            if term:
                hit = next((i for i, line in enumerate(lines) if term in line.casefold()), None)
                if hit is None:
                    # Do not silently disclose a different section on a miss.
                    row["search_miss"] = True
                    references.append(row)
                    continue
                start, end = max(0, hit - 15), min(len(lines), hit + 36)
            row["lines"] = f"{start + 1}-{end}"
            row["text"] = "\n".join(lines[start:end])
            remaining -= len(row["text"].encode())
            if remaining < 0:
                refuse("text selection exceeds the delivery budget")
        references.append(row)
    return references, images


def protected_run(store, run_id: str) -> bool:
    """Treat all later handoffs, including repairs, as potentially source-derived."""
    with store.transaction(write=False) as db:
        return db.execute(
            "SELECT 1 FROM project_sources p JOIN assignments a ON p.assignment_id = a.assignment_id "
            "WHERE a.run_id = ? LIMIT 1", (run_id,),
        ).fetchone() is not None


def record_sources(store, assignment_id: str, references: list[dict]) -> None:
    rows = [_public_source(ref) for ref in references if not ref.get("search_miss")]
    with store.transaction() as db:
        db.execute("INSERT INTO project_sources(assignment_id, sources) VALUES (?, ?)",
                   (assignment_id, json.dumps(rows)))


def remaining(assignment: dict) -> int:
    seconds = int((datetime.fromisoformat(assignment["deadline"]) - datetime.now(UTC)).total_seconds())
    if seconds < 1:
        refuse("assignment deadline reached")
    return min(seconds, assignment["remaining_budget"]["seconds"])


def combined_usage(first: dict, second: dict) -> dict:
    if first.get("status") != "available" or second.get("status") != "available":
        return {"status": "unavailable", "reason": "incomplete project lookup usage"}
    return {"status": "available", **{
        key: first[key] + second[key] for key in ("input_tokens", "output_tokens")
    }}
