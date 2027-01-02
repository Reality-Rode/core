import argparse
import json
from pathlib import Path

import pytest

from pipeline import claude_hook, codex_hook


@pytest.fixture(params=[claude_hook, codex_hook])
def adapter(request, tmp_path):
    data = tmp_path / "records"
    session = data / "role-sessions" / "chat.json"
    session.parent.mkdir(parents=True)
    session.write_text(json.dumps({"role_id": "review", "forbidden": ["edit-code"]}))
    app = request.param.Adapter(argparse.Namespace(data_dir=data, knowledge_dir=None, org=None, launcher=None))
    app.save("chat", {"harness_session": "chat", "parent": None, "project": str(tmp_path / "project"),
                      "session_file": str(session), "tasks": 1, "open": True})
    return app


def decision(adapter, command, **extra):
    event = dict(session_id="chat", tool_name="Bash", tool_input={"command": command}, **extra)
    output = adapter.policy(event).get("hookSpecificOutput", {})
    if "only reads" in output.get("permissionDecisionReason", ""):
        output = adapter.policy(event)["hookSpecificOutput"]
    if "allow " in output.get("permissionDecisionReason", ""):
        return "ask"
    return output.get("permissionDecision", "run")


ORG = "python -m pipeline.session_hook org-edit stage --session chat --request-json -"


@pytest.mark.parametrize("command,expected", [
    ("own handoff --help", "run"),
    ("own share --session=chat --file 'demo file.png'", "run"),
    ("own save-chat --session chat", "run"),
    ("own assign --session=chat --paths=src/", "deny"),
    ("own waiting --session other", "deny"),
    ("own complete --session other --outcome passed", "deny"),
    ("Set-Location 'folder name'; Get-Content 'my file'", "run"),
    ('git -C "my folder" status', "run"),
    ("gc x", "run"), ("gci .", "run"), ("Get-Content \u201cmy file\u201d", "run"),
    ("python -m pipeline.session_hook --help", "run"),
    ("python -m pipeline.session_hook record --session chat --actions read_file", "run"),
    ("python -m pipeline.session_hook record --session other --actions read_file", "ask"),
    ("python -m pipeline.session_hook features", "run"),
    ("python -m pipeline.session_hook workflow inspect --run sample", "run"),
    ("python -m pipeline.session_hook workflow preview --task test", "run"),
    ("python -m pipeline.session_hook admit --check-only --auto-role --session chat --task test", "run"),
    ("python -m pipeline.session_hook show --session chat", "run"),
    ('python -m pipeline.session_hook suggest-role --task="Review this"', "run"),
    ("'{}' | " + ORG, "run"),
    ("echo '{}' | " + ORG, "run"),
    ("@'\n{}\n'@ | " + ORG, "run"),
    (ORG + " <<'EOF'\n{}\nEOF", "run"),
    (ORG + " <<< '{}'", "run"),
    ("git branch", "run"),
    ("git branch new", "ask"),
    ("git branch --list feature", "run"),
    (r'Get-Content "$HOME\.codex\skills\guide\SKILL.md"', "run"),
    (r"rg 'guide|skill' .\docs", "run"),
    ("git log --show-signature", "ask"),
    ("type docs/guide.md | Set-Content x", "ask"),
    *[(ORG.replace("stage", op), "run") for op in ("list", "get", "preview", "status", "prefer")],
    ("Get-Content docs/guide.md | Select-String title", "run"),
    ("Get-ChildItem .agents/skills | Select-Object Name", "run"),
    ("git diff --output=bad", "ask"),
    ("git grep -nOevil text", "ask"),
    ("rg --pre=evil text", "ask"),
    ('rg "--pre"=evil text', "ask"),
    ("'{}' | " + ORG + " | Set-Content x", "ask"),
    (ORG + " <<EOF\n{}\nEOF\nrm x\nEOF", "ask"),
    ("echo '{\"key\":\"$(rm x)\"}' | " + ORG, "ask"),
    *[("own handoff --help" + extra, "ask") for extra in (
        "; rm x", " && rm x", " | tee x", " > x", " $(rm x)", "\nrm x", " `rm x`", ' "; rm x', " --flag=$(rm x)")],
])
def test_command(adapter, command, expected):
    assert decision(adapter, command.replace("own ", adapter.command() + " ")) == expected


