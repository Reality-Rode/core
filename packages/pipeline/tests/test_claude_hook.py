"""The Claude Code hook adapter, driven with the saved hook inputs. No CLI is needed."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from pipeline import claude_hook, session_hook, team_directories

ROOT = Path(__file__).resolve().parents[3]
SAMPLES = Path(__file__).with_name("claude_code") / "hook_inputs"
SESSION = "00000000-0000-4000-8000-000000000001"
AGENT = "a0000000000000001"
CHILD = f"{SESSION}-{AGENT}"


class Host:
    """Stand in for Claude Code: send hook inputs and read the replies."""

    def __init__(self, tmp_path, monkeypatch, capsys):
        self.project, self.data = tmp_path / "project folder", tmp_path / "data"
        self.project.mkdir()
        self.monkeypatch, self.capsys = monkeypatch, capsys
        self.knowledge = ROOT / "knowledge"
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(self.project))
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
        monkeypatch.chdir(self.project)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                       cwd=self.project, check=True, capture_output=True)

    def options(self):
        return [f"--data-dir={self.data}", f"--knowledge-dir={self.knowledge}"]

    def fire(self, name, *, sample=None, **changes):
        event = json.loads((SAMPLES / f"{sample or name}.json").read_text(encoding="utf-8"))
        event.update(changes)
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()))
        self.monkeypatch.setattr(sys, "stdin", stdin)
        self.capsys.readouterr()
        assert claude_hook.main([*self.options(), name]) == 0
        return json.loads(self.capsys.readouterr().out)

    def prompt(self, text="Implement the login form", **changes):
        return self.fire("UserPromptSubmit", prompt=text, **changes)

    def edit(self, call="call-1", path="src/a.py", **changes):
        return self.fire("PostToolUse", tool_name="Edit", tool_use_id=call,
                         tool_input={"file_path": str(self.project / path), "new_string": "PRIVATE"}, **changes)

    def command(self, *args):
        self.capsys.readouterr()
        code = claude_hook.main([*self.options(), *args])
        return code, self.capsys.readouterr()

    def adapter(self):
        return claude_hook.Adapter(argparse.Namespace(org=None, data_dir=self.data, knowledge_dir=self.knowledge))

    def runs(self):
        path = self.data / "role-runs.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def session(self, name=SESSION):
        return json.loads((self.data / "role-sessions" / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def host(tmp_path, monkeypatch, capsys):
    return Host(tmp_path, monkeypatch, capsys)


def context(reply):
    return reply["hookSpecificOutput"]["additionalContext"]


def test_first_prompt_admits_and_returns_the_pack_in_the_wrapper(host):
    reply = host.prompt()
    saved = host.session()
    assert reply["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert saved["pack_text"] in context(reply)
    assert saved["role_id"] == "role-implementer" and saved["provider"] == "anthropic"
    assert saved["workflow_run_id"] == SESSION
    assert "systemMessage" not in reply and host.runs() == []


def test_later_prompts_keep_the_role(host):
    host.prompt()
    before = host.session()
    assert host.prompt("Review the diff") == {}
    assert host.prompt("Plan the next milestone") == {}
    assert host.session() == before


def test_a_finished_agent_is_not_a_new_task(host):
    assert host.fire("UserPromptSubmit", sample="UserPromptSubmit.agent-finished") == {}
    assert not (host.data / "role-sessions").exists()


def test_one_task_is_one_record_and_a_reply_is_not_success(host, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("a completion hook ran")

    monkeypatch.setattr(session_hook, "_execute_completion_hook", forbidden)
    monkeypatch.setattr(session_hook, "run_on_complete", forbidden)
    host.prompt()
    for turn in range(3):
        host.edit(f"call-{turn}", f"src/{turn}.py")
        assert host.fire("Stop") == {}
        host.prompt("Continue")
    assert host.runs() == []
    host.fire("SessionEnd")
    host.fire("SessionStart", session_id="another-session")
    [run] = host.runs()
    assert run["outcome"] == "unknown" and run["role_id"] == "role-implementer"
    host.fire("SessionStart", session_id="another-session")
    assert len(host.runs()) == 1


def test_completion_records_the_stated_outcome_once(host):
    host.prompt()
    host.edit()
    code, output = host.command("complete", "--session", SESSION, "--outcome", "passed")
    assert code == 0 and "passed" in output.out
    assert "Nothing new" in host.command("complete", "--session", SESSION, "--outcome", "passed")[1].out
    # Reading after completion, or a short thank you, is not another task.
    host.fire("PostToolUse", tool_name="Read", tool_use_id="read", tool_input={"file_path": "a"})
    assert "new-task" in context(host.prompt("thanks"))
    [run] = host.runs()
    assert run["outcome"] == "passed" and run["passed"]


def test_an_edit_after_completion_is_not_lost(host):
    host.prompt()
    host.command("complete", "--session", SESSION, "--outcome", "passed")
    host.edit()
    host.fire("SessionEnd")
    host.fire("SessionStart", session_id="another-session")
    assert [run["outcome"] for run in host.runs()] == ["passed", "unknown"]


def test_new_task_and_role_change_are_explicit(host):
    host.prompt()
    code, output = host.command("new-task", "--session", SESSION, "--task", "Review the login diff")
    assert code == 0
    second = f"{SESSION}-task-2"
    assert host.session(second)["pack_text"] in output.out
    assert host.session(second)["role_id"] == "role-reviewer"
    assert host.session()["role_id"] == "role-implementer"
    code, output = host.command("role", "--session", SESSION, "--role", "role-tester")
    assert code == 0 and "Role: role-tester" in output.out
    assert host.session(second)["role_id"] == "role-tester"
    assert [run["role_id"] for run in host.runs()] == ["role-implementer", "role-reviewer"]
    assert {run["workflow_run_id"] for run in host.runs()} == {SESSION}
    assert host.command("role", "--session", SESSION, "--role", "role-none")[0] == 1


def test_edits_are_classified_and_content_is_not_saved(host):
    host.prompt("Review the login diff")
    assert host.session()["role_id"] == "role-reviewer"
    host.fire("PostToolUse", tool_name="NotebookEdit", tool_use_id="n",
              tool_input={"notebook_path": str(host.project / "a.ipynb"), "new_source": "PRIVATE"})
    host.fire("PostToolUse", tool_name="Bash", tool_use_id="b", tool_input={"command": "echo PRIVATE"})
    host.edit()
    saved = "".join(path.read_text(encoding="utf-8") for path in host.data.rglob("*.json"))
    assert "PRIVATE" not in saved
    host.command("complete", "--session", SESSION, "--outcome", "unknown")
    [run] = host.runs()
    assert not run["compliant"] and "a.ipynb" in run["reason"] and "src/a.py" in run["reason"]
    assert "Shell command ran" in run["reason"]


def test_a_failed_edit_is_not_an_edit(host):
    host.prompt("Review the login diff")
    host.fire("PostToolUseFailure", tool_name="Write", tool_use_id="w", tool_input={"file_path": "a.py"})
    host.command("complete", "--session", SESSION, "--outcome", "unknown")
    assert host.runs()[0]["compliant"]


def test_repeated_events_are_harmless(host):
    host.prompt()
    host.edit()
    host.edit()
    assert len(list((host.data / "claude-sessions" / SESSION / "actions").iterdir())) == 1
    host.fire("SubagentStart")
    host.edit("child", agent_id=AGENT)
    host.fire("SubagentStop")
    host.fire("SubagentStop")
    assert len(host.runs()) == 1


def test_subagents_have_their_own_sessions_under_the_parent(host):
    host.prompt()
    reply = host.fire("SubagentStart")
    host.fire("SubagentStart", agent_id="b1")
    assert reply["hookSpecificOutput"]["hookEventName"] == "SubagentStart"
    assert host.session(CHILD)["pack_text"] in context(reply)
    assert "claude_hook complete" not in context(reply)
    host.edit("child", agent_id=AGENT)
    host.fire("SubagentStop")
    host.fire("SubagentStop", agent_id="b1")
    assert {run["workflow_run_id"] for run in host.runs()} == {SESSION}
    assert [run["id"] for run in host.runs()] == [f"run-{CHILD}-1", f"run-{SESSION}-b1-1"]
    assert all(run["outcome"] == "unknown" for run in host.runs())


def test_resume_and_compaction_add_the_pack_again(host):
    assert host.fire("SessionStart") == {}
    host.prompt()
    for source in ("compact", "resume"):
        assert host.session()["pack_text"] in context(host.fire("SessionStart", source=source))


def test_a_long_handoff_moves_to_a_file_and_policies_stay(host, capsys):
    host.prompt()
    handoff = "The login form is built and waits for a check. " * 430
    assert len(handoff) > 20_000
    session_hook.main([*host.options(), "handoff", "--session", SESSION, "--text", handoff])
    pack = host.session()
    text = context(host.fire("SessionStart", source="compact"))
    assert len(text) <= claude_hook.CONTEXT_LIMIT
    assert handoff[:200] not in text
    file = host.data / "claude-sessions" / SESSION / "role-pack.md"
    assert str(file) in text and handoff.strip() in file.read_text(encoding="utf-8")
    assert pack["required_ids"] and "Forbidden actions: " + ", ".join(pack["forbidden"]) in text
    documents = {path.stem: path for path in host.knowledge.rglob("*.md")}
    for name in [pack["role_id"], *pack["required_ids"]]:
        body = documents[name].read_text(encoding="utf-8").split("---", 2)[2].strip()
        assert body.splitlines()[-1] in text, name


def test_optional_notes_move_before_anything_required():
    def note(name, size):
        return f"### {name}\n{name} " + "x" * size + "\n\n"

    reply = {"role_id": "role-a", "required_ids": ["policy-b"], "injected_ids": ["role-a", "note-c", "policy-b", "note-d"],
             "omitted_ids": ["z"], "handoff": None,
             "pack_text": "Role: role-a\n\n## Injected Notes\n" + note("role-a", 400) + note("note-c", 600)
             + note("policy-b", 400) + note("note-d", 600) + "## Not in Scope (Omitted)\n- z"}
    text = claude_hook.fit_pack(reply, 1_300, Path("pack.md"))
    assert "role-a " + "x" * 400 in text and "policy-b " + "x" * 400 in text
    assert text.count("Moved to pack.md") == 2 and text.endswith("- z")
    assert claude_hook.fit_pack(reply, 5_000, Path("pack.md")) == reply["pack_text"]
    with pytest.raises(claude_hook.HookError):
        claude_hook.fit_pack(reply, 900, Path("pack.md"))


@pytest.mark.parametrize("event", ["UserPromptSubmit", "SubagentStart"])
def test_failed_admission_is_visible_to_the_user_and_claude(host, event):
    host.knowledge = host.project / "missing"
    reply = host.fire(event)
    assert "RealityRode is not active" in reply["systemMessage"]
    assert "RealityRode is not active" in context(reply)
    assert "claude_hook" in context(reply) and " check" in context(reply)
    # Nothing was admitted, so the next prompt tries again.
    host.knowledge = ROOT / "knowledge"
    assert "RealityRode is active" in context(host.prompt())


def test_a_pack_that_cannot_fit_is_reported_on_every_prompt(host, monkeypatch):
    monkeypatch.setattr(claude_hook, "CONTEXT_LIMIT", 1_500)
    for _ in range(2):
        assert "too long" in host.prompt()["systemMessage"]
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(host.project))
    assert "RealityRode is active" in context(host.prompt())


def test_unreadable_input_is_reported(host, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"not json")))
    assert claude_hook.main([*host.options(), "Stop"]) == 0
    assert "could not save" in json.loads(capsys.readouterr().out)["systemMessage"]
    assert "no usable session_id" in host.prompt(session_id="../escape")["systemMessage"]


def test_quiet_drafts_are_recorded_and_live_ones_are_left_alone(host):
    host.prompt()
    host.fire("SessionStart", session_id="another-session")
    assert host.runs() == []
    old = time.time() - claude_hook.IDLE_SECONDS - 60
    os.utime(host.data / "claude-sessions" / SESSION / "state.json", (old, old))
    host.fire("SessionStart", session_id="another-session")
    assert len(host.runs()) == 1


@pytest.mark.parametrize("moved", [True, False])
def test_an_abandoned_review_is_not_blamed_for_later_changes(host, moved):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt("Review the login diff")
    if not moved:
        (host.project / "a.py").write_text("changed by the reviewer")
    host.fire("Stop")
    if moved:
        (host.project / "a.py").write_text("changed later by someone else")
    host.fire("SessionEnd")
    host.fire("SessionStart", session_id="another-session")
    [run] = host.runs()
    assert run["compliant"] is moved and run["git_check"]["active"] is not moved


def test_parallel_tool_events_from_separate_processes_are_all_kept(host):
    host.prompt()
    sample = json.loads((SAMPLES / "PostToolUse.json").read_text(encoding="utf-8"))

    def send(number):
        subprocess.run([sys.executable, "-B", "-m", "pipeline.claude_hook", *host.options(), "PostToolUse"],
                       input=json.dumps({**sample, "tool_use_id": f"call-{number}"}).encode(), check=True, capture_output=True)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(send, range(16)))
    assert len(list((host.data / "claude-sessions" / SESSION / "actions").iterdir())) == 16


def test_tool_events_do_not_load_the_harness(host):
    host.prompt()
    sample = (SAMPLES / "PostToolUse.json").read_bytes()
    code = ("import sys; from pipeline.claude_hook import main; main(sys.argv[1:]); "
            "sys.exit('pipeline.session_hook' in sys.modules)")
    result = subprocess.run([sys.executable, "-B", "-c", code, *host.options(), "PostToolUse"], input=sample, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_check_reports_whether_the_harness_answers(host):
    assert "No Claude Code session" in host.command("check")[1].out
    host.prompt()
    assert "Last admitted" in host.command("check")[1].out
    host.knowledge = host.project / "missing"
    host.prompt(session_id="second")
    host.knowledge = ROOT / "knowledge"
    code, output = host.command("check")
    assert code == 1 and "UserPromptSubmit" in output.err
    host.prompt(session_id="second")
    assert host.command("check")[0] == 0


def test_a_prompt_is_not_saved(host):
    host.prompt("Implement the login form for jane@example.invalid, the word is hunter2")
    host.fire("SubagentStart")
    host.command("complete", "--session", SESSION, "--outcome", "unknown")
    host.fire("SubagentStop")
    assert host.session()["role_id"] == "role-implementer"
    saved = "".join(path.read_text(encoding="utf-8") for path in host.data.rglob("*") if path.suffix in (".json", ".jsonl"))
    assert "hunter2" not in saved and "jane" not in saved and "login" not in saved
    assert {run["name"] for run in host.runs()} == {"Claude Code session", "Claude Code agent: general-purpose"}


def test_an_empty_prompt_does_not_choose_a_role(host):
    assert host.prompt("  ") == {}
    assert not (host.data / "role-sessions").exists()
    host.prompt()
    assert host.session()["role_id"] == "role-implementer"


def test_a_general_agent_takes_the_role_of_its_parent(host):
    host.prompt()
    host.fire("SubagentStart", agent_type="general-purpose")
    assert host.session(CHILD)["role_id"] == "role-implementer"


@pytest.mark.parametrize("stage", ["admitted", "damaged"])
def test_lost_state_keeps_the_admitted_role(host, monkeypatch, stage):
    if stage == "admitted":
        with monkeypatch.context() as change:
            change.setattr(claude_hook.Adapter, "save", lambda *_: (_ for _ in ()).throw(PermissionError("in use")))
            assert "not active" in host.prompt()["systemMessage"]
    else:
        host.prompt()
        host.adapter().folder(SESSION).joinpath("state.json").write_text("")
    reply = host.prompt("Review the diff")
    assert host.session()["role_id"] == "role-implementer" and "RealityRode is active" in context(reply)
    assert ("damaged" in reply.get("systemMessage", "")) is (stage == "damaged")
    assert host.prompt("Continue") == {}


def test_saving_waits_for_a_reader(host, monkeypatch):
    real, calls = os.replace, []

    def busy(source, target):
        calls.append(source)
        if len(calls) < 4:
            raise PermissionError(13, "in use")
        return real(source, target)

    monkeypatch.setattr(claude_hook.os, "replace", busy)
    host.adapter().save("a", {"harness_session": "a"})
    monkeypatch.setattr(claude_hook, "FILE_WAIT_SECONDS", 0)
    calls.clear()
    with pytest.raises(PermissionError):
        host.adapter().save("a", {"harness_session": "a"})
    assert [path.name for path in host.adapter().folder("a").iterdir()] == ["state.json"]


def test_a_session_resumed_during_a_sweep_is_left_alone(host, monkeypatch):
    host.prompt()
    host.edit()
    host.fire("SessionEnd")
    real = claude_hook.Adapter.lock

    def lock(self, key):
        if key == SESSION:
            (self.folder(key) / "ended").unlink(missing_ok=True)
        return real(self, key)

    monkeypatch.setattr(claude_hook.Adapter, "lock", lock)
    host.fire("SessionStart", session_id="another-session")
    assert host.runs() == []


def test_an_interrupted_record_is_not_repeated(host, monkeypatch):
    host.prompt()
    host.edit()
    host.fire("SessionEnd")
    with monkeypatch.context() as change:
        change.setattr(claude_hook.Adapter, "_clear", lambda *_: (_ for _ in ()).throw(PermissionError("in use")))
        assert "try again" in host.fire("SessionStart", session_id="another-session")["systemMessage"]
    assert len(host.runs()) == 1
    assert host.fire("SessionStart", session_id="another-session") == {}
    assert len(host.runs()) == 1
    # Work after the interruption still gets a record.
    host.edit("later")
    host.fire("SessionStart", session_id="another-session")
    assert len(host.runs()) == 2


def test_drafts_that_cannot_be_recorded_do_not_block_others(host):
    for number in range(4):
        host.prompt(session_id=f"s{number}")
        host.fire("SessionEnd", session_id=f"s{number}")
    for number in range(3):
        (host.data / "role-sessions" / f"s{number}.json").unlink()
    messages = [host.fire("SessionStart", session_id="another-session").get("systemMessage", "") for _ in range(4)]
    assert [run["id"] for run in host.runs()] == ["run-s3-1"]
    assert "try again" in messages[0] and "gave up recording 3" in messages[2] and messages[3] == ""


def test_a_draft_from_another_teams_project_is_recorded(host, monkeypatch):
    other = host.project.parent / "other"
    other.mkdir()
    host.prompt()
    host.fire("SessionEnd")

    def match(root, path):
        folder = Path(path).resolve()
        return SimpleNamespace(org_id="default", team_id=folder.name, directory=folder, role_ids=()) if folder in (
            host.project.resolve(), other.resolve()) else None

    seen = []
    real = claude_hook.Adapter.harness

    def harness(self, *command):
        seen.append((Path.cwd().resolve(), session_hook._directory_route(ROOT, Path(command[-1].split("=", 1)[1]))
                     if command[-1].startswith("--repo=") else None))
        with monkeypatch.context() as change:
            change.setattr(team_directories, "match_team", lambda *_: None)
            return real(self, *command)

    monkeypatch.setattr(team_directories, "match_team", match)
    monkeypatch.setattr(claude_hook.Adapter, "harness", harness)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(other))
    assert host.fire("SessionStart", session_id="another-session") == {}
    assert len(host.runs()) == 1 and seen[0][0] == host.project.resolve()
    assert Path.cwd().resolve() == other.resolve()


def test_a_deleted_project_is_still_recorded(host):
    host.prompt()
    host.fire("SessionEnd")
    other = host.project.parent / "other"
    other.mkdir()
    os.chdir(other)
    shutil.rmtree(host.project)
    host.monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(other))
    host.fire("SessionStart", session_id="another-session")
    assert len(host.runs()) == 1


def test_a_shell_write_in_a_subfolder_project_is_checked(host):
    host.git("init", "-q")
    app = host.project / "app"
    app.mkdir()
    (app / "keep").write_text("x")
    host.git("add", ".")
    host.git("commit", "-q", "-m", "start")
    host.monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(app))
    host.prompt("Review the login diff")
    (app / "a.py").write_text("written through the shell")
    host.fire("Stop")
    host.fire("SessionEnd")
    host.fire("SessionStart", session_id="another-session")
    [run] = host.runs()
    assert run["git_check"]["active"] and not run["compliant"]


def test_a_skipped_git_check_says_why(host):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt()
    host.fire("SessionEnd")
    host.fire("SessionStart", session_id="another-session")
    assert "Git check skipped: the session ended before" in host.runs()[0]["reason"]


def test_only_the_adapters_own_command_is_left_out(host):
    host.prompt()
    own = "& C:/x/python.exe -B -m pipeline.claude_hook complete --session a --outcome passed"
    for number, command in enumerate((own, "grep pipeline.claude_hook a.py", own + "; echo changed > a.py")):
        host.fire("PostToolUse", tool_name="Bash", tool_use_id=str(number), tool_input={"command": command})
    assert len(host.adapter().actions(SESSION)) == 2


def test_an_optional_heading_inside_a_required_note_stays():
    pack = ("Role: role-a\n\n## Injected Notes\n### role-a\nSee below.\n### note-c\nMUST-KEEP " + "r" * 300
            + "\n\n### note-c\n" + "c" * 900 + "\n\n## Not in Scope (Omitted)\n- z")
    reply = {"role_id": "role-a", "required_ids": [], "injected_ids": ["role-a", "note-c"], "omitted_ids": ["z"],
             "handoff": None, "pack_text": pack}
    with pytest.raises(claude_hook.HookError):
        claude_hook.fit_pack(reply, 700, Path("p.md"))


def test_parallel_records_from_separate_processes_are_all_kept(tmp_path):
    code = ("import sys, time; from pathlib import Path; from pipeline.session_hook import _append_run\n"
            "time.sleep(max(0, float(sys.argv[2]) - time.time()))\n"
            "for i in range(40): _append_run(Path(sys.argv[1]), {'id': f'{sys.argv[3]}-{i}', 'x': 'y' * 2000})")
    start = str(time.time() + 6)
    workers = [subprocess.Popen([sys.executable, "-B", "-c", code, str(tmp_path), start, str(number)]) for number in range(6)]
    assert [worker.wait(60) for worker in workers] == [0] * 6
    lines = (tmp_path / "role-runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len({json.loads(line)["id"] for line in lines}) == 240
