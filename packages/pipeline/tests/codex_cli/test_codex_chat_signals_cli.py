"""Show what a chat waits for while the Codex app holds its prompts open. See README.md for how to run these."""
import json
import subprocess
import threading

from codex_rig import call, text
from test_codex_plugin_cli import checkout, codex, installed  # noqa: F401

QUESTION = {"id": "color", "header": "Color", "question": "Which PRIVATE color?",
            "options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": "Cool"}]}


def _script(request):
    if request.result("ask"):
        return [text("done")]
    if request.result("make"):
        return [call("ask", "request_user_input", questions=[QUESTION])]
    return [call("make", "exec_command", cmd="mkdir made-dir", sandbox_permissions="require_escalated", justification="Why")]


def test_prompts_and_questions_show_until_they_are_answered(codex, installed):  # noqa: F811
    def waits():
        return [json.loads(path.read_text(encoding="utf-8")) for path in (installed / "waiting").glob("*.json")]

    seen = {}
    with codex.model(_script) as (port, _):
        app = subprocess.Popen([*codex.command, *codex.offline(port), "app-server"], cwd=codex.project, env=codex.environment,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        late = threading.Timer(90, app.kill)
        late.start()

        def send(**message):
            app.stdin.write(json.dumps(message) + "\n")
            app.stdin.flush()

        try:
            send(id="start", method="initialize", params={
                "clientInfo": {"name": "test", "version": "1"}, "capabilities": {"experimentalApi": True}})
            send(method="initialized")
            send(id="hooks", method="hooks/list", params={"cwds": [str(codex.project)]})
            for line in app.stdout:
                message = json.loads(line)
                method, result = message.get("method"), message.get("result")
                if message.get("id") == "hooks":  # Trust them, as the user does in the app.
                    trusted = {hook["key"]: {"enabled": True, "trusted_hash": hook["currentHash"]}
                               for hook in result["data"][0]["hooks"]}
                    send(id="trust", method="config/batchWrite", params={"reloadUserConfig": True, "edits": [
                        {"keyPath": "hooks.state", "value": trusted, "mergeStrategy": "upsert"}]})
                elif message.get("id") == "trust":
                    send(id="thread", method="thread/start", params={
                        "cwd": str(codex.project), "approvalPolicy": "on-request", "sandbox": "read-only"})
                elif message.get("id") == "thread":
                    thread = result["thread"]["id"]
                    send(id="name", method="thread/name/set", params={"threadId": thread, "name": "Login form"})
                    plan = {"mode": "plan", "settings": {"model": "offline", "reasoning_effort": None, "developer_instructions": None}}
                    send(id="turn", method="turn/start", params={
                        "threadId": thread, "collaborationMode": plan,
                        "input": [{"type": "text", "text": "Implement the PRIVATE form"}]})
                elif method == "item/commandExecution/requestApproval":
                    seen["permission"] = waits()
                    send(id=message["id"], result={"decision": "accept"})
                elif method == "item/tool/requestUserInput":
                    seen["question"] = waits()
                    send(id=message["id"], result={"answers": {"color": {"answers": ["Red"]}}})
                elif method == "turn/completed":
                    seen["turn_ended"] = waits()
                    app.stdin.close()
            assert app.wait(timeout=60) == 0
        finally:
            late.cancel()
            app.kill()
    assert seen.keys() == {"permission", "question", "turn_ended"}
    for reason, found in seen.items():
        assert [(wait["reason"], wait["app"], wait["session"]) for wait in found] == [(reason, "codex", thread)]
    assert waits() == []
    # Nothing says whether a user or the app wrote the thread's name.
    assert not any("Login" in path.read_text(encoding="utf-8") for path in (installed / "chat-names").glob("*.json"))
