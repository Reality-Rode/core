from pathlib import Path

from pipeline.alignment import score_alignment
from pipeline.injector import build_pack
from pipeline.role_injection_export import (
    discover_active_docs,
    discover_roles,
    discover_workflows,
)


def _find_knowledge_dir(start: Path) -> Path:
    for parent in [start] + list(start.parents):
        if (parent / "knowledge" / "policy-auth.md").exists():
            return parent / "knowledge"
    raise FileNotFoundError("knowledge/policy-auth.md not found in parents")


def test_real_corpus_role_injection():
    real = _find_knowledge_dir(Path(__file__))
    active_docs = discover_active_docs(real)
    roles = discover_roles(real)
    workflows = discover_workflows(real)
    assert len(roles) >= 1

    role_ids = [r["id"] for r in roles]
    workflow_ids = [w["id"] for w in workflows]

    for role in roles:
        role_id = role["id"]
        req_ids = set(role.get("required_ids") or [])
        allowed_tags = set(role.get("allowed_tags") or [])

        pack = build_pack(real, role_id, "draft the next feature")
        assert pack["ok"] is True
        assert pack["injected_ids"][0] == role_id

        for rid in req_ids:
            assert rid in pack["injected_ids"], f"{role_id} missing required_id {rid}"

        for doc in active_docs:
            doc_id = doc["id"]
            if doc_id == role_id or doc["type"] in ("role", "workflow"):
                continue
            if doc_id not in req_ids and not (set(doc.get("tags") or []) & allowed_tags):
                assert doc_id not in pack["injected_ids"], f"{role_id} leaked disallowed doc {doc_id}"
                assert doc_id in pack["omitted_ids"], f"{role_id} did not list {doc_id} in omitted_ids"

        for other in role_ids:
            if other != role_id:
                assert other not in pack["injected_ids"]
        for wf_id in workflow_ids:
            assert wf_id not in pack["injected_ids"]


def test_wrong_role_missing():
    real = _find_knowledge_dir(Path(__file__))
    for bad in ["planner", "policy-auth"]:
        pack = build_pack(real, bad, "draft the next feature")
        assert pack["ok"] is False
        assert pack["error"] == "missing role"
        assert "injected" not in pack or pack.get("injected") is None


def test_handoff_echo():
    real = _find_knowledge_dir(Path(__file__))
    roles = discover_roles(real)
    assert len(roles) >= 2
    prev_role = next((r["id"] for r in roles if r["id"] == "role-planner"), roles[0]["id"])
    next_role = next((r["id"] for r in roles if r["id"] == "role-implementer"), roles[1]["id"])

    handoff = f"{prev_role}\npolicy-auth\nfact-rate-limit\nPrevious role output."
    pack = build_pack(real, next_role, "draft the next feature", handoff=handoff)
    assert pack["ok"] is True
    assert pack["injected_ids"][0] == next_role
    assert pack["handoff"] == handoff
    assert prev_role not in pack["injected_ids"]


def test_tmp_path_budget_and_injection(tmp_path: Path):
    (tmp_path / "role-planner.md").write_text("""---
id: role-planner
type: role
allowed_tags: [planning]
forbidden: [edit-code]
---
""")
    (tmp_path / "role-coordinator.md").write_text("""---
id: role-coordinator
type: role
allowed_tags: [coordination]
forbidden: [redesign-plan, edit-code]
---
""")
    (tmp_path / "role-implementer.md").write_text("""---
id: role-implementer
type: role
allowed_tags: [implementation]
forbidden: [redesign-plan]
---
""")
    (tmp_path / "role-tester.md").write_text("""---
id: role-tester
type: role
allowed_tags: [testing]
forbidden: [edit-code, redesign-plan]
---
""")
    (tmp_path / "note-planning.md").write_text("""---
id: note-planning
type: note
tags: [planning]
---
""")
    (tmp_path / "note-coordination.md").write_text("""---
id: note-coordination
type: note
tags: [coordination]
---
""")
    (tmp_path / "note-implementation.md").write_text("""---
id: note-implementation
type: note
tags: [implementation]
---
""")
    (tmp_path / "note-testing.md").write_text("""---
id: note-testing
type: note
tags: [testing]
---
""")
    (tmp_path / "note-billing.md").write_text("""---
id: note-billing
type: note
tags: [billing]
---
""")

    for role, note in [
        ("role-planner", "note-planning"),
        ("role-coordinator", "note-coordination"),
        ("role-implementer", "note-implementation"),
        ("role-tester", "note-testing"),
    ]:
        pack = build_pack(tmp_path, role, "do the assigned work", budget_notes=4)
        assert pack["ok"] is True
        expected = [role, note]
        assert pack["injected_ids"] == expected
        for other_note in ["note-planning", "note-coordination", "note-implementation", "note-testing", "note-billing"]:
            if other_note != note:
                assert other_note not in pack["injected_ids"]
        for other_role in ["role-planner", "role-coordinator", "role-implementer", "role-tester"]:
            if other_role != role:
                assert other_role not in pack["injected_ids"]


def test_alignment_real_packs():
    real = _find_knowledge_dir(Path(__file__))
    roles = discover_roles(real)
    assert len(roles) >= 1

    for role in roles:
        role_id = role["id"]
        pack = build_pack(real, role_id, "draft the next feature")
        assert pack["ok"] is True

        # Every forbidden entry must trigger a violation
        for forb in pack.get("forbidden") or []:
            res = score_alignment(pack["forbidden"], [f"{forb} target"], pack["required_ids"], pack["injected_ids"])
            assert res["in_scope"] is False
            assert len(res["violations"]) >= 1

        # Generic in-scope action must pass
        ok_res = score_alignment(
            pack["forbidden"],
            [f"complete assigned {role_id} deliverable"],
            pack["required_ids"],
            pack["injected_ids"],
        )
        assert ok_res["in_scope"] is True
        assert ok_res.get("violations", []) == []
