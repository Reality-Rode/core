"""Workspace-local Codex accounting. Never export prompt, tool or response content."""
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import sys
import tempfile

FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
_UNMETERED_CODEX_RECORD = re.compile(
    rb'^\{"timestamp":"[^"\\]*","type":"(?:response_item|compacted)","payload":'
)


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
    dirs = [data]
    try:
        from .dashboard_export import discover_data_dirs
        dirs = list(discover_data_dirs(root)) or [data]
    except Exception:
        pass
    return dirs


def _index_recorded_roles(runs_file):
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

    checkouts = discover_worktree_roots(root) or [root.resolve()]
    primary = checkouts[0]
    if primary.name == "core" and (primary.parent/".opencode").is_dir():
        return checkouts, primary.parent
    return checkouts, None


def collect(root, *, org_id=None, data_dir=None):
    from .economics import load_prices, price
    from .redaction import redact_text
    data = Path(data_dir) if data_dir is not None else root/"data"
    rates = load_prices(data)
    cache = data/"experiments"/"usage"
    labels = defaultdict(list)
    tasks = defaultdict(list)
    workflow_runs = defaultdict(set)
    roles = defaultdict(set)
    missing = []
    session_files = []
    for directory in ([data] if org_id not in (None, "default") else _session_dirs(root, data)):
        session_files.extend((directory/"role-sessions").glob("*.json"))
    unmeasured = {}
    seen_sessions = set()
    recorded_roles_by_file = {}
    for file in session_files:
        try:
            state = json.loads(file.read_bytes())
        except (OSError, ValueError):
            continue
        if org_id is not None and state.get("org_id", "default") != org_id:
            continue
        if file.stem in seen_sessions:
            continue
        seen_sessions.add(file.stem)
        meter = state.get("meter") if isinstance(state.get("meter"), dict) else {}
        if meter.get("source") == "unavailable":
            missing.append(file.stem)
            unmeasured[file.stem] = state
        turn_ids = {str(turn) for turn in state.get("usage_turns", []) if turn is not None}
        if not turn_ids:
            continue
        runs_file = file.parent.parent/"role-runs.jsonl"
        if runs_file not in recorded_roles_by_file:
            recorded_roles_by_file[runs_file] = _index_recorded_roles(runs_file)
        recorded_roles = recorded_roles_by_file[runs_file]
        safe_session = re.sub(r"[^A-Za-z0-9._-]", "_", file.stem.strip()) or "default"
        explicit_roles = state.get("usage_turn_roles") or {}
        for turn in turn_ids:
            labels[turn].append(file.stem)
            if state.get("workflow_run_id"):
                workflow_runs[turn].add(str(state["workflow_run_id"]))
            if state.get("task"):
                tasks[turn].append(redact_text(str(state["task"]))[:240])
            saved_roles = explicit_roles.get(turn, [])
            if isinstance(saved_roles, str):
                saved_roles = [saved_roles]
            if isinstance(saved_roles, list):
                roles[turn].update(str(role) for role in saved_roles if isinstance(role, str) and role)
            roles[turn].update(recorded_roles.get((safe_session, turn), ()))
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
    log_paths = ()
    if org_id is None or labels:
        checkouts, workspace = _log_scopes(root)
        log_paths = logs()
    for path in log_paths:
        if org_id is not None and not labels:
            break
        try:
            with path.open("rb") as f:
                meta = json.loads(f.readline()).get("payload", {})
                if not meta.get("cwd"):
                    continue
                cwd = Path(meta["cwd"]).resolve()
                if cwd != workspace and not any(cwd.is_relative_to(checkout) for checkout in checkouts):
                    continue
                thread = meta["id"]
                if thread in used:
                    continue
                stat = path.stat()
                key = [stat.st_size, stat.st_mtime_ns]
                receipt = cache/(path.stem+".json")
                saved = json.loads(receipt.read_bytes()) if receipt.exists() else {}
                if org_id is not None:
                    # Do not cache receipts belonging to other organizations.
                    saved = dict(turns=[t for t in turns(f) if t.get("turn") in labels])
                elif saved.get("key") != key:
                    saved = dict(key=key, turns=list(turns(f)))
                    atomic(receipt, saved)
                child = isinstance(meta.get("source"), dict) and "subagent" in meta["source"]
                child_turns = saved["turns"]
                # Forked transcripts contain copied parent turn markers without
                # counters. They are context, not missing child receipts.
                if child:
                    child_turns = [t for i, t in enumerate(child_turns)
                                   if t.get("usage") is not None or i == len(child_turns)-1]
                for t in child_turns:
                    ident = t["turn"]
                    if org_id is not None and ident not in labels:
                        continue
                    direct[ident] = dict(**t, stage="direct", id=ident, provider=meta.get("model_provider"), sessions=labels.pop(ident, []), tasks=tasks.pop(ident, []), workflow_run_ids=sorted(workflow_runs.get(ident, set())), roles=sorted(roles.get(ident, set())))
        except (OSError, ValueError, KeyError):
            continue
    rows.extend(direct.values())
    # Harness sessions whose token telemetry could not be collected (for example
    # Grok Bot turns outside Codex) are listed explicitly as unavailable instead
    # of being dropped or counted as zero tokens.
    linked = {name for row in rows for name in (row.get("sessions") or [])}
    for name, state in sorted(unmeasured.items()):
        if name in linked:
            continue
        rows.append(dict(id="session:" + name, stage="direct", sessions=[name],
                         tasks=[redact_text(str(state.get("task") or ""))[:240]] if state.get("task") else [],
                         workflow_run_ids=[str(state["workflow_run_id"])] if state.get("workflow_run_id") else [],
                         roles=[str(state["role_id"])] if state.get("role_id") else [],
                         model=None, provider=None, tier=None,
                         created=str(state.get("updated_at") or ""),
                         usage=None, cost=None, status="unavailable",
                         usage_status="unavailable"))
    for row in rows:
        u = row.get("usage")
        model, provider = row.get("model") or "", row.get("provider") or ""
        rate = rates.get(provider + "/" + model) or rates.get(model)
        row["cost"] = price(dict(input_tokens=u["input"], cached_input_tokens=u["cached"],
                                 output_tokens=u["output"]) if u else None, rate)
    for names in labels.values():
        missing.extend(names)
    pricing = []
    for provider in ("openai", "openrouter", "anthropic", "google"):
        try:
            published = json.loads((data/"experiments"/("pricing-"+provider+".json")).read_text(encoding="utf8"))
            pricing.append({"provider": provider, "fetched_at": published.get("fetched_at"), "source": published.get("source")})
        except (OSError, ValueError):
            continue
    return dict(rows=sorted(rows, key=lambda r:r["created"], reverse=True),
                missing=sorted(set(missing)), pricing=pricing)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[4]
    atomic(Path(sys.argv[1]), collect(root))
