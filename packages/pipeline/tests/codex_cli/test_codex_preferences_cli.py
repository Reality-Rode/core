"""An owner's provider preference in the real Codex CLI: warn, refuse, allow, suggest and record."""
import json
import re
import tomllib

from codex_rig import call, patch
import pytest
from test_codex_plugin_cli import _calls, _done, _problems, _realityrode, _runs, _sessions, codex, checkout, installed  # noqa: F401

EXCEPTION = "REALITY_RODE_PROVIDER_EXCEPTION"


def _prefer(checkout, role, *rules):
    path = checkout / "knowledge" / "roles" / f"{role}.md"
    path = path if path.exists() else checkout / "knowledge" / f"{role}.md"
    source = path.read_text(encoding="utf-8")
    path.write_text(source.replace("\n---", f"\nprovider_preferences: {json.dumps(rules)}\n---", 1), encoding="utf-8")


def _edit(name):
    return patch(name, f"*** Add File: {name}.txt", "+x")


def test_a_difference_is_a_warning_and_is_recorded(codex, checkout, installed):
    _prefer(checkout, "role-implementer", {"use": ["xai"], "reason": "Small jobs cost less there"})
    _prefer(checkout, "role-reviewer", {"use": ["anthropic/claude-opus-5-6"]})
    first = codex.run("Implement the login form", _calls(_edit("first")))
    seen = first.requests[0].sent
    assert "The owner prefers xai for any job by role-implementer. This session runs on openai. Reason: Small jobs cost less there" in seen
    assert "- role-reviewer: anthropic/claude-opus-5-6 for any job" in seen
    assert (codex.project / "first.txt").exists() and _problems(installed) == []
    codex.run("Implement something else", _done)  # A new session of the same project.
    assert _sessions(installed)[first.session]["provider_preference"]["status"] == "different"


def _command(name, *more, key=None):
    """Run one of the commands that the role pack gives, as the model would."""
    def step(request):
        if request.result(key or name):
            return _done(request)
        label = {"role": "- To change role", "handoff": "- To hand off", "complete": "- When the task is finished",
                 "new-task": "- Only for a different, unrelated task"}[name]
        line = [line for line in request.sent.splitlines() if line.startswith(label)][-1]
        command = re.split(" --(?:role|outcome|task) ", line.split("`")[1])[0]
        return [call(key or name, "exec_command", cmd=" ".join([command, *more]))]
    return step


def test_a_required_provider_stops_edits_until_an_exception(codex, checkout, installed):
    _prefer(checkout, "role-implementer", {"use": ["anthropic"], "require": True})
    refused = codex.run("Implement the login form", _calls(_edit("refused")))
    assert "The owner requires anthropic for any job by role-implementer" in refused.requests[0].sent
    assert not (codex.project / "refused.txt").exists() and _sessions(installed) == {}
    codex.environment[EXCEPTION] = "Claude is out of usage"
    allowed = codex.run("Implement the login form", _calls(_edit("allowed")))
    assert (codex.project / "allowed.txt").exists()
    assert "as an exception: Claude is out of usage" in allowed.requests[0].sent
    codex.run("Finish", _command("complete", "--outcome unknown"), resume=allowed.session)
    [record] = _runs(installed)
    assert (record["provider_preference"]["status"], record["provider_preference"]["exception"]) == ("exception", "Claude is out of usage")


def test_a_role_change_and_a_handoff_are_checked(codex, checkout, installed):
    for role in ("role-reviewer", "role-tester"):
        _prefer(checkout, role, {"use": ["anthropic"], "require": True})
    session = codex.run("Implement the login form", _done).session
    for name, arguments in (("role", "--role role-reviewer"), ("handoff", "--outcome unknown --text 'Done'")):
        run = codex.run("Go on", _command(name, arguments), resume=session)
        assert "requires anthropic" in run.requests[-1].result(name)
        assert _sessions(installed)[session]["role_id"] == "role-implementer"
    run = codex.run("Go on", _command("role", "--role role-reviewer --provider-exception 'Allowed once'", key="again"), resume=session)
    assert "as an exception: Allowed once" in run.requests[-1].result("again")
    assert _sessions(installed)[session]["role_id"] == "role-reviewer"


def test_an_exception_covers_one_step(codex, checkout, installed):
    session = codex.run("Implement the login form", _done).session
    for role in ("role-implementer", "role-reviewer", "role-tester"):
        _prefer(checkout, role, {"use": ["anthropic"], "require": True})
    refused, allowed = "Start this work with anthropic", "as an exception: Once"
    task, handoff, exception = "--task 'Implement the logout form'", "--outcome unknown --text 'Done'", "--provider-exception 'Once'"
    steps = [("new-task", task, refused), ("new-task", f"{task} {exception}", allowed), ("new-task", task, refused),
             ("handoff", handoff, refused), ("handoff", f"{handoff} {exception}", allowed)]
    for number, (name, arguments, expected) in enumerate(steps):
        run = codex.run("Go on", _command(name, arguments, key=f"step{number}"), resume=session)
        assert expected in run.requests[-1].result(f"step{number}")


def test_a_role_agent_uses_the_preferred_model_and_records_it(codex, checkout, installed):
    _prefer(checkout, "role-reviewer", {"use": ["openai/gpt-preferred#high"]})
    done = _realityrode(codex, checkout, "agents", "--project", str(codex.project), "--write")
    assert done.returncode == 0, done.stderr
    agent = tomllib.loads((codex.project / ".codex" / "agents" / "rr-reviewer.toml").read_text(encoding="utf-8"))
    assert (agent["model"], agent["model_reasoning_effort"]) == ("gpt-preferred", "high")

    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            return _done(request)
        if not request.result("start"):
            return [call("start", "spawn_agent", "multi_agent_v1", message="CHILD-TASK implement it", agent_type="rr-reviewer")]
        child = json.loads(json.loads(request.result("start")))["agent_id"]
        return _calls(call("wait", "wait_agent", "multi_agent_v1", targets=[child], timeout_ms=60_000))(request)

    with (codex.home / ".codex" / "config.toml").open("a", encoding="utf-8") as stream:
        stream.write(f"\n[projects.{json.dumps(str(codex.project))}]\ntrust_level = \"trusted\"\n")
    codex.run("MAIN-TASK implement a file", script)
    [record] = _runs(installed)
    assert record["provider_preference"]["status"] == "followed"
    assert record["provider_preference"]["models"] == ["gpt-preferred"]
