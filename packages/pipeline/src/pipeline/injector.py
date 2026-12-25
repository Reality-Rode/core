import datetime
import math
import os
import re
from pathlib import Path
from typing import Any

try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False


_TOKEN_RE = re.compile(r"[a-z0-9]+")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "have",
    "will", "are", "was", "were", "been", "has", "had", "not", "but",
    "you", "your", "our", "can", "may", "should", "must", "when", "where",
    "what", "how", "all", "any", "only", "also", "then", "than", "its",
    "their", "them", "they", "who", "which", "about", "over", "under",
    "after", "before", "while", "each", "some", "more", "most", "other",
    "such", "very", "just", "per", "via", "use", "using", "used",
})


def _parse_frontmatter(text: str) -> dict[str, Any]:
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    fm = parts[1].strip()
    if HAS_YAML:
        try:
            return yaml.safe_load(fm) or {}
        except Exception:
            pass
    # tiny parser
    data: dict[str, Any] = {}
    for line in fm.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            k = k.strip()
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                try:
                    inner = v[1:-1]
                    if inner.strip():
                        data[k] = [x.strip().strip('"' + "'") for x in inner.split(",") if x.strip()]
                    else:
                        data[k] = []
                except Exception:
                    data[k] = v
            else:
                data[k] = v.strip('"' + "'")
    return data


