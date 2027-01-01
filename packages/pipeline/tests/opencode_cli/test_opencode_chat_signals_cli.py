"""Show what a chat waits for while an OpenCode window holds its prompts open. See README.md for how to run these."""
import json
import re
import subprocess
import threading
import time
from urllib.request import ProxyHandler, Request, build_opener

from opencode_rig import call, shell, steps
from test_opencode_plugin_cli import checkout, installed, opencode  # noqa: F401
import pytest

QUESTION = {"question": "Which PRIVATE color?", "header": "Color",
            "options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": "Cool"}]}


@pytest.mark.parametrize("answer, together", [("once", False), ("reject", False), ("once", True)])
def test_prompts_and_questions_show_until_they_are_answered(opencode, installed, answer, together):  # noqa: F811
    def waits(reason=None):
        """OpenCode does not wait for the plugin's events."""
        deadline = time.monotonic() + 15
        while True:
            found = [json.loads(path.read_text(encoding="utf-8")) for path in (installed / "waiting").glob("*.json")]
            if [wait["reason"] for wait in found] == ([reason] if reason else []) or time.monotonic() > deadline:
                return found
            time.sleep(0.05)

    asks = call("ask", "question", questions=[QUESTION]), shell("make", "mkdir made-dir")
    script = (lambda request: [] if request.result("ask") else list(asks)) if together else steps(*asks)
    open_url = build_opener(ProxyHandler({})).open
    with opencode.model(script) as (port, _):
        server = subprocess.Popen([*opencode.command, "serve"], cwd=opencode.project,
                                  env=opencode.offline(port, permission={"bash": "ask"}), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        late = threading.Timer(100, server.kill)
        late.start()

        def ask(path, body=None):
            request = Request(url + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
            with open_url(request, timeout=60) as reply:
                return json.loads(reply.read() or b"null")

        def pending(kind):
            deadline = time.monotonic() + 40
            while not (found := ask(f"/{kind}")):
                assert time.monotonic() < deadline
                time.sleep(0.05)
            return found[0]["id"]

        try:
            url = next(found[0] for line in server.stdout if (found := re.search(r"http://127.0.0.1:\d+", line)))
            threading.Thread(target=server.stdout.read, daemon=True).start()
            session = ask("/session", {})["id"]
            turn = threading.Thread(target=ask, args=(f"/session/{session}/message", {
                "parts": [{"type": "text", "text": "Implement the PRIVATE form"}]}))
            turn.start()
            question = pending("question")
            if together:  # Both stay open. The question comes first.
                pending("permission")
            seen = [waits("question")]
            ask(f"/question/{question}/reply", {"answers": [["Red"]]})
            permission = pending("permission")
            seen.append(waits("permission"))
            ask(f"/permission/{permission}/reply", {"reply": answer})
            turn.join(timeout=60)
            seen.append(waits("turn_ended"))
        finally:
            late.cancel()
            server.terminate()
            server.wait(timeout=30)
    assert [[wait["reason"] for wait in found] for found in seen] == [["question"], ["permission"], ["turn_ended"]]
    assert all((wait["app"], wait["session"]) == ("opencode", session) for found in seen for wait in found)
    # OpenCode wrote a title from the first message by now.
    assert not any("done" in path.read_text(encoding="utf-8") for path in (installed / "chat-names").glob("*.json"))


def test_a_closed_run_waits_for_nothing(opencode, installed):  # noqa: F811
    run = opencode.run("Implement the form", steps(shell("look", "ls")))
    assert (installed / "opencode-sessions" / run.session / "ended").is_file()
    assert list((installed / "waiting").glob("*.json")) == []
    assert not any("Implement" in path.read_text(encoding="utf-8") for path in (installed / "chat-names").glob("*.json"))
