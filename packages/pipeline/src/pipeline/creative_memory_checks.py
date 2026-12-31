"""Run offline creative memory controls against disposable synthetic scopes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


_TOPIC = "synthetic-topic"
_OPERATOR_ENV = "RR_WORKFLOW_OPERATOR_TOKEN"
_STATUS_BASE = 40
_CONTROLS = (
    ("creative-memory-scope-isolation", "The offline scope isolation control failed."),
    ("creative-memory-withdrawal", "The offline withdrawal control failed."),
    ("creative-memory-retrieval", "The offline retrieval control failed."),
    ("creative-memory-permission", "The offline permission control failed."),
)
# Each synthetic example has a pair, a topic and a brief.
_SAVED = (
    ("t1-r1", "dash-trail", "Keep the landing marker readable during a dash."),
    ("t1-r2", "dash-trail", "Keep the dash trail distinct from enemy attacks."),
    ("t2-r1", "camera", "Pull the camera back during group combat."),
    ("t2-r2", "camera", "Slow the camera drift behind the main menu."),
    ("t3-r1", "hud-contrast", "Keep health text readable over bright snow."),
    ("t4-r1", "jump-feel", "Hold the jump longer at its highest point."),
)
# Each question has the topic an operator would type and the pairs that answer it.
# The pairs were chosen from the briefs, so a shared topic can still be a false match.
_QUESTIONS = (
    ("dash-trail", {"t1-r1", "t1-r2"}),
    ("camera", {"t2-r1"}),
    ("hud-contrast", {"t3-r1"}),
    ("jump-feel", {"t4-r1"}),
    ("landing-marker", {"t1-r1"}),
    ("audio-mix", set()),
)
_CHILD = (
    "import sys\n"
    "sys.path[:0] = sys.argv[1:]\n"
    "from pipeline.creative_memory_checks import _child_status\n"
    "raise SystemExit(_child_status())\n"
)


def _manifest(engine: Path, organization: str, project: Path) -> None:
    directory = engine / "orgs" / organization
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "org.yaml").write_text(json.dumps({
        "id": organization, "name": organization, "target_repo": {"path": str(project)},
    }), encoding="utf-8")


def _example(pair_id: str = "t1-r1") -> dict:
    return {
        "plan_id": "1" * 64,
        "pair_id": pair_id,
        "topic": _TOPIC,
        "brief": "Synthetic creative brief",
        "applicability": "Synthetic comparison",
        "owner": "Synthetic operator",
        "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        "permission": {
            "plan_id": "1" * 64, "pair_id": pair_id,
            "granted_by": "Synthetic operator", "granted_at": datetime.now(UTC).isoformat(),
            "use": "operator-reference",
        },
        "reason": "Synthetic judgment",
        "preference": "A",
        "alternatives": {
            "A": {"revision": "a" * 40, "build_sha256": "b" * 64, "evidence_sha256": "c" * 64,
                  "accepted": True, "summary": "Synthetic A"},
            "B": {"revision": "d" * 40, "build_sha256": "e" * 64, "evidence_sha256": "f" * 64,
                  "accepted": False, "summary": "Synthetic B"},
        },
    }


def _store(engine: Path, organization: str):
    from .creative_memory import CreativeMemory
    from .org_context import resolve_org

    return CreativeMemory(resolve_org(engine, organization))


def _isolation(engine: Path, first_project: Path, second_project: Path) -> bool:
    created = _store(engine, "control-one").remember(_example())
    if _store(engine, "control-two").recall(_TOPIC) != []:
        return False
    _manifest(engine, "control-one", second_project)
    if _store(engine, "control-one").recall(_TOPIC) != []:
        return False
    _manifest(engine, "control-one", first_project)
    return [row["memory_id"] for row in _store(engine, "control-one").recall(_TOPIC)] == [created["memory_id"]]


def measure_retrieval(recall, questions) -> dict[str, int]:
    """Count relevant results, misses and false matches against labels chosen beforehand."""
    counts = {"relevant": 0, "found": 0, "missed": 0, "false_matches": 0, "unrelated_returned": 0}
    for topic, relevant in questions:
        returned = {row["pair_id"] for row in recall(topic)}
        counts["relevant"] += len(relevant)
        counts["found"] += len(returned & relevant)
        counts["missed"] += len(relevant - returned)
        counts["false_matches"] += len(returned - relevant)
        if not relevant:
            counts["unrelated_returned"] += len(returned)
    return counts


def _retrieval(engine: Path, _first_project: Path, _second_project: Path) -> bool:
    store = _store(engine, "control-one")
    for pair, topic, brief in _SAVED:
        store.remember({**_example(pair), "topic": topic, "brief": brief})
    _store(engine, "control-two").remember({**_example("t4-r3"), "topic": "dash-trail"})
    # Exact topics miss another wording and return everything that shares a topic.
    # A change to either count means retrieval changed and needs a new review.
    return measure_retrieval(_store(engine, "control-one").recall, _QUESTIONS) == {
        "relevant": 6, "found": 5, "missed": 1, "false_matches": 1, "unrelated_returned": 0,
    }


def _withdrawal(engine: Path, _first_project: Path, _second_project: Path) -> bool:
    from .creative_memory import CreativeMemoryError

    example = _example()
    store = _store(engine, "control-one")
    created = store.remember(example)
    memory_id = created["memory_id"]
    if [row["memory_id"] for row in store.recall(_TOPIC)] != [memory_id]:
        return False
    if store.withdraw(memory_id, created["version"]) != {
        "memory_id": memory_id, "version": created["version"] + 1, "status": "withdrawn",
    }:
        return False
    reopened = _store(engine, "control-one")
    if reopened.recall(_TOPIC) != []:
        return False
    try:
        reopened.remember({**example, "brief": "Edited synthetic brief"})
    except CreativeMemoryError as exc:
        return str(exc) == "This reviewed pair has already been used." and reopened.recall(_TOPIC) == []
    return False


def _permission(engine: Path, _first_project: Path, _second_project: Path) -> bool:
    from .creative_memory import CreativeMemoryError

    example = _example()
    granted = example["permission"]
    store = _store(engine, "control-one")
    for refused in (
        None, {**granted, "granted_by": "Someone else"}, {**granted, "use": "automated"},
        {**granted, "pair_id": "t1-r2"},
    ):
        try:
            store.remember({**example, "permission": refused})
        except CreativeMemoryError:
            continue
        return False
    if store.recall(_TOPIC) != []:
        return False
    store.remember(example)
    return [row["permission"] for row in _store(engine, "control-one").recall(_TOPIC)] == [granted]


def _child_probe(probe) -> bool:
    from . import workflow_access

    with TemporaryDirectory(prefix="creative-memory-fixture-") as directory:
        root = Path(directory).resolve()
        engine = root / "engine"
        first_project = root / "project-one"
        second_project = root / "project-two"
        profile = root / "profile"
        for path in (first_project, second_project, profile):
            path.mkdir(mode=0o700)
        _manifest(engine, "control-one", first_project)
        _manifest(engine, "control-two", first_project)

        token = secrets.token_hex(32)
        verifier = hashlib.sha256(token.encode("ascii")).hexdigest()
        expiry = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        scopes = (("control-one", first_project), ("control-two", first_project), ("control-one", second_project))
        access = profile / "workflow-access.json"
        access.touch(mode=0o600, exist_ok=False)
        access.write_text(json.dumps({
            "version": 1,
            "organizations": [
                {"organization_id": organization, "repository_id": str(project),
                 "operator_token_sha256": verifier, "enabled": True, "expires_at": expiry}
                for organization, project in scopes
            ],
        }), encoding="utf-8")
        # This override exists only in the disposable child process. The real
        # access checks still read and verify the synthetic rollout and token.
        with patch.object(workflow_access, "_profile_directory", return_value=profile):
            with patch.dict(os.environ, {_OPERATOR_ENV: token}):
                return probe(engine, first_project, second_project)


def _child_status() -> int:
    status = _STATUS_BASE
    for index, probe in enumerate((_isolation, _withdrawal, _retrieval, _permission)):
        try:
            if _child_probe(probe):
                status += 1 << index
        except Exception:
            # A setup or storage error fails the affected check without exposing diagnostics.
            continue
    return status


def _status() -> int:
    source = Path(__file__).resolve().parents[1]
    paths = [str(source)]
    packages = source.parent.parent
    if packages.name == "packages" and source.parent.name == "pipeline":
        paths.append(str(packages / "knowledge" / "src"))
    with TemporaryDirectory(prefix="creative-memory-control-") as directory:
        # These probes use only YAML. GitPython must not find or run Git if anything imports it.
        env = {
            "TMPDIR": directory,
            "TEMP": directory,
            "GIT_PYTHON_GIT_EXECUTABLE": str(Path(directory) / "disabled-git"),
            "GIT_PYTHON_REFRESH": "quiet",
        }
        if os.name == "nt" and "SystemRoot" in os.environ:
            env["SystemRoot"] = os.environ["SystemRoot"]
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", _CHILD, *paths], cwd=directory, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=15, check=False,
        )
    return result.returncode


def controls() -> list[dict]:
    """Return fixed evaluation rows containing only observed pass/fail results."""
    try:
        mask = _status() - _STATUS_BASE
    except (OSError, subprocess.SubprocessError):
        mask = -1
    rows = []
    for index, (task_id, fault) in enumerate(_CONTROLS):
        passed = 0 <= mask < 1 << len(_CONTROLS) and bool(mask & (1 << index))
        rows.append({
            "task_id": task_id, "agent_id": "creative-memory", "passed": passed,
            "score": float(passed), "faults": [] if passed else [fault], "timestamp": None,
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    rows = controls()
    print(json.dumps(rows, indent=2))
    return 0 if all(row["passed"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
