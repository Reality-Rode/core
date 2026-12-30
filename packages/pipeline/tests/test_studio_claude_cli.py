"""Draft with a scripted Claude Code. No program, account or network is used here.

`tests/claude_code/test_studio_drafting_cli.py` covers the same connection with the real CLI.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from pipeline.studio_providers import claude_cli
from pipeline.studio_providers.claude_cli import CLAUDE_CLI, ClaudeCli
from test_shadow_interview import _candidate, _request
from test_studio_connections import BRIEF, Gemini, LocalCodex, catalog, select, worker
from test_wizard_plan import PLAN
from test_workflow_proposal import suggestion
from test_workflow_provider_api import document

ACCOUNT = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
           "email": "synthetic@example.test", "orgId": "synthetic-org", "subscriptionType": "max"}


def start(**changes):
    return {"type": "system", "subtype": "init", "tools": ["StructuredOutput"], "mcp_servers": [],
            "plugins": [{"name": "x", "source": "x@builtin"}], "apiKeySource": "none",
            "output_style": "default", "served_by_anthropic": True, **changes}


def done(**changes):
    return {"type": "result", "subtype": "success", "is_error": False, "structured_output": {"ok": True},
            "usage": {"input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 4}, **changes}


def said(model="claude-sonnet-5-6"):
    return {"type": "assistant", "message": {"model": model}}


class Scripted(ClaudeCli):
    """Replace only the two places that start a program."""

    def __init__(self, program):
        super().__init__(find=lambda: program)
        self.version, self.account = "2.1.358 (Claude Code)", dict(ACCOUNT)
        self.events, self.candidate, self.runs = None, None, []

    def _ask(self, executable, *arguments):
        return self.version if arguments == ("--version",) else json.dumps(self.account)

    def _run(self, command, folder, task, deadline):
        assert not list(folder.iterdir())
        role = Path(command[command.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
        self.runs.append((command, task))
        events = self.events
        if events is None:
            sample = role.startswith("Return the supplied sample")
            events = [start(), said(), done(structured_output=json.loads(task) if sample else self.candidate)]
        return "\n".join(map(json.dumps, events)).encode()


@pytest.fixture
def cli(tmp_path):
    program = tmp_path / "claude"
    program.write_text("")
    return Scripted(program)


@pytest.fixture
def studio(worker, cli):
    service, _ = worker
    service.generation.claude_cli = cli
    return service


def turn(cli, **changes):
    cli.status()
    return cli.run_turn(**{
        "model": "sonnet", "expected_revision": cli.revision, "role_pack": "ROLE", "task_input": "PRIVATE TASK",
        "output_schema": {"type": "object"}, "validate_result": lambda value: value, "timeout_seconds": 5, **changes})


def test_draft_refine_plan_and_shadowing_use_the_connection(studio, cli):
    row = catalog(studio, "alpha")[CLAUDE_CLI]
    assert row["installed"] and row["signed_in"] and row["billing"] == "subscription"
    assert "sonnet" in [item["model"] for item in row["models"]]
    assert not any(item["verified"] for item in row["models"])
    choice = select(row, "sonnet")
    source = {"provider": CLAUDE_CLI, "model": "sonnet"}

    cli.candidate = {"artifact_markdown": document({"type": "policy", "id": BRIEF["target_id"]}), "summary": "Review"}
    first = studio.request("alpha", "draft", {**choice, **BRIEF})
    assert first["source"] == source and first["draft"]["provider"] == CLAUDE_CLI, first
    again = studio.request("alpha", "refine", {**choice, "proposal": first["draft"], "feedback": "Keep it brief."})
    assert again["source"] == source
    cli.candidate = PLAN
    plan = select(catalog(studio)[CLAUDE_CLI], "sonnet")
    assert studio.request("default", "project/plan", {**plan, "description": "A small team"})["plan"] == PLAN
    cli.candidate = _candidate()
    assert studio.request("default", "shadow/scenarios", {**_request(), **plan})["ok"]
    cli.candidate = suggestion(["role-studio"])
    assert studio.request("alpha", "draft", {
        **choice, "prompt": "Review it", "kind": "workflow", "target_id": "workflow-review"})["ok"]

    for command, task in cli.runs:
        line = " ".join(command)
        for private in (BRIEF["prompt"], "Keep it brief", "A small team", "A demo is starting", ACCOUNT["email"]):
            assert private not in line
    assert any(BRIEF["prompt"] in task for _, task in cli.runs)
    assert ACCOUNT["email"] not in json.dumps(row)


def test_default_is_saved_and_sign_in_stays_with_claude_code(studio, cli):
    choice = select(catalog(studio, "alpha")[CLAUDE_CLI], "opus")
    assert studio.request("alpha", "provider/default", choice)["ok"]
    assert studio.request("alpha", "provider/catalog", {})["default"] == {"provider": CLAUDE_CLI, "model": "opus"}
    for command in ("provider/login/start", "provider/login/poll", "provider/login/cancel", "provider/disconnect"):
        assert studio.request("alpha", command, {"provider": CLAUDE_CLI})["error"] == "REFUSE_PROVIDER"
    assert not cli.runs


def test_a_passed_check_marks_only_that_model_and_account(studio, cli):
    cli.candidate = {"ok": True}
    assert studio.request("alpha", "provider/test", select(catalog(studio, "alpha")[CLAUDE_CLI], "sonnet"))["ok"]
    verified = lambda: [item["model"] for item in catalog(studio, "alpha")[CLAUDE_CLI]["models"] if item["verified"]]
    assert verified() == ["sonnet"]
    cli.account["orgId"] = "another-org"
    assert verified() == []


@pytest.mark.parametrize(("version", "account", "installed", "refusal"), [
    ("2.1.357 (Claude Code)", {}, True, "REFUSE_CLI_VERSION"),
    ("unexpected", {}, True, "REFUSE_CLI_VERSION"),
    (None, {"loggedIn": False, "authMethod": "none"}, True, "REFUSE_SIGNED_OUT"),
    (None, {"authMethod": "third_party", "apiProvider": "bedrock"}, True, "REFUSE_AUTH_POLICY"),
    (None, {"authMethod": "oauth_token"}, True, "REFUSE_AUTH_POLICY"),
    (None, {"authMethod": "something_new"}, True, "REFUSE_AUTH_POLICY"),
])
def test_connection_problems_offer_no_models(studio, cli, version, account, installed, refusal):
    cli.version = version or cli.version
    cli.account.update(account)
    row = catalog(studio)[CLAUDE_CLI]
    assert (row["installed"], row["signed_in"], row["refusal"], row["models"]) == (installed, False, refusal, [])


def test_missing_program(studio):
    studio.generation.claude_cli = ClaudeCli()
    row = catalog(studio)[CLAUDE_CLI]
    assert not row["installed"] and row["refusal"] == "REFUSE_NOT_INSTALLED"


@pytest.mark.parametrize(("method", "source"), [("api_key", "ANTHROPIC_API_KEY"), ("api_key_helper", "apiKeyHelper")])
def test_api_key_billing_is_reported(cli, method, source):
    cli.account.update(authMethod=method, apiKeySource=source)
    assert cli.status()["billing"] == "api"
    cli.events = [start(apiKeySource=source), said(), done()]
    assert turn(cli)["usage"] == {"status": "available", "input_tokens": 5, "output_tokens": 4}


def test_the_dashboards_own_keys_are_not_passed_on(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN",
                 "RR_WORKFLOW_OPERATOR_TOKEN", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "synthetic")
    assert "synthetic" not in claude_cli._environment().values()


@pytest.mark.parametrize(("events", "refusal"), [
    ([start(tools=["StructuredOutput", "Bash"]), said(), done()], "REFUSE_TOOL_ISOLATION"),
    ([start(mcp_servers=[{"name": "x"}]), said(), done()], "REFUSE_TOOL_ISOLATION"),
    ([start(plugins=[{"name": "x", "source": "x@market"}]), said(), done()], "REFUSE_TOOL_ISOLATION"),
    ([start(output_style="mine"), said(), done()], "REFUSE_TOOL_ISOLATION"),
    ([start(served_by_anthropic=False), said(), done()], "REFUSE_AUTH_POLICY"),
    ([{"type": "system", "subtype": "hook_started"}, start(), said(), done()], "REFUSE_MANAGED_SETTINGS"),
    ([start(apiKeySource="ANTHROPIC_API_KEY"), said(), done()], "REFUSE_ACCOUNT_CHANGED"),
    ([start(), said("claude-haiku-5-5"), done()], "REFUSE_MODEL"),
    ([start(), done()], "REFUSE_MODEL"),
    ([said(), done()], "REFUSE_PROTOCOL"),
    ([start(), said()], "REFUSE_CONNECTION_LOST"),
    ([start(), said(), done(structured_output=None)], "REFUSE_RESULT"),
    ([start(), said(), done(is_error=True, subtype="error_max_turns")], "REFUSE_RESULT"),
    ([start(), done(is_error=True, result="Not logged in · Please run /login")], "REFUSE_SIGNED_OUT"),
    ([start(), done(is_error=True, api_error_status=401)], "REFUSE_AUTH_EXPIRED"),
    ([start(), done(is_error=True, api_error_status=404)], "REFUSE_MODEL"),
    ([start(), done(is_error=True, api_error_status=429)], "REFUSE_RATE_LIMIT"),
    ([start(), done(is_error=True, api_error_status=400, result="Credit balance is too low")], "REFUSE_QUOTA"),
    ([start(), done(is_error=True, result="secret provider detail")], "REFUSE_CONNECTION_LOST"),
    ([start(), done(is_error=True, api_error_status=400, result="max_tokens exceeds the limit for this model")],
     "REFUSE_CONNECTION_LOST"),
])
def test_unusable_replies_are_refused(cli, events, refusal):
    cli.events = events
    with pytest.raises(ValueError) as caught:
        turn(cli)
    assert str(caught.value) == refusal


def test_broken_output_and_rejected_results(cli, monkeypatch):
    def reject(value):
        raise ValueError("private detail")

    cli.events = [start(), said(), done()]
    with pytest.raises(ValueError, match="^REFUSE_RESULT$"):
        turn(cli, validate_result=reject)
    monkeypatch.setattr(cli, "_run", lambda *_: b"not json")
    with pytest.raises(ValueError, match="^REFUSE_PROTOCOL$"):
        turn(cli)


def test_account_change_during_a_request_discards_the_reply(cli):
    def validate(value):
        raise AssertionError("must not be reached")

    run = cli._run

    def switch(*args):
        output = run(*args)
        cli.account["orgId"] = "another-org"
        return output

    cli._run, cli.events = switch, [start(), said(), done()]
    with pytest.raises(ValueError, match="^REFUSE_ACCOUNT_CHANGED$"):
        turn(cli, validate_result=validate)


def test_oversized_formats_and_unsafe_models_never_start(cli):
    for changes, refusal in (({"output_schema": {"enum": ["x" * 31_000]}}, "REFUSE_TURN_INPUT"),
                             ({"model": "--resume"}, "REFUSE_MODEL"), ({"model": "a b"}, "REFUSE_MODEL")):
        with pytest.raises(ValueError, match=f"^{refusal}$"):
            turn(cli, **changes)
    assert not cli.runs


@pytest.mark.skipif(os.name != "nt", reason="npm's batch file is a Windows detail")
def test_npm_installation_is_started_without_a_shell(tmp_path, monkeypatch):
    program = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    program.parent.mkdir(parents=True)
    program.write_text("")
    (tmp_path / "claude.cmd").write_text("")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert FIND() == program


def test_relative_path_entries_are_ignored(tmp_path, monkeypatch):
    name = "claude.exe" if os.name == "nt" else "claude"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / name).write_text("")
    (tmp_path / "bin" / name).chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("PATH", "bin")
    assert FIND() is None
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert FIND() == tmp_path / "bin" / name


# conftest.py replaces the search for every test, so keep the real one.
FIND = claude_cli.find_executable

# A parent that starts a child, says so, then waits. The child would write a file later.
TREE = """
import subprocess, sys, time
subprocess.Popen([sys.executable, "-c", "import sys,time; time.sleep(3); open(sys.argv[1],'w')", sys.argv[1]])
open(sys.argv[2], "w").close()
time.sleep(60)
"""


@pytest.mark.parametrize("ending", ["timeout", "cancel"])
def test_the_whole_process_tree_ends(tmp_path, ending):
    late, ready = tmp_path / "late", tmp_path / "ready"
    connection = ClaudeCli(find=lambda: None, environment=lambda: dict(os.environ))
    command = [sys.executable, "-c", TREE, str(late), str(ready)]

    def cancel():
        while not ready.exists():
            time.sleep(0.02)
        connection.close()

    if ending == "cancel":
        threading.Thread(target=cancel, daemon=True).start()
    began = time.monotonic()
    with pytest.raises(ValueError, match="REFUSE_TIMEOUT" if ending == "timeout" else "REFUSE_CANCELLED"):
        connection._run(command, tmp_path, "task", began + (2 if ending == "timeout" else 30))
    assert ready.exists() and time.monotonic() - began < 15
    time.sleep(3.5)
    assert not late.exists()
    # The connection is free for the next request.
    assert connection._run([sys.executable, "-c", "print(input())"], tmp_path, "again", time.monotonic() + 20).split() == [b"again"]


def test_a_status_question_cannot_hang(tmp_path, monkeypatch):
    late, ready = tmp_path / "late", tmp_path / "ready"
    monkeypatch.setattr(claude_cli, "_ASK_SECONDS", 2)
    connection = ClaudeCli(find=lambda: None, environment=lambda: dict(os.environ))
    began = time.monotonic()
    with pytest.raises(ValueError, match="REFUSE_TIMEOUT"):
        connection._ask(Path(sys.executable), "-c", TREE, str(late), str(ready))
    assert ready.exists() and time.monotonic() - began < 10


def test_only_one_request_runs_at_a_time(tmp_path):
    connection = ClaudeCli(find=lambda: None)
    connection._running = object()
    with pytest.raises(ValueError, match="REFUSE_BACKEND_BUSY"):
        connection._run([sys.executable], tmp_path, "", 0)


@pytest.mark.skipif(os.name != "nt", reason="Linux stops the worker with a signal it can handle")
def test_a_killed_worker_takes_the_program_with_it(tmp_path):
    late, ready = tmp_path / "late", tmp_path / "ready"
    source = Path(claude_cli.__file__).parents[2]
    script = (
        "import os,sys,time; from pathlib import Path; from pipeline.studio_providers.claude_cli import ClaudeCli;"
        "ClaudeCli(environment=lambda: dict(os.environ))._run([sys.executable,'-c',*sys.argv[1:]], Path('.'), '', time.monotonic()+60)"
    )
    worker = subprocess.Popen([sys.executable, "-c", script, TREE, str(late), str(ready)], cwd=tmp_path,
                              env={**os.environ, "PYTHONPATH": os.pathsep.join([str(source), os.environ.get("PYTHONPATH", "")])})
    try:
        deadline = time.monotonic() + 30
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ready.exists()
    finally:
        worker.kill()
        worker.wait(10)
    time.sleep(3.5)
    assert not late.exists()
