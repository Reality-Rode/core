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
    if "allow " in output.get("permissionDecisionReason", ""):
        return "ask"
    return output.get("permissionDecision", "run")


ORG = "python -m pipeline.session_hook org-edit stage --session chat --request-json -"


@pytest.mark.parametrize("command,expected", [
    ("own handoff --help", "run"),
    ("own share --session=chat --file 'demo file.png'", "run"),
    ("own save-chat --session chat", "run"),
    ("own assign --session=chat --paths=src/", "ask"),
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


def test_refusal_before_approval(adapter, monkeypatch):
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
    saved = Path(capsys.readouterr().out.strip())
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
    adapter.save("chat", {**adapter.load("chat"), "allowed": [code]})
    retry = adapter.command('new-task --task="Build the form" --session=chat')
    assert decision(adapter, retry) == "run"
    assert decision(adapter, retry + "; rm x") == "ask"
    assert decision(adapter, retry.replace("form", "game")) == "ask"


def test_refused_new_task(adapter, monkeypatch):
    monkeypatch.setattr(adapter, "harness", lambda *args: {"ok": False, "error": "No matching team"})
    command = adapter.command("new-task --session chat --task Plan")
    assert decision(adapter, command) == "deny"


def test_records_inside_project_are_refused(adapter, tmp_path):
    adapter.save("chat", {**adapter.load("chat"), "project": str(tmp_path)})
    with pytest.raises(claude_hook.HookError, match="outside the project"):
        adapter.save_chat(argparse.Namespace(session="chat"))