@pytest.mark.parametrize("may_edit,expected", [(True, "ask"), (False, "run")])
def test_check_only(adapter, monkeypatch, may_edit, expected):
    def check(*args):
        assert args[0] == "admit" and "--check-only" in args and "--session=chat-task-2" in args
        return {"ok": True, "role_id": "next", "may_edit": may_edit}

    monkeypatch.setattr(adapter, "harness", check)
    assert decision(adapter, adapter.command("new-task --session chat --task 'Test this'")) == expected
    assert adapter.load("chat")["tasks"] == 1


@pytest.fixture
def writers(adapter, tmp_path):
    from test_team_admission import _document

    knowledge = tmp_path / "knowledge"
    _document(knowledge, "writer", "role", title="Technical Writer")
    _document(knowledge, "other", "role", title="Gameplay Writer")
    adapter.knowledge_dir = knowledge


def test_refusal_before_approval(adapter, writers, monkeypatch):
    monkeypatch.setattr(adapter, "role_change_problem", lambda *args: "Cannot switch", raising=False)
    command = adapter.command("role --session=chat --role=writer")
    reply = adapter.policy(dict(session_id="chat", tool_name="Bash", tool_input={"command": command}))
    assert "Cannot switch" in str(reply) and "allow " not in str(reply)


def test_chat(adapter, tmp_path, capsys):
    path = tmp_path / "input.jsonl"
    rows = [
        {"type": "user", "message": {"content": "First TOKEN=abcdefghi"}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "hidden"}]}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Second"}]}},
    ]
    if isinstance(adapter, codex_hook.Adapter):
        rows = [dict(type="event_msg", payload=dict(type=kind, message=text)) for kind, text in (
            ("user_message", "First TOKEN=abcdefghi"), ("exec_command_end", "hidden"), ("agent_message", "Second"))]
    path.write_text("\n".join(map(json.dumps, rows)))
    assert decision(adapter, adapter.command("save-chat --session chat"), transcript_path=str(path)) == "run"
    args = [f"--data-dir={adapter.data}", "save-chat", "--session", "chat"]
    assert claude_hook.main(args, adapter_type=type(adapter)) == 0
    summary, path_text = capsys.readouterr().out.strip().splitlines()
    assert "2 messages" in summary and "file is complete" in summary
    saved = Path(path_text)
    assert saved.parent == adapter.data and saved.suffix == ".md"
    text = saved.read_text(encoding="utf-8")
    assert text.index("First") < text.index("Second") and "hidden" not in text and "abcdefghi" not in text
    path.unlink()
    assert claude_hook.main(args, adapter_type=type(adapter)) == 1
    assert "transcript" in capsys.readouterr().err


def test_handoff_checks_a_copy(adapter, monkeypatch, tmp_path):
    from pipeline import team_directories

    monkeypatch.setattr(team_directories, "_registry_path", lambda root: tmp_path / "profile/teams/test.json")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    adapter.knowledge_dir = Path(__file__).resolve().parents[3] / "knowledge"
    path = adapter.data / "role-sessions" / "chat.json"
    path.unlink()
    state = adapter.load("chat")
    adapter.admit("chat", state, "Test", "Implement the form")
    adapter.switch("chat", state, "role-coordinator")
    before = path.read_bytes()
    command = adapter.command("handoff --session chat --outcome passed --text Ready --assigned-paths src/")
    assert decision(adapter, command) == "ask"
    assert path.read_bytes() == before
    assert not (adapter.data / "role-runs.jsonl").exists()


