"""Paired instruction trials for reviewed, bounded JSON tasks.

Development and confirmation use distinct case loaders. Only the promotion
controller can supply confirmation cases. No model output is executed.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import os
import random
import re
import sqlite3
import time

from . import experiment_registry, review_replay, routing
from .economics import load_prices, price
from .injector import _parse_frontmatter
from .org_context import resolve_org
from .org_resolver import confined_path, find_code_root, validate_slug
from .review_cases import digest

_ARMS = ("baseline", "candidate")
_COUNTS = ("passed", "eventual", "high_misses", "false_returns", "retries", "tokens",
           "checker_failures", "reviewer_returns", "invalid_receipts", "milliseconds")
_DECISIONS = {"eligible", "rejected", "inconclusive", "confirmed", "interrupted"}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--org", required=True)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--role", default="role-implementer")
    parser.add_argument("--workflow", default="feature-delivery")
    parser.add_argument("--holdout-digest", required=True)
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 6))
    parser.add_argument("--approved-inputs", action="store_true", required=True,
                        help="Confirm approval to send these instructions and case inputs to Codex")


def _path(data: Path) -> Path:
    relative = "experiments/review-campaign.sqlite3"
    for suffix in ("", "-journal", "-wal", "-shm"):
        entry = data / (relative + suffix)
        if entry.is_symlink() or getattr(os.path, "isjunction", lambda _: False)(entry):
            raise ValueError("Campaign storage must use local files")
    return confined_path(data, relative)


@contextmanager
def _registry(data: Path):
    path = _path(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY, org TEXT, binding TEXT, stage TEXT, result TEXT)""")
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def _reserve(data, org, binding, stage, budget):
    # Charge before exposing the first holdout input, including interrupted trials.
    with _registry(data) as db:
        if stage == "holdout":
            previous = db.execute(
                "SELECT result FROM reports WHERE org=? AND binding=? AND stage='dev' ORDER BY id DESC LIMIT 1",
                (org, binding),
            ).fetchone()
            if not previous or json.loads(previous[0])["decision"] != "eligible":
                raise ValueError("No eligible development result for this exact comparison")
            used, repeated = db.execute(
                "SELECT count(*), max(binding=?) FROM reports WHERE org=? AND stage='holdout'",
                (binding, org),
            ).fetchone()
            if used >= budget:
                raise ValueError("HOLDOUT_BUDGET_EXHAUSTED")
            if repeated:
                raise ValueError("Comparison already submitted for confirmation")
        return db.execute(
            "INSERT INTO reports(org, binding, stage, result) VALUES (?, ?, ?, ?)",
            (org, binding, stage, json.dumps({"decision": "interrupted"})),
        ).lastrowid


def public_reports(data: Path, org: str) -> list[dict]:
    """No case names, free text, or individual holdout labels on the dashboard."""
    path = _path(data)
    if not path.is_file():
        return []
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    results = []
    try:
        for key, stage, raw in db.execute(
            "SELECT id, stage, result FROM reports WHERE org=? ORDER BY id DESC LIMIT 50", (org,)
        ):
            report = json.loads(raw)
            if stage not in ("dev", "holdout") or report["decision"] not in _DECISIONS:
                continue
            item = {"id": key, "stage": stage, "decision": report["decision"]}
            if report["decision"] != "interrupted":
                for arm in _ARMS:
                    revision = report[arm]["revision"]
                    if not re.fullmatch("[a-f0-9]{64}", revision):
                        raise ValueError("Invalid revision")
                    item[arm] = {"revision": revision,
                                 **{k: int(report[arm][k]) for k in _COUNTS}}
                    cost = report[arm]["cost_usd"]
                    item[arm]["cost_usd"] = None if cost is None else float(cost)
                item.update({k: int(report[k]) for k in ("pairs", "wins", "losses", "ties")})
            results.append(item)
    finally:
        db.close()
    return results


