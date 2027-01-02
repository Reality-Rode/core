"""Claude Code project hooks for sessions admitted by hand."""
import argparse
from collections.abc import Callable
from contextlib import contextmanager
from copy import deepcopy
from functools import partial
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
import time

from . import claude_hook as hook, features
from .org_resolver import find_code_root, validate_slug
from .session_management import session_file_lock
from .session_records import read_session_record

_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "Stop", "SubagentStop")
_VARIABLE = re.compile(r"\$(?:(?:env:)?CLAUDE_CODE_SESSION_ID|env:LOCALAPPDATA)\b", re.I)
_COMMAND = re.compile(
    r"(?:\S+[/\\])?python(?:\d+(?:\.\d+)?)?(?:\.exe)?\s+(?:-[IBP]+\s+)*"
    r"(?:-m\s+pipeline\.session_hook|(?:\S+[/\\])?realityrode\.py"
    r"(?:\s+--(?:org|checkout)=\S+)*\s+session)"
    r"(?:\s+--org(?:=|\s+)[a-z0-9-]+)?\s+"
    r"(admit|show|record|switch|handoff|org-edit|features|feature|method|lesson|--help)(?:\s|$)",
    re.I,
)


_PS_PIPE = re.compile(r"'(?:[^'\n]|'')*'[ \t]*\|[ \t]*")
_BASH_PIPE = re.compile(r"""(?:echo|printf[ \t]+'%s')[ \t]+(?:'[^'\n]*'|"[^"$\x60\\\n]*")[ \t]*\|[ \t]*""")
_HEREDOC = re.compile(r"""([^\n]+?)<<[ \t]*(['"])([A-Za-z_]\w*)\2[ \t]*\n""")


def _literal_input(command: str, powershell: bool) -> str | None:
    """Strip exactly one literal input, leaving the receiving command to check."""
    pipe = (_PS_PIPE if powershell else _BASH_PIPE).match(command)
    if pipe:
        return command[pipe.end():]
    if powershell and command.startswith("@'\n"):
        # Only the first terminator counts. A later one cannot hide a second command.
        end = re.search(r"^'@", command, re.M)
        if end and (pipe := re.match(r"[ \t]*\|[ \t]*", command[end.end():])):
            return command[end.end() + pipe.end():]
    if not powershell and (doc := _HEREDOC.match(command)):
        lines = command[doc.end():].split("\n")
        if lines[-1] == doc[3] and doc[3] not in lines[:-1]:
            return doc[1].rstrip()
    return None


def _session_command(command: str, tool: str) -> bool:
    powershell = tool == "PowerShell"
    command = command.replace("\r\n", "\n").lstrip(" \t").removesuffix("\n")
    if re.search(r"[\u2018-\u201f\r]|--%", command):
        return False
    receiver = _literal_input(command, powershell)
    plain = receiver if receiver is not None else command
    if powershell:
        plain = plain.removeprefix("& ")
    # Backslashes before quotes and PowerShell escapes can change where a quote ends.
    if re.search(r"""\\['"]|[\n\x60]""", plain):
        return False
    plain = _VARIABLE.sub("ID", plain)
    if "$" in plain:
        return False
    plain = re.sub(r"\"[^\"]*\"|'[^']*'", lambda m: re.sub(r"[\s;&|<>(){}]", "_", m[0][1:-1]), plain)
    if re.search(r"""['";&|<>(){}]""", plain):
        return False
    match = _COMMAND.match(plain)
    return bool(match and (receiver is None or match[1].lower() in ("method", "lesson")))


def _exempt(event: dict) -> bool:
    tool = event.get("tool_name", "")
    if tool in hook._OTHER_TOOLS or hook._READING_MCP_TOOL.fullmatch(tool):
        return True
    if tool in hook._SHELL_TOOLS:
        command = (event.get("tool_input") or {}).get("command", "")
        return hook._only_reads(command) or _session_command(command, tool)
    if tool in hook._EDIT_TOOLS:
        from . import studio_worktrees

        paths = hook.Adapter.edited(event)
        if tool == "apply_patch":
            from .codex_hook import Adapter, _POSSIBLE

            paths = Adapter._paths(_POSSIBLE, event)
        project = Path(hook._project(event)).resolve()
        cwd = Path(event.get("cwd") or project)
        for path in paths:
            target = (cwd / path).resolve()
            if target.is_relative_to(project) or studio_worktrees.find(project, target.parent):
                return False
        return bool(paths)
    return False


