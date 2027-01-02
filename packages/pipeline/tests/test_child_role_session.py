"""Role changes through a subagent's joined hook session key."""
import json

from pipeline import codex_hook
from test_claude_hook import CHILD as CLAUDE_CHILD, SESSION as CLAUDE_SESSION
from test_claude_hook import host  # noqa: F401 - a fixture
from test_codex_hook import AGENT, ROOT, SESSION, _approval, _limit, _patch, _refusal, _saved, _shell
from test_codex_hook import fire  # noqa: F401 - a fixture

CHILD = f"{SESSION}-{AGENT}"


def _role(fire, key=CHILD, role="role-reviewer"):
    return codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}",
                            "role", f"--session={key}", f"--role={role}"])


def _record(fire, key):
    return fire.data / "role-sessions" / f"{key}.json"


def _command(fire, key, role):
    context = fire("UserPromptSubmit", prompt="Implement the login form")["hookSpecificOutput"]["additionalContext"]
    line = next(line for line in context.splitlines() if line.startswith("- To change role"))
    return _shell(line.split("`")[1].replace(SESSION, key).replace("<role-id>", role))


def test_switch_only_the_admitted_child(fire, capsys):
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    owner = _record(fire, SESSION).read_bytes()
    assert _saved(fire, CHILD)["role"] == "role-implementer"
    assert _role(fire) == 0
    assert "role-reviewer" in capsys.readouterr().out
    assert _saved(fire, CHILD)["role"] == "role-reviewer"
    assert json.loads(_record(fire, CHILD).read_text(encoding="utf-8"))["role_id"] == "role-reviewer"
    assert _record(fire, SESSION).read_bytes() == owner


def test_only_a_real_followup_reactivates_the_completed_parent(fire, monkeypatch):
    request = _command(fire, CHILD, "role-reviewer")
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}",
                            "complete", f"--session={SESSION}", "--outcome=passed"]) == 0
    agent = dict(agent_id=AGENT, agent_type="default")
    fire("SubagentStart", **agent)
    before = _record(fire, CHILD).read_bytes()
    fire("UserPromptSubmit", prompt="Continue", **agent)
    fire("UserPromptSubmit", prompt="  ")
    assert "not active" in _refusal(fire, request, **agent)
    monkeypatch.setenv("CODEX_THREAD_ID", AGENT)
    assert _role(fire) == 1
    assert _record(fire, CHILD).read_bytes() == before
    fire("UserPromptSubmit", prompt="Continue with this task")
    owner = _saved(fire)
    assert not owner["open"] and owner["prompted"]
    assert _refusal(fire, request, **agent) is None
    monkeypatch.setenv("CODEX_THREAD_ID", AGENT)
    assert _role(fire) == 0
    assert _saved(fire, CHILD)["role"] == "role-reviewer"
    assert _saved(fire) == owner


