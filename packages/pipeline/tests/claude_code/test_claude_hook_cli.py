"""Run the hook adapter inside the real CLI. See README.md for how to run these."""
import json
import os
from pathlib import Path
import subprocess
import threading

from claude_rig import run_claude, text, tool
from pipeline import claude_hook, session_hook
import pytest

ROOT = Path(__file__).resolve().parents[4]
EVENTS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure",
          "SubagentStart", "SubagentStop", "Stop", "SessionEnd")
ENV = {"PYTHONPATH": os.pathsep.join(str(path) for path in sorted((ROOT / "packages").glob("*/src")))}
ACCEPT_EDITS = ("--permission-mode", "acceptEdits")


def _install(space, tmp_path, knowledge=ROOT / "knowledge"):
    data = tmp_path / "data"
    for event in EVENTS:
        space.add_hook(event, ["-B", "-m", "pipeline.claude_hook", "--data-dir", str(data),
                               "--knowledge-dir", str(knowledge), event])
    space.add_hook("PreToolUse", ["-B", "-m", "pipeline.claude_hook", "--data-dir", str(data), "--knowledge-dir",
                                  str(knowledge), "PreToolUse"],
                   claude_hook.POLICY_MATCHER, onFailure=claude_hook.POLICY_ON_FAILURE)
    subprocess.run(["git", "init", "-q", str(space.project)], check=True)
    return data


def _sessions(data):
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (data / "role-sessions").glob("*.json")}


def _runs(data):
    path = data / "role-runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _ok(run):
    assert run.returncode == 0, run.stderr
    assert run.api.outside == []


def test_a_session_is_admitted_and_recorded_without_manual_commands(cli, space, tmp_path):
    data = _install(space, tmp_path)

    def script(request):
        if request.has_result("write"):
            return [text("done")]
        return [tool("Write", "write", file_path=str(space.project / "a.py"), content="x")]

    first = run_claude(cli, space, "Implement the login form", script, args=ACCEPT_EDITS, env=ENV)
    _ok(first)
    [(session, saved)] = _sessions(data).items()
    assert session == first.result["session_id"]
    assert first.reached_model(saved["pack_text"])
    # Two more prompts, one of which reads like another role's work.
    for prompt in ("Review the diff", "Plan the next step"):
        run = run_claude(cli, space, prompt, lambda request: [text("done")], args=("--resume", session), env=ENV)
        _ok(run)
        assert run.reached_model(prompt) and run.reached_model(saved["pack_text"])
    assert {name: item["role_id"] for name, item in _sessions(data).items()} == {session: "role-implementer"}
    assert _runs(data) == []
    _ok(run_claude(cli, space, "Implement something else", lambda request: [text("done")], env=ENV))
    [record] = _runs(data)
    assert record["id"] == f"run-{session}-1" and record["outcome"] == "unknown"


def test_parallel_subagents_have_separate_records_under_one_parent(cli, space, tmp_path):
    data = _install(space, tmp_path)
    together = threading.Barrier(2, timeout=60)

    def script(request):
        first = json.dumps(request.body["messages"][0])
        for name in ("ONE", "TWO"):
            if f"CHILD-{name}" in first and "MAIN-TASK" not in first:
                if request.has_result(f"write-{name}"):
                    return [text("child done")]
                together.wait()
                return [tool("Write", f"write-{name}", file_path=str(space.project / f"{name}.txt"), content="x")]
        if request.has_result("two"):
            return [text("done")]
        return [tool("Agent", call, description=call, prompt=f"CHILD-{call.upper()}", subagent_type="general-purpose")
                for call in ("one", "two")]

    run = run_claude(cli, space, "MAIN-TASK implement two files", script, args=ACCEPT_EDITS, env=ENV)
    _ok(run)
    parent = run.result["session_id"]
    children = {name: item for name, item in _sessions(data).items() if name != parent}
    assert len(children) == 2 and all(name.startswith(parent) for name in children)
    records = _runs(data)
    problems = [path.read_text(encoding="utf-8") for path in (data / "claude-sessions" / "last-hooks").glob("*.txt")]
    assert problems == []
    assert {record["id"] for record in records} == {f"run-{name}-1" for name in children}
    assert {record["workflow_run_id"] for record in records} == {parent}
    for name in children:
        seen = [json.dumps(request.body["messages"][0]) for request in run.api.requests if f"Session: {name}\n" in request.sent]
        assert seen and all("MAIN-TASK" not in first for first in seen)


def test_forks_are_known_to_have_inherited_history(cli, space, tmp_path):
    data = _install(space, tmp_path)

    def script(request):
        if request.has_result("fork") or request.has_result("fresh"):
            return [text("done")]
        return [tool("Agent", "fork", description="fork", prompt="CHILD-TASK", subagent_type="fork"),
                tool("Agent", "fresh", description="fresh", prompt="CHILD-TASK", subagent_type="general-purpose")
                ] if "MAIN-TASK" in request.sent else [text("done")]

    first = run_claude(cli, space, "MAIN-TASK implement a file", script, env={**ENV, "CLAUDE_CODE_FORK_SUBAGENT": "1"})
    _ok(first)
    session = first.result["session_id"]
    fork = run_claude(cli, space, "Implement another file", lambda request: [text("done")],
                      args=("--resume", session, "--fork-session"), env=ENV)
    _ok(fork)
    saved = _sessions(data)
    inherited = {name: bool(item["claude_usage"].get("inherited")) for name, item in saved.items()}
    agents = [name for name in saved if name.startswith(f"{session}-")]
    assert not inherited[session] and inherited[fork.result["session_id"]]
    assert sorted(inherited[name] for name in agents) == [False, True]


