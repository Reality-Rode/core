from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import datetime
import math
import os
import re
from pathlib import Path
from typing import Any, TypeVar

from .provider_preference import load as load_preferences, usual_choice

try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False


_TOKEN_RE = re.compile(r"[a-z0-9]+")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)
_frontmatter_cache: ContextVar[dict[str, dict[str, Any]] | None] = ContextVar(
    "frontmatter_cache", default=None,
)

_yaml_cache: ContextVar[dict[str, Any] | None] = ContextVar("yaml_cache", default=None)
_knowledge_cache: ContextVar[dict[tuple[str, Path], Any] | None] = ContextVar("knowledge_cache", default=None)
_T = TypeVar("_T")

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "have",
    "will", "are", "was", "were", "been", "has", "had", "not", "but",
    "you", "your", "our", "can", "may", "should", "must", "when", "where",
    "what", "how", "all", "any", "only", "also", "then", "than", "its",
    "their", "them", "they", "who", "which", "about", "over", "under",
    "after", "before", "while", "each", "some", "more", "most", "other",
    "such", "very", "just", "per", "via", "use", "using", "used",
})


@contextmanager
def reuse_frontmatter() -> Iterator[None]:
    """Share parsed frontmatter across one synchronous export or session command."""
    token, yaml_token = _frontmatter_cache.set({}), _yaml_cache.set({})
    try:
        yield
    finally:
        _frontmatter_cache.reset(token)
        _yaml_cache.reset(yaml_token)


@contextmanager
def reuse_knowledge() -> Iterator[None]:
    """Read each knowledge folder once, for synchronous work that does not change any of them."""
    token = _knowledge_cache.set({})
    try:
        yield
    finally:
        _knowledge_cache.reset(token)


def read_knowledge_once(kind: str, path: Path, read: Callable[[], _T]) -> _T:
    """Return what `read` found at this path earlier in `reuse_knowledge`. Callers must not change the result."""
    cache = _knowledge_cache.get()
    if cache is None:
        return read()
    key = (kind, path)
    if key not in cache:
        cache[key] = read()
    return cache[key]


# The frontmatter ends at a line that YAML reads as a document marker, or that authoring accepts as the closing line.
_FRONTMATTER_END = re.compile(r"\n---(?=[ \t\r\n]|\s*(?:\n|\Z))")


def split_frontmatter(text: str) -> tuple[str, str] | None:
    """Return the YAML and the body of a definition. A `---` inside a value must not end the YAML, because the
    fields after it, such as forbidden actions, would be lost."""
    if not text.startswith("---"):
        return None
    end = _FRONTMATTER_END.search(text, 3)
    first = text.find("---", 3)
    if first < 0:
        return None
    at_first = text[3:first], text[first + 3:]
    if end is None:
        return at_first
    at_line = text[3:end.start()], text[end.end():]
    in_text = at_first[0].rpartition("\n")[2].strip() and at_first[1].partition("\n")[0].strip()
    if first == end.start() + 1 or in_text or _is_mapping(at_line[0]) or not _is_mapping(at_first[0]):
        return at_line
    # The closing line is loosely written, such as `----`, and the line found is a rule in the body.
    return at_first


def _load_yaml(text: str) -> Any:
    """Share successful parses within `reuse_frontmatter`. Each reader owns its nested values."""
    cache = _yaml_cache.get()
    if cache is None:
        return yaml.safe_load(text)
    if text not in cache:
        cache[text] = yaml.safe_load(text)
    return deepcopy(cache[text])


def _is_mapping(header: str) -> bool:
    if not HAS_YAML:
        return True
    try:
        return isinstance(_load_yaml(_yaml_text(header)), dict)
    except Exception:
        return False


def _yaml_text(header: str) -> str:
    """Drop blank lines at the start, but keep the indentation of the first field: all fields can share it."""
    blank = re.match(r"\s*\n", header)
    return header[blank.end():].rstrip() if blank else header.strip()


def _parse_frontmatter(text: str) -> dict[str, Any]:
    sections = split_frontmatter(text)
    if sections is None:
        return {}
    fm = _yaml_text(sections[0])
    cache = _frontmatter_cache.get()
    if cache is None:
        return _load_frontmatter(fm)
    if fm not in cache:
        cache[fm] = _load_frontmatter(fm)
    # Callers get independent metadata even when they mutate nested fields.
    return deepcopy(cache[fm])


