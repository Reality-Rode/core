"""Check that RealityRode works inside Claude Code, and say how to fix what does not.

Settings can look right while Claude Code ignores them, for example in a folder that the
user has not trusted. So this passes only if a hook really ran for the project or session.
WARN means that RealityRode works but an optional part, such as token use, does not. It reads Claude Code's settings and changes nothing.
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
import time
from typing import Any
from urllib.parse import urlsplit

from . import claude_hook, claude_usage
from .org_resolver import find_code_root
from .records_location import RecordsLocationError

PLUGIN = "realityrode"
_SECONDS = 30
_RECENT = 24 * 60 * 60  # An older hook does not show that hooks still run.
Check = tuple[str, str, str]  # Result, name and detail.
_NOT_INSTALLED = "Not installed for this folder. Follow the RealityRode guide for Claude Code."


def _run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_SECONDS,
                          check=False, **options)


def _same(first: str | Path, second: str | Path) -> bool:
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))


def _harness(root: Path) -> Check:
    try:
        revision = _run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"]).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        revision = ""
    return "OK", "Harness", f"{root}, revision {revision or 'unknown'}"


def _claude_code(claude: str | None) -> Check:
    needed = ".".join(map(str, claude_hook.MIN_VERSION))
    # Inside a session, this names the version that is really running.
    text = os.environ.get("AI_AGENT", "") if os.environ.get("AI_AGENT", "").startswith("claude-code_") else ""
    if not text and claude:
        try:
            text = _run([claude, "--version"]).stdout
        except (OSError, subprocess.SubprocessError):
            pass
    found = re.search(r"(\d+)[.-](\d+)[.-](\d+)", text)
    if not found:
        return "FAIL", "Claude Code", f"No version found. Install Claude Code {needed} or later and make sure `claude` runs."
    version = ".".join(found.groups())
    if tuple(map(int, found.groups())) < claude_hook.MIN_VERSION:
        return "FAIL", "Claude Code", f"{version} is too old. Run `claude update` to get {needed} or later."
    return "OK", "Claude Code", version


def _plugin(claude: str | None, project: str) -> Check:
    if not claude:
        return "NOTE", "Plugin", "Not checked, because `claude` is not on the PATH."
    try:
        listed = json.loads(_run([claude, "plugin", "list", "--json"], cwd=project).stdout)
        mine = [item for item in listed if str(item.get("id", "")).split("@")[0] == PLUGIN]
    except (OSError, ValueError, AttributeError, TypeError, subprocess.SubprocessError):
        return "NOTE", "Plugin", "Claude Code did not list its plugins."
    # A plugin installed for another project is listed too.
    here = [item for item in mine if not item.get("projectPath") or _same(item["projectPath"], project)]
    if not here:
        return "FAIL", "Plugin", _NOT_INSTALLED
    for item in here:
        if item.get("errors"):
            return "FAIL", "Plugin", "Installed, but Claude Code could not load it. Open /plugin to see the error."
    if not any(item.get("enabled") for item in here):
        return "FAIL", "Plugin", f"Installed but turned off. Run `claude plugin enable {here[0]['id']} --scope {here[0].get('scope')}`."
    active = next(item for item in here if item.get("enabled"))
    return "OK", "Plugin", f"{active.get('version')}, installed for scope {active.get('scope')}"


def _ran_recently(adapter: claude_hook.Adapter, project: str) -> bool:
    try:
        return time.time() - adapter.last_hook(project).stat().st_mtime < _RECENT
    except OSError:
        return False


def _trust(project: str, ran: bool) -> Check:
    folder = os.environ.get("CLAUDE_CONFIG_DIR")
    path = Path(folder) / ".claude.json" if folder else Path.home() / ".claude.json"
    try:
        projects = json.loads(path.read_text(encoding="utf-8")).get("projects") or {}
        trusted = [name for name, saved in projects.items() if saved.get("hasTrustDialogAccepted") is True]
    except (OSError, ValueError, AttributeError):
        return "NOTE", "Folder trust", "Claude Code has not saved this yet."
    # Trust in a folder covers the folders inside it.
    places = [Path(project).absolute(), *Path(project).absolute().parents]
    if any(_same(name, place) for name in trusted for place in places):
        return "OK", "Folder trust", "Trusted"
    if ran:
        # Claude Code 2.1.358 runs a plugin's hooks with -p in such a folder, but not hooks from settings files.
        return "NOTE", "Folder trust", "Not trusted. Hooks did run here, so this was a session with -p."
    return "FAIL", "Folder trust", (
        "Claude Code does not trust this folder, so hooks are inactive here. Run `claude` in it without -p and accept "
        "the trust question.")


def _organization(adapter: claude_hook.Adapter, project: str) -> Check:
    try:
        reply = adapter.harness("suggest-role", "--task=Check the RealityRode connection", f"--repo={project}")
        if reply.get("ok") is not True:
            raise claude_hook.HookError(str(reply.get("error") or "the harness refused the request"))
    except (claude_hook.HookError, OSError, ValueError) as exc:
        return "FAIL", "Organization", f"The harness did not answer: {exc}. Check the organization that the plugin uses."
    return "OK", "Organization", str(reply.get("org_id") or adapter.org or "default")


def _records(adapter: claude_hook.Adapter) -> tuple[str, Path]:
    """Return the organization and its data folder."""
    from .org_context import resolve_org
    from .org_resolver import select_org

    org = select_org(adapter.org)
    return org, adapter.data if adapter.data_dir else resolve_org(find_code_root(), org).data_dir


def _admitted_by_hand(adapter: claude_hook.Adapter, session: str | None) -> bool:
    """True if someone ran `admit --claude-session` for this session, so that it needs no plugin."""
    if not session or not claude_hook._ID.fullmatch(session) or adapter.load(session):
        return False
    try:
        for path in (_records(adapter)[1] / "role-sessions").glob("*.json"):
            try:
                if (json.loads(path.read_text(encoding="utf-8")).get("claude_usage") or {}).get("session") == session:
                    return True
            except (OSError, ValueError, AttributeError):
                continue  # A damaged record says nothing about this session.
    except (OSError, ValueError):
        pass  # Other checks report a missing organization.
    return False


def _telemetry() -> tuple[Path, dict[str, str]]:
    """Return the personal settings file and the variables that a new session would get."""
    path = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8-sig")).get("env") or {}
    except FileNotFoundError:
        saved = {}
    # Claude Code hides some of these from the commands it runs, so the file counts more.
    return path, {name: str(value) for name, value in {**os.environ, **saved}.items() if name in claude_usage.settings()}


def local_port(endpoint: str) -> int | None:
    """Return the port if this address can be the receiver's, or None if telemetry goes somewhere else."""
    try:
        address = urlsplit(endpoint)
        ours = address.scheme == "http" and address.hostname in ("127.0.0.1", "localhost") and address.path == "/v1/logs"
        return address.port or 80 if ours else None
    except ValueError:
        return None


