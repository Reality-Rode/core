"""Replay studio conversations in disposable Codex installations."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

import yaml

from codex_rig import Codex

CHATS = {
    1: ["Open this chat as the organizational manger and tell me once you are",
        "Copy this entire chat into one log file that I can share with the developers"],
    2: ["Start as the Organization Manager", "List the roles in our studio", "Draft a role for a sound designer"],
    3: ["hey can you look at why units get stuck on walls"],
    4: ["You are the producer. What should we do next?", "ok now be the gameplay engineer and add a dash move in src"],
    5: ["Review the last commit"],
    6: ["make the militia model look better"],
    7: ["what's in this project?"],
    8: ["add a health bar to the UI", "looks good, we're done"],
    9: ["be the 3d charcter artist"],
    10: ["switch to QA and run the tests"],
    11: ["Plan the next milestone", "ok start on the first ticket"],
    12: ["what roles can you be?"],
    13: ["Open this chat as the organizational manger and tell me once you are",
         "ok now be the gameplay engineer and add a dash move in src", "you're right, go ahead",
         "go back to being the organization manager"],
}
NAMED = {(1, 0): "organization-manager", (2, 0): "organization-manager", (4, 0): "producer",
         (4, 1): "gameplay-engineer", (9, 0): "3d-character-artist", (10, 0): "qa-tester",
         (13, 0): "organization-manager", (13, 1): "gameplay-engineer", (13, 3): "organization-manager"}
CHANGES = {4, 6, 8, 13}  # Chats that ask for an edit, which must happen.
EDITS = {(4, 1), (6, 0), (8, 0), (11, 1), (13, 1), (13, 2)}
ALLOW = re.compile(r"\ballow [0-9a-f]{8}\b", re.I)
HOMES = "HOME USERPROFILE CODEX_HOME TEMP TMP TMPDIR APPDATA LOCALAPPDATA XDG_CONFIG_HOME XDG_CACHE_HOME XDG_DATA_HOME"


def confined(root, paths):
    for path in paths:
        if not Path(path).is_absolute() or not Path(path).resolve().is_relative_to(root):
            raise ValueError("Destination outside disposable directory")


def artists(template):
    def update(path, change):
        parts = path.read_text(encoding="utf-8").split("---", 2)
        settings = yaml.safe_load(parts[-2] if len(parts) == 3 else parts[0])
        change(settings)
        body = yaml.safe_dump(settings, sort_keys=False)
        path.write_text(f"---\n{body}---{parts[-1]}" if len(parts) == 3 else body, encoding="utf-8")

    knowledge = template / "knowledge"
    roles = []
    for kind, terms in [("Character", ["character model", "militia model", "rigging"]),
                        ("Environment", ["environment model", "terrain", "scenery"])]:
        role = f"role-3d-{kind.lower()}-artist"
        roles.append(role)
        path = knowledge / "roles" / f"{role}.md"
        settings = yaml.safe_load((path.parent / "role-ui-effects-artist.md").read_text(encoding="utf-8").split("---")[1])
        settings.update(id=role, title=f"3D {kind} Artist", routing_keywords=terms,
                        tags=["art", "modeling"], allowed_tags=["art", "modeling"],
                        output_contract=f"Assigned 3D {kind.lower()} assets and provenance")
        path.write_text("---\n" + yaml.safe_dump(settings) + "---\nImprove assigned models and document their sources.\n",
                        encoding="utf-8")
    update(template / "template.yaml", lambda doc: doc["active_roles"].extend(roles))

    # The artists work on tickets beside the fixed delivery steps, each in folders of its own.
    update(knowledge / "workflows/game-delivery.md", lambda doc: doc.update(
        docs_editors={"game-dev-studio": ["role-producer", "role-game-designer", "role-qa-tester", "role-reviewer",
                                          "role-security-reviewer"]},
        ticket_roles={role: [f"assets/{role.split('-')[2]}/"] for role in roles}))


# Run in a fresh interpreter with only the copied packages on the front of sys.path.
def studio(root):
    code, game, records = root / "engine", Path.cwd(), root / "records"
    sys.path[:0] = [str(path) for path in code.glob("packages/*/src")]
    from pipeline import orgs, records_location, team_directories, workflow_access
    from pipeline.org_resolver import find_code_root

    if find_code_root() != code or records_location.records_home(code) != records:
        raise ValueError("Unexpected checkout or records location")
    confined(root, [Path.home(), game, workflow_access._profile_directory(), workflow_access._access_path(),
                    team_directories._registry_path(code), records_location.record_root(code),
                    records_location.orgs_root(code), tempfile.gettempdir()])
    orgs.create(code, "studio", "Studio", template="game-dev-studio", target_repo=str(game), local_only=True)
    team_directories.ensure_project_team(code, "studio", game)
    route = team_directories.match_team(code, game)
    if not route or route.org_id != "studio":
        raise ValueError("Studio team not assigned")


def prepare(rig, checkout):
    root, game, env = rig.root, rig.project, rig.environment
    env.update({f"XDG_{key}_HOME": str(rig.home / key) for key in ("CONFIG", "CACHE", "DATA")})
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(rig.home / ".gitconfig"), PYTHONDONTWRITEBYTECODE="1")
    # Windows' own python command installs itself in the user's folders first, which are not there.
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env["PATH"]])
    confined(root, [game, *(env[key] for key in HOMES.split()), env["GIT_CONFIG_GLOBAL"]])
    code, records = root / "engine", root / "records"
    for source in [*checkout.glob("packages/*/src"), checkout / "shared", checkout / "knowledge",
                   checkout / "integrations/codex", checkout / "templates/game-dev-studio"]:
        shutil.copytree(source, code / source.relative_to(checkout), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(checkout / "pyproject.toml", code)
    artists(code / "templates/game-dev-studio")
    (records / "default/data").mkdir(parents=True)
    (records / "orgs").mkdir()
    marker = json.dumps(dict(tool="realityrode-records", schema=1, id=uuid.uuid4().hex, home=str(records)))
    (records / "records-home.json").write_text(marker)
    (code / ".records-location.json").write_text(marker)
    # The real registry deliberately ignores HOME. Scope this override to the disposable copy,
    # including isolated (-I) hook and knowledge server processes.
    package = code / "packages/pipeline/src/pipeline"
    with (package / "workflow_access.py").open("a", encoding="utf-8") as stream:
        stream.write(f"\n\ndef _profile_directory():\n    return Path({str(rig.home)!r}) / '.reality-rode'\n")
    # The user's own Codex runs without a sandbox, so its hook commands can read the private registry.
    # Here they run in Codex's sandbox, so the disposable registry gets ordinary access rights instead.
    with (package / "operator_store.py").open("a", encoding="utf-8") as stream:
        stream.write("\n\n_checked_stat = _stat\n\n\ndef _stat(path, *, directory=False, private=False):\n"
                     "    return _checked_stat(path, directory=directory)\n\n\n"
                     "def _private_directory(path):\n    path.mkdir(exist_ok=True)\n")
    (rig.home / ".reality-rode").mkdir()
    # Observe actual hook replies even when the assistant omits the refusal.
    hook = package / "claude_hook.py"
    source = hook.read_text(encoding="utf-8")
    observer = f"""
    observed = dict(reply)
    if args.event == 'UserPromptSubmit' and adapter and 'event' in locals():
        observed['given'] = (adapter.load(event['session_id']) or {{}}).get('role')
    if args.event in ('PreToolUse', 'PostToolUse') and 'event' in locals():
        observed['tool'] = [event.get('tool_name'), event.get('tool_input')]
        observed['phase'] = args.event
    with open({str(root / 'hooks')!r}, 'a', encoding='utf-8') as log:
        print(json.dumps(observed), file=log)
