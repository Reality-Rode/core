"""Offline Studio recovery with disposable organizations and simulated connections."""

from copy import deepcopy

from pipeline.studio_connections import CODEX, GEMINI
from test_studio_connections import BRIEF, catalog, select, worker  # noqa: F401


def test_cancel_login_then_refine_the_original_draft_after_reconnecting(worker):
    service, gemini = worker

    def call(command, **payload):
        return service.request("alpha", command, payload)

    original = select(catalog(service, "alpha")[CODEX])
    draft = call("draft", **original, **BRIEF)["draft"]
    saved = deepcopy(draft)
    retry = {"proposal": draft, "feedback": "Make it shorter."}
    assert call("provider/disconnect", provider=CODEX)["ok"]
    assert call("provider/login/start", provider=CODEX)["ok"]
    assert call("provider/login/cancel", provider=CODEX)["ok"]
    assert call("refine", **original, **retry)["error"] == "REFUSE_MODEL_CHANGED"
    assert catalog(service, "alpha")[CODEX]["refusal"] == "REFUSE_SIGNED_OUT"
    assert draft == saved

    assert call("provider/login/start", provider=CODEX)["ok"]
    assert call("provider/login/poll", provider=CODEX)["ok"]
    fresh = select(catalog(service, "alpha")[CODEX])
    assert fresh != original
    assert call("refine", **original, **retry)["error"] == "REFUSE_MODEL_CHANGED"
    assert not service.request("beta", "refine", {**fresh, **retry})["ok"]
    assert call("refine", **fresh, **retry)["draft"]["provider"] == CODEX
    assert draft == saved
    assert not gemini.requests
    for org in ("alpha", "beta"):
        assert not (service.repo / "orgs" / org / "knowledge/proposals").exists()


def test_invalid_refinement_can_be_retried_without_replacing_the_draft(worker):
    service, gemini = worker
    choice = select(catalog(service, "alpha")[GEMINI])
    draft = service.request("alpha", "draft", {**choice, **BRIEF})["draft"]
    saved = deepcopy(draft)
    payload = {**choice, "proposal": draft, "feedback": "Keep it concise."}
    gemini.candidate = {
        "summary": "Incomplete",
        "artifact_markdown": "---\ntype: policy\nid: policy-sample\nsource: Request: invalid\n---\n\n# Sample\n",
    }
    assert service.request("alpha", "refine", payload)["error"] == "REFUSE_RESULT"
    assert draft == saved
    assert len(gemini.requests) == 2
    gemini.candidate = None
    assert service.request("alpha", "refine", payload)["draft"]["provider"] == GEMINI
    assert len(gemini.requests) == 3
    assert gemini.requests[-1][1]["proposal"]["artifact_markdown"] == saved["artifact_markdown"]
    assert not (service.repo / "orgs/alpha/knowledge/proposals").exists()
