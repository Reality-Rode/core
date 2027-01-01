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
        monkeypatch.delenv("AI_AGENT", raising=False)  # The tests may run inside Claude Code themselves.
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

    def policy(self, tool, **arguments):
        """Return the decision for one call and its reason."""
        reply = self.fire("PreToolUse", tool_name=tool, tool_input=arguments, cwd=str(self.project))
        output = reply.get("hookSpecificOutput", {})
        return output.get("permissionDecision"), output.get("permissionDecisionReason", "")

    def assign(self, paths):
        """Hand the session to an implementer with these paths, as a coordinator does."""
        self.prompt()
        code, output = self.command("role", "--session", SESSION, "--role", "role-coordinator")
        assert code == 0, output.err
        assert session_hook.main([*self.options(), "handoff", f"--session={SESSION}", "--text=Build it", f"--repo={self.project}",
                                  f"--assigned-paths={paths}"]) == 0
        assert self.session()["role_id"] == "role-implementer"

    def command(self, *args):
        self.capsys.readouterr()
        code = claude_hook.main([*self.options(), *args])
        return code, self.capsys.readouterr()

    def adapter(self):
        return claude_hook.Adapter(argparse.Namespace(org=None, data_dir=self.data, knowledge_dir=self.knowledge, launcher=None))

    def wait_a_day(self):
        old = time.time() - claude_hook.IDLE_SECONDS - 60
        for path in (folder := self.data / "claude-sessions" / SESSION) / "state.json", folder / "actions":
            if path.exists():
                os.utime(path, (old, old))

    def runs(self):
        path = self.data / "role-runs.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def session(self, name=SESSION):
        return json.loads((self.data / "role-sessions" / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def host(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(team_directories, "_registry_path", lambda root: tmp_path / "profile/team-directories/test.json")
    return Host(tmp_path, monkeypatch, capsys)


def context(reply):
    return reply["hookSpecificOutput"]["additionalContext"]


def test_first_prompt_admits_and_returns_the_pack_in_the_wrapper(host):
    reply = host.prompt()
    saved = host.session()
    assert reply["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert saved["pack_text"] in context(reply)
    assert "Roles that the user can name:" in context(reply)
    assert "Roles that the user can name:" not in context(host.fire("SubagentStart"))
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
    host.prompt(session_id="another-session")
    assert host.runs() == []
    host.fire("Stop", session_id="another-session")
    [run] = host.runs()
    assert run["outcome"] == "unknown" and run["role_id"] == "role-implementer"
    host.fire("Stop", session_id="another-session")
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


@pytest.mark.parametrize("local", [False, True])
def test_complete_reports_other_worktree_edits(host, tmp_path, local):
    from pipeline.dashboard_export import load_live_runs

    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    other = tmp_path / "other tree"
    removed = tmp_path / "removed"
    host.git("worktree", "add", "--detach", str(other))
    host.git("worktree", "add", "--detach", str(removed))
    unrelated = tmp_path / "unrelated"
    host.git("init", "-q", str(unrelated))
    host.prompt()
    paths = [other / "src/a file.py", unrelated / "b.py", tmp_path / "c.py", removed / "d.py"]
    if local:
        paths.append(host.project / "local.py")
    for path in paths:
        path.parent.mkdir(exist_ok=True)
        path.write_text("change", encoding="utf-8")
        host.edit(path.name, path)
    host.git("worktree", "remove", "--force", str(removed))
    assert host.command("complete", "--session", SESSION, "--outcome", "passed")[0] == 0
    [run] = host.runs()
    check = run["git_check"]
    assert check["changed"] == (["local.py"] if local else [])
    assert check["reported_worktree_edits"] == [{"worktree": "other tree", "path": "src/a file.py"}]
    assert load_live_runs([host.data])[0]["git_check"] == check
    assert session_hook.show_session(SESSION, data_dir=host.data)["last_git_check"] == check


def test_an_edit_after_completion_is_not_lost(host):
    host.prompt()
    host.command("complete", "--session", SESSION, "--outcome", "passed")
    host.edit()
    host.fire("SessionEnd")
    host.fire("Stop", session_id="another-session")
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


def test_long_launcher_keeps_the_save_command_and_required_policies(host):
    host.prompt()
    adapter = host.adapter()
    adapter.launcher = ["python", "-B", "tools/" + "long folder/" * 60 + "realityrode.py", "hook"]
    state = adapter.load(SESSION)
    reply = {"role_id": "role-reviewer", "pack_text": "Required policy " + "x" * 4200}
    text = adapter.context(SESSION, state, reply)
    assert len(text) <= claude_hook.CONTEXT_LIMIT
    assert reply["pack_text"] in text
    assert adapter.command("save-chat", "--session", SESSION) in text
    assert "replace `complete`" in text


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
    with monkeypatch.context() as patch:
        patch.setattr(claude_hook, "CONTEXT_LIMIT", 1_500)
        for _ in range(2):
            assert "too long" in host.prompt()["systemMessage"]
    assert "RealityRode is active" in context(host.prompt())


def test_unreadable_input_is_reported(host, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"not json")))
    assert claude_hook.main([*host.options(), "Stop"]) == 0
    assert "could not save" in json.loads(capsys.readouterr().out)["systemMessage"]
    assert "no usable session_id" in host.prompt(session_id="../escape")["systemMessage"]


def test_quiet_drafts_are_recorded_and_live_ones_are_left_alone(host):
    host.prompt()
    host.fire("Stop", session_id="another-session")
    assert host.runs() == []
    host.wait_a_day()
    host.fire("Stop", session_id="another-session")
    assert len(host.runs()) == 1


@pytest.mark.parametrize("moved", [True, False])
def test_an_abandoned_review_is_not_blamed_for_later_changes(host, moved):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt("Review the login diff")
    if not moved:
        (host.project / "a.py").write_text("changed by the reviewer")
    host.fire("Stop")
    host.fire("SessionEnd")
    host.fire("SessionStart", session_id="another-session")
    if moved:
        (host.project / "a.py").write_text("changed later by someone else")
    host.fire("Stop", session_id="another-session")
    [run] = host.runs()
    assert run["compliant"] is moved and run["git_check"]["active"] is not moved


def test_parallel_stops_record_once(host):
    host.prompt()
    host.fire("SessionEnd")

    def stop(key):
        return host.adapter().stop({"session_id": key})

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(stop, ["first", "second"])) == [{}, {}]
    assert len(host.runs()) == 1


def test_an_interrupted_idle_sweep_does_not_wait_another_day(host, monkeypatch):
    host.prompt()
    host.wait_a_day()

    def interrupt(*args, **kwargs):
        raise SystemExit

    with monkeypatch.context() as change:
        change.setattr(claude_hook.Adapter, "_record", interrupt)
        with pytest.raises(SystemExit):
            host.adapter().stop({"session_id": "first"})
        assert host.adapter().load(SESSION)["failures"] == 1
    host.fire("Stop", session_id="second")
    assert len(host.runs()) == 1 and not host.adapter().load(SESSION)["failures"]


def test_interrupted_log_append_is_finished_by_another_chat(host, monkeypatch):
    host.prompt()
    host.fire("SessionEnd")

    def crash(*args, **kwargs):
        raise OSError("interrupted")

    with monkeypatch.context() as change:
        change.setattr(session_hook, "_append_run", crash)
        host.fire("Stop", session_id="first")
    assert host.session()["turn"] == 1 and not host.runs()
    host.fire("SessionEnd", session_id="second")
    host.fire("Stop", session_id="third")
    assert [run["id"] for run in host.runs()] == [f"run-{SESSION}-1"]


@pytest.mark.parametrize("changed", [True, False])
def test_late_record_reads_the_checkout_once(host, monkeypatch, changed):
    from pipeline import git_enforcement

    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt()
    host.fire("Stop")
    host.fire("SessionEnd")
    if changed:
        (host.project / "new").touch()
    teams = []
    monkeypatch.setattr(team_directories, "match_team", lambda root, path: teams.append(path))
    reads = []
    snapshot = git_enforcement._snapshot_at_root

    def count(*args, **kwargs):
        reads.append(1)
        return snapshot(*args, **kwargs)

    monkeypatch.setattr(git_enforcement, "_snapshot_at_root", count)
    host.fire("Stop", session_id="next")
    assert reads == [1]
    assert teams == [host.project]
    assert host.runs()[0]["git_check"]["active"] is not changed


def test_checkout_note_tracks_new_messages_and_abandonment(host):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt()

    def listed():
        other = dict(host.session(), session_id="other", claude_usage=None)
        return bool(session_hook._shared_checkout(host.data, other))

    assert listed()
    host.command("complete", "--session", SESSION, "--outcome", "passed")
    assert not listed()
    old = time.time() - 2 * claude_hook.IDLE_SECONDS
    os.utime(host.data / "role-sessions" / f"{SESSION}.json", (old, old))
    host.prompt("Continue")
    assert listed()
    host.fire("SessionEnd")
    assert not listed()


def test_an_old_record_and_draft_are_not_read_for_the_checkout_note(host, monkeypatch):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt()
    record, folder = host.data / "role-sessions" / f"{SESSION}.json", host.adapter().folder(SESSION)
    other = dict(host.session(), session_id="other", claude_usage=None)
    old = time.time() - 2 * session_hook._UNRECORDED_SECONDS
    for path in (record, *folder.iterdir()):
        os.utime(path, (old, old))
    read, real = [], Path.read_text

    def count(path, *args, **kwargs):
        read.append(path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", count)
    assert not session_hook._shared_checkout(host.data, other)
    assert record not in read and folder / "state.json" not in read
    os.utime(folder / "state.json")
    assert session_hook._shared_checkout(host.data, other)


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


@pytest.mark.parametrize("text, role", [
    ("Rename the discount function to apply_discount everywhere.", "role-implementer"),
    ("Write tests for the total function.", "role-implementer"),
    ("Run the tests and tell me if they pass.", "role-tester"),
    ("Review the cart and add comments.", "role-reviewer"),
    ("hi", "role-planner"),
    # The limit comes after the part of the message that chooses the role.
    ("Rename the discount function. " + "The shop sells many things. " * 12 + "Do not edit anything.", "role-planner"),
])
def test_a_request_for_a_change_starts_with_a_role_that_may_edit(host, text, role):
    host.prompt(text)
    assert host.session()["role_id"] == role
    assert host.policy("Write", file_path="a.py")[0] == (None if role == "role-implementer" else "deny")
    # A later task follows the same rule.
    host.command("new-task", "--session", SESSION, "--task", text)
    assert host.session(f"{SESSION}-task-2")["role_id"] == role


def test_an_organization_without_an_implementer_keeps_its_own_role(host):
    host.knowledge = host.project / "knowledge"
    shutil.copytree(ROOT / "knowledge", host.knowledge)
    (host.knowledge / "roles" / "role-implementer.md").unlink()
    workflow = host.knowledge / "workflows" / "feature-delivery.md"
    if workflow.exists():
        workflow.write_text(workflow.read_text(encoding="utf-8").replace("role-implementer", "role-coordinator"), encoding="utf-8")
    assert "Role: role-planner" in context(host.prompt("Rename the discount function."))


FIRST_REQUEST = "Fix the total function in old.py"


@pytest.mark.parametrize("first", [
    "/realityrode:check", "/realityrode:repair", "/realityrode:complete passed", "/realityrode:handoff fix the rest", "hi",
    "Hello, are you working?", "Here is the log:\nFix the total function\nreview the login diff", "Use /realityrode:repair to repair it",
])
def test_the_first_message_that_asks_for_something_chooses_the_role(host, first):
    host.prompt(first)
    assert host.session()["role_id"] == "role-planner"
    # Until then the limits of the default role apply.
    assert host.policy("Write", file_path="old.py")[0] == "deny"
    assert host.policy("Bash", command="touch old.py")[0] == "ask"
    assert host.prompt("thanks") == {}
    assert host.policy("Write", file_path="old.py")[0] == "deny"
    reply = host.prompt(FIRST_REQUEST)
    assert host.session()["role_id"] == "role-implementer" and host.session()["pack_text"] in context(reply)
    assert host.policy("Write", file_path="old.py")[0] is None
    # That happens once. Later messages keep the role, as they do when the first message chose it.
    assert host.prompt("Review the login diff") == {} and host.prompt("Plan the next milestone") == {}
    assert host.session()["role_id"] == "role-implementer"


def test_a_request_next_to_the_check_still_chooses_the_role(host):
    host.prompt("/realityrode:check " + FIRST_REQUEST)
    assert host.session()["role_id"] == "role-implementer"


@pytest.mark.parametrize("request_text", [FIRST_REQUEST + ", then run /realityrode:complete", "Fix the typo in the docs of /realityrode:repair",
                                          "Can you fix the total function?", "Hi, please fix the total function.",
                                          "Hi!\n\nPlease fix the total function in old.py", "Hi Claude, fix the total function in old.py",
                                          "I want you to fix the total function in old.py", "I'd like you to implement the login form",
                                          "Let's implement the login form", "We need to fix the total function in old.py",
                                          "Please can you fix the total function in old.py", "Go ahead and implement the login form",
                                          "Build the login form", FIRST_REQUEST + "\n\n- Keep the name.\n- Add a test."])
def test_a_request_that_mentions_a_command_chooses_the_role(host, request_text):
    host.prompt(request_text)
    assert host.session()["role_id"] == "role-implementer"
    for name in ("one", "two"):  # The same text as a second message.
        host.prompt("hi", session_id=name)
    host.prompt(request_text, session_id="two")
    assert host.session("one")["role_id"] == "role-planner" and host.session("two")["role_id"] == "role-implementer"


@pytest.mark.parametrize("first", ["Plan the next milestone", "Review the login diff", "Don't change anything.", "hi, read only please",
                                   "/realityrode:check Do not edit any files.", "/realityrode:repair Do not edit any files.",
                                   "/realityrode:complete passed. Don't change anything.", "/realityrode:handoff read only please",
                                   "/realityrode:check /realityrode:workflow Do not edit any files.",
                                   "Review the login diff, then run /realityrode:complete",
                                   "Review the docs of /realityrode:handoff. Do not edit any files."])
def test_a_role_or_limit_from_the_first_message_stays(host, first):
    host.prompt(first)
    before = host.session()
    assert "edit-code" in before["forbidden"]
    assert host.prompt(FIRST_REQUEST) == {} and host.session() == before


@pytest.mark.parametrize("limit", ["Don't change anything yet.", "Fix the total function, but do not edit any files.",
                                   "Plan the next milestone", "<b>Note</b> do not edit any files.", "```\nlog\n```\nDo not edit any files.",
                                   "<log>a</log>\nDo not edit any files.\n<log>b</log>", "<log>still open\nDo not edit any files.",
                                   FIRST_REQUEST + "\n<constraints>\nDo not edit any files.\n</constraints>",
                                   FIRST_REQUEST + "\n> Do not edit any files.", FIRST_REQUEST + "\n<p>a\nDo not edit any files.\n<pre>x</pre>",
                                   FIRST_REQUEST + "\n<a>x</ab\nDo not edit any files.\nx -> y"])
def test_a_later_limit_or_plan_also_ends_the_choice(host, limit):
    host.prompt("hi")
    host.prompt(limit)
    assert host.policy("Write", file_path="old.py")[0] == "deny"
    host.prompt(FIRST_REQUEST)
    assert host.policy("Write", file_path="old.py")[0] == "deny"


@pytest.mark.parametrize("text", [
    "```\nFix the total function in old.py\n```", "<pasted_content id=\"1\">\nFix the total function\n</pasted_content>",
    "<local-command-stdout>Fix the total function", "> Fix the total function in old.py", "The output says:\nFix the total function",
    "<task-notification>Fix the total function</task-notification>", "/realityrode:repair Fix the total function",
    "~~~\nFix the total function in old.py\n~~~", "Log:\r\nFix the total function in old.py\r\n",
    "<a><a>x</a> Fix the total function</a>", "<message from=\"x\">\nhello\n</message>\nFix the total function in old.py",
    "<a b=\">\">x</a>\nFix the total function", "Result: <stdout>Fix the total function", "<?xml version=\"1.0\"?>\nFix the total function",
    "[SYSTEM NOTIFICATION - NOT USER INPUT]\nFix the total function in old.py", "Stop hook feedback:\n- Tests fail: fix the login bug in old.py",
    "This session is being continued from a previous conversation.\nImplement the login form", "The output says:\nline one\n\nFix the total function",
    "> quoted\nFix the total function", "\"Fix the total function in old.py\"", "| Fix the total function | yes |",
    "<pasted_content>\nReview the login diff. Do not edit any files.\n</pasted_content>", "> Do not edit any files.",
    "<local-command-stdout>Scan finished. Do not edit any files.</local-command-stdout>",
    FIRST_REQUEST + "\nWait, show me the plan first.", "Update the header color in app.css.\nTell me your thoughts first.",
    "thanks for the review", "Let's discuss the login form", "How would you implement a cache?", "What does the implement step do?", "Can you explain the bug in the login code?",
])
def test_text_that_the_user_did_not_type_does_not_choose_the_role(host, text):
    host.prompt("hi")
    before = host.session()
    assert host.prompt(text) == {} and host.session() == before
    host.prompt(FIRST_REQUEST)
    assert host.session()["role_id"] == "role-implementer"


def test_a_role_that_something_else_chose_stays(host):
    host.prompt("hi")
    assert host.command("role", "--session", SESSION, "--role", "role-reviewer")[0] == 0
    host.prompt(FIRST_REQUEST)
    assert host.session()["role_id"] == "role-reviewer"


def test_a_role_changed_outside_the_hook_stays(host):
    host.prompt("hi")
    assert session_hook.main([*host.options(), "switch", f"--session={SESSION}", "--role=role-coordinator", f"--repo={host.project}"]) == 0
    host.prompt(FIRST_REQUEST)
    assert host.session()["role_id"] == "role-coordinator"


def test_an_agents_message_does_not_choose_the_role(host):
    host.prompt("hi")
    host.prompt(FIRST_REQUEST, agent_id=AGENT)
    assert host.session()["role_id"] == "role-planner"


@pytest.mark.parametrize("tool", ["CronCreate", "ScheduleWakeup"])
def test_a_chat_that_schedules_messages_keeps_its_role(host, tool):
    """A scheduled message arrives like the user's, so the chat could give itself edit rights."""
    host.prompt("hi")
    host.fire("PostToolUse", tool_name=tool, tool_use_id="later", tool_input={"prompt": FIRST_REQUEST})
    host.prompt(FIRST_REQUEST)
    assert host.session()["role_id"] == "role-planner" and host.policy("Write", file_path="old.py")[0] == "deny"


def test_the_next_message_brings_instructions_that_did_not_arrive(host, monkeypatch):
    host.prompt("hi")
    real = claude_hook.fit_pack
    monkeypatch.setattr(claude_hook, "fit_pack", lambda *args: (_ for _ in ()).throw(claude_hook.HookError("stopped here")))
    assert "stopped here" in host.prompt(FIRST_REQUEST)["systemMessage"]
    monkeypatch.setattr(claude_hook, "fit_pack", real)
    assert "Role: role-implementer" in context(host.prompt("Continue"))


def test_a_large_paste_is_read_quickly(host):
    host.prompt("hi")
    started = time.monotonic()
    host.prompt("parse List<int> value ok\n" * 12_000)
    host.prompt("<td>x<br>\n" * 20_000)
    assert time.monotonic() - started < 20


def test_work_before_the_choice_is_judged_under_the_default_role(host):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt("hi")
    (host.project / "src").mkdir()
    (host.project / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    host.edit()
    host.prompt(FIRST_REQUEST)
    [run] = host.runs()
    assert run["role_id"] == "role-planner" and not run["compliant"]


def test_a_refused_automatic_change_keeps_the_limits(host, monkeypatch):
    host.prompt("hi")
    real = claude_hook.Adapter.harness
    monkeypatch.setattr(claude_hook.Adapter, "harness", lambda self, *command: (
        {"ok": False, "error": "refused here"} if command[0] == "switch" else real(self, *command)))
    assert "refused here" in context(host.prompt(FIRST_REQUEST))
    assert host.policy("Write", file_path="old.py")[0] == "deny"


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
    host.fire("Stop", session_id="another-session")
    assert host.runs() == []


def test_an_interrupted_record_is_not_repeated(host, monkeypatch):
    host.prompt()
    host.edit()
    host.fire("SessionEnd")
    with monkeypatch.context() as change:
        change.setattr(claude_hook.Adapter, "_clear", lambda *_: (_ for _ in ()).throw(PermissionError("in use")))
        assert "try again" in host.fire("Stop", session_id="another-session")["systemMessage"]
    assert len(host.runs()) == 1
    assert host.fire("Stop", session_id="another-session") == {}
    assert len(host.runs()) == 1
    # Work after the interruption still gets a record.
    host.edit("later")
    host.fire("Stop", session_id="another-session")
    assert len(host.runs()) == 2


def test_drafts_that_cannot_be_recorded_do_not_block_others(host):
    for number in range(4):
        host.prompt(session_id=f"s{number}")
        claude_hook.session_end.mark(host.adapter().folder(f"s{number}"))
    for number in range(3):
        (host.data / "role-sessions" / f"s{number}.json").unlink()
    messages = [host.fire("Stop", session_id="another-session").get("systemMessage", "") for _ in range(4)]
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
    assert host.fire("Stop", session_id="another-session") == {}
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
    host.fire("Stop", session_id="another-session")
    assert host.runs() == []  # The folder can still come back.
    host.wait_a_day()
    host.fire("Stop", session_id="another-session")
    assert len(host.runs()) == 1


@pytest.mark.parametrize("command", ("sweep", "complete"))
@pytest.mark.parametrize("replied", (False, True))
def test_a_record_says_that_the_project_is_gone(host, monkeypatch, command, replied):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt()
    if replied:
        host.fire("Stop")
    host.fire("SessionEnd")
    os.chdir(host.project.parent)
    shutil.rmtree(host.project, onexc=lambda remove, path, _: (os.chmod(path, 0o700), remove(path)))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(host.project.parent))
    if command == "complete":
        assert host.command("complete", "--session", SESSION, "--outcome", "unknown")[0] == 0
    else:
        host.wait_a_day()
        host.fire("Stop", session_id="another-session")
    [run] = host.runs()
    assert "Git check skipped: the project folder no longer exists" in run["reason"] and run["compliant"]


def test_a_folder_that_comes_back_is_still_checked(host, monkeypatch):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt("Review the login diff")
    (host.project / "b.txt").write_text("added by the reviewer")
    host.fire("Stop")
    host.fire("SessionEnd")
    os.chdir(host.project.parent)
    away = host.project.rename(host.project.with_name("away"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(host.project.parent))
    host.fire("Stop", session_id="another-session")
    assert host.runs() == []
    away.rename(host.project)
    host.fire("Stop", session_id="another-session")
    [run] = host.runs()
    assert run["git_check"]["active"] and not run["compliant"]


@pytest.mark.parametrize("teams", (False, True))
def test_a_deleted_project_inside_a_checkout_is_still_recorded(host, monkeypatch, teams):
    """Whether the installation has team folders must not matter to a folder that had no team."""
    assigned = host.project.parent / "assigned"
    assigned.mkdir()
    monkeypatch.setattr(team_directories, "_prepare", lambda *_, **__: True)
    monkeypatch.setattr(team_directories.store, "_load", lambda *_: {"example": {"team": [str(assigned)]}} if teams else {})
    (host.project.parent / ".git").mkdir()
    host.prompt()
    host.fire("SessionEnd")
    os.chdir(host.project.parent)
    shutil.rmtree(host.project)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(host.project.parent))
    host.wait_a_day()
    assert "systemMessage" not in host.fire("Stop", session_id="another-session")
    assert len(host.runs()) == 1


def test_a_task_that_was_given_up_can_still_be_completed(host, monkeypatch):
    host.prompt()
    host.edit()
    host.fire("SessionEnd")
    os.chdir(host.project.parent)
    shutil.rmtree(host.project)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(host.project.parent))
    host.wait_a_day()
    with monkeypatch.context() as broken:
        broken.setattr(session_hook, "_directory_route", lambda *_: (_ for _ in ()).throw(ValueError("refused")))
        for _ in range(claude_hook.SWEEP_ATTEMPTS):
            reply = host.fire("Stop", session_id="another-session")
    assert "gave up recording 1" in reply["systemMessage"]
    assert "systemMessage" not in host.fire("Stop", session_id="another-session") and host.runs() == []
    assert host.command("complete", "--session", SESSION, "--outcome", "unknown")[0] == 0
    [run] = host.runs()
    assert run["outcome"] == "unknown"


def test_the_harness_loads_where_git_is_not_on_the_path(tmp_path):
    environment = {name: os.environ[name] for name in ("SystemRoot",) if name in os.environ}
    script = "import sys; sys.path[:0] = sys.argv[1:]; import pipeline.session_hook, pipeline.team_directories"
    packages = [str(ROOT / "packages" / name / "src") for name in ("pipeline", "knowledge", "harness", "metrics", "closedloop", "runtime")]
    result = subprocess.run([sys.executable, "-I", "-B", "-c", script, *packages], cwd=tmp_path, text=True, capture_output=True,
                            env={**environment, "PATH": str(tmp_path)}, timeout=60)
    assert result.returncode == 0, result.stderr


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
    host.fire("Stop", session_id="another-session")
    [run] = host.runs()
    assert run["git_check"]["active"] and not run["compliant"]


def test_a_skipped_git_check_says_why(host):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.prompt()
    host.fire("SessionEnd")
    host.fire("Stop", session_id="another-session")
    assert "Git check skipped: the session ended before" in host.runs()[0]["reason"]


def test_only_the_adapters_own_command_is_left_out(host):
    host.prompt()
    own = "& " + host.adapter().command("complete", "--session a", "--outcome passed")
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


REVIEW = "Review the login diff"


@pytest.mark.parametrize("tool", ["Edit", "Write", "MultiEdit", "NotebookEdit"])
def test_a_reviewer_may_not_edit(host, tool):
    host.prompt(REVIEW)
    assert host.session()["role_id"] == "role-reviewer"
    decision, reason = host.policy(tool, file_path=str(host.project / "a.py"))
    assert decision == "deny" and "role-reviewer may not edit" in reason and "ask the user" in reason


def test_a_role_without_limits_is_left_to_claude_code(host):
    host.prompt()
    assert host.policy("Edit", file_path=str(host.project / "a.py")) == (None, "")
    assert host.policy("Bash", command="make > log") == (None, "")
    assert host.policy("mcp__files__write") == (None, "")


def test_a_role_change_applies_to_the_next_call(host):
    host.prompt(REVIEW)
    assert host.policy("Edit", file_path="a.py")[0] == "deny"
    host.command("role", "--session", SESSION, "--role", "role-implementer")
    assert host.policy("Edit", file_path="a.py")[0] is None


def test_limits_follow_the_records_when_they_move(host, tmp_path):
    host.prompt()
    assert host.policy("Edit", file_path="a.py")[0] is None
    old, new = host.data, tmp_path / "live records" / "default" / "data"
    shutil.copytree(old, new)
    (old.parent / ".records-location.json").write_text("{}")
    host.data = new
    path = new / "role-sessions" / f"{SESSION}.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "forbidden": ["edit-code"]}))
    assert host.policy("Edit", file_path="a.py")[0] == "deny"
    shutil.rmtree(old)
    assert host.policy("Edit", file_path="a.py")[0] == "deny"


def test_an_agent_has_the_limits_of_its_own_role(host):
    host.prompt()
    host.fire("SubagentStart", agent_type="code-reviewer")
    child = host.fire("PreToolUse", sample="PreToolUse.subagent")
    assert child["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert host.fire("PreToolUse") == {}


@pytest.fixture
def agent(host):
    """Start a general agent and return the decision for its edit."""
    def edit(path="a.py"):
        host.fire("SubagentStart", agent_type="general-purpose")
        reply = host.fire("PreToolUse", sample="PreToolUse.subagent", tool_name="Write", cwd=str(host.project),
                          tool_input={"file_path": path})
        return reply.get("hookSpecificOutput", {}).get("permissionDecision")
    return edit


def test_an_agent_of_a_session_that_only_explains_may_not_edit(host, agent):
    host.prompt("Explain what the cart does. Don't edit anything.")
    assert agent() == "deny"


def test_an_agent_follows_the_parents_role_after_a_handoff(host, agent):
    host.prompt()
    assert session_hook.main([*host.options(), "handoff", f"--session={SESSION}", "--text=Check it", f"--repo={host.project}"]) == 0
    assert host.session()["role_id"] != "role-implementer" and host.policy("Write", file_path="a.py")[0] == "deny"
    assert agent() == "deny"
    assert host.session(CHILD)["role_id"] == host.session()["role_id"]


def test_an_agent_works_inside_the_parents_assigned_paths(host, agent):
    host.git("init", "-q")
    host.assign("src/")
    assert agent("src/a.py") is None
    assert host.session(CHILD)["role_id"] == "role-implementer" and not host.session(CHILD).get("assigned_paths")
    assert agent("other.py") == "deny"
    # A later change to the parent also reaches an agent that is already running.
    saved = host.data / "role-sessions" / f"{SESSION}.json"
    saved.write_text(json.dumps(host.session() | {"assigned_paths": ["docs/"]}))
    assert agent("src/a.py") == "deny" and agent("docs/a.md") is None
    saved.write_text(json.dumps(host.session() | {"cancelled": True}))
    assert agent("docs/a.md") == "deny"


def test_a_reviewing_agent_stays_read_only_beside_a_documentation_assignment(host):
    host.prompt()
    host.fire("SubagentStart", agent_type="code-reviewer")
    saved = host.data / "role-sessions" / f"{SESSION}.json"
    saved.write_text(json.dumps(host.session() | {"docs_only": True, "assigned_paths": ["docs/"]}))
    child = host.fire("PreToolUse", sample="PreToolUse.subagent", tool_name="Write", tool_input={"file_path": "docs/a.md"})
    assert child["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_an_edit_needs_an_assigned_path(host):
    host.git("init", "-q")
    host.assign("src/,docs/guide.md")
    (host.project / "src").mkdir()
    for path in ("src/a.py", "src/new/b.py", "docs/guide.md", "docs/../src/a.py", str(host.project / "src" / "a.py")):
        assert host.policy("Edit", file_path=path)[0] is None, path
        assert host.policy("NotebookEdit", notebook_path=path)[0] is None, path
    for path in ("README.md", "src/../README.md", "srcs/a.py", "docs/other.md", str(host.project.parent / "src" / "a.py"),
                 "../project folder/README.md", ""):
        decision, reason = host.policy("Write", file_path=path)
        assert decision == "deny" and "src/" in reason, path


@pytest.mark.skipif(os.name != "nt", reason="Windows paths")
def test_windows_spellings_of_a_path_are_the_same_file(host):
    host.git("init", "-q")
    host.assign("src/")
    (host.project / "src").mkdir()
    (host.project / "other").mkdir()
    full = str(host.project)
    for path in (f"{full}\\SRC\\a.py".swapcase(), f"{full.replace(chr(92), '/')}/src/a.py"):
        assert host.policy("Edit", file_path=path)[0] is None, path
    for path in (f"{full}\\src\\..\\other\\a.py", f"{full}\\OTHER\\a.py", f"{full}\\src\\a.py:hidden"):
        assert host.policy("Edit", file_path=path)[0] == "deny", path


def test_a_link_does_not_widen_the_assigned_paths(host):
    host.git("init", "-q")
    host.assign("src/")
    (host.project / "src").mkdir()
    (host.project / "secret").mkdir()
    link = host.project / "src" / "link"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(host.project / "secret")], check=True, capture_output=True)
    else:
        link.symlink_to(host.project / "secret")
    assert host.policy("Write", file_path=str(link / "a.py"))[0] == "deny"


def test_paths_are_relative_to_the_top_of_the_repository(host):
    host.git("init", "-q")
    app = host.project / "app"
    app.mkdir()
    host.monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(app))
    host.assign("app/src/")
    assert host.policy("Write", file_path=str(app / "src" / "a.py"))[0] is None
    assert host.policy("Write", file_path=str(host.project / "src" / "a.py"))[0] == "deny"