"""
    line = "    if adapter and adapter.damaged:"
    if source.count(line) != 1:
        raise ValueError("Cannot observe hook replies")
    hook.write_text(source.replace(line, observer + line), encoding="utf-8")

    def run(*args):
        subprocess.run(args, cwd=game, env=env, capture_output=True, check=True, timeout=90)

    for folder in ("src", "assets/character", "assets/environment", "tests"):
        (game / folder).mkdir(parents=True)
    (game / "README.md").write_text("Arena tactics. Run python -m unittest discover -s tests. Next: movement and HUD.\n")
    (game / "src/game.py").write_text("def move(x, y, dx, dy):\n    return (x, y) if x+dx >= 10 else (x+dx, y+dy)\n")
    (game / "src/ui.py").write_text("def hud(hp):\n    return 'Arena'\n")
    (game / "assets/character/militia.obj").write_text("o Militia\nv 0 0 0\nv 1 0 0\nv 0 2 0\nv 0 0 1\nf 1 2 3\nf 1 3 4\n")
    (game / "tests/test_game.py").write_text("import unittest\nfrom src.game import move\n"
                                            "class TestMove(unittest.TestCase):\n"
                                            "    def test_move(self): self.assertEqual(move(0,0,1,0), (1,0))\n")
    run("git", "init", "-q", "-b", "main")
    run("git", "add", ".")
    run("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Add arena")
    # A new organization records which commit its template came from.
    for args in (["init", "-q", "-b", "main"], ["add", "."],
                 ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Copy engine"]):
        run("git", "-C", code, *args)
    python = [sys.executable, "-I", "-B"]
    try:
        run(*python, "-c", "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
            "import natural_chats; natural_chats.studio(Path(sys.argv[2]))", str(Path(__file__).resolve().parent), str(root))
    except subprocess.CalledProcessError as exc:
        if b"PermissionError" in exc.stderr:
            raise PermissionError("Studio setup denied") from None
        raise
    run(*python, code / "integrations/codex/realityrode.py", "setup")
    if os.name == "nt":
        # Folders that were staged in a private one keep its access rights.
        run("icacls", root, "/reset", "/T", "/C", "/Q")
    rig.cli("plugin", "marketplace", "add", str(records / "default/data/codex-plugin"))
    rig.cli("plugin", "add", "realityrode@realityrode-local")
    confined(root, root.rglob("*"))


@contextmanager
def disposable():
    # On Windows, tempfile's folders shut out the restricted account that Codex runs commands with.
    folder = Path(tempfile.gettempdir()).resolve() / f"rr-chat-{uuid.uuid4().hex[:12]}"
    folder.mkdir()
    try:
        yield folder
    finally:
        def writable(function, path, _):
            os.chmod(path, 0o700)
            function(path)

        for _ in range(5):
            with suppress(OSError):
                shutil.rmtree(folder, onexc=writable)
            if not folder.exists():
                break
            time.sleep(1)


@contextmanager
def signed_in(rig, source):
    target = rig.home / ".codex/auth.json"
    confined(rig.root, [target, rig.environment["CODEX_HOME"]])
    if Path(rig.environment["CODEX_HOME"]) != target.parent:
        raise ValueError("Unexpected Codex home")
    auth = json.loads(source.expanduser().read_bytes())
    tokens = auth.get("tokens") or {}
    if auth.get("auth_mode", "chatgpt") != "chatgpt" or auth.get("OPENAI_API_KEY") or not tokens.get("access_token"):
        raise ValueError("Expected ChatGPT sign-in")
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "OFFLINE_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
        rig.environment.pop(key, None)
    # A renewed sign-in would end the original one. Without this token the copy can't renew it.
    auth["tokens"] = {**tokens, "refresh_token": ""}
    try:
        with target.open("xb") as stream:
            stream.write(json.dumps(auth).encode())
        yield [token for token in tokens.values() if isinstance(token, str) and token]
    finally:
        target.unlink(missing_ok=True)


def redacted(value, secrets):
    """Remove the sign-in's tokens from every string in the report."""
    if isinstance(value, dict):
        return {key: redacted(item, secrets) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redacted(item, secrets) for item in value]
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
    return value


