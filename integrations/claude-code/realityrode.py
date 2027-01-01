"""Run RealityRode from a checkout for the Claude Code plugin.

The plugin's settings name the interpreter and the checkout, so nothing here holds a
personal path. The checkout's own packages are used, whether or not they are installed.
Keep this file readable by old Python versions, so it can say that one is too old.
"""
import json
import os
import runpy
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "SubagentStart",
          "SubagentStop", "Stop", "SessionEnd")
MODES = ("hook", "signal", "session", "knowledge", "doctor", "repair", "agents", "setup")


def problem(checkout):
    if sys.version_info < (3, 12):
        return "Python 3.12 or later is required, and the plugin is set to {}.{}".format(*sys.version_info[:2])
    if not os.path.isfile(os.path.join(checkout, "packages", "pipeline", "src", "pipeline", "claude_hook.py")):
        return "the checkout in the plugin settings is not a RealityRode repository with Claude Code support"
    return None


def explain(event, reason):
    """Answer a hook without RealityRode. A failing exit code could block or erase the user's prompt."""
    reason = "RealityRode is not active: {}. Run /plugin configure realityrode to correct it.".format(reason)
    if event == "PreToolUse":
        return {"hookSpecificOutput": {"hookEventName": event, "permissionDecision": "deny", "permissionDecisionReason": reason}}
    return {"systemMessage": reason}


def quoted(part):
    """Quote for PowerShell on Windows. Both shells read the result the same way unless it holds an apostrophe."""
    return "'" + part.replace("'", "''") + "'" if os.name == "nt" and shlex.quote(part) != part else shlex.quote(part)


def setup():
    """Print the installation commands for this computer. Nothing is changed."""
    checkout = os.path.dirname(os.path.dirname(HERE)).replace(os.sep, "/")
    print("These commands install the plugin for one project. Run them in that project's folder.\n"
          "They have not been run. The first two add an entry to your personal Claude Code settings.\n")
    for command in (
        ["claude", "plugin", "marketplace", "add", HERE.replace(os.sep, "/")],
        ["claude", "plugin", "install", "realityrode@realityrode-local", "--scope", "local",
         "--config", "python=" + sys.executable.replace(os.sep, "/"), "--config", "checkout=" + checkout,
         "--config", "organization=default"],
    ):
        print("  " + " ".join(quoted(part) for part in command))
    print("\nThen start Claude Code there, accept the trust question and run /realityrode:check.")
    return 0


def use_packages(checkout):
    packages = os.path.join(checkout, "packages")
    sys.path[:0] = [path for path in (os.path.join(packages, name, "src") for name in sorted(os.listdir(packages)))
                    if os.path.isdir(path)]


def signal(checkout, organization):
    """Tell the dashboard that the chat waits. This is never worth a message or a failed hook."""
    sys.stdout = sys.stderr = open(os.devnull, "w")
    try:
        if not problem(checkout):
            use_packages(checkout)
            from pipeline import chat_signals

            chat_signals.main((["--org=" + organization] if organization else []) + ["signal"])
    except BaseException:
        pass
    return 0


def channel(checkout, organization, event):
    import hashlib
    from pathlib import Path

    # SessionStart can repeat without a prompt ID. This digest only locates a
    # live sender. A fresh request below is required even for identical input.
    identity = json.dumps([checkout, organization, event], sort_keys=True)
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "realityrode-parts"
    return root, hashlib.sha256(identity.encode()).hexdigest()[:32] + "-"


PART_FOLDER_LIFETIME = 10 * 60


def remove_abandoned(root):
    """A killed sender can leave role text behind in its TemporaryDirectory."""
    import re
    import shutil
    import time
    from contextlib import suppress

    cutoff = time.time() - PART_FOLDER_LIFETIME
    with suppress(OSError):
        for folder in root.iterdir():
            # channel's digest and the eight characters added by tempfile.
            if not re.fullmatch(r"[0-9a-f]{32}-[a-z0-9_]{8}", folder.name):
                continue
            with suppress(OSError):
                if (folder.is_dir() and not folder.is_symlink() and not folder.is_junction()
                        and folder.stat().st_mtime < cutoff):
                    shutil.rmtree(folder, ignore_errors=True)


def send_parts(checkout, organization, event, parts):
    import tempfile
    import time
    from pathlib import Path

    root, prefix = channel(checkout, organization, event)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    remove_abandoned(root)
    # Even an empty reply must wake a helper that started late. Exit as
    # soon as all three acknowledge, without a fixed delay on normal prompts.
    deadline = time.monotonic() + 5
    with tempfile.TemporaryDirectory(dir=root, prefix=prefix, ignore_cleanup_errors=True) as folder:
        receipts = {}
        while time.monotonic() < deadline:
            for request in Path(folder).glob("[234]-*.request"):
                number = int(request.name[0])
                reply = request.with_suffix(".reply")
                # Only the first claimant for each number gets text. Other
                # callers (including unused hooks) get an empty response.
                text = parts[number - 1] if number not in receipts and number <= len(parts) else ""
                temporary = request.with_suffix(".tmp")
                try:
                    if reply.exists():
                        continue
                    temporary.write_text(text, encoding="utf-8", newline="\n")
                    temporary.replace(reply)
                except OSError:
                    continue  # Retry this request next round without delaying the others.
                receipts.setdefault(number, request.with_suffix(".received"))
            try:
                if len(receipts) == 3 and all(path.exists() for path in receipts.values()):
                    break
            except OSError:
                pass  # A receipt may still be locked.
            time.sleep(0.01)
        return all(n in receipts and receipts[n].exists() for n in range(2, len(parts) + 1))


