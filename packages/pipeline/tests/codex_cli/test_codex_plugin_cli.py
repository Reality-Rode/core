"""Install and use the generated plugin with the real CLI. See README.md for how to run these."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib

from codex_rig import Codex, VERSION, call, find_cli, patch, text
from pipeline import codex_plugin
import pytest

ROOT = Path(__file__).resolve().parents[4]
ACTIVE = "RealityRode is active. Session: "


@pytest.fixture
def codex(tmp_path):
    command, detail = find_cli()
    if command is None:
        if os.environ.get("RR_REQUIRE_CODEX_CLI") == "1":
            pytest.fail(detail)
        pytest.skip(detail)
    codex = Codex(command, tmp_path / "rig")
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid"]
    (codex.project / "old.py").write_text("x = 1\n", newline="\n")
    for arguments in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "first"]):
        subprocess.run([*git, *arguments], cwd=codex.project, check=True)
    return codex


@pytest.fixture
def checkout(tmp_path):
    """Copy what the plugin needs, so records stay out of the repository."""
    copy = tmp_path / "a checkout"
    for source in [*ROOT.glob("packages/*/src"), ROOT / "knowledge", ROOT / "shared", ROOT / "integrations" / "codex"]:
        shutil.copytree(source, copy / source.relative_to(ROOT), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", copy)
    return copy


def _realityrode(codex, checkout, *arguments):
    path = os.pathsep.join([str(Path(codex.command[0]).parent), codex.environment["PATH"]])
    return subprocess.run([sys.executable, "-I", "-B", str(checkout / "integrations" / "codex" / "realityrode.py"), *arguments],
                          cwd=codex.project, env={**codex.environment, "PATH": path}, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)


@pytest.fixture
def installed(codex, checkout):
    done = _realityrode(codex, checkout, "setup")
    assert done.returncode == 0, done.stderr
    codex.cli("plugin", "marketplace", "add", str(checkout / "data" / "codex-plugin"))
    codex.cli("plugin", "add", "realityrode@realityrode-local")
    return checkout / "data"


def _doctor(codex, checkout, *arguments):
    done = _realityrode(codex, checkout, "doctor", "--json", *arguments)
    assert done.stdout, done.stderr
    reply = json.loads(done.stdout)
    return reply["active"], {item["name"]: (item["result"], item["detail"]) for item in reply["checks"]}


def _sessions(data):
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (data / "role-sessions").glob("*.json")}


def _runs(data):
    path = data / "role-runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _problems(data):
    return [path.read_text(encoding="utf-8") for path in (data / "codex-sessions" / "last-hooks").glob("*.txt")]


def _has(request, pack):
    """The harness adds a section to the saved pack, so compare its lines."""
    return set(pack.splitlines()) <= set(request.sent.splitlines()) | {""}


def _done(request):
    return [text("done")]


def test_the_tested_version_is_the_pinned_one():
    assert codex_plugin.TESTED_VERSION == VERSION


def test_start_as_organizational_manager_without_a_team(codex, installed):
    def script(request):
        if request.result("edit"):
            return _done(request)
        return [patch("edit", "*** Add File: blocked.py", "+x")]

    turn = codex.run("Start as the Organizational Manager role", script)
    saved = _sessions(installed)[turn.session]
    assert saved["role_id"] == "role-organization-manager" and not saved.get("team_id")
    assert "in this chat" in turn.requests[0].sent and "org-edit stage" not in turn.requests[0].sent
    assert turn.requests[-1].result("edit") and not (codex.project / "blocked.py").exists()
    assert not _problems(installed)


def test_a_session_is_admitted_and_recorded_without_manual_commands(codex, checkout, installed):
    def script(request):
        if not request.result("edit"):
            return [patch("edit", "*** Add File: src/a.py", "+x", "*** Update File: old.py", "@@", "-x = 1", "+x = 2")]
        return _done(request) if request.result("inside") else [
            patch("inside", "*** Add File: b.py", "+x", workdir=str(codex.project / "src"))]

    active, checks = _doctor(codex, checkout)
    assert not active and "No hook has run" in checks["Last hook"][1] and "/hooks" in checks["Last hook"][1]
    first = codex.run("Implement the login form", script)
    assert (codex.project / "src" / "a.py").exists(), first.requests[-1].result("edit")
    [(session, saved)] = _sessions(installed).items()
    assert session == first.session and saved["role_id"] == "role-implementer" and _problems(installed) == []
    assert _has(first.requests[0], saved["pack_text"])
    assert first.requests[0].sent.count(ACTIVE) == 1
    saved_actions = (installed / "codex-sessions" / session / "actions").glob("*.json")
    paths = {json.loads(path.read_text(encoding="utf-8")).get("path") for path in saved_actions}
    assert paths - {None} == {"src/a.py", "src/b.py", "old.py"}
    active, checks = _doctor(codex, checkout, "--session", session)
    assert active, checks
    # Two more prompts, one of which reads like another role's work.
    for prompt in ("Review the diff", "Plan the next step"):
        assert _has(codex.run(prompt, _done, resume=session).requests[-1], saved["pack_text"])
    [again] = _sessions(installed).values()
    assert again["role_id"] == "role-implementer" and len(again["usage_turns"]) == 3
    assert _runs(installed) == []

    codex.run("Implement something else", _done)
    [record] = _runs(installed)
    assert record["id"] == f"run-{session}-1" and record["outcome"] == "unknown"
    assert record["git_check"]["changed"] == ["old.py", "src/a.py", "src/b.py"]


def test_agents_have_their_own_records(codex, checkout, installed):
    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            return [text("child done")] if request.result("child") else [patch("child", "*** Add File: child.txt", "+x")]
        if not request.result("start"):
            return [call("start", "spawn_agent", "multi_agent_v1", message="CHILD-TASK", agent_type="default")]
        if not request.result("wait"):
            agent = json.loads(json.loads(request.result("start")))["agent_id"]
            return [call("wait", "wait_agent", "multi_agent_v1", targets=[agent], timeout_ms=60_000)]
        return [text("done")]

    parent = codex.run("MAIN-TASK implement a file", script).session
    assert (codex.project / "child.txt").exists() and _problems(installed) == []
    sessions = _sessions(installed)
    [child] = set(sessions) - {parent}
    assert child.startswith(f"{parent}-")
    [record] = _runs(installed)
    assert record["id"] == f"run-{child}-1" and record["workflow_run_id"] == parent
    assert record["meter"]["source"] == "codex" and "child.txt" in json.dumps(record)
    active, checks = _doctor(codex, checkout, "--session", child.removeprefix(f"{parent}-"))  # As an agent runs it.
    assert active, checks
    # Each session is linked to its own turn.
    assert not set(sessions[child]["usage_turns"]) & set(sessions[parent]["usage_turns"])


def test_a_role_agent_has_its_model_and_cannot_edit(codex, checkout, installed):
    done = _realityrode(codex, checkout, "agents", "--project", str(codex.project), "--write")
    assert done.returncode == 0, done.stderr

    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            return _calls(patch("patch", "*** Add File: patch.txt", "+x"), _write("shell", "shell.txt"))(request)
        if not request.result("start"):
            return [call("start", "spawn_agent", "multi_agent_v1", message="CHILD-TASK implement it", agent_type="rr-reviewer")]
        agent = json.loads(json.loads(request.result("start")))["agent_id"]
        return _calls(call("wait", "wait_agent", "multi_agent_v1", targets=[agent], timeout_ms=60_000))(request)

    # Codex reads a project's agents only after the user trusts the project.
    with (codex.home / ".codex" / "config.toml").open("a", encoding="utf-8") as stream:
        stream.write(f"\n[projects.{json.dumps(str(codex.project))}]\ntrust_level = \"trusted\"\n")
    run = codex.run("MAIN-TASK implement a file", script)
    child = [request for request in run.requests if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent]
    agent = tomllib.loads((codex.project / ".codex" / "agents" / "rr-reviewer.toml").read_text(encoding="utf-8"))
    assert child[-1].body["model"] == agent["model"] and agent["developer_instructions"] in child[-1].sent
    [saved] = [saved for key, saved in _sessions(installed).items() if key != run.session]
    assert saved["role_id"] == "role-reviewer" and _has(child[-1], saved["pack_text"])
    assert "may not edit files" in child[-1].result("patch") and [*codex.project.glob("*.txt")] == []


def test_the_role_is_still_in_context_after_compaction(codex, installed):
    def script(request):
        return _done(request) if request.result("one") else [call("one", "exec_command", cmd="git status")]

    run = codex.run("Implement the login form", script, "-c", "model_auto_compact_token_limit=20000",
                    used=lambda number: 50_000 if number == 1 else 100)
    pack = _sessions(installed)[run.session]["pack_text"]
    assert run.requests[-1].sent.count(ACTIVE) == 1 and _has(run.requests[-1], pack)
    # The conversation really was replaced: the first call's result was gone from a later request.
    assert any(request.result("one") is None for request in run.requests[2:])


def test_a_large_conversation_warns_once_for_each_limit(codex, installed):
    sizes = [50_000, 105_000, 118_000, 165_000, 178_000, 180_000]
    steps = [call(f"step{number}", "exec_command", cmd=f"echo {number}") for number in range(5)]
    run = codex.run("Implement the login form", _calls(*steps), used=lambda number: sizes[number - 1])
    seen = [request.sent.count("RealityRode watchdog") for request in run.requests]
    # Codex can start a call before it saves the size of the request that asked for it, so a warning can be one call late.
    assert seen in ([0, 0, 1, 1, 2, 2], [0, 0, 0, 1, 1, 2]), seen
    assert "105,000 tokens" in run.requests[-1].sent and "/compact" in run.requests[-1].sent
    assert _problems(installed) == []


def test_a_compaction_ends_the_warning(codex, installed):
    sizes = {1: 105_000, 2: 165_000}
    steps = [call(f"step{number}", "exec_command", cmd=f"echo {number}") for number in range(4)]
    run = codex.run("Implement the login form", _calls(*steps), "-c", "model_auto_compact_token_limit=160000",
                    used=lambda number: sizes.get(number, 20_000))
    [state] = installed.glob(f"codex-sessions/{run.session}/state.json")
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["compacted"] and saved["warned"] == "ok"
    assert _sessions(installed)[run.session]["watchdog"]["verdict"] == "ok"


def test_an_agents_compaction_ends_its_own_warning(codex, installed):
    sizes = {}  # Of the agent's requests.

    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            sizes[len(sizes)] = (155_000, 156_000, 157_000, 185_000)[len(sizes)] if len(sizes) < 4 else 20_000
            return _calls(*(call(f"step{number}", "exec_command", cmd=f"echo {number}") for number in range(6)))(request)
        if not request.result("start"):
            return [call("start", "spawn_agent", "multi_agent_v1", message="CHILD-TASK", agent_type="default")]
        if not request.result("wait"):
            agent = json.loads(json.loads(request.result("start")))["agent_id"]
            return [call("wait", "wait_agent", "multi_agent_v1", targets=[agent], timeout_ms=60_000)]
        return [text("done")]

    # One agent's request is answered at a time, and its size was set just before.
    run = codex.run("MAIN-TASK implement a file", script, "-c", "model_auto_compact_token_limit=180000",
                    used=lambda number: sizes[max(sizes)] if sizes else 100)
    sessions = _sessions(installed)
    [child] = set(sessions) - {run.session}
    warned = [request.sent.count("RealityRode watchdog") for request in run.requests if "CHILD-TASK" in request.sent]
    assert max(warned) == 1 and "Finish now" in "".join(request.sent for request in run.requests)
    assert sessions[child]["watchdog"]["verdict"] == "ok" and _problems(installed) == []


def test_long_required_policies_reach_the_model_on_the_first_message_and_role_change(codex, checkout, installed):
    policy = checkout / "knowledge" / "policy-test-integrity.md"  # Required by both roles.
    rules = "First rule " + "rule " * 5_200 + "last rule"
    with policy.open("a", encoding="utf-8") as stream:
        stream.write(f"\n{rules}\n")

    def script(request):
        if request.result("role"):
            return [text("done")]
        line = [line for line in request.sent.splitlines() if line.startswith("- To change role")][-1]
        command = line.split("`")[1].replace("<role-id>", "role-reviewer")
        return [call("role", "exec_command", cmd=command)]

    # OpenAI's models allow this much command output. Codex gives the stand-in, which it doesn't know, far less.
    run = codex.run("Implement the login form", script, "-c", "tool_output_token_limit=10000")
    assert rules in run.requests[0].sent.rpartition(ACTIVE)[2]
    assert _sessions(installed)[run.session]["role_id"] == "role-reviewer"
    assert rules in run.requests[-1].result("role")


def test_a_long_handoff_reaches_the_model_uncut(codex, installed):
    session = codex.run("Implement the login form", _done).session
    note = "first line " + "word " * 2_000 + "last line"

    def script(request):
        if request.result("handoff"):
            return [text("done")]
        line = [line for line in request.sent.splitlines() if line.startswith("- To hand off")][-1]
        command = line.split("`")[1].split(" --outcome")[0]
        return [call("handoff", "exec_command", cmd=f"{command} --outcome unknown --text '{note}'")]

    codex.run("Hand it off", script, resume=session)
    saved = _sessions(installed)[session]
    assert saved["role_id"] != "role-implementer" and note in saved["pack_text"]
    # Resuming sends the pack through a hook again.
    run = codex.run("Continue", _done, resume=session)
    assert note in run.requests[0].sent.rpartition(ACTIVE)[2]


def test_untrusted_hooks_do_not_run_and_the_check_says_so(codex, checkout, installed):
    run = codex.run("Implement the login form", _done, trust_hooks=False)
    assert not run.reached_model(ACTIVE) and _sessions(installed) == {}
    active, checks = _doctor(codex, checkout)
    assert not active and "trust" in checks["Last hook"][1]


def test_failed_admission_reaches_the_model(codex, checkout, installed):
    shutil.rmtree(checkout / "knowledge" / "roles")
    run = codex.run("Implement the login form", _done)
    assert run.reached_model("RealityRode is not active for this session")


def test_the_agent_can_complete_its_task(codex, installed):
    def script(request):
        if request.result("complete"):
            return [text("done")]
        [line] = [line for line in request.sent.splitlines() if "--outcome <passed|failed|unknown>" in line]
        command = line.split("`")[1].replace("<passed|failed|unknown>", "passed").replace("<short-name-with-dashes>", "login-form")
        return [call("complete", "exec_command", cmd=command)]

    run = codex.run("Implement the login form", script)
    assert "Recorded with outcome passed" in run.requests[-1].result("complete")
    [record] = _runs(installed)
    assert record["outcome"] == "passed" and len(_sessions(installed)[run.session]["usage_turns"]) == 1


def _calls(*calls):
    """Make these calls one after another, then finish."""
    return lambda request: next(([item] for item in calls if not request.result(item["call_id"])), [text("done")])


def _write(call_id, path):
    return call(call_id, "exec_command", cmd=f"echo x > {path}")


def test_a_reviewers_edits_are_stopped_until_the_user_allows_one(codex, checkout, installed):
    doctor = re.search(r"```\n(.+)\n```", next(codex.home.rglob("skills/check/SKILL.md")).read_text(encoding="utf-8"))[1]
    run = codex.run("Review the login form", _calls(
        patch("patch", "*** Add File: patch.txt", "+x"), _write("first", "shell.txt"), _write("shell", "shell.txt"),
        call("read", "exec_command", cmd="git log --oneline"),
        call("check", "exec_command", cmd=doctor)))
    last = run.requests[-1]
    assert "may not edit files" in last.result("patch") and "first" in last.result("read")
    assert "RealityRode is active" in last.result("check")
    assert "these need no approval" in last.result("first").lower() and "Approve " not in last.result("first")
    assert [path.name for path in codex.project.glob("*.txt")] == []
    codex.run(re.search(r"`(Approve [^\x60]+ request [0-9]+)`", last.result("shell"))[1],
              _calls(_write("again", "shell.txt"), _write("other", "other.txt")),
              resume=run.session)
    assert [path.name for path in codex.project.glob("*.txt")] == ["shell.txt"]


def test_short_decision_after_showing_one_action(codex, installed):
    def show_request(request):
        for name in ("first", "second"):
            if not request.result(name):
                return [_write(name, "allowed.txt")]
        refusal = json.loads(request.result("second"))
        question = refusal.split("RealityRode: ", 1)[1].split("\nReply in this chat", 1)[0]
        assert "Approve or Decline" in question
        return [text(question)]

    first = codex.run("Review the login form", show_request)
    assert not (codex.project / "allowed.txt").exists()
    second = codex.run("Approve", _calls(_write("retry", "allowed.txt"), _write("changed", "other.txt")),
                       resume=first.session)
    assert second.reached_model("gave that permission")
    assert (codex.project / "allowed.txt").is_file()
    assert not (codex.project / "other.txt").exists()


def test_standalone_approval_with_desktop_line_ending(codex, installed):
    # Only the executable is a stand-in. Codex and the installed hooks decide which calls reach it.
    gh = codex.home / ("gh.cmd" if os.name == "nt" else "gh")
    gh.write_text("@echo offline-query %*\n" if os.name == "nt" else '#!/bin/sh\necho offline-query "$@"\n')
    gh.chmod(0o755)
    codex.environment["PATH"] = str(codex.home) + os.pathsep + codex.environment["PATH"]
    first = codex.run("Review the login form", _calls(
        _write("first", "approved.txt"), _write("again", "approved.txt"),
        call("issues", "exec_command", cmd="gh issue list --repo team/project --json number,title"),
        call("close", "exec_command", cmd="gh issue close 97"),
        call("listing", "exec_command", cmd="git worktree list --porcelain")))
    last = first.requests[-1]
    phrase = re.search(r"\x60(Approve [^\x60]+ request [0-9]+)\x60", last.result("again"))[1]
    assert not (codex.project / "approved.txt").exists()
    reply = codex.run(phrase + "\n", _done, resume=first.session)
    state = installed / "codex-sessions" / first.session / "state.json"
    request = json.loads(state.read_text(encoding="utf-8"))["approvals"][phrase.split()[-1]]
    assert request.get("decision") == "approve"
    assert "worktree " in last.result("listing")
    assert "offline-query issue list" in last.result("issues")
    assert "only reads" in last.result("close") and "offline-query" not in last.result("close")
    assert reply.reached_model("gave that permission")
    codex.run("Continue", _calls(_write("retry", "approved.txt"), _write("different", "other.txt")), resume=first.session)
    assert [path.name for path in codex.project.glob("*.txt")] == ["approved.txt"]


def test_the_check_notices_a_plugin_without_the_edit_check(codex, checkout, installed):
    session = codex.run("Review the login form", _calls(call("read", "exec_command", cmd="git diff"))).session
    assert _doctor(codex, checkout, "--session", session)[1]["Edit check"][0] == "OK"
    [hooks] = codex.home.rglob("hooks/hooks.json")  # Codex's own copy, as an update of RealityRode leaves it.
    old = json.loads(hooks.read_text(encoding="utf-8"))
    del old["hooks"]["PreToolUse"]
    hooks.write_text(json.dumps(old), encoding="utf-8")
    codex.run("Go on", _calls(patch("patch", "*** Add File: patch.txt", "+x")), resume=session)
    active, checks = _doctor(codex, checkout, "--session", session)
    assert (codex.project / "patch.txt").exists() and not active and checks["Edit check"][0] == "FAIL"


def test_an_agent_cannot_edit_for_a_session_with_limits(codex, installed):
    first = codex.run("Implement the login form", _done)
    path = installed / "role-sessions" / f"{first.session}.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "assigned_paths": ["src/"]}), encoding="utf-8")

    def script(request):
        if "CHILD-TASK" in request.sent and "MAIN-TASK" not in request.sent:
            return _calls(patch("in", "*** Add File: src/child.txt", "+x"), patch("out", "*** Add File: child.txt", "+x"))(request)
        if not request.result("start"):
            return [call("start", "spawn_agent", "multi_agent_v1", message="CHILD-TASK implement it", agent_type="default")]
        agent = json.loads(json.loads(request.result("start")))["agent_id"]
        return _calls(call("wait", "wait_agent", "multi_agent_v1", targets=[agent], timeout_ms=60_000),
                      patch("both", "*** Add File: src/main.txt", "+x", "*** Add File: main.txt", "+x"))(request)

    run = codex.run("MAIN-TASK go on", script, resume=first.session)
    made = sorted(path.relative_to(codex.project).as_posix() for path in codex.project.rglob("*.txt"))
    assert made == ["src/child.txt"], run.requests[-1].sent[-2000:]


@pytest.mark.parametrize("damage", [
    lambda packages: (packages / "pipeline" / "src" / "pipeline" / "codex_hook.py").write_text("raise ValueError", encoding="utf-8"),
    shutil.rmtree,
], ids=["error", "missing"])
def test_a_broken_checkout_stops_edits(codex, checkout, installed, damage):
    damage(checkout / "packages")
    run = codex.run("Implement the login form", _calls(patch("patch", "*** Add File: patch.txt", "+x")))
    assert "could not be checked" in run.requests[-1].result("patch") and not (codex.project / "patch.txt").exists()


def test_remove(codex, installed):
    codex.run("Implement the login form", _done)
    codex.cli("plugin", "remove", "realityrode@realityrode-local")
    codex.cli("plugin", "marketplace", "remove", "realityrode-local")
    assert not codex.run("Review it", _done).reached_model(ACTIVE)
    assert len(_sessions(installed)) == 1