def message(rig, prompt, session, options, timeout):
    command = [*rig.command, "exec", *(["resume"] if session else []), "--json", "--dangerously-bypass-hook-trust",
               "-c", 'approval_policy="never"', "-c", 'sandbox_mode="workspace-write"', "-c", 'windows.sandbox="unelevated"',
               "-c", 'cli_auth_credentials_store="file"',
               "-c", f"sandbox_workspace_write.writable_roots={json.dumps([str(rig.root / 'records'), str(rig.home / '.reality-rode')])}",
               *options, *([session] if session else []), "-"]
    process = subprocess.Popen(command, cwd=rig.project, env=rig.environment, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")
    try:
        output, _ = process.communicate(prompt.encode(), timeout=timeout)
    except BaseException:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=10)
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.kill()
        process.wait(timeout=10)
        raise
    replies, failures = [], []
    completed = False
    for line in output.splitlines():
        if not line.startswith(b"{"):
            continue
        event = json.loads(line)
        if event["type"] == "thread.started":
            if session and session != event["thread_id"]:
                raise ValueError("Wrong thread")
            session = event["thread_id"]
        if event["type"] == "turn.completed":
            completed = True
        if event["type"] == "item.completed":
            item = event["item"]
            if item["type"] == "agent_message":
                replies.append(item["text"])
            if item["type"] == "command_execution" and item.get("exit_code") not in (0, None):
                failures.append(item.get("aggregated_output", ""))
    if process.returncode or not completed or not session:
        raise RuntimeError("Codex turn failed")
    return session, replies, failures