def blocked_path(root):
    """Missing directories can still be created, but a file blocks the sender."""
    import stat

    for path in (root, *root.parents):
        try:
            return not stat.S_ISDIR(path.stat().st_mode)
        except FileNotFoundError:
            continue
        except NotADirectoryError:
            return True
    return False


def receive_part(checkout, organization, name, number):
    """Wait without importing the pipeline. Only a live sender can answer our nonce."""
    import time

    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if not isinstance(event, dict) or event.get("hook_event_name") != name:
        return
    root, prefix = channel(checkout, organization, event)
    token = number + "-" + os.urandom(16).hex()
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        try:
            if blocked_path(root):
                return
            for folder in root.glob(prefix + "*"):
                request = folder / (token + ".request")
                if not request.exists():
                    # Do not refresh an abandoned folder before the sender sweeps it.
                    if folder.stat().st_mtime < time.time() - PART_FOLDER_LIFETIME:
                        continue
                    request.touch()
                reply = request.with_suffix(".reply")
                if reply.exists():
                    text = reply.read_bytes().decode("utf-8")
                    break
            else:
                time.sleep(0.02)
                continue
        except OSError:
            time.sleep(0.02)
            continue

        if text:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "additionalContext": text}}), flush=True)
        # After output, only retry the receipt, never the reply.
        while time.monotonic() < deadline:
            try:
                request.with_suffix(".received").touch()
                return
            except OSError:
                time.sleep(0.02)
        return


def main(arguments):
    checkout = organization = ""
    while arguments and arguments[0].startswith("--"):
        name, _, value = arguments.pop(0).partition("=")
        if name == "--checkout":
            checkout = value
        elif name == "--org":
            organization = value
    mode = arguments.pop(0) if arguments else ""
    if mode not in MODES:
        print("Use one of: " + ", ".join(MODES), file=sys.stderr)
        return 1
    if mode == "setup":
        return setup()
    checkout = os.path.abspath(checkout or os.path.dirname(os.path.dirname(HERE)))
    if mode == "signal":
        return signal(checkout, organization)
    if mode == "hook" and len(arguments) >= 2 and arguments[-1] in ("--part=2", "--part=3", "--part=4"):
        if not problem(checkout):
            try:
                receive_part(checkout, organization, arguments[-2], arguments[-1][-1])
            except (OSError, ValueError):
                pass
        return 0
    reason = problem(checkout)
    if reason:
        if mode == "hook":
            print(json.dumps(explain(arguments[0] if arguments else "", reason)))
            return 0
        print("RealityRode: " + reason, file=sys.stderr)
        return 1
    if mode != "hook":
        use_packages(checkout)
    choice = ["--org=" + organization] if organization else []
    if mode == "knowledge":
        sys.argv = ["knowledge", *choice, "--repo=" + checkout, "--host=claude-code", "--provider=anthropic"]
        runpy.run_module("knowledge.mcp_server", run_name="__main__")
        return 0
    launcher = [sys.executable, "-I", "-B", os.path.abspath(__file__), "--checkout=" + checkout, *choice]
    if mode == "session":
        from pipeline import session_hook

        return session_hook.main(arguments if any(item.split("=")[0] == "--org" for item in arguments) else arguments + choice)
    if mode == "doctor":
        from pipeline import claude_doctor

        return claude_doctor.main([*choice, *arguments], launcher)
    if mode == "repair":
        from pipeline import claude_repair

        return claude_repair.main([*choice, *arguments])
    if mode == "agents":
        from pipeline import claude_agents

        return claude_agents.main([*choice, *arguments])
    # Keep the input until the pipeline has released the helpers. Import,
    # argument parsing and adapter construction can all fail before then.
    pending = sys.stdin.buffer.read() if "--parts" in arguments else None

    def exchange(event, parts):
        nonlocal pending
        pending = None
        try:
            return send_parts(checkout, organization, event, parts)
        except OSError:
            # The first reply is already on stdout. Preserve it and leave
            # multipart delivery unacknowledged so the next prompt retries.
            return False

    try:
        use_packages(checkout)
        from pipeline import claude_hook

        if pending is not None:
            return claude_hook.main([*choice, *arguments], [*launcher, "hook"], exchange=exchange, hook_input=pending)
        return claude_hook.main([*choice, *arguments], [*launcher, "hook"])
    except (ImportError, SystemExit) as error:
        if not arguments or arguments[0] not in EVENTS:
            raise
        # Exit code 2 would erase the user's prompt.
        reason = "the Python program in the plugin settings lacks a RealityRode package ({})".format(error)
        print(json.dumps(explain(arguments[0], reason if isinstance(error, ImportError) else "its hook could not start")))
        return 0
    finally:
        if pending:
            try:
                event = json.loads(pending.decode("utf-8"))
                if isinstance(event, dict) and event.get("hook_event_name") in EVENTS and event["hook_event_name"] in arguments:
                    send_parts(checkout, organization, event, [])
            except (OSError, ValueError):
                pass  # Invalid input also stops the helpers immediately.


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