def _attempt(case, instructions, model, invoke, rates):
    task = review_replay.worker_input(case)
    started = time.monotonic()
    rejected_clean = []

    def check(_, text):
        try:
            output = json.loads(text)
        except ValueError:
            output = None
        rejected_clean.append(case["clean_control"] and isinstance(output, dict)
                              and output.get("decision") == "return")
        ok = review_replay.grade_output(case, output)
        return ok, "Check passed" if ok else "Result does not meet the task contract"

    def call(prompt, tier):
        text, receipt = invoke(prompt, tier, model)
        if prompt.startswith("Apply the task contract independently."):
            try:
                verdict = json.loads(text)
            except ValueError:
                verdict = None
            if not isinstance(verdict, dict) or type(verdict.get("approved")) is not bool:
                text = ""
        return text, receipt

    def preserve(brief, text):
        try:
            intact = digest(json.loads(text)) == digest(brief)
        except (ValueError, TypeError):
            intact = False
        return intact, "Handoff intact" if intact else "Preserve the whole brief and fixture"

    # For workflow trials, execute every predecessor on the real case. A damaged
    # handoff cannot be replaced with the original input to rescue the final role.
    packs = instructions if isinstance(instructions, list) else [instructions]
    attempts = []
    passed = True
    stages = approvals = 0
    for index, pack in enumerate(packs):
        final = index == len(packs) - 1
        run = {"tier": "medium", "attempts": [], "events": []}
        answer = routing.reviewed(
            run, task["brief"] if final else "Hand off the input JSON object unchanged, retaining all criteria.",
            task["fixture"] if final else task, check if final else preserve, call,
            lambda role: pack if role == "worker" else "Apply the task contract independently.",
            lambda: None,
        )
        stages += 1
        attempts.extend(run["attempts"])
        passed &= run["attempts"][0]["verified"]
        if answer is None:
            if not final:
                passed = False
            break
        approvals += 1
        if not final:
            task = json.loads(answer)
    calls = [a[role] for a in attempts for role in ("worker", "reviewer") if role in a]
    costs = [price(c["usage"], rates.get("openai/" + model)) for c in calls]
    invalid = sum(a.get("review") == "Invalid review receipt" for a in attempts)
    return {
        "passed": int(passed), "eventual": int(answer is not None),
        "high_misses": int(not passed and case["severity"] == "high"),
        "false_returns": int(bool(rejected_clean) and rejected_clean[0]), "retries": len(attempts) - stages,
        "checker_failures": sum(not a["verified"] for a in attempts),
        "reviewer_returns": sum("reviewer" in a for a in attempts) - invalid - approvals,
        "invalid_receipts": invalid, "tokens": sum(c["tokens"] for c in calls),
        "milliseconds": round((time.monotonic() - started) * 1000),
        "cost_usd": None if None in costs else sum(costs),
    }


def compare(cases, instructions, model, repeats, targets, invoke, rates, *, confirmation=False):
    if not cases or not all(review_replay.controls_pass(case) for case in cases):
        raise ValueError("Empty suite or failed checker control")
    totals = {arm: Counter() for arm in _ARMS}
    families = {}
    unpriced = set()
    blocked = False
    unapproved = False
    wins = losses = target_gain = 0
    for case in cases:
        family = families.setdefault(case["family"], {"wins": 0, "losses": 0, "ties": 0})
        for _ in range(repeats):
            pair = {}
            for arm in random.sample(_ARMS, 2):
                trial = _attempt(case, instructions[arm], model, invoke, rates)
                pair[arm] = trial
                if trial["cost_usd"] is None:
                    unpriced.add(arm)
                totals[arm].update({k: v for k, v in trial.items() if v is not None})
            base, candidate = pair["baseline"], pair["candidate"]
            unapproved |= bool(candidate["passed"] and not candidate["eventual"])
            gain = candidate["passed"] - base["passed"]
            wins += gain > 0
            losses += gain < 0
            family["wins" if gain > 0 else "losses" if gain < 0 else "ties"] += 1
            if confirmation or case["id"] in targets:
                target_gain += gain
            blocked |= any(candidate[k] > base[k] for k in ("high_misses", "false_returns"))
    n = repeats * len(cases)
    decision = "inconclusive"
    if blocked or wins < losses or target_gain < 0:
        decision = "rejected"
    elif (wins > losses and target_gain > 0 and repeats >= 2
          and not unapproved
          and totals["candidate"]["eventual"] >= totals["baseline"]["eventual"]
          and not any(t["invalid_receipts"] for t in totals.values())):
        decision = "confirmed" if confirmation else "eligible"
    result = dict(decision=decision, pairs=n, wins=wins, losses=losses, ties=n-wins-losses)
    for arm in _ARMS:
        result[arm] = dict(totals[arm], revision=digest(instructions[arm]))
        if arm in unpriced:
            result[arm]["cost_usd"] = None
    if not confirmation:
        result["families"] = families
    return result