def _unrecorded(data: Path, state: dict) -> bool:
    # Re-admission advances admitted_at but retains turn and git_check_run.
    # The corresponding run span ends at record time. Consult it only on a miss.
    run = state.get("git_check_run")
    if not run:
        return not state.get("turn")
    with (data / "role-runs.jsonl").open(encoding="utf-8") as log:
        for line in log:
            if run in line:
                row = json.loads(line)
                if row.get("id") == run:
                    return state["admitted_at"] > row["spans"][0]["end_time"]
    return False


@contextmanager
def _chat_state(data: Path, chat: str):
    """Serialize the whole read/modify/replace so parallel calls keep each other's facts."""
    path = data / "session-gate" / f"{chat}.json"
    with session_file_lock(data, f"session-gate-{chat}"):
        previous = None
        try:
            previous = json.loads(hook._when_free(path.read_bytes))
            if (not isinstance(previous, dict) or not isinstance(previous.get("since"), int)
                    or not 0 <= previous["since"] <= time.time_ns()
                    or not isinstance(previous.get("owners"), dict)
                    or not all(isinstance(entry, dict) and isinstance(entry.get("path"), str)
                               and isinstance(entry.get("session"), str)
                               and isinstance(entry.get("admitted"), (int, float))
                               and isinstance(entry.get("turn"), int)
                               for entry in previous["owners"].values())):
                raise ValueError("Invalid chat state")
            saved = deepcopy(previous)
        except FileNotFoundError:
            # Even a read or the admission command itself can be the first event.
            saved = {"since": time.time_ns(), "owners": {}}
        except ValueError:
            # The original start time is unknown. An existing admission may predate this call.
            saved = {"since": 0, "owners": {}}

        yield saved
        if saved == previous:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            stream.write(json.dumps(saved).encode())
        temporary = Path(stream.name)
        try:
            hook._when_free(lambda: temporary.replace(path))
        except OSError:
            hook._when_free(lambda: temporary.unlink(missing_ok=True))
            raise


def _open(data: Path, chat: str, agent: str | None, saved: dict, *, stopping: bool,
          offers: list[dict] | None = None) -> tuple[dict, dict] | None:
    records = data / "role-sessions"
    owners = saved["owners"]
    owner = f"{chat}/{agent}" if agent else chat
    cached = owners.get(owner, {}).get("path")

    def match(path: Path, *, offers_only: bool = False) -> tuple[dict, dict] | None:
        try:
            state = hook._when_free(lambda: read_session_record(path))
            usage = state.get("claude_usage") or {}
            if (usage.get("session") != chat or not state.get("role_id")
                    or state.get("completed") or state.get("cancelled")):
                return None
            if usage.get("agent") != agent:
                offer = state.get("delegated") or {}
                if (offers is not None and offer.get("child_session") and not offer.get("taken_by")
                        and offer.get("chat") == chat and offer.get("sender") == state["session_id"]):
                    offers.append(offer)
                return None
            if offers_only:
                return None
            current = dict(path=path.name, session=state["session_id"],
                           admitted=state["admitted_at"], turn=state["turn"])
            known = owners.get(owner, {})
            if known.get("path") == path.name and known.get("admitted") == current["admitted"]:
                # A new turn without a new admission closes this session.
                if known.get("turn") == current["turn"] and known.get("session") == current["session"]:
                    return known, state
                return None
            if _unrecorded(data, state):
                owners[owner] = current
                return current, state
        except FileNotFoundError:
            pass  # A record can disappear during a search.
        except (ValueError, AttributeError, KeyError, TypeError, IndexError):
            if stopping and path.name == cached:
                raise hook.HookError("The saved session record is damaged") from None
        return None

    if cached and Path(cached).name == cached and cached.endswith(".json"):
        if entry := match(records / cached):
            return entry
    # On a miss we already visit every path. Reuse the chat's last lookup
    # until records change, including when the lookup found no feature.
    older = []
    count = latest = 0
    for path in records.glob("*.json"):
        modified = path.stat().st_mtime_ns
        count += 1
        latest = max(latest, modified)
        if path.name != cached and modified >= saved["since"]:
            if entry := match(path):
                return entry
        elif path.name != cached and offers is not None:
            older.append(path)
    # Only a helper miss needs offers from before the gate started.
    for path in older:
        match(path, offers_only=True)
    if not stopping and saved.get("feature_records") != [count, latest]:
        saved["feature"] = features.inherited(data, chat, None)
        saved["feature_records"] = [count, latest]
    return None


