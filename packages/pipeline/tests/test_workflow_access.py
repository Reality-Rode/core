from datetime import UTC, datetime, timedelta
import hashlib
import json
from pathlib import Path
from shutil import copyfile

import pytest

from pipeline import session_hook, workflow_access
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import provider_binding


def enable_rollout(root, monkeypatch, *organizations):
    source = Path(__file__).resolve().parents[3] / "shared" / "policies"
    for policy_id in ("policy-secrets", "policy-destructive-ops"):
        relative = Path(policy_id) / "1.0.0.md"
        shared = root / "shared" / "policies" / relative
        shared.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source / relative, shared)
        for org in organizations:
            org_root = root if org == "default" else root / "orgs" / org
            knowledge = org_root / "knowledge"
            knowledge.mkdir(parents=True, exist_ok=True)
            copyfile(shared, knowledge / f"{policy_id}.md")

    token = "a1" * 32
    config = root / "workflow-access.json"
    config.touch(mode=0o600)
    config.write_text(json.dumps({"version": 1, "organizations": [
        {"organization_id": org, "repository_id": str(root.resolve()), "enabled": True, "allow_mock": True,
         "operator_token_sha256": hashlib.sha256(token.encode()).hexdigest(),
         "expires_at": (datetime.now(UTC) + timedelta(minutes=30)).isoformat()}
        for org in organizations
    ]}), encoding="utf-8")
    monkeypatch.setattr(workflow_access, "_access_path", lambda: config)
    monkeypatch.setenv("RR_WORKFLOW_OPERATOR_TOKEN", token)
    return config


def _fixture(root, monkeypatch):
    config = enable_rollout(root, monkeypatch, "default")
    knowledge = root / "knowledge"
    (knowledge / "role-first.md").write_text("---\nid: role-first\ntype: role\n---\nRole.\n", encoding="utf-8")
    workflows = knowledge / "workflows"
    workflows.mkdir()
    metadata = {
        "id": "managed", "type": "workflow", "schema_version": 2, "default": True,
        "steps": [{"step_id": "first", "role_id": "role-first", "required_policy_ids": [],
                   "exclusive_paths": [], "output_contract": "report", "required_checks": ["artifact-nonempty"],
                   "attempt_limit": 2}],
        "budgets": {"max_corrective_retries_per_edge": 2, "max_rejection_events": 4, "max_transport_retries": 2},
        "completion": {"hook_id": "none", "require_all_steps_accepted": True},
    }
    (workflows / "managed.md").write_text(f"---\n{json.dumps(metadata)}\n---\nManaged fixture.\n", encoding="utf-8")
    monkeypatch.setattr(session_hook, "find_core_root", lambda: root)
    return config


