"""Drive the real CLI with scripted replies. See README.md for how to run these."""
import json
import os
from pathlib import Path
import re
import threading
import time

import pytest

from claude_rig import run_claude, text, tool
from pipeline.session_hook import admit_session

ROOT = Path(__file__).resolve().parents[4]
SAMPLES = Path(__file__).with_name("hook_inputs")
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
          "SubagentStart", "SubagentStop", "Stop", "SessionEnd")
ACCEPT_EDITS = ("--permission-mode", "acceptEdits")


def _is_child(request):
    first = json.dumps(request.body["messages"][0])
    return "CHILD-TASK" in first and "MAIN-TASK" not in first


def _delegate(space, then=()):
    """Script a main agent that writes a file and starts a child that writes another.

    The child finishes last, so its result always arrives after the main agent's turn.
    """
    main_done = threading.Event()

    def script(request):
        if _is_child(request):
            if request.has_result("child-write"):
                assert main_done.wait(30)
                time.sleep(1)
                return [text("child finished")]
            return [tool("Write", "child-write", file_path=str(space.project / "child.txt"), content="x")]
        calls = [
            tool("Write", "main-write", file_path=str(space.project / "main.txt"), content="x"),
            tool("Agent", "delegate", description="child", prompt="CHILD-TASK", subagent_type="general-purpose"),
            *then,
        ]
        for call in calls:
            if not request.has_result(call["id"]):
                return [call]
        main_done.set()
        return [text("main finished")]
    return script


def _assert_offline(run):
    assert run.returncode == 0, run.stderr
    assert run.result["subtype"] == "success"
    assert run.api.outside == []


def _pack(tmp_path):
    result = admit_session("rig", "Plan a synthetic feature", knowledge_dir=ROOT / "knowledge", data_dir=tmp_path / "data")
    assert result["ok"]
    return result["pack_text"]


def test_raw_admit_saves_a_session_but_the_pack_never_reaches_claude(cli, space, tmp_path):
    """F2. This documents the raw command. The hook adapter in CC-04 is what makes it work."""
    data = tmp_path / "data"
    space.add_hook("UserPromptSubmit", [
        "-B", "-m", "pipeline.session_hook", "--knowledge-dir", str(ROOT / "knowledge"), "--data-dir", str(data),
        "admit", "--session", "raw", "--task", "Plan a synthetic feature"])
    sources = os.pathsep.join(str(path) for path in sorted((ROOT / "packages").glob("*/src")))
    run = run_claude(cli, space, "MAIN-TASK", lambda request: [text("done")], env={"PYTHONPATH": sources})
    _assert_offline(run)
    saved = json.loads((data / "role-sessions" / "raw.json").read_text(encoding="utf-8"))
    assert saved["role_id"] == "role-planner"
    assert run.reached_model("MAIN-TASK")
    assert not run.reached_model(saved["pack_text"].splitlines()[0])
    assert not run.reached_model("role-planner")


@pytest.mark.parametrize("wrapped", [True, False])
def test_pack_reaches_claude_only_inside_the_hook_wrapper(cli, space, tmp_path, wrapped):
    """F3. Without `hookSpecificOutput` the same text is dropped without an error."""
    pack = _pack(tmp_path)
    output = {"hookEventName": "UserPromptSubmit", "additionalContext": pack}
    space.add_probe("UserPromptSubmit", {"hookSpecificOutput": output} if wrapped else output)
    run = run_claude(cli, space, "MAIN-TASK", lambda request: [text("done")])
    _assert_offline(run)
    assert len(space.fired("UserPromptSubmit")) == 1
    assert run.reached_model(pack) is wrapped


def test_subagent_context_reaches_that_subagent_only(cli, space):
    """F3."""
    space.add_probe("SubagentStart", {"hookSpecificOutput": {
        "hookEventName": "SubagentStart", "additionalContext": "CHILD-ONLY-CONTEXT"}})
    run = run_claude(cli, space, "MAIN-TASK", _delegate(space), args=ACCEPT_EDITS)
    _assert_offline(run)
    seen = {_is_child(request) for request in run.api.requests if "CHILD-ONLY-CONTEXT" in request.sent}
    assert seen == {True}


