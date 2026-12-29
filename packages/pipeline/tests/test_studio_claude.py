"""Local handoff tests use a synthetic MCP client and no Claude account."""

import http.client
import json

import pytest

from pipeline import workflow_access
from pipeline.studio_providers import claude_code as cc
from test_shadow_interview import _candidate, _request
from test_studio_connections import BRIEF, catalog, select, worker
from test_wizard_plan import PLAN
from test_workflow_proposal import suggestion
from test_workflow_provider_api import document


@pytest.fixture
def studio(worker, monkeypatch):
    monkeypatch.setattr(cc, "_profile_directory", workflow_access._profile_directory)
    service, _ = worker
    return service


def route(service, org="alpha", model="sonnet"):
    return select(catalog(service, org)[cc.CLAUDE], model)


def start(service, body, action="draft", org="alpha"):
    ready = service.request(org, action, body)
    assert ready["ok"] and ready["handoff"]["folder"]
    return ready["handoff"]


def candidate():
    return {"artifact_markdown": document({"type": "policy", "id": BRIEF["target_id"]}), "summary": "Review this"}


def test_claude_uses_terminal_without_disrupting_other_signins_or_storing_credentials(studio):
    rows = catalog(studio, "alpha")
    row = rows[cc.CLAUDE]
    assert row["handoff"] and not row["signed_in"]
    assert [item["model"] for item in row["models"]] == ["sonnet", "opus", "haiku"]
    choice = select(row, "haiku")
    for command in ("provider/login/start", "provider/login/cancel", "provider/login/poll",
                    "provider/test", "provider/disconnect"):
        assert not studio.request("alpha", command, {"provider": cc.CLAUDE})["ok"]
    assert studio.request("alpha", "provider/default", choice)["ok"]
    assert studio.request("alpha", "provider/catalog", {})["default"] == {"provider": cc.CLAUDE, "model": "haiku"}
    assert not studio.request("beta", "provider/catalog", {})["default"]
    assert catalog(studio, "alpha")["gemini"]["signed_in"]
    assert catalog(studio, "alpha")["codex-local"]["signed_in"]
    assert not studio.request("alpha", "draft", {**BRIEF, **choice, "model": "sonnet; shell"})["ok"]
    assert not studio.request("alpha", "draft", {**BRIEF, "provider": cc.CLAUDE})["ok"]


def test_handoff_binds_input_organization_and_model_and_validates_before_consumption(studio):
    body = {**route(studio), **BRIEF}
    ticket = start(studio, body)
    path = workflow_access._profile_directory() / "studio-claude" / ticket["folder"] / "connection.json"
    settings = path.parent / "settings.json"
    assert json.loads(settings.read_text()) == {"disableAllHooks": True, "enableArtifact": False}
    assert path.exists()
    assert BRIEF["prompt"] not in path.read_text()
    assert BRIEF["prompt"] in ticket["prompt"] and body["choice"] not in ticket["prompt"]
    reply = {**body, "handoff": ticket["id"], "answer": json.dumps(candidate())}
    for org, change in [("alpha", {"prompt": "New request"}), ("beta", route(studio, "beta")),
                        ("alpha", route(studio, model="opus"))]:
        assert studio.request(org, "draft", {**reply, **change})["error"] == "REFUSE_HANDOFF_EXPIRED"
    for invalid in ('{"a":1,"a":2}', "bad", "x" * (cc.MAX_REPLY + 1), "[]", '{"k": NaN}',
                    json.dumps({**candidate(), "write": True}),
                    json.dumps({**candidate(), "artifact_markdown": "---\nmissing: [\n---\n\nCandidate"}),
                    json.dumps({**candidate(), "artifact_markdown": document({"type": "role", "id": "wrong"})})):
        result = studio.request("alpha", "draft", {**reply, "answer": invalid})
        assert result == {"ok": False, "error": "REFUSE_CLAUDE_RESULT"}
    result = studio.request("alpha", "draft", reply)
    assert result["source"] == {"provider": cc.CLAUDE, "model": "sonnet", "handoff": "manual"}
    assert result["draft"]["artifact_markdown"] == candidate()["artifact_markdown"]
    assert not path.exists() and not settings.exists()
    assert studio.request("alpha", "draft", reply)["error"] == "REFUSE_HANDOFF_EXPIRED"
    assert not (studio.repo / "orgs/alpha/knowledge/proposals").exists()