def test_operator_proof_and_scoped_offline_worker_access(tmp_path, monkeypatch, capsys):
    _fixture(tmp_path, monkeypatch)

    def invoke(operation, *args, request=None, before=()):
        request_args = [] if request is None else ["--request-json", json.dumps(request)]
        session_hook.main([*before, "workflow", operation, "--org", "default", "--run", "one", *args, *request_args])
        return json.loads(capsys.readouterr().out)

    with monkeypatch.context() as no_operator:
        no_operator.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        assert invoke("start", "--task", "Implement the fixture")["error"].startswith("REFUSE_OPERATOR")
        assert invoke("record", request={"assignment_id": "unknown", "session_id": "one"})[
            "error"
        ].startswith("REFUSE_ASSIGNMENT")
        session_hook.main(["admit", "--org", "default", "--session", "one", "--task", "Implement the fixture"])
        assert json.loads(capsys.readouterr().out)["error"].startswith("REFUSE_OPERATOR")
        assert not (tmp_path / "data" / workflow_access.STORE_FILENAME).exists()

    assert invoke("start", "--task", "Implement the fixture")["run"]["status"] == "ready"
    dispatched = invoke("dispatch", "--provider", "mock", request={"expected_version": 1})
    assert {"policy-destructive-ops", "policy-secrets"} <= set(dispatched["pack"]["injected_ids"])
    assignment = dispatched["assignment"]
    effect, = invoke("inspect")["effects"]
    assert set(effect) == {"effect_id", "kind", "status"}
    assert effect["kind"] == "dispatch"
    assert effect["status"] == "claimed"
    with monkeypatch.context() as no_operator:
        no_operator.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        for operation in ("inspect", "complete", "dispatch", "assign-peer", "resume", "reconcile", "retry-dispatch"):
            assert invoke(operation, request={"expected_version": 2})["error"].startswith("REFUSE_OPERATOR")
        assert invoke("record", request={"assignment_id": assignment["assignment_id"], "session_id": "one"})[
            "error"
        ].startswith("REFUSE_ASSIGNMENT")
        session_hook.main(["admit", "--org", "default", "--session", "one", "--task", "Continue"])
        assert json.loads(capsys.readouterr().out)["error"].startswith("REFUSE_OPERATOR")

        content = "Verified mock output"
        artifact_digest = hashlib.sha256(content.encode()).hexdigest()
        result = {"assignment_id": assignment["assignment_id"], "result_id": "output",
                  "output_contract_version": "report",
                  "artifacts": [{"artifact_id": "report", "digest": f"sha256:{artifact_digest}", "immutable": True}]}
        assert invoke("record", request={"assignment_id": assignment["assignment_id"],
                                         "session_id": assignment["session_id"], "result": result,
                                         "artifacts": {"report": content}})["status"] == "complete"

    assert invoke("inspect", before=("--data-dir", str(tmp_path / "another")))["error"].startswith("REFUSE_REQUEST")
    assert invoke("preview", "--task", "Implement", before=("--knowledge-dir", str(tmp_path)))[
        "error"
    ].startswith("REFUSE_REQUEST")
    assert invoke("complete")["run"]["status"] == "complete"


def test_policy_or_rollout_drift_revokes_active_run(tmp_path, monkeypatch, capsys):
    config = _fixture(tmp_path, monkeypatch)
    access = workflow_access.WorkflowAccess(resolve_org(tmp_path, "default"))
    controller = access.controller()
    controller.start("before-policy", "Implement the fixture")
    local_policy = tmp_path / "knowledge" / "policy-secrets.md"
    original = local_policy.read_text(encoding="utf-8")
    local_policy.write_text(original + "Local changes.\n", encoding="utf-8")

    def dispatch(run):
        session_hook.main(["workflow", "dispatch", "--org", "default", "--run", run,
                           "--provider", "mock", "--request-json", '{"expected_version":1}'])
        return json.loads(capsys.readouterr().out)

    assert dispatch("before-policy")["error"].startswith("REFUSE_POLICY")
    assert controller.inspect("before-policy")["revoked"] is True
    local_policy.write_text(original, encoding="utf-8")
    controller.start("before-rollout", "Implement the fixture")
    settings = json.loads(config.read_text(encoding="utf-8"))
    settings["organizations"][0]["enabled"] = False
    config.write_text(json.dumps(settings), encoding="utf-8")
    assert dispatch("before-rollout")["error"].startswith("REFUSE_POLICY")
    assert controller.inspect("before-rollout")["revoked"] is True


