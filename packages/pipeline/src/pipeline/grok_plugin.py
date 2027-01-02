"""Write the Grok Build plugin for this computer, and check that it works.

The plugin's files must name the Python program and the checkout, so they are generated into
the records folder, never into the repository.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from . import claude_agents, claude_doctor, claude_hook, grok_hook
from .codex_plugin import _MARK, _quoted, _write
from .org_resolver import find_code_root
from .records_location import RecordsLocationError, record_root

PLUGIN = "realityrode"
TESTED_VERSION = "1.0.122"


def agents(org_id: str | None) -> tuple[dict[str, str], list[str]]:
    """Return the file name and content of the agent for each active role, and why others have none."""
    files, problems = {}, []
    for ident, path in claude_agents.active_roles(org_id).items():
        try:
            files[f"{claude_agents.agent_name(ident)}.md"] = claude_agents.render(path, "grok-build")
        except (KeyError, IndexError, ValueError) as exc:  # Such as a role file without an ID.
            problems.append(str(exc) if type(exc) is ValueError else f"{ident} can't be read")
    return files, problems


def build(folder: Path, launcher: list[str], roles: dict[str, str]) -> None:
    """Replace the generated plugin in this folder."""
    if folder.exists() and not (folder / _MARK).is_file():
        raise claude_hook.HookError(f"{folder} was not created by this command. Move it away first")
    shutil.rmtree(folder, ignore_errors=True)
    _write(folder / _MARK, "")
    _write(folder / "plugin.json", {
        "name": PLUGIN, "version": "0.3.1",
        "description": "Gives each Grok Build session a RealityRode role and its policies, checks edits and records the work."})
    _write(folder / ".mcp.json", {"mcpServers": {
        "realityrode-knowledge": {"command": launcher[0], "args": [*launcher[1:], "knowledge"]}}})
    # With `args`, Grok Build starts the program without a shell on every system.
    hooks = {event: [{"hooks": [{"type": "command", "command": launcher[0], "args": [*launcher[1:], "hook", event], "timeout": 60,
                                 # Otherwise a hook that crashes or takes too long lets the call through.
                                 **({"failClosed": True} if event == "PreToolUse" else {})}]}]
             for event in (*grok_hook.Adapter.events, *grok_hook.Adapter.notices)}
    _write(folder / "hooks" / "hooks.json", {"hooks": hooks})
    # Forward slashes work in PowerShell and Bash.
    doctor = " ".join(_quoted(part.replace("\\", "/") if os.name == "nt" else part) for part in [*launcher, "doctor"])
    for skill in (find_code_root() / "integrations" / "grok" / "skills").glob("*/SKILL.md"):
        text = skill.read_text(encoding="utf-8").replace("{doctor}", doctor)
        _write(folder / "skills" / skill.parent.name / "SKILL.md", text)
    for name, text in roles.items():
        _write(folder / "agents" / name, text)


def setup(argv: list[str], launcher: list[str]) -> int:
    argparse.ArgumentParser(prog="realityrode.py [--org=ORG] setup", description="Write the Grok Build plugin").parse_args(argv)
    folder = record_root(find_code_root()) / "data" / "grok-plugin"
    try:
        org = next((part.removeprefix("--org=") for part in launcher if part.startswith("--org=")), None)
        roles, problems = agents(org)
        build(folder, launcher, roles)
    except (claude_hook.HookError, OSError, ValueError) as exc:
        print(f"RealityRode: {exc}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"RealityRode: a role gets no agent. {problem}", file=sys.stderr)
    print(f"Wrote the Grok Build plugin for this computer to {folder}.\nGrok Build itself has not been changed. "
          f"To install the plugin, run:\n\n  grok plugin install {_quoted(str(folder))} --trust\n\n"
          "Then start Grok Build in your project, trust the folder, send a message and run /realityrode:check.")
    return 0


def _grok(grok: str | None) -> claude_doctor.Check:
    try:
        text = claude_doctor._run([grok, "--version"]).stdout if grok else ""
    except (OSError, subprocess.SubprocessError):
        text = ""
    found = re.search(r"\d+\.\d+\.\d+", text)
    if not found:
        return "NOTE", "Grok Build", "No version found, because `grok` is not on the PATH."
    return ("OK", "Grok Build", found[0]) if found[0] == TESTED_VERSION else (
        "NOTE", "Grok Build", f"{found[0]}. RealityRode was tested with {TESTED_VERSION}.")


def _agents(org_id: str | None) -> claude_doctor.Check:
    try:
        wanted, problems = agents(org_id)
        folder = record_root(find_code_root()) / "data" / "grok-plugin" / "agents"
        found = {path.name: path.read_text(encoding="utf-8") for path in folder.glob("*.md")}
    except (OSError, ValueError) as exc:
        return "FAIL", "Role agents", f"They could not be checked: {exc}."
    if problems:
        return "NOTE", "Role agents", f"{len(problems)} roles have none. {problems[0]}."
    return ("OK", "Role agents", f"{len(found)} available, such as realityrode:rr-reviewer.") if found == wanted else (
        "NOTE", "Role agents", "The roles changed since the plugin was set up. Repeat the setup to update their agents.")


def doctor(argv: list[str], launcher: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="realityrode.py doctor", description="Check RealityRode in Grok Build")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--knowledge-dir", type=Path)
    parser.add_argument("--session", help="A Grok Build session that must be admitted")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    grok_hook.forget_other_applications()
    args.launcher = [*launcher, "hook"]
    try:
        adapter = grok_hook.Adapter(args)
    except RecordsLocationError as exc:
        return claude_doctor._report([("FAIL", "Records folder", str(exc))], args.json)
    state = adapter.load(args.session) if args.session and claude_hook._ID.fullmatch(args.session) else None
    project = state["project"] if state else adapter.current_project()
    os.chdir(project)  # The harness finds the project's team from here.
    last = claude_doctor._last_hook(adapter, project, args.session)
    if last[0] == "FAIL":
        last = (*last[:2], f"{last[2]} Grok Build skips hooks until you trust the folder: run /hooks-trust.")
    return claude_doctor._report([
        ("OK", "Project", project),
        _grok(shutil.which("grok")),
        ("OK", "Interpreter", f"{sys.executable}, Python {sys.version.split()[0]}"),
        claude_doctor._harness(find_code_root()),
        claude_doctor._organization(adapter, project),
        claude_doctor._knowledge(launcher),
        _agents(args.org),
        last,
    ], args.json)
