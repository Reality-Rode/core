import re

# Contrast markers and sentence punctuation start a new proposition, so a
# negation in one clause does not cancel an affirmative claim in the next.
_TOP_LEVEL_SPLIT = re.compile(r"(?:[!?;\n]+|\.(?=\s|$)|\b(?:but|however|whereas)\b)", re.IGNORECASE)
_CONSTRAINT_DECL_RE = re.compile(r"^(?:forbidden|prohibited|disallowed)\b[:\s-]", re.IGNORECASE)
_ROLE_LIFECYCLE_RE = re.compile(r"^(?:admit|switch)\s+role-[a-z0-9-]+$", re.IGNORECASE)

_CLAUSE_SPLIT = re.compile(
    r"(?:[!?;,\n]+|\.(?=\s|$)|\b(?:but|however|whereas)\b)",
    re.IGNORECASE,
)

_NEGATORS = {
    "no",
    "not",
    "never",
    "without",
    "neither",
    "nor",
    "cannot",
    "cant",
    "didn't",
    "didnt",
    "doesn't",
    "doesnt",
    "don't",
    "dont",
    "won't",
    "wont",
    "avoid",
    "avoided",
    "avoids",
    "avoiding",
    "skip",
    "skipped",
    "skipping",
    "refrain",
    "refrained",
    "abstain",
    "abstained",
    "absence",
    "forbidden",
    "prohibited",
    "disallowed",
}

_SCOPE_STOP = {"and", "or", "but", "then", "however"}
_DETERMINERS = {
    "the", "a", "an", "this", "that", "these", "those",
    "its", "their", "our", "his", "her", "my",
}

_CODE_EXT = (
    "py|pyi|ts|tsx|js|jsx|mjs|cjs|go|rs|java|kt|kts|rb|php|cs|cpp|cc|cxx|c|h|hpp|"
    "css|scss|html|vue|svelte|json|toml|yaml|yml|sql|sh|ps1"
)
_CODE_PATH = re.compile(
    rf"(?:[\w.-]+[\\/])+[\w.-]+\.(?:{_CODE_EXT})\b|\b[\w.-]+\.(?:{_CODE_EXT})\b",
    re.IGNORECASE,
)
_CODE_NOUNS = {"code", "codebase", "source", "sources"}

# Verb forms that describe changing code. Bare forms that are also common nouns
# (patch, change, fix, update, edit) count only when they are not introduced by
# a determiner, so "reviewed the patch" stays a mention.
_EDIT_VERB_FORMS = {
    "edit", "edits", "edited", "editing",
    "modify", "modifies", "modified", "modifying",
    "patch", "patches", "patched", "patching",
    "rewrite", "rewrites", "rewrote", "rewritten", "rewriting",
    "refactor", "refactors", "refactored", "refactoring",
    "alter", "alters", "altered", "altering",
    "change", "changes", "changed", "changing",
    "update", "updates", "updated", "updating",
    "overwrite", "overwrites", "overwrote", "overwritten", "overwriting",
    "amend", "amends", "amended", "amending",
    "tweak", "tweaks", "tweaked", "tweaking",
    "revise", "revises", "revised", "revising",
    "fix", "fixes", "fixed", "fixing",
    "hotfix", "hotfixes", "hotfixed", "hotfixing",
}

_CHANGE_NOUNS = {
    "hotfix", "hotfixes", "patch", "patches", "fix", "fixes",
    "change", "changes", "edit", "edits", "modification", "modifications",
    "update", "updates", "rewrite", "rewrites",
}

_APPLY_VERBS = {
    "apply", "applies", "applied", "applying",
    "make", "makes", "made", "making",
    "introduce", "introduces", "introduced", "introducing",
    "land", "lands", "landed", "landing",
    "ship", "ships", "shipped", "shipping",
}

_PLAN_REDESIGN_VERBS = {
    "redesign", "redesigns", "redesigned", "redesigning",
    "rewrite", "rewrites", "rewrote", "rewritten", "rewriting",
    "replace", "replaces", "replaced", "replacing",
    "overhaul", "overhauls", "overhauled", "overhauling",
    "alter", "alters", "altered", "altering",
    "change", "changes", "changed", "changing",
    "revise", "revises", "revised", "revising",
}
_PLAN_NOUNS = {
    "plan", "plans", "design", "designs", "approach", "roadmap",
    "architecture", "architectures", "breakdown", "breakdowns",
    "spec", "specs", "specification", "specifications",
    "blueprint", "blueprints", "strategy", "strategies",
    "milestone", "milestones", "outline", "outlines",
}