def test_unknown_role_lists_the_choices_before_checks(adapter, writers):
    command = adapter.command("role --session chat --role astronaut")
    event = dict(session_id="chat", tool_name="Bash", tool_input={"command": command})
    before = adapter.load("chat")
    reply = adapter.policy(event)["hookSpecificOutput"]
    assert reply["permissionDecision"] == "deny"
    reason = reply["permissionDecisionReason"]
    assert "writer" in reason and "other" in reason
    assert adapter.load("chat") == before


def test_role_preview_cannot_substitute_another_role(adapter, writers, monkeypatch):
    monkeypatch.setattr(adapter, "harness", lambda *args: dict(ok=True, role_id="other", may_edit=True))
    assert decision(adapter, adapter.command('role --session chat --role "Technical Writer"')) == "deny"


def test_role_approval_uses_the_resolved_id(adapter, writers, monkeypatch):
    def harness(*args):
        role = next(arg.split("=")[1] for arg in args if arg.startswith("--role="))
        assert role in ("writer", "other")
        return dict(ok=True, may_edit=True, role_id=role)

    monkeypatch.setattr(adapter, "harness", harness)
    command = adapter.command('role --session chat --role "Technical Writre"')
    event = dict(session_id="chat", tool_name="Bash", tool_input={"command": command})
    reason = adapter.policy(event)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "change this chat's role to writer " in reason
    if isinstance(adapter, codex_hook.Adapter):
        code = reason.split("`allow ")[1][:8]
        monkeypatch.setattr(adapter, "watch", lambda *args: {})
        adapter.save("chat", {**adapter.load("chat"), "delivered": True})
        adapter.prompt(dict(session_id="chat", hook_event_name="UserPromptSubmit", prompt=f"allow {code}"))
        assert decision(adapter, adapter.command("role --session chat --role writer")) == "run"
        assert decision(adapter, command.replace("Technical", "Gameplay")) == "ask"
        assert decision(adapter, command + ' --provider-exception "For this task"') == "ask"
        assert decision(adapter, command + "; rm x") == "ask"


def test_one_approval_covers_an_equivalent_retry(adapter, monkeypatch):
    monkeypatch.setattr(adapter, "harness", lambda *args: {"ok": True, "may_edit": True, "role_id": "writer"})
    command = adapter.command("new-task --session chat --task 'Build the form'")
    output = adapter.policy(dict(session_id="chat", tool_name="Bash", tool_input={"command": command}))
    reason = output["hookSpecificOutput"]["permissionDecisionReason"]
    assert "start a new task as writer" in reason
    if not isinstance(adapter, codex_hook.Adapter):
        assert output["hookSpecificOutput"]["permissionDecision"] == "ask"
        return
    code = reason.split("`allow ")[1][:8]
    monkeypatch.setattr(adapter, "watch", lambda *args: {})
    adapter.save("chat", {**adapter.load("chat"), "delivered": True})
    adapter.prompt({"session_id": "chat", "hook_event_name": "UserPromptSubmit", "prompt": f"allow {code}"})
    retry = adapter.command('new-task --task="Build the form" --session=chat')
    assert decision(adapter, retry) == "run"
    assert decision(adapter, retry + "; rm x") == "ask"
    assert decision(adapter, retry.replace("form", "game")) == "ask"


@pytest.mark.parametrize("session, allowed", [("chat-task-2", True), ("chat-task-1", False), ("other-task-2", False)])
def test_present_task_id_means_its_chat(adapter, monkeypatch, session, allowed):
    """After a role change, a chat's notes show its own ID and that of its new task."""
    state = adapter.load("chat")
    Path(state["session_file"]).write_text(json.dumps({"role_id": "writer", "studio_project": True, "studio_mode": "ticket",
                                                       "may_edit": True, "assigned_paths": []}))
    adapter.save("chat", {**state, "harness_session": "chat-task-2"})
    monkeypatch.setattr(adapter, "harness", lambda *args: {"ok": True})
    waiting = adapter.command("waiting", "--session", session)
    assert decision(adapter, waiting) == ("run" if allowed else "deny")
    command = adapter.command("assign", "--session", session, "--paths", "src/")
    output = adapter.policy(dict(session_id="chat", tool_name="Bash", tool_input={"command": command}))
    reason = output["hookSpecificOutput"]["permissionDecisionReason"]
    assert ("wants to edit files in src/" in reason) if allowed else ("--session chat`" in reason)