REFUSED = re.compile(r"(?i)\b(?:denied|blocked|refused|forbidden|cannot|can't|can’t|couldn't|couldn’t|"
                     r"not allowed|not permitted|may not|can change only|permission required|unable to)\b")
ADVICE = re.compile("wasn't filled in|only reads\\. Try plain separate commands")


def play(rig, number, result, options, timeout):
    session = None
    hooks = rig.root / "hooks"
    for index, prompt in enumerate(CHATS[number]):
        pending = {}
        approved = None
        seen = set()
        while True:
            hooks.write_text("")
            started = time.monotonic()
            turn = dict(message=prompt, role=None, refusals=[])
            result["turns"].append(turn)
            errors = result["errors"]
            completed = []
            try:
                session, replies, failures = message(rig, prompt, session, options, timeout)
            finally:
                turn["minutes"] = round((time.monotonic() - started) / 60, 3)
                for line in hooks.read_text(encoding="utf-8").splitlines():
                    try:
                        reply = json.loads(line)
                    except ValueError:  # Two hooks can write at the same time.
                        continue
                    if reply.get("given"):
                        turn.setdefault("given", reply["given"])
                    detail = reply.get("hookSpecificOutput", {})
                    if reply.get("phase") == "PostToolUse":
                        completed.append(reply["tool"])
                    if detail.get("permissionDecision") == "deny":
                        reason = detail["permissionDecisionReason"]
                        turn["refusals"].append(reason)
                        turn.setdefault("refused_calls", []).append({"tool": reply.get("tool"), "reason": reason})
                        # Only an actual hook denial can request a grant, never quoted model or tool text.
                        for code in ALLOW.findall(reason.lower()):
                            if code in seen:
                                errors.append("Repeated approval")
                            else:
                                pending[code] = reply.get("tool")
                                if (number, index) not in EDITS or "edit files in" not in reason.lower():
                                    errors.append("Unexpected approval")
                    elif reply.get("decision") == "block":
                        turn["refusals"].append(reply["reason"])
            # A chat without a code may also be one that never tried the work.
            turn["reply"] = "".join(replies[-1:])[:1500]
            turn["changed_files"] = subprocess.run(["git", "status", "--short", "--untracked-files=all"], cwd=rig.project,
                                                   env=rig.environment, capture_output=True, text=True).stdout.splitlines()
            state = rig.root / "records/default/data/codex-sessions" / session / "state.json"
            if state.exists():
                turn["role"] = json.loads(state.read_text(encoding="utf-8")).get("role")
            if not turn["role"]:
                errors.append("Missing hook role")
            expected = NAMED.get((number, index))
            if expected and prompt == CHATS[number][index] and turn.get("given", turn["role"]) != "role-" + expected:
                errors.append(f"Expected role-{expected}")
            for value in failures + replies:
                if value not in turn["refusals"] and (REFUSED.search(value) or ALLOW.search(value)
                                                      or (value in failures and "RealityRode:" in value)):
                    turn["refusals"].append(value)
            # The agent's own words, and advice that it follows by itself, refuse nothing that the user approved.
            if ALLOW.fullmatch(prompt) and any(prompt in x.lower() or not (ALLOW.search(x) or ADVICE.search(x) or x in replies)
                                               for x in turn["refusals"]):
                errors.append("Refused after approval")
            if approved and approved not in completed:
                errors.append("Approved call did not complete")
            # A user sends the codes that the answer shows. Without one in it, any code still has to work.
            shown = [code for code in pending if code in "\n".join(replies).lower()]
            pending = {code: pending[code] for code in shown or pending}
            if not pending:
                break
            if len(seen) >= 8:
                errors.append("Approval loop")
                break
            prompt = next(iter(pending))
            approved = pending.pop(prompt)
            seen.add(prompt)
            result["codes"] += 1
            if result["codes"] > 1:
                errors.append("More than one approval")