def _extract_body(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            return parts[2]
    return text


def _normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()[:10]
    if isinstance(value, str):
        s = value.strip()
        if not s or s.lower() in ("null", "none", "~"):
            return None
        return s[:10]
    return None


def _is_temporally_active(doc: dict[str, Any], now: str) -> bool:
    eff_from = _normalize_date(doc.get("effective_from"))
    if eff_from and eff_from > now:
        return False
    eff_to = _normalize_date(doc.get("effective_to"))
    if eff_to and eff_to < now:
        return False
    return True


def _superseded_targets(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        s = value.strip()
        if not s or s.lower() in ("null", "none", "~"):
            return []
        return [s]
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if isinstance(item, str):
                s = item.strip()
                if s and s.lower() not in ("null", "none", "~"):
                    out.append(s)
        return out
    return []


def _stem(word: str) -> str:
    """Lightweight, deterministic English suffix stemmer (stdlib only)."""
    w = word.lower()
    if len(w) <= 3:
        return w

    # Plurals and -ies/-ied
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "i"
    elif w.endswith("ied") and len(w) > 4:
        w = w[:-3] + "i"
    elif w.endswith("sses") and len(w) > 5:
        w = w[:-2]
    elif w.endswith(("ches", "shes", "xes", "zes")) and len(w) > 5:
        w = w[:-2]
    elif w.endswith("es") and len(w) > 4 and not w.endswith(("ses", "oes")):
        w = w[:-1]
    elif w.endswith("s") and len(w) > 3 and not w.endswith(("ss", "us", "is")):
        w = w[:-1]

    # Derivational & inflectional suffixes
    stripped_doubled = False
    for suffix, repl, min_len in (
        ("ization", "iz", 8),
        ("ational", "at", 8),
        ("ition", "", 7),
        ("ing", "", 5),
        ("ion", "", 6),
        ("ment", "", 6),
        ("ness", "", 6),
        ("able", "", 6),
        ("ible", "", 6),
        ("ity", "", 5),
        ("ed", "", 4),
        ("ly", "", 5),
    ):
        if w.endswith(suffix) and len(w) >= min_len:
            cand = w[: -len(suffix)] + repl
            if len(cand) >= 3:
                w = cand
                if suffix in ("ing", "ed"):
                    stripped_doubled = True
                break

    if stripped_doubled and len(w) >= 4 and w[-1] == w[-2] and w[-1] in "bdfglmnprt":
        w = w[:-1]

    # Trailing silent 'e' and trailing 'y' normalization
    if w.endswith("e") and len(w) > 3 and not w.endswith("ee"):
        w = w[:-1]
    if w.endswith("y") and len(w) > 3:
        w = w[:-1] + "i"

    return w


def _tokenize(text: str) -> list[str]:
    return [
        tok
        for tok in _TOKEN_RE.findall(text.lower())
        if len(tok) >= 2 and tok not in _STOPWORDS
    ]


def _stems_from_text(text: str) -> set[str]:
    return {_stem(tok) for tok in _tokenize(text)}


def _parse_md(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    fm = _parse_frontmatter(text)
    body = _extract_body(text)
    headings = " ".join(_HEADING_RE.findall(body))
    return {
        "id": fm.get("id"),
        "type": fm.get("type", "note"),
        "title": fm.get("title") or "",
        "tags": fm.get("tags", []) or [],
        "effective_from": fm.get("effective_from"),
        "effective_to": fm.get("effective_to"),
        "supersedes": fm.get("supersedes"),
        "required_ids": fm.get("required_ids", []) or [],
        "allowed_tags": fm.get("allowed_tags", []) or [],
        "model_hint": fm.get("model_hint"),
        "output_contract": fm.get("output_contract"),
        "forbidden": fm.get("forbidden", []) or [],
        "headings": headings,
        "body": body,
        "text": text,
    }


_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("migration", "schema", "ddl", "alter", "table", "column", "alembic", "database", "sql"),
    ("cache", "caching", "ttl", "redis", "memoize", "evict", "lru"),
    ("retry", "retries", "backoff", "jitter", "transient", "idempotent", "timeout"),
    ("pagination", "paginate", "cursor", "offset", "page"),
    ("auth", "oauth", "jwt", "token", "login", "session", "authentication", "authorization"),
    ("secret", "secrets", "credential", "apikey", "env", "vault"),
    ("logging", "telemetry", "metrics", "tracing", "observability"),
    ("deploy", "deployment", "release", "rollout", "canary"),
)

_STEM_SYNONYMS: dict[str, frozenset[str]] = {}
for _group in _SYNONYM_GROUPS:
    _stems = frozenset(_stem(w) for w in _group)
    for _st in _stems:
        _STEM_SYNONYMS[_st] = _STEM_SYNONYMS.get(_st, frozenset()) | (_stems - {_st})


def _build_query_weights(task: str, handoff: str | None) -> tuple[dict[str, float], set[str]]:
    raw_tokens: set[str] = set()
    stem_weights: dict[str, float] = {}

    def _add_tokens(text: str, base_weight: float) -> None:
        for tok in _tokenize(text):
            raw_tokens.add(tok)
            st = _stem(tok)
            if stem_weights.get(st, 0.0) < base_weight:
                stem_weights[st] = base_weight
            syn_weight = base_weight * 0.45
            for syn in _STEM_SYNONYMS.get(st, ()):
                if stem_weights.get(syn, 0.0) < syn_weight:
                    stem_weights[syn] = syn_weight

    if task:
        _add_tokens(task, 1.0)
    if handoff:
        _add_tokens(handoff, 0.85)

    return stem_weights, raw_tokens


def _rank_candidates(
    candidate_docs: list[dict[str, Any]],
    task: str,
    handoff: str | None,
) -> list[tuple[float, dict[str, Any]]]:
    if not candidate_docs:
        return []

    query_weights, raw_query_tokens = _build_query_weights(task, handoff)

    doc_features: list[tuple[dict[str, Any], set[str], set[str], set[str], set[str]]] = []
    df: dict[str, int] = {}

    for d in candidate_docs:
        raw_tags = {str(t).lower() for t in (d.get("tags") or [])}
        tag_stems: set[str] = set()
        for t in raw_tags:
            tag_stems.update(_stems_from_text(t))

        title_text = " ".join(
            part for part in (str(d.get("id") or ""), str(d.get("title") or ""), str(d.get("headings") or "")) if part
        )
        title_stems = _stems_from_text(title_text)
        body_stems = _stems_from_text(str(d.get("body") or ""))

        all_doc_stems = tag_stems | title_stems | body_stems
        for st in all_doc_stems:
            df[st] = df.get(st, 0) + 1

        doc_features.append((d, raw_tags, tag_stems, title_stems, body_stems))

    n_docs = len(candidate_docs)
    scored: list[tuple[float, dict[str, Any]]] = []

    for d, raw_tags, tag_stems, title_stems, body_stems in doc_features:
        score = 0.0
        for q_stem, q_weight in query_weights.items():
            field_score = 0.0
            if q_stem in tag_stems:
                field_score += 3.0
            if q_stem in title_stems:
                field_score += 2.0
            if q_stem in body_stems:
                field_score += 1.0
            if field_score > 0.0:
                idf = math.log((n_docs + 1.0) / (df.get(q_stem, 0) + 0.5)) + 1.0
                score += q_weight * field_score * idf

        # Small exact raw-tag bonus to preserve exact tag matches on ties
        exact_tag_hits = len(raw_tags & raw_query_tokens)
        if exact_tag_hits:
            score += 0.5 * exact_tag_hits

        scored.append((score, d))

    scored.sort(key=lambda item: (-item[0], str(item[1].get("id") or "")))
    return scored


def build_pack(
    knowledge_dir: Path,
    role_id: str,
    task: str,
    *,
    budget_notes: int = 4,
    handoff: str | None = None,
) -> dict:
    if not knowledge_dir.exists():
        return {"ok": False, "error": "missing role"}

    all_docs: list[dict] = []
    role_doc = None
    for root, _, files in os.walk(knowledge_dir):
        for f in sorted(files):
            if f.endswith(".md"):
                p = Path(root) / f
                doc = _parse_md(p)
                if doc["id"] == role_id and doc["type"] == "role":
                    role_doc = doc
                all_docs.append(doc)

    if role_doc is None:
        return {"ok": False, "error": "missing role"}

    now = datetime.date.today().isoformat()
    role_ids = {d["id"] for d in all_docs if d["type"] == "role"}
    docs_by_id: dict[str, dict] = {}
    for d in all_docs:
        if d["id"] and d["id"] not in docs_by_id:
            docs_by_id[d["id"]] = d

    # Seed supersession only from temporally active docs, then follow each
    # marked doc's own supersedes links onward even through inactive
    # intermediate docs (cycle-safe via a visited set).
    superseded: set[str] = set()
    pending: list[str] = []
    for d in all_docs:
        if _is_temporally_active(d, now):
            for target in _superseded_targets(d.get("supersedes")):
                if target not in superseded:
                    superseded.add(target)
                    pending.append(target)
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        intermediate = docs_by_id.get(current)
        if intermediate is None:
            continue
        for target in _superseded_targets(intermediate.get("supersedes")):
            superseded.add(target)
            if target not in visited:
                pending.append(target)

    injected = [{"id": role_doc["id"], "type": role_doc["type"], "text": role_doc["text"]}]
    injected_ids = [role_doc["id"]]
    omitted_ids: list[str] = []

    # required_ids (preserve role card order, respecting temporal & supersession validity)
    required_ids = list(role_doc.get("required_ids", []) or [])
    for rid in required_ids:
        found = next((d for d in all_docs if d["id"] == rid), None)
        if found and found["id"] not in injected_ids:
            if found["id"] in superseded or not _is_temporally_active(found, now):
                if found["id"] not in omitted_ids:
                    omitted_ids.append(found["id"])
            else:
                injected.append({"id": found["id"], "type": found["type"], "text": found["text"]})
                injected_ids.append(found["id"])

    allowed_tags = set(role_doc.get("allowed_tags", []) or [])

    # collect candidates
    candidate_docs: list[dict[str, Any]] = []
    for d in all_docs:
        if d["id"] in injected_ids:
            continue
        if d["id"] in role_ids:
            continue
        if d["type"] in ("role", "workflow"):
            continue
        if d["id"] in superseded or not _is_temporally_active(d, now):
            if d["id"] not in omitted_ids:
                omitted_ids.append(d["id"])
            continue
        tags = set(d.get("tags", []))
        if tags & allowed_tags:
            candidate_docs.append(d)
        elif d["id"] not in omitted_ids:
            omitted_ids.append(d["id"])

    # Rank allowed candidates by task+handoff lexical/stem overlap, then apply budget
    ranked = _rank_candidates(candidate_docs, task, handoff)
    for _, d in ranked[:budget_notes]:
        injected.append({"id": d["id"], "type": d["type"], "text": d["text"]})
        injected_ids.append(d["id"])
    for _, d in ranked[budget_notes:]:
        if d["id"] not in omitted_ids:
            omitted_ids.append(d["id"])

    deduped_omitted: list[str] = []
    for x in omitted_ids:
        if x and x not in injected_ids and x not in deduped_omitted:
            deduped_omitted.append(x)
    omitted_ids = deduped_omitted

    forbidden = list(role_doc.get("forbidden", []) or [])
    return {
        "ok": True,
        "role_id": role_id,
        "model_hint": role_doc.get("model_hint"),
        "output_contract": role_doc.get("output_contract"),
        "required_ids": required_ids,
        "injected": injected,
        "injected_ids": injected_ids,
        "omitted_ids": omitted_ids,
        "handoff": handoff,
        "forbidden": forbidden,
    }