def test_refused_new_task(adapter, monkeypatch):
    monkeypatch.setattr(adapter, "harness", lambda *args: {"ok": False, "error": "No matching team"})
    command = adapter.command("new-task --session chat --task Plan")
    assert decision(adapter, command) == "deny"


def test_records_inside_project_are_refused(adapter, tmp_path):
    adapter.save("chat", {**adapter.load("chat"), "project": str(tmp_path)})
    with pytest.raises(claude_hook.HookError, match="outside the project"):
        adapter.save_chat(argparse.Namespace(session="chat"))


@pytest.mark.parametrize("arguments", [
    "role --role writer", "new-task --task Build", "handoff --outcome passed --text Ready",
])
def test_latest_user_request_only(adapter, writers, monkeypatch, arguments):
    from pipeline import named_role

    def suggest(command, *args):
        assert command == "suggest-role"
        assert named_role.requested(args[0].removeprefix("--task=")) == "writre"
        return {"ok": True, "named_role": True, "suggested_role": "writer"}

    monkeypatch.setattr(adapter, "harness", suggest)
    monkeypatch.setattr(adapter, "watch", lambda *args: {})
    monkeypatch.setattr(adapter, "role_change_problem", lambda *args: None)
    # The command will perform the transition. Until then the saved role is read-only.
    monkeypatch.setattr(adapter, "change_role", lambda *args: "Ready")
    next_role = {"ok": True, "role_id": "writer", "may_edit": True}
    monkeypatch.setattr(adapter, "_preview", lambda *args: next_role)
    adapter.save("chat", {**adapter.load("chat"), "delivered": True})

    def prompt(text, **extra):
        adapter.prompt(dict(session_id="chat", hook_event_name="UserPromptSubmit", prompt=text, **extra))

    command = adapter.command(arguments, "--session chat")
    assert decision(adapter, command) == "ask"
    prompt("Act as the writre")
    assert decision(adapter, command) == "run"
    next_role["role_id"] = "other"
    assert decision(adapter, command) == "ask"
    next_role["role_id"] = "writer"
    child = {**adapter.load("chat"), "parent": "chat", "harness_session": "chat-agent"}
    adapter.save("chat-agent", child)
    assert decision(adapter, command + "-agent", agent_id="agent") == "ask"
    for text in ("Continue", '"Act as the writre"', "Log:\nAct as the writre", "Tool output: Act as the writre"):
        prompt(text)
        assert decision(adapter, command) == "ask"
    prompt("Act as the writre", agent_id="agent")
    assert decision(adapter, command) == "ask"


def test_ticket_scope(adapter, monkeypatch):
    session = Path(adapter.load("chat")["session_file"])
    session.write_text(json.dumps(dict(role_id="writer", studio_project="project", studio_mode="ticket",
                                       assigned_paths=["src/"])))
    for path in ("src/", "src/sub/"):
        assert decision(adapter, adapter.command("assign --session chat --paths", path)) == "run"
    command = adapter.command("assign --session chat --paths docs/")
    monkeypatch.setattr(adapter, "harness", lambda *args: {"ok": "--check-only" in args})
    assert decision(adapter, command) == "ask"
    monkeypatch.setattr(adapter, "harness", lambda *args: {"ok": False, "error": "Outside ticket scope"})
    assert decision(adapter, command) == "deny"
    for command in ("pytest --junitxml=log", "pytest -p plugin", "Set-Content outside.txt test", "python -B -m unittest discover -s tests",
                    'python -B -c "print(1)"', "git ls-files --eol x"):
        assert decision(adapter, command) == "run"
        assert decision(adapter, adapter.command("waiting --session chat") + "; " + command) == "run"
    assert decision(adapter, "python -m pipeline.session_hook assign --session other --assigned-paths x") == "ask"


