"""The Claude Code plugin's files, launcher and health check, without the CLI."""
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time

import pytest

from pipeline import claude_doctor, claude_hook, claude_receiver, claude_usage, session_hook

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "integrations" / "claude-code"


def _json(name):
    return json.loads((PLUGIN / name).read_text(encoding="utf-8"))


def _launch(*arguments, checkout=ROOT, **options):
    return subprocess.run([sys.executable, "-I", "-B", str(PLUGIN / "realityrode.py"), f"--checkout={checkout}", *arguments],
                          capture_output=True, text=True, encoding="utf-8", **options)


def test_every_event_is_registered_without_a_shell():
    hooks = _json("hooks/hooks.json")["hooks"]
    signals = [hooks.pop("Notification")[0], hooks["PreToolUse"].pop()]
    assert set(hooks) == set(claude_hook.EVENTS)
    assert signals[1]["matcher"] == "^(AskUserQuestion|ExitPlanMode)$"
    for group in signals:
        [hook] = group["hooks"]
        assert hook["args"][-1] == "signal" and hook["timeout"] == 10 and "onFailure" not in hook
    for event, [group] in hooks.items():
        [hook] = group["hooks"]
        assert hook["command"] == "${user_config.python}" and hook["args"][-2:] == ["hook", event]
        assert hook.get("onFailure") == (claude_hook.POLICY_ON_FAILURE if event == "PreToolUse" else None)
        assert group.get("matcher") == (claude_hook.POLICY_MATCHER if event == "PreToolUse" else None)


def test_the_manifest_requires_a_version_that_blocks_on_failure():
    manifest = _json(".claude-plugin/plugin.json")
    assert manifest["engines"]["claude-code"] == ">=" + ".".join(map(str, claude_hook.MIN_VERSION))
    # Claude Code does not pass a default value to a hook, so each setting must be entered.
    assert all(option["required"] and "default" not in option for option in manifest["userConfig"].values())


def test_the_workflow_skill_matches_the_shared_one():
    shared = (ROOT / ".claude/skills/realityrode-workflow/SKILL.md").read_text(encoding="utf-8").splitlines()
    packaged = (PLUGIN / "skills/workflow/SKILL.md").read_text(encoding="utf-8")
    packaged = re.sub(r'"\$\{user_config\.python\}".* session workflow', "python -m pipeline.session_hook workflow", packaged)
    packaged = packaged.replace("```bash", "```powershell").replace("name: workflow", "name: realityrode-workflow")
    packaged = packaged.replace("In PowerShell, put `& ` in front of the command.\n\n", "")
    assert packaged.splitlines() == shared


@pytest.mark.parametrize("event", ["PreToolUse", "UserPromptSubmit"])
def test_a_wrong_checkout_is_explained_and_never_blocks_a_prompt(tmp_path, event):
    run = _launch("--org=default", "hook", event, checkout=tmp_path, input="{}")
    reply = json.loads(run.stdout)
    assert run.returncode == 0 and "/plugin configure realityrode" in run.stdout
    assert (reply.get("hookSpecificOutput", {}).get("permissionDecision") == "deny") is (event == "PreToolUse")


def test_the_launcher_knows_every_event_and_the_organization(tmp_path):
    spec = importlib.util.spec_from_file_location("realityrode", PLUGIN / "realityrode.py")
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    assert set(launcher.EVENTS) == set(claude_hook.EVENTS)
    run = _launch("--org=missing-team", "session", "workflow", "preview", "--task", "x", "--workflow", "feature-delivery-v2")
    assert run.returncode and "missing-team" in run.stdout + run.stderr


@pytest.mark.parametrize("line", ["import a_missing_package", "raise SystemExit(2)"])
def test_a_hook_that_cannot_start_never_erases_a_prompt(tmp_path, line):
    fake = tmp_path / "packages" / "pipeline" / "src" / "pipeline"
    fake.mkdir(parents=True)
    (fake / "__init__.py").touch()
    (fake / "claude_hook.py").write_text(line)
    run = _launch("hook", "UserPromptSubmit", checkout=tmp_path)
    assert run.returncode == 0 and "RealityRode is not active" in json.loads(run.stdout)["systemMessage"]


def test_the_launcher_uses_the_checkout_in_its_settings(tmp_path):
    fake = tmp_path / "a checkout" / "packages" / "pipeline" / "src" / "pipeline"
    fake.mkdir(parents=True)
    (fake / "__init__.py").touch()
    (fake / "claude_hook.py").write_text("def main(arguments, launcher):\n    print(arguments, launcher[-1], __file__)\n    return 0\n")
    run = _launch("--org=team", "hook", "Stop", checkout=tmp_path / "a checkout")
    assert run.returncode == 0 and "['--org=team', 'Stop'] hook" in run.stdout and "a checkout" in run.stdout