def test_followup_cannot_override_closed_pending_or_handed_off_assignments(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    before = _record(fire, CHILD).read_bytes()
    for actor in (SESSION, CHILD):
        folder = fire.data / "codex-sessions" / actor
        path = folder / "state.json"
        original = _saved(fire, actor)
        state = original | {"prompted": True, "open": actor == CHILD}
        path.write_text(json.dumps(state), encoding="utf-8")
        (folder / "ended").touch()
        assert _role(fire) == 1
        (folder / "ended").unlink()
        path.write_text(json.dumps(state | {"local_workflow_pending": {"request": "retry"}}), encoding="utf-8")
        assert _role(fire) == 1
        if actor == SESSION:
            for assignment in ({"worker": CHILD}, {"handoff_source": SESSION}, {"handoff_agent": "rr-tester"}):
                path.write_text(json.dumps(state | assignment), encoding="utf-8")
                assert _role(fire) == 1
        else:
            path.write_text(json.dumps(state | {"open": False}), encoding="utf-8")
            assert _role(fire) == 1
        path.write_text(json.dumps(original), encoding="utf-8")
    _limit(fire, delegated={"role": "role-tester"})
    assert _role(fire) == 1
    assert _record(fire, CHILD).read_bytes() == before


def test_child_cannot_change_another_chat_or_bypass_approval_or_paths(fire):
    request = _command(fire, CHILD, "role-implementer")
    agent = dict(agent_id=AGENT, agent_type="default")
    fire("SubagentStart", **agent)
    assert "Only this chat" in _refusal(fire, request)
    assert _role(fire) == 0
    _limit(fire, assigned_paths=["src/"])
    reason = _refusal(fire, request, **agent)
    assert "wider edit rights" in reason
    phrase = _approval(reason)
    fire("UserPromptSubmit", prompt=phrase, **agent)
    assert _refusal(fire, request, **agent) == reason
    fire("UserPromptSubmit", prompt=phrase)
    assert _refusal(fire, request, **agent) is None
    assert _role(fire, role="role-implementer") == 0
    assert _refusal(fire, _patch("*** Add File: src/a.py", "+x"), **agent) is None
    assert "may edit only" in _refusal(fire, _patch("*** Add File: other.py", "+x"), **agent)


def test_fixed_role_cannot_be_replaced(fire):
    request = _command(fire, CHILD, "role-implementer")
    agent = dict(agent_id=AGENT, agent_type="rr-reviewer")
    fire("SubagentStart", **agent)
    before = _record(fire, CHILD).read_bytes()
    assert "Start a new agent" in _refusal(fire, request, **agent)
    assert _role(fire, role="role-implementer") == 1
    assert _record(fire, CHILD).read_bytes() == before


def test_agent_must_belong_to_the_current_task(fire, monkeypatch):
    fire("UserPromptSubmit", prompt="Implement the login form")
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    before = _record(fire, CHILD).read_bytes()
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}",
                            "new-task", f"--session={SESSION}", "--task=Implement the menu"]) == 0
    monkeypatch.setenv("CODEX_THREAD_ID", AGENT)
    assert _role(fire) == 1
    assert _record(fire, CHILD).read_bytes() == before
    other = "00000000-0000-4000-8000-000000000002"
    fire("SubagentStart", agent_id=other, agent_type="default")
    assert _role(fire, f"{SESSION}-{other}") == 0


def test_an_agent_from_an_earlier_task_cannot_edit_or_request_approval(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    _limit(fire, assigned_paths=["src/"])
    agent = dict(agent_id=AGENT, agent_type="rr-implementer")
    fire("SubagentStart", **agent)
    patch = _patch("*** Add File: src/a.py", "+x")
    assert _refusal(fire, patch, **agent) is None
    assert "may edit only" in _refusal(fire, _patch("*** Add File: other.py", "+x"), **agent)
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}",
                            "new-task", f"--session={SESSION}", "--task=Review the login form"]) == 0
    assert _saved(fire)["role"] == "role-reviewer"
    fire("SubagentStart", **agent)
    assert "Start a fresh worker" in _refusal(fire, {"tool_name": "collaborationsend_message"}, **agent)
    assert _refusal(fire, _shell("git status"), **agent) is None
    for call in (patch, _shell("echo x > src/a.py"), _shell("git status; echo x > other.py"),
                 _shell(""), _shell(" ; "), _shell("git status &&"), _shell("unknown-command"),
                 {"tool_name": "Write", "tool_input": {"file_path": "other.py"}},
                 {"tool_name": "mcp__files__write", "tool_input": {}}):
        assert "Start a fresh worker" in _refusal(fire, call, **agent)
    assert not _saved(fire).get("approvals")
    fire("SubagentStop", **agent)
    assert not _saved(fire, CHILD)["open"]