def test_local_mcp_auth_and_automatic_return(studio):
    body = {**route(studio), **BRIEF}
    ticket = start(studio, body)
    exchange = studio.generation.claude.tasks[ticket["id"]].exchange
    assert exchange.server_address[0] == "127.0.0.1"

    def post(method, params=None, headers=None, status=200, notification=False):
        client = http.client.HTTPConnection("127.0.0.1", exchange.server_port, timeout=5)
        try:
            payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
            if not notification:
                payload["id"] = 4
            client.request("POST", "/mcp", json.dumps(payload), {
                "Content-Type": "application/json", "Authorization": exchange.auth,
                "Accept": "application/json, text/event-stream", **(headers or {}),
            })
            response = client.getresponse()
            assert response.status == status
            raw = response.read()
            if status == 200:
                return json.loads(raw)
        finally:
            client.close()

    for bad in [{"Authorization": "Bearer wrong"}, {"Origin": "https://elsewhere.invalid"},
                {"Host": "elsewhere.invalid"}]:
        post("tools/list", headers=bad, status=403)
    assert post("initialize")["result"]["protocolVersion"] == "2025-06-18"
    post("notifications/initialized", status=202, notification=True)
    tools = post("tools/list")["result"]["tools"]
    assert [tool["name"] for tool in tools] == ["studio_request", "studio_submit"]
    assert post("tools/call", {"name": "other"})["result"]["isError"]
    submit = {"name": "studio_submit", "arguments": candidate()}
    assert post("tools/call", submit)["result"]["isError"]
    assert post("tools/call", {"name": "studio_request"})["result"]["content"][0]["text"] == ticket["prompt"]
    poll = {**body, "handoff": ticket["id"]}
    assert studio.request("alpha", "draft", poll) == {"ok": True, "waiting": True}
    assert not post("tools/call", submit)["result"]["isError"]
    assert post("tools/call", submit)["result"]["isError"]
    returned = studio.request("alpha", "draft", poll)
    assert returned["draft"]["summary"] == candidate()["summary"]
    assert returned["source"]["handoff"] == "terminal"
    assert not exchange.live()


def test_cancel_and_expire(studio):
    body = {**route(studio), **BRIEF}
    ticket = start(studio, body)["id"]
    cancel = {"handoff": ticket}
    assert studio.request("beta", "provider/claude/cancel", cancel)["ok"]
    assert studio.request("alpha", "draft", {**body, **cancel})["waiting"]
    assert studio.request("alpha", "provider/claude/cancel", cancel)["ok"]
    assert studio.request("alpha", "draft", {**body, **cancel})["error"] == "REFUSE_HANDOFF_EXPIRED"
    expired = start(studio, body)["id"]
    studio.generation.claude.tasks[expired].deadline = 0
    assert studio.request("alpha", "draft", {**body, "handoff": expired})["error"] == "REFUSE_HANDOFF_EXPIRED"
    assert not studio.generation.claude.tasks


def test_manual_fallback_without_private_config(studio, monkeypatch):
    def refuse(*args):
        raise OSError

    monkeypatch.setattr(cc._Exchange, "publish", refuse)
    body = {**route(studio), **BRIEF}
    task = studio.request("alpha", "draft", body)["handoff"]
    assert task["folder"] is None and BRIEF["prompt"] in task["prompt"]
    result = studio.request("alpha", "draft", {**body, "handoff": task["id"], "answer": json.dumps(candidate())})
    assert result["ok"]


def test_claude_workflow_team_shadowing_and_refinement_use_existing_validators(studio):
    def finish(action, payload, answer, org="default"):
        body = {**payload, **route(studio, org)}
        task = start(studio, body, action, org)
        assert "Synthetic prior answer" not in task["prompt"]
        return studio.request(org, action, {**body, "handoff": task["id"], "answer": json.dumps(answer)})

    assert finish("project/plan", {"description": "Draft a team"}, PLAN)["plan"] == PLAN
    assert finish("project/plan", {"description": "Draft a team"}, {**PLAN, "roles": []})["error"] == "REFUSE_CLAUDE_RESULT"
    assert finish("shadow/scenarios", _request(), _candidate())["scenarios"] == _candidate()["scenarios"]
    workflow = {"prompt": "Review it", "kind": "workflow", "target_id": "workflow-review"}
    assert finish("draft", workflow, suggestion(["role-foreign"]), "alpha")["error"] == "REFUSE_CLAUDE_RESULT"
    assert "role-studio" in finish("draft", workflow, suggestion(["role-studio"]), "alpha")["draft"]["artifact_markdown"]
    first = finish("draft", BRIEF, candidate(), "alpha")["draft"]
    updated = finish("refine", {"proposal": first, "feedback": "Improve it."}, {**candidate(), "summary": "New"}, "alpha")
    assert updated["draft"]["summary"] == "New"