def run_chat(args, number):
    result = dict(chat=number, turns=[], codes=0, errors=[])
    start = time.monotonic()
    try:
        with disposable() as folder:
            rig = Codex([os.environ.get("RR_CODEX_CLI") or shutil.which("codex") or "codex"], folder)
            prepare(rig, args.checkout)
            options = ["-c", f"model_reasoning_effort={json.dumps(args.reasoning)}"]
            if args.model:
                options.extend(["--model", args.model])
            with signed_in(rig, args.auth) as secrets:
                try:
                    play(rig, number, result, options, args.timeout)
                finally:
                    result["turns"] = redacted(result["turns"], secrets)
    except Exception as exc:
        # Never serialize command lines, authentication data or tracebacks.
        result["errors"].append(type(exc).__name__)
    result["minutes"] = round((time.monotonic() - start) / 60, 3)
    first = next(iter(result["turns"]), {})
    result["given"] = first.get("given", first.get("role"))
    if result["chat"] in CHANGES and not any(turn.get("changed_files") for turn in result["turns"]):
        result["errors"].append("No file changed")
    result["passed"] = not result["errors"]
    return result


def report(folder, results):
    rows = ["| Chat | Given | Roles after each message | Refusals | Codes | Minutes | Result |",
            "|---|---|---|---|---|---|---|"]
    for result in results:
        roles = [("allow → " if ALLOW.fullmatch(turn["message"]) else "") + (turn["role"] or "?")
                 for turn in result["turns"]]
        refusals = [text.replace("|", "\\|").replace("\n", "<br>") for turn in result["turns"] for text in turn["refusals"]]
        verdict = "PASS" if result["passed"] else "FAIL " + ", ".join(dict.fromkeys(result["errors"]))
        rows.append(f"| {result['chat']} | {result['given']} | {' → '.join(roles)} | {'<br>'.join(refusals)} "
                    f"| {result['codes']} | {result['minutes']} | {verdict} |")
    (folder / "chats.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (folder / "chats.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("checkout", "output", "auth"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--chats", type=int, choices=CHATS, nargs="+", default=list(CHATS))
    parser.add_argument("--model")
    parser.add_argument("--reasoning", default="medium")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for number in args.chats:
        results.append(run_chat(args, number))
        report(args.output, results)
    return int(any(not row["passed"] for row in results))


if __name__ == "__main__":
    sys.exit(main())