def test_setup_only_prints_commands(tmp_path):
    run = subprocess.run([sys.executable, "-I", "-B", str(PLUGIN / "realityrode.py"), "setup"], cwd=tmp_path,
                         capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0 and "have not been run" in run.stdout and "--scope local" in run.stdout
    assert list(tmp_path.iterdir()) == []


def _free_port():
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return found.getsockname()[1]


@pytest.fixture
def doctor(tmp_path, monkeypatch, capsys):
    """Run the check with a stand-in for the Claude Code program."""
    project, home = tmp_path / "project folder", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    listed = [{"id": "realityrode@realityrode-local", "enabled": True, "version": "0.1.0", "scope": "local",
               "projectPath": str(project)}]

    def write(trusted=True, hook=True):
        projects = {project.as_posix(): {"hasTrustDialogAccepted": trusted}}
        (home / ".claude.json").write_text(json.dumps({"projects": projects}))
        note = claude_hook.Adapter(args).last_hook(str(project))
        note.parent.mkdir(parents=True, exist_ok=True)
        note.unlink(missing_ok=True)
        if hook:
            note.write_text(json.dumps({"event": "Stop", "time": time.time()}))

    def answer(command, **options):
        out = json.dumps(listed) if "plugin" in command else "2.1.358 (Claude Code)" if "--version" in command else "abc1234"
        return subprocess.CompletedProcess(command, 0, out, "")

    def run(*arguments):
        capsys.readouterr()
        monkeypatch.chdir(run.folder)
        code = claude_doctor.main([f"--data-dir={tmp_path / 'data'}", f"--knowledge-dir={ROOT / 'knowledge'}", "--json", *arguments])
        reply = json.loads(capsys.readouterr().out)
        assert (code == 0) is reply["active"]
        return {item["name"]: (item["result"], item["detail"]) for item in reply["checks"]}

    args = type("Args", (), {"org": None, "data_dir": tmp_path / "data", "knowledge_dir": None, "launcher": None})
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    monkeypatch.delenv("AI_AGENT", raising=False)
    for name in claude_usage.settings():
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(claude_usage, "PORT", _free_port())  # The developer may run a real receiver.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.chdir(project)
    monkeypatch.setattr(claude_doctor.shutil, "which", lambda name: "claude")
    monkeypatch.setattr(claude_doctor, "_run", answer)
    monkeypatch.setattr(claude_doctor, "_knowledge", lambda launcher: ("OK", "Knowledge server", "7 tools"))
    write()
    run.folder = project
    run.write, run.listed, run.project, run.args = write, listed, project, args
    run.settings = home / "settings.json"
    return run


def _failed(checks):
    return {name for name, (result, _) in checks.items() if result == "FAIL"}


def test_a_working_installation_passes(doctor):
    assert _failed(doctor()) == set()


def test_good_settings_without_a_hook_are_not_a_pass(doctor):
    doctor.write(hook=False)
    checks = doctor()
    assert _failed(checks) == {"Last hook"} and "No hook has run in this folder" in checks["Last hook"][1]


def test_an_untrusted_folder_is_named_with_its_fix(doctor):
    doctor.write(trusted=False, hook=False)
    result, detail = doctor()["Folder trust"]
    assert result == "FAIL" and "hooks are inactive here" in detail and "accept the trust question" in detail
    # A hook that ran is stronger evidence than the saved setting.
    doctor.write(trusted=False)
    assert doctor()["Folder trust"][0] == "NOTE"


def test_trust_covers_folders_inside(doctor):
    inside = doctor.project / "sub"
    inside.mkdir()
    assert claude_doctor._trust(str(inside), False)[0] == "OK"
    assert claude_doctor._trust(str(doctor.project.parent), False)[0] == "FAIL"


def test_a_check_inside_the_project_finds_it(doctor):
    subprocess.run(["git", "init", "-q", str(doctor.project)], check=True)
    doctor.folder = doctor.project / "src"
    doctor.folder.mkdir()
    checks = doctor()
    assert _failed(checks) == set() and checks["Project"][1] == str(doctor.project)


def test_an_old_hook_is_not_proof(doctor):
    doctor.write(trusted=False)
    note = claude_hook.Adapter(doctor.args).last_hook(str(doctor.project))
    os.utime(note, (time.time() - 90000,) * 2)
    checks = doctor()
    assert _failed(checks) == {"Folder trust", "Last hook"} and "too long ago" in checks["Last hook"][1]


@pytest.mark.parametrize("change,words", [
    ({"enabled": False}, "turned off"), ({"projectPath": os.path.abspath(os.sep)}, "Not installed for this folder"),
    ({"errors": ["broken"]}, "could not load"),
])
def test_plugin_problems_are_named(doctor, change, words):
    doctor.listed[0].update(change)
    result, detail = doctor()["Plugin"]
    assert result == "FAIL" and words in detail


def test_an_old_claude_code_and_an_unknown_session_fail(doctor, monkeypatch):
    monkeypatch.setenv("AI_AGENT", "claude-code_2-1-200_harness")
    checks = doctor("--session", "not-admitted")
    assert "claude update" in checks["Claude Code"][1] and "has not admitted" in checks["Last hook"][1]


def test_a_wrong_organization_and_a_failed_hook_are_reported(doctor, tmp_path):
    adapter = claude_hook.Adapter(doctor.args)
    adapter.last_problem(str(tmp_path)).write_text("PreToolUse: in another project")
    assert _failed(doctor()) == set()
    adapter.last_problem(str(doctor.project)).write_text("PreToolUse: broken")
    checks = doctor("--org=missing-team")
    assert _failed(checks) == {"Organization", "Last hook"} and "broken" in checks["Last hook"][1]


def test_the_knowledge_server_is_really_started():
    launcher = [sys.executable, "-I", "-B", str(PLUGIN / "realityrode.py"), f"--checkout={ROOT}", "--org=default"]
    assert claude_doctor._knowledge(launcher)[0] == "OK"
    result, name, detail = claude_doctor._knowledge([*launcher[:-1], "--org=missing-team"])
    assert result == "FAIL" and "gave no answer" in detail


def test_a_missing_records_folder_is_a_failed_check(tmp_path, monkeypatch, capsys):
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".records-location.json").write_text(json.dumps(
        {"tool": "realityrode-records", "schema": 1, "id": "a" * 32, "home": str(tmp_path / "unplugged")}))
    monkeypatch.setattr(claude_hook, "find_code_root", lambda: root)
    assert claude_doctor.main(["--json"]) == 1
    [check] = json.loads(capsys.readouterr().out)["checks"]
    assert check["result"] == "FAIL" and "records folder is missing" in check["detail"]


