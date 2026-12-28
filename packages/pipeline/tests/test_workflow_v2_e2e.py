from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

import pytest

from pipeline.workflow_controller import WorkflowController, provider_binding
from pipeline.workflow_engine import cancel_run
from pipeline.workflow_spec import WorkflowContractError


FIXTURES = Path(__file__).parent / "fixtures" / "workflow_v2"
TASK = "Implement the workflow integration fixture"
ORG = "org-fixture"


def load_fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def document(path, metadata):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{json.dumps(metadata)}\n---\nSynthetic integration fixture.\n", encoding="utf-8")


def git(repository, *args):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    return subprocess.run(
        ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.autocrlf=false",
         "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
        cwd=repository, env=env, check=True, capture_output=True, text=True,
    ).stdout.strip()


def is_verified(content):
    if content.startswith(b"{"):
        operations = json.loads(content)["operations"]
        return bool(operations) and all(op["content"].startswith("verified:") for op in operations)
    return content.startswith(b"verified:")


@pytest.fixture
def install(tmp_path):
    def make_controller(*, channels=(), parallel=False, retries=2):
        spec = load_fixture("workflow")
        spec["communication"]["edges"] = list(channels)
        spec["budgets"]["max_corrective_retries_per_edge"] = retries
        if parallel:
            spec["steps"][0]["workers"] = [
                {"id": worker, "assigned_paths": [f"src/{worker}/"]} for worker in ("left", "right")
            ]
        paths = ["src/left", "src/right"] if parallel else ["src"]
        for directory in paths:
            target = tmp_path / directory / "fixture.txt"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"baseline\n")
        git(tmp_path, "init", "--template=")
        git(tmp_path, "add", "src")
        git(tmp_path, "commit", "-m", "Synthetic workflow baseline")
        knowledge = tmp_path / "knowledge"
        for step in spec["steps"]:
            role = step["role_id"]
            document(knowledge / f"{role}.md", {"id": role, "type": "role"})
            for policy in step["required_policy_ids"]:
                document(knowledge / f"{policy}.md", {"id": policy, "type": "policy"})
        document(knowledge / "workflows" / "fixture.md", {
            **spec, "id": spec["workflow_id"], "type": "workflow", "default": True,
        })

        observations = []
        completions = []

        def check(artifacts, inputs):
            observations.append((tuple(artifacts), tuple(inputs)))
            return int(not all(is_verified(content) for content in artifacts.values()))

        def reopen():
            return WorkflowController(
                organization_id=ORG, repository=tmp_path, knowledge_dir=knowledge,
                data_dir=tmp_path / "data", checks={"unit": check, "review": check},
                hooks={"feature-complete": lambda run: completions.append(run["run_id"])},
            )

        return reopen, observations, completions

    return make_controller


def dispatch(controller, run_id, step, attempt, *, inputs=(), worker_id=None):
    run = controller.inspect(run_id)
    output = controller.dispatch(run_id, expected_version=run["version"],
                                 provider=provider_binding(ORG, "mock"), worker_id=worker_id)
    assignment = output["assignment"]
    assert (assignment["run_id"], assignment["step_id"], assignment["attempt"]) == (run_id, step, attempt)
    assert assignment["predecessor_submission_ids"] == list(inputs)
    assert set(assignment["required_policy_ids"]) <= set(output["pack"]["injected_ids"])
    return assignment


def actor(assignment):
    return {key: assignment[key] for key in ("assignment_id", "session_id")}


def submit(controller, assignment, label, *, supersedes=None, finding=None, verified=True):
    content = f"{'verified' if verified else 'invalid'}:{label}"
    if assignment["output_contract"] == "patch-v1":
        (directory,) = assignment["exclusive_paths"]
        path = f"{directory}fixture.txt"
        content = json.dumps({
            "version": "patch-v1",
            "assignment_id": assignment["assignment_id"],
            "baseline_head": git(controller.repository, "rev-parse", "HEAD"),
            "operations": [{"kind": "modify", "path": path, "content": content + "\n"}],
        })
    receipt = controller.record(
        assignment["run_id"], **actor(assignment), artifacts={label: content},
        result={
            "assignment_id": assignment["assignment_id"], "result_id": label,
            "output_contract_version": assignment["output_contract"],
            "supersedes_submission_id": supersedes, "finding_dispositions": {finding: "fixed"} if finding else {},
            "artifacts": [{"artifact_id": label, "immutable": True,
                           "digest": "sha256:" + hashlib.sha256(content.encode()).hexdigest()}],
            "checks": [{"check_id": key, "exit_code": 0, "observed_result": "pass"}
                       for key in assignment["required_checks"]],
        },
    )
    assert receipt["run_id"] == assignment["run_id"]
    if assignment["output_contract"] == "patch-v1":
        assert receipt["patch"]["changed_paths"] == [path]
        assert (controller.repository / path).read_bytes() == b"baseline\n"
    return receipt


