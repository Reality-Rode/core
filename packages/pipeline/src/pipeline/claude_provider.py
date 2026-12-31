"""Run one managed step with the operator's own installed Claude Code.

Every turn starts a new session in an empty folder with tools, settings files, project
instructions, MCP servers and messages from other sessions off. The session stays open, so
it is asked what it loaded before it gets any text. Only the reviewed version is accepted,
because the check relies on reports that another version could change.

Claude returns a structured result and nothing else. The controller applies patches, and
the host makes the independent checks.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

from .codex_provider import validate_managed_turn_inputs
from .managed_providers import CLAUDE, live_provider
from .studio_providers import claude_cli
from .workflow_spec import WorkflowContractError

VERSION = "2.1.358"
# An alias such as "opus" can mean another model tomorrow.
MODELS = tuple(model for model in claude_cli.MODELS if model not in claude_cli.ALIASES)
SETTINGS = {"crossSessionInbound": "refuse"}
_LAUNCH = (
    *CLAUDE.approved_arguments, "--output-format", "stream-json", "--verbose", "--include-hook-events",
    "--setting-sources", "", "--tools", "", "--strict-mcp-config", "--safe-mode", "--disable-slash-commands",
    "--no-session-persistence", "--settings", json.dumps(SETTINGS), "--max-turns", str(claude_cli.MAX_TURNS),
)
_ASK_SECONDS = 30  # A busy computer can need longer than Studio allows for the sign-in question.
_MAX_LINE = 4 * 1024 * 1024
_REPLY_BLOCKS = {"text", "thinking", "redacted_thinking"}


@contextmanager
def _empty_folder() -> Iterator[Path]:
    """Claude Code tells the model its working folder. Prefer one without the user's name."""
    shared = os.environ.get("PROGRAMDATA") if os.name == "nt" else None
    # Older versions of Python cannot make a private folder on Windows.
    if shared and Path(shared).is_absolute() and sys.version_info >= (3, 12, 4):
        folder = Path(shared, f"rr-{uuid4().hex}")
        try:
            folder.mkdir(mode=0o700)
        except OSError:
            pass  # Locked down. tempfile would retry there for a very long time.
        else:
            try:
                yield folder
            finally:
                shutil.rmtree(folder, ignore_errors=True)
            return
    with tempfile.TemporaryDirectory(prefix="rr-", ignore_cleanup_errors=True) as folder:
        yield Path(folder)