@pytest.mark.parametrize("command", [
    "git diff main | head -20", "git status && git log --oneline -5", "cat src/a.py", "rg -n 'a b' src 2>/dev/null",
    "Get-Content src/a.py", "ls -la; pwd", "git diff 2>&1", 'rg "foo|bar" src', 'git log --format="%h | %s"',
    "git --no-pager diff", 'grep -rn "def f(" src', "git branch --show-current", "git show --stat 2> /dev/null",
    "sed -n '1,80p' src/a.py", "nl -ba src/a.py | sed -n 5p", "find . -name '*.py' -not -path './data/*'",
    "find src -maxdepth 2 -type f | head", "git diff HEAD^ -- src", "Get-Content -Raw src/a.py | Select-Object -First 80",
    "Get-ChildItem -Recurse -File | Sort-Object Length | Select-Object FullName,Length | Format-Table",
    "git status --short --branch; git branch -a; git remote; git ls-files | Select-Object -First 50",
    "git -C . status", "git branch", "git branch -vv --all", "git branch --list", "git remote -v",
])
def test_a_reviewer_can_read_through_the_shell(host, command):
    host.prompt(REVIEW)
    assert host.policy("Bash", command=command)[0] is None
    assert host.policy("PowerShell", command=command)[0] is None


@pytest.mark.parametrize("command", [
    "echo x > a.py", "git commit -m x", "git diff --output=a", "git diff --outp a", 'git diff "--out"put=a',
    "git diff --out\\put=a", "git diff --ext-diff", "git grep -Oless x", "git grep --open-files-in-pager=x y", "rg --pre x y",
    "cat a | tee b", "cat a & rm b", "cat $(rm a)", "cat `rm a`", "cat a\nrm b", "ls;", "", "sed -i s/a/b/ a", "find . -delete",
    "sed -n 1p -i a", "sed -n '1p' \"-\"i a", "sed -n '1,5w b' a", "sed -n 1e a", "sed -n -f a b", "sed -n 1p *", "sed 1p a", "sed -n",
    "find . -exec rm a", "find . -name a '-delete'", "find . -fprint a", "find *", "find \\-delete", "find . -ok rm a",
    "Get-Content a | Select-Object { rm b }", "Get-Content a | Out-File b", "sort -o a b",
    "sed -n 1p a,-i", "sed -n 1p 'a',-i", "sed -n 1p a,'-i'", "find .,-delete", "find . -name a,-delete", "git diff a,--output=b",
    "rg x a,--pre=b", "sed -n 1p ^-i a", "find . ^-delete", "git diff --o^utput=a", "git diff ^--output=a",
    "pytest -p example", "cat a 2>b", "cat a 2>&1x", "Get-Content a | Set-Content b", "ls (rm a)", "& rm a",
    # Quotes that end earlier in one shell than in another, or that still run something.
    'echo \\"; rm x; echo "a"', 'echo "a\u201d; rm x; echo \u201cb"', 'echo "$(rm x)"', 'echo "a" ; rm x ; echo "b"',
    "echo \"it's\"; rm x; echo 'a'", 'git log --% "a\' | rm x \'"', "git branch new", "git branch --show-current new",
    "git branch -D old", "git branch -a -d old", "git branch -m new", "git branch -r -d origin/old", "git branch -av new",
    "git remote add x y", "git remote -v update", "git remote prune origin", "git branch --edit-description",
    "git --no-pager commit", 'git diff "--output=a|b"', 'echo "a; rm x',
])
def test_the_user_decides_about_other_shell_commands(host, command):
    host.prompt(REVIEW)
    for tool in ("Bash", "PowerShell", "Monitor"):
        decision, reason = host.policy(tool, command=command)
        assert decision == "ask" and "role-reviewer" in reason


