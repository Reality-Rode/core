"""Managed steps through the real CLI, offline: isolation, refusals and a whole workflow."""
import base64
import json
from pathlib import Path
import re
import sys
import tempfile
import threading

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import claude_rig  # noqa: E402
from claude_rig import FakeApi, text, tool  # noqa: E402
from pipeline import claude_provider  # noqa: E402
from pipeline.claude_provider import ClaudeProvider  # noqa: E402
from pipeline.studio_providers.claude_cli import _SWITCHES  # noqa: E402
from pipeline.workflow_controller import provider_binding  # noqa: E402
from pipeline.workflow_engine import cancel_run  # noqa: E402
from pipeline.workflow_spec import WorkflowContractError  # noqa: E402
from test_studio_drafting_cli import plant  # noqa: E402
from test_workflow_v2_e2e import ORG, TASK, install  # noqa: E402, F401

MODEL = "claude-sonnet-5-6"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
PNG = base64.b64decode(  # One pixel.
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def refuses(reason):
    return pytest.raises(WorkflowContractError, match=f"^{reason}")


def asked(request):
    """The text of the step, without the notes that Claude Code adds."""
    content = request.body["messages"][0]["content"]
    texts = [content] if isinstance(content, str) else [block.get("text", "") for block in content]
    return next(value for value in texts if value.startswith(("{", "Return a JSON object with the single field echo")))


def answer(reply=lambda task: {"ok": True}):
    """Pass the synthetic check, then answer the real text with `reply`."""
    def script(request):
        if request.has_result("s1"):
            return [text("done")]
        words = asked(request)
        echo = re.search(r"exact string ([\w-]+)\.$", words)
        return [tool("StructuredOutput", "s1", **({"echo": echo[1]} if echo else reply(json.loads(words))))]
    return script


def connect(cli, space, url, model=MODEL, **changes):
    environment = {**claude_rig._environment(space, url, None), **_SWITCHES, "CLAUDE_CODE_MAX_RETRIES": "0", **changes}
    program = Path(cli[0])
    return ClaudeProvider(provider_binding(ORG, "claude-local", model), find=lambda: program,
                          environment=lambda: {key: value for key, value in environment.items() if value})


def checked(connection):
    report = connection.probe(synthetic_input="rr_check", timeout_seconds=90)
    assert report["refusal"] is None and connection.status()["states"]["execution_permitted"], report
    return connection


def step(connection, **changes):
    return connection.run_turn(**{
        "role_pack": "ROLE-PACK", "task_input": '{"task":"PRIVATE-TASK"}', "output_schema": SCHEMA,
        "validate_result": lambda value: value, "timeout_seconds": 60, **changes})


def sent(api):
    return "\n".join(request.sent for request in api.requests)


def test_a_step_loads_nothing_extra_and_leaves_nothing_behind(cli, space):
    marker = plant(space)
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        reply = step(checked(connection), images=(PNG,))
    assert reply["result"] == {"ok": True} and reply["usage"]["status"] == "available"
    assert not api.errors and not marker.exists() and "PLANTED" not in sent(api)
    assert "ROLE-PACK" in sent(api) and "PRIVATE-TASK" in sent(api) and "image/png" in sent(api)
    assert all(request.tool_names <= {"StructuredOutput", "DeferredToolPlaceholder"} for request in api.requests)
    assert not [path for path in (space.home / ".claude").rglob("*.jsonl") if "PRIVATE-TASK" in path.read_text("utf-8")]
    assert not list((space.root / "temp").glob("rr-*"))


def test_a_file_named_in_the_text_is_not_read(cli, space):
    secret = space.root / "private.txt"
    secret.write_text("FILE-CONTENT", encoding="utf-8")
    task = json.dumps({"task": f"Summarize @{secret.as_posix()} please"})
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        step(checked(connection), task_input=task)
    assert secret.name in sent(api) and "FILE-CONTENT" not in sent(api)


def test_text_needs_a_passed_check(cli, space):
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        with refuses("REFUSE_PROVIDER"):
            step(connection)
        assert connection.status()["states"]["execution_permitted"] is False
    assert not api.requests


@pytest.mark.parametrize(("change", "refusal"), [
    ({"VERSION": "2.1.357"}, "REFUSE_CLI_VERSION"),
    ({"SETTINGS": {"crossSessionInbound": "other"}}, "REFUSE_MANAGED_SETTINGS"),
])
def test_an_unexpected_session_gets_no_text(cli, space, monkeypatch, change, refusal):
    """The check itself must refuse, after the synthetic check has passed."""
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        checked(connection)
        before = len(api.requests)
        for name, value in change.items():
            monkeypatch.setattr(claude_provider, name, value)
        with refuses(refusal):
            step(connection)
    assert len(api.requests) == before and "PRIVATE-TASK" not in sent(api)


def test_loaded_instructions_stop_the_step(cli, space, monkeypatch):
    """Without the strict flags, planted files load. The check must notice before any text."""
    plant(space)
    loose = tuple(item for item in claude_provider._LAUNCH if item != "--safe-mode")
    loose = tuple("user" if item == "" and loose[index - 1] == "--setting-sources" else item
                  for index, item in enumerate(loose))
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        checked(connection)
        monkeypatch.setattr(claude_provider, "_LAUNCH", loose)
        with refuses("REFUSE_(TOOL_ISOLATION|MANAGED_SETTINGS)"):
            step(connection)
    assert "PRIVATE-TASK" not in sent(api)


def test_a_refused_delivery_gets_no_text(cli, space):
    def withdrawn():
        raise WorkflowContractError("REFUSE_INPUT: permission changed")

    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        with refuses("REFUSE_INPUT: permission changed"):
            step(checked(connection), before_send=withdrawn)
        with refuses("REFUSE_PROVIDER"):  # A failed step ends the connection.
            step(connection)
    assert "PRIVATE-TASK" not in sent(api)


def test_another_tool_call_is_refused(cli, space):
    def script(request):
        if "PRIVATE-TASK" in request.sent and not request.has_result("b1"):
            return [tool("Bash", "b1", command="echo hello")]
        return answer()(request)

    with FakeApi(script) as api, connect(cli, space, api.url) as connection:
        with refuses("REFUSE_TOOL_ISOLATION"):
            step(checked(connection))


def test_a_changed_account_is_refused(cli, space):
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        checked(connection)
        connection._account = "another account"
        with refuses("REFUSE_ACCOUNT_CHANGED"):
            step(connection)
    assert "PRIVATE-TASK" not in sent(api)


@pytest.mark.parametrize("model", ["sonnet", "claude-unknown-1"])
def test_only_exact_known_models_run(cli, space, model):
    with FakeApi(answer()) as api, connect(cli, space, api.url, model) as connection:
        assert connection.probe(synthetic_input="rr_check", timeout_seconds=60)["refusal"] == "REFUSE_MODEL"
    assert not api.requests


@pytest.mark.parametrize("cancel", [False, True])
def test_a_slow_step_ends(cli, space, cancel):
    arrived, release = threading.Event(), threading.Event()

    def script(request):
        if "PRIVATE-TASK" in request.sent:
            arrived.set()
            release.wait(60)
        return answer()(request)

    with FakeApi(script) as api, connect(cli, space, api.url) as connection:
        checked(connection)
        if cancel:
            threading.Thread(target=lambda: (arrived.wait(60), connection.close()), daemon=True).start()
        try:
            with refuses("REFUSE_CANCELLED" if cancel else "REFUSE_TIMEOUT"):
                step(connection, timeout_seconds=60 if cancel else 12)
        finally:
            release.set()
    assert arrived.is_set()


@pytest.mark.parametrize("moment", ["before the session", "before the text", "after the reply", "during the check"])
def test_a_close_at_any_moment_stops_the_step(cli, space, monkeypatch, moment):
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        if moment == "during the check":
            original = connection._turn
            monkeypatch.setattr(connection, "_turn", lambda *a, **k: (original(*a, **k), connection.close())[0])
            assert connection.probe(synthetic_input="rr_check", timeout_seconds=90)["refusal"] == "REFUSE_CANCELLED"
            assert connection.status()["states"]["execution_permitted"] is False
            return
        checked(connection)
        check, calls = connection._cli._check, []

        def closing(revision):
            calls.append(revision)
            if len(calls) == (1 if moment == "before the session" else 2):
                connection.close()
            return check(revision)

        if moment != "before the text":
            monkeypatch.setattr(connection._cli, "_check", closing)
        with refuses("REFUSE_CANCELLED"):
            step(connection, before_send=connection.close if moment == "before the text" else None)
    assert ("PRIVATE-TASK" in sent(api)) == (moment == "after the reply")


def test_a_new_version_gets_no_instructions(cli, space, monkeypatch):
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        checked(connection)
        key = next(iter(connection._cli._versions))
        connection._cli._versions[key] = (2, 1, 359)
        monkeypatch.setattr(claude_provider, "_Session", lambda *_: pytest.fail("started"))
        with refuses("REFUSE_CLI_VERSION"):
            step(connection)


def test_a_locked_down_shared_folder_falls_back(space, monkeypatch):
    make, tried = Path.mkdir, []

    def locked(self, *args, **options):
        if self.parent == space.root / "shared":
            tried.append(self)
            raise PermissionError("denied")
        return make(self, *args, **options)

    monkeypatch.setenv("PROGRAMDATA", str(space.root / "shared"))
    monkeypatch.setattr(Path, "mkdir", locked)
    with claude_provider._empty_folder() as folder:
        assert folder.is_dir() and not list(folder.iterdir())
    assert len(tried) == (sys.platform == "win32") and not folder.exists()


def test_the_instructions_are_gone_before_the_text_is_sent(cli, space):
    left = []
    with FakeApi(answer()) as api, connect(cli, space, api.url) as connection:
        checked(connection)
        folders = Path(tempfile.gettempdir())
        step(connection, before_send=lambda: left.extend(
            path for path in folders.glob("rr-claude-*/instructions.txt") if path.read_text("utf-8") == "ROLE-PACK"))
    assert not left and "ROLE-PACK" in sent(api)


# A whole workflow. The stand-in model plays each role; the controller and the CLI are real.


def submit(name, content, findings=()):
    return {"action": "submit", "reject": None, "message": None, "request_folder": None, "submit": {
        "artifact_id": name, "content": content, "review_observations": None,
        "finding_dispositions": [{"finding_id": item, "disposition": "fixed"} for item in findings]}}


def reject(submission):
    return {"action": "reject", "submit": None, "message": None, "request_folder": None, "reject": {
        "submission_id": submission, "affected_artifact_id": "b1", "category": "fixture_failure", "finding_ids": ["F-1"],
        "failed_check": "review", "expected": "a verified report", "observed": "a gap",
        "evidence_digest": "sha256:" + "a" * 64, "acceptance_conditions": ["close the gap"],
        "finding_ratings": None, "review_observations": None}}


def play(task):
    findings = [item["finding_id"] for item in task["rejection_findings"]]
    if task["output_contract"] == "patch-v1":
        patch = {**task["contract"]["content"], "operations": [
            {"kind": "modify", "path": "src/fixture.txt", "content": "verified:a1\n"}]}
        return submit("a1", json.dumps(patch))
    if task["output_contract"] == "test-report-v1":
        return submit("b2", "verified:b2", findings) if findings else submit("b1", "verified:b1")
    if task["revision"] == 1:
        return reject(task["predecessor_submission_ids"][0])
    return submit("c1", "verified:c1")


@pytest.fixture
def workflow(cli, space, install):  # noqa: F811
    reopen, observed, completions = install()

    def start(api):
        def controller():
            """Open the stored run again, as after a restart."""
            opened = reopen()

            def connection(binding):
                assert binding["provider_id"] == "claude-local"
                return checked(connect(cli, space, api.url, binding["requested_model"]))

            opened.codex_connection = connection
            opened.authorize_delivery = lambda assignment: None
            return opened

        controller().start("run-1", TASK)
        return controller

    return start, observed, completions


def dispatch(controller):
    run = controller.inspect("run-1")
    return controller.dispatch("run-1", expected_version=run["version"], provider=provider_binding(ORG, "claude-local", MODEL))


def test_a_workflow_with_a_rejection_completes_across_restarts(workflow):
    start, observed, completions = workflow
    with FakeApi(answer(play)) as api:
        controller = start(api)
        seen = []
        for _ in range(5):
            seen.append(controller().inspect("run-1")["active_step_id"])
            dispatch(controller())
    assert not api.errors and seen == ["implement", "test", "review", "test", "review"]
    done = controller().complete("run-1")
    assert done["status"] == "complete" and completions == ["run-1"]
    assert done["findings"]["F-1"]["status"] == "resolved"
    # The host ran its own checks on every accepted result.
    assert [names for names, _ in observed] == [("a1",), ("b1",), ("b2",), ("c1",)]
    # The engine kept the patch to itself. The project file has not changed.
    assert (controller().repository / "src" / "fixture.txt").read_bytes() == b"baseline\n"


def test_a_controller_without_an_operator_refuses_claude(workflow):
    start, _, _ = workflow
    with FakeApi(answer(play)) as api:
        controller = start(api)()
        controller.authorize_delivery = None
        with refuses("REFUSE_ROLLOUT"):
            dispatch(controller)
    assert not api.requests and controller.inspect("run-1")["assignment_ids"] == {}


def test_a_claimed_pass_does_not_satisfy_the_host_check(workflow):
    start, _, _ = workflow

    def boast(task):
        reply = play(task)
        reply["submit"]["content"] = reply["submit"]["content"].replace("verified:", "All checks passed: ")
        return reply

    with FakeApi(answer(boast)) as api:
        controller = start(api)
        with pytest.raises(WorkflowContractError, match="required server check did not pass"):
            dispatch(controller())
    assert controller().inspect("run-1")["accepted"] == {}


def test_a_failed_delivery_is_retried_only_after_the_operator_decides(workflow):
    start, _, _ = workflow
    broken = threading.Event()
    broken.set()

    def script(request):
        if broken.is_set() and asked(request).startswith("{"):
            return [text("no structured result")]
        return answer(play)(request)

    with FakeApi(script) as api:
        controller = start(api)
        with refuses("REFUSE_RESULT"):
            dispatch(controller())
        (effect,) = controller().store.list_outbox("run-1")
        assert effect["status"] == "uncertain"
        run = controller().inspect("run-1")
        with pytest.raises(WorkflowContractError, match="REFUSE_OUTBOX"):
            controller().retry_dispatch("run-1", expected_version=run["version"], effect_id=effect["effect_id"])
        controller().reconcile(
            "run-1", expected_version=run["version"], effect_id=effect["effect_id"], outcome="not_delivered",
            reason="nothing was applied", event_id="decision-1")
        broken.clear()
        run = controller().inspect("run-1")
        controller().retry_dispatch("run-1", expected_version=run["version"], effect_id=effect["effect_id"])
    run = controller().inspect("run-1")
    assert run["active_step_id"] == "test" and run["attempts"]["implement"] == 1


def test_a_cancelled_run_accepts_no_late_result(workflow):
    start, _, _ = workflow
    opened = []

    def cancel_first(task):
        controller = opened[0]()
        cancel_run(controller.store, run_id="run-1", expected_version=controller.inspect("run-1")["version"], reason="stop")
        return play(task)

    with FakeApi(answer(cancel_first)) as api:
        opened.append(start(api))
        with pytest.raises(WorkflowContractError, match="REFUSE_STALE"):
            dispatch(opened[0]())
    run = opened[0]().inspect("run-1")
    assert not api.errors and run["status"] == "cancelled" and run["accepted"] == {}
