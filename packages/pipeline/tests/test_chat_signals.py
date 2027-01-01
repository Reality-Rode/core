"""Chat names and waits: what the hooks save, when they clear it and what the board shows."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import pytest

from pipeline import chat_signals, claude_hook, codex_hook, grok_hook, opencode_hook, project_board, session_hook, showcase
from pipeline.org_context import resolve_org
from pipeline.session_management import session_file_lock
from test_claude_hook import AGENT, ROOT, SESSION, Host, context
from test_project_board import _git, _repository
from test_showcase import png_header

LAUNCHER = ROOT / "integrations" / "claude-code" / "realityrode.py"
ELSEWHERE = "ref: refs/heads/other-work"


class Chat(Host):
    def __init__(self, tmp_path, monkeypatch, capsys):
        super().__init__(tmp_path, monkeypatch, capsys)
        self.root = tmp_path
        (tmp_path / "knowledge").mkdir()

    def signal(self, started=None, session=SESSION, **event):
        """Run the signal hook. By default nothing was answered since its process started."""
        self.monkeypatch.setattr(chat_signals, "_STARTED", time.time() + 1 if started is None else started)
        self.monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps({"session_id": session, **event}).encode())))
        self.capsys.readouterr()
        assert chat_signals.main([f"--data-dir={self.data}", "signal"]) == 0
        assert self.capsys.readouterr().out == ""

    def notice(self, kind, **options):
        self.signal(hook_event_name="Notification", notification_type=kind, message="PRIVATE", **options)

    def ask(self, tool="AskUserQuestion", **options):
        self.signal(hook_event_name="PreToolUse", tool_name=tool, tool_input={"questions": ["PRIVATE"]}, **options)

    def tool(self, tool="Read", **changes):
        return self.fire("PostToolUse", tool_name=tool, tool_use_id=str(time.time_ns()), **{"tool_input": {}, **changes})

    def wait(self):
        files = [path for path in (self.data / "waiting").glob("*")]
        assert len(files) <= 1
        return json.loads(files[0].read_text(encoding="utf-8")) if files else None

    def reason(self):
        return (self.wait() or {}).get("reason")

    def names(self, session=SESSION):
        path = self.data / "chat-names" / f"{chat_signals.entry_name(session)}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def board(self, kind="needs"):
        return project_board.Board(resolve_org(self.root, "default")).reply({"kind": kind})


@pytest.fixture
def chat(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 600)
    return Chat(tmp_path, monkeypatch, capsys)


# Waits


@pytest.mark.parametrize("kind, reason", [
    ("permission_prompt", "permission"), ("elicitation_dialog", "form"), ("elicitation_url_dialog", "form"),
    ("idle_prompt", "idle"), ("auth_success", None)])
def test_each_notice_saves_only_its_reason(chat, kind, reason):
    chat.prompt()
    before = time.time()
    chat.notice(kind)
    wait = chat.wait()
    if reason is None:
        assert wait is None
        return
    assert before <= wait.pop("at") <= time.time()
    assert wait == {"schema": 1, "session": SESSION, "app": "claude-code", "reason": reason}
    [file] = (chat.data / "waiting").iterdir()
    assert file.name == hashlib.sha256(SESSION.encode()).hexdigest()[:32] + ".json"


@pytest.mark.parametrize("tool", ["AskUserQuestion", "ExitPlanMode"])
def test_a_question_outlasts_its_own_permission_notice_and_the_reply(chat, tool):
    chat.prompt()
    chat.ask(tool)
    first = chat.wait()
    assert first["reason"] == "question" and "PRIVATE" not in json.dumps(first)
    chat.notice("permission_prompt")
    chat.notice("idle_prompt")
    chat.ask(tool)
    chat.fire("Stop")
    assert chat.wait() == first
    chat.tool(tool)
    assert chat.wait() is None


def test_a_repeated_notice_keeps_the_first_time_and_idle_never_replaces_a_prompt(chat):
    chat.prompt()
    chat.notice("permission_prompt")
    first = chat.wait()
    chat.notice("permission_prompt")
    chat.notice("idle_prompt")
    assert chat.wait() == first


@pytest.mark.parametrize("event", ["PostToolUse", "PostToolUseFailure"])
@pytest.mark.parametrize("agent", [False, True])
def test_a_tool_result_ends_prompts_and_only_the_chats_own_ends_the_rest(chat, event, agent):
    chat.prompt()
    chat.fire("SubagentStart")
    actor = {"agent_id": AGENT} if agent else {}

    def result():
        chat.fire(event, tool_name="Read", tool_use_id=str(time.time_ns()), tool_input={}, **actor)

    for kind in ("permission_prompt", "elicitation_dialog"):
        chat.notice(kind)
        result()
        assert chat.wait() is None
    for show in (chat.ask, lambda: chat.notice("idle_prompt"), lambda: chat.fire("Stop")):
        show()
        shown = chat.reason()
        result()
        assert shown and chat.reason() == (shown if agent else None)
        chat.tool()


def test_an_agents_own_question_ends_with_its_answer(chat):
    chat.prompt()
    chat.ask("ExitPlanMode", agent_id=AGENT)
    chat.tool("ExitPlanMode", agent_id=AGENT)
    assert chat.wait() is None


@pytest.mark.parametrize("kind, left", [("elicitation_dialog", None), ("permission_prompt", "permission")])
@pytest.mark.parametrize("answer", ["elicitation_complete", "elicitation_response"])
def test_an_answered_form_ends_only_a_form(chat, answer, kind, left):
    chat.prompt()
    chat.notice(kind)
    chat.notice(answer)
    assert chat.reason() == left


def test_a_denied_prompt_stays_until_the_next_message(chat):
    chat.prompt()
    chat.notice("permission_prompt")
    chat.fire("UserPromptSubmit", sample="UserPromptSubmit.agent-finished")
    assert chat.reason() == "permission"
    chat.prompt("Do it another way")
    assert chat.wait() is None


@pytest.mark.parametrize("show", [lambda chat: chat.notice("permission_prompt"), lambda chat: chat.ask(),
                                  lambda chat: chat.fire("Stop")])
def test_the_end_of_the_chat_ends_every_wait(chat, show):
    chat.prompt()
    show(chat)
    assert chat.wait()
    chat.fire("SessionEnd")
    assert chat.wait() is None


def test_the_end_of_a_reply_may_be_a_wait_until_the_task_is_finished(chat):
    chat.prompt()
    chat.notice("permission_prompt")
    chat.fire("Stop")
    first = chat.wait()
    assert first["reason"] == "turn_ended"
    chat.fire("Stop")
    assert chat.wait() == first
    assert chat.command("complete", "--session", SESSION, "--outcome", "passed")[0] == 0
    assert chat.wait() is None
    chat.fire("Stop")
    chat.notice("idle_prompt")
    assert chat.wait() is None, "a finished task waits for nothing"
    chat.command("new-task", "--session", SESSION, "--task", "Another task")
    chat.fire("Stop")
    assert chat.wait()["session"] == f"{SESSION}-task-2"


def test_an_agents_open_prompt_outlasts_the_chats_reply(chat):
    chat.prompt()
    chat.fire("SubagentStart")
    chat.notice("permission_prompt")
    chat.fire("Stop")
    assert chat.reason() == "permission"
    chat.fire("SubagentStop")
    chat.fire("Stop")
    assert chat.reason() == "turn_ended"


def test_an_agents_end_is_not_the_chats(chat):
    chat.prompt()
    chat.fire("SubagentStart")
    chat.fire("SubagentStop")
    assert chat.wait() is None


@pytest.mark.parametrize("answer, kind, kept", [
    (lambda chat: chat.tool(), "permission_prompt", False), (lambda chat: chat.prompt("Go on"), "idle_prompt", False),
    (lambda chat: chat.tool(agent_id=AGENT), "permission_prompt", False),
    (lambda chat: chat.tool(agent_id=AGENT), "idle_prompt", True)])
def test_an_answer_that_overtakes_the_notice_wins(chat, answer, kind, kept):
    chat.prompt()
    chat.fire("SubagentStart")
    started = time.time() - 1
    os.utime(chat.data / "claude-sessions" / SESSION / "answered", (started - 5,) * 2)
    answer(chat)
    chat.notice(kind, started=started)
    assert (chat.wait() is not None) is kept
    chat.notice(kind, started=time.time() + 1)
    assert chat.wait() is not None


def test_chats_without_a_draft_and_experiments_are_left_out(chat):
    chat.notice("permission_prompt")
    chat.ask()
    assert not (chat.data / "waiting").exists()
    chat.prompt()
    path = chat.data / "role-sessions" / f"{SESSION}.json"
    path.write_text(json.dumps({**chat.session(), "experiment_id": "blind"}), encoding="utf-8")
    chat.notice("permission_prompt")
    chat.ask()
    chat.fire("Stop", session_title="A title")
    chat.prompt("Go on", session_title="A title")
    assert chat.command("waiting", "--session", SESSION, "--name", "a-name")[0] == 1
    assert "not saved" in chat.command("complete", "--session", SESSION, "--outcome", "passed", "--name", "a-name")[1].out
    assert chat.wait() is None and chat.names() is None


def test_old_waits_are_removed(chat):
    chat.prompt()
    chat.notice("permission_prompt")
    old = chat.data / "waiting" / f"{'0' * 32}.json"
    old.write_text("{}")
    os.utime(old, (time.time() - 8 * 24 * 3600,) * 2)
    chat.fire("Stop")
    assert not old.exists() and chat.wait()


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b"[" * 4000, b'{"reason": 5}', b"\xff",
                                     *(b'{"schema":1,"session":"a","app":"other","reason":"question","at":%s}' % at
                                       for at in (b"0", b"-1", b"1e300", b"1" + b"0" * 400, b"NaN", b"Infinity", b"true"))])
def test_a_damaged_wait_is_replaced_or_cleared(chat, content):
    chat.prompt()
    chat.notice("permission_prompt")
    [file] = (chat.data / "waiting").iterdir()
    file.write_bytes(content)
    assert chat.board()["unavailable"] == ["chats"]
    chat.notice("permission_prompt")
    assert chat.reason() == "permission"
    file.write_bytes(content)
    chat.prompt("Go on")
    assert chat.wait() is None


def _link(path, target):
    path.parent.mkdir(exist_ok=True)
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(target)], check=True, capture_output=True)
    else:
        path.symlink_to(target, target_is_directory=True)


def test_a_linked_folder_is_never_written_to(chat, tmp_path):
    chat.prompt()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for name in ("waiting", "chat-names"):
        _link(chat.data / name, elsewhere)
    assert chat.fire("Stop", session_title="A title") == {}
    with pytest.raises(OSError):
        chat.notice("permission_prompt")
    assert list(elsewhere.iterdir()) == []


# Commands


def test_the_waiting_command_records_a_question_and_its_own_result_keeps_it(chat):
    chat.prompt()
    code, output = chat.command("waiting", "--session", SESSION, "--name", "fix-login-page")
    assert code == 0 and "waits for the user" in output.out
    command = chat.adapter().command("waiting", f"--session {SESSION}")
    chat.tool("Bash", tool_input={"command": command})
    chat.fire("Stop")
    assert chat.reason() == "question" and chat.names()["name"] == "Fix login page"
    assert chat.command("waiting", "--session", "unknown")[0] == 1
    for around in ("{} 2>&1", "{} && echo ok", "cd src; & {}"):
        chat.tool("Bash", tool_input={"command": around.format(command)})
        assert chat.reason() == "question"
    chat.tool("Bash", tool_input={"command": f"echo waiting; ls --session {SESSION}"})
    assert chat.wait() is None


@pytest.mark.parametrize("later", [["complete", "--outcome", "passed"], ["role", "--role", "role-tester"]])
def test_a_question_stays_listed_when_the_task_is_recorded_after_it(chat, later):
    chat.prompt()
    chat.command("waiting", "--session", SESSION)
    assert chat.command(*later, "--session", SESSION)[0] == 0
    chat.fire("Stop")
    [item] = chat.board()["items"]
    assert item["wait"] == "question"
    chat.prompt("Yes")
    assert chat.board()["items"] == []


def test_waiting_explains_a_missing_records_folder(chat, monkeypatch):
    chat.prompt()
    monkeypatch.setattr(chat_signals, "data_of", lambda state: None)
    code, output = chat.command("waiting", "--session", SESSION)
    assert code == 1 and "can't be found" in output.err


def test_a_very_long_command_is_read_quickly():
    for command in ("waiting " * 30_000, f"waiting --session {SESSION}x " * 5_000):
        started = time.perf_counter()
        assert not chat_signals._asks_to_wait(command, SESSION)
        assert time.perf_counter() - started < 2
        assert chat_signals._asks_to_wait(f"{command} --session={SESSION}", SESSION)


@pytest.mark.parametrize("failure", [PermissionError(13, "Denied", "/home/someone/data"), ValueError("Bad: /home/someone/data")])
def test_a_wait_that_can_not_be_saved_names_no_local_folder(chat, monkeypatch, capsys, failure):
    def fail(*_given, **_options):
        raise failure

    chat.prompt()
    with monkeypatch.context() as patch:
        patch.setattr(chat_signals, "save_names", fail)
        code, output = chat.command("waiting", "--session", SESSION, "--name", "fix-login")
        assert code == 0 and "waits for the user" in output.out and "The name was not saved." in output.out
    monkeypatch.setattr(chat_signals, "put_wait", fail)
    code, output = chat.command("waiting", "--session", SESSION)
    assert (code, output.err.strip()) == (1, "RealityRode: The wait could not be saved. Try again")
    org = resolve_org(chat.root, "default")
    for resolve in (lambda repo, requested: org, fail):  # Saving fails, then finding the records.
        monkeypatch.setattr(showcase, "_resolve", resolve)
        capsys.readouterr()
        assert chat_signals.main(["waiting", "--session", SESSION]) == 1
        reply = json.loads(capsys.readouterr().out)
        assert reply == {"ok": False, "error": "This could not be saved. Check --org and --repo, then try again."}


def test_a_read_only_role_can_run_waiting_and_share(chat):
    chat.prompt("Review the login diff")
    command = chat.adapter().command
    assert chat.policy("Bash", command=command("waiting", f"--session {SESSION}", "--name a-b"))[0] is None
    assert chat.policy("Bash", command=command("complete", f"--session {SESSION}", "--outcome passed --name a-b"))[0] is None
    share = command("share", f"--session {SESSION}", "--file a.png")
    assert chat.policy("Bash", command=share)[0] is None
    for unsure in (command("waiting", f"--session {SESSION}; rm x"), share + "; rm x"):
        assert chat.policy("Bash", command=unsure)[0] == "ask"


def test_a_completed_task_keeps_its_name_and_a_private_one_is_refused(chat):
    chat.prompt()
    for name in ("/home/someone/secret", "sk-" + "a1B2" * 8):
        code, output = chat.command("complete", "--session", SESSION, "--outcome", "passed", "--name", name)
        assert code == 0 and "The name was not saved." in output.out
    assert chat.names() is None and len(chat.runs()) == 1
    assert "not saved" not in chat.command("complete", "--session", SESSION, "--outcome", "passed", "--name", "fix-login")[1].out
    assert chat.names() == {"schema": 1, "session": SESSION, "app": "claude-code", "title": None, "name": "Fix login",
                            "branch": None, "repository": None}


def test_share_uses_the_chats_session_and_organization(chat, monkeypatch):
    chat.prompt()
    chat.command("new-task", "--session", SESSION, "--task", "Another task")
    calls = []
    monkeypatch.setattr(showcase, "_resolve", lambda repo, org: (str(repo), org))
    monkeypatch.setattr(showcase, "share", lambda *given: calls.append(given) or {"ok": True, "name": "a.png", "note": "Note."})
    code, output = chat.command("share", "--session", SESSION, "--file", "a.png", "--caption", "The menu")
    assert (code, output.out.strip()) == (0, "Shared a.png on the Projects page. Note.")
    assert calls == [((str(chat.project), None), f"{SESSION}-task-2", "a.png", "The menu")]

    def refuse(*_given):
        raise project_board.BoardError("Not an image.")

    monkeypatch.setattr(showcase, "share", refuse)
    code, output = chat.command("share", "--session", SESSION, "--file", "a.png")
    assert code == 1 and "Not an image." in output.err


def test_share_really_works_through_the_launcher(tmp_path):
    checkout, project, home = tmp_path / "a checkout", tmp_path / "project", tmp_path / "home"
    skipped = shutil.ignore_patterns("__pycache__")
    for source in [*ROOT.glob("packages/*/src"), ROOT / "knowledge", ROOT / "shared", LAUNCHER.parent]:
        shutil.copytree(source, checkout / source.relative_to(ROOT), ignore=skipped)
    shutil.copy(ROOT / "pyproject.toml", checkout)
    _repository(project)
    (project / "menu.png").write_bytes(png_header(8, 8))
    home.mkdir()
    env = {key: value for key, value in os.environ.items()
           if key not in ("PYTHONPATH", "AI_AGENT", "CLAUDE_PROJECT_DIR", "RR_ORG")}

    def launch(*arguments, **event):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(checkout / LAUNCHER.relative_to(ROOT)), f"--checkout={checkout}", "--org=default",
             "hook", *arguments], input=json.dumps(event), cwd=project, capture_output=True, text=True, encoding="utf-8",
            env={**env, "HOME": str(home), "USERPROFILE": str(home)}, timeout=120)

    launch("UserPromptSubmit", hook_event_name="UserPromptSubmit", session_id=SESSION, cwd=str(project), prompt="Implement the menu")
    done = launch("share", "--session", SESSION, "--file", "menu.png", "--caption", "The menu")
    assert done.returncode == 0 and "Shared menu.png" in done.stdout, done.stderr
    [item] = json.loads((checkout / "data" / "previews" / "index.json").read_text(encoding="utf-8"))["items"]
    assert (item["session"], item["title"], item["source"]) == (SESSION, "The menu", "shared")
    refused = launch("share", "--session", SESSION, "--file", "../outside.png")
    assert refused.returncode == 1 and refused.stderr.startswith("RealityRode: ") and "Traceback" not in refused.stderr


def test_a_session_admitted_by_hand_can_wait(chat, monkeypatch, capsys):
    org = resolve_org(chat.root, "default")
    monkeypatch.setattr(showcase, "_resolve", lambda repo, requested: org)
    options = dict(knowledge_dir=chat.knowledge, data_dir=chat.data)
    assert session_hook.admit_session("by-hand", "Plan an asset", **options)["ok"]

    def run(*arguments):
        capsys.readouterr()
        return chat_signals.main([*arguments]), json.loads(capsys.readouterr().out)

    assert run("waiting", "--session", "by-hand") == (0, {"ok": True})
    [item] = chat.board()["items"]
    assert (item["wait"], item["title"], item["app"]) == ("question", "Plan an asset", "The app that runs it")
    assert run("done", "--session", "by-hand", "--org", "default") == (0, {"ok": True})
    assert chat.wait() is None
    code, reply = run("waiting", "--session", "unknown")
    assert code == 1 and "No session" in reply["error"]
    path = chat.data / "role-sessions" / "by-hand.json"
    path.write_text(json.dumps({**chat.session("by-hand"), "experiment_id": "blind"}), encoding="utf-8")
    assert run("waiting", "--session", "by-hand")[0] == 1 and chat.wait() is None


# Names and branches


def test_a_title_is_saved_and_the_prompt_never_is(chat):
    chat.prompt("Implement PRIVATE things")
    assert chat.names() is None
    chat.prompt("PRIVATE again", session_title="  Login\n work\x07 ")
    assert chat.names()["title"] == "Login work"
    chat.fire("Stop", session_title="Login " + "x" * 200)
    assert len(chat.names()["title"]) == 90
    chat.fire("Stop", session_title=r"See C:\Users\someone\notes.txt")
    chat.fire("Stop", session_title="See C:\u200b\\Users\\someone\\notes.txt")
    chat.fire("Stop")
    assert chat.names()["title"].startswith("Login x")
    for path in (*(chat.data / "chat-names").iterdir(), *(chat.data / "waiting").iterdir()):
        assert "PRIVATE" not in path.read_text(encoding="utf-8")


@pytest.fixture
def repository(chat):
    _repository(chat.project)
    _git(chat.project, "checkout", "-q", "-b", "feat/login-page-ab12")
    return chat.project


def test_the_branch_comes_from_the_chats_folder_and_is_kept(chat, repository, tmp_path):
    inside = repository / "src"
    inside.mkdir()
    linked = tmp_path / "linked"
    _git(repository, "worktree", "add", "-q", "-b", "fix/menu", str(linked))
    chat.prompt(cwd=str(inside))
    assert chat.names() == {
        "schema": 1, "session": SESSION, "app": "claude-code", "title": None, "name": None, "branch": "feat/login-page-ab12",
        "repository": project_board._repository(repository / ".git")[0]}
    chat.fire("Stop", cwd=str(linked))
    assert chat.names()["branch"] == "feat/login-page-ab12"
    chat.command("new-task", "--session", SESSION, "--task", "Another task")
    chat.fire("Stop", cwd=str(linked))
    assert chat.names(f"{SESSION}-task-2")["branch"] == "fix/menu"


@pytest.mark.parametrize("branch", ["main", "master", "Trunk", "develop", "dev", "staging", "release", "release/2.1",
                                    "release-3", "releases/v4"])
def test_shared_branches_are_not_features(repository, branch):
    (repository / ".git" / "HEAD").write_text(f"ref: refs/heads/{branch}\n")
    assert chat_signals.branch_of(str(repository), str(repository)) is None


def test_other_heads_and_places_give_no_branch(repository, tmp_path):
    def branch(folder=repository):
        found = chat_signals.branch_of(str(folder), str(repository))
        return found and found[0]

    head = repository / ".git" / "HEAD"
    assert branch() == "feat/login-page-ab12"
    default = repository / ".git" / "refs" / "remotes" / "origin"
    default.mkdir(parents=True)
    (default / "HEAD").write_text("ref: refs/remotes/origin/feat/login-page-ab12\n")
    assert branch() is None
    (default / "HEAD").write_text("ref: refs/remotes/origin/main\n")
    assert branch() == "feat/login-page-ab12"
    for text in ("0" * 40, "", "ref: refs/heads/.invalid", "ref: refs/heads/" + "x" * 91, "ref: refs/heads/sk-" + "a1B2" * 8,
                 "ref: refs/heads/a\u202eb", "ref: refs/heads/a\x07b"):
        head.write_text(text + "\n", encoding="utf-8")
        assert branch() is None
    head.write_text(ELSEWHERE)
    other = tmp_path / "other"
    _repository(other)
    _git(other, "checkout", "-q", "-b", "feat/elsewhere")
    for place in (other, tmp_path / "missing", Path("relative"), "//host/share"):
        assert branch(place) is None
    assert branch() == "other-work"


def test_a_large_or_odd_head_is_never_read_whole(repository):
    default = repository / ".git" / "refs" / "remotes" / "origin" / "HEAD"
    default.mkdir(parents=True)  # Not a file.
    assert chat_signals.branch_of(str(repository), str(repository))[0] == "feat/login-page-ab12"
    # Only the start is read, so what follows can't matter.
    (repository / ".git" / "HEAD").write_bytes(b"ref: refs/heads/feat/one".ljust(4096) + b"\xff" * 9000)
    assert chat_signals.branch_of(str(repository), str(repository))[0] == "feat/one"


def test_names_are_not_rewritten_without_a_change(chat, repository):
    chat.prompt(cwd=str(repository), session_title="Login work")
    [file] = (chat.data / "chat-names").iterdir()
    os.utime(file, (1_000_000_000,) * 2)
    chat.fire("Stop", cwd=str(repository), session_title="Login work")
    assert file.stat().st_mtime == 1_000_000_000


# The start-up note and other applications


def test_the_note_names_the_commands_for_the_main_chat_only(chat):
    text = context(chat.prompt())
    added = [f"`share --session {SESSION} --file <path>", f"`waiting --session {SESSION}`", " --name <short-name-with-dashes>`"]
    assert all(part in text for part in added)
    agent = context(chat.fire("SubagentStart"))
    assert not any(word in agent for word in ("share --session", "waiting --session", "--name"))
    note = text[text.index("\n- To show the user a picture"):].split("\n- Tell the user")[0]
    assert len(note) + len(added[2]) - 1 < 450


def _grok_title(chat, manual=True):
    (chat.root / "summary.json").write_text(json.dumps({"generated_title": "Login work", "title_is_manual": manual}))


@pytest.fixture
def other(chat, monkeypatch, capsys):
    """Send the events of another application to its adapter."""
    monkeypatch.setattr(codex_hook.Adapter, "harness", claude_hook.Adapter.harness)
    monkeypatch.setattr(codex_hook.Adapter, "_measure", lambda *_: {})
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")

    def send(module, name, **event):
        event = {"session_id": SESSION, "cwd": str(chat.project), "hook_event_name": name, **event}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(event).encode())))
        monkeypatch.setattr(claude_hook, "_STARTED", time.time() + 1)  # Nothing was answered since.
        capsys.readouterr()
        assert module.main([*chat.options(), name]) == 0
        return json.loads(capsys.readouterr().out)

    return send


@pytest.mark.parametrize("module, app, asked", [
    (codex_hook, "codex", ("PermissionRequest", {"tool_name": "Bash", "tool_input": {"command": "PRIVATE"}})),
    (opencode_hook, "opencode", ("Notification", {"notification_type": "permission_prompt"})),
    (grok_hook, "grok-build", ("Notification", {"notification_type": "permission_prompt", "message": "PRIVATE"}))])
def test_other_applications_save_names_and_waits_too(chat, other, monkeypatch, capsys, module, app, asked):
    _grok_title(chat)
    known = {"transcript_path": str(chat.root / "updates.jsonl"), "session_title": "Implement the login form"}
    call = {"tool_name": "run_terminal_command" if module is grok_hook else "Bash", "tool_use_id": "1", "tool_input": {"command": "ls"}}
    other(module, "UserPromptSubmit", prompt="Implement the login form", **known)
    assert chat.wait() is None
    assert "Implement the" not in json.dumps(chat.names())  # It can repeat the first message.
    if module is grok_hook:  # The others don't say who wrote a title.
        assert chat.names()["title"] == "Login work" and chat.names()["app"] == app
    assert other(module, asked[0], **asked[1]) == {}
    wait = chat.wait()
    assert (wait["reason"], wait["app"], wait["session"]) == ("permission", app, SESSION) and "PRIVATE" not in json.dumps(wait)
    [row] = chat.board()["items"]
    assert ("Login work" in row["title"]) is (module is grok_hook) and row["app"] == chat_signals.APPS[app]
    seen = json.dumps(other(module, "PostToolUse", **call))
    if module is opencode_hook:  # It reports the answer itself, and another call can end before that.
        assert chat.reason() == "permission"
        other(module, "Notification", notification_type="permission_closed")
    assert chat.wait() is None
    other(module, "Stop", **known)
    assert chat.reason() == "turn_ended"

    draft = chat.data / module.Adapter.drafts / SESSION
    seen += (draft / "context.md").read_text() if (draft / "context.md").exists() else ""
    for command in (["waiting", "--name", "fix-login"], ["complete", "--outcome", "passed", "--name", "fix-login"]):
        assert module.main([*chat.options(), *command, "--session", SESSION]) == 0
        assert chat.reason() == "question" and chat.names()["name"] == "Fix login"
    if module is grok_hook:  # It brings the role pack with a tool result.
        assert all(text in seen for text in ("share --session", "waiting --session", "with ask_user_question"))
    other(module, "SessionEnd")
    assert chat.wait() is None


def test_an_answer_in_opencode_ends_only_its_own_wait(chat, other):
    def notice(kind, still_open=None):
        other(opencode_hook, "Notification", notification_type=kind, still_open=still_open)
        return chat.reason() if chat.wait() else None

    other(opencode_hook, "UserPromptSubmit", prompt="Implement the login form")
    assert notice("question_asked", "question") == "question"
    assert notice("permission_prompt", "question") == "question"
    assert notice("question_closed", "permission") == "permission"  # An agent asked for it meanwhile.
    first = chat.wait()
    assert notice("permission_closed", "permission") == "permission" and chat.wait() == first
    assert notice("permission_closed") is None


def test_an_unusable_wait_folder_keeps_the_role_in_opencode(chat, other):
    _link(chat.data / "waiting", chat.root)
    reply = other(opencode_hook, "UserPromptSubmit", prompt="Implement the login form")
    assert Path(reply["context_file"]).is_file() and "waiting_file" not in reply


def test_a_lock_that_stays_held_delays_a_hook_only_briefly(chat):
    chat.prompt()
    code = ("import sys, pathlib\nfrom pipeline.session_management import session_file_lock\n"
            "with session_file_lock(pathlib.Path(sys.argv[1]), 'waiting'):\n    print('held', flush=True)\n    sys.stdin.read()")
    with subprocess.Popen([sys.executable, "-c", code, str(chat.data)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as holder:
        assert holder.stdout.readline().strip() == b"held"
        start = time.monotonic()
        chat.fire("Stop", session_title="Login work")
        assert time.monotonic() - start < 8  # Codex allows 10 seconds.
        assert chat.wait() is None and chat.names()["title"] == "Login work"
        holder.stdin.close()
    chat.fire("Stop")
    assert chat.reason() == "turn_ended"


@pytest.mark.parametrize("folder", ["waiting", "chat-names"])
def test_a_folder_without_write_access_fails_at_once(chat, folder):
    (chat.data / folder).mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        subprocess.run(["icacls.exe", str(chat.data / folder), "/deny", "*S-1-1-0:(WD)"], check=True, capture_output=True)
    elif os.geteuid() == 0:
        pytest.skip("root can write everywhere")
    else:
        (chat.data / folder).chmod(0o500)
    start = time.monotonic()
    with pytest.raises(OSError):
        if folder == "waiting":
            chat_signals.put_wait(chat.data, "1", SESSION, "codex", "question")
        else:
            chat_signals.save_names(chat.data, SESSION, "codex", name="a-name")
    assert time.monotonic() - start < 8


def test_a_name_waits_longer_than_a_moment_for_its_turn(chat):
    chat.data.mkdir(exist_ok=True)
    taken = threading.Event()

    def hold():
        with session_file_lock(chat.data, "chat-names"):
            taken.set()
            time.sleep(2)
    holder = threading.Thread(target=hold)
    holder.start()
    taken.wait()
    chat_signals.save_names(chat.data, SESSION, "claude-code", name="a-name")
    holder.join()
    assert chat.names()["name"] == "A name"


def test_a_name_and_a_title_saved_at_once_are_both_kept(chat):
    for turn in range(10):
        session = f"{SESSION}-{turn}"
        together = threading.Barrier(2)

        def save(**what):
            together.wait()
            chat_signals.save_names(chat.data, session, "claude-code", **what)
        writers = [threading.Thread(target=save, kwargs=what) for what in ({"title": "A title"}, {"name": "a-name"})]
        [writer.start() for writer in writers]
        [writer.join() for writer in writers]
        saved = json.loads((chat.data / "chat-names" / f"{chat_signals.entry_name(session)}.json").read_text(encoding="utf-8"))
        assert (saved["title"], saved["name"]) == ("A title", "A name")


def test_grok_builds_own_title_form_and_last_stop_are_left_out(chat, other):
    _grok_title(chat, manual=False)
    known = {"transcript_path": str(chat.root / "updates.jsonl")}
    other(grok_hook, "UserPromptSubmit", prompt="Implement the login form", **known)
    other(grok_hook, "PreToolUse", tool_name="ask_user_question", tool_input={}, **known)
    other(grok_hook, "Notification", notification_type="elicitation_dialog", **known)
    assert chat.reason() == "question" and chat.names() is None
    other(grok_hook, "StopCancelled", reason="permission_rejected", **known)
    other(grok_hook, "Stop", reason="shutdown", **known)
    assert chat.wait() is None


@pytest.mark.parametrize("module", [codex_hook, opencode_hook, grok_hook])
def test_a_notice_never_fails(chat, other, monkeypatch, module):
    assert other(module, module.Adapter.notices[0], session_id="../bad") == {}
    monkeypatch.setattr(chat_signals, "signal", None)
    assert other(module, module.Adapter.notices[0], notification_type="permission_prompt") == {}
    assert not (chat.data / "waiting").exists()


def test_a_failure_here_never_reaches_the_chat(chat, monkeypatch):
    chat.prompt()

    def broken(*_given):
        raise RuntimeError("broken")

    monkeypatch.setattr(chat_signals, "after", broken)
    assert chat.fire("Stop") == {} and chat.tool() == {} and chat.prompt("Go on") == {}


# The launcher


def _signal(stdin, checkout=ROOT, org="default"):
    run = subprocess.run([sys.executable, "-I", "-B", str(LAUNCHER), f"--checkout={checkout}", f"--org={org}", "signal"],
                         input=stdin, capture_output=True, timeout=60)
    assert (run.returncode, run.stdout, run.stderr) == (0, b"", b"")


@pytest.mark.parametrize("line", ["raise SystemExit(2)", "import a_missing_package", "print('text')\nmain = None", "def main(_):\n    raise KeyboardInterrupt"])
def test_the_launcher_hides_every_failure(tmp_path, line):
    fake = tmp_path / "packages" / "pipeline" / "src" / "pipeline"
    fake.mkdir(parents=True)
    _signal(b"{}", checkout=tmp_path)  # Not a usable checkout.
    for name in ("__init__", "claude_hook"):
        (fake / f"{name}.py").touch()
    (fake / "chat_signals.py").write_text(line)
    _signal(b"{}", checkout=tmp_path)


@pytest.mark.parametrize("stdin", [b"", b"{", b"[]", b'{"session_id": "../x"}', b'{"session_id": "not-a-session-of-anyone"}'])
def test_the_launcher_hides_unusable_input(tmp_path, stdin):
    # A copy, so that nothing here looks at this checkout's records.
    import shutil

    for source in ROOT.glob("packages/*/src"):
        shutil.copytree(source, tmp_path / source.relative_to(ROOT), ignore=shutil.ignore_patterns("__pycache__"))
    _signal(stdin, checkout=tmp_path)
    assert not (tmp_path / "data").exists()


# The board


def _at(chat, **changes):
    [file] = (chat.data / "waiting").iterdir()
    file.write_text(json.dumps({**json.loads(file.read_text()), **changes}), encoding="utf-8")


def _quiet(chat, seconds):
    """Pretend that the session's record was last written this long ago."""
    path = chat.data / "role-sessions" / f"{SESSION}.json"
    then = time.time() - seconds
    path.write_text(json.dumps({**chat.session(), "admitted_at": then, "updated_at": project_board._time(then)}), encoding="utf-8")


