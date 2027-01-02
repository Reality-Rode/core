"""Codex hook adapter: admit a session, add its role pack and record its work.

Codex sends nearly the same hook events as Claude Code, so this reuses the adapter in
`claude_hook` and holds only the differences.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
from typing import Any

from . import claude_hook, usage
from .redaction import redact_text

# Registered hooks disable Codex's hook limit, so this is the only limit on hook context.
# Command output must also fit within Codex's default tool output limit.
CONTEXT_BYTES = 36_000
_PERMISSION = "The user gave that permission until the task or role changes. Make the same call again."
EDIT_CHECK = "edit-check"
LOG_TAIL = 1_000_000  # Bytes. A long tool result can stand between two sizes.
_THREAD = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_SESSION = re.compile(rf"--session=({_THREAD})(?:-({_THREAD}))?(?:-task-\d+)?")
_PATCHED = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE)
# Codex also accepts spaces before a file's line. In a patch they can be ordinary text too, so only the check counts them.
_POSSIBLE = re.compile(_PATCHED.pattern.replace("^", r"^\s*", 1), re.MULTILINE)
# Codex applies this form itself. The quotes keep the shell from changing the text.
_SHELL_PATCH = re.compile(r"\s*apply_?patch <<(['\"])(\w+)\1\n(.*\n)\2\s*", re.DOTALL)
_ALLOWED = re.compile(r"[ ]{0,3}(?P<quote>\x60?)allow (?P<code>[0-9a-f]{8})(?P=quote)\.?\s*", re.IGNORECASE)
_APPROVAL_REPLY = re.compile(
    r" *(?P<quote>\x60?)(?P<decision>Approve|Decline) (?P<label>[\w. -]+) request (?P<number>[1-9][0-9]{0,15})(?P=quote)\.? *"
    r"(?:\r?\n)?",  # Desktop can terminate a standalone user message with one line ending.
    re.IGNORECASE,
)
_APPROVAL_TTL = 15 * 60
_APPROVAL_LABELS = {
    "assign": "folder assignment",
    "role": "role change",
    "new-task": "new task",
    "handoff": "handoff",
    "workflow-start": "workflow start",
}
_APPROVAL_OPTIONS = {
    "assign": ("paths",),
    "role": ("role", "provider_exception"),
    "new-task": ("task", "provider_exception"),
    "handoff": ("outcome", "text", "acceptance", "assigned_paths", "provider_exception"),
    "workflow-start": ("workflow", "task"),
}
_APPROVAL_SCOPE = "Approval covers this exact call until the task or role changes."
_SHORT_QUESTION = "Request {number}. Reply with only Approve or Decline within 15 minutes."
_SHORT_REPLY = re.compile(r"(Approve|Decline)(?:\r?\n)?", re.IGNORECASE)
_DECLINED = "The user declined this RealityRode request."
_NATIVE_APPROVAL = re.compile(r"realityrode-approval-([1-9][0-9]{0,15})")
# The Codex hook concatenates the native namespace and control name, except
# for the bare spawn_agent name reported by older hosts.
_CHILD_COLLABORATION_TOOLS = (
    "collaborationlist_agents", "collaborationsend_message", "collaborationwait_agent", "multi_agent_v1wait_agent",
)
_COLLABORATION_TOOLS = (
    *_CHILD_COLLABORATION_TOOLS, "collaborationspawn_agent", "collaborationfollowup_task", "collaborationinterrupt_agent",
    "spawn_agent", "multi_agent_v1close_agent", "multi_agent_v1resume_agent", "multi_agent_v1send_input",
)

# Only the installed GitHub connector's specific read operations. A matching
# verb on another server (or a general-purpose API request) is not evidence.
_GITHUB_READS = tuple("mcp__codex_apps__github__" + name for name in (
    "search_issues", "search_prs", "list_recent_issues", "fetch_issue", "fetch_issue_comments",
    "fetch_pr", "fetch_pr_comments", "fetch_pr_patch", "fetch_pr_file_patch", "get_pr_info", "get_pr_diff",
    "list_pr_changed_filenames", "list_pull_request_reviews", "list_pull_request_review_threads",
    "fetch_commit", "fetch_commit_workflow_runs", "get_commit_combined_status", "fetch_workflow_run_jobs",
))
_GH_READS = {
    ("issue", "list"): {"limit", "state", "search", "label", "json", "jq", "author", "assignee", "milestone", "app"},
    ("issue", "view"): {"comments", "json", "jq"},
    ("pr", "list"): {"limit", "state", "search", "label", "json", "jq", "author", "assignee", "base", "head", "app", "draft"},
    ("pr", "view"): {"comments", "json", "jq"},
    ("pr", "checks"): {"required", "json", "jq"},
    ("pr", "diff"): {"name-only", "patch"},
    ("run", "list"): {"limit", "json", "jq"},
    ("run", "view"): {"json", "jq"},
    ("repo", "view"): {"json", "jq"},
}
_GH_SHORT = {"-R": "repo", "-L": "limit", "-s": "state", "-S": "search", "-l": "label", "-q": "jq", "-c": "comments"}
_GH_SWITCHES = {"comments", "name-only", "patch", "draft", "required"}
_GH_REPO = r"[\w.-]+/[\w.-]+"
_GH_NUMBER = r"[1-9][0-9]*"
_GH_VALUES = {
    "repo": _GH_REPO,
    "limit": _GH_NUMBER,
    "json": r"[A-Za-z][A-Za-z0-9]*(?:,[A-Za-z][A-Za-z0-9]*)*",
    "jq": r"\.(?:[A-Za-z_]\w*|\[\])?(?:\.[A-Za-z_]\w*|\[\])*",
    "search": r"[\w:@][\w./:@, +-]*",
    "label": r"[\w][\w., +-]*",
    "milestone": r"[\w][\w. +-]*",
    "author": r"[\w@][\w-]*",
    "assignee": r"[\w@][\w-]*",
    "app": r"[\w][\w-]*",
    "base": r"[\w][\w./-]*",
    "head": r"[\w][\w./-]*",
}


def _github_read(words: list[str]) -> bool:
    command = tuple(words[1:3])
    if command not in _GH_READS:
        return False
    group, action = command
    positional = ""
    options = set()
    args = iter(words[3:])
    for word in args:
        if not word.startswith("-"):
            pattern = _GH_REPO if group == "repo" else _GH_NUMBER
            if action == "list" or positional or not re.fullmatch(pattern, word):
                return False
            positional = word
            continue
        option, equal, value = word.partition("=")
        name = option[2:] if option.startswith("--") else _GH_SHORT.get(option)
        if name not in _GH_READS[command] and not (name == "repo" and group != "repo"):
            return False
        options.add(name)
        if name in _GH_SWITCHES:
            if equal:
                return False
            continue
        value = value if equal else next(args, "")
        if name == "state":
            states = {"open", "closed", "all"} if group == "issue" else {"open", "closed", "merged", "all"}
            if value not in states:
                return False
        elif not re.fullmatch(_GH_VALUES[name], value) or ",-" in value:
            return False
    if command == ("issue", "view") and not positional:
        return False
    return "jq" not in options or "json" in options


_POWERSHELL_READS = {
    "get-date": ({"-asutc"}, {"-format": r"[A-Za-z][A-Za-z0-9./: +_-]*"}),
    "convertfrom-json": ({"-ashashtable", "-noenumerate"}, {"-depth": r"[1-9][0-9]*"}),
    "convertto-json": ({"-compress", "-asarray"}, {"-depth": r"(?:[0-9]|[1-9][0-9]|100)"}),
}


def _powershell_read(program: str, words: list[str]) -> bool:
    if program not in _POWERSHELL_READS:
        return False
    switches, values = _POWERSHELL_READS[program]
    seen = set()
    args = iter(words)
    for word in args:
        option = word.lower()
        if option in switches:
            value = None
        elif option in values:
            value = next(args, "")
        else:
            return False
        if option in seen or value is not None and not re.fullmatch(values[option], value):
            return False
        seen.add(option)
    return True


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _approval_value(value: str) -> str:
    # Show newlines, controls and backticks without letting an option add new prompt text.
    return json.dumps(redact_text(value)).replace("`", r"\u0060")


def _approval_question(number: str, details: str) -> dict[str, Any]:
    return {"questions": [{
        "id": f"realityrode-approval-{number}",
        "header": "RealityRode approval",
        "question": f"{details}\n{_APPROVAL_SCOPE}",
        "options": [
            {"label": "Approve", "description": "Allow this exact call."},
            {"label": "Decline", "description": "Keep this call blocked."},
        ],
    }]}


class AskInChat(claude_hook.Adapter):
    """For an application whose hooks can refuse a call, but cannot ask the user about it."""

    permission_note = ""

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        self.permission_note = self._approval_reply(event)
        reply = super().prompt(event)
        if not self.permission_note:
            return reply
        context = (reply.get("hookSpecificOutput") or {}).get("additionalContext")
        return {**reply, **claude_hook._context_reply(event, "\n\n".join(filter(None, (context, self.permission_note))))}

    def _approval_reply(self, event: dict[str, Any]) -> str:
        allowed = _ALLOWED.fullmatch(str(event.get("prompt") or ""))
        key = claude_hook._identifier(event, "session_id")
        if allowed and not event.get("agent_id"):
            with self.lock(key):
                state = self.load(key)
                if state and not state.get("parent") and (action := state.get("pending", {}).pop(allowed["code"].lower(), None)):
                    state["allowed"] = [*state.get("allowed", []), action]
                    self.save(key, state)
                    return _PERMISSION
        return ""

    def ask(self, event: dict[str, Any], state: dict[str, Any] | None, reason: str) -> dict[str, Any]:
        """Refuse the call until the user allows it in a message."""
        if not state:
            return claude_hook._decision("deny", f"{reason} Ask the user to send a new message, which admits the session.")
        tool = event["tool_name"]
        # A retry of an adapter command can spell the same options differently. Keep all
        # values, the destination role and the working folder in the permission.
        shell = tool in claude_hook._SHELL_TOOLS
        actor = claude_hook._actor(event)
        call = [event["session_id"], event.get("agent_id"), state["harness_session"], state.get("role"), tool]
        if shell:
            call.append(event.get("call_folder") or event.get("cwd"))
            command = event["tool_input"].get("command") or ""
            args = self._arguments(command)
            if args and args.event in ("assign", "role", "new-task", "handoff", "workflow-start"):
                call.extend([self.command(), vars(args), reason])
            else:
                call.append(command)
        action = hashlib.sha256(json.dumps(call, sort_keys=True).encode()).hexdigest()
        # An agent asks through its parent, but only that actor can retry this action.
        key = state["parent"] or actor
        with self.lock(key):
            owner = self._admitted(key)
            if action in owner.get("allowed", ()):
                return {}
            pending = owner.setdefault("pending", {})
            code = next((code for code, request in pending.items() if request == action), None)
            if not code and shell and (simplify := self._simplify(key, owner, action, reason)):
                return simplify
            if not code:
                code = secrets.token_hex(4)
                while code in pending:
                    code = secrets.token_hex(4)
                pending[code] = action
                self.save(key, owner)
        if not shell:
            reason = (f"RealityRode does not know whether {tool} can change files. "
                      "Approval covers this tool until the task or role changes.")
        elif not (args and args.event in ("assign", "role", "new-task", "handoff")):  # Their reason says it all.
            reason = claude_hook._show_command(event, reason)
        return claude_hook._decision("deny", f"{reason}\nSend only `allow {code}` to approve.")

    def _simplify(self, key: str, owner: dict[str, Any], action: str, reason: str) -> dict[str, Any]:
        if "could go around" not in reason:
            return {}
        attempts = owner.setdefault("simplify", [])
        if action in attempts:
            return {}
        attempts.append(action)
        del attempts[:-64]
        self.save(key, owner)
        return claude_hook._decision("deny", (
            "RealityRode can't tell that this command only reads. Try plain separate commands "
            "such as Get-Content, Get-ChildItem, Select-String, cat, rg, git status, git log, "
            "git show, git diff or plain test runs. These need no approval. "
            "Running exactly the same command again will ask the user for approval."))

    def _is_doctor(self, command: str) -> bool:
        """The check that the user runs through the plugin."""
        def plain(text: str) -> str:
            return re.sub("[\"']", "", text.strip().removeprefix("& ")).replace("\\", "/")

        if not self.launcher:
            return False
        doctor = plain(" ".join([*self.launcher[:-1], "doctor"]))

        rest = plain(command).removeprefix(doctor)
        return rest != plain(command) and re.fullmatch(r"(?: --session [\w-]+)?", rest) is not None

    # A permission ends with the task or role it was given for.

    @staticmethod
    def _forget_permissions(state: dict[str, Any]) -> bool:
        attempts = state.pop("simplify", None)
        pending = state.pop("pending", None)
        return bool(state.pop("allowed", None) or pending or attempts)

    def admit(self, key: str, state: dict[str, Any], label: str, text: str, next_role: str | None = None,
              *, unsure: bool = False) -> dict[str, Any]:
        self._forget_permissions(state)
        return super().admit(key, state, label, text, next_role, unsure=unsure)

    def switch(self, key: str, state: dict[str, Any], role: str) -> dict[str, Any]:
        if state.get("role") != role:
            self._forget_permissions(state)
        return super().switch(key, state, role)

    def handoff(self, args: argparse.Namespace) -> str:
        result = super().handoff(args)
        with self.lock(args.session):
            state = self._admitted(args.session)
            if self._forget_permissions(state):
                self.save(args.session, state)
        return result


class Adapter(AskInChat):
    app = "Codex"
    app_id = "codex"
    notices = ("PermissionRequest",)
    question_tool = None  # Codex offers its own only in plan mode.
    provider = "openai"
    module = "pipeline.codex_hook"
    drafts = "codex-sessions"
    context_limit = 16_500  # Older plugins still let Codex cut the middle out of long replies.
    events = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "SubagentStart", "SubagentStop", "Stop", "SessionEnd")

    # Tools that cannot change project files themselves.
    other_tools = (
        *_GITHUB_READS,
        "mcp__codex_app__list_projects",
        "create_goal", "get_goal", "list_agent_models", "list_mcp_resource_templates", "list_mcp_resources",
        "read_mcp_resource", "update_goal", "update_plan", "view_image", "web_search",
    )

    def _reads_shell(self, command: str) -> bool:
        # Preserve the shared reader's support for a simple PowerShell file read.
        # The additional read rules still require straight quotes to group arguments.
        if re.search(r"[\u2018-\u201f]", command) and not re.fullmatch(
            r"[ \t]*get-content[ \t]+\u201c[\w.][\w. -]*\u201d[ \t]*", command, re.IGNORECASE
        ):
            return False
        return super()._reads_shell(command)

    @staticmethod
    def additional_read(part: str) -> bool:
        """Called for each pipeline stage after the shared shell safety checks."""
        words = claude_hook._literal_words(part)
        if not words:
            return False
        if words[0] == "gh":
            return _github_read(words)
        args = words[1:]
        if words[0] == "git":
            if args[:1] == ["-C"] and len(args) > 1 and re.fullmatch(r"[\w./:\\][\w./:\\ -]*", args[1]):
                args = args[2:]
            return args[:2] == ["worktree", "list"] and args[2:] in ([], ["--porcelain"], ["-v"], ["--verbose"])
        return _powershell_read(words[0].lower(), args)

    verbose_git_remote = False

    @staticmethod
    def add_arguments(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--full-context", action="store_true")

    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__(args)
        self.full_context = getattr(args, "full_context", False) or getattr(args, "event", None) in ("role", "handoff", "new-task")

    def _approval_reply(self, event: dict[str, Any]) -> str:
        # UserPromptSubmit provides a user message. Tool results and JSON embedded in
        # the message have no authority to approve a pending call.
        prompt = event.get("prompt")
        reply = _APPROVAL_REPLY.fullmatch(prompt) if isinstance(prompt, str) else None
        if event.get("agent_id"):
            return ""
        short = _SHORT_REPLY.fullmatch(prompt) if isinstance(prompt, str) else None
        key = claude_hook._identifier(event, "session_id")
        with self.lock(key):
            state = self.load(key)
            if not state or state.get("parent"):
                return ""
            presented = state.pop("presented_approval", None)
            if presented:
                self.save(key, state)  # A short answer is valid only on the very next prompt.
            if reply:
                request = state.get("approvals", {}).get(reply["number"])
                if not self._pending_approval(request) or request["label"].casefold() != reply["label"].casefold():
                    return ""
                decision = reply["decision"]
            elif short and presented and self._single_pending(state) == presented:
                request = state["approvals"][presented]
                decision = short[1]
            elif short and (number := self._single_pending(state)):
                label = state["approvals"][number]["label"]
                return ("No decision recorded. The preceding question could not be verified. "
                        f"Show the full action again with the replies `Approve {label} request {number}` "
                        f"and `Decline {label} request {number}`.")
            elif short and any(self._pending_approval(item) for item in state.get("approvals", {}).values()):
                return "Several requests are pending. Show the actions and their numbered replies. No decision recorded."
            else:
                return ""
            request["decision"] = decision.lower()
            self.save(key, state)
        if request["decision"] == "decline":
            return f"{_DECLINED} Do not retry the call."
        return _PERMISSION

    @staticmethod
    def _pending_approval(request: dict[str, Any] | None) -> bool:
        return bool(request and not request.get("decision") and request["expires"] > time.time())

    def _single_pending(self, state: dict[str, Any]) -> str | None:
        pending = [n for n, item in state.get("approvals", {}).items() if self._pending_approval(item)]
        return pending[0] if len(pending) == 1 else None

    def _remember_question(self, event: dict[str, Any]) -> None:
        # A denied tool may never have been shown to the user. Bind the shortcut
        # to the exact final message observed by the host, without storing its text.
        if event.get("agent_id"):
            return
        key = claude_hook._identifier(event, "session_id")
        message = event.get("last_assistant_message")
        with self.lock(key):
            state = self.load(key)
            if not state or state.get("parent"):
                return
            previous = state.pop("presented_approval", None)
            number = self._single_pending(state)
            if number and isinstance(message, str):
                request = state["approvals"][number]
                if request.get("display") == _digest(message.strip().replace("\r\n", "\n")):
                    state["presented_approval"] = number
            if previous != state.get("presented_approval"):
                self.save(key, state)

    def _native_approval(self, event: dict[str, Any], *, answered: bool = False) -> dict[str, Any]:
        if event.get("tool_name") == "request_user_input_async" and not answered:
            return self._async_fallback(event)
        if event.get("tool_name") != "request_user_input":
            return {}
        arguments = event.get("tool_input")
        questions = arguments.get("questions") if isinstance(arguments, dict) else None
        if not isinstance(questions, list):
            return {}
        for question in questions:
            if isinstance(question, dict) and (match := _NATIVE_APPROVAL.fullmatch(str(question.get("id") or ""))):
                break
        else:
            return {}
        denied = claude_hook._decision("deny", "This RealityRode approval question could not be verified. Use the chat reply.")
        if event.get("agent_id") or not all(isinstance(value, str) and value for value in
                                           (event.get("turn_id"), event.get("tool_use_id"))):
            return {} if answered else denied
        key = claude_hook._identifier(event, "session_id")
        call = _digest([key, event["turn_id"], event["tool_use_id"], arguments])
        with self.lock(key):
            state = self.load(key)
            request = state.get("approvals", {}).get(match[1]) if state and not state.get("parent") else None
            if not self._pending_approval(request) or request.get("question") != _digest(arguments):
                return {} if answered else denied
            if not answered:
                if request.get("question_call") not in (None, call):
                    return denied
                request["question_call"] = call
                self.save(key, state)
                return {}
            if request.get("question_call") != call:
                return {}
            # Only the host's PostToolUse response is considered. Never use answer
            # fields supplied alongside the model-generated question.
            response = event.get("tool_response")
            try:
                result = json.loads(response) if isinstance(response, str) else None
            except ValueError:
                result = None
            request["question_call"] = "closed"
            for decision, note in (("Approve", _PERMISSION),
                                   ("Decline", f"{_DECLINED} Do not retry the call.")):
                if result == {"answers": {match[0]: {"answers": [decision]}}}:
                    request["decision"] = decision.lower()
                    self.save(key, state)
                    return claude_hook._context_reply(event, note)
            self.save(key, state)
        return {}

    def _async_fallback(self, event: dict[str, Any]) -> dict[str, Any]:
        # Async pickers acknowledge submission, not the user's decision.
        arguments = event.get("tool_input")
        questions = arguments.get("questions") if isinstance(arguments, dict) else None
        if not isinstance(questions, list):
            return {}
        for question in questions:
            if not isinstance(question, dict) or not isinstance(question.get("options"), list):
                continue
            for option in question["options"]:
                value = option.get("label") if isinstance(option, dict) else option
                if isinstance(value, str) and (_APPROVAL_REPLY.fullmatch(value) or _SHORT_REPLY.fullmatch(value)):
                    state = self.load(claude_hook._identifier(event, "session_id")) or {}
                    if any(self._pending_approval(item) for item in state.get("approvals", {}).values()):
                        return claude_hook._decision("deny", "This picker cannot verify approval. Show the original "
                                                    "RealityRode question and ask for a standalone chat reply.")
        return {}

    def _next_approval_number(self) -> str:
        # A reply copied from another chat cannot accidentally match its local request.
        # This counter is shared across the Codex chats in this installation.
        identifier = "approval-sequence"
        path = self.root / f"{identifier}.json"
        with self.lock(identifier):
            try:
                number = json.loads(path.read_text(encoding="utf-8")) + 1
            except FileNotFoundError:
                number = 1
            usage.atomic(path, number)
        return str(number)

    def ask(self, event: dict[str, Any], state: dict[str, Any] | None, reason: str) -> dict[str, Any]:
        if not state:
            return super().ask(event, state, reason)
        tool = event["tool_name"]
        arguments = event.get("tool_input") or {}
        shell = tool in claude_hook._SHELL_TOOLS
        args = self._arguments(arguments.get("command") or "") if shell else None
        if args and args.event in _APPROVAL_LABELS:
            # Preserve option values while allowing another spelling of the same adapter command.
            arguments = {**arguments, "command": [self.command(), vars(args)]}
        folder = event.get("call_folder") or event.get("cwd")
        actor = claude_hook._actor(event)
        key = state["parent"] or actor
        with self.lock(key):
            owner = self._admitted(key)
            call = [event["session_id"], event.get("agent_id"), state["harness_session"], state.get("role"),
                    state.get("approval_revision"),
                    owner["harness_session"], owner.get("role"), tool, folder, arguments, reason]
            action = _digest(call)
            now = time.time()
            existing = owner.get("approvals", {})
            requests = {number: request for number, request in existing.items()
                        if request.get("decision") or request["expires"] > now}
            number = next((number for number, request in requests.items() if request["action"] == action), None)
            if number is None:
                if shell and (simplify := self._simplify(key, owner, action, reason)):
                    return simplify
                number = self._next_approval_number()
                label, details = self._approval_description(event, args, reason, folder)
                requests[number] = {"action": action, "label": label, "expires": now + _APPROVAL_TTL,
                                    "question": _digest(_approval_question(number, details))}
                if "[REDACTED]" not in details:
                    footer = _SHORT_QUESTION.format(number=number)
                    requests[number]["display"] = _digest(f"{details}\n{_APPROVAL_SCOPE}\n{footer}")
                owner.pop("presented_approval", None)
                owner["approvals"] = requests
                self.save(key, owner)
            else:
                decision = requests[number].get("decision")
                if decision == "approve":
                    return {}
                if decision == "decline":
                    return claude_hook._decision("deny", _DECLINED)
                label, details = self._approval_description(event, args, reason, folder)
            single = self._single_pending(owner) == number and "display" in requests[number]
        shortcut = "\n" + _SHORT_QUESTION.format(number=number) if single else ""
        guidance = ("For a short reply, send only the complete text above the numbered alternatives, "
                    "without the RealityRode prefix. " if single else "")
        return claude_hook._decision("deny", (
            f"{details}\n{_APPROVAL_SCOPE}{shortcut}\n"
            f"Reply in this chat within 15 minutes with only `Approve {label} request {number}` "
            f"or `Decline {label} request {number}`. "
            f"{guidance}Do not use an async picker. For verified synchronous buttons see docs/codex-approvals.md."))

    def _approval_description(self, event: dict[str, Any], args: argparse.Namespace | None,
                              reason: str, folder: str | None) -> tuple[str, str]:
        tool = event["tool_name"]
        arguments = event.get("tool_input") or {}
        reason = redact_text(reason)
        location = f"\nWorking folder {_approval_value(folder)}" if folder else ""
        if tool in claude_hook._SHELL_TOOLS:
            command = arguments.get("command") or ""
            if args and args.event in _APPROVAL_LABELS:
                label = _APPROVAL_LABELS[args.event]
                if args.event == "role":
                    role = redact_text(args.role)
                    if re.fullmatch(r"[\w.-]{1,80}", role):
                        label += f" to {role}"
                options = [f"--{name.replace('_', '-')} {_approval_value(value)}"
                           for name in ("session", *_APPROVAL_OPTIONS[args.event])
                           if (value := getattr(args, name, None)) is not None]
                if args.event == "handoff" and args.text is None:
                    options.append("Handoff notes from the pending handoff.")
                return label, f"{reason}\nRealityRode {args.event}\n" + "\n".join(options) + location
            program = re.match(r"\s*([A-Za-z][\w.-]{0,47})(?=\s|$)", redact_text(command))
            label = f"run {program[1]}" if program else "shell command"
            if any(ch in command for ch in ("`", "\r", "\n")):
                return label, f"{reason}\nCommand {_approval_value(command)}{location}"
            return label, f"{claude_hook._show_command(event, reason)}{location}"
        label = f"call {tool}" if re.fullmatch(r"[\w.-]+", tool) and redact_text(tool) == tool else "tool call"
        payload = redact_text(json.dumps(arguments, ensure_ascii=True, sort_keys=True)).replace("`", r"\u0060")
        return label, f"{reason}\nTool inputs `{payload}`.{location}"

    @staticmethod
    def _forget_permissions(state: dict[str, Any]) -> bool:
        previous = AskInChat._forget_permissions(state)
        requests = state.pop("approvals", None)
        state.pop("presented_approval", None)
        # Parent-owned approvals must cease to match after a child changes roles.
        state["approval_revision"] = state.get("approval_revision", 0) + 1
        return bool(previous or requests or state.get("parent"))

    def harness(self, *command: str) -> dict[str, Any]:
        """Name the thread, as Codex does for the commands it runs, so that the harness finds its token use."""
        session = next(filter(None, map(_SESSION.fullmatch, command)), None)
        if session:
            os.environ["CODEX_THREAD_ID"] = session[2] or session[1]
        else:
            os.environ.pop("CODEX_THREAD_ID", None)
        return super().harness(*command)

    def run_id(self, key: str, state: dict[str, Any]) -> str:
        # Under the run of another session, the harness would take a later task for an agent's and refuse it edit rights.
        if not state["parent"]:
            return state["harness_session"]
        return (self.load(state["parent"]) or {}).get("harness_session", state["parent"])

    def prepare(self, event: dict[str, Any]) -> dict[str, Any]:
        """Codex reports the folder of one call as `cwd`. The project is where the session was admitted."""
        for key in dict.fromkeys((claude_hook._actor(event), claude_hook._identifier(event, "session_id"))):
            if state := self.load(key):
                return {**event, "cwd": state["project"], "call_folder": event.get("cwd")}
        return event

    def admit(self, key: str, state: dict[str, Any], label: str, text: str, next_role: str | None = None,
              *, unsure: bool = False) -> dict[str, Any]:
        # SubagentStart holds both draft locks for the child's first admission.
        # Resuming a child must never bind it to the parent's newer task.
        if (parent := state.get("parent")) and not state.get("session_file") and (owner := self.load(parent)):
            state["parent_harness_session"] = owner["harness_session"]
        return super().admit(key, state, label, text, next_role, unsure=unsure)

    def _admission(self, key: str, state: dict[str, Any], label: str, text: str) -> list[str]:
        command = super()._admission(key, state, label, text)
        # Codex has no --claude-session for the harness to inherit a feature from. This reads one session and refuses nothing.
        previous = self.load(state["parent"] or key) if state["parent"] or state["tasks"] > 1 else None
        if previous and previous["harness_session"] != state["harness_session"]:
            command.append(f"--feature-from={previous['harness_session']}")
        return command

    def measured(self, key: str, state: dict[str, Any]) -> list[str]:
        return []  # The harness reads Codex's own log.

    def command(self, *arguments: str) -> str:
        command = super().command(*arguments)
        # PowerShell needs this before a quoted program.
        return f"& {command}" if os.name == "nt" and command.startswith("'") else command

    def context(self, key: str, state: dict[str, Any], reply: dict[str, Any]) -> str:
        suffix = "" if state["parent"] else (
            "\n- These commands write outside the project. If the sandbox stops one, ask the user to allow it.")
        if suffix and self.full_context:
            suffix += " Their replies can be long, so let them print up to 10000 tokens."
        return super().context(key, state, reply, suffix=suffix)

    def fit_context(self, reply: dict[str, Any], frame: str, file: Path) -> str:
        if self.permission_note:
            frame += "\n\n" + self.permission_note  # AskInChat appends this after the pack.
        if self.full_context:
            def size(text: str) -> int:
                return len(text.encode("utf-8"))

            return claude_hook.fit_pack(reply, CONTEXT_BYTES - size(frame) + 2, file, size)
        try:
            return super().fit_context(reply, frame, file)
        except claude_hook.HookError as exc:
            raise claude_hook.HookError(
                f"{exc}. Repeat steps 2 to 4 of the RealityRode guide for Codex, trust the hooks again and start a new session") from exc

    def inherits(self, event: dict[str, Any]) -> bool:
        return False  # The harness reads this from Codex's own log.

    def title(self, event: dict[str, Any]) -> object:
        return None  # Nothing says whether the user or the app wrote a thread's name.

    def session_start(self, event: dict[str, Any]) -> dict[str, Any]:
        if event.get("source") != "compact":  # The user may have stopped trusting the hook since.
            for mark in self.root.glob(f"{claude_hook._identifier(event, 'session_id')}*/{EDIT_CHECK}"):  # Agents' too.
                mark.unlink(missing_ok=True)
        return super().session_start(event)

    def prompt(self, event: dict[str, Any]) -> dict[str, Any]:
        prompt = event.get("prompt")
        if not isinstance(prompt, str):
            return {}
        if not event.get("agent_id"):
            return super().prompt(event)
        # Codex can send a follow-up after SubagentStop without another
        # SubagentStart. Never interpret agent instructions as a parent prompt.
        if not prompt.strip() or prompt.lstrip().startswith(claude_hook._FINISHED_AGENT):
            return {}
        key, parent = claude_hook._actor(event), event["session_id"]
        with self.lock(parent), self.lock(key):
            draft = self.load(key)
            if not draft or draft.get("open") or not draft.get("turn"):
                return {}
            if not self._collaboration_admission(key, parent, resuming_child=draft):
                draft["open"] = True
                self.save(key, draft)
        return {}

    def policy(self, event: dict[str, Any]) -> dict[str, Any]:
        if decision := self._native_approval(event):
            return decision
        key = claude_hook._actor(event)
        folder = self.folder(key)
        if folder.is_dir():
            (folder / EDIT_CHECK).touch()  # Shows the doctor that this session's calls are checked.
        if event.get("tool_name") in _COLLABORATION_TOOLS:
            return self._collaboration_policy(event, key)
        command = str((event.get("tool_input") or {}).get("command") or "")
        if event.get("tool_name") == "Bash":
            patch = _SHELL_PATCH.fullmatch(command)
            if patch and f"\n{patch[2]}\n" not in f"\n{patch[3]}":
                event = {**event, "tool_name": "apply_patch", "tool_input": {"command": patch[3]}}
            elif re.search(r"apply_?patch", command) and "*** Begin Patch" in command:
                # Codex can report an edit as a shell call instead of a patch.
                reply = super().policy(event)
                if reply or not super().policy({**event, "tool_name": "apply_patch", "tool_input": {}}):
                    return reply
                return self.ask(event, self.load(claude_hook._actor(event)), (
                    "This form of a patch cannot be checked against assigned paths. "
                    "Send it as `apply_patch <<'EOF'` with nothing before or after it."))
        return super().policy(event)

    def _collaboration_policy(self, event: dict[str, Any], key: str) -> dict[str, Any]:
        # Only the host's tool name identifies a native control. Its payload may
        # be opaque. SubagentStart still admits the child under its own role.
        parent = event["session_id"] if event.get("agent_id") else None
        if denial := self._collaboration_admission(key, parent):
            return denial
        if parent and event["tool_name"] not in _CHILD_COLLABORATION_TOOLS:
            return claude_hook._decision("deny", "Use the parent chat to start or manage agents.")
        return {}

    def _collaboration_admission(self, key: str, parent: str | None, *,
                                 resuming_child: dict[str, Any] | None = None) -> dict[str, Any]:
        actors = [(key, parent)]
        if parent:
            actors.append((parent, None))
        inactive = "RealityRode requires an active session for native collaboration."
        originating_task = None
        for actor, expected_parent in actors:
            draft = resuming_child if expected_parent and resuming_child is not None else self.load(actor)
            if not draft or (self.folder(actor) / "ended").is_file():
                return claude_hook._decision("deny", inactive)
            if draft.get("parent") != expected_parent:
                return claude_hook._decision("deny", "This session belongs to another chat or agent.")
            if draft.get("local_workflow_pending"):
                return claude_hook._decision("deny", "Retry the interrupted workflow-start before doing other work.")
            limits = self.limits(actor, draft)
            role = limits.get("role_id")
            if not role or limits.get("completed") or limits.get("cancelled") or (
                    draft.get("own_role") not in (None, role) or claude_hook.refusal(limits.get("provider_preference"))):
                return claude_hook._decision("deny", inactive)
            if expected_parent:
                if not draft.get("open") and not resuming_child:
                    return claude_hook._decision("deny", inactive)
                originating_task = draft.get("parent_harness_session")
                continue
            # A parent follow-up sets prompted until the next record. A named
            # handoff also leaves the coordinator able to contact its worker.
            handoff = draft.get("handoff_source") or draft.get("worker")
            if not (draft.get("open") or draft.get("prompted") is True or handoff):
                return claude_hook._decision("deny", inactive)
            if parent and originating_task != draft["harness_session"]:
                return claude_hook._decision(
                    "deny", "Start a fresh worker from the current parent task to use native collaboration.")
        return {}

    def tool(self, event: dict[str, Any]) -> dict[str, Any]:
        reply = super().tool(event)
        if event.get("hook_event_name") == "PostToolUse":
            approval = self._native_approval(event, answered=True)
            if approval:
                return {**reply, **approval}
        return reply

    def watch(self, event: dict[str, Any], key: str) -> dict[str, Any]:
        self._acknowledge(event, key)
        return super().watch(event, key)

    def _acknowledge(self, event: dict[str, Any], key: str) -> None:
        """Codex starts no hook when an agent's conversation was compacted, so its log has to show that."""
        path = self._log(event) if event.get("agent_id") else None
        if path and (mark := _last_compaction(path)):
            with self.lock(key):
                if (state := self.load(key)) and state.get("compaction") != mark:
                    self.harness("watchdog", f"--session={state['harness_session']}", "--ack-reset", f"--repo={state['project']}")
                    self.new_warning(state, {"verdict": "ok"})
                    state.update(watched=0, compaction=mark)
                    self.save(key, state)

    def context_size(self, event: dict[str, Any], key: str, state: dict[str, Any]) -> int | None:
        path = self._log(event)
        return _last_size(path) if path else None

    @staticmethod
    def _log(event: dict[str, Any]) -> Path | None:
        thread = event.get("agent_id") or event["session_id"]
        path = Path(str(event.get("transcript_path") or ""))
        if thread not in path.name:  # An agent has its own log.
            path = next(usage.logs(thread), None)
        return path if path and path.is_file() else None

    def subagent_stop(self, event: dict[str, Any]) -> dict[str, Any]:
        self._acknowledge(event, claude_hook._actor(event))
        notice = self._measure(claude_hook._actor(event))
        return {**super().subagent_stop(event), **notice}

    def stop(self, event: dict[str, Any]) -> dict[str, Any]:
        self._remember_question(event)
        notice = self._measure(claude_hook._identifier(event, "session_id"))
        return {**super().stop(event), **notice}

    def _measure(self, key: str) -> dict[str, Any]:
        """Link this turn's token use to the session while Codex's log still shows the turn as running.

        The harness checks the size at the same time, so tell the user about a new warning.
        """
        with self.lock(key):
            if not (state := self.load(key)):
                return {}
            reply = self.harness("watchdog", f"--session={state['harness_session']}", "--telemetry-json={}",
                                 f"--repo={state['project']}")
            failed = reply.get("ok") is not True
            if failed:
                reply = {"verdict": "unknown", "reason": str(reply.get("error") or "it did not answer")}
            # Codex itself does not see this message. Leave the reason for the next check during the work.
            seen = {"told": sorted({*state.get("told", []), *state.get("told_user", [])})}
            new = self.new_warning(seen, reply)
            state.update(warned=seen["warned"], told_user=seen["told"])
            self.save(key, state)
        if not new:
            return {}
        if failed:
            return {"systemMessage": f"RealityRode could not check this session's size: {reply['reason']}."}
        advice = " Run /compact before more work." if reply["verdict"] == "reset_or_compact" and not state["parent"] else ""
        return {"systemMessage": f"RealityRode watchdog: {reply['reason']}.{advice}"}

    def targets(self, event: dict[str, Any]) -> list[str]:
        return self._paths(_POSSIBLE, event)

    @staticmethod
    def edited(event: dict[str, Any]) -> list[str]:
        """A patch can change several files. Its paths start at the folder of the call."""
        return Adapter._paths(_PATCHED, event)

    @staticmethod
    def _paths(pattern: re.Pattern[str], event: dict[str, Any]) -> list[str]:
        if event.get("tool_name") != "apply_patch":
            return []
        folder = Path(str(event.get("call_folder") or "."))
        return [str(folder / path) for path in pattern.findall(str((event.get("tool_input") or {}).get("command") or ""))]