class _Session:
    """One open session. A timer ends it at the deadline, which also ends a blocked read or write."""

    def __init__(self, command: list[str], folder: Path, environment: dict[str, str], seconds: float):
        self.events: list[dict] = []
        self._size = 0
        self._late = self._closed = False
        self._running = claude_cli._Process(command, folder, environment)
        self._timer = threading.Timer(seconds, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def _expire(self) -> None:
        self._late = True
        self._running.cancel()

    def cancel(self) -> None:
        """Stop the program from any thread. The thread running the step then cleans up."""
        self._closed = True
        self._running.cancel()

    def close(self) -> None:
        self._timer.cancel()
        self._running.end()

    def _lost(self) -> ValueError:
        return ValueError(
            "REFUSE_TIMEOUT" if self._late else "REFUSE_CANCELLED" if self._closed else "REFUSE_CONNECTION_LOST")

    def send(self, message: dict) -> None:
        try:
            self._running._process.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
            self._running._process.stdin.flush()
        except (OSError, ValueError):
            raise self._lost() from None

    def until(self, wanted: Callable[[dict], bool]) -> dict:
        while True:
            try:
                line = self._running._process.stdout.readline(_MAX_LINE)
            except (OSError, ValueError):
                raise self._lost() from None
            if self._late or self._closed or not line:
                raise self._lost()
            self._size += len(line)
            if self._size > claude_cli._MAX_OUTPUT or not line.endswith(b"\n"):
                raise ValueError("REFUSE_RESPONSE_SIZE")
            if not line.strip():
                continue
            event = claude_cli._object(line)
            # The program may ask the host to approve a tool or run a hook. Neither is allowed.
            if event.get("type") == "control_request" or str(event.get("subtype", "")).startswith("hook_"):
                raise ValueError("REFUSE_TOOL_ISOLATION")
            self.events.append(event)
            if wanted(event):
                return event

    def ask(self, subtype: str, **details: object) -> dict:
        self.send({"type": "control_request", "request_id": subtype, "request": {"subtype": subtype, **details}})

        def answered(event: dict) -> bool:
            reply = event.get("response")
            return (event.get("type") == "control_response" and isinstance(reply, dict)
                    and reply.get("request_id") == subtype)

        reply = self.until(answered)["response"]
        if reply.get("subtype") != "success" or not isinstance(reply.get("response"), dict):
            raise ValueError("REFUSE_TOOL_ISOLATION")
        return reply["response"]


def _inspect(session: _Session) -> str:
    """Refuse unless nothing extra is loaded. Return a digest of the account in use."""
    start = session.ask("initialize")
    if start.get("claude_code_version") != VERSION:
        raise ValueError("REFUSE_CLI_VERSION")
    account = start.get("account")
    if not isinstance(account, dict) or account.get("apiProvider") != "firstParty":
        raise ValueError("REFUSE_AUTH_POLICY")
    # Any other detail level sends the instructions away to have their tokens counted.
    context = session.ask("get_context_usage", detail="summary")
    servers = session.ask("mcp_status")
    sources = session.ask("get_settings").get("sources")
    if (
        any(context.get(name) != [] for name in ("memoryFiles", "mcpTools", "agents"))
        or servers.get("mcpServers") != []
    ):
        raise ValueError("REFUSE_TOOL_ISOLATION")
    if not isinstance(sources, list) or [
        (item.get("source"), item.get("settings")) if isinstance(item, dict) else None for item in sources
    ] != [("flagSettings", SETTINGS)]:
        # Company settings appear here too, and can add hooks or a gateway.
        raise ValueError("REFUSE_MANAGED_SETTINGS")
    return hashlib.sha256(json.dumps(account, sort_keys=True).encode()).hexdigest()


def _check_blocks(events: list[dict]) -> None:
    """Accept text and the structured result only. A call to any other tool is refused."""
    for event in events:
        if event.get("type") != "assistant":
            continue
        message = event.get("message")
        blocks = message.get("content") if isinstance(message, dict) else None
        if event.get("parent_tool_use_id") is not None or not isinstance(blocks, list) or not all(
            isinstance(block, dict) and (
                block.get("type") in _REPLY_BLOCKS
                or block.get("type") == "tool_use" and block.get("name") == "StructuredOutput"
            ) for block in blocks
        ):
            raise ValueError("REFUSE_TOOL_ISOLATION")


def _content(task: str, images: tuple[bytes, ...]) -> list[dict]:
    return [{"type": "text", "text": task}, *(
        {"type": "image", "source": {
            "type": "base64", "media_type": "image/png", "data": base64.b64encode(image).decode("ascii")}}
        for image in images
    )]


class ClaudeProvider:
    """A connection for one step. It must pass a synthetic check before it takes real text."""

    def __init__(
        self, binding: Mapping[str, object], *, find: Callable[[], Path | None] | None = None,
        environment: Callable[[], dict[str, str]] = claude_cli._environment,
    ):
        if live_provider(binding) is not CLAUDE:
            raise WorkflowContractError("REFUSE_PROVIDER")
        self._model = binding["requested_model"]
        self._environment = environment
        self._cli = claude_cli.ClaudeCli(find=find, environment=environment, ask_seconds=_ASK_SECONDS)
        self._lock = threading.Lock()
        self._ended = False
        self._session: _Session | None = None
        self._revision = self._account = None

    def __enter__(self) -> ClaudeProvider:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """End the connection for good, from any thread and at any point in a step."""
        with self._lock:
            self._ended = True
            self._revision = self._account = None
            session = self._session
        if session is not None:
            session.cancel()

    def _require_open(self) -> None:
        if self._ended:
            raise ValueError("REFUSE_CANCELLED")

    def _exact_version(self) -> bool:
        return next(iter(self._cli._versions.values())) == tuple(map(int, VERSION.split(".")))

    def _state(self) -> dict:
        found = self._cli.status()
        refusal = found["refusal"]
        if refusal is None and not self._exact_version():
            refusal = "REFUSE_CLI_VERSION"
        if refusal is None and self._model not in MODELS:
            refusal = "REFUSE_MODEL"
        return {"states": {
            **found["states"], "model_available": refusal is None, "probe": "unverified", "execution_permitted": False,
        }, "refusal": refusal}

    def status(self) -> dict:
        report = self._state()
        if report["refusal"] is None and self._revision is not None:
            if self._revision == self._cli.revision:
                report["states"].update(probe="passed", execution_permitted=True)
            else:
                report["refusal"] = "REFUSE_ACCOUNT_CHANGED"
        return report

    def probe(self, *, synthetic_input: str, timeout_seconds: int) -> dict:
        """Run the whole path once with a synthetic value, on this computer and account."""
        if not isinstance(synthetic_input, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", synthetic_input):
            raise WorkflowContractError("REFUSE_PROBE_INPUT")
        deadline = time.monotonic() + timeout_seconds
        with self._lock:
            self._revision = self._account = None
        report = self._state()
        if report["refusal"] is not None:
            return report
        revision = self._cli.revision
        schema = {"type": "object", "properties": {"echo": {"type": "string"}}, "required": ["echo"],
                  "additionalProperties": False}
        try:
            result, _, account = self._turn(
                "Echo the supplied synthetic value in the requested JSON object.",
                f"Return a JSON object with the single field echo and the exact string {synthetic_input}.",
                schema, revision, deadline,
            )
            if result != {"echo": synthetic_input}:
                raise ValueError("REFUSE_RESULT")
            with self._lock:
                self._require_open()
                self._revision, self._account = revision, account
        except ValueError as exc:
            report["states"]["probe"] = "failed"
            return {**report, "refusal": str(exc)}
        report["states"].update(probe="passed", execution_permitted=True)
        return report

    def run_turn(
        self, *, role_pack: str, task_input: str, output_schema: dict,
        validate_result: Callable[[Mapping[str, object]], dict], timeout_seconds: int,
        images: tuple[bytes, ...] = (), before_send: Callable[[], None] | None = None,
    ) -> dict:
        validate_managed_turn_inputs(
            role_pack=role_pack, task_input=task_input, output_schema=output_schema, images=images)
        with self._lock:
            revision, account = self._revision, self._account
        if revision is None:
            raise WorkflowContractError("REFUSE_PROVIDER")
        try:
            result, usage, _ = self._turn(
                role_pack, task_input, output_schema, revision, time.monotonic() + timeout_seconds,
                account=account, images=images, before_send=before_send,
            )
            try:
                validated = validate_result(result)
            except ValueError:
                raise ValueError("REFUSE_RESULT") from None
            if not isinstance(validated, dict):
                raise ValueError("REFUSE_RESULT")
            return {"result": validated, "usage": usage}
        except WorkflowContractError:
            self.close()
            raise
        except ValueError as exc:
            self.close()
            raise WorkflowContractError(str(exc)) from None

    def _turn(
        self, instructions: str, task: str, schema: dict, revision: str, deadline: float, *,
        account: str | None = None, images: tuple[bytes, ...] = (), before_send: Callable[[], None] | None = None,
    ) -> tuple[dict, dict, str]:
        def check() -> Path:
            # Keep to the deadline, but do not lose a finished step to a slow moment.
            self._cli.ask_seconds = max(10, min(_ASK_SECONDS, deadline - time.monotonic()))
            executable = self._cli._check(revision)
            if not self._exact_version():
                raise ValueError("REFUSE_CLI_VERSION")
            self._require_open()
            return executable

        executable = check()
        with ExitStack() as stack:
            try:
                private = stack.enter_context(
                    tempfile.TemporaryDirectory(prefix="rr-claude-", ignore_cleanup_errors=True))
                empty = stack.enter_context(_empty_folder())
                pack = Path(private, "instructions.txt")
                pack.write_text(instructions, encoding="utf-8", newline="\n")
                command = [str(executable), *_LAUNCH, "--model", self._model, "--system-prompt-file", str(pack),
                           "--json-schema", json.dumps(schema, separators=(",", ":"))]
                if len(subprocess.list2cmdline(command)) > claude_cli._MAX_COMMAND:
                    raise ValueError("REFUSE_TURN_INPUT")
                session = _Session(command, empty, self._environment(), max(deadline - time.monotonic(), 0.1))
            except OSError:
                raise ValueError("REFUSE_LAUNCH") from None
            try:
                with self._lock:
                    self._require_open()
                    self._session = session
                current = _inspect(session)
                # The program has read it. A forced stop from here on leaves no instructions behind.
                pack.unlink(missing_ok=True)
                if account is not None and current != account:
                    raise ValueError("REFUSE_ACCOUNT_CHANGED")
                if before_send is not None:
                    before_send()
                self._require_open()
                session.send({"type": "user", "message": {"role": "user", "content": _content(task, images)}})
                session.until(lambda event: event.get("type") == "result")
            finally:
                with self._lock:
                    self._session = None
                session.close()
        claude_cli._check_isolation(
            session.events, self._cli._billing, direct="ANTHROPIC_BASE_URL" not in self._environment())
        _check_blocks(session.events)
        reply = claude_cli._reply(session.events, self._model)
        # Release nothing if the account changed while the step was running.
        check()
        return reply["structured_output"], claude_cli._usage(reply), current
