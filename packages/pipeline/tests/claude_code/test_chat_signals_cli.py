"""Show what a chat waits for while a desktop-style host holds its prompts open. See README.md for how to run these."""
import json
from pathlib import Path
import subprocess
import sys
import time

from claude_rig import FakeApi, _environment, _stop, text, tool
from test_claude_plugin_cli import _install, checkout, claude  # noqa: F401

HELD = 8  # Claude Code reports an open permission prompt after about six seconds.
QUESTION = {"question": "Which color?", "header": "Color", "multiSelect": False,
            "options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": "Cool"}]}


def _script(request):
    if request.has_result("ask"):
        return [text("done")]
    if request.has_result("make"):
        return [tool("AskUserQuestion", "ask", questions=[QUESTION])]
    return [tool("Bash", "make", command="mkdir made-dir", description="Make a folder")]


def test_a_host_that_holds_prompts_open_is_shown_as_waiting(cli, space, claude, checkout):  # noqa: F811
    _install(claude, checkout)
    folder = checkout / "data" / "waiting"

    def waits():
        return [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("*.json")]

    def cleared():
        deadline = time.monotonic() + 30
        while waits() and time.monotonic() < deadline:
            time.sleep(0.05)
        return waits() == []

    seen = {}
    command = [*cli, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--permission-prompt-tool", "stdio"]
    errors = space.root / "errors.txt"
    with FakeApi(_script) as api, errors.open("w") as problems:
        host = subprocess.Popen(command, cwd=space.project, env=_environment(space, api.url, None), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=problems, text=True, encoding="utf-8",
                                start_new_session=sys.platform != "win32")

        def send(message):
            host.stdin.write(json.dumps(message) + "\n")
            host.stdin.flush()

        try:
            send({"type": "user", "message": {"role": "user", "content": "Implement the PRIVATE form"}})
            for line in host.stdout:
                message = json.loads(line)
                if message["type"] == "control_request":
                    name, given = message["request"]["tool_name"], message["request"]["input"]
                    if name == "AskUserQuestion":
                        given = {**given, "answers": {QUESTION["question"]: "Red"}}
                    time.sleep(HELD)
                    seen[name] = waits()
                    send({"type": "control_response", "response": {
                        "subtype": "success", "request_id": message["request_id"],
                        "response": {"behavior": "allow", "updatedInput": given}}})
                elif message["type"] == "result":
                    after_reply, session = waits(), message["session_id"]
                    host.stdin.close()
            assert host.wait(timeout=60) == 0, errors.read_text()
        finally:
            if host.poll() is None:
                _stop(host)
    assert api.errors == [] and api.outside == []
    assert (space.project / "made-dir").is_dir()
    assert {name: [wait["reason"] for wait in found] for name, found in seen.items()} == {
        "Bash": ["permission"], "AskUserQuestion": ["question"]}
    for [wait] in seen.values():
        assert wait == {"schema": 1, "session": session, "app": "claude-code", "reason": wait["reason"], "at": wait["at"]}
    # The answers cleared both. Only the ended reply is left until the chat closes.
    assert [wait["reason"] for wait in after_reply] == ["turn_ended"]
    assert cleared()
    assert (checkout / "data" / "role-sessions" / f"{session}.json").is_file()


def test_every_hook_of_the_installed_plugin_is_loaded(cli, space, claude, checkout):  # noqa: F811
    _install(claude, checkout)
    hooks = json.loads((Path(checkout) / "integrations/claude-code/hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    details = claude("plugin", "details", "realityrode@realityrode-local")
    assert all(event in details for event in hooks), details
