"""What the Codex hook adapter does differently from Claude Code's. No CLI is needed."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import sys

from pipeline import claude_hook, codex_hook, codex_plugin, session_hook, team_directories
import pytest

ROOT = Path(__file__).resolve().parents[3]
SESSION = "01a2caef-5f9c-7080-b642-8d7931810b5a"
AGENT = "01a2caef-60ff-7ce0-8523-650e9e85fcdb"


@pytest.fixture
def fire(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(team_directories, "_registry_path", lambda root: tmp_path / "profile/team-directories/test.json")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    monkeypatch.setenv("CODEX_THREAD_ID", "")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "another"))  # Left over from Claude Code.
    monkeypatch.chdir(project)

    def send(name, *options, launcher=None, **changes):
        event = {"session_id": SESSION, "cwd": str(project), "hook_event_name": name, **changes}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(event).encode())))
        capsys.readouterr()
        args = [f"--data-dir={tmp_path / 'data'}", f"--knowledge-dir={ROOT / 'knowledge'}", *options, name]
        assert codex_hook.main(args, launcher) == 0
        return json.loads(capsys.readouterr().out)
    send.project, send.data = project, tmp_path / "data"
    return send


def _saved(fire, key=SESSION):
    return json.loads((fire.data / "codex-sessions" / key / "state.json").read_text(encoding="utf-8"))


def _actions(fire, key=SESSION):
    files = (fire.data / "codex-sessions" / key / "actions").glob("*.json")
    return sorted((json.loads(path.read_text(encoding="utf-8")) for path in files), key=lambda item: item.get("path", ""))


def test_the_session_is_admitted_for_openai_in_the_folder_codex_names(fire):
    reply = fire("UserPromptSubmit", prompt="Implement the login form")
    assert "RealityRode is active" in reply["hookSpecificOutput"]["additionalContext"]
    assert _saved(fire)["project"] == str(fire.project)
    record = json.loads((fire.data / "role-sessions" / f"{SESSION}.json").read_text(encoding="utf-8"))
    assert record["provider"] == "openai" and record["task"] == "Codex session"


@pytest.fixture
def pack(monkeypatch):
    harness = codex_hook.Adapter.harness
    reply = {"required_ids": ["policy-a"], "injected_ids": ["policy-a", "note-b"],
             "pack_text": "Role and forbidden actions\n## Injected Notes\n### policy-a\n" + "rule " * 5_200
             + "\n### note-b\nOptional\n\n## Not in Scope (Omitted)\n"}

    def answer(self, *command):
        result = harness(self, *command)
        return {**result, **reply} if result.get("pack_text") else result

    monkeypatch.setattr(codex_hook.Adapter, "harness", answer)
    return reply


def test_long_required_policies_need_the_updated_plugin(fire, pack):
    failure = fire("UserPromptSubmit", prompt="Implement the login form")["systemMessage"]
    assert "Repeat steps 2 to 4 of the RealityRode guide for Codex, trust the hooks again and start a new session" in failure
    reply = fire("UserPromptSubmit", "--org=default", "--full-context", prompt="Continue")
    assert pack["pack_text"] in reply["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("options, limit, measure", [
    ([], 16_500, len), (["--full-context"], 36_000, lambda text: len(text.encode("utf-8")))])
def test_the_whole_reply_counts_including_permission_and_sandbox_notes(fire, pack, options, limit, measure):
    pack["pack_text"] = "é" * 18_000
    assert "too long" in fire("UserPromptSubmit", *options, prompt="Implement the login form")["systemMessage"]

    def allow(folder):
        request = f"python -m pipeline.session_hook assign --session {SESSION} --assigned-paths {folder}/"
        assert "only reads" in _refusal(fire, _shell(request))
        reason = _refusal(fire, _shell(request))
        return fire("UserPromptSubmit", *options, prompt=_approval(reason))["hookSpecificOutput"]["additionalContext"]

    pack["pack_text"] = "é" * 10_000
    context = allow("src")
    assert "sandbox" in context and "gave that permission" in context
    pack["pack_text"] += "x" * (limit - measure(context))
    path = fire.data / "codex-sessions" / SESSION / "state.json"
    pending = {**_saved(fire), "delivered": False}
    path.write_text(json.dumps(pending), encoding="utf-8")
    assert measure(allow("tests")) == limit
    pack["pack_text"] += "x"
    path.write_text(json.dumps(pending), encoding="utf-8")
    assert "too long" in allow("docs")


def test_only_optional_notes_move_to_the_file(fire, pack):
    pack["pack_text"] = pack["pack_text"].replace("Optional", "界" * 4_000)
    reply = fire("UserPromptSubmit", "--full-context", prompt="Implement the login form")
    context = reply["hookSpecificOutput"]["additionalContext"]
    assert pack["pack_text"].split("### note-b")[0] in context and "Moved to" in context
    assert len(context.encode()) <= 36_000 and "界" not in context
    assert (fire.data / "codex-sessions" / SESSION / "role-pack.md").read_text(encoding="utf-8") == pack["pack_text"]
    pack["pack_text"] = pack["pack_text"].replace("rule " * 5_200, "é" * 18_001)
    failure = fire("SessionStart", "--full-context", source="resume")["systemMessage"]
    assert "too long" in failure and "Repeat steps" not in failure


@pytest.mark.parametrize("command", [
    ["role", "--role=role-reviewer"], ["handoff", "--outcome=passed", "--text=Ready"], ["new-task", "--task=Review it"]])
def test_commands_print_long_packs_without_the_hook_option(fire, pack, command, capsys):
    long_pack = pack["pack_text"]
    pack["pack_text"] = "Initial role"
    assert "Initial role" in fire("UserPromptSubmit", prompt="Implement the login form")["hookSpecificOutput"]["additionalContext"]
    pack["pack_text"] = long_pack
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}", *command, f"--session={SESSION}"]) == 0
    assert pack["pack_text"] in capsys.readouterr().out


def test_the_user_hears_about_a_second_requested_review(fire):
    reply = fire("UserPromptSubmit", prompt="Code review and security review of PR 12")
    assert _saved(fire)["role"] == "role-security-reviewer"
    assert "Start another session for role-reviewer" in reply["hookSpecificOutput"]["additionalContext"]


def test_an_agents_instructions_do_not_change_its_parent(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    before = _saved(fire)
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    assert fire("UserPromptSubmit", agent_id=AGENT, agent_type="default", prompt="Review it") == {}
    assert _saved(fire) == before and _saved(fire, f"{SESSION}-{AGENT}")["parent"] == SESSION


def test_a_later_task_can_get_a_role_that_may_edit(fire, capsys):
    fire("UserPromptSubmit", prompt="Review the login form")
    assert _saved(fire)["role"] == "role-reviewer"
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}", "new-task",
                            f"--session={SESSION}", "--task=Rename the total function"]) == 0
    assert _saved(fire)["role"] == "role-implementer"
    # An agent belongs to the task that started it.
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    runs = {json.loads(path.read_text(encoding="utf-8"))["workflow_run_id"]
            for name in (f"{SESSION}-task-2", f"{SESSION}-{AGENT}") for path in [fire.data / "role-sessions" / f"{name}.json"]}
    assert runs == {f"{SESSION}-task-2"}


@pytest.mark.parametrize("first", [
    "$realityrode:check", "Use $realityrode:check", "hi", "Hello, are you working?",
    "[$realityrode:check](C:\\Program Files (x86)\\app\\skills\\check\\SKILL.md)", "[$realityrode:check](/opt/app/skills/check/SKILL.md)",
])
def test_the_check_or_a_greeting_does_not_fix_the_role(fire, first):
    fire("UserPromptSubmit", prompt=first)
    assert _saved(fire)["role"] == "role-planner"
    assert _refusal(fire, _patch("*** Update File: old.py", "+x"))
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    assert fire("UserPromptSubmit", agent_id=AGENT, agent_type="default", prompt="Fix the total function in old.py") == {}
    assert _saved(fire)["role"] == "role-planner"
    reply = fire("UserPromptSubmit", prompt="Fix the total function in old.py")
    assert "Role: role-implementer" in reply["hookSpecificOutput"]["additionalContext"]
    assert _refusal(fire, _patch("*** Update File: old.py", "+x")) is None
    assert fire("UserPromptSubmit", prompt="Review the login form") == {} and _saved(fire)["role"] == "role-implementer"


def test_the_user_hears_once_about_a_large_session(fire, monkeypatch):
    fire("UserPromptSubmit", prompt="Implement the login form")
    assert fire("Stop") == {}
    log = Path(os.environ["CODEX_HOME"]) / "sessions" / f"rollout-x-{SESSION}.jsonl"
    log.parent.mkdir(parents=True)
    usage = {"input_tokens": 160_000, "cached_input_tokens": 0, "output_tokens": 5, "reasoning_output_tokens": 0,
             "total_tokens": 160_005}
    events = [{"type": "session_meta", "payload": {"id": SESSION}},
              *({"type": "event_msg", "timestamp": "2026-12-31T00:00:00Z", "payload": payload} for payload in (
                  {"type": "task_started", "turn_id": "turn-1"},
                  {"type": "token_count", "info": {"total_token_usage": usage, "last_token_usage": usage}}))]
    log.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    assert "/compact" in fire("Stop")["systemMessage"]
    assert fire("Stop") == {}


def test_codex_also_hears_a_warning_that_the_user_got_at_the_end_of_a_turn(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    log = Path(os.environ["CODEX_HOME"]) / "sessions" / f"rollout-x-{SESSION}.jsonl"
    log.parent.mkdir(parents=True)

    def grow(size):
        usage = {"input_tokens": size, "cached_input_tokens": 0, "output_tokens": 5, "reasoning_output_tokens": 0}
        events = [{"type": "session_meta", "payload": {"id": SESSION}},
                  *({"type": "event_msg", "timestamp": "2026-12-31T00:00:00Z", "payload": payload} for payload in (
                      {"type": "task_started", "turn_id": "turn-1"},
                      {"type": "token_count", "info": {"total_token_usage": usage, "last_token_usage": usage}}))]
        log.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")

    def call():
        return fire("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_use_id="one")
    grow(105_000)
    assert "warning threshold" in fire("Stop")["systemMessage"] and fire("Stop") == {}
    assert "105,000 tokens" in call()["hookSpecificOutput"]["additionalContext"]
    grow(116_000)
    assert call() == {} and fire("Stop") == {}


def test_each_reason_for_a_warning_is_told_once():
    size, history, small = "context tokens reached warning threshold (100000)", "session contains forked or inherited history", "within limits"
    state = {}

    def told(verdict, reason):
        return codex_hook.Adapter.new_warning(state, {"verdict": verdict, "reason": reason})
    assert told("warn", history) and not told("ok", small) and not told("warn", history)
    assert told("warn", size) and not told("warn", f"{size}; {history}")
    assert not told("ok", small) and told("warn", size)


def test_the_size_comes_from_the_last_request_of_the_right_log(fire, tmp_path):
    def count(size):
        return json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": size}}}})
    own, agents = tmp_path / f"rollout-x-{SESSION}.jsonl", tmp_path / ".codex" / "sessions" / f"rollout-y-{AGENT}.jsonl"
    agents.parent.mkdir(parents=True)
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_id=AGENT, agent_type="default")

    def call(**changes):
        return fire("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_use_id="one", transcript_path=str(own), **changes)
    assert call() == {}  # No log.
    own.write_text(count(170_000) + "\n" + json.dumps({"type": "compacted", "payload": {}}) + "\n", encoding="utf-8")
    assert call() == {}  # The size from before the compaction.
    agents.write_text(count(120_000) + "\n", encoding="utf-8")
    assert "120,000 tokens" in call(agent_id=AGENT)["systemMessage"]
    text = "x" * codex_hook.LOG_TAIL
    own.write_text(count(170_000) + "\n" + json.dumps({"type": "other", "payload": text}) + "\n" + count(130_000) + "\n" + '{"type": "token_count"',
                   encoding="utf-8")
    reply = call()
    assert "130,000 tokens" in reply["systemMessage"] and "130,000" in reply["hookSpecificOutput"]["additionalContext"]
    assert call() == {}


def test_every_file_in_a_patch_is_recorded(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    text = ("*** Begin Patch\n*** Add File: a.py\n+*** Delete File: text.py\n*** Update File: old name.py\n*** Move to: new.py\n"
            "@@\n-x\n+y\n*** Delete File: gone.py\n*** End Patch")
    # Codex names the folder of the call in `cwd` and the project in `workspace_cwd`.
    call = {"tool_name": "apply_patch", "tool_input": {"command": text}, "tool_use_id": "one",
            "cwd": str(fire.project / "src"), "workspace_cwd": str(fire.project)}
    fire("PostToolUse", **call)
    fire("PostToolUse", **call)  # The same event can arrive twice.
    assert [item["path"] for item in _actions(fire)] == ["src/a.py", "src/gone.py", "src/new.py", "src/old name.py"]
    fire("PostToolUse", tool_name="Bash", tool_input={"command": "*** Add File: no.py"}, tool_use_id="two")
    assert {"tool": "Bash", "failed": False} in _actions(fire)


@pytest.mark.parametrize("session, thread", [
    (SESSION, SESSION), (f"{SESSION}-task-2", SESSION), (f"{SESSION}-{AGENT}", AGENT), ("something-else", None)])
def test_token_use_is_read_from_the_right_thread(tmp_path, monkeypatch, session, thread):
    monkeypatch.setenv("CODEX_THREAD_ID", "left-over")
    monkeypatch.setattr(session_hook, "main", lambda argv: print(json.dumps({"thread": os.environ.get("CODEX_THREAD_ID")})))
    adapter = codex_hook.Adapter(argparse.Namespace(org=None, data_dir=tmp_path, knowledge_dir=None, launcher=None))
    assert adapter.harness("show", f"--session={session}") == {"thread": thread}


def test_setup_replaces_only_its_own_folder(tmp_path):
    folder, launcher = tmp_path / "codex-plugin", ["/a python", "-I", "/realityrode.py"]
    codex_plugin.build(folder, launcher)
    codex_plugin.build(folder, launcher)
    hooks = json.loads((folder / "plugins/realityrode/hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(hooks) == {*codex_hook.Adapter.events, "PermissionRequest"}
    for event, groups in hooks.items():
        [hook] = groups[0]["hooks"]
        full = event in ("SessionStart", "UserPromptSubmit", "SubagentStart")
        tail = f"hook --full-context {event}" if full else f"hook {event}"
        assert hook["command"] == f"'/a python' -I /realityrode.py {tail}"
        assert hook["commandWindows"] == f'"/a python" -I /realityrode.py {tail}'
        assert hook["timeout"] == (180 if full else {"SessionEnd": 3, "PermissionRequest": 10}.get(event, 60))
        assert hook["additionalContextLimit"] == 0 if full else "additionalContextLimit" not in hook
    (folder / codex_plugin._MARK).unlink()
    with pytest.raises(claude_hook.HookError, match="not created by this command"):
        codex_plugin.build(folder, launcher)


def _patch(*lines):
    return {"tool_name": "apply_patch", "tool_input": {"command": "\n".join(["*** Begin Patch", *lines, "*** End Patch"])}}


def _shell(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def _refusal(fire, call, **changes):
    """Codex runs a call after any answer but `deny`, so no other answer may appear."""
    reply = fire("PreToolUse", tool_use_id="one", **call, **changes)
    if reply == {}:
        return None
    assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"
    return reply["hookSpecificOutput"]["permissionDecisionReason"]


def _limit(fire, **limits):
    path = fire.data / "role-sessions" / f"{SESSION}.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **limits}), encoding="utf-8")


def test_a_reviewer_may_read_but_not_edit(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    patch = _patch("*** Add File: a.py", "+x")
    heredoc = _shell(f"apply_patch <<'EOF'\n{patch['tool_input']['command']}\nEOF")
    assert all("may not edit files" in _refusal(fire, call) for call in (patch, heredoc))
    assert "only reads" in _refusal(fire, _shell("echo x > a.py"))
    assert _approval(_refusal(fire, _shell("echo x > a.py")))
    assert _approval(_refusal(fire, {"tool_name": "mcp__files__write", "tool_input": {}}))
    for call in (_shell("git diff"), {"tool_name": "view_image", "tool_input": {"path": "a.png"}},
                 {"tool_name": "mcp__realityrode_knowledge__search", "tool_input": {}}):
        assert _refusal(fire, call) is None


_LAUNCHER = [r"D:\Python\python.exe", "-I", "-B", r"D:\plugin\realityrode.py", "--org=default"]
_DOCTOR = "& " + " ".join([*_LAUNCHER[:-1], "doctor"])
_READ = r"Get-Content -LiteralPath 'C:\skills\check\SKILL.md'"


def test_check_alone_allows_a_hash_in_the_launcher_path(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    launcher = [r"C:\C#\tool\python.exe", *_LAUNCHER[1:]]
    command = "& " + " ".join([*launcher[:-1], "doctor"])
    assert _refusal(fire, _shell(command), launcher=launcher) is None


def test_a_role_change_asks_for_approval_in_plain_words(fire):
    context = fire("UserPromptSubmit", prompt="Review the login form")["hookSpecificOutput"]["additionalContext"]
    line = next(line for line in context.splitlines() if line.startswith("- To change role"))
    command = line.split("`")[1].replace("<role-id>", "role-implementer")
    reason = _refusal(fire, _shell(command))
    assert "Codex wants to change this chat's role to role-implementer" in reason and "go around" not in reason
    assert "only reads" in _refusal(fire, _shell(f"{command}; rm x"))
    fire("UserPromptSubmit", prompt=_approval(reason))
    assert _refusal(fire, _shell(command)) is None


@pytest.mark.parametrize("separator", ["\n", "\r\n", "; ", " && "])
@pytest.mark.parametrize("first", [True, False])
def test_check_may_run_with_a_read(fire, separator, first):
    fire("UserPromptSubmit", prompt="Review the login form")
    command = separator.join([_DOCTOR, _READ] if first else [_READ, _DOCTOR])
    assert _refusal(fire, _shell(command), launcher=_LAUNCHER) is None


@pytest.mark.parametrize("assigned", [False, True])
def test_check_only_separates_clear_reads(fire, assigned):
    fire("UserPromptSubmit", prompt="Implement the login form" if assigned else "Review the login form")
    if assigned:
        _limit(fire, assigned_paths=["src/"])
    else:
        assert not _refusal(fire, _shell("git status\ngit diff"), launcher=_LAUNCHER)
    assert _refusal(fire, _shell(f"{_READ}\n\n{_DOCTOR} --session {SESSION}; git diff"), launcher=_LAUNCHER) is None
    assert not _refusal(fire, _shell(f"{_DOCTOR} && pytest -q"), launcher=_LAUNCHER)
    for other in ("Remove-Item x", "Set-Content x y", "git push", "unknown"):
        assert bool(_refusal(fire, _shell(f"{other}\n{_DOCTOR}"), launcher=_LAUNCHER)) == (not assigned)
    for other in ("cat 'a;git status'",
                  'cat "a && git diff"', "cat 'a\ngit diff'", "cat 'open", 'cat @"here"@', "cat $(pwd)",
                  "cat x # comment", "cat x \\", "cat x ^", "cat x `"):
        assert _refusal(fire, _shell(f"{other}\n{_DOCTOR}"), launcher=_LAUNCHER), other
    for command in (f"{_READ} | {_DOCTOR}", f"{_DOCTOR} | cat", f"{_DOCTOR} > x", f"{_DOCTOR} < x",
                    f"{_DOCTOR} & git diff", f"{_READ}; {_DOCTOR} extra", f"{_READ}; {_DOCTOR}'"):
        assert _refusal(fire, _shell(command), launcher=_LAUNCHER), command


def test_every_file_in_a_patch_needs_an_assigned_path(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    assert _refusal(fire, _patch("*** Add File: anywhere.py", "+x")) is None
    _limit(fire, assigned_paths=["src/"])
    inside = "*** Add File: src/a.py", "+x"
    assert _refusal(fire, _patch(*inside)) is None
    # Codex accepts white space before a file's line.
    for line in ("*** Add File: b.py", "  *** Add File: b.py", "\u00a0*** Add File: b.py", "*** Delete File: ../b.py"):
        assert "may edit only" in _refusal(fire, _patch(*inside, line, "+x")), line
    assert "may edit only" in _refusal(fire, _patch("*** Update File: src/a.py", "*** Move to: b.py", "@@", "-x", "+y"))
    assert "may edit only" in _refusal(fire, _patch("no file"))
    assert _refusal(fire, _patch("*** Add File: b.py", "+x"), cwd=str(fire.project / "src")) is None


def test_a_session_with_assigned_paths_cannot_go_around_them(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    body = "*** Begin Patch\n*** Add File: b.py\n+x\n*** End Patch"
    commands = (f"apply_patch '{body}'", f"apply_patch <<'EOF'\n{body}\nEOF\ntrue", f"bash -c \"apply_patch <<X\n{body}\nX\"")
    assert not any(_refusal(fire, _shell(command)) for command in commands)
    _limit(fire, assigned_paths=["src/"])
    assert all("cannot be checked" in _refusal(fire, _shell(command)) for command in commands)
    assert not _refusal(fire, _shell("pytest -q"))
    assert _refusal(fire, _shell(f"python -m pipeline.codex_hook new-task --session {SESSION} --task x"))
    assert _refusal(fire, _shell(f"python -m pipeline.opencode_hook new-task --session {SESSION} --task x"))


def test_a_handoff_ends_the_users_permissions(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    _limit(fire, assigned_paths=["src/"])
    tool = {"tool_name": "mcp__files__write", "tool_input": {"path": "a"}}
    reason = _refusal(fire, tool)
    assert "does not know whether" in reason
    options = [f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}"]
    codex_hook.main([*options, "complete", f"--session={SESSION}", "--outcome=passed"])
    fire("UserPromptSubmit", prompt=_approval(reason))
    assert _refusal(fire, tool) is None
    assert codex_hook.main([*options, "handoff", f"--session={SESSION}", "--outcome=passed", "--text=Ready"]) == 0
    assert _refusal(fire, tool)


def test_a_documentation_session_can_patch_documents(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    _limit(fire, assigned_paths=["docs/"], docs_only=True)
    body = "*** Begin Patch\n*** Add File: docs/{}\n+x\n*** End Patch"
    assert _refusal(fire, _shell(f"apply_patch <<'EOF'\n{body.format('a.md')}\nEOF")) is None
    # A shell runs what follows the patch, and may change text without quotes around EOF.
    for command in (f"apply_patch <<'EOF'\n{body.format('a.py')}\nEOF", f"apply_patch <<EOF\n{body.format('a.md')}\nEOF",
                    f"apply_patch <<'EOF'\n{body.format('a.md')}\nEOF\ntouch a.py",
                    f"apply_patch <<'EOF'\n{body.format('a.md')}\nEOF\ntouch a.py\nEOF"):
        assert _refusal(fire, _shell(command)), command


def test_the_user_can_allow_one_command_for_one_task(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    assert "only reads" in _refusal(fire, _shell("pytest -q -p example"))
    reason = _refusal(fire, _shell("pytest -q -p example"))
    assert "pytest -q -p example" in reason
    phrase = _approval(reason)
    # An agent, or a pasted log, does not speak for the user.
    fire("UserPromptSubmit", agent_id=AGENT, agent_type="default", prompt=phrase)
    fire("UserPromptSubmit", prompt=f"What does this mean? {reason}")
    assert _refusal(fire, _shell("pytest -q -p example"))
    assert "Make the same call again" in json.dumps(fire("UserPromptSubmit", prompt=phrase))
    assert _refusal(fire, _shell("pytest -q -p example")) is None
    assert _refusal(fire, _shell("pytest -q -p example; touch a.py")) and _refusal(fire, _patch("*** Add File: a.py", "+x"))
    assert _refusal(fire, _shell("pytest -q -p example"), cwd=str(fire.project.parent))
    codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}", "new-task", f"--session={SESSION}",
                     "--task=Review the menu"])
    assert _refusal(fire, _shell("pytest -q -p example"))


def test_a_reviewer_can_check_and_complete_but_not_change_its_role(fire):
    reply = fire("UserPromptSubmit", prompt="Review the login form")
    commands = [line.split("`")[1] for line in reply["hookSpecificOutput"]["additionalContext"].splitlines() if "codex_hook" in line]
    save, complete, new_task, role, _, create = commands
    assert save.endswith(f" save-chat --session {SESSION}")
    feature = create.replace("<name or id>", "Login form")
    assert _refusal(fire, _shell(feature)) is None
    for extra in ("; touch x", " && touch x", " > x", " $name", " `pwd`"):
        assert _refusal(fire, _shell(feature + extra))
    complete = complete.replace("<passed|failed|unknown>", "passed").replace("<short-name-with-dashes>", "login-form")
    assert _refusal(fire, _shell(complete)) is None
    for command in (new_task.replace("<short summary>", "Implement the menu"),
                    role.replace("<role-id>", "role-implementer")):
        reason = _refusal(fire, _shell(command))
        assert _approval(reason) and command not in reason  # The question says what happens.


def test_nothing_is_changed_when_the_limits_are_unknown(fire):
    assert "not admitted" in _refusal(fire, _patch("*** Add File: a.py", "+x"))
    assert "new message" in _refusal(fire, _shell("touch a.py")) and _refusal(fire, _shell("ls")) is None
    fire("UserPromptSubmit", prompt="Implement the login form")
    (fire.data / "role-sessions" / f"{SESSION}.json").unlink()
    assert "could not be checked" in _refusal(fire, _patch("*** Add File: a.py", "+x"))


def test_a_resumed_session_must_be_checked_again(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_id=AGENT, agent_type="default")

    def checked():
        return len([*fire.data.glob(f"codex-sessions/*/{codex_hook.EDIT_CHECK}")])
    for changes in ({}, {"agent_id": AGENT}):
        assert _refusal(fire, _shell("ls"), **changes) is None
    fire("SessionStart", source="compact")
    assert checked() == 2
    fire("SessionStart", source="resume")
    assert checked() == 0


def test_setup_refuses_a_misplaced_organization():
    with pytest.raises(SystemExit):
        codex_plugin.setup(["--org=acme"], [])


def test_codex_shell_calls_are_noted():
    assert session_hook.map_tool_action("exec_command", "")[1] is True


@pytest.mark.parametrize("installed", [False, True])
def test_handoff_uses_installed_agent_or_reports_fallback(fire, capsys, installed):
    fire("UserPromptSubmit", prompt="Implement the login form")
    if installed:
        agents = fire.project / ".codex/agents"
        agents.mkdir(parents=True)
        (agents / "rr-tester.toml").write_text('name = "rr-tester"')
    options = [f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}"]
    assert codex_hook.main([*options, "handoff", f"--session={SESSION}", "--outcome=passed",
                            "--text=Ready", "--acceptance=Run checks"]) == 0
    output = capsys.readouterr().out
    state = json.loads(Path(_saved(fire)["session_file"]).read_text())
    if installed:
        assert "rr-tester" in output and "Run checks" in output and "role_changes" not in state
        assert codex_hook.main([*options, "feature", f"--session={SESSION}", "--name=Login form", "--new"]) == 0
        fire("SubagentStart", agent_id=AGENT, agent_type="rr-tester")
        child = json.loads(Path(_saved(fire, f"{SESSION}-{AGENT}")["session_file"]).read_text())
        assert child["role_id"] == "role-tester" and child["step"] == 3
        assert child["workflow_run_id"] == SESSION and "role_changes" not in child
        assert child["feature"]["name"] == "Login form"
    else:
        assert "Continue in place" in output and state["role_id"] == "role-tester"
        assert state["role_changes"][-1]["cause"] == "handoff"


def test_new_task_keeps_the_chat_feature(fire, capsys):
    fire("UserPromptSubmit", prompt="Implement the login form")
    options = [f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}"]
    assert codex_hook.main([*options, "feature", "--session", SESSION, "--name", "Login form", "--new"]) == 0
    assert codex_hook.main([*options, "new-task", "--session", SESSION, "--task", "Implement validation"]) == 0
    assert "feature --session" not in capsys.readouterr().out
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    for key in (SESSION, f"{SESSION}-{AGENT}"):
        session = Path(_saved(fire, key)["session_file"])
        assert json.loads(session.read_text(encoding="utf-8"))["feature"]["name"] == "Login form"


def _approval(reason):
    return re.search(r"`(Approve [^\x60]+ request [0-9]+)`", reason)[1]


def test_only_an_offered_pending_reply_in_this_chat_counts(fire):
    fire("UserPromptSubmit", prompt="Review the login form")

    def approve(phrase, **extra):
        reply = fire("UserPromptSubmit", prompt=phrase, **extra)
        return "gave that permission" in json.dumps(reply)

    assert not approve("Approve call other_write_it request 123")
    tool = {"tool_name": "other_write_it", "tool_input": {"path": "a"}}
    reason = _refusal(fire, tool)
    assert "until the task or role changes" in reason
    phrase = _approval(reason)
    fire("UserPromptSubmit", session_id="other", prompt="Review the login form")
    other = _approval(_refusal(fire, tool, session_id="other"))
    assert other != phrase and not approve(phrase, session_id="other")
    assert not approve(phrase, agent_id=AGENT)
    assert approve(phrase)
    assert not approve(phrase)
    assert not _refusal(fire, tool)
    assert _refusal(fire, {**tool, "tool_input": {"path": "b"}})
    fire("SubagentStart", agent_id=AGENT, agent_type="rr-reviewer")
    agent = dict(agent_id=AGENT, agent_type="rr-reviewer")
    own = _approval(_refusal(fire, tool, **agent))
    assert approve(own)
    assert not _refusal(fire, tool, **agent)
    assert _refusal(fire, {**tool, "tool_input": {"path": "c"}}, **agent)
    _limit(fire, role_id="role-planner")
    assert _refusal(fire, tool)


@pytest.mark.parametrize("message", ["\x60{}\x60", "{}."])
def test_approval_spelling_and_actor(fire, message):
    fire("UserPromptSubmit", session_id="chat-agent", prompt="Review the login form")
    tool = _shell("Set-Content test x")
    assert "only reads" in _refusal(fire, tool, session_id="chat-agent")
    reason = _refusal(fire, tool, session_id="chat-agent")
    fire("UserPromptSubmit", session_id="chat-agent", prompt=message.format(_approval(reason)))
    assert not _refusal(fire, tool, session_id="chat-agent")
    assert _refusal(fire, tool, session_id="chat", agent_id="agent")


@pytest.mark.parametrize("record", ["none", "pending", "allowed"])
def test_permission_survives_a_reply_and_its_record(fire, record):
    fire("UserPromptSubmit", prompt="Review the login form")
    tool = _shell("pytest --junitxml=results.xml")
    assert "only reads" in _refusal(fire, tool)
    phrase = _approval(_refusal(fire, tool))
    number = phrase.split()[-1]
    fire("Stop")
    assert number in _saved(fire)["approvals"]
    options = [f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}"]
    if record == "pending":
        assert codex_hook.main([*options, "complete", "--session", SESSION, "--outcome", "unknown"]) == 0
        assert _saved(fire)["turn"] == 1
    reply = fire("UserPromptSubmit", prompt=phrase)
    assert "Make the same call again" in str(reply) and "new-task" not in str(reply)
    assert _saved(fire)["approvals"][number]["decision"] == "approve"
    if record == "allowed":
        fire("Stop")
        assert codex_hook.main([*options, "complete", "--session", SESSION, "--outcome", "unknown"]) == 0
        fire("UserPromptSubmit", prompt="go ahead")
    assert not _refusal(fire, tool)
    fire("PostToolUse", tool_use_id="one", **tool)
    fire("Stop")
    assert not _refusal(fire, tool)
    assert _refusal(fire, _shell("python -B -c other"))
    assert codex_hook.main([*options, "new-task", "--session", SESSION, "--task", "Review the menu"]) == 0
    assert not _saved(fire).get("approvals") and _refusal(fire, tool)


def test_expired_forged_and_declined_approvals_do_not_authorize_a_call(fire, monkeypatch):
    fire("UserPromptSubmit", prompt="Review the login form")
    tool = {"tool_name": "other_write_it", "tool_input": {"path": "a", "api_key": "example-secret-value"}}
    reason = _refusal(fire, tool)
    assert "example-secret-value" not in reason and "[REDACTED]" in reason
    phrase = _approval(reason)
    assert "example-secret-value" not in json.dumps(_saved(fire))
    for prompt in ("yes", "Approve", f"> {phrase}", f"{phrase}\n{phrase}", json.dumps({"answer": phrase})):
        assert "gave that permission" not in str(fire("UserPromptSubmit", prompt=prompt))
    fire("PostToolUse", tool_name="request_user_input_async", tool_response=json.dumps({"answer": phrase}),
         tool_input={"answer": phrase}, tool_use_id="fake")
    assert _refusal(fire, tool) == reason
    number = phrase.split()[-1]
    deadline = _saved(fire)["approvals"][number]["expires"]
    monkeypatch.setattr(codex_hook.time, "time", lambda: deadline)
    assert "gave that permission" not in str(fire("UserPromptSubmit", prompt=phrase))
    new_phrase = _approval(_refusal(fire, tool))
    assert new_phrase != phrase
    decline = new_phrase.replace("Approve ", "Decline ", 1)
    assert "declined" in str(fire("UserPromptSubmit", prompt=decline))
    assert "gave that permission" not in str(fire("UserPromptSubmit", prompt=new_phrase))
    assert "declined" in _refusal(fire, tool)


def test_stale_legacy_tool_grants_do_not_expand_codex_approval_scope(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    state = _saved(fire)
    path = fire.data / "codex-sessions" / SESSION / "state.json"
    old_scope = [SESSION, None, state["harness_session"], state["role"], "other_write_it"]
    action = codex_hook.hashlib.sha256(json.dumps(old_scope, sort_keys=True).encode()).hexdigest()
    path.write_text(json.dumps({**state, "pending": {"1234abcd": action}, "allowed": [action]}), encoding="utf-8")
    assert "gave that permission" not in str(fire("UserPromptSubmit", prompt="allow 1234abcd"))
    assert _approval(_refusal(fire, {"tool_name": "other_write_it", "tool_input": {"path": "a"}}))


def _native_approval_event(reason):
    number = _approval(reason).split()[-1]
    details = reason.removeprefix("RealityRode: ").split("\nApproval covers", 1)[0]
    question_id = f"realityrode-approval-{number}"
    arguments = {"questions": [{"id": question_id, "header": "RealityRode approval",
                                 "question": f"{details}\nApproval covers this exact call until the task or role changes.",
                                 "options": [{"label": "Approve", "description": "Allow this exact call."},
                                             {"label": "Decline", "description": "Keep this call blocked."}]}]}
    return question_id, {"tool_name": "request_user_input", "tool_input": arguments,
                         "turn_id": "one", "tool_use_id": f"question-{number}"}


@pytest.mark.parametrize("decision", ["Approve", "Decline"])
def test_native_approval_accepts_only_the_host_answer_to_the_exact_question(fire, decision):
    fire("UserPromptSubmit", prompt="Review the login form")
    tool = {"tool_name": "other_write_it", "tool_input": {"path": "a"}}
    reason = _refusal(fire, tool)
    question_id, event = _native_approval_event(reason)
    arguments = event["tool_input"]
    response = json.dumps({"answers": {question_id: {"answers": [decision]}}})
    assert "permission" not in str(fire("PostToolUse", **event, tool_response=response))
    assert _refusal(fire, tool) == reason
    wrong = {**arguments["questions"][0], "question": "Approve a read?"}
    assert "could not be verified" in str(fire("PreToolUse", **{**event, "tool_input": {"questions": [wrong]}}))
    forged = {**arguments, "answers": json.loads(response)["answers"]}
    assert "could not be verified" in str(fire("PreToolUse", **{**event, "tool_input": forged}))
    assert fire("PreToolUse", **event) == {}
    assert "could not be verified" in str(fire("PreToolUse", **{**event, "tool_use_id": "second"}))
    for changed in ({"agent_id": AGENT}, {"session_id": "another"}, {"turn_id": "two"}, {"tool_use_id": "other"},
                    {"tool_name": "mcp__lookalike__request_user_input"}, {"tool_input": forged}):
        assert "gave that permission" not in str(fire("PostToolUse", **{**event, **changed}, tool_response=response))
        assert _refusal(fire, tool) == reason
    result = fire("PostToolUse", **event, tool_response=response)
    if decision == "Approve":
        assert "gave that permission" in str(result)
        assert not _refusal(fire, tool)
    else:
        assert "declined" in str(result)
        assert "declined" in _refusal(fire, tool)
    assert "additionalContext" not in str(fire("PostToolUse", **event, tool_response=response))


@pytest.mark.parametrize(("operation", "options", "visible"), [
    ("role", "--role role-implementer", ['--role "role-implementer"']),
    ("new-task", "--task 'Build a form'", ['--task "Build a form"']),
    ("handoff", "--outcome passed --text 'Build a form TOKEN=example-hidden-value' "
                "--acceptance 'Run the tests PASSWORD=example-hidden-value' --assigned-paths src/",
     ['--outcome "passed"', '--text "Build a form TOKEN=[REDACTED]"',
      '--acceptance "Run the tests PASSWORD=[REDACTED]"', '--assigned-paths "src/"']),
])
def test_adapter_approval_shows_policy_sensitive_options_in_chat_and_chooser(fire, monkeypatch, operation, options, visible):
    monkeypatch.setattr(codex_hook.Adapter, "_preview", lambda *args: {
        "ok": True, "role_id": "role-implementer", "may_edit": True, "assigned_paths": ["src/"],
    })
    monkeypatch.setattr(codex_hook.Adapter, "role_change_problem", lambda *args, provider_exception=None: None)
    fire("UserPromptSubmit", prompt="Review the login form")
    adapter = codex_hook.Adapter(argparse.Namespace(data_dir=fire.data, knowledge_dir=ROOT / "knowledge",
                                                    org=None, launcher=None))
    phrases = set()
    for exception in ("Manual override", "Temporary exception"):
        command = adapter.command(operation, f"--session {SESSION}", options,
                                  f"--provider-exception '{exception} API_KEY=example-hidden-value'")
        reason = _refusal(fire, _shell(command))
        expected = [f"RealityRode {operation}", f'--session "{SESSION}"', *visible,
                    f'--provider-exception "{exception} API_KEY=[REDACTED]"',
                    f"Working folder {json.dumps(str(fire.project))}"]
        _, event = _native_approval_event(reason)
        question = event["tool_input"]["questions"][0]["question"]
        assert all(value in reason and value in question for value in expected)
        assert "example-hidden-value" not in reason and "example-hidden-value" not in question
        assert fire("PreToolUse", **event) == {}
        phrases.add(_approval(reason))
    assert len(phrases) == 2
    assert "example-hidden-value" not in json.dumps(_saved(fire))


def test_workflow_start_approval_shows_route_and_scope(fire):
    adapter = codex_hook.Adapter(argparse.Namespace(data_dir=fire.data, knowledge_dir=ROOT / "knowledge",
                                                    org=None, launcher=None))
    args = argparse.Namespace(event="workflow-start", session=SESSION, workflow="wf-animal-design",
                              task="Research Gate A")
    scope = "Start as Producer for feature HORSE-001 with policy-review and paths docs/."
    label, details = adapter._approval_description(_shell("workflow-start"), args, scope, str(fire.project))
    assert label == "workflow start"
    assert details.startswith(scope)
    assert '--workflow "wf-animal-design"' in details and '--task "Research Gate A"' in details


@pytest.mark.parametrize("ending, decision", [("\n", "approve"), ("\r\n", "decline")])
def test_standalone_desktop_reply(fire, ending, decision):
    fire("UserPromptSubmit", prompt="Review the login form")
    call = {"tool_name": "mcp__codex_app__create_thread", "tool_input": {"prompt": "Plan"}}
    phrase = _approval(_refusal(fire, call)).replace("Approve", decision.title())
    number = phrase.split()[-1]
    for other in (phrase + "\ncontinue", phrase + "\n\n", "\n" + phrase, phrase + "\r", phrase + "\n" + phrase):
        fire("UserPromptSubmit", prompt=other)
        assert "decision" not in _saved(fire)["approvals"][number]
    fire("UserPromptSubmit", prompt=phrase + ending)
    assert _saved(fire)["approvals"][number]["decision"] == decision
    assert bool(_refusal(fire, call)) == (decision == "decline")
    assert _refusal(fire, {**call, "tool_input": {"prompt": "Change"}})


def test_backlog_reads_do_not_need_approval(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    commands = [
        "git worktree list --porcelain", "git -C 'my repo' worktree list", "git remote",
        "Get-Date -Format o | Out-String; git status --short",
        "Get-Date -Format o", "Get-Date -AsUTC -Format 'yyyy-MM-dd HH:mm:ss'",
        "Get-Content \u201cmy file\u201d",
        "Get-Content data.json -Raw | ConvertFrom-Json -AsHashtable -Depth 8 | ConvertTo-Json -Depth 5 -Compress",
        "gh issue list --repo team/project --state open --limit 50 --json number,title,labels",
        "gh pr list -R team/project --state open --json number,title,headRefName",
        "gh issue view 97 --comments -R team/project; gh issue view 128 --json comments",
        "gh pr view 123 --json state,reviewDecision", "gh pr checks 123", "gh pr diff 123 --name-only",
        "gh run list --limit 10", "gh run view 123 --json jobs", "gh repo view --json name",
        'gh issue list --search "is:open label:P0" --json number,title | ConvertFrom-Json',
        "gh issue list --search 'is:open --web label:P0'",
        'gh pr list --state merged --json number --jq ".[].number"',
    ]
    tools = ["mcp__codex_apps__github__" + name for name in (
        "search_issues", "search_prs", "fetch_issue", "fetch_issue_comments", "get_pr_info", "fetch_pr_comments")]
    tools.append("mcp__codex_app__list_projects")
    calls = [*map(_shell, commands), *({"tool_name": name, "tool_input": {}} for name in tools)]
    assert [call for call in calls if _refusal(fire, call)] == []
    assert not _saved(fire).get("approvals") and not _saved(fire).get("simplify")


def test_backlog_mutations_and_unknown_calls_still_need_approval(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    for command in (
        "gh issue edit 1 --title x", "gh pr merge 1", "gh auth token", "gh alias list", "gh api -X POST repos/a/b",
        "gh issue list --web", "gh pr diff 1 --output x", "gh pr view 1 --template x", "gh issue list --unknown",
        "gh issue list -R other.host/team/project", "gh run rerun 123", "gh repo clone team/project",
        "gh issue list --state merged", "gh issue list --limit all", "gh issue view --comments", "gh issue view 97 128",
        "gh issue list 97", "gh issue list --base main", "gh pr list --comments", "gh pr view 123 --required",
        "gh run list --state open", "gh pr diff 1 --json title", "gh repo view -R team/project",
        "gh pr list --jq .", "gh pr list --json number --jq --repo", "gh pr list --json number,",
        "Get-Command", "Get-Command python", "Get-Command python -All", "Get-Command python -ListImported",
        "Get-Command something -ArgumentList x", "git -C x,commit worktree list",
        "gh issue list; gh issue close 1", "gh issue list | Set-Content x", "gh pr list > file",
        'gh issue list --search "$(echo x > file)"', "gh issue list --search x,--web", "gh issue list --json *",
        "gh issue list --search \u201cis:open --web label:P0\u201d",
        "gh issue list --search \u2018is:open --web label:P0\u2019",
        "git -C \u201cmy repo\u201d worktree list", "Get-Date -Format \u201cyyyy-MM-dd HH:mm:ss\u201d",
        "Get-Content \u201cmy file", "Get-Content \u201cmy file\u201d -Raw",
        "Get-Content \u201cmy file$(Get-Date)\u201d",
        "Get-Content \u201cmy file\u201d | Set-Content other",
        'gh issue list --json "number|title"', "gh issue list |", "gh issue list | | ConvertFrom-Json",
        "git worktree add x", "git worktree list; git push", "git remote set-url origin x",
        "Get-Command python; Set-Content a b", "Get-Date | Out-File x", "Get-Date -Unknown foo",
        "Get-Date -Format -AsUTC", "Get-Content x | ConvertTo-Json -Depth all", "ConvertTo-Json -Depth 101",
        "Get-Content x | ConvertFrom-Json -Compress", "ConvertFrom-Json -Depth", "ConvertTo-Json -AsHashtable",
    ):
        assert _refusal(fire, _shell(command)), command
    for name in ("github__create_issue", "github__search_issues_extra", "other__search_issues", "github__fetch"):
        assert _refusal(fire, {"tool_name": "mcp__codex_apps__" + name, "tool_input": {}})


def test_remote_url_reads_need_approval(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    for command in (
        "git remote get-url origin", "git -C 'my repo' remote get-url origin",
        "git remote -v", "git remote --verbose", "git --no-pager remote -v", "git -C . remote --verbose",
        "git status | git remote -v", "pytest | git remote --verbose",
    ):
        assert _refusal(fire, _shell(command)), command


def test_simplify_before_asking(fire):
    fire("UserPromptSubmit", prompt="Review the login form")
    fire("SubagentStart", agent_id=AGENT, agent_type="rr-reviewer")
    command = "$log = Get-Content -Raw x\n$log.Contains('a')"
    for call in (command, "Get-Date -Format o | Out-String; git add .",
                 "Get-Content a; python -m unittest discover -s tests; exit $LASTEXITCODE"):
        first = _refusal(fire, _shell(call))
        assert "only reads" in first and "Approve " not in first and "git status" in first and "test runs" in first
    assert not _saved(fire).get("approvals")
    assert "only reads" in _refusal(fire, _shell(command), agent_id=AGENT, agent_type="rr-reviewer")
    fire("Stop")
    second = _refusal(fire, _shell(command))
    assert _approval(second) and "Get-Content -Raw x" in second
    for i in range(66):
        assert "only reads" in _refusal(fire, _shell(f"other {i}"))
    assert len(_saved(fire)["simplify"]) == 64
    assert _refusal(fire, _shell(command)) == second
    fire("UserPromptSubmit", prompt=_approval(second))
    assert not _refusal(fire, _shell(command))
