"""Exercise manual sessions with a disposable checkout, organization and Git project."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import threading
import venv

import pytest

from pipeline import claude_hook

ROOT = Path(__file__).resolve().parents[3]
CHAT = "00000000-0000-4000-8000-000000000001"


class Project:
    def __init__(self, root):
        self.root = root
        self.folder = root / "test project"
        self.folder.mkdir()
        self.git("init")
        self.src = root / "packages/pipeline/src"
        shutil.copytree(ROOT / "packages/pipeline/src/pipeline", self.src / "pipeline",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (root / "pyproject.toml").touch()
        org = root / "orgs/demo"
        shutil.copytree(ROOT / "templates/base-software-dev/knowledge", org / "knowledge")
        roles = [path.stem for path in (org / "knowledge/roles").glob("*.md")]
        (org / "org.yaml").write_text(json.dumps(dict(id="demo", name="Demo", active_roles=roles,
                                                     target_repo={"path": str(self.folder)})))
        self.data = org / "data"
        self.cache = self.data / "session-gate" / f"{CHAT}.json"
        self.python = sys.executable
        self.launcher = root / "integrations/claude-code/realityrode.py"
        self.launcher.parent.mkdir(parents=True)
        shutil.copy(ROOT / "integrations/claude-code/realityrode.py", self.launcher)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.folder, capture_output=True, check=True)

    def run(self, *args, event=None):
        if args[:2] == ("-m", "pipeline.session_hook"):
            # Team routing uses the OS account even when HOME and USERPROFILE are set.
            args = ("-c", "import runpy, pathlib; from pipeline import workflow_access; "
                    "workflow_access._profile_directory = lambda: pathlib.Path.home() / '.reality-rode'; "
                    "runpy.run_module('pipeline.session_hook', run_name='__main__')", *args[2:])
        result = subprocess.run([self.python, "-B", *args], cwd=self.folder, input=json.dumps(event),
                                capture_output=True, text=True, encoding="utf-8")
        assert result.returncode == 0, result.stderr + result.stdout
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def fire(self, name="PreToolUse", *, tool="Edit", args=None, org="demo", **fields):
        event = dict(hook_event_name=name, cwd=str(self.folder), session_id=CHAT, tool_name=tool,
                     tool_input=args or {"file_path": "src/main.py"})
        event.update(fields)
        return self.run("-m", "pipeline.session_gate", "--org", org, name, event=event)

    def admit(self, session="one", chat=CHAT, *, feature=True):
        self.run("-m", "pipeline.session_hook", "admit", "--org", "demo", "--session", session,
                 "--task", "Implement the login form", "--assigned-paths", "src", "--auto-role",
                 "--provider", "anthropic", "--claude-session", chat,
                 *(("--feature", "Login form", "--new-feature") if feature else ()))


@pytest.fixture
def project(tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE", "CLAUDE_CONFIG_DIR"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.delenv("RR_ORG", raising=False)
    project = Project(tmp_path)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(project.src), *map(str, (ROOT / "packages").glob("*/src"))]))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project.folder))
    return project


def denied(reply):
    output = reply["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    return output["permissionDecisionReason"]


def test_manual_lifecycle(project):
    for name in ("SessionStart", "UserPromptSubmit"):
        note = project.fire(name)["hookSpecificOutput"]["additionalContext"]
        assert len(note) <= 600 and CHAT in note
        assert note.endswith('--feature "<feature name or id>"')
    assert not project.fire("UserPromptSubmit", prompt="<task-notification>done")
    reason = denied(project.fire())
    for part in (Path(sys.executable).as_posix(), "pipeline.session_hook", "--org", "demo", "admit",
                 "--provider anthropic", "--auto-role", "--claude-session", CHAT, "--assigned-paths", "--task"):
        assert part in reason
    project.admit()
    assert not project.fire()
    cache = project.data / "session-gate" / f"{CHAT}.json"
    assert json.loads(cache.read_bytes())["owners"][CHAT]["path"] == "one.json"
    record = project.data / "role-sessions/one.json"
    os.utime(record, (1, 1))  # Still found by the cached path, but never by a search.
    assert not project.fire(args={"file_path": "outside-the-role.txt"})
    assert not project.fire("UserPromptSubmit")
    denied(project.fire(agent_id="child"))
    denied(project.fire(session_id="other"))
    project.run("-m", "pipeline.session_hook", "record", "--org", "demo", "--session", "one", "--actions", "[]")
    assert not project.fire("Stop")
    denied(project.fire())
    project.admit()
    assert not project.fire()
    assert not project.fire("SessionStart")
    assert not project.fire()
    assert project.fire("Stop")["decision"] == "block"
    state = json.loads(record.read_bytes())
    for flag in ("completed", "cancelled"):
        record.write_text(json.dumps({**state, flag: True}))
        denied(project.fire())


def test_agent_and_damaged_record(project):
    assert not project.fire(agent_id="child", tool="Read")
    reason = denied(project.fire(agent_id="child"))
    assert CHAT + "/child" in reason and '--feature "<feature name or id>"' in reason
    assert "session_hook features --org demo" in reason
    project.admit("agent", CHAT + "/child")
    assert not project.fire(agent_id="child")
    denied(project.fire())
    denied(project.fire(agent_id="sibling"))
    (project.data / "role-sessions/agent.json").write_text("{")
    denied(project.fire(agent_id="child"))


def test_tools(project):
    for tool in ("Read", "mcp__realityrode-knowledge__search"):
        assert not project.fire(tool=tool)
    for cmd in ("git status", "python -m pipeline.session_hook --help",
                "python -P -B -m pipeline.session_hook admit --org demo --session manual",
                r'& "C:\Program Files\Python\python.exe" -I -B -m pipeline.session_hook admit '
                '--task "Build it" --claude-session=$env:CLAUDE_CODE_SESSION_ID',
                'python "$env:LOCALAPPDATA/rr/realityrode.py" --org=demo session show --session x'):
        assert not project.fire(tool="PowerShell", args={"command": cmd})
    cmd = "python -m pipeline.session_hook admit --claude-session=$CLAUDE_CODE_SESSION_ID"
    assert not project.fire(tool="Bash", args={"command": cmd})
    for extra in (" && touch x", "; echo x", "\nwhoami", " | tee x", ' --task "$(touch x)"'):
        denied(project.fire(tool="Bash", args={"command": cmd + extra}))
    project.git("worktree", "add", "--orphan", "-b", "second", str(project.root / "second"))
    assert not project.fire(args={"file_path": str(project.root / "scratch")})
    outside = (project.root / "scratch").as_posix()
    denied(project.fire(tool="Bash", args={"command": f'echo hi > "{outside}"'}))
    denied(project.fire(tool="PowerShell", args={"command": f'Set-Content "{outside}" hi'}))
    denied(project.fire(args={"file_path": str(project.root / "second/file")}))
    denied(project.fire(tool="apply_patch", args={"command": "*** Add File: ../scratch\n*** Update File: main"}))


def test_first_call_and_cutoff(project):
    assert not project.fire(tool="Bash", args={"command": "python -m pipeline.session_hook admit --help"})
    project.admit()
    record = project.data / "role-sessions/one.json"
    os.utime(record, (1, 1))
    denied(project.fire())
    record.touch()
    assert not project.fire()


def test_setup_and_failures(project):
    direct = project.run("-m", "pipeline.session_gate", "--org", "demo", "setup")
    assert direct["hooks"]["SessionStart"][0]["hooks"][0]["args"] == [
        "-I", "-B", "-m", "pipeline.session_gate", "--org", "demo", "SessionStart"]
    settings = project.run("-I", str(project.launcher), "--org=demo", "gate", "setup")
    assert not (project.data / "session-gate").exists()
    assert set(settings["hooks"]) == {"PreToolUse", "SessionStart", "UserPromptSubmit", "Stop", "SubagentStop"}
    group, = settings["hooks"]["PreToolUse"]
    assert group["matcher"] == claude_hook.POLICY_MATCHER
    hook, = group["hooks"]
    assert hook["onFailure"] == "block" and Path(hook["command"]) == Path(sys.executable)
    assert str(project.launcher) in hook["args"]
    denied(project.run(*hook["args"], event=dict(session_id=CHAT, tool_name="Bash", tool_input={"command": "touch x"})))
    denied(project.fire(org="missing"))
    assert project.fire("UserPromptSubmit", org="missing")["systemMessage"]
    assert project.fire("Stop", org="missing")["systemMessage"]


def test_parallel_calls_keep_changes(project):
    denied(project.fire())
    project.admit()
    start = threading.Barrier(12)

    def change(i):
        start.wait(timeout=30)
        if i == 0:
            return project.fire(tool="Bash", args={"command": "touch main.py"})
        return project.fire()

    with ThreadPoolExecutor(max_workers=12) as pool:
        assert list(pool.map(change, range(12))) == [{}] * 12
    stamp = project.cache.stat().st_mtime_ns
    assert not project.fire()
    assert project.cache.stat().st_mtime_ns == stamp
    reminder = project.fire("Stop")
    assert reminder["decision"] == "block" and "--shell-ran" in reminder["reason"]
    assert not project.fire("Stop")


def test_rebuild_and_separate_owners(project):
    denied(project.fire(agent_id="child"))
    project.admit("agent", CHAT + "/child")
    assert not project.fire(agent_id="child")
    agent = project.data / "role-sessions/agent.json"
    os.utime(agent, (1, 1))
    project.cache.write_text("{")
    assert not project.fire(agent_id="child")
    assert json.loads(project.cache.read_bytes())["since"] == 0
    assert not project.fire("Stop")  # The agent has its own session.
    project.admit()
    assert not project.fire()
    assert not project.fire(agent_id="child", tool="Bash", args={"command": "touch x"})
    owners = json.loads(project.cache.read_bytes())["owners"]
    assert owners[CHAT]["path"] == "one.json" and not owners[CHAT].get("shell")
    assert owners[CHAT + "/child"]["path"] == "agent.json" and owners[CHAT + "/child"]["shell"]
    assert "--shell-ran" not in project.fire("Stop")["reason"]


def test_stop_only_after_a_change(project):
    assert not project.fire("Stop")
    project.admit()
    assert not project.fire("Stop")
    assert not project.fire(tool="Read")
    assert not project.fire(tool="Bash", args={"command": "git status"})
    assert not project.fire(tool="PowerShell", args={"command": "python -P -B -m pipeline.session_hook show --session one"})
    assert not project.fire("Stop")
    assert not project.fire(args={"file_path": str(project.root / "scratch")})
    assert not project.fire("Stop")
    denied(project.fire(agent_id="child"))
    assert not project.fire("Stop")
    assert not project.fire()
    assert not project.fire("Stop", stop_hook_active=True)
    reminder = project.fire("Stop")
    assert reminder["decision"] == "block"
    assert "--session one" in reminder["reason"] and "--shell-ran" not in reminder["reason"]
    assert "stop again" in reminder["reason"] and "unfinished" in reminder["reason"]
    assert not project.fire("Stop")
    project.admit()
    assert not project.fire("Stop")
    assert not project.fire()
    assert project.fire("Stop")["decision"] == "block"
    project.admit()
    assert not project.fire()
    (project.data / "role-sessions/one.json").write_text("{")
    failure = project.fire("Stop")
    assert "decision" not in failure and "systemMessage" in failure


@pytest.fixture
def execute(project):
    # Give -I a real executable with spaces and an isolated package path. No pip or installation.
    env = project.root / "python with spaces"
    venv.EnvBuilder(with_pip=False).create(env)
    project.python = str(env / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    site = next(env.glob("**/site-packages"))
    paths = [str(project.src), *os.environ["PYTHONPATH"].split(os.pathsep), *sys.path]
    # Not sitecustomize.py: some Python installations already have one, and only the first is used.
    (site / "gate-test.pth").write_text("\n".join([
        *(path for path in paths if path),
        "import pipeline.workflow_access as access; "
        "access._profile_directory = lambda: __import__('pathlib').Path.home() / '.reality-rode'", ""]), encoding="utf-8")

    def execute(command, *, unknown=False, **fields):
        tool = "PowerShell" if command.startswith("& ") else "Bash"
        assert not project.fire(tool=tool, args={"command": command}, **fields)
        args = shlex.split(command.removeprefix("& "))
        assert Path(args[0]) == Path(project.python)
        if tool == "PowerShell":
            args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command + "\nexit $LASTEXITCODE"]
        result = subprocess.run(args, cwd=project.folder, capture_output=True, text=True)
        if unknown:
            assert result.returncode != 0 and "Unknown feature" in result.stdout + result.stderr
        else:
            assert result.returncode == 0, result.stdout + result.stderr

    return execute


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_helper_admission_with_open_chat(project, execute, tool):
    denied(project.fire())
    project.admit()
    assert not project.fire("UserPromptSubmit")
    fid = json.loads((project.data / "role-sessions/one.json").read_bytes())["feature"]["id"]
    reason = denied(project.fire(agent_id="child", tool=tool, args={"command": "touch x"}))
    assert "chat's session" in reason and "record" in reason
    command = (reason.splitlines()[-1].replace("<new unique session ID>", "child-task")
               .replace("<task>", "Implement the login form").replace("<paths>", "src"))
    assert f"--claude-session={CHAT}/child " in command and command.endswith(f"--feature {fid}")
    assert not project.fire(agent_id="child", tool=tool, args={"command": command})
    execute(command, agent_id="child")
    assert not project.fire("SubagentStop", agent_id="child")
    assert not project.fire(agent_id="child")
    denied(project.fire(agent_id="sibling"))
    assert not project.fire("Stop")
    assert not project.fire("SubagentStop")
    assert not project.fire("SubagentStop", agent_id="sibling")
    reminder = project.fire("SubagentStop", agent_id="child")
    assert reminder["decision"] == "block" and "child-task" in reminder["reason"]
    assert not project.fire("SubagentStop", agent_id="child")


def test_helper_missing_feature(project):
    denied(project.fire(agent_id="child"))
    project.admit("helper", CHAT + "/child", feature=False)
    project.admit()
    assert not project.fire()
    reason = denied(project.fire(agent_id="child"))
    assert 'feature --org demo --session helper --feature "<name or id>"' in reason


def test_feature_required(project, execute):
    denied(project.fire())
    project.admit(feature=False)
    call = {"command": "touch main.py"}
    reason = denied(project.fire(tool="Bash", args=call))
    assert "--new-feature" in reason
    listing, assign = reason.splitlines()[-2:]
    assert "pipeline.session_hook features" in listing
    assert 'feature --org demo --session one --feature "<name or id>"' in assign
    assert not project.fire("Stop")
    execute(listing)
    if os.name == "nt":
        ps = denied(project.fire(tool="PowerShell", args=call))
        assert ps.splitlines()[-2:] == ["& " + listing, "& " + assign]
        assert not project.fire(tool="Bash", args={"command": assign})
        listing, assign = ps.splitlines()[-2:]
        execute(listing)
    execute(assign.replace("<name or id>", "Login form") + " --new-feature")
    assert not project.fire()


def test_feature_suggestions(project, execute):
    reason = denied(project.fire())
    assert ' --feature "<feature name or id>"' in reason
    assert "session_hook features" in reason and "--new-feature" in reason
    assert '--reviews "<reviewed session>"' in reason

    def fill(note, session):
        return (note.splitlines()[-1].replace("<new unique session ID>", session)
                .replace("<task>", "Implement the login form").replace("<paths>", "src"))

    admit = fill(reason, "first").replace("<feature name or id>", "Login form")
    execute(admit, unknown=True)
    denied(project.fire())
    execute(admit + " --new-feature")
    assert not project.fire()
    path = project.data / "role-sessions/first.json"
    fid = json.loads(path.read_bytes())["feature"]["id"]
    project.run("-m", "pipeline.session_hook", "record", "--org", "demo", "--session", "first", "--actions", "[]")
    for fields in ({}, {"agent_id": "child"}):
        suggestion = denied(project.fire(**fields))
        assert fid in suggestion and "another feature" in suggestion
    other = denied(project.fire(session_id="other"))
    assert fid not in other and "<feature name or id>" in other
    project.cache.unlink()
    command = fill(denied(project.fire(agent_id="child")), "child-task")
    assert fid in command and CHAT + "/child" in command
    execute(command)
    assert not project.fire(agent_id="child")


def test_generated_commands(project, execute):
    call = {"command": "touch main.py"}
    reason = denied(project.fire(tool="Bash", args=call))
    assert "on its own" in reason and "unique" in reason
    admit = reason.splitlines()[-1]
    assert not admit.startswith("& ")
    if os.name == "nt":
        assert denied(project.fire(tool="PowerShell", args=call)).splitlines()[-1] == "& " + admit
    execute(admit.replace("<new unique session ID>", "new-task").replace("<task>", "Implement the login form")
            .replace("<paths>", "src").replace("<feature name or id>", "Login form") + " --new-feature")
    assert not project.fire(tool="PowerShell", args={"command": "Set-Content main.py hi"})
    assert not project.fire(tool="Bash", args=call)
    assert not project.fire(tool="PowerShell", args={"command": "git status"})
    reminder = project.fire("Stop")
    assert reminder["decision"] == "block"
    record = next(line for line in reminder["reason"].splitlines() if "--actions" in line)
    assert "--session new-task" in record and "--shell-ran" in record
    assert not record.startswith("& ") and "comma-separated" in reminder["reason"]
    # The real alignment result distinguishes two actions from one string containing a comma.
    path = project.data / "role-sessions/new-task.json"
    state = json.loads(path.read_bytes())
    names = ["edit_file", "run_tests"]
    state["forbidden"] = names
    path.write_text(json.dumps(state))
    record = record.replace("<actions>", ",".join(names)).replace("<passed|failed|unknown>", "passed")
    execute(record)
    assert json.loads(path.read_bytes())["last_alignment"]["violations"][:2] == names
    assert not project.fire("Stop")
    denied(project.fire())
    assert not project.fire(tool="Bash", args={"command": record.removeprefix("& ")})
    project.admit("second")
    assert not project.fire(tool="PowerShell", args={"command": "Set-Content src/a.py hello"})
    ps_record = project.fire("Stop")["reason"].splitlines()[1]
    assert ps_record.startswith("& ") == (os.name == "nt")
    if os.name == "nt":
        ps_record = ps_record.replace("<actions>", ",".join(names)).replace("<passed|failed|unknown>", "passed")
        assert not project.fire(tool="PowerShell", args={"command": ps_record})
        path = project.data / "role-sessions/second.json"
        path.write_text(json.dumps({**json.loads(path.read_bytes()), "forbidden": names}))
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                 ps_record + "\nexit $LASTEXITCODE"], cwd=project.folder, capture_output=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert json.loads(path.read_bytes())["last_alignment"]["violations"][:2] == names


def test_long_context_never_splits_command(project):
    def message(name, length):
        return project.run("-c", f"import sys, runpy; sys.executable = '/' + 'x' * {length} + '/python'; "
                           "runpy.run_module('pipeline.session_gate', run_name='__main__')",
                           "--org", "demo", name, event={"session_id": CHAT, "tool_name": "Edit"})

    command = denied(message("PreToolUse", 340)).splitlines()[-1]
    note = message("UserPromptSubmit", 340)["hookSpecificOutput"]["additionalContext"]
    assert len(note) <= 600 and command in note
    fallback = message("SessionStart", 700)["hookSpecificOutput"]["additionalContext"]
    assert len(fallback) <= 600 and "blocked change" in fallback and "xxxx" not in fallback


def test_quoted_tasks_and_standalone_commands(project):
    base = "python -P -B -m pipeline.session_hook "
    for action in ("feature", "features", "lesson", "method"):
        assert not project.fire(tool="Bash", args={"command": base + action})
    admit = base + "admit --task "
    for task in ('"Fix walls (part 2)"', '"Towers & walls; second pass"', "'Fix walls | gates'"):
        assert not project.fire(tool="PowerShell", args={"command": admit + task})
    for task in ('"Fix & test" && touch x', '"Fix; test"; touch x', '"$(touch x)"', '"$HOME"',
                 '"use \x60whoami\x60"', r'"ambiguous \" & touch x"', '"no end', '“bad & quotes”'):
        denied(project.fire(tool="Bash", args={"command": admit + task}))


def test_literal_input(project):
    cmd = "python -B -m pipeline.session_hook method --session abc --request-json -"
    lesson = cmd.replace("method", "lesson")
    literal = """'{"action":"list"}'"""
    ps = "@'\r\n" + literal[1:-1] + "\r\n'@ | " + cmd
    bash = f"printf '%s' {literal} | {lesson}"
    doc = cmd + " <<'EOF'\n" + literal[1:-1] + "\nEOF"
    for tool, command in (("PowerShell", ps), ("PowerShell", literal + " | " + lesson),
                          ("Bash", bash), ("Bash", "echo " + literal + " | " + cmd),
                          ("Bash", 'echo "plain" | ' + lesson), ("Monitor", doc)):
        assert not project.fire(tool=tool, args={"command": command})
    for command in (doc + "; touch x", doc + "\ntouch x", doc + "\ntouch x\nEOF",
                    doc.replace("'EOF'", "EOF"), bash + " | tee out", bash + "\ntouch x",
                    "echo 'data' | python other.py", "echo 'data' | cat | " + cmd,
                    'echo "$(touch x)" | ' + cmd, 'echo "$HOME" | ' + cmd,
                    'echo "\x60whoami\x60" | ' + cmd, literal + " | " + cmd,
                    "echo 'a' 'b' | " + cmd, bash.replace("lesson", "record")):
        denied(project.fire(tool="Bash", args={"command": command}))
    for command in (ps + "\ntouch x", ps + " | " + cmd, bash, doc,
                    '"$(touch x)" | ' + cmd, literal + " | python other.py"):
        denied(project.fire(tool="PowerShell", args={"command": command}))


def test_exempt_skips_existing_chat_state(project):
    assert not project.fire(tool="Read")
    project.cache.write_text("{")
    # Count attempted locks even though an exempt call suppresses lookup errors.
    code = """from pipeline import session_gate as gate
