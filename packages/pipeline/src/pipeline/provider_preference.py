"""Compare the provider that a role's owner prefers with the one that does the work.

The preference is saved in the role as `provider_preferences`. It never adds rights. By default a difference is only
reported. With `require: true`, work on a provider outside the rule is refused unless the owner allowed an exception.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

EXCEPTION_VARIABLE = "REALITY_RODE_PROVIDER_EXCEPTION"
_FILE = re.compile(r"[^*?\[\]]+\.[^./*?\[\]]+")  # A name such as .github is a folder unless a file with it exists.


def load(raw: Any) -> list[dict[str, Any]] | dict[str, str] | None:
    """Return the checked rules, or say why they can't be used. A faulty role must not stop every session."""
    if not raw:
        return None
    try:
        from knowledge.provider_preferences import normalize

        return normalize(raw)
    except ImportError:
        return {"invalid": "the knowledge package is not installed"}
    except ValueError as exc:
        return {"invalid": str(exc)}


def _split(choice: str) -> tuple[str, str]:
    provider, _, model = choice.partition("/")
    return provider, model.partition("#")[0]


def file_count(assigned: list[str] | None, repo: Path | None) -> int | None:
    """Count the assigned files. A folder can hold any number, so the size is then unknown."""
    if not assigned:
        return None
    files = set()
    for item in assigned:
        path = item.replace("\\", "/").removeprefix("./")
        place = repo / path if repo is not None else None
        if path.endswith("/") or place is not None and place.is_dir():
            return None
        if not (_FILE.fullmatch(path.rpartition("/")[2]) or place is not None and place.is_file()):
            return None
        files.add(path)
    return len(files)


def _job(rule: dict[str, Any]) -> str:
    limit = rule["max_files"]
    return "any job" if limit is None else f"jobs of at most {limit} file{'' if limit == 1 else 's'}"


def check(
    rules: list[dict[str, Any]] | dict[str, str] | None, role: str, provider: str | None, *,
    files: int | None = None, exception: str | None = None, place: str = "session",
) -> dict[str, Any] | None:
    """Return what the owner prefers for this job and whether the provider fits, or None without a preference."""
    from .redaction import redact_text

    if not rules:
        return None
    if isinstance(rules, dict):
        return {"role_id": role, "status": "invalid", "provider": provider, "required": False,
                "note": f"The provider preference of {role} can't be used: {rules['invalid']}. Tell the owner."}
    rule = next((rule for rule in rules if rule["max_files"] is None or files is not None and files <= rule["max_files"]), None)
    limited = [rule for rule in rules if rule["max_files"] is not None] if files is None else []
    if rule is None and not limited:
        return None  # The job is larger than every rule.
    unsure = ""
    if limited:
        unsure = (f"The owner prefers {limited[0]['use'][0]} for {_job(limited[0])} by {role}. The size of this job is not "
                  "known, because not every file is named.")
    if rule is None:
        first = limited[0]
        return {"role_id": role, "status": "unknown-size", "provider": provider, "required": False, "job": _job(first),
                "preferred": first["use"][0], "allowed": first["use"], "reason": first["reason"],
                "decided": first["decided"], "note": unsure}
    use = rule["use"]
    choice = next((item for item in use if _split(item)[0] == provider), None)
    found = {"role_id": role, "provider": provider, "required": rule["require"], "job": _job(rule), "preferred": use[0],
             "allowed": use, "choice": choice, "reason": rule["reason"], "decided": rule["decided"]}
    why = f" Reason: {rule['reason']}" if rule["reason"] else ""
    wanted = f"The owner {'requires' if rule['require'] else 'prefers'} {' or '.join(use) if rule['require'] else use[0]} for {_job(rule)} by {role}."
    if choice == use[0]:
        status, note = "followed", ""
    elif choice:
        status, note = "alternative", f"{wanted} {provider} is an allowed alternative.{why}"
    elif exception and (text := " ".join(redact_text(exception).split())[:300]):
        status, note = "exception", f"{wanted} This {place} runs on {provider or 'an unnamed provider'} as an exception: {text}"
        found["exception"] = text
    elif provider is None:
        status, note = "unknown", f"{wanted} This {place} did not name its provider.{why}"
    else:
        status, note = "different", f"{wanted} This {place} runs on {provider}.{why}"
    return {**found, "status": status, "note": " ".join(filter(None, (note, unsure)))}


def managed_step(pack: dict[str, Any], role: str, binding: dict[str, Any], paths: list[str],
                 exception: str | None) -> dict[str, Any] | None:
    """Check a managed workflow step that starts on a real provider. An offline step names none, so it is not checked."""
    from .managed_providers import PROVIDERS, live_provider
    from .redaction import redact_obj
    from .workflow_spec import WorkflowContractError

    live = live_provider(binding)
    if live is None:
        return None
    # A managed path is a folder only if it ends with a slash.
    files = None if not paths or any(path.endswith("/") for path in paths) else len(set(paths))
    found = check(pack.get("provider_preferences"), role, live.pack_provider, files=files,
                  exception=given_exception(exception), place="step")
    found = redact_obj(found)  # It is saved with the run.
    if refusal(found):
        names = {item.pack_provider: key for key, item in PROVIDERS.items()}
        able = [names[name] for name in (_split(item)[0] for item in found["allowed"]) if name in names]
        raise WorkflowContractError(
            f"REFUSE_PROVIDER_PREFERENCE: {found['note']} " + (
                f"Dispatch this step with --provider {' or '.join(able)}." if able else
                "A managed run can't use that provider, so do this work in an ordinary session.")
            + " If the owner allows an exception, repeat this with --provider-exception \"<reason>\".")
    return outcome(found, [binding["requested_model"]], used="Requested")


