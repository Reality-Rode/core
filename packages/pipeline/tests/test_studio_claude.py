"""Exercise the prompt and reply handoff without a Claude account."""

import builtins
import io
import json
import os
from pathlib import Path
import socket
import subprocess

import pytest
import yaml

from pipeline import workflow_access
from pipeline.studio_providers import claude_code as cc
from pipeline.wizard_plan import GeneratedWizardPlan
from test_shadow_interview import _candidate, _request
from test_studio_connections import BRIEF, catalog, select, worker
from test_wizard_plan import PLAN
from test_workflow_proposal import suggestion
from test_workflow_provider_api import document


@pytest.fixture
def studio(worker):
    service, _ = worker
    return service


def route(service, org="alpha", model="sonnet"):
    return select(catalog(service, org)[cc.CLAUDE], model)


def start(service, body, action="draft", org="alpha"):
    ready = service.request(org, action, body)
    assert set(ready) == {"ok", "handoff"}, ready
    assert ready["ok"] and set(ready["handoff"]) == {"id", "model", "prompt"}
    assert ready["handoff"]["model"] == body["model"]
    return ready["handoff"]


def candidate():
    return {"artifact_markdown": document({"type": "policy", "id": BRIEF["target_id"]}), "summary": "Review this"}


def test_claude_handoff_preserves_model_choices_and_account_isolation(studio):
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
    body = {**route(studio), **BRIEF, "prompt": BRIEF["prompt"] + "\nAPI_KEY=synthetic-value-123"}
    ticket = start(studio, body)
    assert BRIEF["prompt"] in ticket["prompt"] and body["choice"] not in ticket["prompt"]
    assert "API_KEY=[REDACTED]" in ticket["prompt"] and "synthetic-value-123" not in ticket["prompt"]
    reply = {**body, "handoff": ticket["id"], "answer": json.dumps(candidate())}
    for org, change in [
        ("alpha", {"prompt": "New request"}),
        ("alpha", {"prompt": body["prompt"].replace("synthetic-value-123", "other-synthetic-value")}),
        ("beta", route(studio, "beta")),
        ("alpha", route(studio, model="opus")),
        ("alpha", {"handoff": "forged"}),
    ]:
        assert studio.request(org, "draft", {**reply, **change})["error"] == "REFUSE_HANDOFF_EXPIRED"
    for invalid in ('{"a":1,"a":2}', "bad", "é" * cc.MAX_REPLY, "[]", '{"k": NaN}',
                    "```json\n{}\n```\nExtra text",
                    json.dumps({**candidate(), "write": True}),
                    json.dumps({**candidate(), "artifact_markdown": "---\nmissing: [\n---\n\nCandidate"}),
                    json.dumps({**candidate(), "artifact_markdown": document({"type": "role", "id": "wrong"})})):
        result = studio.request("alpha", "draft", {**reply, "answer": invalid})
        assert result == {"ok": False, "error": "REFUSE_CLAUDE_RESULT"}
    for incomplete in ({"handoff": ticket["id"]}, {"answer": reply["answer"]},
                       {"handoff": ticket["id"], "answer": None}, {"handoff": None, "answer": None},
                       {"handoff": ticket["id"], "answer": " "}):
        assert studio.request("alpha", "draft", {**body, **incomplete}) == {"ok": False, "error": "REFUSE_REQUEST"}
    result = studio.request("alpha", "draft", reply)
    assert result["source"] == {"provider": cc.CLAUDE, "model": "sonnet", "handoff": "manual"}
    assert result["draft"]["artifact_markdown"] == candidate()["artifact_markdown"]
    assert studio.request("alpha", "draft", reply)["error"] == "REFUSE_HANDOFF_EXPIRED"
    assert not (studio.repo / "orgs/alpha/knowledge/proposals").exists()


@pytest.mark.parametrize("target_id", ["on", "123", "null", "2025-01-01"])
def test_draft_example_preserves_literal_yaml_ids(studio, target_id):
    body = {**route(studio), **BRIEF, "target_id": target_id}
    task = start(studio, body)
    answer = task["prompt"].rsplit("Example reply\n", 1)[1]
    result = studio.request("alpha", "draft", {**body, "handoff": task["id"], "answer": answer})
    assert result["draft"]["target_id"] == target_id
    assert result["draft"]["artifact_markdown"] == json.loads(answer)["artifact_markdown"]


