"""Token use of Claude Code sessions, from its telemetry or a `claude -p` result, and of OpenCode and Grok Build sessions.

Claude Code can send one event per model request to a local receiver. Only the counts, model,
session, agent and time are kept. Everything else in the telemetry, such as the account's email
address, is dropped before anything is saved. Transcripts are never read. RealityRode's OpenCode
plugin passes the counts of each reply, and Grok Build saves those of each turn in a file of its own.
Both are kept in the same form in other folders.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Iterable

SOURCE = "claude-code"
OPENCODE = "opencode"
GROK = "grok-build"
_FOLDERS = {SOURCE: "claude-usage", OPENCODE: "opencode-usage", GROK: "grok-usage"}
PORT = 4319
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,119}")
_MAX_COUNT = 1_000_000_000
_TAIL = 256 * 1024
# Requests with these sources carry the main conversation. Others, such as titles, have their own small context.
_CONVERSATION = ("repl_main_thread", "sdk")


def source(session: str) -> str:
    """Return the application of a session. OpenCode's IDs start with `ses_`, and the others are UUIDs."""
    return OPENCODE if session.startswith("ses_") else GROK if session.startswith("grok_") else SOURCE


def grok_session(session: str) -> str:
    """Return the name that Grok Build's session has here, because its own looks like one of Claude Code."""
    return f"grok_{session}"


def folder(data: Path, application: str = SOURCE) -> Path:
    return Path(data) / _FOLDERS[application]


def meter_id(session: str, agent: str | None) -> str:
    return f"{session}/{agent}" if agent else session


# Convert and save

def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not 0 <= int(value) <= _MAX_COUNT:
        raise ValueError("A token count is missing or not valid")
    return int(value)


def _model(value: Any) -> str:
    # Claude Code adds "[1m]" for a long context window, which has no separate price.
    name = re.sub(r"\[[^\]]*\]$", "", str(value or ""))
    if not _MODEL.fullmatch(name):
        raise ValueError("The model name is not valid")
    return name


def _usage(plain: Any, read: Any, write: Any, write_5m: Any, write_1h: Any, output: Any) -> dict[str, int]:
    """Claude reports cached tokens beside the input. The harness counts them as part of it."""
    plain, read, write, output = map(_count, (plain, read, write, output))
    return {"input": plain + read + write, "cached": read, "cache_write": write, "cache_write_5m": _count(write_5m or 0),
            "cache_write_1h": _count(write_1h or 0), "output": output}


def _provider(value: Any) -> str:
    # Other providers have their own prices, so they must not match Anthropic's.
    return "anthropic" if value == "firstParty" else str(value or "unknown")[:40]


def _attributes(record: dict[str, Any]) -> dict[str, Any]:
    return {item["key"]: next(iter(item["value"].values()), None) for item in record.get("attributes") or []}