def _command(org: str, launcher: list[str] | None, action: str, *, bash: bool = False) -> str:
    prefix = [sys.executable, "-I", "-B", "-m", "pipeline.session_hook", action, "--org", org]
    if launcher:
        prefix = [*launcher, "session", action]
    command = shlex.join(part.replace(os.sep, "/") for part in prefix)
    if os.name == "nt" and not bash and command.startswith("'"):
        return "& " + command
    return command


def _require_feature(data: Path, state: dict, command: Callable[[str], str]) -> str | None:
    if features.saved(state):
        return None
    return ("This session needs a feature. Run each command on its own. "
            "Add --new-feature to the second command to start a new feature.\n"
            f"{command('features')}\n"
            f"{command('feature')} --session {shlex.quote(state['session_id'])} "
            '--feature "<name or id>"')


_CHANGE_CHECKS = [_require_feature]


def _claim_command(prefix: str, offer: dict, agent: str) -> str:
    sender = shlex.quote(offer["sender"])
    identity = shlex.quote(offer["chat"] + "/" + agent)
    review = f" --reviews {sender}" if offer["reviews"] else ""
    studio = (f" --repo {shlex.quote(offer['repo'])} --workflow {shlex.quote(offer['workflow'])}"
              if offer.get("repo") else "")
    return (f"{prefix} --session {offer['child_session']} --claim-from {sender} "
            f"--task handoff --claude-session={identity}{review}{studio}")


def _admission(command: Callable[[str], str], owner: str, feature: dict | None) -> str:
    choice = feature["id"] if feature else '"<feature name or id>"'
    return (f"{command('admit')} "
            '--session "<new unique session ID>" --task "<task>" --provider anthropic --auto-role '
            f'--claude-session={owner} --assigned-paths "<paths>" --feature {choice}')


def _record(org: str, launcher: list[str] | None, entry: dict) -> str:
    # The launcher turns comma-separated names into the list session_hook expects.
    if not launcher:
        script = find_code_root() / "integrations/claude-code/realityrode.py"
        launcher = [sys.executable, "-I", "-B", str(script), f"--org={org}"]
    command = _command(org, launcher, "record", bash=entry.get("shell") in ("Bash", "Monitor"))
    return (f"{command} --session {shlex.quote(entry['session'])} "
            "--actions '<actions>' --outcome '<passed|failed|unknown>'"
            + (" --shell-ran" if entry.get("shell") else ""))


def _stop(org: str, launcher: list[str] | None, entry: dict) -> dict:
    if not entry.get("changed") or entry.get("reminded"):
        return {}
    entry["reminded"] = True
    reason = ("If the task is finished, supply comma-separated action names such as edit_file,run_tests "
              "and choose one outcome. "
              "Run this command on its own.\n"
              f"{_record(org, launcher, entry)}\n"
              "An unfinished task or one waiting for the user's answer can stay open. You can simply stop again.")
    return {"decision": "block", "reason": reason}


def _setup(prefix: list[str]) -> dict:
    groups = {}
    for event in _EVENTS:
        command = {"type": "command", "command": prefix[0], "args": [*prefix[1:], event]}
        group = {"hooks": [command]}
        if event == "PreToolUse":
            group["matcher"] = hook.POLICY_MATCHER
            command["onFailure"] = hook.POLICY_ON_FAILURE
        groups[event] = [group]
    return {"hooks": groups}