@pytest.mark.parametrize(("credential_line", "redacted_line", "target_id"), [
    ("API_KEY=synthetic-value-123", "API_KEY=[REDACTED]", "policy-api-key-redacted-protect"),
    ("Password: violet sand example", "Password: [REDACTED]", "policy-password-redacted-protect-the"),
    ("AIza" + "G" * 35, "[REDACTED]", "policy-redacted-protect-the-flower"),
    ("xoxb-" + "S" * 20, "[REDACTED]", "policy-redacted-protect-the-flower"),
])
def test_claude_implicit_id_uses_the_redacted_brief(studio, credential_line, redacted_line, target_id):
    description = "Protect the flower beds."
    body = {**route(studio), "kind": "policy", "prompt": f"{credential_line}\n{description}"}
    handoff = start(studio, body)
    assert f"{redacted_line}\n{description}" in handoff["prompt"]
    assert credential_line not in handoff["prompt"]
    result = studio.request("alpha", "draft", {
        **body, "handoff": handoff["id"], "answer": json.dumps({
            "artifact_markdown": document({"type": "policy", "id": target_id}),
            "summary": "Protect the beds.",
        }),
    })
    assert result["draft"]["target_id"] == target_id


@pytest.mark.parametrize("command", ["draft", "project/plan", "refine"])
def test_claude_handoff_redacts_full_credentials_and_preserves_other_prose(studio, command):
    google_like_key = "AIza" + "G" * 35
    slack_like_token = "xoxb-" + "S" * 20
    jwt_like_token = "eyJdemo.example.signature"
    ordinary = "Protect the flower beds. Explain how password rotation works."
    original = "\n".join((
        ordinary,
        f"Remove {google_like_key} from this request.",
        f"Remove {slack_like_token} and {jwt_like_token} too.",
        "Password: violet sand example",
        'Client secret: "striped demo phrase" Keep this neighboring sentence.',
    ))
    safe = "\n".join((
        ordinary,
        "Remove [REDACTED] from this request.",
        "Remove [REDACTED] and [REDACTED] too.",
        "Password: [REDACTED]",
        'Client secret: "[REDACTED]" Keep this neighboring sentence.',
    ))
    org = "default" if command == "project/plan" else "alpha"
    if command == "project/plan":
        body = {"description": original}
    elif command == "draft":
        body = {**BRIEF, "prompt": original}
    else:
        markdown = candidate()["artifact_markdown"] + "\n" + original
        body = {"proposal": {"kind": BRIEF["kind"], "target_id": BRIEF["target_id"], "artifact_markdown": markdown},
                "feedback": original}
    handoff = start(studio, {**route(studio, org), **body}, command, org)
    count = 2 if command == "refine" else 1
    assert handoff["prompt"].count(safe) == count
    assert not any(value in handoff["prompt"] for value in (
        google_like_key, slack_like_token, jwt_like_token, "violet", "sand example", "striped demo phrase",
    ))


def test_handoff_creates_no_files_listeners_or_processes(studio, monkeypatch):
    body = {**route(studio), **BRIEF}

    def forbidden(*args, **kwargs):
        pytest.fail("Claude handoff attempted an external operation")

    def only_read(opener):
        def open_file(file, mode="r", *args, **kwargs):
            assert not any(flag in mode for flag in "wax+")
            return opener(file, mode, *args, **kwargs)

        return open_file

    original_os_open = os.open

    def only_os_read(path, flags, *args, **kwargs):
        assert not flags & (os.O_RDWR | os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_TRUNC)
        return original_os_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(builtins, "open", only_read(builtins.open))
        guard.setattr(io, "open", only_read(io.open))
        guard.setattr(os, "open", only_os_read)
        guard.setattr(Path, "mkdir", forbidden)
        guard.setattr(Path, "unlink", forbidden)
        guard.setattr(socket, "socket", forbidden)
        guard.setattr(subprocess, "Popen", forbidden)
        ticket = start(studio, body)
        answer = f"```json\r\n{json.dumps(candidate())}\r\n```"
        result = studio.request("alpha", "draft", {**body, "handoff": ticket["id"], "answer": answer})
        assert result["draft"]["summary"] == candidate()["summary"]
        assert result["source"]["handoff"] == "manual"
    assert not (workflow_access._profile_directory() / "studio-claude").exists()