def _tail(path: Path) -> list[bytes]:
    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, os.SEEK_END) - LOG_TAIL))
        return stream.read().splitlines()


def _last_compaction(path: Path) -> str | None:
    """Return the time of the last compaction near the end of Codex's log."""
    for line in reversed(_tail(path)):
        if b'"compacted"' in line:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get("type") == "compacted":
                return str(item.get("timestamp"))
    return None


def _last_size(path: Path) -> int | None:
    """Read the end of Codex's log. A size from before a compaction no longer counts."""
    for line in reversed(_tail(path)):
        if b'"token_count"' not in line and b'"compacted"' not in line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue  # The first line can be cut, and Codex may still be writing the last one.
        if item.get("type") == "compacted":
            return None
        payload = item.get("payload") or {}
        if item.get("type") == "event_msg" and payload.get("type") == "token_count":
            size = ((payload.get("info") or {}).get("last_token_usage") or {}).get("input_tokens")
            if type(size) is int and size > 0:
                return size
    return None


def main(argv: list[str] | None = None, launcher: list[str] | None = None) -> int:
    for name in ("CLAUDE_PROJECT_DIR", "AI_AGENT"):  # Set if Claude Code started Codex.
        os.environ.pop(name, None)
    return claude_hook.main(argv, launcher, Adapter)


if __name__ == "__main__":
    sys.exit(main())