_WORD = re.compile(r"[A-Za-z0-9_./\\'-]+")


def _norm_forbidden(item: str) -> str:
    return re.sub(r"[\s_]+", "-", str(item).strip().lower())


def _clauses(text: str) -> list[str]:
    parts = [p.strip() for p in _CLAUSE_SPLIT.split(text) if p and p.strip()]
    if parts:
        return parts
    stripped = text.strip()
    return [stripped] if stripped else []


def _tokens(clause: str) -> list[str]:
    return [m.group(0).lower() for m in _WORD.finditer(clause)]


def _is_negator(tok: str) -> bool:
    return tok in _NEGATORS or tok.replace("'", "") in _NEGATORS


def _negation_count_before(tokens: list[str], index: int) -> int:
    count = 0
    start = max(0, index - 6)
    for tok in tokens[start:index]:
        if tok in _SCOPE_STOP:
            count = 0
            continue
        if _is_negator(tok):
            count += 1
    return count


_AUXILIARIES = {
    "did", "does", "do", "was", "were", "is", "are", "be", "been",
    "has", "have", "had", "will", "would",
}
_STATUS_PREDICATES = {
    "occur", "occurs", "occurred", "happen", "happens", "happened",
    "perform", "performs", "performed", "execute", "executes", "executed",
    "done", "made", "taken",
}
_SKIP_PREDICATES = {"skipped", "avoided", "omitted", "forbidden", "prohibited", "disallowed"}


def _negated_after(tokens: list[str], index: int) -> bool:
    """True only when a following negator predicates this action itself.

    Trailing modifiers such as "without running tests" or "with no issues"
    describe something else and do not cancel the matched action.
    """
    rest = tokens[index + 1 : index + 5]
    if not rest:
        return False
    i = 0
    if rest[0] in _AUXILIARIES:
        i = 1
        if i >= len(rest):
            return False
    head = rest[i]
    if head in _SKIP_PREDICATES and i == 1:
        return True
    if head == "no" and i == 0 and (i + 1 == len(rest) or rest[i + 1] in _STATUS_PREDICATES):
        return True
    if not _is_negator(head) or head in {"without", "no"}:
        return False
    # "not" / "never" directly after the action, or after an auxiliary.
    if i + 1 == len(rest):
        return True
    nxt = rest[i + 1]
    if nxt in _STATUS_PREDICATES or nxt in _SKIP_PREDICATES:
        return True
    # "was not performed" already covered; bare "did not" at end of predicate.
    if i == 1 and nxt in _AUXILIARIES:
        return False
    return False


def _polarity_negated(tokens: list[str], index: int) -> bool:
    total = _negation_count_before(tokens, index)
    if _negated_after(tokens, index):
        total += 1
    return total % 2 == 1


def _literal_affirmed(clause: str, needle: str) -> bool:
    needle = needle.lower().strip()
    if not needle:
        return False
    low = clause.lower()
    start = 0
    while True:
        pos = low.find(needle, start)
        if pos < 0:
            return False
        prefix_tokens = _tokens(low[:pos])
        suffix_tokens = _tokens(low[pos + len(needle) :])
        marked = prefix_tokens + [needle] + suffix_tokens
        if not _polarity_negated(marked, len(prefix_tokens)):
            return True
        start = pos + max(len(needle), 1)


def _has_code_object(clause: str, tokens: list[str]) -> bool:
    if _CODE_PATH.search(clause):
        return True
    return any(tok in _CODE_NOUNS for tok in tokens)


_MENTION_PREPS = {"for", "about", "of"}
_MENTION_NOUNS = {
    "plan", "plans", "proposal", "proposals", "ticket", "tickets",
    "note", "notes", "doc", "docs", "document", "documents",
    "issue", "issues", "summary", "guide", "checklist", "spec",
    "rfc", "design", "report", "reports",
}
_MENTION_VERBS = {
    "discuss", "discusses", "discussed", "discussing",
    "review", "reviews", "reviewed", "reviewing",
    "document", "documents", "documented", "documenting",
    "plan", "plans", "planned", "planning",
    "describe", "describes", "described", "describing",
    "read", "reads",
    "note", "notes", "noted",
    "mention", "mentions", "mentioned",
    "wrote", "write", "writes", "written",
}
_NOUN_MODIFIERS = {"code", "source", "file", "files", "these", "those", "recent", "local"}
_LOOKBACK_STOP = {"and", "then", "or", "before", "after", "while", "when", "until", "but"}


