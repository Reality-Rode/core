"""Write the Codex plugin for this computer, and check that it works.

Codex has no plugin settings, so the plugin's files must name the Python program and the
checkout. They are generated into the records folder, never into the repository.
"""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

from . import claude_agents, claude_doctor, claude_hook, codex_hook
from .org_resolver import find_code_root
from .records_location import RecordsLocationError, record_root

PLUGIN, MARKETPLACE = "realityrode", "realityrode-local"
TESTED_VERSION = "0.180.0"
_MARK = "generated-by-realityrode"


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def build(folder: Path, launcher: list[str]) -> None:
    """Replace the generated plugin in this folder."""
    if folder.exists() and not (folder / _MARK).is_file():
        raise claude_hook.HookError(f"{folder} was not created by this command. Move it away first")
    shutil.rmtree(folder, ignore_errors=True)
    _write(folder / _MARK, "")
    plugin = folder / "plugins" / PLUGIN
    _write(folder / ".agents" / "plugins" / "marketplace.json", {
        "name": MARKETPLACE,
        "plugins": [{"name": PLUGIN, "source": {"source": "local", "path": f"./plugins/{PLUGIN}"}, "category": "Productivity",
                     "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}}],
    })
    for name, content in _files(launcher).items():
        _write(plugin / name, content)


def _files(launcher: list[str]) -> dict[str, str]:
    files = {}
    files[".codex-plugin/plugin.json"] = {
        "name": PLUGIN, "version": "0.4.0",
        "description": "Gives each Codex session a RealityRode role and its policies, checks edits and records the work.",
        "skills": "./skills/", "hooks": "./hooks/hooks.json", "mcpServers": "./.mcp.json",
    }
    files[".mcp.json"] = {"mcpServers": {
        "realityrode-knowledge": {"command": launcher[0], "args": [*launcher[1:], "knowledge"]}}}
    hooks = {}
    for event in (*codex_hook.Adapter.events, *codex_hook.Adapter.notices):
        full = event in ("SessionStart", "UserPromptSubmit", "SubagentStart")
        command = [*launcher, "hook", *(["--full-context"] if full else []), event]
        hook = {"type": "command", "command": shlex.join(command), "commandWindows": subprocess.list2cmdline(command),
                # Codex allows no more at the end. It shows a permission prompt only after that hook.
                "timeout": {"SessionEnd": 3, "PermissionRequest": 10}.get(event, 60)}
        if full:
            hook.update(additionalContextLimit=0, timeout=180)
        hooks[event] = [{"hooks": [hook]}]
    files["hooks/hooks.json"] = {"hooks": hooks}
    doctor = " ".join(_quoted(part) for part in [*launcher, "doctor"])
    for skill in (find_code_root() / "integrations" / "codex" / "skills").glob("*/SKILL.md"):
        # PowerShell needs this before a quoted program.
        text = skill.read_text(encoding="utf-8").replace("{doctor}", f"& {doctor}" if os.name == "nt" else doctor)
        files[f"skills/{skill.parent.name}/SKILL.md"] = text
    return {name: value if isinstance(value, str) else json.dumps(value, indent=2) + "\n" for name, value in files.items()}


def _quoted(part: str) -> str:
    """Quote for PowerShell on Windows and for a POSIX shell elsewhere."""
    if shlex.quote(part.replace("\\", "/")) == part.replace("\\", "/"):
        return part
    return "'" + part.replace("'", "''") + "'" if os.name == "nt" else shlex.quote(part)


def _installed() -> dict[str, bytes]:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    cache = home / "plugins" / "cache" / MARKETPLACE / PLUGIN
    folders = [path for path in cache.glob("*") if path.is_dir()]
    if not folders:
        return {}
    folder, = folders
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _copies(launcher: list[str]) -> tuple[dict[str, bytes], dict[str, bytes]]:
    installed = _installed()
    expected = {name: value.encode() for name, value in _files(launcher).items()}
    # A release number alone does not call for setup.
    manifest = ".codex-plugin/plugin.json"
    for files in (installed, expected):
        if manifest in files:
            files[manifest] = re.sub(rb'"version":\s*"[^"]*"', b'"version"', files[manifest])
    return installed, expected


def with_update(adapter: codex_hook.Adapter, project: str, reply: dict) -> dict:
    """A failed update check must leave the first prompt alone."""
    try:
        if not adapter.launcher or adapter.launcher[-1] != "hook":
            return reply
        launcher = adapter.launcher[:-1]
        installed, expected = _copies(launcher)
        changes = claude_agents.codex_updates(Path(project), adapter.org)
        parts = []
        if installed != expected:
            parts.append("Codex plugin")
        if changes:
            parts.append("role agents")
        if not parts:
            return reply
        digest = hashlib.sha256()
        for files in (installed, expected, changes):
            digest.update(repr(sorted(files.items())).encode())
        command = " ".join(_quoted(part) for part in [*launcher, "setup", "--update", "--project", project])
        if os.name == "nt" and command.startswith("'"):
            command = "& " + command
        sentence = f"Update the RealityRode {' and '.join(parts)} by running `{command}`."
        output = reply["hookSpecificOutput"]
        context = output["additionalContext"] + "\n\nTell the user once in your first reply: " + sentence
        marker = adapter.data / "codex-updates" / f"{date.today()}-{digest.hexdigest()}"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch(exist_ok=False)
        output["additionalContext"] = context
    except FileExistsError:
        pass  # Another chat already showed this change today.
    except Exception:
        return reply
    return reply


def _update(folder: Path, launcher: list[str], project: Path) -> int:
    installed, expected = _copies(launcher)
    changed = installed != expected
    if changed:
        codex = shutil.which("codex")
        if not codex:
            raise ValueError("Put codex on PATH and try again")
        for arguments in (["marketplace", "add", str(folder)], ["add", f"{PLUGIN}@{MARKETPLACE}"]):
            subprocess.run([codex, "plugin", *arguments], check=True, timeout=60)
        if _copies(launcher)[0] != expected:
            raise ValueError("Codex did not install the new copy. Check the local marketplace")
    try:
        org = next((part[6:] for part in launcher if part.startswith("--org=")), None)
        claude_agents.codex_updates(project.absolute(), org, write=True)
    finally:
        if changed:
            print("Codex will ask you to trust the hooks again. Review them in /hooks or restart the desktop app "
                  "and open Settings > Hooks. Until you trust them, checks and records stop.")
        else:
            print("The plugin is unchanged. Codex will not ask you to trust the hooks again.")
    return 0


def setup(argv: list[str], launcher: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="realityrode.py [--org=ORG] setup", description="Write the Codex plugin")
    parser.add_argument("--update", action="store_true", help="Install the update and refresh existing role agents")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    folder = record_root(find_code_root()) / "data" / "codex-plugin"
    try:
        if not args.project.is_dir():
            raise ValueError(f"There is no folder {args.project}")
        build(folder, launcher)
        if args.update:
            return _update(folder, launcher, args.project)
    except (claude_hook.HookError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"RealityRode: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote the Codex plugin for this computer to {folder}.\nCodex itself has not been changed. To install the plugin, run:\n")
    for command in (["codex", "plugin", "marketplace", "add", str(folder)], ["codex", "plugin", "add", f"{PLUGIN}@{MARKETPLACE}"]):
        print("  " + " ".join(_quoted(part) for part in command))
    print("\nThen start Codex in your project, run /hooks, review the RealityRode hooks and trust them.\n"
          "In the desktop app, restart it and open Settings > Hooks instead.\n"
          "Send a message, then ask Codex to use $realityrode:check.")
    return 0


def _codex(codex: str | None) -> claude_doctor.Check:
    try:
        text = claude_doctor._run([codex, "--version"]).stdout if codex else ""
    except (OSError, subprocess.SubprocessError):
        text = ""
    found = re.search(r"\d+\.\d+\.\d+", text)
    if not found:
        return "NOTE", "Codex", "No version found, because `codex` is not on the PATH."
    return ("OK" if found[0] == TESTED_VERSION else "NOTE"), "Codex", (
        found[0] if found[0] == TESTED_VERSION else f"{found[0]}. RealityRode was tested with {TESTED_VERSION}.")


def _plugin(codex: str | None, project: str) -> claude_doctor.Check:
    if not codex:
        return "NOTE", "Plugin", "Not checked, because `codex` is not on the PATH."
    try:  # Listing every marketplace can hang.
        listed = json.loads(claude_doctor._run([codex, "plugin", "list", "--json", "--marketplace", MARKETPLACE], cwd=project).stdout)["installed"]
        mine = next((item for item in listed if item["pluginId"] == f"{PLUGIN}@{MARKETPLACE}"), None)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return "NOTE", "Plugin", "Codex did not list its plugins."
    if not mine:
        return "FAIL", "Plugin", "Not installed. Follow the RealityRode guide for Codex."
    if not mine.get("enabled"):
        return "NOTE", "Plugin", "Turned off in your Codex settings. A project's own settings can still turn it on."
    return "OK", "Plugin", str(mine.get("version"))


def _edit_check(adapter: codex_hook.Adapter, session: str | None) -> claude_doctor.Check:
    """An installed copy from before the edit check, or an untrusted hook, leaves the other hooks working."""
    if not session:
        return "NOTE", "Edit check", "Not checked. Ask Codex to use $realityrode:check."
    if (adapter.folder(session) / codex_hook.EDIT_CHECK).is_file():
        return "OK", "Edit check", "It has run in this session."
    return "FAIL", "Edit check", ("It has not run in this session, so edits are not stopped. Repeat steps 2 to 4 of the RealityRode "
                                  "guide for Codex, trust the hooks and start a new session.")


def doctor(argv: list[str], launcher: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="realityrode.py doctor", description="Check RealityRode in Codex")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--knowledge-dir", type=Path)
    parser.add_argument("--session", default=os.environ.get("CODEX_THREAD_ID"), help="A Codex session that must be admitted")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    args.launcher = [*launcher, "hook"]
    try:
        adapter = codex_hook.Adapter(args)
    except RecordsLocationError as exc:
        return claude_doctor._report([("FAIL", "Records folder", str(exc))], args.json)
    state = None
    if args.session and claude_hook._ID.fullmatch(args.session):
        # An agent has its own thread, and its draft is saved under its parent's name too.
        saved = next(adapter.root.glob(f"*-{args.session}/state.json"), None)
        args.session = saved.parent.name if saved else args.session
        state = adapter.load(args.session)
    project = state["project"] if state else adapter.current_project()
    os.chdir(project)  # The harness finds the project's team from here.
    codex = shutil.which("codex")
    last = claude_doctor._last_hook(adapter, project, None if state else args.session)
    if last[0] == "FAIL":
        last = (*last[:2], f"{last[2]} Codex skips hooks until you trust them: run /hooks in Codex, or open Settings > Hooks in the desktop app.")
    return claude_doctor._report([
        ("OK", "Project", project),
        _codex(codex),
        _plugin(codex, project),
        ("OK", "Interpreter", f"{sys.executable}, Python {sys.version.split()[0]}"),
        claude_doctor._harness(find_code_root()),
        claude_doctor._organization(adapter, project),
        claude_doctor._knowledge(launcher),
        last,
        _edit_check(adapter, args.session if state else None),
    ], args.json)
