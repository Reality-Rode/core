"""End-to-end worker contract with two independently signed-in, synthetic accounts."""

import json
from uuid import uuid4

import pytest

from pipeline import workflow_access
from pipeline.drafter import StudioProvider, get_backend, list_providers
from pipeline.studio_connections import CODEX, GEMINI, SELECTION
from pipeline.wizard_plan import GeneratedWizardPlan
from test_shadow_interview import _candidate, _request
from test_wizard_plan import PLAN
from test_workflow_provider_api import FakeConnection, add_org, document
from test_workflow_proposal import suggestion


class LocalCodex(FakeConnection):
    def __init__(self, binding):
        super().__init__(binding)
        self.signed_in = True
        self.revision = uuid4().hex

    def run_turn(self, *, task_input, validate_result, **kwargs):
        if "artifact_markdown" in json.loads(task_input):
            assert self.passed
            self.calls.append(("schema", kwargs["output_schema"]))
            return {"result": validate_result(json.loads(task_input)), "usage": {"status": "unavailable"}}
        return super().run_turn(task_input=task_input, validate_result=validate_result, **kwargs)


class Gemini:
    def __init__(self):
        self.revision = uuid4().hex
        self.models = ["configured-model", "gemini-example"]
        self.probes = []
        self.schema_checks = []
        self.fail_schema = False
        self.requests = []
        self.login_count = 0
        self.candidate = None

    def status(self):
        return {
            "states": {"installed": True, "signed_in": bool(self.revision)},
            "available_models": self.models, "refusal": None if self.revision else "REFUSE_SIGNED_OUT",
        }

    def refresh(self):
        return self.status()

    def start_login(self):
        self.login_count += 1
        return {"authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?state=synthetic"}

    def cancel_login(self):
        pass

    def wait_login(self, *, timeout_seconds):
        self.revision = uuid4().hex

    def close(self):
        self.revision = ""

    def probe(self, *, model, expected_revision, timeout_seconds):
        assert expected_revision == self.revision
        self.probes.append(model)
        return {"usage": {"status": "unavailable"}}

    def run_turn(self, *, model, expected_revision, role_pack, task_input, output_schema, validate_result, timeout_seconds):
        assert expected_revision == self.revision
        inputs = json.loads(task_input)
        if role_pack.startswith("Return the supplied sample"):
            self.schema_checks.append((model, output_schema, inputs))
            result = validate_result({} if self.fail_schema else inputs)
            return {"result": result, "usage": {"status": "unavailable"}}
        self.requests.append((model, inputs))
        proposal = inputs.get("proposal", inputs)
        candidate = self.candidate
        if candidate is None:
            content = document({"type": proposal["kind"], "id": proposal["target_id"]})
            candidate = {"artifact_markdown": content, "summary": "Gemini proposal"}
        return {"result": validate_result(candidate), "usage": {"status": "unavailable"}}


def catalog(service, org="default"):
    reply = service.request(org, "provider/catalog", {})
    assert reply["ok"] and [row["provider"] for row in reply["providers"]] == [CODEX, GEMINI, "claude-code", "claude-local"], reply
    return {row["provider"]: row for row in reply["providers"]}


def select(row, model="configured-model"):
    item = next(m for m in row["models"] if m["model"] == model)
    return {key: item[key] for key in SELECTION}


BRIEF = {"kind": "policy", "target_id": "policy-sample", "prompt": "Protect the flower beds."}


@pytest.fixture
def worker(tmp_path, monkeypatch):
    repo = tmp_path / "engine"
    repo.mkdir()
    profile = tmp_path / "home" / ".reality-rode"
    profile.parent.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    add_org(repo, "alpha")
    add_org(repo, "beta")
    gemini = Gemini()
    service = StudioProvider(repo, connection_factory=LocalCodex, gemini_provider=gemini)
    yield service, gemini
    service.close()


