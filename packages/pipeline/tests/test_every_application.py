"""Features of the shared hook adapter, through each application's own adapter. No CLI is needed."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from pipeline import claude_hook, codex_hook, grok_hook, opencode_hook
import pytest

ROOT = Path(__file__).resolve().parents[3]
SESSION = "01a2ccd9-4302-7d51-8fc0-e50c92f2a39b"


def _patch(path):
    return "apply_patch", {"command": f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch"}


APPLICATIONS = {
    "claude": (claude_hook, lambda path: ("Write", {"file_path": str(path), "content": "x"})),
    "codex": (codex_hook, _patch),
    "opencode": (opencode_hook, lambda path: ("Write", {"file_path": str(path)})),
    "grok": (grok_hook, lambda path: ("write", {"file_path": str(path)})),
}


class Application:
    def __init__(self, name, tmp_path, monkeypatch, capsys):
        self.module, self.call = APPLICATIONS[name]
        self.project, self.data, self.knowledge = tmp_path / "project", tmp_path / "data", ROOT / "knowledge"
        self.monkeypatch, self.capsys = monkeypatch, capsys
        self.project.mkdir()
        for variable in ("HOME", "USERPROFILE", "CODEX_HOME", "GROK_HOME"):
            monkeypatch.setenv(variable, str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(self.project))
        for variable in ("AI_AGENT", "CODEX_THREAD_ID"):
            monkeypatch.delenv(variable, raising=False)
        monkeypatch.chdir(self.project)
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "start")

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *arguments],
                       cwd=self.project, check=True, capture_output=True)

    def _main(self, *arguments):
        self.capsys.readouterr()
        code = self.module.main([f"--data-dir={self.data}", f"--knowledge-dir={self.knowledge}", *arguments])
        out, err = self.capsys.readouterr()
        assert code == 0, err
        return out

    def fire(self, event, **changes):
        sent = {"session_id": SESSION, "cwd": str(self.project), "hook_event_name": event, "tool_use_id": "call_1", **changes}
        self.monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(sent).encode())))
        reply = json.loads(self._main(event))
        assert not reply.get("systemMessage"), reply
        return reply

    def start(self, prompt):
        self.fire("UserPromptSubmit", prompt=prompt)
        return json.loads((self.data / "role-sessions" / f"{SESSION}.json").read_text(encoding="utf-8"))["role_id"]

    def edit(self, path):
        """Change a file without asking first, as a shell command or a failed check would."""
        (self.project / path).write_text("x", encoding="utf-8")
        tool, arguments = self.call(path)
        self.fire("PostToolUse", tool_name=tool, tool_input=arguments, tool_response="done")

    def command(self, name, *arguments):
        return self._main(name, f"--session={SESSION}", *arguments)

    def runs(self):
        path = self.data / "role-runs.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


@pytest.fixture(params=APPLICATIONS)
def application(request, tmp_path, monkeypatch, capsys):
    return Application(request.param, tmp_path, monkeypatch, capsys)


def test_a_request_for_a_specialist_starts_with_its_role(application):
    assert application.start("Do a security review of the login code") == "role-security-reviewer"


def test_a_forbidden_edit_is_recorded_before_the_role_changes(application):
    assert application.start("Review the login diff") == "role-reviewer"
    application.edit("a.py")
    application.command("role", "--role=role-implementer")
    [run] = application.runs()
    assert run["role_id"] == "role-reviewer" and not run["compliant"] and "a.py" in json.dumps(run["git_check"])


def test_a_deleted_folder_does_not_stop_the_record(application):
    application.start("Implement the login form")
    application.edit("a.py")
    application.fire("SessionEnd")
    os.chdir(application.project.parent)
    application.monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(application.project.parent))
    shutil.rmtree(application.project, onexc=lambda remove, path, _: (os.chmod(path, 0o700), remove(path)))
    application.command("complete", "--outcome=unknown")
    [run] = application.runs()
    assert "the project folder no longer exists" in run["reason"]


def test_a_file_that_a_tool_writes_does_not_fail_the_session(application, tmp_path):
    organization = tmp_path / "organization"
    shutil.copytree(application.knowledge, organization / "knowledge")
    (organization / "org.yaml").write_text(json.dumps({
        "schema_version": 1, "id": "default", "name": "Example",
        "active_roles": [path.stem for path in sorted((application.knowledge / "roles").glob("*.md"))],
        "tool_written_files": ["Settings.asset"]}), encoding="utf-8")
    application.knowledge = organization / "knowledge"
    application.start("Review the login diff")
    (application.project / "Settings.asset").write_text("x", encoding="utf-8")
    application.command("complete", "--outcome=unknown")
    [run] = application.runs()
    assert run["compliant"] and run["git_check"]["external"] == {"tool_written": ["Settings.asset"]}