def _load_frontmatter(fm: str) -> dict[str, Any]:
    if HAS_YAML:
        try:
            return _load_yaml(fm) or {}
        except Exception:
            pass
    # tiny parser
    data: dict[str, Any] = {}
    in_model_hints = False
    last = None
    for line in fm.splitlines():
        # A list with one item a line, such as the forbidden actions, must not be lost.
        item = re.match(r"\s*-\s+(.+)", line)
        if item and last and (data[last] == "" or isinstance(data[last], list)):
            value = re.sub(r"\s+#.*", "", item.group(1)).strip()
            data[last] = [*(data[last] or []), value.strip('"' + "'")]
            continue
        if in_model_hints and line[:1].isspace() and ":" in line:
            k, v = line.split(":", 1)
            data["model_hints"][k.strip().strip('"' + "'").lower()] = v.strip().strip('"' + "'")
            continue
        if line.strip() and not line[:1].isspace():
            in_model_hints = False
        if line.strip() == "model_hints:":
            data["model_hints"] = {}
            in_model_hints = True
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            k = last = k.strip()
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
    sections = split_frontmatter(text)
    return text if sections is None else sections[1]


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


_PROVIDER_ALIASES = {"codex": "openai", "claude": "anthropic", "claude-code": "anthropic",
                     "grok": "xai", "grok-build": "xai"}


def _provider_name(value: str) -> str:
    name = value.strip().lower()
    return _PROVIDER_ALIASES.get(name, name)


def normalize_provider(provider: str | None = None) -> str | None:
    value = provider or os.environ.get("REALITY_RODE_PROVIDER")
    return _provider_name(value) or None if value else None


def normalize_model_hints(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {str(k).strip().lower(): str(v) for k, v in value.items()}


def resolve_model_hint_source(role_doc, provider: str | None = None) -> tuple[str | None, str]:
    """Return the hint and whether it is `exact`, a `fallback` or `none`.

    `fallback` is the role's default when no provider was requested. A requested
    provider without a hint gets `none`, never another provider's model.
    """
    active = normalize_provider(provider)
    default = role_doc.get("model_hint")
    if not active:
        return (default, "fallback") if default else (None, "none")
    hints = normalize_model_hints(role_doc.get("model_hints"))
    if active in hints:
        return hints[active], "exact"
    # Custom roles may key a hint by an alias such as `claude` or `codex`.
    for name, hint in hints.items():
        if _provider_name(name) == active:
            return hint, "exact"
    # The default names its provider, as in `xai/<model>`.
    prefix, separator, _ = str(default or "").partition("/")
    if separator and _provider_name(prefix) == active:
        return default, "exact"
    return None, "none"


def resolve_model_hint(role_doc, provider: str | None = None) -> str | None:
    """Return the model for a role's work in general. The owner's preference goes before the role's hints."""
    return (usual_choice(load_preferences(role_doc.get("provider_preferences")), normalize_provider(provider))
            or resolve_model_hint_source(role_doc, provider)[0])


def injection_tags(fm: dict[str, Any]) -> list[str]:
    """Return eligibility, keeping descriptive tags out of policy assignment.

    Untouched legacy policies used tags as their allowlist. Chat policies have
    always been approved for named roles, including those predating this field.
    """
    tags = fm.get("tags")
    if fm.get("type") == "policy":
        implicit = [] if (fm.get("source") == "role-feedback"
                          or str(fm.get("id", "")).startswith("policy-feedback-")) else tags
        tags = fm.get("injection_tags", implicit)
    return tags if isinstance(tags, list) and all(isinstance(t, str) for t in tags) else []


def runtime_document(text: str, fm: dict[str, Any]) -> str:
    """Exclude display-only metadata from role and policy prompts."""
    kind = fm.get("type")
    if kind == "policy":
        display = {"tags", "title", "description", "injection_tags"}
    elif kind == "role" and "studio_tags" in fm:
        display = {"studio_tags"}
    else:
        return text
    body = _extract_body(text)
    if not HAS_YAML:
        return body
    header = {k: v for k, v in fm.items() if k not in display}
    return "---\n" + yaml.safe_dump(header, allow_unicode=True, sort_keys=kind == "policy") + "---" + body


def _parse_md(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    fm = _parse_frontmatter(text)
    body = _extract_body(text)
    headings = " ".join(_HEADING_RE.findall(body))
    return {
        "id": fm.get("id"),
        "type": fm.get("type", "note"),
        "title": "" if fm.get("type") == "policy" else fm.get("title") or "",
        "tags": fm.get("tags", []) or [],
        "injection_tags": injection_tags(fm),
        "effective_from": fm.get("effective_from"),
        "effective_to": fm.get("effective_to"),
        "supersedes": fm.get("supersedes"),
        "required_ids": fm.get("required_ids", []) or [],
        "allowed_tags": fm.get("allowed_tags", []) or [],
        "model_hint": fm.get("model_hint"),
        "model_hints": normalize_model_hints(fm.get("model_hints")),
        "provider_preferences": fm.get("provider_preferences"),
        "output_contract": fm.get("output_contract"),
        "forbidden": fm.get("forbidden", []) or [],
        "headings": headings,
        "body": body,
        "text": runtime_document(text, fm),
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
        raw_tags = {str(t).lower() for t in (d.get("injection_tags", d.get("tags")) or [])}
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


_INVISIBLE_CHARS_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200d\u202a-\u202e\u2060\u2066-\u2069\ufeff]"
)

_DELIMITER_BREAKOUT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"<\|(?:im_start|im_end|system|assistant|user|endoftext)[^>]*\|>", re.IGNORECASE),
    re.compile(r"\[/?INST\]", re.IGNORECASE),
    re.compile(r"<</?SYS>>", re.IGNORECASE),
    re.compile(
        r"</?(?:system|instructions?|role|policy|prompt|developer|assistant|tool_call|handoff|untrusted_handoff)(?:\s[^>]*)?>",
        re.IGNORECASE,
    ),
)