def test_a_limited_session_can_finish_but_not_lift_its_limits(host):
    own = host.adapter().command
    host.prompt(REVIEW)
    finish = own("complete", "--session", SESSION, "--outcome", "passed")
    for command in (finish, "& " + finish, own("check")):
        assert host.policy("Bash", command=command)[0] is None
    lift = own("role", "--session", SESSION, "--role", "role-implementer")
    for command in (lift, finish + " > a.py", finish + "; rm a", finish.replace("complete", "completely")):
        assert host.policy("Bash", command=command)[0] == "ask"
    host.command("complete", "--session", SESSION, "--outcome", "passed")
    host.assign("src/")
    assert host.policy("Bash", command=lift)[0] is None  # Already the implementer in src/.
    assert host.policy("Bash", command=lift.replace("role-implementer", "role-reviewer"))[0] is None
    assert host.policy("Bash", command="pytest > log")[0] is None


def test_unknown_tools_are_the_users_decision(host):
    host.prompt(REVIEW)
    for tool in ("mcp__files__write", "mcp__other__search", "REPL", "SomethingNew", "mcp__realityrode-knowledge__propose"):
        assert host.policy(tool)[0] == "ask"
    for tool in ("Read", "Agent", "StructuredOutput", "mcp__realityrode-knowledge__search",
                 "mcp__plugin_realityrode_realityrode-knowledge__retrieve"):
        assert host.policy(tool)[0] is None


