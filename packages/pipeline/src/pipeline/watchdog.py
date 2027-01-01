"""Deterministic, privacy-preserving context and token-runaway watchdog."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .redaction import redact_text

MAX_EVENTS = 20
MAX_PAYLOAD_BYTES = 4096
JUMP_WARN = 50_000
UNKNOWN = "unknown"
SEVERITY = {"ok": 0, "warn": 1, "reset_or_compact": 2}
DEFAULT_CONFIG: dict[str, Any] = {
    "role": "role-monitor",
    "cadence_turns": 5,
    "token_warn": 100_000,
    "token_limit": 150_000,
}
EDIT_TOOLS = {
    "edit", "write", "edit-code", "edit_file", "write_file", "apply_patch",
    "str_replace", "strreplace", "multiedit", "multi_edit", "patch", "search_replace",
    "notebookedit",
}
CHECK_TOOLS = {
    "check", "checks", "test", "tests", "pytest", "run_tests", "run-tests",
    "lint", "verify", "typecheck", "ci", "ci_gate",
}
_HEX = re.compile(r"^[0-9a-fA-F]{64}$")


def normalize_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if config is None:
        return cfg
    if not isinstance(config, dict):
        raise ValueError("watchdog config must be a mapping")
    unknown = set(config) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError("watchdog config contains unknown fields")
    cfg.update(config)
    if not isinstance(cfg["role"], str) or not cfg["role"].strip():
        raise ValueError("watchdog role must be a non-empty string")
    for key in ("cadence_turns", "token_warn", "token_limit"):
        if type(cfg[key]) is not int:
            raise ValueError(f"watchdog {key} must be an integer")
    if not 5 <= cfg["cadence_turns"] <= 10:
        raise ValueError("watchdog cadence_turns must be between 5 and 10")
    if cfg["token_warn"] <= 0:
        raise ValueError("watchdog token_warn must be > 0")
    if cfg["token_limit"] < cfg["token_warn"]:
        raise ValueError("watchdog token_limit must be >= token_warn")
    return cfg


def parse_telemetry(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError("telemetry must be valid JSON") from None
    if not isinstance(value, dict):
        raise ValueError("telemetry must be a JSON object")
    return dict(value)


def normalize_tokens(value: Any) -> int | str:
    if value is None or value == UNKNOWN:
        return UNKNOWN
    if type(value) is not int or value < 0:
        raise ValueError("context tokens must be a non-negative integer or unknown")
    return value if value > 0 else UNKNOWN


def _digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _content_hash(value: Any) -> str:
    if isinstance(value, str) and _HEX.match(value):
        return value.lower()
    return _digest(value)


def _safe(value: Any, limit: int = 240) -> str:
    return redact_text(str(value))[:limit]


def _count(value: Any, name: str, default: int = 0) -> int:
    if value is None:
        return default
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _exit_code(event: dict[str, Any]) -> int | None:
    code = event.get("exit_code")
    if code is None:
        return None
    if type(code) is not int:
        raise ValueError("exit_code must be an integer")
    return code


def _initial() -> dict[str, Any]:
    return {
        "events": [],
        "turns": 0,
        "context_tokens": UNKNOWN,
        "last_known_tokens": UNKNOWN,
        "repeat": {"key": None, "count": 0},
        "files": {},
        "verdict": "ok",
        "reason": "within limits",
        "reset_required": False,
        "last_alert": None,
        "pending_invoke": False,
        "invoke_role_monitor": False,
    }


def _ensure(state: dict[str, Any]) -> dict[str, Any]:
    wd = state.get("watchdog")
    if not isinstance(wd, dict):
        wd = _initial()
        state["watchdog"] = wd
    else:
        for key, value in _initial().items():
            wd.setdefault(key, value)
    return wd


def _codex_forked(first_line: bytes) -> bool | str:
    """Tell whether a Codex log's own metadata says it began with another session's history.

    Codex sets forked_from_id on every session that starts from a copy, sub-agents
    included. A sub-agent source or a parent_thread_id only says who started it.
    """
    try:
        record = json.loads(first_line)
    except ValueError:
        return UNKNOWN
    meta = record.get("payload") if isinstance(record, dict) and record.get("type") == "session_meta" else None
    if not isinstance(meta, dict) or not meta.get("id"):
        return UNKNOWN
    origin = meta.get("forked_from_id")
    if origin is None:
        return False
    return True if isinstance(origin, str) and origin else UNKNOWN


def meter_telemetry(state: dict[str, Any], data_dir: Path | None = None) -> dict[str, Any]:
    """Read the bound usage meter without writing caches; return only numeric metadata."""
    from . import claude_usage, usage

    meter = state.get("meter") or {}
    source = meter.get("source")
    ident = meter.get("id")
    owner = state.get("claude_usage") or {}
    # The hook of Claude Code, OpenCode or Grok Build said so when it admitted the session.
    forked = {"forked": True} if owner.get("inherited") is True else {}
    if forked and source not in (claude_usage.SOURCE, claude_usage.OPENCODE):
        return forked
    if not ident or source not in {"codex", "routing", claude_usage.SOURCE, claude_usage.OPENCODE}:
        return {}
    try:
        if source == "routing":
            if data_dir is None:
                return {}
            run = json.loads((Path(data_dir) / "experiments" / "routing" / f"{ident}.json").read_bytes())
            for attempt in reversed(run.get("attempts") or []):
                for stage in ("reviewer", "worker"):
                    call = attempt.get(stage) or {}
                    counts = usage.counters(call.get("usage"))
                    if counts:
                        return {"context_tokens": normalize_tokens(counts["input"] or counts["total"])}
            return {}

        if source in (claude_usage.SOURCE, claude_usage.OPENCODE):
            size = claude_usage.context_tokens(data_dir, owner["session"], owner["agent"], owner.get("compacted", 0)) if data_dir else None
            return {"context_tokens": normalize_tokens(size), **forked}

        thread = os.getenv("CODEX_THREAD_ID", "")
        if not re.fullmatch("[0-9a-fA-F-]{36}", thread):
            return {}
        for path in usage.logs(thread):
            with path.open("rb") as fh:
                lines = fh.readlines()
            found = None
            for turn in usage.turns(lines):
                if turn.get("turn") == ident:
                    found = turn
            if found is None or not found.get("usage"):
                continue
            counts = found["usage"]
            context: Any = UNKNOWN
            active = None
            # The latest individual request is the best measure of current context size.
            for line in lines:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                payload = event.get("payload") or {}
                if event.get("type") != "event_msg":
                    continue
                if payload.get("type") == "task_started":
                    active = payload.get("turn_id")
                elif payload.get("type") == "token_count" and active == ident:
                    info = payload.get("info") or {}
                    last = info.get("last_token_usage") or {}
                    value = last.get("input_tokens")
                    if type(value) is int and value > 0:
                        context = value
            # Only a single measured request can stand in for current context.
            # Adding the inputs of successive requests counts shared history repeatedly.
            if context == UNKNOWN and found.get("calls") == 1:
                context = normalize_tokens(counts.get("input"))
            result: dict[str, Any] = {"context_tokens": context}
            forked = _codex_forked(lines[0])
            if forked:
                result["forked"] = forked
            return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    return {}


def _paths(event: dict[str, Any], args: Any) -> list[str]:
    raw: list[Any] = []
    if event.get("paths") is not None:
        if not isinstance(event["paths"], list):
            raise ValueError("paths must be a list")
        raw.extend(event["paths"])
    for key in ("path", "file_path", "file"):
        if event.get(key) is not None:
            raw.append(event[key])
    if not raw and isinstance(args, dict):
        for key in ("path", "file_path", "file"):
            if isinstance(args.get(key), str):
                raw.append(args[key])
                break
    result: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError("event paths must be strings")
        safe = _safe(item)
        if safe and safe not in result:
            result.append(safe)
    return result[:10]


def should_invoke_monitor(
    state: dict[str, Any],
    config: dict[str, Any] | None = None,
    *,
    breach: bool | None = None,
) -> bool:
    """Return whether this turn should invoke the monitor, respecting alert deduplication."""
    cfg = normalize_config(config)
    wd = state.get("watchdog") if isinstance(state.get("watchdog"), dict) else state
    wd = wd or {}
    turns = int(wd.get("turns", 0) or 0)
    verdict = wd.get("verdict", "ok")
    is_breach = verdict in {"warn", "reset_or_compact"} if breach is None else breach
    if is_breach:
        if verdict == "warn" and turns > 0 and turns % cfg["cadence_turns"] == 0:
            return True
        return not bool(wd.get("duplicate_alert", False))
    return turns > 0 and turns % cfg["cadence_turns"] == 0


def update_watchdog(
    state: dict[str, Any],
    telemetry: Any = None,
    *,
    tokens: Any = None,
    config: dict[str, Any] | None = None,
    new_turn: bool = True,
    failed_check: bool = False,
) -> dict[str, Any]:
    """Apply one telemetry update transactionally and return its verdict."""
    cfg = normalize_config(config)
    data = parse_telemetry(telemetry)
    working = {"watchdog": copy.deepcopy(state.get("watchdog"))}
    wd = _ensure(working)

    raw_tokens = tokens
    if raw_tokens is None:
        for key in ("context_tokens", "tokens"):
            if key in data and data[key] is not None:
                raw_tokens = data[key]
                break
    context = normalize_tokens(raw_tokens)

    peak = context if type(context) is int else 0
    findings: list[tuple[str, str, str]] = []

    def flag(code: str, severity: str, reason: str) -> None:
        if not any(f[0] == code and f[1] == severity for f in findings):
            findings.append((code, severity, reason))

    if isinstance(context, int):
        if context >= cfg["token_limit"]:
            flag("tokens", "reset_or_compact", f"context tokens reached reset limit ({cfg['token_limit']})")
        elif context >= cfg["token_warn"]:
            flag("tokens", "warn", f"context tokens reached warning threshold ({cfg['token_warn']})")
        previous = wd.get("last_known_tokens")
        if isinstance(previous, int) and context - previous >= JUMP_WARN:
            flag("token-jump", "warn", f"context tokens increased by at least {JUMP_WARN} in one turn")
        wd["last_known_tokens"] = context

    inherited = [
        data.get(key)
        for key in ("forked", "inherited", "forked_history", "inherited_history", "forked_from_id")
    ]
    if any(value and value != UNKNOWN for value in inherited):
        flag("inherited-history", "warn", "session contains forked or inherited history")

    events = data.get("events")
    if events is None:
        events = data.get("tool_calls", [])
    if not isinstance(events, list):
        raise ValueError("telemetry events must be a list")

    files: dict[str, Any] = wd["files"]

    def check_files(only: list[str] | None = None) -> None:
        for path, info in files.items():
            if only is not None and path not in only:
                continue
            if info.get("failed"):
                if info.get("edits", 0) >= 3:
                    flag("failing-edits", "reset_or_compact", "a file was edited at least 3 times with failing checks")

    def apply_check(failed: bool) -> None:
        if failed:
            for info in files.values():
                if info.get("edits", 0) > 0:
                    info["failed"] = True
            check_files()
        else:
            for info in files.values():
                info["edits"] = 0
                info["failed"] = False

    event_calls = 0
    for raw in events:
        if not isinstance(raw, dict):
            raise ValueError("telemetry events must be objects")
        tool_raw = raw.get("tool") or raw.get("name") or "unknown"
        if not isinstance(tool_raw, str):
            raise ValueError("tool name must be a string")
        tool = _safe(tool_raw, 80)
        args = raw.get("args", raw.get("arguments", {}))
        supplied_hash = raw.get("args_hash")
        if supplied_hash is not None:
            if not isinstance(supplied_hash, str) or not _HEX.match(supplied_hash):
                raise ValueError("args_hash must be a SHA-256 hex digest")
            args_hash = supplied_hash.lower()
        else:
            args_hash = _digest(args)
        paths = _paths(raw, args)
        code = _exit_code(raw)
        calls = _count(raw.get("call_count"), "call_count", 1)
        event_calls += calls
        event_context = normalize_tokens(raw["context_tokens"]) if "context_tokens" in raw else context
        if isinstance(event_context, int):
            peak = max(peak, event_context)
            if event_context >= cfg["token_limit"]:
                flag("tokens", "reset_or_compact", f"context tokens reached reset limit ({cfg['token_limit']})")
            elif event_context >= cfg["token_warn"]:
                flag("tokens", "warn", f"context tokens reached warning threshold ({cfg['token_warn']})")

        wd["events"].append({
            "tool": tool,
            "args_hash": args_hash,
            "paths": paths,
            "exit_code": code,
            "context_tokens": event_context,
            "call_count": calls,
        })
        wd["events"] = wd["events"][-MAX_EVENTS:]

        key = [tool, args_hash]
        repeat = wd["repeat"]
        # A polling call is identical only while the same job makes no progress.
        # Never exempt edits, failed operations, token limits or fan-out checks.
        progress = raw.get("progress")
        advancing = False
        measured = None
        if (tool_raw.lower() in {"render", "bake", "export", "validate"}
                and isinstance(progress, dict) and code in (0, None) and raw.get("passed", True) is True
                and not any(k in raw for k in ("edit", "content_hash", "after_hash", "content"))):
            done, total = progress.get("done"), progress.get("total")
            if type(done) is int and type(total) is int and 0 <= done <= total and total > 0:
                previous = repeat.get("progress")
                advancing = (repeat.get("key") == key and previous is not None
                             and previous["total"] == total and done > previous["done"])
                if repeat.get("key") != key or previous is None or advancing:
                    measured = {"done": done, "total": total}
        if repeat.get("key") == key and not advancing:
            repeat["count"] = int(repeat.get("count", 0)) + 1
        else:
            repeat = {"key": key, "count": 1}
            wd["repeat"] = repeat
        if measured is not None:
            repeat["progress"] = measured
        if repeat["count"] >= 5:
            flag("repeated-tool", "reset_or_compact", "identical tool call repeated at least 5 consecutive times")
        elif repeat["count"] >= 3:
            flag("repeated-tool", "warn", "identical tool call repeated at least 3 consecutive times")

        tool_name = tool_raw.strip().lower()
        has_content = any(k in raw for k in ("content_hash", "after_hash", "content"))
        is_edit = bool(raw.get("edit")) or tool_name in EDIT_TOOLS or has_content
        if is_edit:
            for path in paths:
                info = files.pop(path, None) or {"history": [], "edits": 0, "failed": False}
                files[path] = info
                info["edits"] = int(info.get("edits", 0)) + 1
                history: list[str] = info["history"]
                before = raw.get("before_hash", raw.get("previous_hash"))
                if before is not None:
                    bh = _content_hash(before)
                    if not history or history[-1] != bh:
                        history.append(bh)
                after = raw.get("content_hash", raw.get("after_hash"))
                if after is not None:
                    history.append(_content_hash(after))
                elif "content" in raw:
                    history.append(_digest(raw["content"]))
                if len(history) >= 3 and history[-1] == history[-3] and history[-1] != history[-2]:
                    flag("circular-edits", "reset_or_compact", "file content oscillated between previous versions")
                info["history"] = history[-3:]
                if code is not None and code != 0:
                    info["failed"] = True
                check_files([path])
            while len(files) > MAX_EVENTS:
                files.pop(next(iter(files)))
        elif raw.get("check") or tool_name in CHECK_TOOLS:
            if code is not None:
                apply_check(code != 0)
            elif "passed" in raw:
                apply_check(not bool(raw["passed"]))

    checks = data.get("checks", [])
    if not isinstance(checks, list):
        raise ValueError("checks must be a list")
    for check in checks:
        if isinstance(check, dict):
            code = _exit_code(check)
            if code is not None:
                apply_check(code != 0)
            elif "passed" in check:
                apply_check(not bool(check["passed"]))
            else:
                raise ValueError("check requires exit_code or passed")
        elif type(check) is int:
            apply_check(check != 0)
        else:
            raise ValueError("invalid check")
    if failed_check or data.get("check_failed"):
        apply_check(True)

    if not events:
        wd["events"].append({
            "tool": "turn",
            "args_hash": None,
            "paths": [],
            "exit_code": None,
            "context_tokens": context,
            "call_count": _count(data.get("api_calls"), "api_calls", 0),
        })
        wd["events"] = wd["events"][-MAX_EVENTS:]

    api_calls = max(_count(data.get("api_calls"), "api_calls", 0), event_calls)
    if api_calls >= 75:
        flag("fan-out", "reset_or_compact", "single-turn API calls reached 75 or more")
    elif api_calls >= 40:
        flag("fan-out", "warn", "single-turn API calls reached 40 or more")

    if new_turn:
        wd["turns"] = int(wd.get("turns", 0)) + 1
    wd["context_tokens"] = context

    severity = "ok"
    for _, level, _ in findings:
        if SEVERITY[level] > SEVERITY[severity]:
            severity = level
    # Prefer the highest severity when the same rule appears at multiple levels.
    highest: dict[str, tuple[str, str, str]] = {}
    for finding in findings:
        old = highest.get(finding[0])
        if old is None or SEVERITY[finding[1]] > SEVERITY[old[1]]:
            highest[finding[0]] = finding
    ordered = sorted(highest.values(), key=lambda f: -SEVERITY[f[1]])
    reason = "; ".join(f[2] for f in ordered) if ordered else "within limits"
    if not ordered and UNKNOWN in inherited:
        reason += "; inherited history unknown"

    if severity == "reset_or_compact" and not wd.get("reset_required"):
        wd["reset_required"] = True
        wd["reset_reason"] = reason
    if wd.get("reset_required"):
        if severity != "reset_or_compact":
            reason = str(wd.get("reset_reason") or "reset or compaction required")
        severity = "reset_or_compact"

    alert = None
    if severity != "ok":
        signature = [[f[0], f[1]] for f in ordered]
        if not signature:
            signature = [["reset-latched", "reset_or_compact"]]
        alert = _digest([severity, signature])

    duplicate = False
    if alert is not None:
        duplicate = wd.get("last_alert") == alert
        if wd.get("reset_required") and not ordered and wd.get("last_alert") is not None:
            duplicate = True
        if not duplicate:
            wd["last_alert"] = alert
    else:
        wd["last_alert"] = None

    if not wd.get("reset_required") or (wd.get("intervention") or {}).get("verdict") != "reset_or_compact":
        wd.pop("intervention", None)
        if severity != "ok":
            wd["intervention"] = {
                "role_id": state.get("role_id"), "workflow_id": state.get("workflow_id"),
                "verdict": severity, "reason": reason, "context_tokens": peak or UNKNOWN,
                "token_warn": cfg["token_warn"], "token_limit": cfg["token_limit"],
            }
    wd["token_warn"] = cfg["token_warn"]
    wd["token_limit"] = cfg["token_limit"]
    wd["verdict"] = severity
    wd["reason"] = reason
    wd["duplicate_alert"] = duplicate

    if severity == "reset_or_compact":
        # The latch is already set; notifying the monitor is advisory and never delays the stop.
        invoke = not duplicate
    elif severity == "warn":
        turns = int(wd.get("turns", 0))
        periodic = bool(new_turn and turns > 0 and turns % cfg["cadence_turns"] == 0)
        invoke = (not duplicate) or periodic
    else:
        invoke = bool(new_turn and should_invoke_monitor(working, cfg, breach=False))

    wd["invoke_role_monitor"] = invoke
    prev_pending = wd.get("pending_invoke", False)
    wd["pending_invoke"] = bool(prev_pending or invoke)
    state["watchdog"] = wd
    return {
        "verdict": severity,
        "reason": reason,
        "escalate_to_llm": invoke and severity != "reset_or_compact",
    }


def acknowledge_reset(state: dict[str, Any]) -> dict[str, Any]:
    """Clear the reset latch and detection history after context compaction."""
    wd = _ensure(state)
    turns = int(wd.get("turns", 0))
    resets = int(wd.get("resets", 0)) + 1
    fresh = _initial()
    if wd.get("reset_required"):
        fresh["intervention"] = {
            **(wd.get("intervention") or {"reason": wd.get("reset_reason") or wd["reason"],
                                          "context_tokens": wd["context_tokens"]}),
            "verdict": "ok", "acknowledged": True,
        }
    fresh["turns"] = turns
    fresh["resets"] = resets
    fresh["reason"] = "reset acknowledged after compaction"
    state["watchdog"] = fresh
    return fresh


def merge_verdicts(deterministic: dict[str, Any], llm: dict[str, Any] | None = None) -> dict[str, Any]:
    """Allow an LLM to keep or raise severity, never to downgrade a deterministic verdict."""
    base = deterministic.get("verdict")
    if base not in SEVERITY:
        raise ValueError("invalid deterministic verdict")
    result = {
        "verdict": base,
        "reason": _safe(deterministic.get("reason", ""), 600),
        "escalate_to_llm": bool(deterministic.get("escalate_to_llm", False)),
    }
    if not isinstance(llm, dict):
        return result
    proposed = llm.get("verdict")
    if proposed not in SEVERITY:
        return result
    if SEVERITY[proposed] > SEVERITY[base]:
        result["verdict"] = proposed
        extra = _safe(llm.get("reason", ""), 400)
        result["reason"] = (result["reason"] + "; monitor: " + extra) if extra else result["reason"]
        result["reason"] = result["reason"][:600]
    if result["verdict"] == "reset_or_compact":
        result["escalate_to_llm"] = False
    return result


reconcile_verdict = merge_verdicts


def payload_size(payload: Any) -> int:
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def build_monitor_payload(state: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a redacted monitor payload whose compact UTF-8 JSON is at most 4096 bytes."""
    cfg = normalize_config(config)
    wd = state.get("watchdog") if isinstance(state.get("watchdog"), dict) else {}
    events = []
    for event in list(wd.get("events") or [])[-MAX_EVENTS:]:
        if not isinstance(event, dict):
            continue
        events.append({
            "tool": _safe(event.get("tool", "unknown"), 80),
            "args_hash": event.get("args_hash") if isinstance(event.get("args_hash"), str) and _HEX.match(event.get("args_hash")) else None,
            "paths": [_safe(p) for p in (event.get("paths") or [])[:10]],
            "exit_code": event.get("exit_code") if type(event.get("exit_code")) is int else None,
            "context_tokens": normalize_tokens(event.get("context_tokens")),
            "call_count": _count(event.get("call_count"), "call_count", 0),
        })
    payload: dict[str, Any] = {
        "role": _safe(cfg["role"], 80),
        "verdict": wd.get("verdict", "ok") if wd.get("verdict", "ok") in SEVERITY else "ok",
        "reason": _safe(wd.get("reason", "within limits"), 600),
        "reset_required": bool(wd.get("reset_required", False)),
        "turns": int(wd.get("turns", 0) or 0),
        "context_tokens": normalize_tokens(wd.get("context_tokens")),
        "thresholds": {
            "cadence_turns": cfg["cadence_turns"],
            "token_warn": cfg["token_warn"],
            "token_limit": cfg["token_limit"],
        },
        "events": events,
        "truncated": False,
    }
    while payload_size(payload) > MAX_PAYLOAD_BYTES and payload["events"]:
        payload["events"].pop(0)
        payload["truncated"] = True
    if payload_size(payload) > MAX_PAYLOAD_BYTES:
        payload["reason"] = payload["reason"][:100]
        payload["role"] = payload["role"][:20]
        payload["truncated"] = True
    if payload_size(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError("monitor payload exceeds 4096 bytes")
    return payload