def test_switch_across_providers_and_refine_without_relogin_or_mutating_workflow_model(worker):
    service, gemini = worker
    call = lambda cmd, body: service.request("alpha", cmd, body)
    assert call("provider/configure", {"model": "alpha-model"})["ok"]
    assert call("provider/test", {})["ok"]
    execution = service.connections["alpha"]
    rows = catalog(service, "alpha")
    a, b = select(rows[CODEX]), select(rows[GEMINI])
    assert a["model"] == b["model"] and a["choice"] != b["choice"]
    first = call("draft", {**a, **BRIEF})
    assert first["source"] == {"provider": CODEX, "model": a["model"]}
    revised = call("refine", {**b, "proposal": first["draft"], "feedback": "Keep it brief."})
    assert revised["draft"]["provider"] == GEMINI
    assert revised["source"] == {"provider": GEMINI, "model": b["model"]}
    assert gemini.requests[0][1]["proposal"]["artifact_markdown"] == first["draft"]["artifact_markdown"]
    assert not {"choice", "revision", "model"} & gemini.requests[0][1].keys()
    final = call("refine", {**a, "proposal": revised["draft"], "feedback": "Add an example."})
    assert final["draft"]["provider"] == CODEX
    assert call("draft", {**b, **BRIEF})["ok"]
    assert [item[0] for item in gemini.schema_checks] == [b["model"]] and gemini.login_count == 0
    client = service.generation.codex["alpha"].client
    assert [c[0] for c in client.calls] == ["probe", "schema", "draft", "draft"]
    assert execution.passed and execution.binding["requested_model"] == "alpha-model"
    assert service.models == {"alpha": "alpha-model"}
    assert first["draft"]["provider"] == CODEX
    assert not (service.repo / "orgs/alpha/knowledge/proposals").exists()


def test_selected_routes_accept_only_current_scoped_choices(worker):
    service, gemini = worker
    rows = catalog(service, "alpha")
    b = select(rows[GEMINI])
    for change in ({"model": "gemini-example"}, {"revision": "expired"}, {"choice": "forged"},
                   {"provider": CODEX}, {"provider": "cli"}, {"choice": None}, {"url": "https://other.invalid"}):
        assert not service.request("alpha", "draft", {**BRIEF, **b, **change})["ok"]
    assert not service.request("alpha", "draft", {**BRIEF, "provider": GEMINI})["ok"]
    assert not service.request("beta", "draft", {**BRIEF, **b})["ok"]
    restarted = StudioProvider(service.repo, connection_factory=LocalCodex, gemini_provider=gemini)
    catalog(restarted, "alpha")
    assert not restarted.request("alpha", "draft", {**BRIEF, **b})["ok"]
    gemini.models.remove(b["model"])
    assert service.request("alpha", "draft", {**BRIEF, **b})["error"] == "REFUSE_MODEL_CHANGED"
    gemini.models.append(b["model"])
    gemini.revision = uuid4().hex
    assert service.request("alpha", "draft", {**BRIEF, **b})["error"] == "REFUSE_ACCOUNT_CHANGED"
    a = select(rows[CODEX])
    client = service.generation.codex["alpha"].client
    client.revision = uuid4().hex
    assert service.request("alpha", "draft", {**BRIEF, **a})["error"] == "REFUSE_ACCOUNT_CHANGED"
    assert not gemini.requests and not gemini.probes and not client.calls


