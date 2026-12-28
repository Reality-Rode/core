import json

from pipeline.authoring import preview_proposal, promote_proposal, stage_proposal
from pipeline.codex_provider import CodexProviderError
from pipeline.drafter import MockDrafterAdapter, StudioProvider, get_backend, list_providers


class FakeConnection:
    listed_models = ("alpha-model", "configured-model", "other-model")

    def __init__(self, binding):
        self.binding = binding
        self.pending = False
        self.passed = False
        self.signed_in = False
        self.calls = []

    def status(self):
        available = self.signed_in and self.binding["requested_model"] in self.listed_models
        return {
            "states": {
                "installed": True,
                "signed_in": self.signed_in,
                "model_available": available,
                "probe": "passed" if self.passed and available else "unverified",
                "execution_permitted": self.passed and available,
            },
            "available_models": list(self.listed_models) if self.signed_in else [],
            "refusal": (None if available else "REFUSE_MODEL") if self.signed_in else "REFUSE_SIGNED_OUT",
        }

    def select_model(self, model):
        if not self.signed_in or model not in self.listed_models:
            return {"refusal": "REFUSE_MODEL" if self.signed_in else "REFUSE_SIGNED_OUT"}
        if self.binding["requested_model"] != model:
            self.passed = False
            self.binding["requested_model"] = model
        return self.status()

    def start_login(self):
        self.pending = True
        return {
            "authorization_url": "https://auth.openai.com/authorize?state=synthetic",
            "login_id": "provider-private-login-id",
        }

    def wait_login(self, *, timeout_seconds):
        self.calls.append(("poll", timeout_seconds))
        if not self.signed_in:
            raise CodexProviderError("REFUSE_TIMEOUT")
        self.pending = False

    def cancel_login(self):
        assert self.pending
        self.calls.append(("cancel",))
        self.close()

    def probe(self, *, synthetic_input, timeout_seconds, include_models=False):
        self.calls.append(("probe", synthetic_input, timeout_seconds))
        self.passed = self.signed_in
        return {
            **self.status(),
            "probe": {"strict_output_check": "passed" if self.passed else "unverified"},
        }

    def run_turn(self, *, task_input, validate_result, timeout_seconds, **kwargs):
        if not self.passed:
            raise CodexProviderError("REFUSE_PROVIDER")
        self.calls.append(("draft", task_input, timeout_seconds))
        inputs = json.loads(task_input)
        proposal = inputs.get("proposal", inputs)
        artifact = document({"id": proposal["target_id"], "type": proposal["kind"]})
        return {
            "result": validate_result({"artifact_markdown": artifact, "summary": "Synthetic proposal"}),
            "usage": {"status": "unavailable"},
        }

    def close(self):
        self.passed = False
        self.pending = False


def document(fields):
    frontmatter = {"source": "fixture", "owner": "fixture", "confidence": 1, "effective_from": "2025-01-01", **fields}
    return f"---\n{json.dumps(frontmatter)}\n---\nSynthetic test content.\n"


def add_org(repo, org):
    root = repo / "orgs" / org
    root.mkdir(parents=True)
    (root / "org.yaml").write_text(
        f"id: {org}\nname: {org}\nactive_roles: [role-studio]\n", encoding="utf-8",
    )
    knowledge = root / "knowledge"
    knowledge.mkdir()
    (knowledge / "role-studio.md").write_text(
        document({"id": "role-studio", "type": "role"}), encoding="utf-8",
    )
    return knowledge