def rejection_request(assignment, submission, event, *, observed=None):
    packet = dict(load_fixture("linear")["rejection_packet"])
    packet.update(event_id=event, affected_artifact_id=submission, revision=assignment["revision"])
    if observed:
        packet.update(observed=observed, sanitized_evidence={"exit_code": 1, "summary": observed})
    return {**actor(assignment), "submission_id": submission, "rejection": packet}


def reject(controller, assignment, submission, event, *, observed=None):
    return controller.reject(assignment["run_id"], **rejection_request(assignment, submission, event, observed=observed))


def commit_then_interrupt(controller, run_id, operation, request):
    code = """
import json
from pathlib import Path
import sys
from pipeline.workflow_controller import WorkflowController

root, organization, run_id, operation, request = sys.argv[1:]
root = Path(root)
controller = WorkflowController(organization_id=organization, repository=root,
                                knowledge_dir=root / 'knowledge', data_dir=root / 'data',
                                checks={'unit': lambda *_: 0, 'review': lambda *_: 0})
receipt = getattr(controller, operation)(run_id, **json.loads(request))
ready = root / f'{operation}.ready'
partial = ready.with_suffix('.partial')
partial.write_text(json.dumps(receipt), encoding='utf-8')
partial.replace(ready)
sys.stdin.read()
"""
    with subprocess.Popen(
        [sys.executable, "-B", "-c", code, str(controller.repository), ORG, run_id, operation, json.dumps(request)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as process:
        ready = controller.repository / f"{operation}.ready"
        deadline = monotonic() + 15
        try:
            while not ready.is_file() and process.poll() is None and monotonic() < deadline:
                sleep(0.02)
            if process.poll() is not None:
                pytest.fail(f"Fixture writer exited before interruption: {process.stderr.read()}")
            assert ready.is_file(), f"Fixture writer never committed {operation}"
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
    assert process.returncode != 0
    return json.loads(ready.read_text(encoding="utf-8"))


@pytest.mark.parametrize("nested", [False, True], ids=["linear", "nested"])
def test_rejection_reopens_exact_predecessor_and_completes_once(install, nested):
    reopen, observations, completions = install()
    controller = reopen()
    run_id = load_fixture("nested-rejection" if nested else "linear")["run_id"]
    assert controller.preview(TASK)["workflow"]["communication"]["edges"] == []
    controller.start(run_id, TASK)
    implementation = dispatch(controller, run_id, "implement", 1)
    with pytest.raises(WorkflowContractError, match="required server check did not pass"):
        submit(controller, implementation, "unverified", verified=False)
    submit(controller, implementation, "a1")
    tester = dispatch(controller, run_id, "test", 1, inputs=["a1"])
    submit(controller, tester, "b1")
    reviewer = dispatch(controller, run_id, "review", 1, inputs=["b1"])
    assignments = [implementation, tester, reviewer]
    with pytest.raises(WorkflowContractError, match="REFUSE_NOT_PREDECESSOR"):
        reject(controller, reviewer, "a1", "wrong-submission")
    rejection = commit_then_interrupt(
        controller, run_id, "reject", rejection_request(reviewer, "b1", "review-reject"),
    )
    assert rejection["target_step_id"] == "test"
    controller = reopen()
    resumed = controller.inspect(run_id)
    assert resumed["active_step_id"] == "test"
    assert resumed["findings"]["F-1"]["status"] == "open"
    assert reject(controller, reviewer, "b1", "review-reject") == rejection
    tester_retry = dispatch(controller, run_id, "test", 2, inputs=["a1"])
    assignments.append(tester_retry)
    assert tester_retry["rejection_findings"][0]["finding_id"] == "F-1"
    with pytest.raises(WorkflowContractError, match="REFUSE_STALE"):
        submit(controller, reviewer, "late-review")

    if nested:
        assert reject(controller, tester_retry, "a1", "test-propagate", observed="Reproduced implementation defect")[
            "target_step_id"
        ] == "implement"
        repair = dispatch(controller, run_id, "implement", 2)
        submit(controller, repair, "a2", supersedes="a1", finding="F-1")
        tester_retry = dispatch(controller, run_id, "test", 3, inputs=["a2"])
        assignments.extend([repair, tester_retry])

    submit(controller, tester_retry, "b2", supersedes="b1", finding="F-1")
    reviewer_retry = dispatch(controller, run_id, "review", 2, inputs=["b2"])
    assignments.append(reviewer_retry)
    assert len({assignment["session_id"] for assignment in assignments}) == len(assignments)
    assert submit(controller, reviewer_retry, "c2")["status"] == "completion_pending"
    assert reopen().complete(run_id)["status"] == "complete"
    done = reopen().complete(run_id)
    assert completions == [run_id]
    assert done["findings"]["F-1"]["status"] == "resolved"
    assert len(done["findings"]["F-1"]["history"]) == (2 if nested else 1)
    assert done["messages"] == []
    expected_checks = [(('unverified',), ()), (('a1',), ()), (('b1',), ('a1',))]
    if nested:
        expected_checks.append((('a2',), ()))
    expected_checks.extend([(('b2',), ('a2' if nested else 'a1',)), (('c2',), ('b2',))])
    assert observations == expected_checks
    events = controller.store.list_events(run_id)
    assert sum(event["type"] == "hook_reconciled" for event in events) == 1


@pytest.mark.parametrize("order", [("left", "right"), ("right", "left")])
def test_parallel_join_and_declared_channel_round_trip(install, order):
    fixture = load_fixture("collaborative")
    reopen, _, _ = install(channels=fixture["channels"], parallel=True)
    controller = reopen()
    run_id = "collaboration"
    controller.start(run_id, TASK)
    workers = {key: dispatch(controller, run_id, "implement", 1, worker_id=key) for key in order}
    submit(controller, workers[order[0]], order[0])
    assert controller.inspect(run_id)["active_step_id"] == "implement"
    submit(controller, workers[order[1]], order[1])
    assert sum(event["type"] == "step_accepted" for event in controller.store.list_events(run_id)) == 1
    inputs = list(controller.inspect(run_id)["accepted"]["implement"])
    assert set(inputs) == set(order)
    tester = dispatch(controller, run_id, "test", 1, inputs=inputs)
    peer = controller.assign_peer(run_id, expected_version=controller.inspect(run_id)["version"],
                                  step_id="review", provider=provider_binding(ORG, "mock"))
    before = controller.inspect(run_id)
    now = datetime.now(UTC)

    def send(assignment, fixture_message, recipient=None):
        message = {key: fixture_message[key] for key in ("message_id", "correlation_id", "kind", "body")}
        message.update(created_at=now.isoformat(), expires_at=(now + timedelta(minutes=3)).isoformat())
        return controller.message(run_id, **actor(assignment), message=message,
                                  recipient_step_id=recipient or fixture_message["recipient_step_id"])

    question, answer = fixture["messages"]
    with pytest.raises(WorkflowContractError, match="REFUSE_CHANNEL"):
        send(tester, question, "implement")
    with pytest.raises(WorkflowContractError, match="live reverse question"):
        send(peer, answer)
    send(tester, question)
    send(peer, answer)
    with pytest.raises(WorkflowContractError, match="REFUSE_POLICY|REFUSE_STALE"):
        submit(controller, peer, "peer-verdict")
    after = controller.inspect(run_id)
    for field in ("active_step_id", "status", "version", "assignment_ids", "accepted"):
        assert after[field] == before[field]
    assert [message["kind"] for message in after["messages"]] == ["question", "answer"]


def test_dispatch_survives_restart_and_retry_exhaustion_refuses_late_result(install):
    reopen, _, _ = install(retries=0)
    controller = reopen()
    run_id = "limited-retries"
    controller.start(run_id, TASK)
    implementation = commit_then_interrupt(controller, run_id, "dispatch", {
        "expected_version": 1, "provider": provider_binding(ORG, "mock"),
    })["assignment"]
    controller = reopen()
    remote = controller.inspect(run_id)
    assert list(remote["assignment_ids"].values()) == [implementation["assignment_id"]]
    with pytest.raises(WorkflowContractError, match="REFUSE_STALE"):
        controller.dispatch(run_id, expected_version=remote["version"], provider=provider_binding(ORG, "mock"))
    assert len(controller.store.list_outbox(run_id)) == 1
    submit(controller, implementation, "a1")
    tester = dispatch(controller, run_id, "test", 1, inputs=["a1"])
    rejection = reject(controller, tester, "a1", "exhausted")
    assert (rejection["status"], rejection["refusal"]) == ("paused", "REFUSE_BUDGET")
    with pytest.raises(WorkflowContractError, match="REFUSE_RESUME"):
        controller.resume(run_id, expected_version=rejection["version"], reason="retry", event_id="resume")
    cancel_run(controller.store, run_id=run_id, expected_version=rejection["version"], reason="Fixture cancelled")
    with pytest.raises(WorkflowContractError, match="REFUSE_STALE"):
        submit(controller, tester, "late-test")
    assert controller.inspect(run_id)["status"] == "cancelled"