def test_a_confirmed_wait_is_listed_with_its_feature(chat):
    chat.prompt(session_title="Login work")
    chat.notice("permission_prompt")
    reply = chat.board()
    [item] = reply["items"]
    since, identity, feature = item.pop("since"), item.pop("id"), item.pop("feature")
    assert item == {"kind": "chat", "title": "Login work", "wait": "permission", "app": "Claude Code", "session_id": SESSION,
                    "reason": "The chat asks for your permission to go on.", "action": "Allow or deny it in the chat."}
    assert since == project_board._time(chat.wait()["at"]) and identity.startswith("n-")
    assert feature["name"] == "Login work"
    assert reply["maybe"] == {"items": [], "total": 0} and reply["unavailable"] == []


@pytest.mark.parametrize("reason, age, place", [
    ("turn_ended", 1, "maybe"), ("idle", 23, "maybe"), ("idle", 25, None), ("question", 23, "items"),
    ("question", 25, "maybe"), ("permission", 24 * 7 - 1, "maybe"), ("form", 24 * 7 + 1, None)])
def test_age_and_certainty_decide_where_a_wait_is_listed(chat, reason, age, place):
    chat.prompt()
    chat.notice("permission_prompt")
    _quiet(chat, 30 * 24 * 3600)
    _at(chat, reason=reason, at=time.time() - age * 3600)
    reply = chat.board()
    assert len(reply["items"]) == (place == "items") and reply["maybe"]["total"] == (place == "maybe")
    if place == "maybe":
        [item] = reply["maybe"]["items"]
        assert item["wait"] == reason and "may" in item["action"] and "Answer" not in item["action"]


