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
MODES = ("hook", "session", "knowledge", "doctor", "setup")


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
        print("  " + " ".join(shlex.quote(part) for part in command))
    print("\nThen start Claude Code there, accept the trust question and run /realityrode:check.")
    return 0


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
    reason = problem(checkout)
    if reason:
        if mode == "hook":
            print(json.dumps(explain(arguments[0] if arguments else "", reason)))
            return 0
        print("RealityRode: " + reason, file=sys.stderr)
        return 1
    packages = os.path.join(checkout, "packages")
    sys.path[:0] = [path for path in (os.path.join(packages, name, "src") for name in sorted(os.listdir(packages)))
                    if os.path.isdir(path)]
    choice = ["--org=" + organization] if organization else []
    if mode == "knowledge":
        sys.argv = ["knowledge", *choice, "--repo=" + checkout, "--host=claude-code", "--provider=anthropic"]
        runpy.run_module("knowledge.mcp_server", run_name="__main__")
        return 0
    launcher = [sys.executable, "-I", "-B", os.path.abspath(__file__), "--checkout=" + checkout, *choice]
    if mode == "session":
        from pipeline import session_hook

        return session_hook.main(arguments)
    if mode == "doctor":
        from pipeline import claude_doctor

        return claude_doctor.main([*choice, *arguments], launcher)
    from pipeline import claude_hook

    return claude_hook.main([*choice, *arguments], [*launcher, "hook"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