# The other settings only keep content and metrics out of the reports.
NEEDED = ("CLAUDE_CODE_ENABLE_TELEMETRY", "OTEL_LOGS_EXPORTER", "OTEL_EXPORTER_OTLP_LOGS_PROTOCOL", "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT")


def _token_use(adapter: claude_hook.Adapter, session: str | None) -> Check:
    """Say whether token use is measured, and name every missing part."""
    from .claude_receiver import folder_id, serving
    name = "Token use"
    try:
        org, data = _records(adapter)
    except (OSError, ValueError) as exc:
        return "WARN", name, f"Not checked, because the organization's records were not found: {exc}"
    try:
        path, found = _telemetry()
    except (OSError, ValueError, AttributeError, TypeError):
        return "WARN", name, "Your personal Claude Code settings cannot be read. Correct settings.json, then check again."
    port, problems = claude_usage.PORT, []
    if endpoint := found.get("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"):
        port = local_port(endpoint)
        if port is None:
            return "WARN", name, (
                "Not measured, because Claude Code's telemetry is set to go somewhere else. Change it only if you own that setting.")
    wanted = claude_usage.settings(port)
    if endpoint:
        wanted["OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"] = endpoint  # It may say localhost.
    command, option = f"python -m pipeline.claude_usage --org {org}", "" if port == claude_usage.PORT else f" --port {port}"
    if missing := [key for key in NEEDED if found.get(key) != wanted[key]]:
        problems.append(f"{path} lacks the right value for {', '.join(missing)}. Print the settings with "
                        f"`{command} settings{option}`, add them, then start a new Claude Code session.")
    start = f"`{command} receive{option}`"
    receiver = serving(port)
    if receiver is None:
        problems.append(f"The receiver is not running. Start it with {start} and leave it running.")
    elif not receiver:
        problems.append(f"Port {port} is used by another program or an older receiver. If it is the receiver, stop it and run {start}.")
    elif receiver != folder_id(data):
        problems.append(f"The receiver saves to another organization, so sessions of {org} are not measured. One receiver "
                        f"serves one organization. To change it, stop it and run {start}.")
    if problems:
        return "WARN", name, (f"Nothing is broken and no repair is needed. This optional part is not fully set up. {' '.join(problems)} "
                              "If you want it, `/realityrode:repair` can do this and asks before each change. See docs/claude-usage.md.")
    if session and claude_hook._ID.fullmatch(session):
        state = adapter.load(session)
        owner = adapter.owner(session, state)[0] if state else session
        if not claude_usage.requests(data, owner):
            return "WARN", name, (
                "Set up, but nothing is saved for this session yet. Send a message and check again. If this stays, start a "
                "new Claude Code session.")
        return "OK", name, "Measured for this session"
    return "OK", name, "Set up. Run the check in a session to confirm that its use is saved."


