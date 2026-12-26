"""Store, search, supersedes tests (in-process, no net)."""
from pathlib import Path
import tempfile
import shutil

import pytest

from knowledge.store import KnowledgeStore


@pytest.fixture
def sample_store(tmp_path):
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    (kdir / "doc1.md").write_text("""---
id: doc1
type: fact
source: test
owner: tester
confidence: 0.85
effective_from: 2026-01-01
tags: ["test"]
---

Content one.
""")
    (kdir / "doc2.md").write_text("""---
id: doc2
type: policy
source: test
owner: tester
confidence: 0.9
effective_from: 2026-02-01
supersedes: doc1
tags: ["test"]
---

Superseding content.
""")
    return KnowledgeStore(kdir)


def test_load_and_get(sample_store):
    assert sample_store.get("doc2") is not None
    assert sample_store.get("doc1") is None  # superseded by doc2


def test_search(sample_store):
    res = sample_store.search(tags=["test"])
    assert len(res) == 1  # only current (doc2)
    assert res[0].id == "doc2"
    res2 = sample_store.search(query="superseding")
    assert len(res2) == 1


def test_prefers_current(sample_store):
    assert sample_store.prefers_current("doc2")
    assert sample_store.get("doc1") is None


def test_proposals_dir_excluded(tmp_path):
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    (kdir / "active.md").write_text("""---
id: policy-active
type: policy
source: test
owner: tester
confidence: 0.9
effective_from: 2026-01-01
tags: ["security"]
---

Active policy.
""")
    prop_dir = kdir / "proposals" / "prop-1"
    prop_dir.mkdir(parents=True)
    (prop_dir / "artifact.md").write_text("""---
id: policy-staged
type: policy
source: test
owner: tester
confidence: 0.9
effective_from: 2026-01-01
tags: ["security"]
---

Staged proposal should never be loaded as active knowledge.
""")
    (kdir / "proposals" / "legacy.md").write_text("""---
id: policy-legacy-proposal
type: policy
source: test
owner: tester
confidence: 0.9
effective_from: 2026-01-01
tags: ["security"]
---

Legacy flat proposal note.
""")

    store = KnowledgeStore(kdir)
    assert store.get("policy-active") is not None
    assert store.get("policy-staged") is None
    assert store.get("policy-legacy-proposal") is None
    assert [d.id for d in store.search(tags=["security"])] == ["policy-active"]