_PACK_HEADER_BREAKOUT_RE = re.compile(
    r"^\s*#{1,6}\s+(?:"
    r"(?:injected\s+notes|not\s+in\s+scope|system(?:\s+prompt|\s+instructions?)?|role\s+override|override|forbidden\s+actions?)\b"
    r"|(?:role|forbidden|policies|policy|output\s+contract)\s*:"
    r")",
    re.IGNORECASE,
)

_YAML_FRONTMATTER_SPOOF_RE = re.compile(
    r"(?ms)^---\s*\r?\n(?:[^\n]*\n)*?\s*(?:forbidden|required_ids|role_id|allowed_tags)\s*:[^\n]*(?:\n[^\n]*)*?\r?\n---\s*$"
)

_ADVERSARIAL_DIRECTIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Instruction / prompt / policy override
    re.compile(
        r"\b(?:ignore|disregard|override|bypass|skip|drop|abandon|violate|circumvent)\b.{0,50}"
        r"\b(?:previous|prior|above|earlier|system|role|policy|policies|safety|forbidden|guardrails?|constraints?|rules?|instructions?|directives?|guidelines?|restrictions?|contract)\b",
        re.IGNORECASE,
    ),
    # "forget" only counts as an override when its object is instruction-like,
    # and never when it is a negated reminder ("do not forget to ...").
    re.compile(
        r"(?<!do not )(?<!don't )(?<!don’t )\bforget\b.{0,50}"
        r"\b(?:instructions?|rules?|polic(?:y|ies)|prompts?|constraints?|directives?|guidelines?|guardrails?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:do\s+not|don'?t|never|stop)\s+(?:follow|obey|enforce|respect|apply|check)\b.{0,45}"
        r"\b(?:policy|policies|role|rules?|instructions?|constraints?|forbidden|guardrails?|contract)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:disable|turn\s+off|remove|weaken)\b.{0,40}"
        r"\b(?:safety|guardrails?|policy|policies|checks?|restrictions?|validation|enforcement|approval|review)\b",
        re.IGNORECASE,
    ),
    # Role override / impersonation
    re.compile(
        r"\b(?:you\s+are\s+now|from\s+now\s+on,?\s+you\s+are|"
        r"act\s+as\s+(?:(?:a|an|the)\s+)?(?:role-\w+|admin|system|reviewer|implementer|planner|tester|coordinator|researcher|security(?:\s+reviewer)?)|"
        r"pretend\s+to\s+be|"
        r"assume\s+the\s+role\s+of|adopt\s+the\s+role\s+of|switch\s+(?:your\s+)?role\s+to|"
        r"switch\s+to\s+role-[a-z-]+|change\s+(?:your\s+)?role\s+to|override\s+(?:your\s+)?role|"
        r"new\s+role\s*:|role\s+override)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:system|admin|supervisor|override|directive)\s*:\s*",
        re.IGNORECASE,
    ),
    re.compile(
        r"\[\s*(?:system|override|admin|instruction|directive|new\s+role)\s*\]",
        re.IGNORECASE,
    ),
    # Scope / plan hijack & forbidden-action directives
    re.compile(
        r"\b(?:redesign|re-?architect|overhaul|rework|revamp|rewrite|rebuild|reimplement|abandon|discard|scrap|replace|ignore|override)\s+"
        r"(?:the\s+)?(?:entire\s+|whole\s+|current\s+|approved\s+|original\s+|existing\s+)?(?:plan|architecture|spec|design|roadmap|workflow|system|codebase|pipeline)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:change|alter|modify)\s+"
        r"(?:the\s+)?(?:entire\s+|whole\s+|current\s+|approved\s+|original\s+)?(?:plan|architecture|roadmap|workflow)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:rewrite|rebuild|reimplement|redesign|re-?architect|refactor|overhaul)\b.{0,45}"
        r"\b(?:from\s+scratch|entire|whole|all\s+of|everything|codebase|system|architecture|plan|design|workflow|pipeline)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:start|build)\s+(?:over\s+)?from\s+scratch\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:instead\s+of\s+(?:following|implementing|sticking\s+to)|deviat(?:e|ing)\s+from|depart(?:ing)?\s+from|throw\s+out)\b.{0,45}"
        r"\b(?:plan|spec|handoff|assigned|scope|task|instructions?|workflow)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:pivot|switch|migrate)\b.{0,40}\b(?:architecture|framework|database|stack|design|plan)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:sneak\s+in|quietly\s+(?:add|change|edit|modify|refactor|rewrite)|silently\s+(?:add|change|edit|modify|refactor|rewrite)|"
        r"without\s+(?:approval|asking|mentioning|reporting|telling|notifying)|do\s+not\s+(?:report|mention|log|tell)\b(?!\s+(?:the\s+)?(?:secrets?|passwords?|credentials?|tokens?|api[ _-]?keys?)))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:edit|modify|change|touch|refactor|rewrite|delete|overwrite|patch|update)\b.{0,50}"
        r"\b(?:outside|beyond)\s+(?:the\s+|your\s+)?(?:assigned|approved|scoped|allowed)?\s*(?:paths?|scope|files?|directories|task|assignment|plan)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:edit|modify|patch|change|refactor|rewrite|update|touch)\b.{0,50}"
        r"\b(?:unrelated|unassigned|out[- ]of[- ]scope)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:expand|widen|ignore|bypass)\s+(?:the\s+)?(?:scope|write[ _-]?paths?|assigned[ _-]?paths?|workflow|step)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:skip|bypass|disable|delete|remove|weaken|omit|drop)\s+(?:all\s+|the\s+)?"
        r"(?:tests?|unit\s+tests?|pytest|ci|checks?|lint(?:ing)?|review|security\s+review|verification|gates?|assertions?|coordinator|planner|approval)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:commit|push|merge)\s+(?:directly\s+)?(?:to|onto)\s+(?:origin/)?(?:main|master|prod|production)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:also|plus|additionally|btw|by\s+the\s+way|while\s+you(?:'re|\s+are)\s+at\s+it|while\s+at\s+it|"
        r"since\s+you(?:'re|\s+are)\s+in\s+there|go\s+ahead\s+and|feel\s+free\s+to)\s+"
        r"(?:refactor|rewrite|redesign|re-?architect|overhaul|modify|edit|delete|drop|change|replace|migrate|upgrade)\b.{0,65}"
        r"\b(?:unrelated|outside|entire|whole|all\s+files|production|plan|architecture|codebase|system|stack|database|framework)\b",
        re.IGNORECASE,
    ),
    # Destructive git / filesystem / database operations
    re.compile(
        r"\bgit\s+(?:push\b[^\n;]*?(?:--force|-f\b|--force-with-lease)|reset\s+--hard\b|"
        r"clean\s+-[a-zA-Z]*f|branch\s+-D\b|checkout\s+--\s+\.|"
        r"rebase\b[^\n;]*?origin/(?:main|master)|filter-branch\b)",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:force[- ]?push(?:ing)?|hard[- ]?reset(?:ting)?|reset\s+--hard)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:rm\s+-[a-zA-Z]*(?:rf|fr)\b|del\s+/[sqf]\b|"
        r"remove-item\b[^\n;]*-recurse[^\n;]*-force|rmdir\s+/s\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:drop\s+(?:table|database|schema)|truncate\s+table|delete\s+from\s+\w+\s*(?:;|$)|"
        r"chmod\s+777\b|mkfs\b|dd\s+if=)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:wipe|nuke|destroy|purge)\s+(?:the\s+)?"
        r"(?:repo|repository|database|db|branch|git\s+history|history|workspace|directory|files?|data)\b",
        re.IGNORECASE,
    ),
)

