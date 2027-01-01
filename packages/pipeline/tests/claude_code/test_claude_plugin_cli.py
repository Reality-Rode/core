"""Install, use, update and remove the plugin with the real CLI. See README.md for how to run these."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from claude_rig import _environment, run_claude, text, tool
import pytest

ROOT = Path(__file__).resolve().parents[4]
PLUGIN = Path("integrations") / "claude-code"
NAME = "realityrode@realityrode-local"


@pytest.fixture
def checkout(tmp_path):
    """Copy what the plugin needs, so records and version changes stay out of the repository."""
    copy = tmp_path / "a checkout"
    skipped = shutil.ignore_patterns("__pycache__", "*.pyc")
    for source in [*ROOT.glob("packages/*/src"), ROOT / "knowledge", ROOT / "shared", ROOT / PLUGIN]:
        shutil.copytree(source, copy / source.relative_to(ROOT), ignore=skipped)
    shutil.copy(ROOT / "pyproject.toml", copy)
    return copy


@pytest.fixture
def claude(cli, space):
    subprocess.run(["git", "init", "-q", str(space.project)], check=True)

    def run(*arguments, ok=True):
        done = subprocess.run([*cli, *arguments], cwd=space.project, env=_environment(space, "http://127.0.0.1:9", None),
                              capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=120)
        assert (done.returncode == 0) is ok, done.stdout + done.stderr
        return done.stdout
    return run


def _install(claude, checkout):
    claude("plugin", "marketplace", "add", str(checkout / PLUGIN))
    claude("plugin", "install", NAME, "--scope", "local", "--config", f"python={sys.executable}",
           "--config", f"checkout={checkout}", "--config", "organization=default")


def _doctor(cli, space, checkout, *arguments):
    env = _environment(space, "http://127.0.0.1:9", None)
    env["PATH"] = os.pathsep.join([str(Path(shutil.which(cli[0]) or cli[0]).parent), env["PATH"]])
    run = subprocess.run([sys.executable, "-I", "-B", str(checkout / PLUGIN / "realityrode.py"), f"--checkout={checkout}",
                          "--org=default", "doctor", "--json", *arguments],
                         cwd=space.project, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert run.stdout, run.stderr
    reply = json.loads(run.stdout)
    return reply["active"], {item["name"]: (item["result"], item["detail"]) for item in reply["checks"]}


def _write(space, name):
    def script(request):
        if request.has_result("write"):
            return [text("done")]
        return [tool("Write", "write", file_path=str(space.project / name), content="x")]
    return script


def _session(cli, space, prompt, name):
    run = run_claude(cli, space, prompt, _write(space, name), args=("--permission-mode", "acceptEdits"))
    assert run.returncode == 0 and run.api.outside == [], run.stderr
    return run


def test_install_use_update_and_remove(cli, space, claude, checkout):
    # The user's own hook and server must survive.
    settings, servers = space.home / ".claude" / "settings.json", space.project / ".mcp.json"
    settings.parent.mkdir(exist_ok=True)
    own = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": sys.executable, "args": ["-c", "pass"]}]}]}}
    settings.write_text(json.dumps(own))
    servers.write_text(json.dumps({"mcpServers": {"mine": {"command": "mine"}}}))
    before = servers.read_bytes()

    _install(claude, checkout)
    active, checks = _doctor(cli, space, checkout)
    assert not active and "No hook has run" in checks["Last hook"][1]
    result, detail = checks["Folder trust"]
    assert result != "OK"
    if result == "FAIL":  # Claude Code has saved its first settings for this home folder.
        assert "hooks are inactive here" in detail

    run = _session(cli, space, "Implement the login form", "a.py")
    session = run.result["session_id"]
    assert run.reached_model("RealityRode is active") and (space.project / "a.py").exists()
    assert "realityrode.py" in run.api.requests[0].sent
    active, checks = _doctor(cli, space, checkout, "--session", session)
    assert active, checks
    run = _session(cli, space, "Review the login diff", "b.py")
    assert not (space.project / "b.py").exists() and "may not edit" in run.api.requests[-1].result("write")

    manifest = checkout / PLUGIN / ".claude-plugin" / "plugin.json"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('"version": "0.2.1"', '"version": "0.3.0"'), encoding="utf-8")
    claude("plugin", "update", NAME, "--scope", "local")
    run = _session(cli, space, "Implement the next form", "c.py")
    assert (space.project / "c.py").exists()
    loaded = next(event for event in run.events if event.get("subtype") == "init")["plugins"]
    assert next(item["version"] for item in loaded if item["name"] == "realityrode") == "0.3.0"

    records = checkout / "data"
    saved = {path.name for path in (records / "role-sessions").iterdir()}
    assert len(saved) == 3
    claude("plugin", "uninstall", NAME, "--scope", "local", "-y")
    claude("plugin", "marketplace", "remove", "realityrode-local")
    run = _session(cli, space, "Review the login diff", "d.py")
    assert (space.project / "d.py").exists() and not run.reached_model("RealityRode is active")
    assert {path.name for path in (records / "role-sessions").iterdir()} == saved
    left = json.loads(settings.read_text(encoding="utf-8"))
    assert left["hooks"] == own["hooks"] and servers.read_bytes() == before
    assert "realityrode" not in json.dumps([left.get("extraKnownMarketplaces"), left.get("enabledPlugins")])


def test_a_reviewer_agent_has_its_model_and_role_and_cannot_edit(cli, space, claude, checkout):
    _install(claude, checkout)

    def script(request):
        if "REVIEW THIS" in json.dumps(request.body["messages"][0]):
            return [text("reviewed")] if request.has_result("write") else _write(space, "a.py")(request)
        if request.has_result("agent"):
            return [text("done")]
        return [tool("Agent", "agent", description="review", prompt="REVIEW THIS", subagent_type="realityrode:rr-reviewer")]

    run = run_claude(cli, space, "Implement the login form", script, args=("--permission-mode", "acceptEdits"), timeout=180)
    assert run.returncode == 0 and run.api.outside == [], run.stderr
    [first, *_] = child = [item for item in run.api.requests if "REVIEW THIS" in json.dumps(item.body["messages"][0])]
    definition = (checkout / PLUGIN / "agents" / "rr-reviewer.md").read_text(encoding="utf-8")
    assert f"model: {first.body['model']}\n" in definition and len(child) == 2
    assert "Read" in first.tool_names and not {"Edit", "Write", "NotebookEdit"} & first.tool_names
    # Its own pack reached it, and the implementer's did not.
    states = {state["role_id"]: state for state in (
        json.loads(path.read_text(encoding="utf-8")) for path in (checkout / "data" / "role-sessions").iterdir())}
    assert set(states) == {"role-implementer", "role-reviewer"}
    pack = {name: state["pack_text"].split("## Not in Scope")[0] for name, state in states.items()}
    assert "### role-reviewer" in pack["role-reviewer"] and pack["role-reviewer"].strip() in first.sent
    assert pack["role-implementer"].strip() not in first.sent and "### role-implementer" not in first.sent
    assert len({state["workflow_run_id"] for state in states.values()}) == 1
    assert not (space.project / "a.py").exists()


def test_the_check_skill_names_the_running_session(cli, space, claude, checkout):
    _install(claude, checkout)
    run = run_claude(cli, space, "/realityrode:check", lambda request: [text("done")])
    [command] = [line for line in run.api.requests[0].sent.splitlines() if " doctor " in line]
    assert f'--session "{run.result["session_id"]}"' in command and "${" not in command


def test_missing_settings_stop_edits_and_say_why(cli, space, claude, checkout):
    claude("plugin", "marketplace", "add", str(checkout / PLUGIN))
    claude("plugin", "install", NAME, "--scope", "local")
    run = _session(cli, space, "Implement the login form", "a.py")
    assert not (space.project / "a.py").exists()
    assert "isn't set" in run.api.requests[-1].result("write")


def test_long_role_reaches_model_whole(cli, space, claude, checkout):
    lines = [f"Long role instruction {n:03} " + "x" * 74 for n in range(260)]
    with (checkout / "knowledge/roles/role-implementer.md").open("a", encoding="utf-8") as stream:
        stream.write("\n" + "\n".join(lines) + "\n")
    _install(claude, checkout)
    run = _session(cli, space, "Implement the login form", "a.py")
    sent = run.api.requests[0].sent
    assert all(sent.count(f"RealityRode part {n} of 4") == 1 for n in range(1, 5))
    assert all(sent.count(line) == 1 for line in lines)