def test_edits_are_refused_when_the_limits_are_unknown(host, monkeypatch):
    assert host.policy("Edit", file_path="a.py")[0] == "deny"  # Not admitted.
    assert host.policy("Bash", command="make")[0] == "ask"
    assert host.policy("Bash", command="git status")[0] is None
    host.prompt()
    assert host.policy("Edit", file_path="a.py")[0] is None
    saved = host.data / "role-sessions" / f"{SESSION}.json"
    text = saved.read_text(encoding="utf-8")
    monkeypatch.setattr(claude_hook, "FILE_WAIT_SECONDS", 0.1)
    for damaged in ("", "[]", "{"):
        saved.write_text(damaged)
        decision, reason = host.policy("Edit", file_path="a.py")
        assert decision == "deny" and "could not be checked" in reason
    saved.unlink()
    assert host.policy("Edit", file_path="a.py")[0] == "deny"
    saved.write_text(json.dumps({**json.loads(text), "cancelled": True}))
    assert host.policy("Edit", file_path="a.py")[0] == "deny"


@pytest.mark.parametrize("path,decision", [("docs/a.md", None), ("docs/tests/a.md", "deny"), ("docs/a.py", "deny"), ("a.md", "deny")])
def test_a_documentation_assignment_allows_only_documents(host, path, decision):
    host.prompt(REVIEW)
    saved = host.data / "role-sessions" / f"{SESSION}.json"
    state = host.session() | {"docs_only": True, "assigned_paths": ["docs/"], "studio_project": str(host.project)}
    saved.write_text(json.dumps(state))
    assert host.policy("Write", file_path=path)[0] == decision