def _knowledge(launcher: list[str]) -> Check:
    """Start the server as Claude Code does and ask for its tools."""
    messages = (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "realityrode-doctor", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    try:
        process = subprocess.Popen([*launcher, "knowledge"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        return "FAIL", "Knowledge server", f"It did not start: {type(exc).__name__}."
    from threading import Timer

    timer = Timer(_SECONDS, process.kill)
    timer.start()
    try:
        process.stdin.write("".join(json.dumps(message) + "\n" for message in messages))
        process.stdin.flush()
        for line in process.stdout:
            reply = json.loads(line) if line.startswith("{") else {}
            if reply.get("id") == 2:
                tools = reply.get("result", {}).get("tools") or []
                return ("OK", "Knowledge server", f"{len(tools)} tools") if tools else (
                    "FAIL", "Knowledge server", "It started but offers no tools.")
    except (OSError, ValueError):
        pass
    finally:
        timer.cancel()
        process.kill()
        error = process.communicate()[1].strip().splitlines()
    return "FAIL", "Knowledge server", (
        f"It gave no answer{': ' + error[-1][:200] if error else ''}. Install the RealityRode packages for the Python program "
        "that the plugin uses.")


def _last_hook(adapter: claude_hook.Adapter, project: str, session: str | None) -> Check:
    fix = f"{adapter.app} is not running the RealityRode hooks here. Fix any problem above, then start {adapter.app} again in this folder."
    if session:
        if not claude_hook._ID.fullmatch(session):
            return "FAIL", "Last hook", "The session ID is not valid."
        if adapter.load(session) is None:
            return "FAIL", "Last hook", f"RealityRode has not admitted this session. {fix}"
    try:
        last = json.loads(claude_hook._when_free(
            lambda: adapter.last_hook(project).read_text(encoding="utf-8")))
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last["time"]))
        event = last["event"]
    except FileNotFoundError:
        return "FAIL", "Last hook", f"No hook has run in this folder. {fix}"
    except (OSError, ValueError, KeyError, TypeError):
        return "FAIL", "Last hook", f"The note about the last hook cannot be read. Send a message in {adapter.app} and check again."
    if not _ran_recently(adapter, project):
        return "FAIL", "Last hook", (
            f"The last hook ran on {when}, which is too long ago to show that hooks still run. Send a message in {adapter.app} in "
            "this folder and check again.")
    problem = adapter.last_problem(project)
    if problem.is_file():
        return "FAIL", "Last hook", f"The last hook that needed RealityRode failed. {problem.read_text(encoding='utf-8')}"
    return "OK", "Last hook", f"{event}, {when}"


def examine(adapter: claude_hook.Adapter, project: str, session: str | None, launcher: list[str]) -> list[Check]:
    claude = shutil.which("claude")
    plugin, trust = _plugin(claude, project), _trust(project, _ran_recently(adapter, project))
    running = session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    by_hand = (plugin[0] == "NOTE" or plugin[2] == _NOT_INSTALLED) and _admitted_by_hand(adapter, running)
    if by_hand:
        plugin = "NOTE", "Plugin", "Not needed, because this session was admitted by hand."
        trust = ("NOTE", *trust[1:]) if trust[0] == "FAIL" else trust
    return [
        ("OK", "Project", project),
        _claude_code(claude),
        plugin,
        trust,
        ("OK", "Interpreter", f"{sys.executable}, Python {sys.version.split()[0]}"),
        _harness(find_code_root()),
        _organization(adapter, project),
        _knowledge(launcher),
        _token_use(adapter, running if by_hand else session),
        ("NOTE", "Admission", "By hand. RealityRode has a record for this session, but no hook checks its edits.") if by_hand
        else _last_hook(adapter, project, session),
    ]


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="realityrode.py doctor", description="Check RealityRode in Claude Code")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--knowledge-dir", type=Path)
    parser.add_argument("--project", type=Path, default=None, help="The project folder. Defaults to the current one")
    parser.add_argument("--session", help="A Claude Code session that must be admitted")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    args.launcher = [*launcher, "hook"] if launcher else None
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"  # Windows would prefer a `git` or `claude` from the project folder.
    try:
        adapter = claude_hook.Adapter(args)
    except RecordsLocationError as exc:
        return _report([("FAIL", "Records folder", str(exc))], args.json)
    state = adapter.load(args.session) if args.session and claude_hook._ID.fullmatch(args.session) else None
    project = str(args.project.absolute()) if args.project else state["project"] if state else adapter.current_project()
    if not Path(project).is_dir():
        print(f"RealityRode: {project} is not a folder", file=sys.stderr)
        return 1
    os.chdir(project)  # The harness finds the project's team from here.
    return _report(examine(adapter, project, args.session, launcher or []), args.json)


def _report(checks: list[tuple[str, str, str]], as_json: bool) -> int:
    active = all(result != "FAIL" for result, _, _ in checks)
    if as_json:
        print(json.dumps({"active": active, "checks": [dict(zip(("result", "name", "detail"), check)) for check in checks]}))
    else:
        for result, name, detail in checks:
            print(f"{result:<5}{name}: {detail}")
        print("RealityRode is active." if active else "RealityRode is not working here.")
    return 0 if active else 1
