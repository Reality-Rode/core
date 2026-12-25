from pathlib import Path

from closedloop.closedloop import ProductionFailure, promote_proposal, write_proposal
from knowledge.store import KnowledgeStore

from pipeline.run_cases import run_cases


def test_auth_cases():
    recs = run_cases()
    by_id = {r["case_id"]: r for r in recs}
    assert by_id["auth-happy"]["passed"] is True
    assert by_id["auth-timeout"]["passed"] is False
    assert by_id["auth-happy"]["agent_id"] == "policy"
    assert any(s["name"] == "knowledge_consult" for s in by_id["auth-happy"]["spans"])


def test_promote_is_consultable(tmp_path: Path):
    failure = ProductionFailure(
        task_id="promo-topic",
        agent_id="policy",
        error="missing rule",
        timestamp="2026-01-01T00:00:00Z",
    )
    proposal = write_proposal(failure, tmp_path / "proposals")
    promoted = promote_proposal(proposal, tmp_path / "knowledge")
    store = KnowledgeStore(tmp_path / "knowledge")
    hits = store.search(query="promo-topic")
    assert promoted.exists()
    assert hits and hits[0].id.startswith("fix-promo-topic")