@pytest.fixture
def receive():
    """Start receivers and stop them afterwards."""
    started = []

    def start(data):
        server = claude_receiver.Receiver(data, 0)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        started.append((server, thread))
        return server.server_port

    yield start
    for server, thread in started:
        server.shutdown()
        thread.join()
        server.server_close()


def _measure(doctor, port, **changes):
    doctor.settings.write_text(json.dumps({"env": {**claude_usage.settings(port), **changes}}))


def test_missing_token_setup_is_named_but_is_not_a_failure(doctor, tmp_path):
    checks = doctor()
    result, detail = checks["Token use"]
    assert _failed(checks) == set() and result == "WARN"
    assert "OTEL_LOGS_EXPORTER" in detail and "receiver is not running" in detail
    assert not doctor.settings.exists() and not claude_usage.folder(tmp_path / "data").exists()
    doctor.settings.write_text("{broken")
    assert "cannot be read" in doctor()["Token use"][1]


def test_token_setup_passes_once_this_session_is_saved(doctor, receive, tmp_path):
    _measure(doctor, receive(tmp_path / "data"))
    assert doctor()["Token use"][0] == "OK"
    result, detail = doctor("--session", "one")["Token use"]
    assert result == "WARN" and "nothing is saved for this session" in detail
    folder = claude_usage.folder(tmp_path / "data")
    folder.mkdir()
    (folder / "one.jsonl").write_text(json.dumps({"at": 1, "sequence": 1}) + "\n")
    assert doctor("--session", "one")["Token use"] == ("OK", "Measured for this session")


def test_a_receiver_that_does_not_fit_is_named(doctor, receive, tmp_path):
    port = receive(tmp_path / "another organization")
    _measure(doctor, port)
    detail = doctor()["Token use"][1]
    assert detail.startswith("Nothing is broken and no repair is needed.")
    assert "another organization" in detail and f"receive --port {port}" in detail and "lacks" not in detail
    with socket.create_server(("127.0.0.1", 0)) as silent:
        silent.listen()
        threading.Thread(target=lambda: silent.accept()[0].close()).start()
        _measure(doctor, silent.getsockname()[1])
        assert "another program or an older receiver" in doctor()["Token use"][1]


@pytest.mark.parametrize("endpoint", ["https://telemetry.example.com/v1/logs", "http://127.0.0.1:port/v1/logs"])
def test_telemetry_that_goes_elsewhere_is_left_alone(doctor, endpoint):
    _measure(doctor, 1, OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=endpoint)
    result, detail = doctor()["Token use"]
    assert result == "WARN" and "somewhere else" in detail and "Start it" not in detail


def test_a_session_admitted_by_hand_needs_no_plugin(doctor, tmp_path, monkeypatch):
    doctor.listed.clear()
    doctor.write(trusted=False, hook=False)
    assert _failed(doctor("--session", "chat")) == {"Plugin", "Folder trust", "Last hook"}
    session_hook.main([f"--data-dir={tmp_path / 'data'}", f"--knowledge-dir={ROOT / 'knowledge'}", "admit", "--session=mine",
                       "--task=Implement the form", "--auto-role", "--claude-session=chat", f"--repo={doctor.project}"])
    checks = doctor("--session", "chat")
    assert _failed(checks) == set() and "no hook checks its edits" in checks["Admission"][1]
    assert checks["Token use"][0] == "WARN"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "chat")
    assert _failed(doctor()) == set()
    assert "Plugin" in _failed(doctor("--session", "another"))
    # A plugin that is installed but broken still needs a repair.
    doctor.listed.append({"id": "realityrode@realityrode-local", "enabled": True, "errors": ["broken"]})
    assert "Plugin" in _failed(doctor())
