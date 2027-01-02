"""Local plugin updates, without a Codex account or session."""
from argparse import Namespace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from pipeline import claude_agents, claude_hook, codex_hook, codex_plugin as plugin


@pytest.fixture
def installation(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setattr(plugin, "record_root", lambda root: tmp_path)
    cache = home / "plugins/cache" / plugin.MARKETPLACE / plugin.PLUGIN / "0.4.0"
    project = tmp_path / "game project"
    project.mkdir()
    launcher = ["a python", "-I", "realityrode.py", "--org=team"]
    folder = tmp_path / "data/codex-plugin"
    plugin.build(folder, launcher)
    source = folder / "plugins" / plugin.PLUGIN
    shutil.copytree(source, cache)
    adapter = codex_hook.Adapter(Namespace(launcher=[*launcher, "hook"], org="team", data_dir=tmp_path, knowledge_dir=None))
    monkeypatch.setattr(claude_hook.Adapter, "begin", lambda *args: {"hookSpecificOutput": {"additionalContext": "role"}})

    def first(parent=None):
        return adapter.begin({}, "new", parent, str(project), "label", "task")["hookSpecificOutput"]["additionalContext"]

    def update():
        return plugin.setup(["--update", "--project", str(project)], launcher)

    return cache, project, first, update, source


def test_first_message_uses_installed_content_and_repeats_only_for_a_change(installation, monkeypatch):
    cache, _, first, _, _ = installation
    manifest = cache / ".codex-plugin/plugin.json"
    manifest.write_bytes(manifest.read_bytes().replace(b"0.4.0", b"0.1.0"))
    assert first() == "role"
    (cache / "skills/check/SKILL.md").write_text("old")
    assert first("parent") == "role"
    message = first()
    assert message.startswith("role\n\n") and message.count("--org=team setup --update --project") == 1
    assert "game project" in message and first() == "role"
    (cache / "hooks/hooks.json").unlink()
    assert "setup --update" in first()

    class Tomorrow:
        today = staticmethod(lambda: "tomorrow")

    monkeypatch.setattr(plugin, "date", Tomorrow)
    assert "setup --update" in first()
    monkeypatch.setattr(plugin, "_installed", lambda: 1 / 0)
    assert first() == "role"


def test_update_installs_and_checks_the_copy_without_creating_agents(installation, monkeypatch, capsys):
    cache, project, first, update, source = installation
    (cache / "obsolete").touch()
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if command[2] == "add":
            shutil.rmtree(cache)
            shutil.copytree(source, cache)

    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setattr(plugin.subprocess, "run", run)
    assert update() == 0
    assert commands[-1] == ["codex", "plugin", "add", "realityrode@realityrode-local"]
    assert "will ask" in capsys.readouterr().out
    assert first() == "role" and not (project / ".codex").exists()


def test_update_refreshes_only_existing_unedited_agents(installation, tmp_path, monkeypatch, capsys):
    _, project, first, update, _ = installation
    folder = project / ".codex/agents"
    folder.mkdir(parents=True)
    roles = {}
    for name in ("one", "two", "three", "four"):
        path = tmp_path / f"role-{name}.md"
        path.write_text(f"---\nid: role-{name}\n---\nOld.")
        roles[path.stem] = path
        if name != "four":
            content = claude_agents.render(path, "codex")
            if name == "three":
                content = content.partition("# Agent checksum: ")[0]
            (folder / f"rr-{name}.toml").write_text(content)
        if name != "three":
            path.write_text(path.read_text().replace("Old.", "New."))
    monkeypatch.setattr(claude_agents, "active_roles", lambda org: roles if org == "team" else {})
    edited = folder / "rr-two.toml"
    edited.write_text(edited.read_text().replace("Old.", "Mine."))
    assert "role agents" in first()
    assert update() == 0
    output = capsys.readouterr().out
    assert "will not ask" in output and "Left rr-two.toml" in output
    assert "Mine." in edited.read_text() and "New." in (folder / "rr-one.toml").read_text()
    assert "Agent checksum" in (folder / "rr-three.toml").read_text()
    assert not (folder / "rr-four.toml").exists()


@pytest.mark.skipif(not os.environ.get("RR_CODEX_TRUST_BIN"), reason="Set RR_CODEX_TRUST_BIN to a Codex executable")
def test_codex_trust_in_a_disposable_home(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parent / "codex_cli"))
    from codex_rig import Codex

    codex = Codex([os.environ["RR_CODEX_TRUST_BIN"]], tmp_path / "rig")
    script = tmp_path / "launcher.py"
    script.write_text("pass")
    folder = tmp_path / "market"
    plugin.build(folder, [sys.executable, str(script)])
    codex.cli("plugin", "marketplace", "add", str(folder))
    codex.cli("plugin", "add", "realityrode@realityrode-local")

    def hooks():
        command = [*codex.command, "app-server", *codex.offline(9)]
        with subprocess.Popen(command, cwd=codex.project, env=codex.environment, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True, encoding="utf-8") as process:
            try:
                init = {"clientInfo": {"name": "probe", "version": "1"}, "capabilities": {"experimentalApi": True}}
                for number, (method, params) in enumerate([("initialize", init), ("hooks/list", {"cwds": [str(codex.project)]})]):
                    print(json.dumps(dict(id=number, method=method, params=params)), file=process.stdin, flush=True)
                    for line in process.stdout:
                        reply = json.loads(line)
                        if reply.get("id") == number:
                            break
                return reply["result"]["data"][0]["hooks"]
            finally:
                process.kill()

    original = hooks()
    assert len(original) == len(codex_hook.Adapter.events) + len(codex_hook.Adapter.notices)
    with (codex.home / ".codex/config.toml").open("a", encoding="utf-8") as config:
        for hook in original:
            definition, content = hook["currentHash"].split("/")
            print(f'\n[hooks.state."{hook["key"]}"]\ntrusted_hash = "{definition}"\ntrusted_content_hash = "{content}"', file=config)
    assert {hook["trustStatus"] for hook in hooks()} == {"trusted"}
    script.write_text("print(1)")
    assert {hook["trustStatus"] for hook in hooks()} == {"trusted"}
    path = next(codex.home.rglob("hooks.json"))
    for file in (path, path.parents[1] / "skills/check/SKILL.md"):
        before = file.read_bytes()
        file.write_bytes(before + b" ")
        assert {hook["trustStatus"] for hook in hooks()} == {"modified"}
        file.write_bytes(before)