def _reply(name: str, org: str, launcher: list[str] | None) -> dict:
    python = [sys.executable, "-I", "-B"]
    if name == "setup":
        prefix = [*launcher, "gate"] if launcher else [*python, "-m", "pipeline.session_gate", "--org", org]
        return _setup(prefix)

    event = json.loads(sys.stdin.buffer.read())
    if name == "SubagentStop":
        if not event.get("agent_id"):
            return {}
        name = "Stop"  # The same reminder, for the helper's own session.
    if name == "UserPromptSubmit" and event.get("prompt", "").lstrip().startswith(hook._FINISHED_AGENT):
        return {}
    if name == "Stop" and event.get("stop_hook_active"):
        return {}
    shell_command = partial(_command, org, launcher, bash=event.get("tool_name") in ("Bash", "Monitor"))
    exempt = name == "PreToolUse" and _exempt(event)
    try:
        from .org_context import resolve_org

        chat = hook._identifier(event, "session_id")
        agent = hook._identifier(event, "agent_id") if event.get("agent_id") else None
        data = resolve_org(find_code_root(), org).data_dir
        if exempt and (data / "session-gate" / f"{chat}.json").is_file():
            return {}
        with _chat_state(data, chat) as saved:
            if exempt:
                return {}
            offers = []
            opened = _open(data, chat, agent, saved, stopping=name == "Stop",
                           offers=offers if agent and name == "PreToolUse" else None)
            if opened:
                entry, state = opened
                if name == "Stop":
                    return _stop(org, launcher, entry)
                if name == "PreToolUse":
                    for check in _CHANGE_CHECKS:
                        reason = check(data, state, shell_command)
                        if reason is not None:
                            return hook._decision("deny", reason)
                    entry["changed"] = True
                    if event.get("tool_name") in hook._SHELL_TOOLS:
                        entry["shell"] = event["tool_name"]
                return {}
            if name == "Stop":
                return {}
            feature = features.saved(saved)
    except Exception:
        if exempt:
            return {}
        raise

    owner = f"{chat}/{agent}" if agent else chat
    command = _admission(shell_command, owner, feature)
    hint = "Name another feature if the work belongs elsewhere. " if feature else ""
    guidance = (f"{hint}Use --new-feature to start a new feature. "
                'For review work, add --reviews "<reviewed session>".\n')
    if name == "PreToolUse" and agent:
        claims = "".join(
            f"If you were given the handoff from {offer['sender']}, claim it only as the fresh helper "
            "starting with only the brief. Handle follow-ups yourself. Run this command alone.\n"
            + _claim_command(shell_command("admit"), offer, agent) + "\n" for offer in offers
        )
        return hook._decision("deny", claims + "The chat's session doesn't cover helpers.\n"
                              "Run this command alone and record your session before you finish. "
                              + guidance
                              + ("" if feature else "List features:\n" + shell_command("features") + "\nAdmit:\n")
                              + command)
    note = ("Changes require a session with a feature. Run each command on its own. "
            "Chained commands are refused. " + guidance
            + "List features:\n" + shell_command("features") + "\nAdmit:\n" + command)
    if name == "PreToolUse":
        return hook._decision("deny", note)
    if len(note) > 600:
        listing = "session features" if launcher else "session_hook features"
        note = f"Run alone. List with {listing}. " + guidance + command
    if len(note) > 600:
        note = "Session required before changes. Run alone.\n" + command
    if len(note) > 600:
        note = command if len(command) <= 600 else (
            "This project requires a RealityRode session before changes. The first blocked change "
            "will show the complete admission command. Run it on its own.")
    return hook._context_reply({"hook_event_name": name}, note)


def main(argv=None, launcher=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org", default="default")
    parser.add_argument("event", choices=(*_EVENTS, "setup"))
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return int(bool(error.code))
    try:
        reply = _reply(args.event, validate_slug(args.org), launcher)
    except Exception as error:
        reason = str(error) if isinstance(error, hook.HookError) else type(error).__name__
        message = f"Could not check the RealityRode session for {args.org} ({reason}). Check the hook settings and records."
        reply = hook._decision("deny", message) if args.event == "PreToolUse" else {"systemMessage": message}
    if reply:
        print(json.dumps(reply))
    return 0


if __name__ == "__main__":
    sys.exit(main())