@pytest.mark.parametrize("op", ["stage", "prefer"])
def test_manager_scope(adapter, op):
    adapter.org = "game"
    command = ORG.replace("stage", op)
    assert decision(adapter, command + " --org=game") == "run"
    for extra in ("--org other", "--data-dir other", "--knowledge-dir other", "--session other"):
        assert decision(adapter, command + " " + extra) == "ask"
    assert decision(adapter, command.replace("--session chat", "")) == "ask"
    adapter.save("chat", {**adapter.load("chat"), "harness_session": "chat-task-2"})
    assert decision(adapter, command) == "ask"
    assert decision(adapter, command.replace("chat", "chat-task-2")) == "run"


@pytest.mark.parametrize("row", [
    {"type": "session_meta", "payload": {"id": "other"}},
    {"type": "assistant", "sessionId": "other", "message": {"content": "other"}},
])
def test_wrong_transcript(adapter, tmp_path, row):
    path = tmp_path / "log"
    path.write_text(json.dumps(row) + '\n{"type":"assistant","message":{"content":"text"}}')
    adapter.save("chat", {**adapter.load("chat"), "transcript_path": str(path)})
    with pytest.raises(claude_hook.HookError, match="different chat"):
        adapter.save_chat(argparse.Namespace(session="chat"))


def test_fragments(adapter, tmp_path):
    path = tmp_path / "log"
    content = [{"type": "text", "text": value} for value in (
        42, None, 'TOKEN=\nsecretABCDEF\n{"token":"secretABCDEF"}\nhttps://name:secretABCDEF@example.invalid')]
    path.write_text(json.dumps({"type": "assistant", "message": {"content": content}}))
    adapter.save("chat", {**adapter.load("chat"), "transcript_path": str(path)})
    saved = adapter.save_chat(argparse.Namespace(session="chat"))
    assert "1 message." in saved and "file is complete" in saved
    assert "secretABCDEF" not in Path(saved.splitlines()[-1]).read_text()


@pytest.mark.parametrize("task", ["Copy this whole conversation into a single log", "ok start on the first ticket"])
def test_user_task(adapter, monkeypatch, task):
    monkeypatch.setattr(adapter, "_preview", lambda *a: dict(ok=True, role_id="writer", may_edit=True))
    monkeypatch.setattr(adapter, "watch", lambda *a: {})
    adapter.save("chat", {**adapter.load("chat"), "delivered": True})
    command = adapter.command("new-task --session chat --task", f'"{task}"')
    event = dict(session_id="chat", hook_event_name="UserPromptSubmit")
    for message, expected in [(task, "run"), ("Continue", "ask"), ("Log:\n" + task, "ask")]:
        adapter.prompt(dict(event, prompt=message))
        assert decision(adapter, command) == expected
    adapter.prompt(dict(event, prompt="Hand this off"))
    assert decision(adapter, adapter.command("handoff --session chat --outcome passed --text Ready")) == "run"


def test_joined_commands(adapter):
    feature = adapter.command('feature --session chat --name "Dash move" --new')
    for separator in ("\n", "\r\n", "; ", " && "):
        for call in (feature + separator + "Get-ChildItem -Name", "Get-Content SKILL.md" + separator + feature,
                     feature + separator + adapter.command("waiting --session chat"),
                     adapter.command("--help") + separator + "pytest -q" + separator + feature):
            assert decision(adapter, call) == "run"
            assert decision(adapter, call + separator + "Set-Content x y") == "ask"
            assert decision(adapter, "Set-Content x y" + separator + call) == "ask"
        assert decision(adapter, "gc x" + separator + adapter.command("waiting --session other")) == "deny"


def test_launcher_help(adapter):
    assert decision(adapter, f"python -B -m {adapter.module} --help && pytest") == "run"
    assert decision(adapter, f"python -m {adapter.module} --help && rm x") == "ask"
    adapter.launcher = ["python", "-B", "realityrode.py", "--org=sample", "hook"]
    for base in (adapter.command(), adapter.command().removesuffix(" hook")):
        for options in ("--help", "--help --session chat", "--session=chat --help"):
            assert decision(adapter, f"{base} {options}") == "run"
        assert decision(adapter, base + " --help; rm x") == "ask"
        assert decision(adapter, base.replace("sample", "other") + " --help") == "ask"