def test_planning_shadowing_and_workflow_use_local_validators(worker):
    service, gemini = worker
    b = select(catalog(service)[GEMINI], "gemini-example")
    gemini.candidate = PLAN
    request = {**b, "description": "  Design a small team  "}
    for invalid in ({"folder": "private"}, {"description": " "}, {"description": "X" * 4001}):
        assert not service.request("default", "project/plan", {**request, **invalid})["ok"]
    assert not gemini.requests and not gemini.probes
    reply = service.request("default", "project/plan", request)
    assert reply["plan"] == PLAN and reply["source"]["provider"] == GEMINI
    assert gemini.requests == [("gemini-example", {"description": "Design a small team"})]
    gemini.candidate = {**PLAN, "roles": []}
    assert service.request("default", "project/plan", request)["error"] == "REFUSE_RESULT"
    gemini.candidate = _candidate()
    result = service.request("default", "shadow/scenarios", {**_request(), **b})
    assert result["scenarios"] == gemini.candidate["scenarios"]
    assert "prior answer" not in json.dumps(gemini.requests[-1])
    choice = select(catalog(service, "alpha")[GEMINI])
    gemini.candidate = suggestion(["role-studio"])
    body = {**choice, "prompt": "Review it", "kind": "workflow", "target_id": "workflow-review"}
    workflow = service.request("alpha", "draft", body)
    assert workflow["draft"]["provider"] == GEMINI
    assert "role-studio" in workflow["draft"]["artifact_markdown"]
    gemini.candidate = suggestion(["role-foreign"])
    assert service.request("alpha", "draft", body)["error"] == "REFUSE_WORKFLOW_DRAFT"
    assert len(gemini.schema_checks) == 3
    assert "role-studio" not in json.dumps(gemini.schema_checks)
    assert "role-studio" in gemini.requests[-1][1]["knowledge_ids"]["roles"]


def test_each_schema_must_pass_before_content_and_failed_checks_are_not_cached(worker):
    service, gemini = worker
    route = select(catalog(service)[GEMINI])
    assert service.request("default", "provider/test", route)["ok"]
    assert service.request("default", "draft", {**BRIEF, **route})["ok"]
    gemini.fail_schema = True
    plan = {**route, "description": "private project details"}
    assert service.request("default", "project/plan", plan)["error"] == "REFUSE_RESULT"
    assert len(gemini.requests) == 1
    assert "private project details" not in json.dumps(gemini.schema_checks)
    _, schema, example = gemini.schema_checks[-1]
    assert schema == GeneratedWizardPlan.model_json_schema()
    assert GeneratedWizardPlan.model_validate(example).model_dump() == example
    gemini.fail_schema = False
    gemini.candidate = PLAN
    for _ in range(2):
        assert service.request("default", "project/plan", plan)["ok"]
    assert len(gemini.schema_checks) == 3
    assert len(gemini.requests) == 3


def test_model_mismatch_discards_previous_schema_proof(worker, monkeypatch):
    service, gemini = worker
    route = select(catalog(service)[GEMINI])
    payload = {**BRIEF, **route}
    assert service.request("default", "draft", payload)["ok"]

    def wrong_model(**kwargs):
        raise ValueError("REFUSE_MODEL")

    with monkeypatch.context() as change:
        change.setattr(gemini, "run_turn", wrong_model)
        assert service.request("default", "draft", payload)["error"] == "REFUSE_MODEL"
    assert service.request("default", "draft", payload)["ok"]
    assert len(gemini.schema_checks) == 2


def test_login_and_disconnect_are_independent_and_org_scoped(worker):
    service, gemini = worker
    rows = catalog(service)
    a, b = select(rows[CODEX]), select(rows[GEMINI])
    for route in (a, b):
        assert service.request("default", "provider/test", route)["ok"]
    provider = {"provider": GEMINI}
    assert service.request("default", "provider/login/start", provider)["login_pending"]
    assert not service.request("beta", "provider/login/cancel", provider)["ok"]
    assert not service.request("beta", "provider/disconnect", provider)["ok"]
    assert service.request("default", "draft", {**a, **BRIEF})["ok"]
    assert not service.request("default", "provider/login/poll", provider)["login_pending"]
    assert not service.request("default", "draft", {**b, **BRIEF})["ok"]
    b = select(catalog(service)[GEMINI])
    assert service.request("default", "provider/disconnect", {"provider": CODEX})["ok"]
    assert not catalog(service)[CODEX]["models"]
    assert service.request("default", "draft", {**b, **BRIEF})["ok"]
    assert service.request("default", "provider/login/start", {"provider": CODEX})["login_pending"]
    assert service.request("default", "draft", {**b, **BRIEF})["ok"]
    assert service.request("default", "provider/login/poll", {"provider": CODEX})["ok"]
    assert service.request("default", "provider/disconnect", provider)["ok"]
    assert not catalog(service)[GEMINI]["signed_in"]
    assert not service.request("default", "draft", {**b, **BRIEF})["ok"]
    assert gemini.login_count == 1


