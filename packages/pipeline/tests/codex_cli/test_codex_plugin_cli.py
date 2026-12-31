"""Install and use the generated plugin with the real CLI. See README.md for how to run these."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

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


def test_the_role_is_still_in_context_after_compaction(codex, installed):
    def script(request):
        return _done(request) if request.result("one") else [call("one", "exec_command", cmd="git status")]

    run = codex.run("Implement the login form", script, "-c", "model_auto_compact_token_limit=20000",
                    used=lambda number: 50_000 if number == 1 else 100)
    pack = _sessions(installed)[run.session]["pack_text"]
    assert run.requests[-1].sent.count(ACTIVE) == 1 and _has(run.requests[-1], pack)
    # The conversation really was replaced: the first call's result was gone from a later request.
    assert any(request.result("one") is None for request in run.requests[2:])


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
        return [call("complete", "exec_command", cmd=line.split("`")[1].replace("<passed|failed|unknown>", "passed"))]

    run = codex.run("Implement the login form", script)
    assert "Recorded with outcome passed" in run.requests[-1].result("complete")
    [record] = _runs(installed)
    assert record["outcome"] == "passed" and len(_sessions(installed)[run.session]["usage_turns"]) == 1


def test_remove(codex, installed):
    codex.run("Implement the login form", _done)
    codex.cli("plugin", "remove", "realityrode@realityrode-local")
    codex.cli("plugin", "marketplace", "remove", "realityrode-local")
    assert not codex.run("Review it", _done).reached_model(ACTIVE)
    assert len(_sessions(installed)) == 1