def test_hook_blocks_a_subagent_write_and_allows_the_main_agent(cli, space):
    """F4."""
    space.add_probe("PreToolUse", {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": "This role cannot edit files."}}, matcher="Write", only_agent="general-purpose")
    run = run_claude(cli, space, "MAIN-TASK", _delegate(space), args=ACCEPT_EDITS)
    _assert_offline(run)
    assert (space.project / "main.txt").exists()
    assert not (space.project / "child.txt").exists()
    denied = [request.result("child-write") for request in run.api.requests if request.has_result("child-write")]
    assert denied and all("This role cannot edit files." in reply for reply in denied)


def _sanitize(event, space):
    """Replace machine paths and generated values, keeping the shape."""
    base = "C:\\Users\\example" if os.name == "nt" else "/home/example"

    def clean(value, key=""):
        if isinstance(value, dict):
            return {name: clean(item, name) for name, item in value.items()}
        if isinstance(value, list):
            return [clean(item, key) for item in value]
        if key == "duration_ms":
            return 1
        if key in ("model", "resolvedModel"):
            return "example-model"
        if isinstance(value, str):
            value = value.replace(str(space.root), base)
            value = re.sub(re.escape(re.sub(r"[^A-Za-z0-9]", "-", str(space.root))), "example", value)
            value = value.replace(event["session_id"], "00000000-0000-4000-8000-000000000001")
            if key == "prompt_id":
                return "00000000-0000-4000-8000-000000000002"
            value = re.sub(r"(?<![0-9a-f])a[0-9a-f]{16}(?![0-9a-f])", "a0000000000000001", value)
            value = re.sub(r"(?<=[\\/]claude[\\/])[0-9a-f]{16}(?=[\\/])", "0" * 16, value)
            value = re.sub(r"<duration_ms>\d+", "<duration_ms>1", value)
        return value

    return clean(event)


def test_hooks_fire_with_the_saved_input_shape(cli, space):
    """Set RR_UPDATE_HOOK_INPUTS=1 to rewrite the samples after moving the pinned version."""
    for event in EVENTS:
        space.add_probe(event)
    missing = tool("Read", "missing-read", file_path=str(space.project / "missing.txt"))
    run = run_claude(cli, space, "MAIN-TASK", _delegate(space, [missing]), args=ACCEPT_EDITS)
    _assert_offline(run)

    def one(event, test=lambda item: True):
        return next(item for item in space.fired(event) if test(item))

    def child(item):
        return "agent_id" in item

    def write(item):
        return item["tool_name"] == "Write" and not child(item)

    captured = {
        "SessionStart": one("SessionStart"),
        "UserPromptSubmit": one("UserPromptSubmit", lambda item: item["prompt"] == "MAIN-TASK"),
        # A finished background agent also arrives as a prompt that nobody typed.
        "UserPromptSubmit.agent-finished": one("UserPromptSubmit", lambda item: "<task-notification>" in item["prompt"]),
        "PreToolUse": one("PreToolUse", write), "PreToolUse.subagent": one("PreToolUse", child),
        "PostToolUse": one("PostToolUse", write), "PostToolUse.subagent": one("PostToolUse", child),
        "PostToolUseFailure": one("PostToolUseFailure"),
        "SubagentStart": one("SubagentStart"), "SubagentStop": one("SubagentStop"),
        "Stop": one("Stop"), "SessionEnd": one("SessionEnd"),
    }
    assert len({item["session_id"] for item in captured.values()}) == 1
    if os.environ.get("RR_UPDATE_HOOK_INPUTS") == "1":
        SAMPLES.mkdir(exist_ok=True)
        for name, item in captured.items():
            (SAMPLES / f"{name}.json").write_text(
                json.dumps(_sanitize(item, space), indent=2) + "\n", encoding="utf-8", newline="\n")
    for name, item in captured.items():
        saved = json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))
        assert set(item) == set(saved), name
        assert set(item.get("tool_input") or {}) == set(saved.get("tool_input") or {}), name