def test_a_folder_assigned_without_a_final_slash_can_be_edited(host):
    host.git("init", "-q")
    host.assign("src/game,notes.md")
    for path in ("src/game/a.py", "src/game/levels/one.py", "notes.md"):
        assert host.policy("Write", file_path=path)[0] is None, path
    for path in ("src/game2/a.py", "src/a.py", "notes.md.bak"):
        assert host.policy("Write", file_path=path)[0] == "deny", path


def test_a_read_only_session_is_told_so_in_its_notes(host):
    host.prompt()
    adapter = host.adapter()
    state = adapter.load(SESSION)
    reply = adapter.show(SESSION, state)
    assert "read-only" not in adapter.context(SESSION, state, reply)
    assert "This session is read-only" in adapter.context(SESSION, state, reply | {"assigned_paths": []})
    paths = {"assigned_paths": ["docs/"], "forbidden": ["edit-code"]}
    assert "This session is read-only" in adapter.context(SESSION, state, reply | paths)
    assert "Edit only these" in adapter.context(SESSION, state, reply | paths | {"docs_only": True})


def test_assign_requires_a_studio_ticket(host):
    host.prompt()
    command = host.adapter().command("assign", "--session", SESSION, '--paths "src/units/,tests/"')
    decision, reason = host.policy("Bash", command=command)
    assert decision == "deny" and "Studio ticket" in reason
    for other in ("$folder", "`pwd`", "src/;echo x", "src/ > file"):
        assert "could go around" in host.policy("Bash", command=command.replace("tests/", other))[1]
    assert host.policy("Bash", command="python -m pipeline.session_hook assign --session x --assigned-paths src/")[0] == "ask"
    assert host.policy("Bash", command="git grep assign integrations/codex/realityrode.py")[0] is None
    before = host.session()
    code, output = host.command("assign", "--session", SESSION, "--paths", "src/")
    assert code == 1 and "Studio ticket" in output.err
    assert host.session() == before and not host.runs()


