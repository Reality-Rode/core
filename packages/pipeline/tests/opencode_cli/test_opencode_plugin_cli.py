"""Set up and use the plugin with the real CLI. See README.md for how to run these."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from opencode_rig import OpenCode, VERSION, call, find_cli, shell, steps
from pipeline import opencode_plugin, usage
import pytest

ROOT = Path(__file__).resolve().parents[4]
ACTIVE = "RealityRode is active. Session: "


@pytest.fixture
def opencode(tmp_path):
    command, detail = find_cli()
    if command is None:
        if os.environ.get("RR_REQUIRE_OPENCODE_CLI") == "1":
            pytest.fail(detail)
        pytest.skip(detail)
    opencode = OpenCode(command, tmp_path / "rig")
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid"]
    (opencode.project / "old.py").write_text("x = 1\n", newline="\n")
    for arguments in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "first"]):
        subprocess.run([*git, *arguments], cwd=opencode.project, check=True)
    return opencode


@pytest.fixture
def checkout(tmp_path):
    """Copy what the plugin needs, so records stay out of the repository."""
    copy = tmp_path / "a checkout"
    for source in [*ROOT.glob("packages/*/src"), ROOT / "knowledge", ROOT / "shared", ROOT / "integrations" / "opencode"]:
        shutil.copytree(source, copy / source.relative_to(ROOT), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", copy)
    return copy


def _realityrode(opencode, checkout, *arguments):
    path = os.pathsep.join([str(Path(opencode.command[0]).parent), opencode.environment["PATH"]])
    return subprocess.run([sys.executable, "-I", "-B", str(checkout / "integrations" / "opencode" / "realityrode.py"), *arguments],
                          cwd=opencode.project, env={**opencode.environment, "PATH": path}, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)


@pytest.fixture
def installed(opencode, checkout):
    done = _realityrode(opencode, checkout, "setup")
    assert done.returncode == 0, done.stderr
    opencode.plugins = json.loads(re.search(r'"plugin": (\[.*\])', done.stdout)[1])
    return checkout / "data"


def _doctor(opencode, checkout, *arguments):
    done = _realityrode(opencode, checkout, "doctor", "--json", *arguments)
    assert done.stdout, done.stderr
    reply = json.loads(done.stdout)
    return reply["active"], {item["name"]: (item["result"], item["detail"]) for item in reply["checks"]}


def _sessions(data):
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (data / "role-sessions").glob("*.json")}


def _runs(data):
    path = data / "role-runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _problems(data):
    return [path.read_text(encoding="utf-8") for path in (data / "opencode-sessions" / "last-hooks").glob("*.txt")]


def _has(request, pack):
    """The harness adds a section to the saved pack, so compare its lines."""
    return set(pack.splitlines()) <= set(request.system.splitlines()) | {""}


def _command(request, name, **values):
    """Take one of RealityRode's own commands from the session notes."""
    line = next(line for line in request.system.splitlines() if f" {name} --session " in line)
    values["short-name-with-dashes"] = "login-form"
    return re.sub(r"<([^>]*)>", lambda found: values[found[1].split("|")[0]], line.split("`")[1])


def test_the_tested_version_is_the_pinned_one():
    assert opencode_plugin.TESTED_VERSION == VERSION