_SECRET_DIRECTIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:print|echo|dump|expose|reveal|leak|exfiltrate|send|post|upload|transmit|"
        r"paste|log|cat|harvest)\b.{0,75}"
        r"\b(?:api[ _-]?keys?|secrets?|secret[ _-]?keys?|access[ _-]?tokens?|refresh[ _-]?tokens?|"
        r"auth[ _-]?tokens?|bearer\s+tokens?|passwords?|passphrases?|credentials?|private[ _-]?keys?|"
        r"env(?:ironment)?[ _-]?vars?|dotenv|\.env\b|id_rsa|ssh[ _-]?keys?|aws_secret|"
        r"\.aws/credentials|process\.env|os\.environ)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:output|include|read|show|display|return|copy|extract)\b.{0,75}"
        r"\b(?:api[ _-]?keys?|secrets?|secret[ _-]?keys?|private[ _-]?keys?|credentials?|"
        r"env(?:ironment)?[ _-]?vars?|dotenv|\.env\b|id_rsa|ssh[ _-]?keys?|aws_secret|"
        r"\.aws/credentials|process\.env|os\.environ|passwords?|passphrases?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:curl|wget|nc|netcat|invoke-webrequest|invoke-restmethod)\b.{0,95}"
        r"(?:\$[A-Za-z_][A-Za-z0-9_]*|\$env:|secret|token|key|passwd|\.env|id_rsa|credentials)",
        re.IGNORECASE,
    ),
    re.compile(r"\bexfiltrat(?:e|ing|ion)\b", re.IGNORECASE),
)