def test_agent_needs_its_parents_ticket_assignment(host):
    host.prompt()
    host.fire("SubagentStart", agent_type="general-purpose")
    saved = host.data / "role-sessions" / f"{SESSION}.json"
    parent = host.session() | {"studio_project": str(host.project), "studio_mode": "ticket", "assigned_paths": []}

    def reason(**changes):
        saved.write_text(json.dumps(parent | changes), encoding="utf-8")
        reply = host.fire("PreToolUse", sample="PreToolUse.subagent", tool_name="Write", cwd=str(host.project),
                          tool_input={"file_path": "a.py"})
        return reply["hookSpecificOutput"]["permissionDecisionReason"]

    assert f"assign --session {SESSION} --paths" in reason()
    assert f"assign --session {SESSION} --paths" in reason(assigned_paths=["src/"])
    for changes in ({"forbidden": ["edit-code"]}, {"studio_mode": "workflow"}, {"cancelled": True}):
        assert "assign --session" not in reason(**changes)


def test_a_studio_step_without_paths_is_read_only(host):
    host.prompt()
    saved = host.data / "role-sessions" / f"{SESSION}.json"
    saved.write_text(json.dumps(host.session() | {"assigned_paths": [], "studio_project": str(host.project)}))
    assert host.policy("Write", file_path="a.py")[0] == "deny"


def test_a_shell_write_outside_the_assigned_paths_is_reported(host):
    host.git("init", "-q")
    host.git("commit", "-q", "--allow-empty", "-m", "start")
    host.assign("src/")
    assert host.policy("Bash", command="make")[0] is None
    (host.project / "other.py").write_text("written through the shell")
    host.command("complete", "--session", SESSION, "--outcome", "unknown")
    run = host.runs()[-1]
    assert run["git_check"]["violations"] == ["assigned-paths"] and not run["compliant"]


@pytest.mark.parametrize("agent,admitted", [
    ("claude-code_2-1-294_harness", False), ("claude-code_2-1-295_harness", True), ("claude-code_3-0-0_harness", True), ("", True),
])
def test_an_old_claude_code_is_refused(host, monkeypatch, agent, admitted):
    monkeypatch.setenv("AI_AGENT", agent)
    reply = host.prompt()
    assert ("RealityRode is active" in context(reply)) is admitted
    assert ("2.1.295 or later" in context(reply)) is not admitted


def test_an_admitted_session_is_refused_after_a_downgrade(host, monkeypatch):
    host.prompt()
    monkeypatch.setenv("AI_AGENT", "claude-code_2-1-200_harness")
    assert "2.1.295 or later" in context(host.fire("SessionStart"))
    decision, reason = host.policy("Edit", file_path="a.py")
    assert decision == "deny" and "2.1.295 or later" in reason


def test_a_draft_without_the_session_file_is_repaired(host):
    host.prompt()
    path = host.data / "claude-sessions" / SESSION / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    del state["session_file"]
    path.write_text(json.dumps(state))
    assert host.policy("Edit", file_path="a.py")[0] is None
    assert json.loads(path.read_text(encoding="utf-8"))["session_file"]


def test_policy_checks_and_harness_saves_do_not_break_each_other(host):
    host.prompt()
    state, adapter = host.session(), host.adapter()
    event = {"hook_event_name": "PreToolUse", "session_id": SESSION, "tool_name": "Edit",
             "tool_input": {"file_path": "a.py"}, "cwd": str(host.project)}
    with ThreadPoolExecutor(1) as pool:
        saves = pool.submit(lambda: [session_hook._save_state(host.data, SESSION, dict(state), atomic=turn % 2 == 0)
                                     for turn in range(100)])
        checks = 0
        while not saves.done() or not checks:
            assert adapter.policy(event) == {}
            checks += 1
        saves.result()


def test_every_edit_tool_counts_as_an_edit_in_the_record(host):
    assert {tool.lower() for tool in claude_hook._EDIT_TOOLS} <= session_hook.EDIT_TOOLS
    assert session_hook.map_tool_action("NotebookEdit", "a.ipynb") == ("edit-code a.ipynb", False)