def _request(found: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    session, agent = found.get("session.id"), found.get("agent_id")
    if not _ID.fullmatch(str(session)) or agent is not None and not _ID.fullmatch(str(agent)):
        raise ValueError("The session is missing or not valid")
    time = datetime.fromisoformat(found["event.timestamp"])
    if time.tzinfo is None or not 2000 <= time.year <= 2100:
        raise ValueError("The time is not valid")
    # Some agents have no ID, such as teammates. Their context is not the main conversation's.
    source = str(found.get("query_source") or "")
    return session, {
        "at": time.timestamp(), "sequence": _count(found.get("event.sequence")),
        "agent": agent, "conversation": source.startswith("agent:" if agent else _CONVERSATION),
        "model": _model(found.get("canonical_model") or found.get("model")), "provider": _provider(found.get("anthropic.provider")),
        "fast": found.get("speed") == "fast",
        **_usage(found.get("input_tokens"), found.get("cache_read_tokens"), found.get("cache_creation_tokens"),
                 found.get("cache_creation_5m_tokens"), found.get("cache_creation_1h_tokens"), found.get("output_tokens")),
    }


def save_events(data: Path, body: Any) -> tuple[int, int]:
    """Save the requests in one OTLP logs message. Return how many were saved and refused."""
    lines, refused = defaultdict(list), 0
    for resource in body["resourceLogs"]:
        for scope in resource["scopeLogs"]:
            for record in scope["logRecords"]:
                try:
                    found = _attributes(record)
                    if found.get("event.name") != "api_request":
                        continue
                    session, request = _request(found)
                except (AttributeError, KeyError, TypeError, ValueError):
                    refused += 1
                    continue
                lines[session].append(json.dumps(request, separators=(",", ":")) + "\n")
    folder(data).mkdir(parents=True, exist_ok=True)
    for session, saved in lines.items():
        _append(folder(data) / f"{session}.jsonl", saved)
    return sum(map(len, lines.values())), refused


def _append(path: Path, lines: list[str]) -> None:
    with path.open("ab+") as file:
        if file.tell():
            file.seek(-1, 2)
            if file.read(1) != b"\n":
                file.write(b"\n")  # A crash cut off the last line. Keep this one apart.
        file.write("".join(lines).encode())


def save_replies(data: Path, session: str, agent: str | None, replies: Iterable[dict[str, Any]]) -> None:
    """Save OpenCode's counts for finished replies. One without counts stays unknown and is left out.

    The caller holds a lock, because the session and its agents share a file.
    """
    lines = []
    for reply in replies:
        try:
            tokens, cache = reply["tokens"], reply["tokens"]["cache"]
            # OpenCode reports cached tokens beside the input, and reasoning beside the output.
            thought = _count(tokens["reasoning"])
            counts = _usage(tokens["input"], cache["read"], cache["write"], 0, 0, _count(tokens["output"]) + thought)
            # Its model names have no fixed form, as in `@cf/meta/llama`.
            model = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", str(reply["model"]))[:120]
            if not model or not counts["input"] + counts["output"]:
                continue
            lines.append(json.dumps({
                "at": reply["at"] / 1000, "sequence": int(hashlib.sha256(reply["id"].encode()).hexdigest()[:12], 16),
                "agent": agent, "conversation": not reply.get("summary"), "model": model,
                "provider": str(reply["provider"])[:40], "fast": False, **counts, "reasoning": thought,
            }, separators=(",", ":")) + "\n")
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    if lines:
        folder(data, OPENCODE).mkdir(parents=True, exist_ok=True)
        _append(folder(data, OPENCODE) / f"{session}.jsonl", lines)


def save_turns(data: Path, session: str, own: Any, agents: dict[str, Any]) -> None:
    """Save Grok Build's counts for the finished turns of a session and its agents.

    `own` and each agent's value are what Grok Build keeps in `usage.json`. The session's turn also counts the agents
    that finished during it, so their use is taken out of it. The caller holds a lock.
    """
    name = grok_session(session)
    saved = {(item["at"], item["sequence"]): item for item in requests(data, name)}
    used = {key: item for key, item in saved.items() if item["agent"]}  # An agent's file can be gone or half written by now.
    used.update({(item["at"], item["sequence"]): item for agent in agents for item in _turns(agents[agent], agent)})
    turns, found, seen = _turns(own, None), [], set()
    # The IDs start with the time. A resumed agent also has the turns of the earlier one. What is saved stays where it is.
    for item in sorted(used.values(), key=lambda item: ((item["at"], item["sequence"]) not in saved, item["agent"], item["at"])):
        if (key := (item["at"], item["model"])) in seen:
            continue
        seen.add(key)
        end = min((turn["at"] for turn in turns if turn["at"] >= item["at"]), default=None)
        if end is not None:
            holder = next((turn for turn in turns if (turn["at"], turn["model"]) == (end, item["model"])), None)
            if not holder or any(holder[name] < item[name] for name in _COUNTS):
                continue  # It can't be told apart, so it stays in the session's turn.
            holder.update({name: holder[name] - item[name] for name in _COUNTS})
        found.append(item)
    lines = [json.dumps(item, separators=(",", ":")) + "\n" for item in [*turns, *found]
             if (known := saved.get((item["at"], item["sequence"]))) != item and (known or item["calls"])]
    if lines:
        folder(data, GROK).mkdir(parents=True, exist_ok=True)
        _append(folder(data, GROK) / f"{name}.jsonl", lines)


_COUNTS = ("input", "cached", "cache_write", "output", "reasoning", "calls")


def _turns(value: Any, agent: str | None) -> list[dict[str, Any]]:
    """Return one item for each turn and model. A turn has several requests, so its input is not the size of the conversation."""
    found = []
    turns = value.get("turns") if isinstance(value, dict) else None
    for turn in turns if isinstance(turns, list) else []:
        try:
            # Python reads at most six digits of a second.
            at = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", turn["endedAt"])).timestamp()
            models = turn["modelUsage"].items()
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        for model, used in models:
            try:
                counts = _usage(0, 0, used.get("cacheCreationTokens") or 0, 0, 0, used["outputTokens"])
                name = model if _MODEL.fullmatch(model) else "unknown"
                found.append({
                    "at": at, "sequence": int(hashlib.sha256(f"{agent}/{model}".encode()).hexdigest()[:12], 16), "agent": agent,
                    "conversation": False, "model": name, "provider": "xai" if name.startswith("grok") else "unknown", "fast": False,
                    **counts, "input": _count(used["inputTokens"]), "cached": _count(used.get("cachedReadTokens") or 0),
                    "reasoning": _count(used.get("reasoningTokens") or 0), "calls": _count(used["modelCalls"])})
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
    return found


def save_result(data: Path, result: Any) -> str:
    """Save the totals of a `claude -p` run. A resumed session reports its whole total again, so the last one counts."""
    from .usage import atomic

    if not isinstance(result, dict) or result.get("type") != "result" or not _ID.fullmatch(str(result.get("session_id"))):
        raise ValueError("The input is not a Claude Code result")
    models = result.get("modelUsage")
    if not isinstance(models, dict) or not models:
        raise ValueError("The result has no token use")
    saved = [{
        "model": _model(used.get("canonicalModel") or name), "provider": _provider(used.get("provider", "firstParty")),
        # The result does not say whether fast mode was on for each model.
        "fast": (result.get("usage") or {}).get("speed") == "fast",
        **_usage(used.get("inputTokens"), used.get("cacheReadInputTokens"), used.get("cacheCreationInputTokens"),
                 used.get("cacheCreationEphemeral5mInputTokens"), used.get("cacheCreationEphemeral1hInputTokens"),
                 used.get("outputTokens")),
    } for name, used in models.items()]
    atomic(folder(data) / f"{result['session_id']}.result.json", {"at": datetime.now(timezone.utc).timestamp(), "models": saved})
    return result["session_id"]


# Read

def requests(data: Path, session: str, *, tail: int = 0) -> list[dict[str, Any]]:
    """Return each saved request once, oldest first. The exporter can send the same event again.

    With `tail`, read only that many bytes from the end.
    """
    try:
        with (folder(data, source(session)) / f"{session}.jsonl").open("rb") as file:
            if tail:
                file.seek(max(0, file.seek(0, 2) - tail))
            lines = file.read().splitlines()
    except OSError:
        return []
    found = {}
    for line in lines:
        try:
            item = json.loads(line)
            found[(item["at"], item["sequence"])] = item
        except (KeyError, TypeError, ValueError):
            continue  # The last line may be half written, and a tail can start inside a line.
    return [found[key] for key in sorted(found)]


def context_tokens(data: Path, session: str, agent: str | None, after: float = 0) -> int | None:
    """Return the size of the latest request, which is what the conversation holds now.

    `after` is the last compaction. Requests before it say nothing about the size now.
    """
    return next((item["input"] for item in reversed(requests(data, session, tail=_TAIL))
                 if item["agent"] == agent and item["conversation"] and item["at"] > after), None)


def bind(state: dict[str, Any], data: Path) -> dict[str, Any] | None:
    """Return the meter for a session that the hook of Claude Code, OpenCode or Grok Build admitted."""
    owner = state.get("claude_usage")
    if not owner:
        return None
    measured = any(item["agent"] == owner["agent"] and item["at"] >= owner["since"] for item in requests(data, owner["session"]))
    application = source(owner["session"])
    measured = measured or (folder(data, application) / f"{owner['session']}.result.json").is_file()
    return {"source": application, "id": meter_id(owner["session"], owner["agent"])} if measured else {"source": "unavailable", "id": None}


def _result(data: Path, session: str) -> dict[str, Any] | None:
    try:
        saved = json.loads((folder(data, source(session)) / f"{session}.result.json").read_text(encoding="utf-8"))
        return saved if saved["models"] and saved["at"] else None
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _total(items: Iterable[dict[str, Any]]) -> int:
    return sum(item["input"] + item["output"] for item in items)


def _group(items: Iterable[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group requests that have the same prices."""
    groups = defaultdict(list)
    for item in items:
        groups[(item["model"], item["provider"], item["fast"])].append(item)
    return list(groups.values())


def _row(ident: str, items: list[dict[str, Any]], names: list[str], at: float, status: str, calls: int | None) -> dict[str, Any]:
    total = {name: sum(item[name] for item in items)
             for name in ("input", "cached", "cache_write", "cache_write_5m", "cache_write_1h", "output")}
    first = items[0]
    # Claude Code does not report reasoning tokens for each request, so they stay unknown.
    thought = sum(item["reasoning"] for item in items) if all("reasoning" in item for item in items) else None
    return {
        "id": f"{source(ident)}:{ident}:{first['provider']}:{first['model']}" + (":fast" if first["fast"] else ""), "stage": "direct", "sessions": names,
        "model": first["model"], "provider": first["provider"], "tier": "fast" if first["fast"] else None,
        "created": datetime.fromtimestamp(at, timezone.utc).isoformat(), "calls": calls, "status": status,
        # Some models cost more for a long prompt. A result does not say how long each one was.
        "longest_prompt": max(item["input"] for item in items) if calls == len(items) else None,
        "usage": {**total, "uncached": total["input"] - total["cached"], "reasoning": thought, "other_output": total["output"] - (thought or 0),
                  "total": total["input"] + total["output"]},
    }


def rows(tasks: list[dict[str, Any]], folders: Iterable[Path]) -> list[dict[str, Any]]:
    """Return one ledger row per task and model.

    A task has a name, the Claude session and agent, its start and whether it is recorded. Each request belongs to one
    task, so a subagent's use is in its own row and once in the workflow's total.
    """
    folders, output = list(folders), []
    by_session = defaultdict(list)
    for task in sorted(tasks, key=lambda item: (item["since"], item["agent"] or "")):
        by_session[task["session"]].append(task)
    for session, group in by_session.items():
        measured = {(item["at"], item["sequence"]): item for data in folders for item in requests(data, session)}
        result = max(filter(None, (_result(data, session) for data in folders)), key=lambda item: item["at"], default=None)
        if result and _total(result["models"]) > _total(item for item in measured.values() if item["at"] <= result["at"]):
            # The receiver missed requests. The result is complete, but cannot tell tasks and subagents apart.
            # Requests after it come on top.
            names = [task["name"] for task in group]
            output.extend(_row(f"{session}:result", items, names, result["at"], "final", None) for items in _group(result["models"]))
            measured = {key: item for key, item in measured.items() if item["at"] > result["at"]}
        parts = defaultdict(list)
        for key in sorted(measured):
            item = measured[key]
            if source(session) == GROK and item["at"] < group[0]["since"]:
                continue  # A fork also has the turns of the chat it came from.
            # A subagent that was not admitted counts toward the main session.
            owners = [task for task in group if task["agent"] == item["agent"]] or [task for task in group if not task["agent"]]
            if owners:
                owner = next((task for task in reversed(owners) if task["since"] <= item["at"]), owners[0])
                parts[(owner["name"], owner["done"])].append(item)
        for (name, done), items in parts.items():
            output.extend(_row(name, same, [name], same[0]["at"], "final" if done else "live",
                               sum(item.get("calls", 1) for item in same)) for same in _group(items))
    return output


# Commands

def settings(port: int = PORT) -> dict[str, str]:
    """Return the variables that make Claude Code report token use without any content."""
    return {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_LOGS_EXPORTER": "otlp", "OTEL_METRICS_EXPORTER": "none",
        "OTEL_EXPORTER_OTLP_LOGS_PROTOCOL": "http/json", "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": f"http://127.0.0.1:{port}/v1/logs",
        "OTEL_LOGS_EXPORT_INTERVAL": "1000", "OTEL_LOG_USER_PROMPTS": "0", "OTEL_LOG_ASSISTANT_RESPONSES": "0",
        "OTEL_LOG_TOOL_DETAILS": "0", "OTEL_LOG_TOOL_CONTENT": "0", "OTEL_LOG_RAW_API_BODIES": "0",
    }


def _last_result(text: str) -> Any:
    """Read `--output-format json` or the last result of `stream-json`."""
    try:
        value = json.loads(text)
        items = value if isinstance(value, list) else [value]
    except ValueError:
        items = [json.loads(line) for line in text.splitlines() if line.strip()]
    return next((item for item in reversed(items) if isinstance(item, dict) and item.get("type") == "result"), None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.claude_usage", description="Measure Claude Code's token use")
    parser.add_argument("--org", default="default")
    parser.add_argument("--data-dir", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    receive = commands.add_parser("receive", help="Receive telemetry on this computer until stopped")
    show = commands.add_parser("settings", help="Print the variables for your personal Claude Code settings")
    for command in (receive, show):
        command.add_argument("--port", type=int, default=PORT)
    commands.add_parser("result", help="Save the JSON result of `claude -p` from stdin")
    args = parser.parse_args(argv)
    if args.command == "settings":
        print(json.dumps({"env": settings(args.port)}, indent=2))
        return 0
    try:
        def find() -> Path:
            from .org_context import resolve_org
            from .org_resolver import find_code_root

            return resolve_org(find_code_root(), args.org).data_dir

        data = args.data_dir.absolute() if args.data_dir else find()
        if args.command == "result":
            print(f"Saved the token use of session {save_result(data, _last_result(sys.stdin.buffer.read().decode('utf-8-sig')))}.")
            return 0
        from .claude_receiver import Receiver

        with Receiver(data, args.port, None if args.data_dir else find) as server:
            print(f"Receiving Claude Code token use on 127.0.0.1:{server.server_port}. Press Ctrl+C to stop.", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as exc:
        print(f"RealityRode: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
