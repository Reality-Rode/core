"""Run the hook adapter inside the real CLI. See README.md for how to run these."""
import json
import os
from pathlib import Path
import subprocess
import threading

from claude_rig import run_claude, text, tool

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
    problem = data / "claude-sessions" / "last-problem.txt"
    assert not problem.exists(), problem.read_text(encoding="utf-8")
    assert {record["id"] for record in records} == {f"run-{name}-1" for name in children}
    assert {record["workflow_run_id"] for record in records} == {parent}
    for name in children:
        seen = [json.dumps(request.body["messages"][0]) for request in run.api.requests if f"Session: {name}\n" in request.sent]
        assert seen and all("MAIN-TASK" not in first for first in seen)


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