def test_default_persists_only_metadata_and_never_actively_selects_a_model(worker):
    service, gemini = worker
    b = select(catalog(service, "alpha")[GEMINI])
    assert service.request("alpha", "provider/default", b)["ok"]
    restarted = StudioProvider(service.repo, connection_factory=LocalCodex, gemini_provider=Gemini())
    assert restarted.request("alpha", "provider/catalog", {})["default"] == {
        "provider": GEMINI, "model": b["model"],
    }
    assert restarted.request("beta", "provider/catalog", {})["default"] is None
    path, = workflow_access._profile_directory().rglob("*.json")
    assert json.loads(path.read_text())["entries"] == {"provider": GEMINI, "model": b["model"]}
    assert not service.request("alpha", "provider/default", {**b, "token": "forbidden"})["ok"]
    assert service.request("alpha", "provider/default", {})["ok"]
    assert restarted.request("alpha", "provider/catalog", {})["default"] is None
    assert not gemini.requests and not gemini.probes
    restarted.close()


def test_codex_disconnect_survives_cancel_and_restart_and_blocks_prior_studio_clients(worker):
    service, gemini = worker
    route = {"provider": CODEX}
    call = lambda cmd, payload: service.request("alpha", cmd, payload)
    assert call("provider/configure", {"model": "alpha-model"})["ok"]
    assert call("provider/test", {})["ok"]
    execution = service.connections["alpha"]
    a = select(catalog(service, "alpha")[CODEX])
    assert call("provider/disconnect", route)["ok"]
    assert call("draft", {**a, **BRIEF})["error"] == "REFUSE_MODEL_CHANGED"
    assert call("draft", {**route, **BRIEF})["error"] == "REFUSE_SIGNED_OUT"
    assert execution.passed and [c[0] for c in execution.calls] == ["probe"]
    assert call("provider/login/start", route)["ok"]
    assert call("provider/login/cancel", route)["ok"]
    assert catalog(service, "beta")[CODEX]["refusal"] == "REFUSE_SIGNED_OUT"
    restarted = StudioProvider(service.repo, connection_factory=LocalCodex, gemini_provider=Gemini())
    assert not catalog(restarted)[CODEX]["signed_in"]
    restarted.close()
    # Authenticating a separate execution binding must not undo this choice.
    assert call("provider/login/start", {})["ok"]
    assert call("provider/login/poll", {})["ok"]
    assert not catalog(service, "alpha")[CODEX]["signed_in"]
    assert call("provider/login/start", route)["ok"]
    assert call("provider/login/poll", route)["ok"]
    assert select(catalog(service, "alpha")[CODEX]) != a


def test_a_draft_with_broken_frontmatter_is_an_invalid_result(worker):
    service, gemini = worker
    selected = select(catalog(service)[GEMINI])
    gemini.candidate = {"summary": "", "artifact_markdown":
                        "---\ntype: policy\nid: policy-sample\nsource: Request: protect the beds\n---\n\n# Sample\n"}
    assert service.request("default", "draft", {**selected, **BRIEF})["error"] == "REFUSE_RESULT"
    gemini.candidate = None
    assert service.request("default", "draft", {**selected, **BRIEF})["ok"]


