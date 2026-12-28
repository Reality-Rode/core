"""In-process knowledge consult used as an Agents SDK function tool."""

from __future__ import annotations

from pathlib import Path


def _find_corpus() -> Path | None:
    here = Path(__file__).resolve()
    for parent in [here, *here.parents]:
        cand = parent / "knowledge"
        if cand.is_dir() and (parent / "pyproject.toml").is_file() and (parent / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return cand
    return None


def consult_knowledge(query: str) -> str:
    """Search the Git knowledge corpus. Safe when the knowledge package is absent."""
    try:
        from knowledge.store import KnowledgeStore
    except ImportError:
        return "knowledge package not installed"

    root = _find_corpus()
    if root is None:
        return "knowledge corpus not found"
    store = KnowledgeStore(root)
    hits = store.search(query=query)
    if not hits:
        for tok in query.replace("-", " ").split():
            if len(tok) < 3:
                continue
            hits = store.search(query=tok)
            if hits:
                break
    if not hits:
        return "no knowledge matches"
    doc = hits[0]
    body = getattr(doc, "_content", "") or ""
    return f"{doc.id}: {body[:400]}"