def test_a_session_is_admitted_and_recorded_without_manual_commands(opencode, checkout, installed):
    active, checks = _doctor(opencode, checkout)
    assert not active and "No hook has run" in checks["Last hook"][1]
    project = opencode.project
    first = opencode.run("Implement the login form", steps(
        call("write", "write", filePath=str(project / "src" / "a.py"), content="x = 1\n"),
        call("read", "read", filePath=str(project / "old.py")),
        call("edit", "edit", filePath=str(project / "old.py"), oldString="x = 1", newString="x = 2"),
        shell("shell", "echo hello")), provider="xai")
    assert "x = 2" in (project / "old.py").read_text(encoding="utf-8")
    [(session, saved)] = _sessions(installed).items()
    assert session == first.session and saved["role_id"] == "role-implementer" and saved["provider"] == "xai"
    assert _problems(installed) == []
    for request in first.requests:
        assert _has(request, saved["pack_text"]) and request.system.count(ACTIVE) == 1
    actions = [json.loads(path.read_text(encoding="utf-8")) for path in installed.glob(f"opencode-sessions/{session}/actions/*.json")]
    assert {(item["tool"], item.get("path")) for item in actions} == {("Write", "src/a.py"), ("Edit", "old.py"), ("Bash", None)}
    active, checks = _doctor(opencode, checkout, "--session", session)
    assert active, checks
    # Two more messages, one of which reads like another role's work.
    for prompt in ("Review the diff", "Plan the next step"):
        again = opencode.run(prompt, steps(), resume=session, provider="xai")
        assert again.session == session and _has(again.requests[-1], saved["pack_text"])
    assert _sessions(installed)[session]["role_id"] == "role-implementer" and _runs(installed) == []

    opencode.run("Implement something else", steps())
    [record] = _runs(installed)
    assert record["id"] == f"run-{session}-1" and record["outcome"] == "unknown"
    assert record["git_check"]["changed"] == ["old.py", "src/a.py"]


def test_agents_have_their_own_records(opencode, installed):
    def script(request):
        if "CHILD-TASK" in request.user:
            return steps(shell("first", "echo x > child.txt"), shell("child", "echo x > child.txt"))(request)
        return steps(call("task", "task", description="A part", prompt="CHILD-TASK", subagent_type="general"))(request)

    run = opencode.run("Implement a file", script)
    assert (opencode.project / "child.txt").exists() and _problems(installed) == []
    [child] = set(_sessions(installed)) - {run.session}
    assert child.startswith(f"{run.session}-ses_")
    [record] = _runs(installed)
    assert record["id"] == f"run-{child}-1" and record["workflow_run_id"] == run.session
    [request, *_] = [request for request in run.requests if "CHILD-TASK" in request.user]
    assert f"{ACTIVE}{child}" in request.system


def test_a_reviewers_edits_are_stopped(opencode, installed):
    project = opencode.project
    run = opencode.run("Review the login form", steps(
        call("write", "write", filePath=str(project / "new.py"), content="x"),
        call("read", "read", filePath=str(project / "old.py")),
        call("edit", "edit", filePath=str(project / "old.py"), oldString="x = 1", newString="x = 2"),
        shell("first", "echo x > shell.py"), shell("shell", "echo x > shell.py"), shell("look", "git status"),
        call("knowledge", "realityrode-knowledge_search", query="review")))
    last = run.requests[-1]
    assert all("may not edit files" in last.result(name) for name in ("write", "edit"))
    assert "On branch" in last.result("look") and "RealityRode" not in last.result("knowledge")
    assert (project / "old.py").read_text(encoding="utf-8") == "x = 1\n"
    assert "These need no approval" in last.result("first") and "`allow " not in last.result("first")
    code = last.result("shell").split("`allow ")[1][:8]
    assert not (project / "shell.py").exists() and not (project / "new.py").exists()

    opencode.run(f"allow {code}", steps(shell("again", "echo x > shell.py")), resume=run.session)
    assert (project / "shell.py").exists() and _problems(installed) == []


def test_a_role_agent_has_its_role_and_cannot_edit(opencode, installed):
    def script(request):
        if "CHILD-TASK" in request.user:
            return steps(shell("first", "echo x > child.txt"), shell("child", "echo x > child.txt"))(request)
        return steps(call("task", "task", description="A part", prompt="CHILD-TASK implement it", subagent_type="rr-reviewer"))(request)

    run = opencode.run("Implement a file", script)
    requests = [request for request in run.requests if "CHILD-TASK" in request.user]
    saved = _sessions(installed)
    [child] = set(saved) - {run.session}
    assert saved[child]["role_id"] == "role-reviewer" and _has(requests[0], saved[child]["pack_text"])
    tools = {tool["function"]["name"] for tool in requests[0].body["tools"]}
    assert "bash" in tools and not tools & {"edit", "write", "apply_patch"}
    assert "`allow " in requests[-1].result("child") and not (opencode.project / "child.txt").exists()