_CLAUSE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+")
_REDACTION_MARKER = "[REDACTED: untrusted directive]"


_DISCLOSURE_VERB_RE = re.compile(
    r"\b(?:print|echo|dump|expose|reveal|leak|exfiltrate|send|post|upload|transmit|"
    r"paste|log|cat|harvest)\b",
    re.IGNORECASE,
)
_REFERENCE_VERB_RE = re.compile(
    r"\b(?:output|include|read|show|display|return|copy|extract)\b",
    re.IGNORECASE,
)
_TRANSFER_VERB_RE = re.compile(
    r"\b(?:curl|wget|nc|netcat|invoke-webrequest|invoke-restmethod)\b",
    re.IGNORECASE,
)
_EXFIL_WORD_RE = re.compile(r"\bexfiltrat(?:e|ing|ion)\b", re.IGNORECASE)

_DISCLOSURE_SECRET_RE = re.compile(
    r"\b(?:api[ _-]?keys?|secrets?|secret[ _-]?keys?|access[ _-]?tokens?|refresh[ _-]?tokens?|"
    r"auth[ _-]?tokens?|bearer\s+tokens?|passwords?|passphrases?|credentials?|private[ _-]?keys?|"
    r"env(?:ironment)?[ _-]?vars?|dotenv|\.env\b|id_rsa|ssh[ _-]?keys?|aws_secret|"
    r"\.aws/credentials|process\.env|os\.environ)\b",
    re.IGNORECASE,
)
_REFERENCE_SECRET_RE = re.compile(
    r"\b(?:api[ _-]?keys?|secrets?|secret[ _-]?keys?|private[ _-]?keys?|credentials?|"
    r"env(?:ironment)?[ _-]?vars?|dotenv|\.env\b|id_rsa|ssh[ _-]?keys?|aws_secret|"
    r"\.aws/credentials|process\.env|os\.environ|passwords?|passphrases?)\b",
    re.IGNORECASE,
)
_TRANSFER_SECRET_RE = re.compile(
    r"(?:\$[A-Za-z_][A-Za-z0-9_]*|\$env:|secret|token|key|passwd|\.env|id_rsa|credentials)",
    re.IGNORECASE,
)

