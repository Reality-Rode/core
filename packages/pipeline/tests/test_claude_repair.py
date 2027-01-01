"""Repair of the token setup. Nothing may change before the user agreed to it."""
import io
import json
import os
import socket

import pytest

from pipeline import claude_receiver, claude_repair, claude_usage, session_hook
from test_claude_plugin import ROOT, receive  # noqa: F401 - a fixture


@pytest.fixture
def repair(tmp_path, monkeypatch, capsys):
    home, data = tmp_path / "home", tmp_path / "data"
    home.mkdir()
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        port = found.getsockname()[1]
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    for name in claude_usage.settings():
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(claude_usage, "PORT", port)
    monkeypatch.setattr("sys.stdin", io.StringIO())

    def run(*arguments, answers=None):
        if answers is not None:
            terminal = io.StringIO("".join(answer + "\n" for answer in answers))
            terminal.isatty = lambda: True
            monkeypatch.setattr("sys.stdin", terminal)
        capsys.readouterr()
        code = claude_repair.main([f"--data-dir={data}", *arguments])
        done = capsys.readouterr()
        return code, done.out + done.err

    run.settings, run.data, run.port, run.home = home / "settings.json", data, port, home
    yield run
    if claude_receiver.serving(port):
        claude_receiver.stop(port)


def test_without_an_answer_nothing_changes(repair):
    code, text = repair()
    assert code == 0 and "Nothing was changed" in text
    assert all(f"\n{name}: " in f"\n{text}" for name in ("settings", "receiver", "autostart"))
    assert "OTEL_LOG_USER_PROMPTS=0" in text and str(repair.settings) in text
    code, text = repair(answers=["n", "", "no"])
    assert code == 0 and text.count("Left as it is") == 3
    assert list(repair.home.iterdir()) == [] and not repair.data.exists()
    assert claude_receiver.serving(repair.port) is None


def test_only_missing_lines_are_added_and_the_old_file_is_kept(repair):
    before = json.dumps({"model": "opus", "env": {"MINE": "\u00e9", "OTEL_METRICS_EXPORTER": "console"}, "hooks": {}}).encode()
    repair.settings.write_bytes(before)
    code, text = repair(answers=["y", "n", "n"])
    assert code == 0 and "Start a new Claude Code session" in text
    saved = json.loads(repair.settings.read_text(encoding="utf-8"))
    assert list(saved) == ["model", "env", "hooks"] and saved["env"] == {
        **claude_usage.settings(repair.port), "MINE": "\u00e9", "OTEL_METRICS_EXPORTER": "console"}
    [backup] = repair.home.glob("*.bak")
    assert backup.read_bytes() == before
    assert "settings: Nothing to change." in repair("--apply", "settings")[1]


@pytest.mark.skipif(os.name == "nt", reason="Links need a permission on Windows")
def test_linked_settings_stay_a_link(repair, tmp_path):
    real = tmp_path / "dotfiles.json"
    real.write_text("{}")
    real.chmod(0o600)
    repair.settings.symlink_to(real)
    assert repair("--apply", "settings")[0] == 0
    assert repair.settings.is_symlink() and "env" in json.loads(real.read_text()) and real.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("content,words", [
    ('{"env": {"OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": "https://telemetry.example.com/v1/logs"}}', "somewhere else"),
    ('{"env": {"OTEL_LOGS_EXPORTER": "console"}}', "another value for OTEL_LOGS_EXPORTER"),
    ("{broken", "cannot be read"), ('{"env": []}', "cannot be read"),
])
def test_settings_that_someone_chose_are_left_alone(repair, content, words):
    repair.settings.write_text(content)
    code, text = repair("--apply", "settings", "--apply", "receiver")
    assert code == 1 and words in text and repair.settings.read_text() == content
    assert [path.name for path in repair.home.iterdir()] == ["settings.json"] and not repair.data.exists()


def test_settings_that_change_during_the_question_are_not_overwritten(repair):
    repair.settings.write_text("{}")
    change = claude_repair._settings()[1]
    repair.settings.write_text('{"model": "opus"}')
    with pytest.raises(claude_repair.Refused, match="changed in the meantime"):
        change.apply()
    assert repair.settings.read_text() == '{"model": "opus"}'


def test_the_receiver_runs_in_the_background_and_returns_only_with_permission(repair, tmp_path):
    def admit(name):
        assert session_hook.main([f"--data-dir={repair.data}", f"--knowledge-dir={ROOT / 'knowledge'}", "admit", f"--session={name}",
                                  "--task=Implement the form", "--auto-role", f"--claude-session={name}", f"--repo={tmp_path}"]) == 0

    code, text = repair("--apply", "receiver")
    ident = claude_receiver.folder_id(repair.data)
    assert code == 0 and claude_receiver.serving(repair.port) == ident, text
    claude_receiver.stop(repair.port)
    assert claude_receiver.wait_until(repair.port, None)
    admit("one")
    assert not claude_receiver.wait_until(repair.port, ident, 1)
    assert repair("--apply", "autostart")[0] == 0
    admit("two")
    assert claude_receiver.wait_until(repair.port, ident)
    assert repair("--stop")[0] == 0 and claude_receiver.serving(repair.port) is None
    admit("three")
    assert not claude_receiver.wait_until(repair.port, ident, 1)


def test_the_receiver_of_another_organization_is_left_running(repair, receive, tmp_path, monkeypatch):  # noqa: F811
    port = receive(tmp_path / "other")
    monkeypatch.setattr(claude_usage, "PORT", port)
    code, text = repair("--apply", "settings", "--apply", "receiver")
    again, refusal = repair()
    assert again == 1 and "Not repaired" in refusal and "Nothing to repair" not in refusal
    assert code == 1 and "another organization" in text and repair.settings.exists()
    assert repair("--stop")[0] == 1
    assert claude_receiver.serving(port) == claude_receiver.folder_id(tmp_path / "other")