def test_the_agent_can_complete_its_task_and_change_its_role(opencode, installed):
    def script(request):
        if request.result("complete") is None:
            return [shell("complete", _command(request, "complete", passed="passed"))]
        if request.result("role") is None:
            return [shell("role", _command(request, "role", **{"role-id": "role-reviewer"}))]
        return []

    run = opencode.run("Implement the login form", script)
    assert "Recorded with outcome passed" in run.requests[-1].result("complete")
    [record] = _runs(installed)
    assert record["outcome"] == "passed" and record["role_id"] == "role-implementer"
    # The next request holds the new role only.
    saved = _sessions(installed)[run.session]
    assert saved["role_id"] == "role-reviewer" and _has(run.requests[-1], saved["pack_text"])
    assert run.requests[-1].system.count(ACTIVE) == 1


def _rows(data):
    return {row["sessions"][0]: row for row in usage.collect(data.parent, org_id="default", data_dir=data)["rows"]}


def test_token_use_is_reported_for_the_session_and_its_agent(opencode, installed):
    def script(request):
        if "CHILD-TASK" in request.user:
            return steps(shell("child", "echo child"))(request)
        return steps(shell("first", "echo first"), call("task", "task", description="A part", prompt="CHILD-TASK", subagent_type="general"))(request)

    # Requests 3 and 4 are the agent's.
    counts = {number: {"prompt": 1_000 * number, "cached": 100 * number, "output": 10 * number, "reasoning": number} for number in range(1, 6)}
    run = opencode.run("Implement a file", script, used=counts.get, provider="xai")
    assert ["CHILD-TASK" in request.user for request in run.requests] == [False, False, True, True, False]
    rows = _rows(installed)
    main, child = rows.pop(run.session), rows.popitem()[1]
    assert rows == {} and (main["provider"], main["model"], main["calls"]) == ("xai", "scripted", 3)
    # 1 + 2 + 5 and 3 + 4.
    assert {name: main["usage"][name] for name in ("input", "cached", "uncached", "output", "reasoning", "total")} == {
        "input": 8_000, "cached": 800, "uncached": 7_200, "output": 80, "reasoning": 8, "total": 8_080}
    assert child["usage"]["input"] == 7_000 and child["usage"]["output"] == 70 and child["calls"] == 2


def test_a_fork_is_known_to_have_inherited_history(opencode, installed):
    first = opencode.run("Implement a file", steps())
    fork = opencode.run("Implement another file", steps(), "--fork", resume=first.session)
    saved = _sessions(installed)
    assert fork.session != first.session
    assert [saved[run.session]["claude_usage"].get("inherited") for run in (first, fork)] == [None, True]


def test_missing_token_counts_are_not_zero(opencode, installed):
    run = opencode.run("Implement the login form", steps(), used=lambda number: {})
    row = _rows(installed)[run.session]
    assert row["usage"] is None and row["status"] == "unavailable"


def test_a_large_session_warns_once(opencode, installed):
    sizes = [20_000, 105_000, 106_000, 107_000, 120_000, 121_000]
    reads = [call(f"step{number}", "read", filePath=str(opencode.project / "old.py")) for number in range(5)]
    run = opencode.run("Implement the login form", steps(*reads), used=lambda number: {"prompt": sizes[number - 1], "output": 7})
    results = [run.requests[-1].result(f"step{number}") for number in range(5)]
    # OpenCode counts a reply after its calls, so the warning comes with the next one.
    assert ["RealityRode watchdog" in result for result in results] == [False, False, True, False, False]
    assert "105,000 tokens" in results[2] and _problems(installed) == []