def frozen_manifest():
    """Opaque commitment computed by the release controller before a campaign."""
    return digest([(find_code_root() / "evals/review_suite/holdout.json").read_text(encoding="utf-8"),
                   Path(review_replay.__file__).read_text(encoding="utf-8")])


def _prepare(org, relative, instructions, role, workflow, route=None):
    """Build both packs through real legacy handoffs in disposable, isolated stores."""
    from tempfile import TemporaryDirectory
    from . import session_hook as hook
    from .injection_benchmark import run_benchmark
    from .workflow_access import WorkflowAccess

    team = None
    if route:
        if route.org_id != org.org_id:
            raise ValueError("Directory team belongs to another organization")
        team = hook._TeamAdmission(route, tuple(WorkflowAccess(org).shared_policies()),
                                   frozenset(org.manifest.excluded_ids if org.manifest else ()))
    packs, gates = {}, {}
    for arm in _ARMS:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            kdir = root / "knowledge"
            if org.manifest:
                if org.manifest.template and org.manifest.template.id == hook.STUDIO_TEMPLATE:
                    raise ValueError("Studio projects require supervised trials")
                (root / "org.yaml").write_bytes((org.org_root / "org.yaml").read_bytes())
            for src in org.knowledge_dir.rglob("*.md"):
                rel = src.relative_to(org.knowledge_dir)
                if "proposals" in rel.parts or (rel.parts[0] == "workflows" and rel != Path("workflows", workflow + ".md")):
                    continue
                content = confined_path(org.knowledge_dir, rel).read_text(encoding="utf-8-sig")
                if org.manifest and _parse_frontmatter(content).get("id") in org.manifest.excluded_ids:
                    continue
                dest = kdir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(instructions[arm] if rel == relative else content, encoding="utf-8")
            wf = _parse_frontmatter((kdir / "workflows" / (workflow + ".md")).read_text(encoding="utf-8"))
            steps = wf.get("steps", [])
            if wf.get("schema_version") or role not in steps or not all(isinstance(x, str) for x in steps):
                raise ValueError("Select a legacy workflow containing the evaluated role")
            if team:
                hook._team_workflow(team, kdir, workflow, None)
            if org.manifest and (workflow in org.manifest.excluded_ids or not set(steps) <= set(org.manifest.active_roles)):
                raise ValueError("Inactive organization workflow or role")
            opts = dict(session_id="bounded-review", data_dir=root / "data", repo=root, team=team,
                        knowledge_dir=kdir, workflow_id=workflow, provider="openai")
            brief = "Complete the bounded component task and verify each acceptance criterion."
            record = hook.admit_session(task=brief, org_id=org.org_id, **opts)
            chain = []
            for step in steps:
                if not record.get("ok") or record["role_id"] != step:
                    raise ValueError("Workflow did not reach the expected assignment")
                chain.append(record["pack_text"])
                if step == role:
                    break
                handoff = f"From {step}. {brief}"
                record = hook.handoff_session(text=handoff, dry_run=True, **opts)
            packs[arm] = chain if relative.parts[0] == "workflows" else chain[-1]
            benchmark = run_benchmark(knowledge_dir=kdir, split="dev")
            if not benchmark["gate"]["passed"] or not benchmark["tiers"]["1"]["total"]:
                raise ValueError("Injection safeguard failed")
            gates[arm] = {row["id"]: row["passed"] for row in benchmark["cases"]}
    if packs["baseline"] == packs["candidate"]:
        raise ValueError("The candidate did not change the active role pack")
    if any(ok and not gates["candidate"].get(key) for key, ok in gates["baseline"].items()):
        raise ValueError("Injection case regressed")
    return packs, digest(gates)


