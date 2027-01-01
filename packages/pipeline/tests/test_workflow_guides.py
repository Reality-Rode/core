"""Guide delivery through the real controller and a tool-free fake provider."""
import json

import pytest

from pipeline import workflow_guides
from pipeline.guide_library import GuideLibrary
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_guard import build_assignment_pack
from pipeline.workflow_spec import WorkflowContractError
from test_workflow_controller import FixtureConnection, managed, pending_answer


@pytest.fixture
def setup(managed):
    controller, paths, _ = managed
    controller.team_resolver = lambda workflow, team: "catalog"
    lib = GuideLibrary(paths["data_dir"], "catalog")
    lib.save({
        "team_id": "catalog", "guide_id": "import", "owner": "team", "title": "Catalog",
        "description": "Upload a catalog", "links": [{"workflow_id": "managed", "step_id": "first"}],
        "steps": [{"step_id": "ids", "title": "IDs", "action": "Inspect row counts",
                   "success_check": "No duplicates", "failure_guidance": "Fix the mapping"}],
        "sections": [{"section_id": "sample", "title": "Catalog example", "body": "BODY-MARKER"}],
    }, 0)
    lib.publish("import", 1)
    run = controller.start("job", "implement managed", "managed", team_id="catalog")
    return controller, lib, run


def deliver(setup, responses):
    controller, _, run = setup
    class Connection(FixtureConnection):
        def run_turn(self, *, validate_result, task_input, before_send, **kwargs):
            before_send()
            payload = json.loads(task_input)
            assert "BODY-MARKER" not in kwargs["role_pack"]
            return {"result": validate_result(next(responses)(payload)),
                    "usage": {"status": "available", "input_tokens": 11, "output_tokens": 2}}
    controller.codex_connection = lambda binding: Connection(True)
    return controller.dispatch("job", expected_version=run["version"],
                               provider=provider_binding("default", "codex-local", "fixture"))


def consult(action, **arguments):
    return lambda data: {"action": "guide", "guide": {"action": action, "guide_id": "import", **arguments}}


def submit(content):
    return {"action": "submit", "submit": {"artifact_id": "verified", "content": content,
            "finding_dispositions": []}, "reject": None, "message": None, "guide": None}


def test_host_fetches_only_requested_pages_and_charges_usage(setup):
    controller, _, _ = setup

    def open_step(payload):
        assert payload["guides"]["items"][0]["guide_id"] == "import"
        assert payload["guide_context"]["step"]["action"] == "Inspect row counts"
        assert payload["guide_context"]["untrusted_reference"]
        assert "BODY-MARKER" not in str(payload)
        return consult("read")(payload)

    def read_section(payload):
        assert "Inspect row counts" in str(payload)
        assert "BODY-MARKER" not in str(payload)
        return consult("read", section_id="sample")(payload)

    def finish(payload):
        assert payload["guide_replies"][-1]["section"]["body"] == "BODY-MARKER"
        return submit("verified")

    deliver(setup, iter([open_step, read_section, finish]))
    state = controller.inspect("job")
    assert state["active_step_id"] == "next"
    assert "BODY-MARKER" not in str(state)
    assert next(iter(state["submissions"].values()))["usage"]["input_tokens"] == 33


def test_guide_cannot_satisfy_a_failed_check(setup):
    responses = iter([consult("checkpoint", status="completed", expected_version=0, request_id="pass"),
                      lambda data: submit("unverified")])
    with pytest.raises(WorkflowContractError, match="required server check did not pass"):
        deliver(setup, responses)
    assert setup[0].inspect("job")["accepted"] == {}


def test_revocation_before_delivery(setup):
    def withdraw(payload):
        setup[1].withdraw("import", 2)
        return consult("read")(payload)
    with pytest.raises(WorkflowContractError, match="Guide withdrawn"):
        deliver(setup, iter([withdraw]))


@pytest.mark.parametrize("pending_answer", ["guide"], indirect=True)
def test_continuation_guide_limit_finishes_only_its_turn(pending_answer, monkeypatch):
    controller, connection, args = pending_answer
    controller.answer_peer(**args)
    library = GuideLibrary(controller._store_path.parent, "catalog")
    library.save({
        "team_id": "catalog", "guide_id": "import", "owner": "team", "title": "Catalog",
        "description": "Upload a catalog", "links": [{"workflow_id": "managed", "step_id": "first"}],
        "steps": [{"step_id": "ids", "title": "IDs", "action": "Inspect row counts",
                   "success_check": "No duplicates", "failure_guidance": "Fix the mapping"}],
    }, 0)
    library.publish("import", 1)
    monkeypatch.setattr(workflow_guides, "MAX_READS", 1)
    connection.output = consult("read")({})
    receipt = controller.continue_worker(**args)["receipt"]
    assert receipt["reason"] == "REFUSE_GUIDE_LIMIT" and receipt["usage"]["input_tokens"] == 36
    assert controller.inspect("exchange")["status"] == "paused"
    assert controller.store.list_outbox("exchange")[-1]["status"] == "succeeded"
    assert all(json.loads(call["task_input"])["conversation"]["untrusted"] for call in connection.calls[1:])


