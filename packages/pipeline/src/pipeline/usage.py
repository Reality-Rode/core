"""Workspace-local Codex accounting. Never export prompt, tool or response content."""
from collections import defaultdict
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

from . import claude_usage
from .records_location import record_root
from .session_records import read_session_record

FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
_UNMETERED_CODEX_RECORD = re.compile(
    rb'^\{"timestamp":"[^"\\]*",(?:"ordinal":[0-9]+,)?"type":"(?:'
    rb'(?:response_item|compacted|world_state|token_usage_record)","payload":'
    rb'|event_msg","payload":\{"type":"'
    rb'(?!(?:task_started|token_count|task_complete|turn_aborted)")'
    rb'[^"\\]+")'
)
_COUNTS = {"input", "cached", "uncached", "output", "reasoning", "other_output", "total"}


def counters(raw):
    if not isinstance(raw, dict):
        return None
    values = [raw.get(k) for k in FIELDS]
    if not all(type(v) is int and v >= 0 for v in values):
        return None
    i, cached, o, reasoning = values
    if cached > i or reasoning > o:
        return None
    return dict(input=i, cached=cached, uncached=i-cached, output=o,
                reasoning=reasoning, other_output=o-reasoning, total=i+o)


def turns(lines):
    previous = dict.fromkeys(FIELDS, 0)
    active = None
    for line in lines:
        # Codex writes an ordered envelope. Skip content-heavy records whose
        # envelope cannot carry usage, and parse other formats as before.
        if isinstance(line, bytes) and _UNMETERED_CODEX_RECORD.match(line):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("payload") or {}
        if event.get("type") == "turn_context" and active:
            active.update(model=item.get("model"), tier=item.get("effort"))
        if event.get("type") != "event_msg":
            continue
        kind = item.get("type")
        if kind == "task_started":
            if active:
                active["status"] = "incomplete"
                yield active
            base = previous
            active = dict(turn=item["turn_id"], created=event["timestamp"],
                          usage=None, status="pending", calls=0)
        elif kind == "token_count":
            latest = (item.get("info") or {}).get("total_token_usage")
            if not counters(latest) or latest == previous:
                continue
            if active:
                active["calls"] += 1
                active["usage"] = counters({k: latest[k]-base[k] for k in FIELDS})
                active["status"] = "live" if active["usage"] else "incomplete"
            previous = latest
        elif active and kind in ("task_complete", "turn_aborted") and item.get("turn_id") == active["turn"]:
            active["status"] = "final" if active["usage"] and kind == "task_complete" else "incomplete"
            yield active
            active = None
    if active:
        yield active


def logs(thread=None):
    home = Path(os.getenv("CODEX_HOME") or Path.home()/".codex")
    return (home/"sessions").rglob(f"rollout-*-{thread or '*'}.jsonl")


def current():
    thread = os.getenv("CODEX_THREAD_ID", "")
    if not re.fullmatch("[0-9a-fA-F-]{36}", thread):
        return None
    for path in logs(thread):
        with path.open("rb") as f:
            last = next(reversed(list(turns(f))), None)
        if last and last["status"] == "live":
            return last["turn"]
    return None


def bind(state, data, session):
    route = data/"experiments"/"routing"/(session+".json")
    if re.fullmatch("route-[a-f0-9]{12}", session) and route.is_file():
        state["meter"] = {"source": "routing", "id": session}
    elif meter := claude_usage.bind(state, data):
        state["meter"] = meter
    else:
        turn = current()
        state["meter"] = {"source": "codex" if turn else "unavailable", "id": turn}
        if turn and turn not in state.setdefault("usage_turns", []):
            state["usage_turns"].append(turn)
        if turn and state.get("role_id"):
            role_map = state.setdefault("usage_turn_roles", {})
            role_map.setdefault(turn, [])
            if state["role_id"] not in role_map[turn]:
                role_map[turn].append(state["role_id"])