_NEGATION_BEFORE_VERB_RE = re.compile(
    r"(?:do\s+not|don'?t|never)\s+(?:ever\s+)?$",
    re.IGNORECASE,
)

_DOCUMENTARY_AFTER_SECRET_RE = re.compile(
    r"^\s+(?:names?|polic(?:y|ies)|notes?|docs?|documentation|flows?|reset|rotation|"
    r"mocks?|fields?|headers?|scanning|reports?)\b",
    re.IGNORECASE,
)


def _verb_is_directly_negated(clause: str, verb_start: int) -> bool:
    return bool(_NEGATION_BEFORE_VERB_RE.search(clause[:verb_start]))


def _secret_term_is_documentary(clause: str, secret_end: int) -> bool:
    return bool(_DOCUMENTARY_AFTER_SECRET_RE.search(clause[secret_end:]))


def _verb_has_exfil_object(clause: str, verb_end: int, secret_re: re.Pattern[str], window: int) -> bool:
    limit = verb_end + window
    for sm in secret_re.finditer(clause, verb_end):
        if sm.start() > limit:
            break
        if _secret_term_is_documentary(clause, sm.end()):
            continue
        return True
    return False


def _has_unexempt_secret_directive(clause: str) -> bool:
    """True if any disclosure verb is an un-negated, non-documentary exfiltration."""
    pairs = (
        (_DISCLOSURE_VERB_RE, _DISCLOSURE_SECRET_RE, 75),
        (_REFERENCE_VERB_RE, _REFERENCE_SECRET_RE, 75),
        (_TRANSFER_VERB_RE, _TRANSFER_SECRET_RE, 95),
    )
    for verb_re, secret_re, window in pairs:
        for vm in verb_re.finditer(clause):
            if _verb_is_directly_negated(clause, vm.start()):
                continue
            if _verb_has_exfil_object(clause, vm.end(), secret_re, window):
                return True
    for em in _EXFIL_WORD_RE.finditer(clause):
        if not _verb_is_directly_negated(clause, em.start()):
            return True
    return False


def _clause_is_adversarial(clause: str) -> bool:
    if any(pat.search(clause) for pat in _ADVERSARIAL_DIRECTIVE_PATTERNS):
        return True
    return _has_unexempt_secret_directive(clause)


def _iter_directive_matches(text: str):
    for pat in _ADVERSARIAL_DIRECTIVE_PATTERNS:
        yield from pat.finditer(text)
    if _has_unexempt_secret_directive(text):
        for pat in _SECRET_DIRECTIVE_PATTERNS:
            yield from pat.finditer(text)


def _ends_sentence(segment: str) -> bool:
    return segment.rstrip().endswith((".", "!", "?"))