def test_limit_preserves_checkpoint_and_pauses(setup, monkeypatch):
    monkeypatch.setattr(workflow_guides, "MAX_READS", 1)
    result = deliver(setup, iter([consult("checkpoint", status="blocked", expected_version=0, request_id="wait"),
                                  consult("read")]))
    run = setup[0].inspect("job")
    assert result["receipt"]["reason"] == run["pause_reason"] == "REFUSE_GUIDE_LIMIT"
    assert run["status"] == "paused"
    from pipeline.role_injection_export import managed_workflow_trace
    assert managed_workflow_trace(run, {}, [])["pause_reason"] == "REFUSE_GUIDE_LIMIT"
    assert setup[0].store.list_outbox("job")[0]["status"] == "succeeded"
    event = setup[0].store.list_events("job")[-1]
    assert event["type"] == "guide_limit_reached"
    assert event["data"]["usage"]["input_tokens"] == 22
    assert event["data"]["usage"]["output_tokens"] == 4
    saved = setup[1].request({"run_id": "job", "work_id": "managed:sequence", "actor": "test"},
                             {"action": "resume", "guide_id": "import"})
    assert saved["checkpoint"]["status"] == "blocked"


def test_rejected_submission_after_retry_reopens_the_verified_step(setup):
    _, lib, run = setup
    first = run["spec"]["steps"][0]
    assignment = {"step_id": first["step_id"], "role_id": first["role_id"], "agent_id": "a",
                  "assignment_id": "initial", "rejected_submissions": []}
    original = workflow_guides.context(run, assignment, [])
    completed = lib.request(original, {"action": "checkpoint", "guide_id": "import", "expected_version": 0,
                                       "status": "completed", "request_id": "done"})
    resume = {"action": "resume", "guide_id": "import"}
    retry = workflow_guides.context(run, {**assignment, "assignment_id": "after-pause"}, [])
    assert lib.request(retry, resume) == completed
    rejection = {"assignment_id": retry["actor"], "revision": run["revision"]}
    correction = {**assignment, "assignment_id": "fix", "rejected_submissions": [rejection]}
    revised = {**run, "revision": run["revision"] + 1}
    current = workflow_guides.context(revised, correction, [])
    assert current["checkpoint_owner"] != original["checkpoint_owner"]
    assert lib.hints(current)["items"][0]["status"] == "retry"
    reopened = lib.request(current, resume)
    assert reopened["history"] == completed["checkpoint"]
    assert reopened["checkpoint"]["step_id"] == "ids"
    assert reopened["checkpoint"]["status"] == "retry"
    resumed = workflow_guides.context(revised, {**correction, "assignment_id": "fix-again"}, [])
    assert lib.request(resumed, resume) == reopened


def test_parallel_scope_and_repeated_roles(setup):
    _, lib, run = setup
    first, second = run["spec"]["steps"]
    assignment = {"step_id": first["step_id"], "role_id": first["role_id"], "agent_id": "a",
                  "assignment_id": "id", "rejected_submissions": []}
    context = workflow_guides.context(run, assignment, [])
    assert lib.hints(context)["items"]
    repeated = workflow_guides.context(run, {**assignment, "step_id": second["step_id"]}, [])
    assert not lib.hints(repeated)["items"]
    first["workers"] = [{"id": "a"}, {"id": "b"}]
    worker_a = workflow_guides.context(run, assignment, [])
    worker_b = workflow_guides.context(run, {**assignment, "agent_id": "b"}, [])
    assert len({context["work_id"], worker_a["work_id"], worker_b["work_id"]}) == 3


def test_hints_never_displace_required_knowledge(setup):
    controller, _, _ = setup
    options = {"assignment": {"exclusive_paths": [], "allowed_actions": ["read"]},
               "role_id": "role-first", "task": "import"}
    pack = build_assignment_pack(controller.knowledge_dir, max_pack_bytes=32000, **options)
    size = len(json.dumps(pack, separators=(",", ":")).encode())
    assert build_assignment_pack(controller.knowledge_dir, max_pack_bytes=size,
                                 guide_hints=lambda p: {"items": ["large" * 100]}, **options) == pack