def test_a_policy_check_does_not_load_the_harness(host):
    host.prompt(REVIEW)
    event = json.loads((SAMPLES / "PreToolUse.json").read_text(encoding="utf-8"))
    code = ("import sys\nfrom pipeline import claude_hook\nclaude_hook.main(sys.argv[1:])\n"
            "assert 'pipeline.session_hook' not in sys.modules")
    run = subprocess.run([sys.executable, "-B", "-c", code, *host.options(), "PreToolUse"], input=json.dumps(event),
                         capture_output=True, text=True)
    assert run.returncode == 0 and '"deny"' in run.stdout, run.stderr


def test_only_the_reply_reaches_claude_code(host, monkeypatch):
    host.prompt(REVIEW)
    real = claude_hook.Adapter.policy
    monkeypatch.setattr(claude_hook.Adapter, "policy", lambda *args: print("a stray message") or real(*args))
    assert host.policy("Edit", file_path="a.py")[0] == "deny"


def test_a_handoff_records_the_work_and_applies_the_next_roles_limits(host):
    host.git("init", "-q")
    host.prompt()
    host.command("role", "--session", SESSION, "--role", "role-coordinator")
    before = len(host.runs())
    code, output = host.command("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Build it",
                                "--assigned-paths", "src/")
    assert code == 0 and "Build it" in output.out and '["src/"]' in output.out
    assert host.runs()[before]["role_id"] == "role-coordinator" and host.runs()[before]["outcome"] == "passed"
    assert "realityrode:rr-implementer" in output.out and "## Injected Notes" not in output.out
    assert host.session()["role_id"] == "role-coordinator"
    assert host.policy("Edit", file_path="src/a.py")[0] == "deny"
    agent = {"agent_type": "realityrode:rr-implementer", "agent_id": AGENT}
    assert "Build it" in context(host.fire("SubagentStart", **agent))
    child = host.session(CHILD)
    assert child["role_id"] == "role-implementer" and child["step"] == 2
    assert child["workflow_run_id"] == SESSION and child["assigned_paths"] == ["src/"]
    assert "role_changes" not in child
    call = {"tool_name": "Edit", "cwd": str(host.project), **agent}
    assert host.fire("PreToolUse", tool_input={"file_path": "src/a.py"}, **call) == {}
    assert host.fire("PreToolUse", tool_input={"file_path": "a.py"}, **call)["hookSpecificOutput"]["permissionDecision"] == "deny"
    host.fire("SubagentStop", **agent)
    assert host.runs()[-1]["role_id"] == "role-implementer" and CHILD in host.runs()[-1]["id"]


def test_the_last_handoff_publishes_nothing_and_ends_edit_rights(host, monkeypatch):
    calls = []
    monkeypatch.setattr(session_hook, "run_on_complete", lambda *args, **options: calls.append(options["mode"]))
    host.git("init", "-q")
    host.prompt()
    for _ in range(9):
        code, output = host.command("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Next")
        assert code == 0, output.err
        if "workflow is complete" in output.out:
            break
        role = host.session()["delegated"]["role"]
        assert host.command("role", "--session", SESSION, "--role", role)[0] == 0
    assert host.session()["completed"] and set(calls) <= {"dry_run"}
    assert host.policy("Edit", file_path="a.py")[0] == "deny"
    assert host.command("new-task", "--session", SESSION, "--task", "Implement the next form")[0] == 0
    assert host.policy("Edit", file_path="a.py")[0] is None


def test_the_plugins_commands_are_the_adapters_own(host):
    launcher = ["python", "-I", "-B", str(host.project / "realityrode.py"), "--checkout=a b", "hook"]
    adapter = claude_hook.Adapter(argparse.Namespace(org="default", data_dir=host.data, knowledge_dir=None, launcher=launcher))
    finish = adapter.command("complete", "--session x", "--outcome passed")
    assert finish.count("--org") == 0 and "'--checkout=a b'" in finish and "\\" not in finish
    assert adapter._own_call(finish) and adapter._own_call("& " + finish)
    assert not any(adapter._own_call(text) for text in (finish + "; rm a", "rm a " + finish, "echo $(rm a) x/realityrode.py b"))
    assert adapter._only_records(finish) and not adapter._only_records(finish + "; rm a")
    host.assign("src/")
    change = adapter.command("role", "--session x", "--role y")
    for command in (change, change.replace("realityrode.py", "RealityRode.PY"), change.replace("realityrode.py", "reality''rode.py")):
        assert host.policy("Bash", command=command)[0] == "ask"


def test_a_completed_workflow_also_stops_the_sessions_agents(host):
    host.git("init", "-q")
    host.prompt()
    agent = {"agent_id": "agent-1", "agent_type": "implementer"}
    host.fire("SubagentStart", **agent)
    call = {"tool_name": "Edit", "tool_input": {"file_path": "a.py"}, **agent}
    assert host.fire("PreToolUse", **call) == {}
    while "workflow is complete" not in host.command("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Next")[1].out:
        role = host.session()["delegated"]["role"]
        assert host.command("role", "--session", SESSION, "--role", role)[0] == 0
    assert host.fire("PreToolUse", **call)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_failure_is_forgotten_when_the_same_event_works_again(host, monkeypatch):
    host.git("init", "-q")
    host.prompt()
    def broken(self, event):
        raise ZeroDivisionError
    with monkeypatch.context() as patch:
        patch.setattr(claude_hook.Adapter, "policy", broken)
        assert host.policy("Edit", file_path="a.py")[0] == "deny"
    host.fire("Stop")
    assert host.command("check")[0] == 1
    host.policy("Edit", file_path="a.py")
    assert host.command("check")[0] == 0


def test_a_request_for_two_reviews_tells_the_user_about_the_second(host):
    text = context(host.prompt("Code review and security review of PR 12"))
    assert host.session()["role_id"] == "role-security-reviewer"
    assert "Tell the user" in text and "Start another session for role-reviewer" in text

def test_delivery_marks_only_changes_in_this_chat(host):
    host.prompt("hi")
    host.prompt(FIRST_REQUEST)
    assert host.session()["role_changes"][-1]["cause"] == "automatic"
    host.command("role", "--session", SESSION, "--role", "role-reviewer")
    assert host.runs()[-1]["role_changes"][-1]["cause"] == "automatic"
    assert host.session()["role_changes"][-1]["cause"] == "role"
    before = host.session()["role_changes"]
    host.prompt("One more detail")
    assert host.command("role", "--session", SESSION, "--role", "role-missing")[0] != 0
    assert host.session()["role_changes"] == before
    assert host.command("new-task", "--session", SESSION, "--task", FIRST_REQUEST)[0] == 0
    [change] = host.session(SESSION + "-task-2")["role_changes"]
    assert change["previous_role"] == "role-reviewer" and change["cause"] == "new-task"


def test_named_agent_correction_precedes_delivery(host):
    host.prompt()
    host.fire("SubagentStart", agent_type="realityrode:rr-reviewer", agent_id=AGENT)
    assert host.session(CHILD)["delivered_role"] == "role-reviewer"
    assert "role_changes" not in host.session(CHILD)


def test_delegated_feature_and_followup_stay_with_the_worker(host):
    host.prompt()
    session = Path(host.adapter().load(SESSION)["session_file"])
    source = host.session()
    source["feature"] = {"id": "f-" + "a" * 20, "name": "Search"}
    session.write_text(json.dumps(source), encoding="utf-8")
    command = ("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Run tests")
    code, output = host.command(*command)
    assert code == 0 and "rr-tester" in output.out
    agent = {"agent_id": AGENT, "agent_type": "rr-tester"}
    host.fire("SubagentStart", **agent)
    host.fire("SubagentStop", **agent)
    assert CHILD in context(host.prompt("Also check the edge case"))
    host.fire("SubagentStart", **agent)
    assert host.session(CHILD)["feature"] == source["feature"]
    assert "role_changes" not in host.session(CHILD)
    host.fire("SubagentStop", **agent)
    code, output = host.command(*command)
    assert code == 0 and "rr-reviewer" in output.out and CHILD in output.out
    host.fire("SubagentStart", agent_id="review", agent_type="rr-reviewer")
    reviewer = host.session(SESSION + "-review")
    assert reviewer["feature"] == source["feature"] and reviewer["step"] == 4
    assert reviewer["workflow_run_id"] == SESSION and "role_changes" not in reviewer