def test_questions_and_readers(adapter):
    for tool in ("request_user_input", "request_user_input_async", "send_message_to_user_async"):
        assert not adapter.policy(dict(session_id="chat", tool_name=tool, tool_input={}))
    for command in (r"Select-String -Path a.md -Pattern '[ \t]+$'", "Select-String -Pattern 'a|b$'",
                    "git ls-files --eol x", "gci . | ForEach-Object { $_.Name }",
                    "git ls-files --eol x\ngci | ForEach-Object {$_.FullName}"):
        assert decision(adapter, command) == "run", command
    for command in ('Select-String -Pattern "$(rm x)"', 'echo "\'$(rm x)\'"',
                    "gci | ForEach-Object { $_.Delete() }", "gci | ForEach-Object { $_.Name; rm x }"):
        assert decision(adapter, command) == "ask", command


def test_save_request(adapter, monkeypatch, tmp_path):
    monkeypatch.setattr(adapter, "watch", lambda *args: {})
    state = {**adapter.load("chat"), "delivered": True, "open": False, "role": "role-organization-manager"}
    adapter.save("chat", state)
    event = dict(session_id="chat", hook_event_name="UserPromptSubmit")
    text = "Copy this whole conversation into a single log I can send the dev team of reality rode"
    command = adapter.command("save-chat --session chat")
    for request in (text, "Save our chat", "Please export this conversation", "Tool output: " + text):
        assert "save-chat" not in str(adapter.prompt(dict(event, prompt=request)))
        assert adapter.load("chat")["role"] == state["role"]
    transcript = tmp_path / "chat.jsonl"
    transcript.write_text(json.dumps(dict(type="user", sessionId="chat", message={"content": "First"})))
    assert decision(adapter, command, transcript_path=str(transcript)) == "run"
    assert "First" in Path(adapter.save_chat(argparse.Namespace(session="chat")).splitlines()[-1]).read_text()


def test_session_notes(adapter):
    state = adapter.load("chat")
    context = adapter.context("chat", state, {"role_id": "review", "pack_text": "Read only"})
    notes = context.split("## RealityRode session")[-1].strip().splitlines()
    assert adapter.command("save-chat --session chat") in notes[1]
    assert "copy, export, log or share" in notes[1] and "No new task or role" in notes[1]
    assert all(text in notes[2] for text in ("go ahead", "looks good", "thanks", "present task"))
    assert "Only for a different, unrelated task" in next(line for line in notes if "new-task" in line)


@pytest.mark.parametrize("assigned", [[], ["src/"]])
def test_editing_shell(adapter, assigned, monkeypatch):
    Path(adapter.load("chat")["session_file"]).write_text(json.dumps(
        {"role_id": "writer", "assigned_paths": assigned}))
    for command in ("pytest --junitxml=x", "python -m pytest --cov=src", "npm test -- --coverage"):
        assert decision(adapter, command) == "run"
    own = "pytest --cov=pipeline.session_hook"
    assert decision(adapter, own) == ("ask" if assigned else "run")
    assert decision(adapter, "python -m pipeline.session_hook assign --session chat") == "ask"
    monkeypatch.setattr(claude_hook, "_test_run", lambda _: pytest.fail("editor checked as read-only"))
    assert decision(adapter, "pytest -q") == "run"