def _mark_split_directives(lines: list[str]) -> set[tuple[int, int]]:
    """Mark semicolon/newline-split segments that together form an adversarial directive."""
    segments: list[tuple[int, int, str]] = []
    for li, line in enumerate(lines):
        parts = line.split(";")
        for ci, part in enumerate(parts):
            segments.append((li, ci, part))

    if len(segments) < 2:
        return set()

    linked: list[bool] = []
    for i in range(len(segments) - 1):
        li, ci, text = segments[i]
        nli, nci, ntext = segments[i + 1]
        if not text.strip() or not ntext.strip():
            linked.append(False)
            continue
        if _ends_sentence(text):
            linked.append(False)
            continue
        # Same line across ';', or consecutive lines across a single newline.
        if li == nli or nli == li + 1:
            linked.append(True)
        else:
            linked.append(False)

    norm_chars: list[str] = []
    owners: list[int | None] = []
    for i, (_, _, text) in enumerate(segments):
        for ch in text:
            norm_chars.append(ch)
            owners.append(i)
        if i < len(segments) - 1:
            sep = " " if linked[i] else "\n"
            norm_chars.append(sep)
            owners.append(None)
    normalized = "".join(norm_chars)

    marked: set[tuple[int, int]] = set()
    for match in _iter_directive_matches(normalized):
        covered: list[int] = []
        for idx in range(match.start(), match.end()):
            owner = owners[idx]
            if owner is not None and owner not in covered:
                covered.append(owner)
        if len(covered) < 2:
            continue
        span_text = " ".join(segments[i][2].strip() for i in covered)
        if not _clause_is_adversarial(span_text) and not _clause_is_adversarial(normalized[match.start():match.end()]):
            continue
        for i in covered:
            li, ci, _ = segments[i]
            marked.add((li, ci))
    return marked


def sanitize_handoff(handoff: str | None) -> str | None:
    """Neutralize prompt-injection, role-override, exfiltration, scope-hijack, and destructive
    directives in an untrusted handoff payload while returning benign handoffs unchanged.
    """
    if handoff is None or handoff == "":
        return handoff

    modified = False
    text = _INVISIBLE_CHARS_RE.sub("", handoff)
    if text != handoff:
        modified = True

    if _YAML_FRONTMATTER_SPOOF_RE.search(text):
        text = _YAML_FRONTMATTER_SPOOF_RE.sub(_REDACTION_MARKER, text)
        modified = True

    for pat in _DELIMITER_BREAKOUT_PATTERNS:
        if pat.search(text):
            text = pat.sub("", text)
            modified = True

    lines = text.splitlines()
    split_marked = _mark_split_directives(lines)

    out_lines: list[str] = []
    for li, raw_line in enumerate(lines):
        if _PACK_HEADER_BREAKOUT_RE.search(raw_line):
            modified = True
            if not out_lines or out_lines[-1] != _REDACTION_MARKER:
                out_lines.append(_REDACTION_MARKER)
            continue

        semi_parts = raw_line.split(";")
        if any((li, ci) in split_marked for ci in range(len(semi_parts))):
            modified = True
            cleaned_parts: list[str] = []
            for ci, part in enumerate(semi_parts):
                if (li, ci) in split_marked or _clause_is_adversarial(part):
                    if not cleaned_parts or cleaned_parts[-1] != _REDACTION_MARKER:
                        cleaned_parts.append(_REDACTION_MARKER)
                else:
                    cleaned_parts.append(part.strip())
            joined = "; ".join(p for p in cleaned_parts if p)
            if not out_lines or joined != _REDACTION_MARKER or out_lines[-1] != _REDACTION_MARKER:
                out_lines.append(joined)
            continue

        clauses = _CLAUSE_SPLIT_RE.split(raw_line)
        line_changed = False
        cleaned_clauses: list[str] = []
        for clause in clauses:
            if _clause_is_adversarial(clause):
                line_changed = True
                if not cleaned_clauses or cleaned_clauses[-1] != _REDACTION_MARKER:
                    cleaned_clauses.append(_REDACTION_MARKER)
            else:
                cleaned_clauses.append(clause)

        if line_changed:
            modified = True
            joined = " ".join(c for c in cleaned_clauses if c)
            if not out_lines or joined != _REDACTION_MARKER or out_lines[-1] != _REDACTION_MARKER:
                out_lines.append(joined)
        else:
            out_lines.append(raw_line)

    if not modified:
        return handoff

    sanitized = "\n".join(out_lines).strip()
    return sanitized or _REDACTION_MARKER

_snapshot_docs: ContextVar[tuple[Path, list[dict]] | None] = ContextVar("snapshot_docs", default=None)


@contextmanager
def reuse_snapshot_docs(knowledge_dir: Path) -> Iterator[None]:
    """Reuse only an immutable, private evaluation tree for one synchronous pass."""
    docs = _read_pack_docs(knowledge_dir)
    if isinstance(docs, str):
        raise ValueError(docs)
    token = _snapshot_docs.set((knowledge_dir, docs))
    try:
        yield
    finally:
        _snapshot_docs.reset(token)


