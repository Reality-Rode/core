"""Run RealityRode from this checkout for the Codex plugin.

The checkout's own packages are used, whether or not they are installed.
Keep this file readable by old Python versions, so it can say that one is too old.
"""
import json
import os
import re
import runpy
import sys
import threading
from contextlib import redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper

CHECKOUT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODES = ("setup", "agents", "hook", "knowledge", "doctor")
CHECK_SECONDS = 55  # Codex lets the call through at 60 seconds.


def pre_tool(arguments, launcher):
    """Send one complete answer, even if loading or running the adapter fails."""
    reading = False

    def expired():
        if reading:
            os._exit(0)
        try:
            os.write(2, b"RealityRode could not check this edit in time. Try again.\n")
        finally:
            os._exit(2)

    timer = threading.Timer(CHECK_SECONDS, expired)
    timer.start()
    original = sys.stdin
    try:
        raw = original.buffer.read()
        event = json.loads(raw.decode("utf-8"))
        # Keep simple reads available even if the policy module cannot load.
        command = (event.get("tool_input") or {}).get("command", "")
        reading = event.get("tool_name") == "view_image" or (event.get("tool_name") == "Bash" and re.fullmatch(
            r"pwd|git status|git diff|Get-Location|(?:ls|cat|Get-ChildItem|Get-Content)(?: [\w./\\][\w./\\-]*)?", command))
        sys.stdin = TextIOWrapper(BytesIO(raw))
        output = StringIO()
        with redirect_stdout(output):
            add_packages(os.path.join(CHECKOUT, "packages"))
            from pipeline import codex_hook

            reading = codex_hook.only_reads(event)
            status = codex_hook.main(arguments, launcher)
        reply = json.loads(output.getvalue())
        if status != 0 or not valid_decision(reply):
            raise ValueError("Invalid PreToolUse reply")
        if reading and "permissionDecision" in reply.get("hookSpecificOutput", {}):
            reply = {}
    except (Exception, SystemExit) as error:
        if not reading:
            return failed("hook", arguments, "it stopped with {}".format(type(error).__name__))
        reply = {}
    finally:
        timer.cancel()
        sys.stdin = original
    print(json.dumps(reply))
    return 0


def valid_decision(reply):
    if reply == {}:
        return True
    if (not isinstance(reply, dict) or set(reply) - {"systemMessage", "hookSpecificOutput"}
            or not isinstance(reply.get("systemMessage", ""), str)):
        return False
    decision = reply.get("hookSpecificOutput")
    if not isinstance(decision, dict) or decision.get("hookEventName") != "PreToolUse":
        return False
    if set(decision) == {"hookEventName", "additionalContext"}:
        return isinstance(decision["additionalContext"], str) and bool(reply.get("systemMessage"))
    return (set(decision) == {"hookEventName", "permissionDecision", "permissionDecisionReason"}
            and decision["permissionDecision"] == "deny"
            and isinstance(decision.get("permissionDecisionReason"), str))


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
        if mode == "hook" and "PreToolUse" in arguments:
            return pre_tool(choice + arguments, launcher + ["hook"])
        add_packages(packages)
        if mode == "knowledge":
            sys.argv = ["knowledge"] + choice + ["--repo=" + CHECKOUT, "--host=codex", "--provider=openai"]
            runpy.run_module("knowledge.mcp_server", run_name="__main__")
            return 0
        if mode == "hook":
            from pipeline import codex_hook

            return codex_hook.main(choice + arguments, launcher + ["hook"])
        if mode == "agents":
            from pipeline import claude_agents

            return claude_agents.main(["--app=codex"] + choice + arguments)
        from pipeline import codex_plugin

        return codex_plugin.setup(arguments, launcher) if mode == "setup" else codex_plugin.doctor(choice + arguments, launcher)
    except ImportError as error:
        return failed(mode, arguments, "this Python program lacks a RealityRode package ({})".format(error))
    except Exception as error:
        if mode != "hook":
            raise
        return failed(mode, arguments, "it stopped with {}".format(type(error).__name__))


def add_packages(packages):
    sys.path[:0] = [path for path in (os.path.join(packages, name, "src") for name in sorted(os.listdir(packages)))
                    if os.path.isdir(path)]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