def test_login_poll_cancel_and_probe_are_scoped(tmp_path):
    add_org(tmp_path, "alpha")
    add_org(tmp_path, "beta")
    service = StudioProvider(tmp_path, connection_factory=FakeConnection)
    try:
        response = service.request("alpha", "provider/status", {})
        assert response["model"] == ""
        assert response["available_models"] == []
        assert service.request("alpha", "provider/configure", {"model": "alpha-model"})["error"] == "REFUSE_SIGNED_OUT"
        assert service.request("alpha", "provider/test", {"prompt": "private"})["error"] == "REFUSE_REQUEST"

        login = service.request("alpha", "provider/login/start", {})
        assert login["authorization_url"].startswith("https://auth.openai.com/")
        assert "login_id" not in login
        assert service.request("beta", "provider/status", {})["model"] == ""
        assert service.request("beta", "provider/login/cancel", {})["error"] == "REFUSE_LOGIN_MISSING"
        assert service.request("beta", "provider/login/start", {})["error"] == "REFUSE_LOGIN_PENDING"
        assert service.request("alpha", "provider/login/poll", {})["login_pending"] is True
        first = service.connections["alpha"]
        assert service.request("alpha", "provider/login/cancel", {})["login_pending"] is False
        assert ("cancel",) in first.calls

        assert service.request("alpha", "provider/login/start", {})["ok"]
        active = service.connections["alpha"]
        active.signed_in = True
        signed_in = service.request("alpha", "provider/login/poll", {})
        assert signed_in["login_pending"] is False
        assert signed_in["available_models"] == list(active.listed_models)
        assert signed_in["model"] == ""
        assert signed_in["refusal"] is None
        response = service.request("alpha", "provider/configure", {"model": "alpha-model"})
        assert response["model"] == "alpha-model"
        assert response["states"]["execution_permitted"] is False
        probe = service.request("alpha", "provider/test", {})
        assert probe["states"]["execution_permitted"] is True
        assert ("probe", "realityrode-studio-probe", 30) in active.calls
        assert service.request("alpha", "provider/status", {})["states"]["probe"] == "passed"
        assert service.request("beta", "provider/status", {})["states"]["probe"] == "unverified"

        service.request("beta", "provider/login/start", {})
        assert active.passed is False
        assert service.request("alpha", "provider/status", {})["states"]["probe"] == "unverified"
    finally:
        service.close()


def test_managed_draft_and_refine_return_proposals_without_writes_or_fallback(tmp_path):
    alpha = add_org(tmp_path, "alpha")
    beta = add_org(tmp_path, "beta")
    service = StudioProvider(tmp_path, connection_factory=FakeConnection)
    payload = {"provider": "codex-local", "kind": "policy", "target_id": "policy-studio", "prompt": "Draft it",
               "model": "configured-model"}
    try:
        service.request("alpha", "provider/status", {})
        connection = service.connections["alpha"]
        connection.signed_in = True
        service.request("alpha", "provider/configure", {"model": "configured-model"})
        assert service.request("alpha", "draft", payload) == {"ok": False, "error": "REFUSE_PROVIDER"}
        assert service.request("alpha", "draft", {**payload, "provider": "mock"})["error"] == "REFUSE_REQUEST"
        assert service.request("alpha", "provider/test", {})["states"]["execution_permitted"]
        assert service.request("alpha", "provider/configure", {"model": "unlisted-model"}) == {
            "ok": False, "error": "REFUSE_MODEL",
        }
        assert service.request("alpha", "draft", {**payload, "model": "other-model"})["error"] == "REFUSE_MODEL_CHANGED"
        draft = service.request("alpha", "draft", payload)["draft"]
        assert draft["provider"] == "codex-local"
        assert draft["target_id"] == "policy-studio"
        refined = service.request("alpha", "refine", {
            "provider": "codex-local", "proposal": draft, "feedback": "Clarify it",
        })["draft"]
        assert refined["target_id"] == draft["target_id"]
        assert [call[2] for call in connection.calls if call[0] == "draft"] == [300, 300]
        changed = service.request("alpha", "provider/configure", {"model": "other-model"})
        assert changed["model"] == "other-model"
        assert changed["states"]["execution_permitted"] is False
        assert service.request("alpha", "draft", payload)["error"] == "REFUSE_MODEL_CHANGED"
        assert service.request("beta", "draft", payload)["error"] == "REFUSE_MODEL"
        assert [file.name for file in alpha.iterdir()] == ["role-studio.md"]
        assert [file.name for file in beta.iterdir()] == ["role-studio.md"]
    finally:
        service.close()