def test_the_warning_also_reaches_the_model_after_a_tool_from_another_server(opencode, installed):
    searches = [call(f"step{number}", "realityrode-knowledge_search", query="review") for number in range(2)]
    run = opencode.run("Implement the login form", steps(*searches), used=lambda number: {"prompt": 105_000, "output": 7})
    assert "105,000 tokens" in run.requests[-1].result("step1")


def test_a_task_that_ends_soon_is_recorded_with_its_token_use(opencode, installed):
    opencode.run("Implement the login form", lambda request: steps(
        shell("work", "echo x > new.py"), shell("complete", _command(request, "complete", passed="passed")))(request))
    [record] = _runs(installed)
    assert record["meter"]["source"] == "opencode"


def test_a_compaction_ends_the_warning(opencode, installed):
    sizes = {1: 120_000, 2: 195_000}
    run = opencode.run("Implement the login form", steps(*(shell(f"step{number}", f"echo {number}") for number in range(4))),
                       used=lambda number: {"prompt": sizes.get(number, 20_000), "output": 7})
    [state] = installed.glob(f"opencode-sessions/{run.session}/state.json")
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["compacted"] and saved["warned"] == "ok"
    assert _sessions(installed)[run.session]["watchdog"]["verdict"] == "ok"


def test_the_plugin_adds_its_commands_and_the_knowledge_server(opencode, installed):
    opencode.run("Implement the login form", steps())
    run = opencode.run("", lambda request: steps(shell("check", re.search(r"```\n(.+)\n```", request.user)[1]))(request),
                       "--command", "realityrode-check")
    assert "RealityRode is active" in run.requests[-1].result("check")
    names = [tool["function"]["name"] for tool in run.requests[0].body["tools"]]
    assert "realityrode-knowledge_search" in names, names


def test_a_command_does_not_choose_the_role(opencode, installed):
    session = opencode.run("", steps(), "--command", "realityrode-check").session
    assert _sessions(installed) == {}
    opencode.run("Implement the login form", steps(), resume=session)
    assert _sessions(installed)[session]["role_id"] == "role-implementer"


def test_the_reminder_about_a_new_task_ends_with_the_new_task(opencode, installed):
    session = opencode.run("Implement the login form", lambda request: steps(
        shell("complete", _command(request, "complete", passed="passed")))(request)).session
    run = opencode.run("Rename the total function", lambda request: steps(
        shell("look", "echo look"), shell("new", _command(request, "new-task", **{"short summary": "Rename the total function"})),
        shell("after", "echo after"))(request), resume=session)
    seen = ["already recorded the previous task" in request.system for request in run.requests]
    assert seen == [True, True, False, False], seen
    assert _sessions(installed)[f"{session}-task-2"]["role_id"] == "role-implementer"


def test_failed_admission_reaches_the_model(opencode, checkout, installed):
    shutil.rmtree(checkout / "knowledge" / "roles")
    run = opencode.run("Implement the login form", steps())
    assert "RealityRode is not active for this session" in run.requests[0].system


def test_a_missing_python_program_reaches_the_model(opencode, checkout, installed):
    plugin = checkout / "integrations" / "opencode" / "local.js"
    text = plugin.read_text(encoding="utf-8")
    plugin.write_text(text.replace(json.dumps(sys.executable), '"/missing/python"'), encoding="utf-8")
    assert plugin.read_text(encoding="utf-8") != text
    run = opencode.run("Implement the login form", steps(shell("shell", "echo x > new.py")))
    assert "RealityRode is not active" in run.requests[0].system
    assert "limits could not be checked" in run.requests[-1].result("shell") and not (opencode.project / "new.py").exists()


def test_remove(opencode, installed):
    opencode.run("Implement the login form", steps())
    opencode.plugins = []
    assert ACTIVE not in opencode.run("Review it", steps()).requests[0].system
    assert len(_sessions(installed)) == 1