def test_the_role_is_still_in_context_after_compaction(cli, space, tmp_path):
    data = _install(space, tmp_path)
    first = run_claude(cli, space, "Implement the login form", lambda request: [text("done")], env=ENV)
    _ok(first)
    session = first.result["session_id"]
    pack = _sessions(data)[session]["pack_text"]
    _ok(run_claude(cli, space, "/compact", lambda request: [text("SUMMARY-ONLY")], args=("--resume", session), env=ENV))
    run = run_claude(cli, space, "Continue", lambda request: [text("done")], args=("--resume", session), env=ENV)
    _ok(run)
    [request] = [item for item in run.api.requests if "Continue" in item.sent]
    assert "SUMMARY-ONLY" in request.sent and pack in request.sent
    assert _sessions(data)[session]["role_id"] == "role-implementer"


def test_failed_admission_reaches_the_user_and_the_model(cli, space, tmp_path):
    data = _install(space, tmp_path, knowledge=tmp_path / "missing")
    run = run_claude(cli, space, "Implement the login form", lambda request: [text("done")], env=ENV,
                     args=("--include-hook-events",))
    _ok(run)
    assert run.reached_model("RealityRode is not active for this session")
    assert "RealityRode is not active for this session" in json.dumps(run.events)
    assert not (data / "role-sessions").exists()


def _one_by_one(*calls):
    """Make each call in turn, then finish."""
    def script(request):
        return next(([call] for call in calls if not request.has_result(call["id"])), [text("done")])
    return script


def test_a_reviewers_edits_are_blocked(cli, space, tmp_path):
    data = _install(space, tmp_path)
    source, notebook = space.project / "a.py", space.project / "n.ipynb"
    cell = {"cell_type": "code", "id": "c1", "metadata": {}, "outputs": [], "execution_count": None, "source": "1"}
    notebook.write_text(json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}), encoding="utf-8")
    source.write_text("original", encoding="utf-8")
    before = source.read_bytes(), notebook.read_bytes()
    edits = {
        "edit": tool("Edit", "edit", file_path=str(source), old_string="original", new_string="changed"),
        "write": tool("Write", "write", file_path=str(source), content="changed"),
        "new": tool("Write", "new", file_path=str(space.project / "new.py"), content="x"),
        "cell": tool("NotebookEdit", "cell", notebook_path=str(notebook), cell_id="c1", new_source="2"),
        "shell": tool("Bash", "shell", command="echo changed > a.py"),
    }
    reads = [tool("Read", "r1", file_path=str(source)), tool("Read", "r2", file_path=str(notebook)),
             tool("Bash", "r3", command="cat a.py")]
    # Even a mode that skips every permission prompt must not lift a role's limits.
    run = run_claude(cli, space, "Review the login diff", _one_by_one(*reads, *edits.values()),
                     args=("--permission-mode", "bypassPermissions"), env=ENV)
    _ok(run)
    last = run.api.requests[-1]
    assert "original" in last.result("r1") and "original" in last.result("r3")
    assert all("role-reviewer" in last.result(call) for call in edits)
    assert (source.read_bytes(), notebook.read_bytes()) == before and not (space.project / "new.py").exists()
    [saved] = _sessions(data).values()
    assert saved["role_id"] == "role-reviewer"


def test_an_implementer_edits_only_assigned_paths(cli, space, tmp_path):
    data = _install(space, tmp_path)
    first = run_claude(cli, space, "Coordinate the login work", lambda request: [text("done")], env=ENV)
    _ok(first)
    session = first.result["session_id"]
    options = ["--data-dir", str(data), "--knowledge-dir", str(ROOT / "knowledge")]
    if _sessions(data)[session]["role_id"] != "role-coordinator":
        assert session_hook.main([*options, "switch", "--session", session, "--role", "role-coordinator",
                                  "--repo", str(space.project)]) == 0
    assert session_hook.main([*options, "handoff", "--session", session, "--text", "Build it", "--assigned-paths", "src/",
                              "--repo", str(space.project)]) == 0
    calls = [tool("Write", name, file_path=str(space.project / name / "a.py"), content="x") for name in ("src", "other")]
    run = run_claude(cli, space, "Continue", _one_by_one(*calls), args=("--resume", session, *ACCEPT_EDITS), env=ENV)
    _ok(run)
    assert (space.project / "src" / "a.py").exists() and not (space.project / "other").exists()
    assert "may edit only" in run.api.requests[-1].result("other")


@pytest.mark.parametrize("problem", ["raise SystemExit(1)", "print('{\"hookSpecificOutput\": 1}')", "import time; time.sleep(30)"])
def test_a_broken_policy_hook_blocks_the_edit(cli, space, problem):
    space.add_hook("PreToolUse", ["-c", problem], claude_hook.POLICY_MATCHER, timeout=3,
                   onFailure=claude_hook.POLICY_ON_FAILURE)
    target = space.project / "a.py"
    run = run_claude(cli, space, "go", _one_by_one(tool("Write", "write", file_path=str(target), content="x")),
                     args=ACCEPT_EDITS)
    _ok(run)
    assert not target.exists()