def test_cancel_and_expire(studio):
    body = {**route(studio), **BRIEF}
    canceled = start(studio, body)["id"]
    reply = {**body, "answer": json.dumps(candidate())}
    assert studio.request("beta", "provider/claude/cancel", {"handoff": canceled})["ok"]
    assert canceled in studio.generation.claude.tasks
    assert studio.request("alpha", "provider/claude/cancel", {"handoff": canceled})["ok"]
    assert studio.request("alpha", "draft", {**reply, "handoff": canceled})["error"] == "REFUSE_HANDOFF_EXPIRED"
    expired = start(studio, body)["id"]
    studio.generation.claude.tasks[expired].deadline = 0
    assert studio.request("alpha", "draft", {**reply, "handoff": expired})["error"] == "REFUSE_HANDOFF_EXPIRED"
    assert not studio.generation.claude.tasks


def test_team_prompt_leads_with_readable_redacted_brief_and_gives_a_valid_example(studio):
    body = {
        **route(studio, "default"),
        "description": "Organize a study of café gardens.\nInclude two volunteers.\nAPI_KEY=synthetic-value-123",
    }
    prompt = start(studio, body, "project/plan", "default")["prompt"]
    goal, brief, reply, instructions, example = prompt.split("\n\n", 4)
    assert goal == "Design a small team and workflow for this project."
    assert brief == "Project brief\nOrganize a study of café gardens.\nInclude two volunteers.\nAPI_KEY=[REDACTED]"
    assert "no tools or files" in reply and "one complete JSON object" in reply
    assert "handoff output" in instructions
    assert not any(term in prompt for term in ("synthetic-value-123", body["choice"], "$defs", "additionalProperties"))
    example = example.split("Example team plan\n", 1)[1]
    assert GeneratedWizardPlan.model_validate_json(example).workflow.steps


def test_claude_workflow_team_shadowing_and_refinement_use_existing_validators(studio):
    def finish(action, payload, answer, org="default"):
        body = {**payload, **route(studio, org)}
        task = start(studio, body, action, org)
        assert "Synthetic prior answer" not in task["prompt"]
        if action == "shadow/scenarios":
            assert "A demo is starting soon." in task["prompt"]
            assert "synthetic@example.test" not in task["prompt"]
        if action == "refine":
            assert "Improve it." in task["prompt"] and first["artifact_markdown"] in task["prompt"]
            assert cc.CLAUDE not in task["prompt"] and "API_KEY=[REDACTED]" in task["prompt"]
        return studio.request(org, action, {**body, "handoff": task["id"], "answer": json.dumps(answer)})

    assert finish("project/plan", {"description": "Draft a team"}, PLAN)["plan"] == PLAN
    assert finish("project/plan", {"description": "Draft a team"}, {**PLAN, "roles": []})["error"] == "REFUSE_CLAUDE_RESULT"
    assert finish("shadow/scenarios", _request(), _candidate())["scenarios"] == _candidate()["scenarios"]
    assert finish("shadow/scenarios", _request(), {"scenarios": []})["error"] == "REFUSE_CLAUDE_RESULT"
    workflow = {"prompt": "Review it", "kind": "workflow", "target_id": "workflow-review"}
    assert finish("draft", workflow, suggestion(["role-foreign"]), "alpha")["error"] == "REFUSE_CLAUDE_RESULT"
    assert "role-studio" in finish("draft", workflow, suggestion(["role-studio"]), "alpha")["draft"]["artifact_markdown"]
    first = finish("draft", BRIEF, candidate(), "alpha")["draft"]
    feedback = {"proposal": first, "feedback": "Improve it.\nAPI_KEY=synthetic-value-123"}
    assert finish("refine", feedback, {**candidate(), "write": True}, "alpha")["error"] == "REFUSE_CLAUDE_RESULT"
    updated = finish("refine", feedback, {**candidate(), "summary": "New"}, "alpha")
    assert updated["draft"]["summary"] == "New"


