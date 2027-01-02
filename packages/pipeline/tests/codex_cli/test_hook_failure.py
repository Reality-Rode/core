"""Measure what reaches disk and what codex exec reports when PreToolUse fails."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from codex_rig import Codex, call, patch, text
from pipeline import codex_hook
import pytest


CASES = {
    "crash": "raise RuntimeError('hook crashed')",
    "exit2": "print('stop here', file=sys.stderr); sys.exit(2)",
    "timeout": "time.sleep(30)",
    "text": "print('bad reply')",
    "shape": "print('{\"unknown\": true}')",
    "python": "",
    "script": "",
    "empty": "",
}


@pytest.fixture
def rig(tmp_path):
    binary = os.environ.get("RR_CODEX_CLI") or shutil.which("codex")
    if not binary:
        if os.environ.get("RR_REQUIRE_CODEX_CLI") == "1":
            pytest.fail("Set RR_CODEX_CLI")
        pytest.skip("Set RR_CODEX_CLI")
    return Codex([binary], tmp_path)


def _hook(command, timeout=10):
    return {"hooks": [{"type": "command", "command": shlex.join(command),
                       "commandWindows": subprocess.list2cmdline(command), "timeout": timeout}]}


@pytest.mark.parametrize("case", CASES)
def test_failure(rig, case):
    version = rig.cli("--version").strip()
    script = rig.home / "probe.py"
    if case != "script":
        script.write_text("import sys, time\nprint(sys.stdin.read(), file=open('called', 'a'))\n" + CASES[case])
    command = [str(rig.home / "absent.exe") if case == "python" else sys.executable, "-I", str(script)]
    hook = _hook(command, 5 if case == "timeout" else 10)
    (rig.home / ".codex/hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [hook]}}))

    def model(request):
        if request.result("patch") is None:
            return [patch("patch", "*** Add File: patched", "+yes")]
        if request.result("shell") is None:
            return [call("shell", "exec_command", cmd="echo yes > shelled")]
        return [text("done")]

    run = rig.run("Edit both files", model)
    edits = [(rig.project / file).exists() for file in ("patched", "shelled")]
    # Both 0.179.0 and 0.180.0-alpha.5.1. Run even on unpinned versions.
    reason = {"exit2": "stop here", "script": "can't open file"}.get(case)
    print(version, case, edits, run.stderr)
    assert edits == [reason is None] * 2, version
    if case not in ("python", "script"):
        calls = [json.loads(line) for line in (rig.project / "called").read_text().splitlines()]
        assert {"patch", "shell"} <= {event["tool_use_id"] for event in calls}
    items = [event["item"] for event in run.events if event["type"] == "item.completed"]
    assert not [item for item in items if item["type"] == "error"
                and "bypass-hook-trust" not in item["message"] and "Model metadata" not in item["message"]]
    if reason:
        assert run.stderr.count(reason) == 2
        assert all(reason in run.requests[-1].result(key) for key in ("patch", "shell"))
        assert [item["type"] for item in items].count("tool_call") == 2
    else:
        assert not run.stderr.strip()
        assert {"file_change", "command_execution"} <= {item["type"] for item in items}
        assert "hook crashed" not in run.requests[-1].sent and "bad reply" not in run.requests[-1].sent
    if case == "python":
        [log] = (rig.home / ".codex/sessions").rglob(f"*{run.session}.jsonl")
        assert codex_hook._finished_calls(log) == {"patch", "shell"}


def test_working_post_hook_tells_the_model_about_a_missed_check(rig):
    script = Path(__file__).resolve().parents[4] / "integrations/codex/realityrode.py"
    command = [sys.executable, "-I", "-B", str(script), "hook", f"--data-dir={rig.home / 'data'}"]
    hooks = {"PreToolUse": [_hook([str(rig.home / "absent.exe")])],
             "PostToolUse": [_hook([*command, "PostToolUse"], 60)]}
    (rig.home / ".codex/hooks.json").write_text(json.dumps({"hooks": hooks}))

    def model(request):
        if request.result("edit") is None:
            return [call("edit", "exec_command", cmd="echo yes > shelled")]
        return [text("done")]

    run = rig.run("Edit a file", model)
    assert (rig.project / "shelled").exists()
    assert run.reached_model("were not checked") and run.reached_model("setup"), run.stderr
