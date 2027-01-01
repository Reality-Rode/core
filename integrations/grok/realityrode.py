"""Run RealityRode from this checkout for the Grok Build plugin.

The checkout's own packages are used, whether or not they are installed.
Keep this file readable by old Python versions, so it can say that one is too old.
"""
import io
import json
import os
import re
import runpy
import sys

CHECKOUT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODES = ("setup", "hook", "knowledge", "doctor")


def failed(mode, arguments, reason):
    """A hook must answer in JSON. A failing exit code could block the user's prompt, or let an edit through."""
    reason = "RealityRode is not active: {}.".format(reason)
    if mode != "hook":
        print(reason, file=sys.stderr)
        return 1
    reply = {"systemMessage": reason}
    if "PreToolUse" in arguments:
        reply["hookSpecificOutput"] = {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason + " The role's limits could not be checked. Tell the user."}
    print(json.dumps(reply))
    return 0


def mark_end():
    """Mark the session as ended without loading the adapter. Grok Build stops this hook after 1.5 seconds.

    Return False if the adapter must handle the event, which then reads the same input.
    """
    text = sys.stdin.buffer.read()
    try:
        from pipeline import records_location, session_end

        event = json.loads(text.decode("utf-8"))
        # The end of an agent is not the end of the session that owns it.
        if not event.get("agent_type") and re.match(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z", event["session_id"]):
            root = records_location.record_root(records_location.Path(CHECKOUT))
            folder = root / "data" / "grok-sessions" / event["session_id"]
            session_end.mark(folder)
            try:
                from pipeline import chat_signals

                chat_signals.closed(folder)
            except Exception:  # Only the dashboard would show an old wait.
                pass
            return True
    except Exception:  # The adapter reports what is wrong.
        pass
    sys.stdin = io.TextIOWrapper(io.BytesIO(text), encoding="utf-8")
    return False


def main(arguments):
    organization = ""
    if arguments and arguments[0].startswith("--org="):
        organization = arguments.pop(0)[len("--org="):]
    mode = arguments.pop(0) if arguments else ""
    if mode not in MODES:
        print("Use one of: " + ", ".join(MODES), file=sys.stderr)
        return 1
    if sys.version_info < (3, 12):
        return failed(mode, arguments, "Python 3.12 or later is required, and this is {}.{}".format(*sys.version_info[:2]))
    choice = ["--org=" + organization] if organization else []
    packages = os.path.join(CHECKOUT, "packages")
    launcher = [sys.executable, "-I", "-B", os.path.abspath(__file__)] + choice
    try:
        sys.path[:0] = [path for path in (os.path.join(packages, name, "src") for name in sorted(os.listdir(packages)))
                        if os.path.isdir(path)]
        if mode == "knowledge":
            sys.argv = ["knowledge"] + choice + ["--repo=" + CHECKOUT, "--host=grok-build", "--provider=xai"]
            runpy.run_module("knowledge.mcp_server", run_name="__main__")
            return 0
        if mode == "hook":
            if arguments == ["SessionEnd"] and mark_end():
                print("{}")
                return 0
            from pipeline import grok_hook

            return grok_hook.main(choice + arguments, launcher + ["hook"])
        from pipeline import grok_plugin

        return grok_plugin.setup(arguments, launcher) if mode == "setup" else grok_plugin.doctor(choice + arguments, launcher)
    except ImportError as error:
        return failed(mode, arguments, "this Python program lacks a RealityRode package ({})".format(error))
    except Exception as error:
        if mode != "hook":
            raise
        return failed(mode, arguments, "it stopped with {}".format(type(error).__name__))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