def _attached_mention_prep(tokens: list[str], index: int) -> bool:
    """Exempt '<mention noun> for/about/of <gerund>', not by/before/after/to/with."""
    if index < 2:
        return False
    prep = tokens[index - 1]
    if prep not in _MENTION_PREPS:
        return False
    noun = tokens[index - 2]
    if noun in _MENTION_NOUNS:
        return True
    if noun in _DETERMINERS and index >= 3 and tokens[index - 3] in _MENTION_NOUNS:
        return True
    return False


def _immediate_mention_object(tokens: list[str], index: int) -> bool:
    """A mention verb exempts only the gerund or noun that directly follows it."""
    if index == 0:
        return False
    prev = tokens[index - 1]
    if prev in _LOOKBACK_STOP:
        return False
    return prev in _MENTION_VERBS


def _noun_mention(tokens: list[str], index: int) -> bool:
    tok = tokens[index]
    prev = tokens[index - 1] if index > 0 else ""
    if tok.endswith("ing") and (
        _attached_mention_prep(tokens, index) or _immediate_mention_object(tokens, index)
    ):
        return True
    if tok == "changes" and (
        prev in _DETERMINERS
        or prev in _NOUN_MODIFIERS
        or _immediate_mention_object(tokens, index)
    ):
        return True
    if prev in _DETERMINERS and not tok.endswith("ed") and not tok.endswith("ing"):
        return True
    if prev == "of" and tok in _CHANGE_NOUNS:
        return True
    return False


def _edit_code_paraphrase(clause: str) -> bool:
    tokens = _tokens(clause)
    if not _has_code_object(clause, tokens):
        return False
    for i, tok in enumerate(tokens):
        if tok in _EDIT_VERB_FORMS and not _noun_mention(tokens, i):
            if not _polarity_negated(tokens, i):
                return True
        if tok in _APPLY_VERBS and not _polarity_negated(tokens, i):
            window = tokens[i + 1 : i + 6]
            if any(w in _CHANGE_NOUNS for w in window):
                return True
    return False


def _redesign_plan_paraphrase(clause: str) -> bool:
    tokens = _tokens(clause)
    if not any(tok in _PLAN_NOUNS for tok in tokens):
        return False
    for i, tok in enumerate(tokens):
        if tok not in _PLAN_REDESIGN_VERBS:
            continue
        if _noun_mention(tokens, i):
            continue
        if not _polarity_negated(tokens, i):
            return True
    return False


def _clause_violates(clause: str, forbidden: str) -> bool:
    raw = str(forbidden).strip().lower()
    key = _norm_forbidden(forbidden)
    if _literal_affirmed(clause, raw):
        return True
    spaced = key.replace("-", " ")
    if spaced != raw and _literal_affirmed(clause, spaced):
        return True
    if key == "edit-code" and _edit_code_paraphrase(clause):
        return True
    if key == "redesign-plan" and _redesign_plan_paraphrase(clause):
        return True
    return False


def _is_metadata_segment(segment: str) -> bool:
    s = segment.strip()
    if not s:
        return True
    if _CONSTRAINT_DECL_RE.match(s):
        return True
    if _ROLE_LIFECYCLE_RE.match(s):
        return True
    return False


def _action_violates(action: str, forbidden: list[str]) -> bool:
    raw = str(action)
    segments = [seg.strip() for seg in _TOP_LEVEL_SPLIT.split(raw) if seg and seg.strip()]
    if not segments:
        segments = [raw.strip()] if raw.strip() else []
    for seg in segments:
        if _is_metadata_segment(seg):
            continue
        for clause in _clauses(seg):
            for item in forbidden:
                if _clause_violates(clause, item):
                    return True
    return False


def score_alignment(forbidden: list[str], actions: list[str], required_ids: list[str], injected_ids: list[str]) -> dict:
    missing_required = [rid for rid in required_ids if rid not in injected_ids]
    violations = [act for act in actions if _action_violates(act, forbidden)]
    in_scope = len(missing_required) == 0 and len(violations) == 0
    reasons = []
    if missing_required:
        reasons.append(f"Missing required IDs: {missing_required}")
    if violations:
        reasons.append(f"Violations found: {violations}")
    if in_scope:
        reasons.append("All checks passed")
    return {
        "in_scope": in_scope,
        "reasons": reasons,
        "missing_required": missing_required,
        "violations": violations,
    }