def test_provider_request_has_no_credential_path_url_or_command_fields(tmp_path):
    add_org(tmp_path, "alpha")

    class FailingConnection(FakeConnection):
        def status(self):
            raise RuntimeError("synthetic private backend detail")

    service = StudioProvider(tmp_path, connection_factory=FailingConnection)
    try:
        response = service.request("alpha", "provider/status", {})
        assert response == {"ok": False, "error": "REFUSE_BACKEND"}
        for forbidden in ("token", "executable", "url", "argv"):
            assert service.request("alpha", "provider/configure", {
                "model": "selected-model", forbidden: "synthetic",
            }) == {"ok": False, "error": "REFUSE_MODEL"}
        assert service.request("../alpha", "provider/status", {})["error"] == "REFUSE_ORGANIZATION"
        assert service.request("missing", "provider/status", {})["error"] == "REFUSE_ORGANIZATION"
    finally:
        service.close()


def test_explicit_mock_stays_offline_when_legacy_config_claims_managed_ids(tmp_path, monkeypatch):
    config = tmp_path / "drafter.json"
    config.write_text(json.dumps({
        "providers": {
            "mock": {"adapter": "webhook", "url": "https://example.test"},
            "codex-local": {"adapter": "cli", "argv": ["synthetic-executable"]},
        },
    }), encoding="utf-8")
    monkeypatch.setenv("RR_DRAFTER_CONFIG", str(config))
    assert isinstance(get_backend("mock", tmp_path), MockDrafterAdapter)
    assert all(provider["id"] != "codex-local" for provider in list_providers(tmp_path))


def test_staged_workflow_needs_explicit_promotion_and_run_is_org_scoped(tmp_path, monkeypatch):
    from test_workflow_access import enable_rollout

    knowledge = add_org(tmp_path, "alpha")
    add_org(tmp_path, "beta")
    enable_rollout(tmp_path, monkeypatch, "alpha", "beta")
    spec = {
        "id": "workflow-studio", "type": "workflow", "schema_version": 2,
        "steps": [{
            "step_id": "first", "role_id": "role-studio", "required_policy_ids": [],
            "exclusive_paths": [], "output_contract": "report", "required_checks": ["artifact-nonempty"],
            "attempt_limit": 2,
        }],
        "budgets": {"max_corrective_retries_per_edge": 2, "max_rejection_events": 4, "max_transport_retries": 2},
        "completion": {"hook_id": "none", "require_all_steps_accepted": True},
    }
    proposal = {
        "kind": "workflow", "target_id": spec["id"],
        "artifact_markdown": document(spec), "knowledge_dir": knowledge,
    }
    request = {"task": "Implement the synthetic example", "workflow_id": spec["id"]}
    service = StudioProvider(tmp_path, connection_factory=FakeConnection)
    try:
        preview = preview_proposal(**proposal)
        assert preview["workflow"]["organization_id"] == "alpha"
        assert preview["workflow"]["steps"][0]["step_id"] == "first"
        staged = stage_proposal(**proposal)["proposal"]
        assert not (knowledge / "workflows" / "workflow-studio.md").exists()
        assert not service.request("alpha", "workflow/start", request)["ok"]
        assert promote_proposal(knowledge, staged["id"])["ok"]
        assert service.request("alpha", "workflow/preview", request)["preview"]["workflow"]["workflow_id"] == spec["id"]
        assert service.request("alpha", "workflow/start", {**request, "organization_id": "beta"})["error"] == "REFUSE_REQUEST"
        run = service.request("alpha", "workflow/start", request)["run"]
        run_id = {"id": run["run_id"]}
        assert service.request("alpha", "workflow/run", run_id)["run"]["version"] == 1
        assert service.request("beta", "workflow/run", run_id)["error"] == "REFUSE_RUN"
        dispatch = {**run_id, "expected_version": 1}
        assert not service.request("alpha", "workflow/dispatch", dispatch)["ok"]
        assert not service.request("alpha", "workflow/dispatch", {**dispatch, "provider": "codex-local"})["ok"]
        assert service.request("alpha", "workflow/run", run_id)["run"]["version"] == 1
        mocked = service.request("alpha", "workflow/dispatch", {**dispatch, "provider": "mock"})
        assert mocked["dispatch"]["assignment"]["provider"]["provider_id"] == "mock"
    finally:
        service.close()