def test_older_drafts_without_a_parent_task_allow_reads_and_cleanup_only(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    agent = dict(agent_id=AGENT, agent_type="rr-implementer")
    fire("SubagentStart", **agent)
    draft = _saved(fire, CHILD)
    draft.pop("parent_harness_session")
    (fire.data / "codex-sessions" / CHILD / "state.json").write_text(json.dumps(draft), encoding="utf-8")
    fire("SubagentStart", **agent)
    assert _refusal(fire, _shell("git status; git diff"), **agent) is None
    assert "Start a fresh worker" in _refusal(fire, _patch("*** Add File: src/a.py", "+x"), **agent)
    assert "Start a fresh worker" in _refusal(fire, _shell("echo x > src/a.py"), **agent)
    fire("SubagentStop", **agent)
    assert not _saved(fire, CHILD)["open"]


def test_new_path_assignment_is_available_only_to_the_new_task_worker(fire):
    fire("UserPromptSubmit", prompt="Implement the login form")
    _limit(fire, assigned_paths=["src/"])
    fire("SubagentStart", agent_id=AGENT, agent_type="rr-implementer")
    assert codex_hook.main([f"--data-dir={fire.data}", f"--knowledge-dir={ROOT / 'knowledge'}",
                            "new-task", f"--session={SESSION}", "--task=Implement the menu"]) == 0
    path = _record(fire, _saved(fire)["harness_session"])
    path.write_text(json.dumps(json.loads(path.read_bytes()) | {"assigned_paths": ["menu/"]}), encoding="utf-8")
    fire("SubagentStart", agent_id="fresh", agent_type="rr-implementer")
    for folder in ("src", "menu"):
        patch = _patch(f"*** Add File: {folder}/a.py", "+x")
        assert "Start a fresh worker" in _refusal(fire, patch, agent_id=AGENT)
        assert (_refusal(fire, patch, agent_id="fresh") is None) == (folder == "menu")


def test_named_handoff_allows_only_the_current_worker_inside_its_paths(host):
    host.prompt()
    assert host.command("role", "--session", CLAUDE_SESSION, "--role", "role-coordinator")[0] == 0
    code, output = host.command("handoff", "--session", CLAUDE_SESSION, "--outcome", "passed",
                                "--text", "Build it", "--assigned-paths", "src/")
    assert code == 0 and "rr-implementer" in output.out
    host.fire("SubagentStart", agent_type="rr-implementer")
    assert host.adapter().load(CLAUDE_SESSION)["worker"] == CLAUDE_CHILD
    for path, allowed in (("src/a.py", True), ("other.py", False)):
        reply = host.fire("PreToolUse", sample="PreToolUse.subagent", tool_name="Write",
                          tool_input={"file_path": path}, cwd=str(host.project))
        assert (reply == {}) is allowed
    host.fire("SubagentStart", agent_id="other", agent_type="rr-implementer")
    reply = host.fire("PreToolUse", sample="PreToolUse.subagent", agent_id="other", tool_name="Write",
                      tool_input={"file_path": "src/a.py"}, cwd=str(host.project))
    assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_shared_workflow_run_does_not_make_an_old_agent_current(host):
    host.prompt()
    host.fire("SubagentStart", agent_type="general-purpose")
    assert host.command("role", "--session", CLAUDE_CHILD, "--role", "role-reviewer")[0] == 0
    assert host.command("new-task", "--session", CLAUDE_SESSION, "--task", "Implement the menu")[0] == 0
    assert host.session(CLAUDE_CHILD)["workflow_run_id"] == host.session(f"{CLAUDE_SESSION}-task-2")["workflow_run_id"]
    assert host.command("role", "--session", CLAUDE_CHILD, "--role", "role-implementer")[0] == 1
    assert host.session(CLAUDE_CHILD)["role_id"] == "role-reviewer"


def test_unadmitted_or_mismatched_keys_are_refused(fire, monkeypatch):
    fire("UserPromptSubmit", prompt="Implement the login form")
    assert _role(fire) == 1
    fire("SubagentStart", agent_id=AGENT, agent_type="default")
    before = _record(fire, CHILD).read_bytes()
    monkeypatch.setenv("CODEX_THREAD_ID", SESSION)
    assert _role(fire) == 1
    monkeypatch.delenv("CODEX_THREAD_ID")
    path = fire.data / "codex-sessions" / CHILD / "state.json"
    state = _saved(fire, CHILD)
    for change in ({"parent": None}, {"parent": SESSION[:8]}, {"harness_session": SESSION}, {"open": False}):
        path.write_text(json.dumps(state | change), encoding="utf-8")
        assert _role(fire) == 1
    path.write_text(json.dumps(state), encoding="utf-8")
    _limit(fire, completed=True)
    assert _role(fire) == 1
    assert _record(fire, CHILD).read_bytes() == before