from pathlib import Path
def lock(*args):
    Path('locked').touch()
    raise AssertionError
gate.session_file_lock = lock
gate.main(['--org', 'demo', 'PreToolUse'])
"""
    assert not project.run("-c", code, event=dict(session_id=CHAT, tool_name="Read"))
    assert not (project.folder / "locked").exists()
    assert project.cache.read_text() == "{"


def test_change_check_gets_record_once(project):
    denied(project.fire())
    project.admit()
    code = """from pipeline import session_gate as gate
from pathlib import Path
read = gate.read_session_record
reads = []
def counted(path):
    reads.append(path)
    return read(path)
def check(data, record, command):
    assert reads == [data / 'role-sessions/one.json']
    assert data == Path.cwd().parent / 'orgs/demo/data'
    return 'temporary reason for ' + record['session_id']
gate.read_session_record = counted
gate._CHANGE_CHECKS.append(check)
gate.main(['--org', 'demo', 'PreToolUse'])
"""
    reason = denied(project.run("-c", code, event=dict(session_id=CHAT, tool_name="Edit")))
    assert "temporary reason for one" in reason
    assert not project.fire("Stop")


def test_manual_fresh_chain(project, execute):
    def cli(action, session, *args):
        return project.run("-m", "pipeline.session_hook", action, "--org", "demo", "--session", session, *args)

    def state(session):
        return json.loads((project.data / f"role-sessions/{session}.json").read_bytes())

    denied(project.fire())
    project.admit()
    denied(project.fire(agent_id="ordinary"))
    before = state("one")
    assert before["role_id"] == "role-implementer"
    index, = (project.data / "chat-roles").glob(".last-role-*")
    original = index.read_bytes()
    (project.folder / "src").mkdir()
    (project.folder / "src/app.py").write_text("pass")
    sender = "one"
    for step, agent in enumerate(("tester", "reviewer"), 3):
        offer = cli("handoff", sender, "--text", "Ready", "--assigned-paths", "src")
        assert offer["step"] == step and offer["role_id"] == "role-" + agent
        assert offer["admit"] == cli("handoff", sender, "--text", "Ready")["admit"]
        assert "<AGENT_ID>" in offer["admit"]
        if step == 3:
            assert not project.fire()
            once = """from pipeline import session_gate as gate
