"""Measured token totals. Cached input and reasoning are subsets, not addends."""
import json
import math

def price(usage, rate):
    if not isinstance(rate, dict) or not isinstance(usage, dict):
        return None
    values = [rate.get(k) for k in ("input", "cached", "output")]
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values):
        return None
    i, c, o = (usage.get(k) for k in ("input_tokens", "cached_input_tokens", "output_tokens"))
    if any(type(v) is not int or v < 0 for v in (i, c, o)) or c > i:
        return None
    written, short, long = (usage.get(k, 0) for k in ("cache_write_tokens", "cache_write_5m_tokens", "cache_write_1h_tokens"))
    extra = 0
    if written:
        # Cache writes have their own prices. Without the price or the split, the cost is unknown.
        if any(type(v) is not int or v < 0 for v in (written, short, long)) or short+long != written or c+written > i:
            return None
        for count, name in ((short, "cache_write_5m"), (long, "cache_write_1h")):
            amount = rate.get(name)
            if count and (type(amount) not in (int, float) or not math.isfinite(amount) or amount < 0):
                return None
            extra += count*amount if count else 0
    return ((i-c-written)*values[0] + c*values[1] + extra + o*values[2])/1e6

def published_prices(root, provider, shared=None):
    """Return the saved public prices for a provider, or an empty dict. The newest price of each model wins.

    The daily refresh saves lists only for the default organization. `shared` is that organization's data folder.
    """
    found = []
    for folder in dict.fromkeys(filter(None, (root, shared))):
        try:
            saved = json.loads((folder / "experiments" / f"pricing-{provider}.json").read_text(encoding="utf8"))
            if isinstance(saved, dict) and isinstance(saved.get("rates"), dict):
                found.append(saved)
        except (OSError, ValueError):
            continue
    if not found:
        return {}
    found.sort(key=_fetched_at)
    return found[-1] | {"rates": {name: rate for saved in found for name, rate in saved["rates"].items()}}


def _fetched_at(saved):
    at = saved.get("fetched_at")
    return at if type(at) in (int, float) else 0


def load_prices(root, shared=None):
    """Return public prices with the organization's own prices on top. Its own prices are never read from `shared`."""
    public = {}
    for provider in ("openai", "openrouter", "anthropic", "google"):
        public.update({provider + "/" + k: v for k, v in published_prices(root, provider, shared).get("rates", {}).items()})
    try:
        value = json.loads((root / "routing-prices.json").read_text(encoding="utf-8-sig"))
        if not isinstance(value, dict):
            return public
        for key, rate in value.items():
            for provider in ("openai", "openrouter", "anthropic", "google"):
                listed = public.get(provider + "/" + key) if "/" not in key else None
                if isinstance(listed, dict) and isinstance(rate, dict):
                    # Published cache write prices fill a gap. The published prompt limit is not the organization's.
                    public[provider + "/" + key] = {k: v for k, v in listed.items() if k.startswith("cache_write")} | rate
        return {**public, **value}
    except (OSError, ValueError):
        return public


def summarize(run, rates):
    attempts = run["attempts"]
    totals = {"worker": 0, "reviewer": 0, "retry": 0, "cached": 0, "reasoning": 0}
    cost = 0
    priced = True
    for index, attempt in enumerate(attempts):
        for kind in ("worker", "reviewer"):
            call = attempt.get(kind)
            if not call:
                continue
            usage = call["usage"]
            tokens = usage["input_tokens"] + usage["output_tokens"]
            cached = usage.get("cached_input_tokens", 0)
            totals[kind] += tokens
            totals["cached"] += cached
            totals["reasoning"] += usage.get("reasoning_output_tokens", 0)
            if index:
                totals["retry"] += tokens
            provider = call.get("provider", "openai")
            amount = price(usage, rates.get(provider + "/" + call["model"]) or rates.get(call["model"]))
            call["cost"] = amount
            if amount is None:
                priced = False
            else:
                cost += amount
    totals["total"] = totals["worker"] + totals["reviewer"]
    run["totals"] = totals
    run["cost"] = cost if priced and totals["total"] and run["events"][-1] != "ERROR" else None
    run["status"] = run["events"][-1]
    if run["status"] == "BLOCKED" and not run.get("error") and run.get("receipt"):
        run["error"] = "Artifact approved but session checks failed. See the trace for details."
    run["saved"] = None
    run["cost_saved"] = None
    return run


def export_economics(root, shared=None):
    directory = root / "experiments" / "routing"
    rates = load_prices(root, shared)
    route_files = list(directory.glob("route-*.json"))
    if route_files:
        from .routing import snapshot

        runs = [summarize(snapshot(p), rates) for p in route_files]
    else:
        runs = []
    controls = {}
    for r in runs:
        if r["baseline"]:
            controls.setdefault(r["pair"], []).append(r)
    for r in runs:
        group = controls.get(r["pair"], [])
        count = r.get("batch_size", 1)
        if r["baseline"] or r["status"] != "COMPLETED" or len(group) != count:
            continue
        if count > 1 and {c.get("item") for c in group} != set(range(1, count + 1)):
            continue
        if all(c["status"] == "COMPLETED" for c in group):
            r["saved"] = sum(c["totals"]["total"] for c in group) - r["totals"]["total"]
            if r["cost"] is not None and all(c["cost"] is not None for c in group):
                r["cost_saved"] = sum(c["cost"] for c in group) - r["cost"]
    return sorted(runs, key=lambda r: r["created"], reverse=True)
