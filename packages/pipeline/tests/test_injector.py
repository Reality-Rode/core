import pytest
from pathlib import Path
from pipeline.injector import build_pack


def _find_knowledge_dir(start: Path) -> Path:
    for parent in [start] + list(start.parents):
        if (parent / "knowledge" / "policy-auth.md").exists():
            return parent / "knowledge"
    raise FileNotFoundError("knowledge/policy-auth.md not found in parents")


def test_planner_pack_does_not_include_billing_only(tmp_path: Path):
    (tmp_path / "role-planner.md").write_text("""---
id: planner
type: role
allowed_tags: [planning]
---
""")
    (tmp_path / "billing.md").write_text("""---
id: billing-note
type: note
tags: [billing]
---
billing content
""")
    pack = build_pack(tmp_path, "planner", "plan something")
    ids = [i["id"] for i in pack["injected"]]
    assert "billing-note" not in ids


def test_required_included_even_if_budget_zero(tmp_path: Path):
    (tmp_path / "role-dev.md").write_text("""---
id: dev
type: role
required_ids: [core-note]
allowed_tags: []
---
""")
    (tmp_path / "core-note.md").write_text("""---
id: core-note
type: note
---
core
""")
    pack = build_pack(tmp_path, "dev", "dev task", budget_notes=0)
    assert "core-note" in pack["injected_ids"]
    assert pack["required_ids"] == ["core-note"]
    assert len([x for x in pack["injected"] if x["id"] != "dev"]) == 1


def test_missing_role_returns_false(tmp_path: Path):
    pack = build_pack(tmp_path, "nope", "task")
    assert pack["ok"] is False
    assert pack["error"] == "missing role"


def test_superseded_omitted(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
allowed_tags: [x]
---
""")
    (tmp_path / "old.md").write_text("""---
id: old
type: note
supersedes: old
tags: [x]
---
""")
    (tmp_path / "new.md").write_text("""---
id: new
type: note
supersedes: old
tags: [x]
---
""")
    pack = build_pack(tmp_path, "r", "t")
    assert "old" in pack["omitted_ids"]
    assert "new" in pack["injected_ids"]


def test_handoff_passed_through(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
---
""")
    pack = build_pack(tmp_path, "r", "t", handoff="hello")
    assert pack["handoff"] == "hello"


def test_role_forbidden_list(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
forbidden: [edit-code]
---
""")
    pack = build_pack(tmp_path, "r", "t")
    assert pack["forbidden"] == ["edit-code"]


def test_effective_to_date_object_or_future(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
allowed_tags: [x]
---
""")
    (tmp_path / "future.md").write_text("""---
id: future
type: note
effective_to: 2099-01-01
tags: [x]
---
""")
    pack = build_pack(tmp_path, "r", "t")
    assert "future" in pack["injected_ids"]


def test_planner_auth_header_injects_required_policy_auth_but_not_rate_limit():
    # role-planner now requires policy-auth, so it is admitted via required_ids.
    # The gating invariant still holds for fact-rate-limit, which the planner
    # neither requires nor allows by tag, even though the task mentions "auth".
    real = _find_knowledge_dir(Path(__file__))
    pack = build_pack(real, "role-planner", "fix the auth header")
    assert pack["ok"] is True
    assert pack["injected_ids"][0] == "role-planner"
    assert "policy-auth" in pack["injected_ids"]
    assert "policy-auth" not in pack["omitted_ids"]
    assert "fact-rate-limit" not in pack["injected_ids"]
    assert "fact-rate-limit" in pack["omitted_ids"]
    assert pack["required_ids"] == ["policy-auth"]


def test_task_words_rank_allowed_notes_only(tmp_path: Path):
    (tmp_path / "role-planner.md").write_text("""---
id: role-planner
type: role
allowed_tags: [planning]
---
""")
    (tmp_path / "a-note.md").write_text("""---
id: a-note
type: note
tags: [planning]
---
general planning
""")
    (tmp_path / "b-note.md").write_text("""---
id: b-note
type: note
tags: [planning, roadmap]
---
roadmap planning
""")
    (tmp_path / "auth-note.md").write_text("""---
id: policy-auth
type: note
tags: [auth]
---
auth policy
""")
    pack = build_pack(tmp_path, "role-planner", "fix the auth roadmap", budget_notes=1)
    assert pack["injected_ids"] == ["role-planner", "b-note"]
    assert "policy-auth" not in pack["injected_ids"]
    assert "policy-auth" in pack["omitted_ids"]
    assert "a-note" in pack["omitted_ids"]


def test_effective_from_future_and_expired_required_omitted(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
required_ids: [req-active, req-future, req-expired]
allowed_tags: [x]
---
""")
    (tmp_path / "req-active.md").write_text("""---
id: req-active
type: policy
effective_from: 2020-01-01
effective_to: 2099-01-01
---
active policy
""")
    (tmp_path / "req-future.md").write_text("""---
id: req-future
type: policy
effective_from: 2099-01-01
---
future policy
""")
    (tmp_path / "req-expired.md").write_text("""---
id: req-expired
type: policy
effective_to: 2020-01-01
---
expired policy
""")
    (tmp_path / "note-future.md").write_text("""---
id: note-future
type: note
effective_from: 2099-01-01
tags: [x]
---
future note
""")
    pack = build_pack(tmp_path, "r", "task")
    assert "req-active" in pack["injected_ids"]
    assert "req-future" not in pack["injected_ids"]
    assert "req-future" in pack["omitted_ids"]
    assert "req-expired" not in pack["injected_ids"]
    assert "req-expired" in pack["omitted_ids"]
    assert "note-future" not in pack["injected_ids"]
    assert "note-future" in pack["omitted_ids"]


def test_future_superseding_doc_does_not_suppress_active_note(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
allowed_tags: [x]
---
""")
    (tmp_path / "current.md").write_text("""---
id: current
type: note
effective_from: 2020-01-01
tags: [x]
---
current guidance
""")
    (tmp_path / "future-v2.md").write_text("""---
id: future-v2
type: note
effective_from: 2099-01-01
supersedes: current
tags: [x]
---
future replacement
""")
    pack = build_pack(tmp_path, "r", "task")
    assert "current" in pack["injected_ids"]
    assert "future-v2" in pack["omitted_ids"]