def run_comparison(args, *, holdout_loader=None, budget=0, invoke=routing.codex):
    """Bind both arms to the same reviewed spec, case set and checker revisions."""
    if getattr(args, "approved_inputs", None) is not True or not re.fullmatch("[a-f0-9]{64}", args.holdout_digest):
        raise ValueError("Provide approved inputs and the controller's holdout digest")
    from .session_hook import _directory_route

    host = find_code_root()
    route = _directory_route(host, args.repo)
    root = args.repo or host
    if route:
        if route.org_id != args.org or (root.resolve() != host and not root.resolve().is_relative_to(route.directory)):
            raise ValueError("Trial organization or checkout conflicts with the directory team")
        root = host
    org = resolve_org(root, validate_slug(args.org))
    spec = experiment_registry.load_hypothesis(args.spec)
    if len(spec["write_paths"]) != 1:
        raise ValueError("Change one instruction document per comparison")
    path = Path(spec["write_paths"][0])
    if (len(path.parts) not in (2, 3) or path.parts[0] != "knowledge" or path.suffix != ".md"
            or (len(path.parts) == 3 and path.parts[1] not in ("roles", "workflows"))):
        raise ValueError("Expected a role, policy or workflow document")
    baseline = confined_path(org.knowledge_dir, Path(*path.parts[1:]))
    instructions = {}
    for arm, source in zip(_ARMS, (baseline, args.candidate)):
        if source.stat().st_size > 32_000:
            raise ValueError("Instruction document exceeds comparison budget")
        instructions[arm] = source.read_text(encoding="utf-8-sig")
    meta = _parse_frontmatter(instructions["baseline"])
    candidate = _parse_frontmatter(instructions["candidate"])
    if meta.get("type") == "workflow" and not meta.get("schema_version"):
        # Permit an additional handoff, never removal or reordering of existing gates.
        old_steps, new_steps = meta.pop("steps", []), candidate.pop("steps", [])
        if (not isinstance(new_steps, list) or not isinstance(old_steps, list) or not old_steps
                or not all(isinstance(step, str) for step in new_steps)
                or len(new_steps) != len(set(new_steps)) or len(new_steps) > 32
                or [step for step in new_steps if step in old_steps] != old_steps):
            raise ValueError("Keep all existing steps in order")
    if (meta.get("type") not in ("role", "policy", "workflow")
            or meta != candidate or instructions["baseline"] == instructions["candidate"]):
        raise ValueError("Compare distinct instructions without changing authority")
    role, workflow = validate_slug(args.role), validate_slug(args.workflow)
    packs, injection = _prepare(org, Path(*path.parts[1:]), instructions, role, workflow, route)
    dev = review_replay.load_dev_cases(org.data_dir, org.org_id)
    targets = set(spec["target_case_ids"])
    if not targets or not targets.issubset({c["id"] for c in dev}):
        raise ValueError("Select at least one known development case")
    scorer = digest([Path(file).read_text(encoding="utf-8") for file in (__file__, routing.__file__)])
    binding = digest([spec, instructions, packs, role, workflow, injection, scorer, args.holdout_digest, args.model, args.repeats,
                      [review_replay.checker_fingerprint(c) for c in dev]])
    confirmation = holdout_loader is not None
    stage = "holdout" if confirmation else "dev"
    key = _reserve(org.data_dir, org.org_id, binding, stage, budget)
    cases = dev
    if confirmation:
        if frozen_manifest() != args.holdout_digest:
            raise ValueError("Frozen confirmation suite changed")
        cases = holdout_loader()
        if frozen_manifest() != args.holdout_digest:
            raise ValueError("Frozen confirmation suite changed")
        if (set(c["family"] for c in dev) & set(c["family"] for c in cases)
                or set(c["id"] for c in dev) & set(c["id"] for c in cases)):
            raise ValueError("Holdout cases must be independent of development families")
    result = compare(cases, packs, args.model, args.repeats, targets, invoke,
                     load_prices(org.data_dir), confirmation=confirmation)
    for arm in _ARMS:
        result[arm]["revision"] = hashlib.sha256(instructions[arm].encode()).hexdigest()
    result.update(at=review_replay.utc_now(), model=args.model, repeats=args.repeats,
                  injection=injection, scorer=scorer, holdout_digest=args.holdout_digest, role=role, workflow=workflow,
                  hypothesis=spec["id"], binding=binding,
                  cases_digest=digest([review_replay.checker_fingerprint(c) for c in cases]))
    with _registry(org.data_dir) as db:
        db.execute("UPDATE reports SET result=? WHERE id=? AND org=? AND binding=?",
                   (json.dumps(result), key, org.org_id, binding))
    return result


def command(args, **kwargs) -> int:
    try:
        report = run_comparison(args, **kwargs)
    except (OSError, RuntimeError, ValueError, sqlite3.Error, experiment_registry.RegistryError) as exc:
        if str(exc) == "HOLDOUT_BUDGET_EXHAUSTED":
            print("HOLDOUT_BUDGET_EXHAUSTED")
            return 3
        print(f"Comparison failed ({type(exc).__name__}). Check input approval, document, cases and runner.")
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report["decision"] in {"eligible", "confirmed"} else 1