def test_refining_a_workflow_preserves_execution_settings(worker):
    service, gemini = worker
    route = select(catalog(service, "alpha")[GEMINI])
    gemini.candidate = suggestion(["role-studio"])
    payload = {**route, "prompt": "Review it", "kind": "workflow", "target_id": "workflow-review"}
    original = service.request("alpha", "draft", payload)["draft"]
    refine = {**route, "proposal": original, "feedback": "Clarify the review."}
    text = original["artifact_markdown"]
    changed = text.replace("attempt_limit: 3", "attempt_limit: 4")
    assert changed != text
    gemini.candidate = {"artifact_markdown": changed, "summary": "Changed settings"}
    assert service.request("alpha", "refine", refine)["error"] == "REFUSE_RESULT"
    gemini.candidate = {"artifact_markdown": text + "\nUpdated guidance.\n", "summary": "Clearer"}
    revised = service.request("alpha", "refine", refine)["draft"]["artifact_markdown"]
    assert revised.startswith(text.rstrip()) and revised.endswith("Updated guidance.\n")


def test_one_unavailable_provider_does_not_block_the_other(worker, monkeypatch):
    service, gemini = worker
    def broken():
        raise RuntimeError("internal diagnostic")

    monkeypatch.setattr(gemini, "refresh", broken)
    rows = catalog(service)
    assert rows[GEMINI]["refusal"] == "REFUSE_BACKEND" and "internal diagnostic" not in json.dumps(rows)
    assert service.request("default", "draft", {**BRIEF, **select(rows[CODEX])})["ok"]


def test_managed_id_cannot_be_claimed_by_legacy_provider(tmp_path, monkeypatch):
    config = tmp_path / "drafter.json"
    config.write_text(json.dumps({"providers": {GEMINI: {"adapter": "cli", "argv": ["example"]}}}))
    monkeypatch.setenv("RR_DRAFTER_CONFIG", str(config))
    assert GEMINI not in {row["id"] for row in list_providers(tmp_path)}
    with pytest.raises(ValueError, match="Unknown drafter provider"):
        get_backend(GEMINI, tmp_path)


def test_google_consent_is_bound_to_the_browser_across_organizations_and_released_on_expiry(worker):
    service, gemini = worker
    google = {"provider": GEMINI}
    owner = uuid4().hex
    other = uuid4().hex
    gemini.close()

    def call(browser, command, payload, org="default"):
        return service.request(org, command, payload, browser=browser)

    denied = {"ok": False, "error": "REFUSE_GEMINI_SESSION"}
    assert call("", "provider/login/start", google) == denied
    assert call(owner, "provider/login/start", google)["login_pending"]
    for action in ("start", "poll", "cancel"):
        assert call(other, "provider/login/" + action, google) == denied
    assert call(owner, "provider/login/poll", google)["ok"]
    catalog = call(owner, "provider/catalog", {}, "alpha")
    choice = select(catalog["providers"][1])
    assert call(owner, "provider/default", choice, "alpha")["ok"]
    for outsider in (other, ""):
        blocked = call(outsider, "provider/catalog", {}, "alpha")
        assert not blocked["default"] and not blocked["providers"][1]["models"]
        assert blocked["providers"][1]["refusal"] == "REFUSE_GEMINI_SESSION"
        assert blocked["providers"][2]["models"]  # Claude remains usable.
        for action, body in (("provider/test", choice), ("provider/default", choice),
                             ("provider/disconnect", google), ("provider/login/start", google),
                             ("provider/gemini/setup", {}), ("draft", {**BRIEF, **choice}),
                             ("refine", choice), ("project/plan", choice), ("shadow/scenarios", choice)):
            assert call(outsider, action, body, "alpha") == denied
    assert not gemini.probes and not gemini.requests
    assert call(owner, "draft", {**BRIEF, **choice}, "alpha")["ok"]
    assert call(owner, "provider/disconnect", google)["ok"]
    assert call(other, "provider/login/start", google)["ok"]
    assert call(other, "provider/login/poll", google)["ok"]
    assert call(owner, "provider/disconnect", google) == denied
    gemini.revision = ""
    assert call(owner, "provider/login/start", google)["ok"]