def test_scenario_prompt_example_matches_the_validator(studio):
    body = {**_request(), **route(studio, "default")}
    handoff = start(studio, body, "shadow/scenarios", "default")
    example = handoff["prompt"].split("Example with one scenario. Include four or five in the final reply.\n", 1)[1]
    scenarios = json.loads(example)["scenarios"]
    scenarios.extend(item for item in _candidate()["scenarios"] if item["focus"] != "judgment")
    reply = {**body, "handoff": handoff["id"], "answer": json.dumps({"scenarios": scenarios})}
    assert studio.request("default", "shadow/scenarios", reply)["scenarios"] == scenarios


def test_workflow_prompt_example_grants_only_requested_one_way_feedback(studio):
    body = {
        **route(studio), "kind": "workflow", "target_id": "workflow-observations",
        "prompt": "Collect and review observations. Let review send feedback to collect.",
    }
    task = start(studio, body)
    prompt = task["prompt"]
    assert "Use only the communication routes and kinds called for by the brief." in prompt
    assert "Return an empty channels array if no messaging is requested." in prompt
    example = prompt.rsplit("Example workflow proposal with one-way feedback from review to collect\n", 1)[1]
    candidate = json.loads(example)
    assert candidate["channels"] == [{"senders": ["review"], "recipients": ["collect"], "kinds": ["feedback"]}]
    reply = {**body, "handoff": task["id"]}
    for channel in (
        {"senders": ["missing"], "recipients": ["collect"], "kinds": ["feedback"]},
        {"senders": ["review"], "recipients": ["collect"], "kinds": ["read"]},
        {"from_step_id": "review", "to_step_id": "collect", "kinds": ["feedback"]},
    ):
        bad_reply = {**reply, "answer": json.dumps({**candidate, "channels": [channel]})}
        assert studio.request("alpha", "draft", bad_reply)["error"] == "REFUSE_CLAUDE_RESULT"
    result = studio.request("alpha", "draft", {**reply, "answer": example})
    frontmatter = yaml.safe_load(result["draft"]["artifact_markdown"].split("---", 2)[1])
    assert frontmatter["communication"] == {
        "default": "deny",
        "edges": [{
            "from_step_id": "review", "to_step_id": "collect", "kinds": ["feedback"],
            "max_rounds": 2, "max_body_bytes": 4096,
        }],
    }
    assert all(step["exclusive_paths"] == [] for step in frontmatter["steps"])


def test_workflow_refinement_keeps_the_exact_original_header(studio):
    choice = route(studio)
    request = {**choice, "prompt": "Review it", "kind": "workflow", "target_id": "workflow-review"}
    handoff = start(studio, request)
    draft = studio.request("alpha", "draft", {
        **request, "handoff": handoff["id"], "answer": json.dumps(suggestion(["role-studio"])),
    })["draft"]
    original, _, _ = draft["artifact_markdown"].partition("\n---\n")
    original = original.replace("\nid:", "\n# Preserve this comment\nid:", 1) + "\n---"
    draft["artifact_markdown"] = original + "\n\nOriginal body.\n"
    refine = {**choice, "proposal": draft, "feedback": "Clarify the body."}
    handoff = start(studio, refine, "refine")
    assert original in handoff["prompt"]
    assert "Copy the original YAML frontmatter exactly" in handoff["prompt"]

    reply = {**refine, "handoff": handoff["id"]}
    candidate = {"artifact_markdown": original.replace("owner: team", "owner: other") + "\n\nRevised body.",
                 "summary": "Revision"}
    assert studio.request("alpha", "refine", {**reply, "answer": json.dumps(candidate)})["error"] == "REFUSE_CLAUDE_RESULT"
    candidate["artifact_markdown"] = original.replace("# Preserve this comment\n", "") + "\n\nRevised body."
    result = studio.request("alpha", "refine", {**reply, "answer": json.dumps(candidate)})
    assert result["draft"]["artifact_markdown"] == original + "\n\nRevised body.\n"


def test_workflow_prompt_requires_active_roles(studio):
    choice = route(studio)
    (studio.repo / "orgs/alpha/knowledge/role-studio.md").unlink()
    request = {**choice, "prompt": "Review it", "kind": "workflow", "target_id": "workflow-review"}
    assert studio.request("alpha", "draft", request) == {"ok": False, "error": "REFUSE_WORKFLOW_ROLES"}
