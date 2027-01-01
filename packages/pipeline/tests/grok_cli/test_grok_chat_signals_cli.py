"""Show what a chat waits for while an app around Grok Build holds its prompts open. See README.md for how to run these."""
import json
import subprocess
import threading
import time

from grok_rig import call, shell, text
from test_grok_plugin_cli import _steps, checkout, grok, installed  # noqa: F401
import pytest

QUESTION = {"question": "Which PRIVATE color?",
            "options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": "Cool"}]}


@pytest.mark.parametrize("answer", ["allow_once", "reject_once"])
def test_prompts_and_questions_show_until_they_are_answered(grok, installed, answer):  # noqa: F811
    def waits(reason=None):
        """Grok Build does not wait for the hook that reports a prompt."""
        deadline = time.monotonic() + 15
        while True:
            found = [json.loads(path.read_text(encoding="utf-8")) for path in (installed / "waiting").glob("*.json")]
            if [wait["reason"] for wait in found] == ([reason] if reason else []) or time.monotonic() > deadline:
                return found
            time.sleep(0.05)

    seen = {}
    script = _steps(call("look", "list_dir", target_directory="."), call("ask", "ask_user_question", questions=[QUESTION]),
                    shell("make", "touch made.py"))
    with grok.model(script) as (port, _), grok.offline(port):
        app = subprocess.Popen([*grok.command, "agent", "--no-leader", "stdio"], cwd=grok.project, env=grok.environment,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        late = threading.Timer(90, app.kill)
        late.start()

        def send(**message):
            app.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            app.stdin.flush()

        try:
            send(id="start", method="initialize", params={"protocolVersion": 1, "clientCapabilities": {}})
            for line in app.stdout:
                message = json.loads(line)
                method = message.get("method")
                if message.get("id") == "start":
                    send(id="new", method="session/new", params={"cwd": str(grok.project), "mcpServers": []})
                elif message.get("id") == "new":
                    session = message["result"]["sessionId"]
                    send(id="turn", method="session/prompt", params={
                        "sessionId": session, "prompt": [{"type": "text", "text": "Review the PRIVATE form"}]})
                elif method == "session/request_permission":
                    seen["permission"] = waits("permission")
                    option = next(item["optionId"] for item in message["params"]["options"] if item["kind"] == answer)
                    send(id=message["id"], result={"outcome": {"outcome": "selected", "optionId": option}})
                elif "id" in message and method:
                    assert "ask_user_question" in method
                    time.sleep(1)  # The form that Grok Build also reports must not replace the question.
                    seen["question"] = waits("question")
                    send(id=message["id"], result={"outcome": "accepted", "answers": {QUESTION["question"]: "Red"}})
                elif message.get("id") == "turn":
                    # A refused prompt ends the turn. The user has just answered, so nothing waits.
                    seen["ended"] = waits("turn_ended" if answer == "allow_once" else None)
                    app.stdin.close()
            app.wait(timeout=60)
        finally:
            late.cancel()
            app.kill()
    expected = {"permission": ["permission"], "question": ["question"], "ended": ["turn_ended"] if answer == "allow_once" else []}
    assert {step: [wait["reason"] for wait in found] for step, found in seen.items()} == expected
    assert all((wait["app"], wait["session"]) == ("grok-build", session) for found in seen.values() for wait in found)
    assert waits() == []
    # Grok Build's own title here is the message itself, which is never saved.
    saved = [path.read_text(encoding="utf-8") for folder in ("waiting", "chat-names") for path in (installed / folder).glob("*")]
    assert not any("PRIVATE" in item for item in saved)