@pytest.mark.parametrize("command", ["answer-peer", "continue-worker"])
@pytest.mark.parametrize("retry", [False, True])
def test_message_cli_requires_operator_and_bound_provider(tmp_path, tmp_path_factory, monkeypatch, capsys, command, retry):
    from pipeline.workflow_engine import queue_message_turn
    from test_workflow_controller import AnswerConnection, FixtureConnection, worker_output

    _fixture(tmp_path, monkeypatch)
    profile = tmp_path_factory.mktemp("peer-profile") / ".reality-rode"
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    workflow = tmp_path / "knowledge" / "workflows" / "managed.md"
    spec = json.loads(workflow.read_text().splitlines()[1])
    (tmp_path / "knowledge" / "role-next.md").write_text("---\nid: role-next\ntype: role\n---\nPeer.")
    spec["steps"].append({**spec["steps"][0], "role_id": "role-next", "step_id": "next"})
    spec["communication"] = {"edges": [
        {"from_step_id": source, "to_step_id": target, "kinds": [kind], "max_rounds": 1, "max_body_bytes": 512}
        for source, target, kind in (("first", "next", "question"), ("next", "first", "answer"))
    ]}
    workflow.write_text(f"---\n{json.dumps(spec)}\n---\nManaged fixture.")
    controller = workflow_access.WorkflowAccess(resolve_org(tmp_path, "default")).controller()
    run = controller.start("peer", "Implement the fixture")
    peer = controller.assign_peer("peer", expected_version=run["version"], step_id="next",
                                  provider=provider_binding("default", "codex-local", "fixture"))
    controller.codex_connection = lambda _: FixtureConnection(lambda: {
        "action": "message", "submit": None, "reject": None,
        "message": {"recipient_step_id": "next", "correlation_id": "c", "kind": "question", "body": "Private question"},
    })
    worker = controller.dispatch("peer", expected_version=peer["run_version"], provider=peer["provider"])
    request = {"expected_version": controller.inspect("peer")["version"], "question_id": worker["receipt"]["message_id"]}
    connection = AnswerConnection()
    if command == "continue-worker":
        controller.codex_connection = lambda _: AnswerConnection()
        controller.answer_peer("peer", **request)
        connection.output = worker_output()
    opened = []
    monkeypatch.setattr("pipeline.managed_providers.connect", lambda _: pytest.fail("bypassed CLI probe"))
    monkeypatch.setattr(session_hook, "_cli_live_connection", lambda binding: opened.append(binding) or connection)
    if retry:
        kind = "peer_answer" if command == "answer-peer" else "worker_continue"
        pending = queue_message_turn(controller.store, run_id="peer", turn_kind=kind, **request)
        request = {"expected_version": request["expected_version"], "effect_id": pending["effect_id"]}
        command = "retry-dispatch"
    args = ["workflow", command, "--org", "default", "--run", "peer", "--request-json", json.dumps(request)]
    with monkeypatch.context() as denied:
        denied.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        assert session_hook.main(args) == 1
        assert "REFUSE_OPERATOR" in capsys.readouterr().out
    for flags in ([], ["--provider", "claude-local"]):
        assert session_hook.main(args + flags) == 1
        assert "REFUSE_PROVIDER" in capsys.readouterr().out
    assert not opened and not connection.calls
    assert session_hook.main(args + ["--provider", "codex-local"]) == 0
    output = capsys.readouterr().out
    assert opened == [peer["provider"]] and len(connection.calls) == 1
    assert "Private question" not in output and "Use unit tests." not in output


def test_claude_steps_stay_off_until_the_operator_names_them(tmp_path, monkeypatch, capsys):
    config = _fixture(tmp_path, monkeypatch)
    access = workflow_access.WorkflowAccess(resolve_org(tmp_path, "default"))
    codex, claude = (provider_binding("default", name, "claude-sonnet-5-6") for name in ("codex-local", "claude-local"))
    access._authorize_delivery({"provider": codex})
    opened = []
    monkeypatch.setattr(session_hook, "_cli_live_connection", lambda binding: opened.append(binding) or pytest.fail("opened"))
    access.controller().start("off", "Implement the fixture")

    def allow(value):
        settings = json.loads(config.read_text(encoding="utf-8"))
        settings["organizations"][0]["live_providers"] = value
        config.write_text(json.dumps(settings), encoding="utf-8")

    for value in (None, [], "claude-local", {"claude-local": False}, ["codex-local"]):
        if value is not None:
            allow(value)
        with pytest.raises(ValueError, match="REFUSE_ROLLOUT"):
            access._authorize_delivery({"provider": claude})
    session_hook.main(["workflow", "dispatch", "--org", "default", "--run", "off", "--provider", "claude-local",
                       "--model", "claude-sonnet-5-6", "--request-json", '{"expected_version":1}'])
    assert "REFUSE_ROLLOUT" in capsys.readouterr().out and not opened
    assert access.controller().inspect("off")["assignment_ids"] == {}
    allow(["claude-local"])
    access._authorize_delivery({"provider": claude})
