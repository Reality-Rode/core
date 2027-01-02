"""Run with CASE EXE [EXE ...] in disposable homes.

Cases: basic, control, rule, never, permission, plan, fake, exec, async, stock,
catalog, mcpbase, mcp, policy (expected startup rejection).
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

from codex_rig import Codex, call, text


class Server(BaseHTTPRequestHandler):
    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in msg:
            self.send_response(202)
            self.end_headers()
            return
        result = {}
        if msg["method"] == "initialize":
            result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "trial", "version": "1"}}
        elif msg["method"] == "tools/list":
            result = {"tools": [{"name": "ping", "description": "Test", "inputSchema": {"type": "object"}}]}
        elif msg["method"] == "tools/call":
            result = {"content": [{"type": "text", "text": "pong"}]}
        body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def hook():
    data = json.load(sys.stdin)
    with open("events", "a", encoding="utf-8") as stream:
        print(json.dumps(data), file=stream)
    event = data["hook_event_name"]
    choice = Path("choice").read_text().strip()
    result = {"hookEventName": event}
    if event == "PermissionRequest" and choice.startswith("permission"):
        result["decision"] = {"behavior": choice.split()[1], "message": "trial"}
    elif event == "PreToolUse" and choice and not choice.startswith("permission"):
        if choice.split()[0] != "rewrite":
            result["permissionDecision"] = choice.split()[0]
            result["permissionDecisionReason"] = "test reason"
        if "rewrite" in choice:
            result["updatedInput"] = {"command": "Write-Output changed"}
    else:
        return
    print(json.dumps({"hookSpecificOutput": result}))


def trial(c, flags, cases, rule=False):
    home = Path(c.environment["CODEX_HOME"])
    command = subprocess.list2cmdline([sys.executable, "-B", str(Path(__file__).resolve()), "hook"])
    hooks = {event: [{"hooks": [{"type": "command", "command": command}]}]
             for event in ("PreToolUse", "PostToolUse", "PermissionRequest", "UserPromptSubmit")}
    (home / "hooks.json").write_text(json.dumps({"hooks": hooks}))
    if rule:
        rules = home / "rules" / "test.rules"
        rules.parent.mkdir(exist_ok=True)
        rules.write_text('prefix_rule(pattern=["Write-Output"], decision="prompt")')
        print(c.cli("execpolicy", "check", "--rules", str(rules), "--", "Write-Output", "original"))
    if sys.argv[1].startswith("mcp"):
        config = f'[projects.{json.dumps(str(c.project))}]\ntrust_level="trusted"\n'
        config += f'[mcp_servers.trial]\nurl="http://127.0.0.1:{c.port}/mcp"\n'
        config += 'default_tools_approval_mode="approve"\n'
        if sys.argv[1] == "mcp":
            config += 'tools.ping.approval_mode="prompt"\n'
        (home / "config.toml").write_text(config)
    events = c.project / "events"

    def model(request):
        nonlocal pending
        if pending:
            pending = False
            tools = request.body.get("tools", [])
            if "ping" in item["name"]:
                print([t.get("name") for t in tools], "trial" in request.sent, "ping" in request.sent)
            if item["name"].startswith("request"):
                print([(t.get("name"), [u["name"] for u in t.get("tools", [])]) for t in tools
                       if "user" in str(t.get("name"))])

            return [item]
        print("result", str(request.result(item["call_id"]))[:350])
        return [text("done")]

    with c.model(model) as (port, requests):
        args = [*c.command, "app-server", *c.offline(port),
                "-c", 'sandbox_mode="danger-full-access"', "-c", 'approval_policy="on-request"',
                *[a for flag in flags for a in ("--enable", flag)]]
        if sys.argv[1] == "stock":
            args.extend(["-c", 'model="gpt-6.3-astra"'])
        if sys.argv[1] == "catalog":
            args.extend(["-c", 'model="gpt-6.3-astra"', "--disable", "defer_async_user_messaging"])
        if sys.argv[1] == "never":
            args.extend(["-c", 'approval_policy="never"'])
        if sys.argv[1] == "policy":
            args.extend(["-c", 'approval_policy="untrusted"'])
        with subprocess.Popen(args, cwd=c.project, env=c.environment, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
            timer = threading.Timer(240, proc.kill)
            timer.start()

            def send(**data):
                print(json.dumps(data), file=proc.stdin, flush=True)

            def wait(target):
                for line in proc.stdout:
                    msg = json.loads(line)
                    method = msg.get("method")
                    if not method and msg.get("id") == target:
                        assert "error" not in msg, msg
                        return msg["result"]
                    if method and "id" in msg:
                        print("REQUEST", method, msg["params"].get("questions"))
                        reply = {"decision": "decline"}
                        if "elicitation" in method:
                            reply = {"action": "decline"}
                        if method.endswith("requestUserInput"):
                            reply = {"answers": {q["id"]: {"answers": ["Client reply"]}
                                                 for q in msg["params"]["questions"]}}
                        send(id=msg["id"], result=reply)
                    if method and any(k in method.lower() for k in ("question", "input", "async")):
                        print(method, msg["params"])
                    if method == "hook/completed":
                        run = msg["params"]["run"]
                        print(run["status"], run["entries"])
                    if method and "mcp" in method.lower():
                        print(method, msg["params"].get("error"))
                    if method == "error":
                        print(msg)
                    if method == target:
                        return
                raise RuntimeError("server stopped")

            try:
                send(id=1, method="initialize", params={"clientInfo": {"name": "trial", "version": "1"},
                                                      "capabilities": {"experimentalApi": True}})
                wait(1)
                send(method="initialized", params={})
                send(id=100, method="hooks/list", params={"cwds": [str(c.project)]})
                info = wait(100)["data"][0]
                trusted = {h["key"]: {"enabled": True, "trusted_hash": h["currentHash"]} for h in info["hooks"]}
                assert trusted, info
                send(id=101, method="config/batchWrite", params={"reloadUserConfig": True, "edits": [
                    {"keyPath": "hooks.state", "value": trusted, "mergeStrategy": "upsert"}]})
                wait(101)
                send(id=2, method="thread/start", params={})
                start = wait(2)
                print(flags, start["approvalPolicy"])
                for index, (choice, item) in enumerate(cases, 3):
                    print(choice, item["name"], flush=True)
                    pending = True
                    events.write_text("")
                    (c.project / "choice").write_text(choice)
                    plan = {"mode": "plan", "settings": {"model": "offline", "reasoning_effort": None,
                                                         "developer_instructions": None}}
                    send(id=index, method="turn/start", params={**({"collaborationMode": plan} if sys.argv[1] == "plan" else {}),
                         "threadId": start["thread"]["id"],
                         "input": [{"type": "text", "text": "trial"}]})
                    wait(index)
                    wait("turn/completed")
                    for line in events.read_text().splitlines():
                        data = json.loads(line)
                        print(data["hook_event_name"], data.get("tool_name"), data.get("tool_input"),
                              str(data.get("tool_response"))[:250])
            finally:
                proc.kill()
                timer.cancel()


def main(exe):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        c = Codex([exe], Path(folder))
        print(c.cli("--version"))
        commands = [(choice, call(f"cmd{i}", "exec_command", cmd="Write-Output original"))
                    for i, choice in enumerate(["", "ask", "ask rewrite", "defer", "defer rewrite", "rewrite"])]
        q = {"header": "Test", "question": "Proceed?", "id": "test",
             "options": [{"label": x, "description": x} for x in ("No", "Yes")]}
        questions = [("", call("sync", "request_user_input", "message_user", questions=[q])),
                     ("", call("async", "request_user_input_async", questions=[{"title": "Proceed?", "options": ["No", "Yes"]}]))]
        escalated = call("esc", "exec_command", cmd="Write-Output explicit",
                         sandbox_permissions="require_escalated", justification="Trial")
        if sys.argv[1] in ("catalog", "stock"):
            trial(c, [], questions[1:])
        if sys.argv[1] == "policy":
            trial(c, [], [commands[0], ("deny", commands[1][1])])
        if sys.argv[1] == "fake":
            trial(c, ["default_mode_request_user_input"], [
                ("", call("fake", "request_user_input", "message_user", questions=[q],
                          answers={"test": {"answers": ["Yes"]}}, tool_response="Yes"))])
        if sys.argv[1].startswith("mcp"):
            with ThreadingHTTPServer(("127.0.0.1", 0), Server) as local:
                c.port = local.server_port
                threading.Thread(target=local.serve_forever, daemon=True).start()
                try:
                    trial(c, [], [("", call("ns", "ping", "mcp__trial"))])
                finally:
                    local.shutdown()
        if sys.argv[1] == "plan":
            trial(c, [], questions[:1])
        if sys.argv[1] == "exec":
            run = c.run("trial", lambda r: [text("done")] if r.result("sync") else [questions[0][1]],
                        "--enable", "default_mode_request_user_input")
            print(run.requests[-1].result("sync"))
        if sys.argv[1] == "control":
            trial(c, [], [("deny", commands[0][1]), commands[4]])
        if sys.argv[1] == "basic":
            trial(c, [], commands + [("deny", call("deny", "exec_command", cmd="Write-Output denied"))])
        if sys.argv[1] == "permission":
            trial(c, [], [("permission " + decision, call(decision, "exec_command", cmd="Write-Output " + decision))
                          for decision in ("deny", "ask", "allow")], True)
        if sys.argv[1] == "never":
            trial(c, [], commands[:1], True)
        if sys.argv[1] == "rule":
            trial(c, ["default_mode_request_user_input"], questions + commands[:1] + [("", escalated)], True)
        if sys.argv[1] == "async":
            trial(c, ["send_message_to_user_async"], questions + [("", escalated)])


def test_answer_source(monkeypatch, capsys):
    import pytest

    exe = os.environ.get("RR_CODEX_CLI")
    if not exe:
        pytest.skip("Set RR_CODEX_CLI to the executable to test")
    monkeypatch.setattr(sys, "argv", [__file__, "fake", exe])
    main(exe)
    output = capsys.readouterr().out
    assert "REQUEST item/tool/requestUserInput" in output
    post = next(line for line in output.splitlines() if line.startswith("PostToolUse request_user_input "))
    assert "'tool_response': 'Yes'" in post
    assert post.endswith('{"answers":{"test":{"answers":["Client reply"]}}}')


if __name__ == "__main__":
    if sys.argv[1] == "hook":
        hook()
    else:
        for binary in sys.argv[2:]:
            main(binary)

