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
