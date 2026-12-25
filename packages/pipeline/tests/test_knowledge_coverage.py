"""CI contract test: every active role and policy validates, resolves refs, and lands in evals & traces."""

from __future__ import annotations

import json
from pathlib import Path

from knowledge.schema import validate_frontmatter
from pipeline.export_ui import export_ui
from pipeline.role_injection_export import (
    _find_knowledge_dir,
    discover_active_docs,
    discover_policies,
    discover_roles,
    discover_workflows,
)


def test_all_active_roles_and_policies_validate_and_resolve_refs() -> None:
    kdir = _find_knowledge_dir()
    active_docs = discover_active_docs(kdir)
    active_ids = {d["id"] for d in active_docs}

    roles = discover_roles(kdir)
    policies = discover_policies(kdir)
    workflows = discover_workflows(kdir)

    assert len(roles) >= 1, "Expected at least one active role in knowledge/"
    assert len(policies) >= 1, "Expected at least one active policy in knowledge/"

    for doc in roles + policies:
        validated = validate_frontmatter(doc["frontmatter"])
        assert validated.id == doc["id"]
        for rid in doc.get("required_ids") or []:
            assert rid in active_ids, f"{doc['id']} references missing required_id: {rid}"

    role_ids = {r["id"] for r in roles}
    for wf in workflows:
        validate_frontmatter(wf["frontmatter"])
        for step_role in wf.get("steps") or []:
            assert step_role in role_ids, f"Workflow {wf['id']} step '{step_role}' is not an active role"


def test_all_active_roles_and_policies_appear_in_exported_evals_and_traces(tmp_path: Path) -> None:
    kdir = _find_knowledge_dir()
    roles = discover_roles(kdir)
    policies = discover_policies(kdir)

    export_ui(tmp_path, data_dir=tmp_path / "no-live-data", knowledge_dir=kdir)

    evals = json.loads((tmp_path / "evals.json").read_text(encoding="utf-8"))
    traces = json.loads((tmp_path / "traces.json").read_text(encoding="utf-8"))

    eval_agents = {e["agent_id"] for e in evals}
    trace_agents = {t.get("agent_id") for t in traces}

    for doc in roles + policies:
        doc_id = doc["id"]
        assert doc_id in eval_agents, f"Active {doc['type']} '{doc_id}' missing from evals.json"
        assert doc_id in trace_agents, f"Active {doc['type']} '{doc_id}' missing from traces.json"
