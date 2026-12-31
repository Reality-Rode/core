"""Git-backed knowledge store."""
import re
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from .schema import KnowledgeDoc, validate_frontmatter


class KnowledgeStore:
    """Loads Markdown knowledge files from a directory; uses git for versioning."""

    def __init__(self, knowledge_dir: Path):
        self.knowledge_dir = Path(knowledge_dir).resolve()
        self._docs: dict[str, KnowledgeDoc] = {}
        self._superseded_ids: set[str] = set()
        self._load_all()

    def _load_all(self) -> None:
        self._docs.clear()
        self._superseded_ids.clear()
        if not self.knowledge_dir.exists():
            return
        # First pass: load all
        raw: dict[str, KnowledgeDoc] = {}
        for md_file in self.knowledge_dir.rglob("*.md"):
            if "proposals" in md_file.relative_to(self.knowledge_dir).parts:
                continue
            try:
                doc = self._parse_file(md_file)
                if doc.id not in raw or doc.effective_from > raw[doc.id].effective_from:
                    raw[doc.id] = doc
            except Exception:
                continue
        # Second pass: mark superseded
        for doc in raw.values():
            if doc.supersedes and doc.supersedes in raw:
                self._superseded_ids.add(doc.supersedes)
        self._docs = {k: v for k, v in raw.items() if k not in self._superseded_ids}

    def _parse_file(self, path: Path) -> KnowledgeDoc:
        content = path.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
        if not match:
            raise ValueError("No frontmatter")
        fm = yaml.safe_load(match.group(1)) or {}
        doc = validate_frontmatter(fm)
        doc._content = content[match.end():].strip()  # type: ignore[attr-defined]
        return doc

    def get(self, doc_id: str) -> Optional[KnowledgeDoc]:
        return self._docs.get(doc_id)

    def search(self, query: Optional[str] = None, tags: Optional[list[str]] = None) -> list[KnowledgeDoc]:
        results = list(self._docs.values())
        if tags:
            results = [d for d in results if any(t in d.tags for t in tags)]
        if query:
            q = query.lower()
            tokens = [t for t in q.replace("-", " ").split() if len(t) >= 3] or [q]
            def hit(doc: KnowledgeDoc) -> bool:
                blob = " ".join((doc.id, doc.title or "", doc.description or "",
                                 getattr(doc, "_content", "") or "")).lower()
                return any(tok in blob for tok in tokens)
            results = [d for d in results if hit(d)]
        return results

    def get_version_history(self, doc_id: str) -> list[dict]:
        """Thin per-doc git log (only that file's history)."""
        try:
            import git  # This import fails where Git is not on PATH. Only the history needs it.

            repo = git.Repo(self.knowledge_dir, search_parent_directories=True)
            # Find the file containing this doc id
            target_file = None
            for md in self.knowledge_dir.rglob("*.md"):
                if "proposals" in md.relative_to(self.knowledge_dir).parts:
                    continue
                if f"id: {doc_id}" in md.read_text(encoding="utf-8", errors="ignore"):
                    target_file = md
                    break
            if not target_file:
                return []
            commits = list(repo.iter_commits(paths=target_file, max_count=20))
            return [
                {"sha": c.hexsha, "message": c.message.strip()[:200], "author": c.author.name, "date": str(c.committed_datetime)}
                for c in commits
            ]
        except Exception:
            return []

    def prefers_current(self, doc_id: str) -> bool:
        doc = self.get(doc_id)
        return bool(doc and (doc.effective_to is None or doc.effective_to >= date.today()))