@pytest.mark.parametrize("change", [{"completed": True}, {"cancelled": True}, {"experiment_id": "blind"}, "newer", "gone"])
def test_a_wait_ends_with_its_session_or_newer_work(chat, change):
    chat.prompt()
    chat.notice("permission_prompt")
    path = chat.data / "role-sessions" / f"{SESSION}.json"
    if change == "gone":
        path.unlink()
    else:
        change = {"updated_at": project_board._time(time.time() + 5)} if change == "newer" else change
        path.write_text(json.dumps({**chat.session(), **change}), encoding="utf-8")
    reply = chat.board()
    assert (reply["items"], reply["maybe"]["total"], reply["unavailable"]) == ([], 0, [])


def test_a_wait_of_an_unreadable_session_is_reported(chat):
    chat.prompt()
    chat.notice("permission_prompt")
    (chat.data / "role-sessions" / f"{SESSION}.json").write_text("{", encoding="utf-8")
    assert "chats" in chat.board()["unavailable"]


def test_the_newest_possible_waits_are_shown_with_their_total(chat):
    for number in range(25):
        session = f"quiet-{number:02}"
        session_hook.admit_session(session, "Plan an asset", knowledge_dir=chat.knowledge, data_dir=chat.data)
        chat_signals.put_wait(chat.data, session, session, "claude-code", "turn_ended")
    maybe = chat.board()["maybe"]
    assert maybe["total"] == 25 and [row["session_id"] for row in maybe["items"]] == [f"quiet-{n:02}" for n in range(24, 4, -1)]


def test_an_open_list_notices_a_wait_and_its_end(chat):
    chat.prompt()
    board = project_board.Board(resolve_org(chat.root, "default"))
    version = board.reply({"kind": "needs"})["version"]
    assert board.reply({"kind": "needs", "version": version}) == {"unchanged": True}
    chat.notice("permission_prompt")
    assert len(board.reply({"kind": "needs", "version": version})["items"]) == 1
    chat.tool()
    assert board.reply({"kind": "needs"})["items"] == []