read = gate.read_session_record
seen = []
def counted(path):
    seen.append(path.name)
    return read(path)
gate.read_session_record = counted
gate.main(['--org', 'demo', 'PreToolUse'])
assert seen == ['one.json'], seen
"""
            reply = project.run("-c", once, event=dict(session_id=CHAT, agent_id=agent, tool_name="Edit"))
            assert "--claim-from one" in denied(reply)
        else:
            assert "--reviews " + sender in offer["admit"]
        for tool in ("PowerShell", "Bash"):
            reason = denied(project.fire(agent_id=agent, tool=tool, args={"command": "touch x"}))
            assert f"If you were given the handoff from {sender}, claim it" in reason
            command, = [line for line in reason.splitlines() if "--claim-from" in line]
            assert "--auto-role" in reason.splitlines()[-1] and f"--claim-from {sender} " in command
            assert f"--claude-session={CHAT}/{agent}" in command
            for line in (command, offer["admit" if tool == "Bash" else "admit_powershell"]):
                assert not project.fire(agent_id=agent, tool=tool, args={"command": line})
        execute(command if step == 3 else offer["admit_powershell"].replace("<AGENT_ID>", agent),
                agent_id=agent)
        assert not project.fire(agent_id=agent)
        if step == 3:
            cached = once.replace("one.json", offer["child_session"] + ".json")
            assert not project.run("-c", cached, event=dict(session_id=CHAT, agent_id=agent, tool_name="Edit"))
        assert "--claim-from" not in denied(project.fire(agent_id="ordinary"))
        assert not project.fire()
        sender = offer["child_session"]
        child = state(sender)
        assert child["feature"] == before["feature"] and child["workflow_run_id"] == "one"
        assert child["assigned_paths"] == ["src"] and child["step"] == step
        assert child["role_id"] == "role-" + agent and child["claude_usage"]["agent"] == agent
        if step == 4:
            assert child["review_assignment"]["author_session"] == offer["brief"]["reviewed_session"]
        cli("record", sender, "--actions", "[]")
        denied(project.fire(agent_id=agent))
    assert state("one")["role_id"] == before["role_id"] and not state("one").get("role_changes")
    assert index.read_bytes() == original


def test_parallel_handoffs_leave_ordinary_admission_last(project, execute):
    denied(project.fire())
    for sender, owner in (("one", CHAT), ("two", CHAT + "/other")):
        project.admit(sender, owner)
        project.run("-m", "pipeline.session_hook", "handoff", "--org", "demo", "--session", sender,
                    "--text", "Ready", "--assigned-paths", "src")
    records = project.data / "role-sessions"
    os.utime(records / "one.json", (1, 1))  # Even an old record can carry a waiting offer.
    reason = denied(project.fire(agent_id="unrelated", tool="Bash", args={"command": "touch x"}))
    claims = [line for line in reason.splitlines() if "--claim-from" in line]
    assert len(claims) == 2 and all(f"--claude-session={CHAT}/unrelated" in line for line in claims)
    assert all(any(f"--claim-from {sender} " in line for line in claims) for sender in ("one", "two"))
    ordinary = reason.splitlines()[-1]
    assert "--auto-role" in ordinary and "--claim-from" not in ordinary
    execute(ordinary.replace("<new unique session ID>", "own").replace("<task>", "Implement login")
            .replace("<paths>", "src"), agent_id="unrelated")
    assert not project.fire(agent_id="unrelated")
    assert denied(project.fire(agent_id="fresh")).count("--claim-from") == 2
    for sender, flag in (("one", "completed"), ("two", "cancelled")):
        path = records / f"{sender}.json"
        path.write_text(json.dumps({**json.loads(path.read_bytes()), flag: True}))
    assert "--claim-from" not in denied(project.fire(agent_id="fresh"))


def test_studio_manual_chain(project, execute):
    project.git("-c", "user.name=Test", "-c", "user.email=test@example.test",
                "commit", "--no-gpg-sign", "--allow-empty", "-qm", "Baseline")
    org = project.root / "orgs/game"
    shutil.copytree(ROOT / "templates/game-dev-studio/knowledge", org / "knowledge")
    roles = [path.stem for path in (org / "knowledge/roles").glob("*.md")]
    (org / "org.yaml").write_text(json.dumps(dict(
        id="game", name="Game", default_workflow="game-delivery", active_roles=roles,
        template=dict(id="game-dev-studio", version="1.0.0", git_sha="a" * 40),
        target_repo=dict(path=str(project.folder), default_branch="main"))))

    def cli(action, session, *args):
        return project.run("-m", "pipeline.session_hook", action, "--org", "game", "--session", session, *args)

    denied(project.fire(org="game"))
    producer = cli("admit", "lead", "--task", "Act as role-producer. Plan the HUD", "--auto-role",
                   "--claude-session", CHAT, "--workflow-run-id", "hud-run", "--feature", "HUD", "--new-feature")
    assert not project.fire(org="game")
    sender = "lead"
    for agent, role in (("engineer", "role-gameplay-engineer"), ("review", "role-reviewer")):
        offer = cli("handoff", sender, "--text", "Check the HUD", "--to-role", role,
                    *(("--assigned-paths", "src/") if agent == "engineer" else ()))
        assert "only the brief" in offer["note"] and "same helper" in offer["note"]
        reason = denied(project.fire(org="game", agent_id=agent))
        assert "fresh helper" in reason and "follow-ups" in reason
        command, = [line for line in reason.splitlines() if "--claim-from" in line]
        assert f"--claim-from {sender} " in command
        execute(command, agent_id=agent)
        assert not project.fire(org="game", agent_id=agent)
        assert "--claim-from" not in denied(project.fire(org="game", agent_id="other"))
        sender = offer["child_session"]
        state = json.loads((org / f"data/role-sessions/{sender}.json").read_bytes())
        assert state["role_id"] == role and state["studio_mode"] == "ticket"
        assert state["feature"] == producer["feature"] and state["workflow_run_id"] == "hud-run"
        if agent == "engineer":
            (project.folder / "src").mkdir()
            (project.folder / "src/hud.py").write_text("pass")
            cli("record", sender, "--actions", "Implemented HUD", "--outcome", "passed")
        else:
            assert state["review_assignment"]["files"] == 1 and state["assigned_paths"] == []
