"""What the Grok Build hook adapter does differently from Claude Code's. No CLI is needed."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from pipeline import claude_hook, claude_usage, grok_hook, grok_plugin
from pipeline.session_management import session_file_lock
import pytest

ROOT = Path(__file__).resolve().parents[3]
SESSION = "01a2ccd9-4302-7d51-8fc0-e50c92f2a39b"
AGENT = "01a2ccd9-43fe-7213-ad51-6615a468b8c4"
NESTED = "01a2ccd9-4400-7213-ad51-6615a468b8c5"
IMPLEMENT = "Implement the login form"
ACTIVE = "RealityRode is active. Session: "


@pytest.fixture
def fire(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))  # Grok Build sets this too.
    monkeypatch.setenv("AI_AGENT", "claude-code_1-0-0_agent")  # Left over from Claude Code.
    monkeypatch.delenv("GROK_SHELL", raising=False)
    monkeypatch.delenv("GROK_HOME", raising=False)
    monkeypatch.chdir(project)
    options = [f"--data-dir={tmp_path / 'data'}", f"--knowledge-dir={ROOT / 'knowledge'}"]

    def send(name, **changes):
        event = {"session_id": SESSION, "cwd": str(project), "hook_event_name": name, "tool_use_id": "call_1", **changes}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(event).encode())))
        capsys.readouterr()
        assert grok_hook.main([*options, name]) == 0
        return json.loads(capsys.readouterr().out)
    send.project, send.data, send.options = project, tmp_path / "data", options
    return send


def _tool(fire, name, tool, **changes):
    arguments = changes.pop("tool_input", {})
    return fire(name, tool_name=tool, tool_input=arguments, **changes).get("hookSpecificOutput", {})


def _decision(fire, tool, **changes):
    return _tool(fire, "PreToolUse", tool, **changes).get("permissionDecision")


def _start(fire, prompt=IMPLEMENT):
    """Admit a session and let a first result bring the role pack."""
    assert "hookSpecificOutput" not in fire("UserPromptSubmit", prompt=prompt)
    return _tool(fire, "PostToolUse", "list_dir")["additionalContext"]


def _assign(fire, *paths, key=SESSION):
    path = fire.data / "role-sessions" / f"{key}.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "assigned_paths": paths}), encoding="utf-8")


@pytest.mark.parametrize("first", ["/realityrode:check", "hi"])
def test_the_check_or_a_greeting_does_not_fix_the_role(fire, first):
    assert "Role: role-planner" in _start(fire, first)
    fire("UserPromptSubmit", prompt="Fix the total function in old.py")
    # The new role's instructions come with the next result, like the first ones.
    assert _decision(fire, "write", tool_input={"file_path": "old.py"}) == "deny"
    assert "Role: role-implementer" in _tool(fire, "PostToolUse", "list_dir")["additionalContext"]
    assert _decision(fire, "write", tool_input={"file_path": "old.py"}) is None


def test_a_chat_that_schedules_messages_keeps_its_role(fire):
    _start(fire, "hi")
    _tool(fire, "PostToolUse", "scheduler_create", tool_input={"prompt": IMPLEMENT})
    fire("UserPromptSubmit", prompt=IMPLEMENT)
    _tool(fire, "PostToolUse", "list_dir")
    assert _decision(fire, "write", tool_input={"file_path": "old.py"}) == "deny"


def test_the_role_pack_waits_for_the_first_result(fire):
    fire("SessionStart", source="new")
    assert "hookSpecificOutput" not in fire("UserPromptSubmit", prompt=IMPLEMENT)
    for tool, arguments in (("write", {"file_path": "a.py"}), ("run_terminal_command", {"command": "make"}), ("other", {})):
        reply = _tool(fire, "PreToolUse", tool, tool_input=arguments)
        assert reply["permissionDecision"] == "deny" and len(reply["permissionDecisionReason"]) < 256
    assert _decision(fire, "list_dir") is None
    assert _decision(fire, "run_terminal_command", tool_input={"command": "ls"}) is None
    assert ACTIVE + SESSION in _tool(fire, "PostToolUse", "list_dir")["additionalContext"]
    assert _tool(fire, "PostToolUse", "list_dir") == {}
    assert _decision(fire, "write", tool_input={"file_path": "a.py"}) is None


def test_a_reopened_session_gets_no_second_copy_unless_the_first_never_arrived(fire):
    fire("UserPromptSubmit", prompt=IMPLEMENT)
    fire("SessionStart", source="load")
    assert _tool(fire, "PostToolUse", "list_dir")["additionalContext"].count(ACTIVE) == 1
    fire("SessionStart", source="load")
    assert _tool(fire, "PostToolUse", "list_dir") == {}


def test_a_slow_session_start_does_not_drop_the_role_pack(fire):
    """Grok Build can send the first prompt before the hook for the new session has finished."""
    fire("UserPromptSubmit", prompt=IMPLEMENT)
    fire("SessionStart", source="new")
    assert ACTIVE in _tool(fire, "PostToolUse", "list_dir")["additionalContext"]


def test_a_compaction_sends_the_role_pack_once_more(fire):
    _start(fire)
    assert "hookSpecificOutput" not in fire("PostCompact", trigger="auto")
    assert _tool(fire, "PostToolUse", "list_dir")["additionalContext"].count(ACTIVE) == 1
    fire("PostCompact", trigger="auto")
    fire("PostCompact", trigger="manual")
    assert _tool(fire, "PostToolUse", "list_dir")["additionalContext"].count(ACTIVE) == 1


def test_a_compacted_agent_gets_its_role_pack_again(fire):
    _start(fire)
    fire("SubagentStart", agent_id=AGENT, agent_type="general-purpose")
    own = {"session_id": AGENT, "agent_type": "general-purpose"}
    assert _tool(fire, "PostToolUse", "list_dir", **own) == {}
    assert fire("PostCompact", trigger="auto", **own) == {}
    assert _decision(fire, "write", tool_input={"file_path": "a.py"}, **own) == "deny"
    assert f"{ACTIVE}{SESSION}-{AGENT}" in _tool(fire, "PostToolUse", "list_dir", **own)["additionalContext"]


@pytest.mark.parametrize("later", [("SessionStart", {"source": "load"}), ("UserPromptSubmit", {"prompt": "Go on"}), None])
def test_a_hook_that_stopped_early_does_not_lose_the_role_pack(fire, monkeypatch, later):
    with monkeypatch.context() as patch:
        patch.setattr(claude_hook, "fit_pack", lambda *args: 1 / 0)
        fire("UserPromptSubmit", prompt=IMPLEMENT)
    if later:
        fire(later[0], **later[1])
    assert _decision(fire, "write", tool_input={"file_path": "a.py"}) == "deny"
    assert _tool(fire, "PostToolUse", "list_dir")["additionalContext"].count(ACTIVE) == 1
    assert _decision(fire, "write", tool_input={"file_path": "a.py"}) is None
    assert _tool(fire, "PostToolUse", "list_dir") == {}


def test_a_failed_admission_leaves_the_session_read_only(fire):
    reply = _tool(fire, "PreToolUse", "write", tool_input={"file_path": "a.py"})
    assert reply["permissionDecision"] == "deny" and "not admitted" in reply["permissionDecisionReason"]
    assert _decision(fire, "write", session_id=AGENT, agent_type="explore", tool_input={"file_path": "a.py"}) == "deny"


@pytest.mark.parametrize("tool, name", [
    ("write", "file_path"), ("search_replace", "file_path"), ("StrReplace", "path"), ("Write", "path"), ("Delete", "path"),
    ("EditNotebook", "target_notebook")])
def test_every_edit_tool_stays_in_the_assigned_paths(fire, tool, name):
    _start(fire)
    _assign(fire, "src/")
    inside, outside = fire.project / "src" / "a.py", fire.project / "b.py"
    for path in (str(inside), "src/a.py", inside.as_uri()):
        assert _decision(fire, tool, tool_input={name: path}) is None, path
    for path in (str(outside), "b.py", outside.as_uri(), "src/../b.py", "~/src/a.py"):
        assert _decision(fire, tool, tool_input={name: path}) == "deny", path
    assert _decision(fire, tool, tool_input={name: "src/~$notes.md"}) is None
    assert _decision(fire, tool, tool_input={name: "~$notes.md"}) == "deny"  # A file here, not somebody's home folder.
    assert not list((fire.data / "grok-sessions" / "last-hooks").glob("*.txt"))
    assert _decision(fire, tool) == "deny"  # It names no file.
    assert _decision(fire, tool, cwd=str(fire.project / "src"), tool_input={name: "a.py"}) is None


def test_a_reading_role_asks_unless_nobody_can_answer(fire, tmp_path):
    _start(fire, "Review the diff")
    fire("SubagentStart", agent_id=AGENT, agent_type="general-purpose")
    own = {"session_id": AGENT, "agent_type": "general-purpose"}
    logs = tmp_path / "sessions" / "a project"
    for name, kind in ((SESSION, "interactive"), (AGENT, "subagent")):
        (logs / name).mkdir(parents=True)
        (logs / name / "summary.json").write_text(json.dumps({"session_kind": kind}))
    call = {"tool_input": {"command": "make test"}, "transcript_path": str(logs / SESSION / "updates.jsonl")}
    agent_call = {**call, "transcript_path": str(logs / AGENT / "updates.jsonl"), **own}
    assert _decision(fire, "run_terminal_command", **agent_call) == "ask"
    assert _decision(fire, "run_terminal_command", **call) == _decision(fire, "monitor", **call) == "ask"
    (logs / SESSION / "summary.json").write_text('{"session_kind": "headless"}')
    assert _decision(fire, "run_terminal_command", **agent_call) == "deny"
    reply = _tool(fire, "PreToolUse", "run_terminal_command", **call)
    assert reply["permissionDecision"] == "deny" and len(reply["permissionDecisionReason"]) < 256
    for name in ("realityrode-knowledge__retrieve", "plugin_realityrode_realityrode-knowledge__search"):
        assert _decision(fire, name) is None
    assert _decision(fire, "github__create_issue", **call) == "deny"


def test_an_agent_is_linked_to_the_session_that_owns_it(fire):
    _start(fire)
    _assign(fire, "src/")
    started = fire("SubagentStart", agent_id=AGENT, agent_type="general-purpose")
    assert f"{ACTIVE}{SESSION}-{AGENT}" in started["hookSpecificOutput"]["additionalContext"]
    # An agent's later events carry only its own ID.
    own = {"session_id": AGENT, "agent_type": "general-purpose"}
    assert fire("UserPromptSubmit", prompt="Review the diff", **own) == {}
    assert _decision(fire, "write", tool_input={"file_path": "src/a.py"}, **own) is None
    assert _decision(fire, "write", tool_input={"file_path": "b.py"}, **own) == "deny"
    # An agent of an agent still works inside the paths of the first session.
    fire("SubagentStart", session_id=AGENT, agent_id=NESTED, agent_type="general-purpose")
    nested = {"session_id": NESTED, "agent_type": "general-purpose"}
    assert _decision(fire, "write", tool_input={"file_path": "b.py"}, **nested) == "deny"
    _tool(fire, "PostToolUse", "write", tool_input={"file_path": "src/a.py"}, **own)
    fire("SubagentStop", session_id=AGENT, agent_id=AGENT, agent_type="general-purpose")
    fire("SessionEnd", **own)
    [record] = [json.loads(line) for line in (fire.data / "role-runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert record["id"] == f"run-{SESSION}-{AGENT}-1"
    assert not (fire.data / "grok-sessions" / SESSION / "ended").exists()


def test_the_end_is_marked_without_loading_the_adapter(tmp_path):
    """Grok Build stops this hook after 1.5 seconds, which a slow computer can need to load the adapter."""
    for name in ("integrations/grok/realityrode.py", *(f"packages/pipeline/src/pipeline/{module}.py" for module in
                                                       ("__init__", "records_location", "session_end"))):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)

    def end(**event):
        done = subprocess.run([sys.executable, "-I", "-B", str(tmp_path / "integrations/grok/realityrode.py"), "hook", "SessionEnd"],
                              input=json.dumps({"hook_event_name": "SessionEnd", **event}), capture_output=True, text=True, timeout=60)
        return json.loads(done.stdout)

    drafts = tmp_path / "data" / "grok-sessions"
    for key in (SESSION, AGENT):
        (drafts / key).mkdir(parents=True)
        (drafts / key / "state.json").write_text("{}")
    assert end(session_id=SESSION) == {} and (drafts / SESSION / "ended").is_file()
    assert end(session_id=NESTED) == {} and not (drafts / NESTED).exists()  # It was never admitted.
    # The adapter handles these, and this copy has none.
    for event in ({"session_id": AGENT, "agent_type": "general-purpose"}, {"session_id": "../" + AGENT}, {}):
        assert "is not active" in end(**event)["systemMessage"]
    assert not (drafts / AGENT / "ended").exists()


def test_the_first_prompt_records_an_earlier_session(fire):
    """Grok Build waits for this hook. It does not wait for the one at the start, which a short run can outlast."""
    _start(fire)
    _tool(fire, "PostToolUse", "write", tool_input={"file_path": "src/a.py"})
    fire("SessionEnd")
    records, later = fire.data / "role-runs.jsonl", {"session_id": NESTED}
    assert fire("SessionStart", source="new", **later) == {} and not records.exists()
    fire("UserPromptSubmit", prompt=IMPLEMENT, **later)
    [record] = [json.loads(line) for line in records.read_text(encoding="utf-8").splitlines()]
    assert record["id"] == f"run-{SESSION}-1"
    # A resumed session records others when it starts.
    fire("SessionEnd", **later)
    fire("SessionStart", source="load")
    assert len(records.read_text(encoding="utf-8").splitlines()) == 2


def test_a_damaged_earlier_session_does_not_hide_that_this_one_is_active(fire):
    _start(fire)
    fire("SessionEnd")
    saved = fire.data / "grok-sessions" / SESSION / "state.json"
    state = json.loads(saved.read_text(encoding="utf-8"))
    saved.write_text(json.dumps({name: value for name, value in state.items() if name != "open"}), encoding="utf-8")
    later = {"session_id": NESTED}
    message = fire("UserPromptSubmit", prompt=IMPLEMENT, **later)["systemMessage"]
    assert "could not record earlier tasks" in message and "not active" not in message
    assert ACTIVE + NESTED in _tool(fire, "PostToolUse", "list_dir", **later)["additionalContext"]


def test_a_waiting_hook_continues_soon_after_the_other_ends(tmp_path):
    """Windows looks at a lock only once a second by default."""
    def waited():
        taken, free, times = threading.Event(), threading.Event(), []

        def hold():
            with session_file_lock(tmp_path, "a"):
                taken.set()
                free.wait(10)
                times.append(time.monotonic())

        other = threading.Thread(target=hold)
        other.start()
        assert taken.wait(10)
        threading.Timer(0.2, free.set).start()
        with session_file_lock(tmp_path, "a"):
            times.append(time.monotonic())
        other.join()
        return times[1] - times[0]

    assert min(waited() for _ in range(3)) < 0.5  # A busy computer can delay one of them.


def test_the_size_comes_from_the_end_of_the_log(tmp_path):
    def entry(at, size, **other):
        return json.dumps({"timestamp": at, "params": {"_meta": {"totalTokens": size}, **other}})

    log = tmp_path / "updates.jsonl"
    total = json.dumps({"timestamp": 30, "params": {"update": {"usage": {"totalTokens": 999_999}}, "_meta": {}}})
    log.write_text("\n".join([entry(10, 5_000), entry(20, 120_000), total, entry(40, 7)[:-9]]))
    assert grok_hook._last_size(log, 0) == 120_000
    assert grok_hook._last_size(log, 25) is None  # From before a compaction.


def test_setup_keeps_a_folder_it_did_not_create(tmp_path):
    folder = tmp_path / "plugin"
    grok_plugin.build(folder, ["python", "a file.py"], {"rr-planner.md": "x"})
    hooks = json.loads((folder / "hooks" / "hooks.json").read_text())["hooks"]
    assert set(hooks) == {*grok_hook.Adapter.events, "Notification"}
    assert [name for name, [group] in hooks.items() if group["hooks"][0].get("failClosed")] == ["PreToolUse"]
    grok_plugin.build(folder, ["python", "a file.py"], {"rr-planner.md": "x"})
    (folder / "generated-by-realityrode").unlink()
    with pytest.raises(claude_hook.HookError, match="was not created"):
        grok_plugin.build(folder, ["python"], {})


def _turn(second, input=0, calls=1, model="grok-4.7", **counts):
    # Grok Build writes nine digits.
    return {"endedAt": f"2027-01-01T04:00:{second:02}.123456789+00:00", "modelUsage": {model: {
        "inputTokens": input, "outputTokens": 7 * calls, "cachedReadTokens": 0, "reasoningTokens": 0, "modelCalls": calls, **counts}}}


def _saved(fire):
    found = claude_usage.requests(fire.data, claude_usage.grok_session(SESSION))
    return [(item["agent"], item["input"], item["calls"]) for item in found]


def test_an_agents_token_use_counts_once(fire):
    folder = Path.home() / ".grok" / "sessions" / "a project"
    def write(session, *turns):
        (folder / session).mkdir(parents=True, exist_ok=True)
        (folder / session / "usage.json").write_text(json.dumps({"turns": turns}), encoding="utf-8")

    for name in (AGENT, NESTED):
        (folder / SESSION / "subagents" / name).mkdir(parents=True)
    write(SESSION, _turn(5, 100))
    write(AGENT, _turn(8, 1_000))
    fire("Stop")
    assert _saved(fire) == [(None, 100, 1), (AGENT, 1_000, 1)]  # The turn that counts the agent has not ended.
    write(SESSION, _turn(5, 100), _turn(20, 31_010, 4))
    # The second agent continued the first one, so it repeats that turn.
    write(NESTED, _turn(8, 1_000), _turn(9, 30_000, 2))
    for _ in range(2):
        fire("Stop")
    assert _saved(fire) == [(None, 100, 1), (AGENT, 1_000, 1), (NESTED, 30_000, 2), (None, 10, 1)]
    assert len((fire.data / "grok-usage" / f"grok_{SESSION}.jsonl").read_text().splitlines()) == 4


@pytest.mark.parametrize("again", [{AGENT: None}, {}, {AGENT: None, NESTED: {"turns": [_turn(8, 1_000), _turn(9, 2_000)]}},
                                   {"01a2ccd9-0000-7213-ad51-6615a468b8c4": {"turns": [_turn(8, 1_000)]}}])
def test_an_agents_lost_counts_are_not_added_to_the_session_again(fire, again):
    def total():
        return sum(item["input"] for item in claude_usage.requests(fire.data, claude_usage.grok_session(SESSION)))

    own = {"turns": [_turn(20, 31_000, 4)]}
    claude_usage.save_turns(fire.data, SESSION, own, {AGENT: {"turns": [_turn(8, 1_000)]}})
    claude_usage.save_turns(fire.data, SESSION, own, again)
    assert total() == 31_000


def test_a_model_with_unknown_counts_leaves_the_others(fire):
    turn = _turn(5, 10)
    turn["modelUsage"] = {"grok-3": {"inputTokens": 1.5}, "a private sentence": turn["modelUsage"]["grok-4.7"]}
    claude_usage.save_turns(fire.data, SESSION, {"turns": [turn]}, {})
    [item] = claude_usage.requests(fire.data, claude_usage.grok_session(SESSION))
    assert (item["model"], item["input"]) == ("unknown", 10)


def test_a_role_that_cannot_be_an_agent_leaves_the_others(monkeypatch, tmp_path):
    reviewer = ROOT / "knowledge" / "roles" / "role-reviewer.md"
    (tmp_path / "odd.md").write_text("---\nid: role-Odd_Name\n---\nOdd.\n", encoding="utf-8")
    (tmp_path / "empty.md").write_text("---\ntype: role\n---\nNo ID.\n", encoding="utf-8")
    monkeypatch.setattr(grok_plugin.claude_agents, "active_roles", lambda org: {
        "role-Odd_Name": tmp_path / "odd.md", "role-empty": tmp_path / "empty.md", "role-reviewer": reviewer})
    files, problems = grok_plugin.agents(None)
    assert list(files) == ["rr-reviewer.md"]
    assert len(problems) == 2 and "role-Odd_Name" in problems[0] and "role-empty" in problems[1]


def test_use_that_cannot_be_told_apart_stays_with_the_session(fire):
    agent = {"turns": [_turn(8, 1_000)]}
    claude_usage.save_turns(fire.data, SESSION, {"turns": [_turn(9, 999)]}, {AGENT: agent})
    assert _saved(fire) == [(None, 999, 1)]


@pytest.mark.parametrize("content", ["", "[]", '{"turns": 1}', '{"turns": [{"endedAt": "x"}, 3]}'])
def test_unknown_counts_do_not_stop_the_event(fire, content):
    folder = Path.home() / ".grok" / "sessions" / "a project" / SESSION
    folder.mkdir(parents=True)
    (folder / "usage.json").write_text(content, encoding="utf-8")
    assert fire("Stop") == {} and not (fire.data / "grok-usage").exists()


def test_only_a_chat_with_its_own_source_has_inherited_history(fire, tmp_path):
    adapter = grok_hook.Adapter.__new__(grok_hook.Adapter)
    for folder in (tmp_path / "chat", fire.project):
        folder.mkdir(exist_ok=True)
        (folder / "summary.json").write_text(json.dumps({"parent_session_id": NESTED}), encoding="utf-8")
    event = {"hook_event_name": "UserPromptSubmit", "transcript_path": str(tmp_path / "chat" / "updates.jsonl")}
    assert adapter.inherits(event)
    assert not adapter.inherits({**event, "agent_id": AGENT})
    assert not adapter.inherits({**event, "transcript_path": "updates.jsonl"})  # It would be a file of the project.