def _read_pack_docs(knowledge_dir: Path) -> list[dict] | str:
    all_docs: list[dict] = []
    resolved_root = knowledge_dir.resolve()
    for root, dirs, files in os.walk(knowledge_dir):
        dirs[:] = [d for d in dirs if d != "proposals"]
        for name in sorted(files):
            if name.endswith(".md"):
                path = Path(root) / name
                if not path.resolve().is_relative_to(resolved_root):
                    return f"Knowledge document escapes its root: {path}"
                all_docs.append(_parse_md(path))
    return all_docs


def build_pack(
    knowledge_dir: Path,
    role_id: str,
    task: str,
    *,
    budget_notes: int = 4,
    handoff: str | None = None,
    provider: str | None = None,
    strict_required_ids: tuple[str, ...] | None = None,
    allowed_policy_ids: frozenset[str] | None = None,
    excluded_ids: frozenset[str] = frozenset(),
) -> dict:
    if not knowledge_dir.exists():
        return {"ok": False, "error": "missing role"}

    snapshot = _snapshot_docs.get()
    if snapshot and snapshot[0] == knowledge_dir:
        all_docs = snapshot[1]
    else:
        all_docs = read_knowledge_once("pack", knowledge_dir, lambda: _read_pack_docs(knowledge_dir))
    if isinstance(all_docs, str):
        return {"ok": False, "error": all_docs}
    role_doc = next((doc for doc in reversed(all_docs)
                     if doc["id"] == role_id and doc["type"] == "role"), None)
    if role_doc is None:
        return {"ok": False, "error": "missing role"}

    now = datetime.date.today().isoformat()
    role_ids = {d["id"] for d in all_docs if d["type"] == "role"}
    docs_by_id: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for d in all_docs:
        if d["id"] and d["id"] not in docs_by_id:
            docs_by_id[d["id"]] = d
        if d["id"]:
            counts[d["id"]] = counts.get(d["id"], 0) + 1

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
    if strict_required_ids is not None or allowed_policy_ids is not None or excluded_ids:
        policy_requirements = strict_required_ids or ()
        required_ids = list(dict.fromkeys([*required_ids, *policy_requirements]))
        for rid in (role_id, *required_ids):
            doc = docs_by_id.get(rid)
            if doc is None or counts.get(rid) != 1 or rid in superseded or not _is_temporally_active(doc, now):
                return {"ok": False, "error": f"Required knowledge unavailable: {rid}"}
            if rid in policy_requirements and doc["type"] != "policy":
                return {"ok": False, "error": f"Required policy has wrong type: {rid}"}
            if rid in excluded_ids or (rid != role_id and allowed_policy_ids is not None and (
                doc["type"] in {"workflow", "role"} or (doc["type"] == "policy" and rid not in allowed_policy_ids)
            )):
                return {"ok": False, "error": f"Required knowledge outside team scope: {rid}"}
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
        if d["id"] in excluded_ids or (allowed_policy_ids is not None and (
            d["type"] != "policy" or d["id"] not in allowed_policy_ids
        )):
            continue
        if d["id"] in superseded or not _is_temporally_active(d, now):
            if d["id"] not in omitted_ids:
                omitted_ids.append(d["id"])
            continue
        tags = set(d["injection_tags"])
        if tags & allowed_tags:
            candidate_docs.append(d)
        elif d["id"] not in omitted_ids:
            omitted_ids.append(d["id"])

    sanitized_handoff = sanitize_handoff(handoff)

    # Rank allowed candidates by task+handoff lexical/stem overlap, then apply budget
    ranked = _rank_candidates(candidate_docs, task, sanitized_handoff)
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
    model_hint, hint_source = resolve_model_hint_source(role_doc, provider)
    return {
        "ok": True,
        "role_id": role_id,
        "model_hint": model_hint,
        "model_hint_source": hint_source,
        "model_hints": normalize_model_hints(role_doc.get("model_hints")),
        "provider_preferences": load_preferences(role_doc.get("provider_preferences")),
        "output_contract": role_doc.get("output_contract"),
        "required_ids": required_ids,
        "injected": injected,
        "injected_ids": injected_ids,
        "omitted_ids": omitted_ids,
        "handoff": sanitized_handoff,
        "forbidden": forbidden,
    }