def usual_choice(rules: list[dict[str, Any]] | dict[str, str] | None, provider: str | None) -> str | None:
    """Return the model that the rule for any job names for a provider."""
    if not isinstance(rules, list) or not rules or rules[-1]["max_files"] is not None:
        return None
    return next((item for item in rules[-1]["use"] if "/" in item and _split(item)[0] == provider), None)


def given_exception(value: str | None) -> str | None:
    return value or os.environ.get(EXCEPTION_VARIABLE) or None


def refusal(found: dict[str, Any] | None) -> dict[str, Any] | None:
    """Refuse a required preference that is not met. An unnamed provider can't be checked, so it is refused too."""
    if not found or not found["required"] or found["status"] not in ("different", "unknown"):
        return None
    return {"ok": False, "role_id": found["role_id"], "provider_preference": found, "error": (
        f"{found['note']} Start this work with {' or '.join(_split(item)[0] for item in found['allowed'])}. If the owner allows "
        f"an exception, repeat the command with --provider-exception \"<reason>\". If the first message of a chat was refused, set "
        f"{EXCEPTION_VARIABLE} to the reason and restart the application.")}


def section(found: dict[str, Any] | None) -> str:
    """Instructions about this session's own provider."""
    if not found or not found["note"]:
        return ""
    ask = " Tell the user, and continue here unless they want to move the work." if found["status"] == "different" else ""
    return f"\n\n## Provider preference\n{found['note']}{ask}"


def others_section(others: dict[str, str] | None) -> str:
    """Instructions for a session that gives work to other roles."""
    if not others:
        return ""
    lines = "\n".join(f"- {role}: {text}" for role, text in others.items())
    return (f"\n\n## Providers for other roles\nThe owner chose these providers:\n{lines}\n"
            "Give such work to that provider, even where a policy prefers this application's own agents. "
            "If you can't reach it, tell the user.")


def other_roles(knowledge_dir: Path, roles: list[str], provider: str | None) -> dict[str, str]:
    """Summarize the preferences of other workflow roles that this provider does not meet."""
    from .role_injection_export import discover_roles

    found = {}
    wanted = set(roles)
    for doc in discover_roles(knowledge_dir) if wanted else []:
        rules = load(doc["frontmatter"].get("provider_preferences")) if doc["id"] in wanted else None
        if provider is None and isinstance(rules, dict):  # No session asks, but an owner who wants to see every choice.
            found[doc["id"]] = f"can't be used: {rules['invalid']}"
        if not isinstance(rules, list) or all(_split(rule["use"][0])[0] == provider for rule in rules):
            continue
        found[doc["id"]] = "; ".join(
            f"{rule['use'][0]} for {_job(rule)}" + (" (required)" if rule["require"] else "") for rule in rules)
    return dict(sorted(found.items()))


def measured_models(state: dict[str, Any], data: Path) -> list[str]:
    """Return the models that the application reported for this task. Most applications report none."""
    from . import claude_usage, usage

    meter = state.get("meter") or {}
    try:
        if meter.get("source") in (claude_usage.SOURCE, claude_usage.OPENCODE):
            owner = state["claude_usage"]
            # A role that started later than the task has only its own requests.
            since = max(owner["since"], float(state.get("admitted_at") or 0))
            return sorted({item["model"] for item in claude_usage.requests(data, owner["session"])
                           if item["agent"] == owner["agent"] and item["conversation"] and item["at"] >= since and item["model"]})
        if meter.get("source") == "codex":
            for path in usage.logs(os.getenv("CODEX_THREAD_ID", "")):
                with path.open("rb") as file:
                    for turn in usage.turns(file):
                        if turn.get("turn") == meter.get("id") and turn.get("model"):
                            return [turn["model"]]
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return []


def _same_model(wanted: str, used: str) -> bool:
    """Accept a date after the name, and a family such as `opus` for any of its versions."""
    wanted, used = (name.removesuffix("[1m]") for name in (wanted, used))
    dates = [re.search(r"-\d{8}$", name) for name in (wanted, used)]
    return (wanted == used or not all(dates) and re.sub(r"-\d{8}$", "", wanted) == re.sub(r"-\d{8}$", "", used)
            or wanted.isalpha() and wanted in used.split("-"))


def outcome(found: dict[str, Any] | None, models: list[str], used: str = "Used") -> dict[str, Any] | None:
    """Complete the saved result with the model that did the work, for the record."""
    if not found:
        return None
    result = {**found, "models": models or ["unknown"]}
    model = _split(found.get("choice") or "")[1]
    if found["status"] in ("followed", "alternative") and model:
        if not models:
            result.update(status="unknown", note=f"{found['provider']} was used, but it did not report its model. Preferred: {found['choice']}.")
        elif not all(_same_model(model, name) for name in models):
            result.update(status="different", note=f"The owner prefers {found['choice']} for {found['role_id']}. {used}: {', '.join(models)}.")
    return result