def test_handoff_and_stem_overlap_rank_allowed_notes_only(tmp_path: Path):
    (tmp_path / "role-impl.md").write_text("""---
id: role-impl
type: role
allowed_tags: [implementation]
---
""")
    (tmp_path / "a-note.md").write_text("""---
id: note-alpha
type: note
tags: [implementation]
---
General implementation guidelines.
""")
    (tmp_path / "b-note.md").write_text("""---
id: note-beta
type: note
tags: [implementation]
---
Cursor pagination guide for listing endpoints.
""")
    (tmp_path / "disallowed.md").write_text("""---
id: note-secret-pagination
type: note
tags: [billing]
---
Cursor pagination for billing invoices.
""")
    pack = build_pack(
        tmp_path,
        "role-impl",
        "complete the next step",
        handoff="Add paginated cursor support to the list API.",
        budget_notes=1,
    )
    assert pack["injected_ids"] == ["role-impl", "note-beta"]
    assert "note-alpha" in pack["omitted_ids"]
    assert "note-secret-pagination" in pack["omitted_ids"]


def test_domain_synonym_expansion_ranks_relevant_note(tmp_path: Path):
    (tmp_path / "role-impl.md").write_text("""---
id: role-impl
type: role
allowed_tags: [implementation]
---
""")
    (tmp_path / "a-caching.md").write_text("""---
id: note-caching
type: note
tags: [implementation]
---
In-memory response caching policy.
""")
    (tmp_path / "b-migrations.md").write_text("""---
id: note-migrations
type: note
tags: [implementation]
---
Safe zero-downtime migration checklist.
""")
    pack = build_pack(
        tmp_path,
        "role-impl",
        "Add a new nullable column via alter table schema change",
        budget_notes=1,
    )
    assert pack["injected_ids"] == ["role-impl", "note-migrations"]
    assert "note-caching" in pack["omitted_ids"]
def test_transitive_supersession_through_expired_intermediate(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
allowed_tags: [x]
---
""")
    (tmp_path / "v1.md").write_text("""---
id: v1
type: note
effective_from: 2020-01-01
tags: [x]
---
original guidance
""")
    (tmp_path / "v2.md").write_text("""---
id: v2
type: note
effective_from: 2020-01-01
effective_to: 2020-06-01
supersedes: v1
tags: [x]
---
expired intermediate
""")
    (tmp_path / "v3.md").write_text("""---
id: v3
type: note
effective_from: 2020-01-01
supersedes: v2
tags: [x]
---
current guidance
""")
    pack = build_pack(tmp_path, "r", "task")
    assert "v3" in pack["injected_ids"]
    assert "v2" not in pack["injected_ids"]
    assert "v1" not in pack["injected_ids"]
    assert "v1" in pack["omitted_ids"]
    assert "v2" in pack["omitted_ids"]


def test_supersession_cycle_is_safe_and_future_doc_does_not_hide_active(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
allowed_tags: [x]
---
""")
    (tmp_path / "v1.md").write_text("""---
id: v1
type: note
effective_from: 2020-01-01
supersedes: v2
tags: [x]
---
older
""")
    (tmp_path / "v2.md").write_text("""---
id: v2
type: note
effective_from: 2020-01-01
effective_to: 2020-06-01
supersedes: v1
tags: [x]
---
expired cycle partner
""")
    (tmp_path / "v3.md").write_text("""---
id: v3
type: note
effective_from: 2020-01-01
supersedes: v2
tags: [x]
---
active replacement
""")
    (tmp_path / "v4.md").write_text("""---
id: v4
type: note
effective_from: 2099-01-01
supersedes: v3
tags: [x]
---
future replacement
""")
    pack = build_pack(tmp_path, "r", "task")
    assert "v3" in pack["injected_ids"]
    assert "v4" not in pack["injected_ids"]
    assert "v1" not in pack["injected_ids"]
    assert "v2" not in pack["injected_ids"]


def test_filtered_required_ids_are_not_duplicated_in_omitted(tmp_path: Path):
    (tmp_path / "role-r.md").write_text("""---
id: r
type: role
required_ids: [req-expired, req-superseded]
allowed_tags: [x]
---
""")
    (tmp_path / "req-expired.md").write_text("""---
id: req-expired
type: policy
effective_to: 2020-01-01
tags: [x]
---
expired required
""")
    (tmp_path / "req-superseded.md").write_text("""---
id: req-superseded
type: policy
effective_from: 2020-01-01
tags: [x]
---
superseded required
""")
    (tmp_path / "req-new.md").write_text("""---
id: req-new
type: policy
effective_from: 2020-01-01
supersedes: req-superseded
tags: [x]
---
replacement required
""")
    pack = build_pack(tmp_path, "r", "task")
    assert "req-expired" not in pack["injected_ids"]
    assert "req-superseded" not in pack["injected_ids"]
    assert "req-expired" in pack["omitted_ids"]
    assert "req-superseded" in pack["omitted_ids"]
    assert len(pack["omitted_ids"]) == len(set(pack["omitted_ids"]))
