"""Install and use the generated plugin with the real CLI. See README.md for how to run these."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from grok_rig import Grok, VERSION, call, find_cli, shell, text
from pipeline import grok_plugin, usage
import pytest

ROOT = Path(__file__).resolve().parents[4]
ACTIVE = "RealityRode is active. Session: "


@pytest.fixture
def grok(tmp_path):
    command, detail = find_cli()
    if command is None:
        if os.environ.get("RR_REQUIRE_GROK_CLI") == "1":
            pytest.fail(detail)
        pytest.skip(detail)
    grok = Grok(command, tmp_path / "rig")
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid"]
    (grok.project / "old.py").write_text("x = 1\n", newline="\n")
    for arguments in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "first"]):
        subprocess.run([*git, *arguments], cwd=grok.project, check=True)
    return grok


@pytest.fixture
def checkout(tmp_path):
    """Copy what the plugin needs, so records stay out of the repository."""
    copy = tmp_path / "a checkout"
    for source in [*ROOT.glob("packages/*/src"), ROOT / "knowledge", ROOT / "shared", ROOT / "integrations"]:
        shutil.copytree(source, copy / source.relative_to(ROOT), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", copy)
    return copy


def _realityrode(grok, checkout, *arguments):
    path = os.pathsep.join([str(Path(grok.command[0]).parent), grok.environment["PATH"]])
    return subprocess.run([sys.executable, "-I", "-B", str(checkout / "integrations" / "grok" / "realityrode.py"), *arguments],
                          cwd=grok.project, env={**grok.environment, "PATH": path}, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)


@pytest.fixture
def installed(grok, checkout):
    done = _realityrode(grok, checkout, "setup")
    assert done.returncode == 0, done.stderr
    grok.cli("plugin", "install", str(checkout / "data" / "grok-plugin"), "--trust")
    return checkout / "data"


def _doctor(grok, checkout, *arguments):
    done = _realityrode(grok, checkout, "doctor", "--json", *arguments)
    assert done.stdout, done.stderr
    reply = json.loads(done.stdout)
    return reply["active"], {item["name"]: (item["result"], item["detail"]) for item in reply["checks"]}


def _sessions(data):
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (data / "role-sessions").glob("*.json")}


def _runs(data):
    path = data / "role-runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _problems(data):
    return [path.read_text(encoding="utf-8") for path in (data / "grok-sessions" / "last-hooks").glob("*.txt")]


def _has(request, pack):
    return set(pack.splitlines()) <= set(request.sent.splitlines()) | {""}


def _done(request):
    return [text("done")]


def _steps(*calls):
    """Make these calls one after another, then stop."""
    def script(request):
        return next(([item] for item in calls if request.result(item["id"]) is None), [text("done")])

    return script


LOOK = call("look", "list_dir", target_directory=".")


def test_the_tested_version_is_the_pinned_one():
    assert grok_plugin.TESTED_VERSION == VERSION


def test_a_session_is_admitted_and_recorded_without_manual_commands(grok, checkout, installed):
    active, checks = _doctor(grok, checkout)
    assert not active and "No hook has run" in checks["Last hook"][1]
    change = {"file_path": "old.py", "old_string": "x = 1", "new_string": "x = 2"}
    first = grok.run("Implement the login form", _steps(
        call("early", "write", file_path="src/a.py", content="x\n"), LOOK, call("add", "write", file_path="src/a.py", content="x\n"),
        call("read", "read_file", target_file="old.py"), call("change", "search_replace", **change)))
    last = first.requests[-1]
    [(session, saved)] = _sessions(installed).items()
    assert session == first.session and saved["role_id"] == "role-implementer" and _problems(installed) == []
    assert saved["provider"] == "xai"
    # The first change waits until the role pack has arrived, which is once.
    assert "Run list_dir on the project first" in last.result("early")
    assert not _has(first.requests[1], saved["pack_text"]) and _has(first.requests[2], saved["pack_text"])
    assert last.sent.count(ACTIVE) == 1
    assert (grok.project / "src" / "a.py").exists() and (grok.project / "old.py").read_text() == "x = 2\n", last.sent[-3000:]
    actions = [json.loads(path.read_text(encoding="utf-8")) for path in
               (installed / "grok-sessions" / session / "actions").glob("*.json")]
    assert {item.get("path") for item in actions} - {None} == {"src/a.py", "old.py"}
    active, checks = _doctor(grok, checkout, "--session", session)
    assert active, checks

    again = grok.run("Review the diff", _steps(LOOK), "--resume", session)
    assert again.requests[-1].sent.count(ACTIVE) == 1  # The conversation still holds the first one.
    assert _sessions(installed)[session]["role_id"] == "role-implementer" and _runs(installed) == []

    grok.run("Implement something else", _done)
    [record] = _runs(installed)
    assert record["id"] == f"run-{session}-1" and record["outcome"] == "unknown"
    assert record["git_check"]["changed"] == ["old.py", "src/a.py"]


def test_a_reviewer_cannot_edit(grok, installed):
    run = grok.run("Review the diff", _steps(
        LOOK, call("write", "write", file_path="new.py", content="x\n"), shell("shell", "echo x > other.py"),
        shell("read", "git status --short")))
    last = run.requests[-1]
    assert "role-reviewer may not edit files" in last.result("write")
    # Nobody can answer a question in this run, and asking one would end it.
    assert "nobody can allow it" in last.result("shell")
    assert not (grok.project / "new.py").exists() and not (grok.project / "other.py").exists()
    assert "exit: 0" in last.result("read"), last.result("read")
    assert _problems(installed) == []


def test_an_agent_is_told_when_nobody_can_answer(grok, installed):
    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            return _steps(shell("shell", "echo x > other.py"))(request)
        return _steps(LOOK, call("start", "spawn_subagent", prompt="CHILD-TASK", description="child", background=False))(request)

    run = grok.run("MAIN-TASK Review the diff", script)
    assert any("nobody can allow it" in (request.result("shell") or "") for request in run.requests)
    assert not (grok.project / "other.py").exists()


def test_agents_have_their_own_roles_and_records(grok, installed):
    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            return _steps(call("child", "write", file_path="child.txt", content="x\n"))(request)
        return _steps(LOOK, call("start", "spawn_subagent", prompt="CHILD-TASK", description="child", background=False))(request)

    run = grok.run("MAIN-TASK implement a file", script)
    child = next(item for item in run.requests if "MAIN-TASK" not in item.sent)
    assert (grok.project / "child.txt").exists() and _problems(installed) == []
    sessions = _sessions(installed)
    [key] = set(sessions) - {run.session}
    assert key.startswith(f"{run.session}-") and sessions[key]["role_id"] == "role-implementer"
    assert sessions[key]["workflow_run_id"] == run.session
    # An agent gets its role pack before its first request.
    assert _has(child, sessions[key]["pack_text"]) and f"{ACTIVE}{key}" in child.sent
    [record] = _runs(installed)
    assert record["id"] == f"run-{key}-1"


def test_a_role_has_its_own_agent_and_token_use(grok, installed):
    """The plugin's agent brings the role, the role's model and effort, and no edit tools."""
    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            return _steps(LOOK)(request)
        return _steps(LOOK, call("start", "spawn_subagent", prompt="CHILD-TASK", description="child", background=False,
                                 subagent_type="realityrode:rr-reviewer"))(request)

    # Requests 3 and 4 are the agent's.
    run = grok.run("MAIN-TASK implement a file", script, used=lambda number: 10 ** (number + 1))
    child = run.requests[2]
    assert ["MAIN-TASK" in item.sent for item in run.requests] == [True, True, False, False, True] and _problems(installed) == []
    tools = {tool["function"]["name"] for tool in child.body["tools"]}
    assert child.body["model"] == "grok-4.7" and child.body["reasoning_effort"] == "high"
    assert "read_file" in tools and not tools & {"write", "search_replace"}
    sessions = _sessions(installed)
    [key] = set(sessions) - {run.session}
    assert sessions[key]["role_id"] == "role-reviewer" and _has(run.requests[3], sessions[key]["pack_text"])

    found = {row["sessions"][0]: row for row in usage.collect(installed.parent, org_id="default", data_dir=installed)["rows"]}
    main, agent = found.pop(run.session), found.pop(key)
    assert found == {} and [main["usage"]["input"], agent["usage"]["input"]] == [1_000_000 + 1_100, 110_000]
    assert [main["calls"], agent["calls"]] == [3, 2] and (agent["provider"], agent["model"]) == ("xai", "grok-4.7")


def test_a_fork_does_not_repeat_the_token_use(grok, installed):
    first = grok.run("Implement a file", _done, used=lambda number: 1_000)
    fork = grok.run("Implement another file", _done, "-r", first.session, "--fork-session", used=lambda number: 30)
    found = {row["sessions"][0]: row["usage"]["input"] for row in usage.collect(installed.parent, org_id="default", data_dir=installed)["rows"]}
    assert found == {first.session: 1_000, fork.session: 30}
    saved = _sessions(installed)
    assert [saved[run.session]["claude_usage"].get("inherited") for run in (first, fork)] == [None, True]


def test_an_edit_in_the_first_reply_waits_too(grok, installed):
    """Grok Build checks every call of a reply before it runs the first one."""
    write = call("write", "write", file_path="new.py", content="x\n")
    last = grok.run("Implement a file", lambda request: [text("done")] if request.result("look") else [LOOK, write]).requests[-1]
    assert ACTIVE in last.sent and "Run list_dir" in last.result("write") and not (grok.project / "new.py").exists()


def test_the_session_can_complete_its_task_and_change_role(grok, checkout, installed):
    def command(request, name):
        line = next(line for line in request.sent.splitlines() if f" {name} --session " in line and "run `" in line)
        return line.split("run `")[1].split("`")[0]

    def script(request):
        if not request.result("look"):
            return [LOOK]
        if not request.result("complete"):
            complete = command(request, "complete").replace("<passed|failed|unknown>", "passed")
            return [shell("complete", complete.replace("<short-name-with-dashes>", "login-form"))]
        if not request.result("role"):
            return [shell("role", command(request, "role").replace("<role-id>", "role-reviewer"))]
        return _steps(call("write", "write", file_path="new.py", content="x\n"))(request)

    last = grok.run("Implement the login form", script).requests[-1]
    assert "Recorded with outcome passed" in last.result("complete"), last.result("complete")
    assert "Role: role-reviewer" in last.result("role") and "may not edit files" in last.result("write")
    assert [record["outcome"] for record in _runs(installed)] == ["passed"]


def test_a_failing_check_stops_an_edit(grok, checkout, installed):
    (checkout / "packages" / "pipeline" / "src" / "pipeline" / "grok_hook.py").write_text("raise RuntimeError\n")
    last = grok.run("Implement a file", _steps(LOOK, call("write", "write", file_path="new.py", content="x\n"))).requests[-1]
    assert "RealityRode is not active" in last.result("write") and not (grok.project / "new.py").exists()


def test_a_large_session_gets_one_warning(grok, installed):
    looks = [call(f"look{number}", "list_dir", target_directory=".") for number in range(5)]
    last = grok.run("Implement a file", _steps(*looks), used=lambda number: 100 if number < 2 else 105_000).requests[-1]
    assert last.sent.count("RealityRode watchdog:") == 1


def test_the_knowledge_server_is_connected(grok, installed):
    last = grok.run("Review the diff", _steps(
        LOOK, call("find", "search_tool", query="realityrode knowledge retrieve"),
        call("use", "use_tool", tool_name="realityrode-knowledge__retrieve", tool_input={"id": "policy-secrets"}))).requests[-1]
    assert "realityrode-knowledge__retrieve" in last.result("find")
    assert "effective_from" in last.result("use"), last.result("use")


def test_it_replaces_the_claude_code_plugin(grok, checkout):
    """Grok Build loads that plugin too, but not its settings. Its edit check then can't start, which stops every call."""
    claude = grok.home / ".claude"
    folder = claude / "plugins" / "cache" / "realityrode" / "realityrode" / "0.1.0"
    shutil.copytree(checkout / "integrations" / "claude-code", folder)
    (claude / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {
        "realityrode@realityrode": [{"scope": "user", "installPath": str(folder), "version": "0.1.0",
                                     "installedAt": "2026-12-30T00:00:00.000Z", "lastUpdated": "2026-12-30T00:00:00.000Z"}]}}))
    (claude / "settings.json").write_text(json.dumps({"enabledPlugins": {"realityrode@realityrode": True}}))
    write = _steps(LOOK, call("write", "write", file_path="new.py", content="x\n"))
    assert "Hook denied" in grok.run("Implement a file", write).requests[-1].result("look")
    assert _realityrode(grok, checkout, "setup").returncode == 0
    grok.cli("plugin", "install", str(checkout / "data" / "grok-plugin"), "--trust")
    last = grok.run("Implement a file", write).requests[-1]
    assert (grok.project / "new.py").exists() and last.sent.count(ACTIVE) == 1
    # The guide's steps to stop using RealityRode in Grok Build.
    (grok.project / "new.py").unlink()
    grok.cli("plugin", "uninstall", "realityrode", "--confirm")
    config = grok.home / ".grok" / "config.toml"
    text = config.read_text()
    assert text.count('enabled = ["realityrode"]') == 1
    config.write_text(text.replace('enabled = ["realityrode"]', 'disabled = ["realityrode"]'))
    last = grok.run("Implement a file", write).requests[-1]
    assert (grok.project / "new.py").exists() and ACTIVE not in last.sent


def test_the_role_pack_returns_after_a_compaction(grok, installed):
    summary = "\n".join(f"{number}. The work on file {number} goes on as the user asked." for number in range(40))  # A short one is refused.

    def script(request):
        if "after the closing </summary> tag" in json.dumps(request.body["messages"][-1]["content"]):
            return [text(f"<summary>{summary}</summary>")]
        number = next(number for number in range(9) if request.result(f"look{number}") is None)
        if summary in request.sent:
            return [text("done")] if ACTIVE in request.sent else [call("after", "list_dir", target_directory=".")]
        return [call(f"look{number}", "list_dir", target_directory=".")]

    run = grok.run("Implement a file", script, used=lambda number: 395_000 if number == 3 else 1_000)
    after = [request for request in run.requests if summary in request.sent]
    # The hook runs beside the session, so with these instant replies it can miss the first result.
    assert ACTIVE not in after[0].sent and after[-1].sent.count(ACTIVE) == 1
    assert _problems(installed) == []