def atomic(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
        json.dump(value, f)
    Path(f.name).replace(path)


def _session_dirs(root, data):
    """Session data dirs for the primary checkout and linked worktrees."""
    dirs = [data, data/"experiments"/"sessions"]
    if not (root/".git").exists():
        return dirs
    try:
        from .dashboard_export import discover_data_dirs
        dirs = list(discover_data_dirs(root)) or [data]
    except Exception:
        pass
    return dirs


def _index_recorded_roles(runs_file, org_id):
    """Index Codex role labels by recorded session and exact metered turn."""
    roles = defaultdict(set)
    try:
        lines = runs_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return roles
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if org_id is not None and record.get("org_id", org_id) != org_id:
            continue
        run_match = re.fullmatch(r"run-(.+)-\d+", str(record.get("id") or ""))
        if not run_match:
            continue
        meter = record.get("meter")
        if not isinstance(meter, dict) or meter.get("source") != "codex":
            continue
        turn_id = meter.get("id")
        role_id = record.get("agent_id")
        if isinstance(turn_id, str) and isinstance(role_id, str) and role_id:
            roles[(run_match.group(1), turn_id)].add(role_id)
    return roles


def _log_scopes(root):
    from .dashboard_export import discover_worktree_roots

    if not (root/".git").exists():
        return [root.resolve()], None
    checkouts = discover_worktree_roots(root) or [root.resolve()]
    primary = checkouts[0]
    if primary.name == "core" and (primary.parent/".opencode").is_dir():
        return checkouts, primary.parent
    return checkouts, None


def _studio_target(root, data, org_id):
    from yaml import YAMLError
    from .org_context import resolve_org
    from .orgs import validate_git_checkout_root

    try:
        org = resolve_org(root, org_id)
        target = org.manifest.target_repo if org.manifest else None
        if target is None or org.data_dir != data.resolve():
            return None
        checkout = Path(target.path)
        if checkout.is_absolute():
            return validate_git_checkout_root(checkout, local_only=True)
    except (OSError, ValueError, RuntimeError, YAMLError):
        pass
    return None


def _child_receipts(receipts):
    previous = None
    for receipt in receipts:
        if previous is not None and previous.get("usage") is not None:
            yield previous
        previous = receipt
    if previous is not None:
        yield previous


# Taken on import, so that it describes the code that runs even if the files are updated meanwhile.
_VERSION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _is_receipt(turn):
    if not isinstance(turn, dict) or not (required := {"turn", "created", "usage", "status", "calls"}) <= turn.keys():
        return False
    usage = turn["usage"]
    return (turn.keys() <= required | {"model", "tier"}
            and all(isinstance(turn[name], str) for name in ("turn", "created", "status")) and type(turn["calls"]) is int
            and all(turn.get(name) is None or isinstance(turn[name], str) for name in ("model", "tier"))
            and (usage is None or isinstance(usage, dict) and usage.keys() == _COUNTS
                 and all(type(count) is int for count in usage.values())))


class _LogReceipts:
    """Keep the token counts of each Codex log, so an export reads only logs that are new or have grown.

    The file holds turn IDs, times, models and counts, never content or folder names. It covers every log
    of the checkouts in scope, since a session may claim a turn later. A change to this module discards it.
    """

    _SAVE_SECONDS = 5  # A long first read that is cut off continues from here.

    def __init__(self, path):
        self._path = path
        self._seen = {}
        self._changed = False
        self._saved_at = time.monotonic()
        self._logs = {}
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved["version"] == _VERSION and isinstance(saved["logs"], dict):
                self._logs = saved["logs"]
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass

    def turns(self, path, stream):
        # Taken before the read, so a log that grows meanwhile is read again next time.
        stat = os.fstat(stream.fileno())
        key = [stat.st_size, stat.st_mtime_ns]
        log = hashlib.sha256(os.fsencode(path)).hexdigest()
        kept = self._logs.get(log)
        if not self._usable(kept, key):
            try:
                kept = {"key": key, "turns": list(turns(stream))}
            except Exception:
                # The caller uses the turns before a malformed record, and handles the error itself.
                stream.seek(0)
                stream.readline()
                return turns(stream)
            self._changed = True
        self._seen[log] = kept
        if self._changed and time.monotonic() - self._saved_at > self._SAVE_SECONDS:
            self._write({**self._logs, **self._seen})
        return kept["turns"]

    def _usable(self, kept, key):
        return (isinstance(kept, dict) and kept.get("key") == key and isinstance(kept.get("turns"), list)
                and all(map(_is_receipt, kept["turns"])))

    def save(self, complete):
        """Forget logs that are gone, but only after a scan that looked at every log."""
        logs = self._seen if complete else {**self._logs, **self._seen}
        if self._changed or logs.keys() != self._logs.keys():
            self._write(logs)

    def _write(self, logs):
        staged = self._path.with_name(f"{self._path.name}.{os.getpid()}.tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            staged.write_text(json.dumps({"version": _VERSION, "logs": logs}), encoding="utf-8")
            staged.replace(self._path)
            # An export that was stopped while it saved leaves its copy behind.
            for old in self._path.parent.glob(f"{self._path.name}.*.tmp"):
                if time.time() - old.stat().st_mtime > 3600:
                    old.unlink()
        except OSError:
            # Another program may have the file open. The next export reads the logs again.
            with suppress(OSError):
                staged.unlink()
        self._saved_at = time.monotonic()


def collect(root, *, org_id=None, data_dir=None, keep_receipts=False):
    from .economics import load_prices, price, published_prices
    from .redaction import redact_text
    data = Path(data_dir) if data_dir is not None else record_root(root)/"data"
    shared = record_root(root)/"data"
    rates = load_prices(data, shared)
    cache = data/"experiments"/"usage"
    labels = defaultdict(list)
    roles = {}
    missing = []
    session_files = []
    claude_tasks = []
    named_org = org_id not in (None, "default")
    directories = [data] if named_org else _session_dirs(root, data)
    for directory in directories:
        session_files.extend((directory/"role-sessions").glob("*.json"))
    sessions = {}
    project_pins = {}
    worktrees = {}
    seen_sessions = set()
    recorded_roles_by_file = {}
    for file in session_files:
        try:
            state = read_session_record(file)
        except (OSError, ValueError):
            continue
        if not isinstance(state, dict) or (org_id is not None and state.get("org_id", "default") != org_id):
            continue
        name = file.stem
        if name in seen_sessions:
            continue
        seen_sessions.add(name)
        meter = state.get("meter") if isinstance(state.get("meter"), dict) else {}
        if meter.get("source") == "routing":
            continue
        claude = state.get("claude_usage") if isinstance(state.get("claude_usage"), dict) else None
        if claude:
            claude_tasks.append(dict(claude, name=name, done=bool(state.get("turn"))))
        elif meter.get("source") == "unavailable":
            missing.append(name)
        sessions[name] = dict(task=redact_text(str(state["task"]))[:240] if state.get("task") else None,
                              workflow=str(state["workflow_run_id"]) if state.get("workflow_run_id") else None,
                              role=str(state["role_id"]) if state.get("role_id") else None,
                              created=str(state.get("updated_at") or ""))
        turn_ids = {str(turn) for turn in (state.get("usage_turns") or []) if turn is not None}
        if meter.get("source") == "codex" and isinstance(meter.get("id"), str) and meter["id"]:
            turn_ids.add(meter["id"])
        if not turn_ids:
            continue
        if named_org:
            pins = {Path(state[field]) for field in ("studio_project", "manager_project")
                    if isinstance(state.get(field), str) and state[field]}
            if pins:
                project_pins[name] = pins
                if isinstance(state.get("studio_worktree"), str):
                    worktrees[name] = Path(state["studio_worktree"])
        runs_file = file.parent.parent/"role-runs.jsonl"
        if runs_file not in recorded_roles_by_file:
            recorded_roles_by_file[runs_file] = _index_recorded_roles(runs_file, org_id)
        recorded_roles = recorded_roles_by_file[runs_file]
        safe_session = re.sub(r"[^A-Za-z0-9._-]", "_", name.strip()) or "default"
        explicit_roles = state.get("usage_turn_roles") or {}
        for turn in turn_ids:
            labels[turn].append(name)
            saved_roles = explicit_roles.get(turn, [])
            if isinstance(saved_roles, str):
                saved_roles = [saved_roles]
            turn_roles = set(recorded_roles.get((safe_session, turn), ()))
            if isinstance(saved_roles, list):
                turn_roles.update(role for role in saved_roles if isinstance(role, str) and role)
            roles[(name, turn)] = turn_roles
    rows = []
    used = set()
    for file in (data/"experiments"/"routing").glob("route-*.json"):
        run = json.loads(file.read_bytes())
        for attempt in run["attempts"]:
            for stage in ("worker", "reviewer"):
                call = attempt.get(stage)
                if not call:
                    continue
                key = call["thread"]
                if key in used:
                    continue
                used.add(key)
                counts = counters(call["usage"])
                rows.append(dict(id=key, parent=run.get("parent_turn"), sessions=[file.stem],
                                 stage=stage, attempt=attempt["number"], model=call["model"], provider=call.get("provider", "openai"),
                                 tier=call["tier"], created=run["created"], usage=counts,
                                 status="final" if counts else "incomplete"))
        if run["events"][-1] == "ERROR":
            missing.append(file.stem)
    # Read only the initial metadata for other workspaces. Cache just numeric receipts.
    direct = {}
    studio_target = _studio_target(root, data, org_id) if project_pins else None
    project_sessions = {name for name, pins in project_pins.items() if studio_target in pins}
    project_folders = [studio_target, *{worktrees[name] for name in project_sessions & worktrees.keys()}]
    log_paths = ()
    if org_id is None or labels:
        checkouts, workspace = _log_scopes(root)
        log_paths = logs()
    kept = _LogReceipts(cache/"logs.json") if keep_receipts and org_id is not None and labels else None
    complete = True
    for path in log_paths:
        if org_id is not None and not labels:
            complete = False
            break
        try:
            with path.open("rb", buffering=256 * 1024) as f:
                meta = json.loads(f.readline()).get("payload", {})
                if not meta.get("cwd"):
                    continue
                cwd = Path(meta["cwd"])
                if not cwd.is_absolute():
                    continue
                cwd = cwd.resolve()
                internal = cwd == workspace or any(cwd.is_relative_to(checkout) for checkout in checkouts)
                if not internal and not (project_sessions and any(map(cwd.is_relative_to, project_folders))):
                    continue
                thread = meta["id"]
                if thread in used:
                    continue
                if org_id is not None:
                    receipts = kept.turns(path, f) if kept else turns(f)
                else:
                    stat = path.stat()
                    key = [stat.st_size, stat.st_mtime_ns]
                    receipt = cache/(path.stem+".json")
                    saved = json.loads(receipt.read_bytes()) if receipt.exists() else {}
                    if saved.get("key") != key:
                        saved = dict(key=key, turns=list(turns(f)))
                        atomic(receipt, saved)
                    receipts = saved["turns"]
                child = isinstance(meta.get("source"), dict) and "subagent" in meta["source"]
                # Forked transcripts contain copied parent turn markers without
                # counters. They are context, not missing child receipts.
                if child:
                    receipts = _child_receipts(receipts)
                for t in receipts:
                    ident = t["turn"]
                    names = labels.get(ident, [])
                    eligible = names if internal else [name for name in names if name in project_sessions]
                    if org_id is not None and not eligible:
                        continue
                    if len(eligible) == len(names):
                        labels.pop(ident, None)
                    else:
                        labels[ident] = [name for name in names if name not in project_sessions]
                    row = direct.setdefault(ident, dict(**t, stage="direct", id=ident,
                        provider=meta.get("model_provider"), sessions=[], tasks=[],
                        workflow_run_ids=set(), roles=set()))
                    row["sessions"].extend(eligible)
                    for name in eligible:
                        session = sessions[name]
                        if session["task"]:
                            row["tasks"].append(session["task"])
                        if session["workflow"]:
                            row["workflow_run_ids"].add(session["workflow"])
                        row["roles"].update(roles[(name, ident)])
                    if org_id is not None and not labels:
                        break
        except (OSError, ValueError, KeyError, RuntimeError):
            continue
    if kept:
        kept.save(complete)
    for row in direct.values():
        row["workflow_run_ids"] = sorted(row["workflow_run_ids"])
        row["roles"] = sorted(row["roles"])
    rows.extend(direct.values())
    for row in claude_usage.rows(claude_tasks, directories):
        linked = [sessions[name] for name in row["sessions"]]
        rows.append(dict(row, tasks=list(dict.fromkeys(s["task"] for s in linked if s["task"])),
                         workflow_run_ids=sorted({s["workflow"] for s in linked if s["workflow"]}),
                         roles=sorted({s["role"] for s in linked if s["role"]})))
    # Harness sessions whose token telemetry could not be collected (for example
    # Grok Bot turns outside Codex) are listed explicitly as unavailable instead
    # of being dropped or counted as zero tokens.
    linked = {name for row in rows for name in (row.get("sessions") or [])}
    for name, session in sorted(sessions.items()):
        if name in linked:
            continue
        missing.append(name)
        rows.append(dict(id="session:" + name, stage="direct", sessions=[name],
                         tasks=[session["task"]] if session["task"] else [],
                         workflow_run_ids=[session["workflow"]] if session["workflow"] else [],
                         roles=[session["role"]] if session["role"] else [],
                         model=None, provider=None, tier=None,
                         created=session["created"],
                         usage=None, cost=None, status="unavailable",
                         usage_status="unavailable"))
    for row in rows:
        u = row.get("usage")
        model, provider = row.get("model") or "", row.get("provider") or ""
        rate = rates.get(provider + "/" + model) or rates.get(model)
        if "longest_prompt" in row:  # From Claude Code. Fast mode and long prompts have other prices.
            longest, limit = row.pop("longest_prompt"), (rate or {}).get("max_prompt")
            if row["tier"] == "fast" or limit and (longest is None or longest > limit):
                rate = None
        row["cost"] = price(dict(input_tokens=u["input"], cached_input_tokens=u["cached"], output_tokens=u["output"],
                                 **{k + "_tokens": u[k] for k in ("cache_write", "cache_write_5m", "cache_write_1h") if k in u})
                            if u else None, rate)
    for names in labels.values():
        missing.extend(names)
    pricing = []
    for provider in ("openai", "openrouter", "anthropic", "google"):
        if published := published_prices(data, provider, shared):
            pricing.append({"provider": provider, "fetched_at": published.get("fetched_at"), "source": published.get("source")})
    return dict(rows=sorted(rows, key=lambda r:r["created"], reverse=True),
                missing=sorted(set(missing)), pricing=pricing)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[4]
    atomic(Path(sys.argv[1]), collect(root))