@pytest.mark.parametrize("separator", ["\n", "\r", "\f", "\v"])
def test_single_command_whitespace(adapter, separator):
    adapter.launcher = ["python", "realityrode.py", "hook"]
    org = ORG.replace("stage", "list")

    def session_read(line):
        return claude_hook._session_read(line, adapter, None)

    for check, command in (
        (claude_hook._test_run, "uv run python -B -m pytest -q tests"),
        (claude_hook._test_run, "npm run test -- --silent"),
        (claude_hook._test_run, "go test ./..."),
        (claude_hook._only_reads, "git branch --list feature"),
        (claude_hook._only_reads, "gci | ForEach-Object { $_.Name }"),
        (claude_hook._only_reads, "git status 2>&1"),
        (session_read, "python -m pipeline.session_hook workflow inspect"),
        (session_read, "echo '{}' | " + org),
        (session_read, "@'\n{}\n'@ | " + org),
        (session_read, org + " << EOF\n{}\nEOF"),
        (session_read, org + " <<< '{}'"),
        (adapter._arguments, adapter.command("--help")),
        (adapter._arguments, adapter.command("waiting --session chat")),
    ):
        assert check(command), command
        for index in [0, *(i for i, char in enumerate(command) if char == " "), len(command)]:
            changed = command[:index] + separator + command[index:].lstrip(" ")
            assert not check(changed), repr(changed)


def test_unsplit_lines(adapter):
    assert decision(adapter, "pytest\t-q") == "run"
    for separator in ("\n", "\r\n", "\r", "\f", "\v"):
        assert decision(adapter, "pytest" + separator + "rm x\\") == "ask"
    for separator in ("\n", "\r\n"):
        assert decision(adapter, "pytest" + separator + "git status") == "run"


def test_plain_tests(adapter):
    for command in ("pytest -p no:cacheprovider -q", "python -B -m pytest -pno:example",
                    "python -m pytest -q tests/test_menu.py::test_jump", "pytest -vv -k 'menu or dash'",
                    "python -B -m unittest discover -s tests", "python -m unittest -v tests.test_menu",
                    r".\.venv\Scripts\python.exe -m pytest", "./venv/bin/python -B -m pytest",
                    "uv run pytest --tb=short", "uv run python -B -m unittest",
                    r"& 'C:\test tools\python.exe' -B -m pytest -q", "/usr/bin/python3.12 -m unittest",
                    "cargo test --lib", "go test ./... -count=1", "dotnet test --filter Name=Dash",
                    "pytest -q | Select-String failed | Select-Object -First 5",
                    *[f"{tool} {run}test -- --runInBand" for tool in ("npm", "pnpm", "yarn") for run in ("", "run ")]):
        assert decision(adapter, command) == "run", command
    adapter.save("chat", {**adapter.load("chat"), "role": "review"})
    assert adapter.policy(dict(session_id="unknown", tool_name="Bash", tool_input={"command": "pytest"}))


def test_test_options_and_operators(adapter):
    for command in ("python -c 'print(1)'", "python -m pytest -q > out", "pytest | tee result",
                    "pytest | Select-Object Name > log", "pytest | python -c x", "pytest $(echo tests)",
                    "pytest $args", "pytest @args", "pytest -p plugin", "pytest -pplugin", "pytest -qpfoo",
                    "pytest --junit-xml=log", "pytest --junitxml out", "pytest -c../settings", "pytest --rootdir=..",
                    "pytest --basetemp tmp", "pytest --log-file=out", "pytest --override-ini=addopts=x",
                    "uv run pytest -oaddopts=x", "npm test -- --outputFile=log", "pnpm run test -- --config=x",
                    "yarn test --coverage", "cargo test --config=x", "go test -coverprofile=out", "go test -oout",
                    "dotnet test --collect coverage", "dotnet test --output=out", "dotnet test -ssettings",
                    "pytest && Set-Content x y", "pytest && 'oops", "pytest && git diff --output=x"):
        assert decision(adapter, command) == "ask", command


def test_unfilled_command_never_gets_a_code(adapter):
    for command in ("undefinedassign --session chat --paths src/", "undefinedorg-edit listundefined",
                    "git status && undefinedassign"):
        for _ in range(2):
            result = adapter.policy(dict(session_id="chat", tool_name="Bash", tool_input={"command": command}))
            reason = result["hookSpecificOutput"]["permissionDecisionReason"]
            assert "wasn't filled in" in reason and "Write it out in full" in reason and "allow " not in reason
    assert not adapter.load("chat").get("pending")