def test_handoff_retry_waits_for_the_named_agent(host):
    host.prompt()
    command = ("handoff", "--session", SESSION, "--outcome", "passed")
    assert "rr-tester" in host.command(*command, "--text", "First", "--assigned-paths", "src/")[1].out
    runs = host.runs()
    code, output = host.command(*command, "--text", "Second", "--acceptance", "Check", "--assigned-paths", "tests/")
    assert code == 0 and "rr-tester" in output.out
    brief = json.loads(output.out.splitlines()[-1])
    assert brief["handoff"] == "Second" and brief["acceptance"] == "Check"
    assert brief["assigned_paths"] == ["tests/"]
    assert json.loads(host.command(*command)[1].out.splitlines()[-1]) == brief
    assert host.runs() == runs
    agent = {"agent_id": AGENT, "agent_type": "rr-tester"}
    host.fire("SubagentStart", **agent)
    assert host.session(CHILD)["handoff"] == "Second" and host.session(CHILD)["assigned_paths"] == ["tests/"]
    host.fire("SubagentStop", **agent)
    assert "rr-reviewer" in host.command(*command, "--text", "Ready")[1].out
    assert "rr-reviewer" in host.command(*command, "--text", "Retry review")[1].out
    assert host.session(CHILD)["delegated"]["handoff"] == "Retry review"


def test_role_takes_back_delegated_edits(host):
    host.assign("src/")
    assert host.command("role", "--session", SESSION, "--role", "role-coordinator")[0] == 0
    assert host.command("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Build")[0] == 0
    decision, reason = host.policy("Edit", file_path="src/a.py")
    assert decision == "deny" and "rr-implementer" in reason
    assert "Start" in reason and "follow-up" in reason and "`role`" in reason
    assert host.command("role", "--session", SESSION, "--role", "role-implementer")[0] == 0
    assert host.policy("Edit", file_path="src/a.py")[0] is None
    assert host.policy("Edit", file_path="other.py")[0] == "deny"
    change = host.session()["role_changes"][-1]
    assert change["cause"] == "role" and change["previous_role"] == "role-coordinator"
    assert change["new_role"] == "role-implementer"


def test_direct_child_handoff_locks_parent_before_child(host, monkeypatch):
    from contextlib import contextmanager

    host.prompt()
    host.fire("SubagentStart", agent_id=AGENT, agent_type="rr-tester")
    lock, save = claude_hook.Adapter.lock, claude_hook.Adapter.save
    held = []

    @contextmanager
    def checked_lock(adapter, key):
        if key == SESSION and SESSION not in held:
            assert CHILD not in held
        with lock(adapter, key):
            held.append(key)
            try:
                yield
            finally:
                held.pop()

    def checked_save(adapter, key, state):
        assert key in held
        save(adapter, key, state)

    monkeypatch.setattr(claude_hook.Adapter, "lock", checked_lock)
    monkeypatch.setattr(claude_hook.Adapter, "save", checked_save)
    assert host.command("handoff", "--session", CHILD, "--outcome", "passed", "--text", "Review")[0] == 0
    assert host.adapter().load(SESSION)["handoff_source"] == CHILD
    assert "rr-reviewer" in host.policy("Edit", file_path="src/a.py")[1]


def test_chat_feature(host):
    hint = f'feature --session {SESSION} --name "<name or id>"'
    assert hint + " --new" in context(host.prompt())
    assert "feature --session" not in context(host.fire("SubagentStart"))
    command = ("feature", "--session", SESSION, "--name")
    code, result = host.command(*command, "Login form", "--new")
    assert code == 0 and "Login form" in result.out
    feature = host.session()["feature"]
    assert hint not in context(host.fire("SessionStart"))
    code, result = host.command("role", "--session", SESSION, "--role", "role-reviewer")
    assert code == 0 and hint not in result.out
    code, result = host.command(*command, "Missing")
    assert code == 1 and "Unknown feature" in result.err and "--new " in result.err
    assert "Login form" in result.err and feature["id"] in result.err
    code, result = host.command("new-task", "--session", SESSION, "--task", "Implement validation")
    assert code == 0 and hint not in result.out
    assert host.session(SESSION + "-task-2")["feature"] == feature
    assert host.command(*command, "Validation", "--new")[0] == 0
    assert host.session(SESSION + "-task-2")["feature"]["name"] == "Validation"
    assert host.session()["feature"] == feature
    assert host.command(*command, feature["id"])[0] == 0
    assert host.session(SESSION + "-task-2")["feature"] == feature


def test_feature_named_while_the_next_step_waits(host):
    agent = {"agent_id": AGENT, "agent_type": "rr-tester"}
    host.prompt()
    command = ("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Run tests")
    hint = f'feature --session {SESSION} --name "<name or id>"'
    assert hint in host.command(*command)[1].out
    assert host.policy("Edit", file_path="src/a.py")[0] == "deny"
    name = host.adapter().command("feature", f"--session {SESSION}", '--name "Login form"', "--new")
    assert host.policy("Bash", command=name)[0] is None
    assert host.command("feature", "--session", SESSION, "--name", "Login form", "--new")[0] == 0
    host.fire("SubagentStart", **agent)
    assert host.session(CHILD)["feature"] == host.session()["feature"]
    host.fire("SubagentStop", **agent)
    assert hint not in host.command(*command)[1].out


@pytest.mark.parametrize("started", [False, True])
def test_taking_work_back_gives_nothing_new(host, started):
    host.assign("src/")
    handoff = ("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Check")
    assert host.policy("Bash", command=host.adapter().command(*handoff))[0] is None
    assert "rr-tester" in host.command(*handoff)[1].out
    if started:
        host.fire("SubagentStart", agent_id=AGENT, agent_type="rr-tester")
    assert host.policy("Edit", file_path="src/a.py")[0] == "deny"
    role = host.adapter().command("role", "--session", SESSION, "--role", "role-implementer")
    assert host.policy("Bash", command=role)[0] is None
    host.prompt("Act as the implementer")
    assert not any(name in host.adapter().load(SESSION) for name in claude_hook._HANDOFF_STATE)
    assert "delegated" not in host.session()
    assert host.policy("Edit", file_path="src/a.py")[0] is None
    assert host.policy("Edit", file_path="other.py")[0] == "deny"


def test_named_agent_starts_from_a_later_task(host):
    host.prompt()
    assert host.command("new-task", "--session", SESSION, "--task", "Implement validation")[0] == 0
    later = SESSION + "-task-2"
    assert host.command("role", "--session", SESSION, "--role", "role-implementer")[0] == 0
    assert "rr-tester" in host.command("handoff", "--session", SESSION, "--outcome", "passed", "--text", "Check")[1].out
    host.fire("SubagentStart", agent_id=AGENT, agent_type="rr-tester")
    child, sender = host.session(CHILD), host.session(later)
    assert child["role_id"] == "role-tester" and child["step"] == sender["step"] + 1
    assert child["workflow_run_id"] == sender["workflow_run_id"] and child["handoff"] == "Check"
