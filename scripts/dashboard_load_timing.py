"""Measure the dashboard's Python data paths using disposable synthetic organizations.

The default run uses roughly 1 GB of temporary disk space and includes one shared
two-minute wait. It prints the JSON report to standard output on completion.
Timings exclude HTTP and dashboard middleware, browser rendering, network
transfer, gzip compression, and result validation.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from pipeline.export_ui import export_ui
from pipeline.live_catalog import project_request
from pipeline.org_context import resolve_org


RETURN_SECONDS = 120
SESSION_COUNTS = (5, 400)
EVIDENCE_ENTRIES = (2200, 3400, 4900)
EVIDENCE_MODES = ("full", "reduced")
SIBLING = "timing-sibling"
WORKFLOW = "timing-delivery"
STAMP = "2026-01-01T12:00:00Z"
OPERATIONS = ("catalog", "workflow", "report_export")


@dataclass(frozen=True)
class Fixture:
    code_root: Path
    org_id: str
    session_count: int
    evidence: str

    @property
    def org_root(self) -> Path:
        return self.code_root / "orgs" / self.org_id

    @property
    def data_dir(self) -> Path:
        return self.org_root / "data"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _document(path: Path, *, doc_id: str, kind: str, **fields) -> None:
    frontmatter = {
        "id": doc_id, "type": kind, "source": "fixture", "owner": "fixture",
        "confidence": 1.0, "effective_from": "2025-01-01", **fields,
    }
    _write(path, f"---\n{json.dumps(frontmatter)}\n---\nSynthetic dashboard timing fixture.\n")


def _role(org_id: str) -> str:
    return f"role-{org_id}"


def _session_id(index: int) -> str:
    return f"timing-session-{index:04d}"


def _organization(code_root: Path, org_id: str) -> Path:
    root = code_root / "orgs" / org_id
    role = _role(org_id)
    _write(root / "org.yaml", json.dumps({
        "id": org_id, "name": org_id, "default_workflow": WORKFLOW, "active_roles": [role],
        "teams": [{"id": "timing-team", "name": "Timing team", "role_ids": [role],
                   "workflow_ids": [WORKFLOW]}],
    }))
    _document(root / "knowledge" / f"{role}.md", doc_id=role, kind="role")
    _document(root / "knowledge" / "workflows" / f"{WORKFLOW}.md", doc_id=WORKFLOW,
              kind="workflow", steps=[role])
    suite = root / "evals" / "injection_suite"
    _document(suite / "fixtures" / "timing" / f"{role}.md", doc_id=role, kind="role")
    _write(suite / "cases" / "timing.yaml", json.dumps({"cases": [{
        "id": "timing-injection", "kind": "injection", "tier": 1, "split": "dev", "tags": [],
        "role_id": role, "task": "Check the synthetic dashboard fixture", "budget_notes": 2,
        "knowledge_dir": "fixtures/timing", "gold_injected": [role], "gold_omitted": [],
    }]}))
    return root / "data"


def _git_snapshot(session: int, stage: str, files: int, project: Path) -> dict:
    dirty, index = {}, {}
    seed = f"timing-{session}-{stage}"
    for number in range(files):
        file = f"src/modules/module-{number // 120:03d}/generated/component-{number:05d}.py"
        blob = hashlib.sha256(f"timing-blob-{number}".encode()).hexdigest()[:40]
        dirty[file] = hashlib.sha256(f"{seed}-{file}".encode()).hexdigest()
        index[file] = [" M", f"100644 {blob} 0"]
    return {
        "head_sha": hashlib.sha256(seed.encode()).hexdigest()[:40], "worktree_root": str(project),
        "dirty": dirty, "index" if stage == "passed" else "worktree_index": index,
    }


def _write_session(data_dir: Path, org_id: str, session_id: str, **evidence) -> None:
    _write(data_dir / "role-sessions" / f"{session_id}.json", json.dumps({
        "org_id": org_id, "session_id": session_id, "workflow_id": WORKFLOW,
        "role_id": _role(org_id), "updated_at": STAMP, "step": 0, "turn": 1,
        "task": f"Review the generated component for {session_id}", "injected_ids": [_role(org_id)],
        **evidence,
    }, indent=2, sort_keys=True))


def _turn(org_id: str, session_id: str, turn: int = 1) -> dict:
    return {
        "org_id": org_id, "session_id": session_id, "id": f"run-{session_id}-{turn}", "turn": turn,
        "agent_id": _role(org_id), "task_id": f"Check {session_id}", "timestamp": STAMP,
        "passed": True, "score": 1.0, "spans": [{"event": "span_end", "name": "role_pack",
                                                    "span_id": "timing-pack", "injected_ids": [_role(org_id)]}],
    }


def _make_fixture(directory: Path, count: int, evidence: str, entries: tuple[int, ...]) -> Fixture:
    fixture = Fixture(directory / "code", f"timing-{count}", count, evidence)
    data = _organization(fixture.code_root, fixture.org_id)
    sibling = _organization(fixture.code_root, SIBLING)
    project = fixture.code_root / "projects" / "synthetic"
    project.mkdir(parents=True)
    turns = []
    for index in range(count):
        sid = _session_id(index)
        hashes = {}
        if evidence == "full":
            files = entries[index % len(entries)]
            hashes = {
                "git_baseline": _git_snapshot(index, "baseline", files, project),
                "studio_passed_snapshot": _git_snapshot(index, "passed", files, project),
            }
        _write_session(data, fixture.org_id, sid, **hashes)
        turns.append(_turn(fixture.org_id, sid))
    # One decoy tests org_id filtering and the other tests directory confinement.
    # A foreign turn uses a real session ID to catch accidental joins as well.
    _write_session(data, SIBLING, "timing-foreign-record")
    _write_session(sibling, fixture.org_id, "timing-sibling-record")
    turns.append(_turn(SIBLING, _session_id(0), 2))
    _write(data / "role-runs.jsonl", "".join(json.dumps(turn) + "\n" for turn in turns))
    _write(sibling / "role-runs.jsonl", json.dumps(_turn(fixture.org_id, "timing-sibling-record")) + "\n")
    return fixture


def _tree_hashes(root: Path) -> dict[str, str]:
    hashes = {}
    for path in root.rglob("*"):
        if path.is_file():
            with path.open("rb") as stream:
                hashes[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


def _sizes(payload: bytes) -> dict[str, int]:
    return {"raw_bytes": len(payload), "gzip_bytes": len(gzip.compress(payload, mtime=0))}


def _json_body(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _validate_knowledge(fixture: Fixture, rows: list[dict]) -> None:
    if sorted(row["id"] for row in rows) != sorted((_role(fixture.org_id), WORKFLOW)):
        raise ValueError(f"Unexpected knowledge rows for {fixture.org_id}")


def _validate_workflow(fixture: Fixture, workflow: dict) -> dict:
    expected = {_session_id(index) for index in range(fixture.session_count)}
    sessions = workflow["sessions"]
    if len(sessions) != len(expected) or {row["session_id"] for row in sessions} != expected:
        raise ValueError(f"Unexpected session IDs for {fixture.org_id}")
    for row in sessions:
        sid = row["session_id"]
        if row["role_id"] != _role(fixture.org_id) or [turn["id"] for turn in row["turns"]] != [f"run-{sid}-1"]:
            raise ValueError(f"Unexpected role or turns for {fixture.org_id}/{sid}")
    return {key: value for key, value in workflow.items() if key != "generated_at"}


def _measure(fixture: Fixture, operation: str, dest: Path, clock: Callable[[], float]) -> tuple[dict, dict, float]:
    start = clock()
    if operation == "report_export":
        export_ui(dest, org=resolve_org(fixture.code_root, fixture.org_id), skip_usage=True)
        end = clock()
        files = {path.name: path.read_bytes() for path in sorted(dest.glob("*.json"))}
        if "usage.json" in files:
            raise ValueError("Usage data entered the offline report export")
        benchmark = json.loads(files["injection_benchmark.json"])
        if benchmark.get("total_cases") != 1 or not benchmark["gate"]["passed"]:
            raise ValueError("The synthetic injection fixture did not pass")
        _validate_knowledge(fixture, json.loads(files["knowledge.json"]))
        workflow = _validate_workflow(fixture, json.loads(files["workflow.json"]))
        traces = json.loads(files["traces.json"])
        expected_traces = {f"run-{_session_id(index)}-1" for index in range(fixture.session_count)}
        live_traces = [row for row in traces if row["source"] == "live_session"]
        if len(live_traces) != len(expected_traces) or {row["id"] for row in live_traces} != expected_traces:
            raise ValueError(f"Unexpected live traces for {fixture.org_id}")
        sizes = {name: _sizes(payload) for name, payload in files.items()}
        totals = {key: sum(size[key] for size in sizes.values()) for key in ("raw_bytes", "gzip_bytes")}
        return {"elapsed_ms": (end - start) * 1000, **totals, "files": sizes}, workflow, end

    projection = project_request(fixture.code_root, {"org": fixture.org_id, "kind": operation})
    body = _json_body(projection)
    end = clock()
    if operation == "catalog":
        _validate_knowledge(fixture, projection["knowledge"])
        catalog = projection["workflow"]
        if "sessions" in catalog or "managed_runs" in catalog:
            raise ValueError("Workflow history entered the catalog projection")
        result = {**projection, "workflow": {key: value for key, value in catalog.items() if key != "generated_at"}}
    else:
        result = _validate_workflow(fixture, projection)
    return {"elapsed_ms": (end - start) * 1000, **_sizes(body)}, result, end


def _record_sizes(fixture: Fixture) -> dict[str, int]:
    sizes = [(fixture.data_dir / "role-sessions" / f"{_session_id(index)}.json").stat().st_size
             for index in range(fixture.session_count)]
    return {"min_bytes": min(sizes), "max_bytes": max(sizes), "total_bytes": sum(sizes)}


def run_baseline(
    *, session_counts: tuple[int, ...] = SESSION_COUNTS, evidence_entries: tuple[int, ...] = EVIDENCE_ENTRIES,
    clock: Callable[[], float] = time.perf_counter, sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Run one first/repeat/return sample per operation and fixture."""
    with TemporaryDirectory(prefix="rr-dashboard-timing-") as folder:
        root = Path(folder).resolve()
        fixtures = [_make_fixture(root / f"{count}-{mode}", count, mode, evidence_entries)
                    for count in session_counts for mode in EVIDENCE_MODES]
        before = {fixture: _tree_hashes(fixture.code_root) for fixture in fixtures}
        baseline = {}
        cases = []
        repeat_ends = {}
        for fixture in fixtures:
            sizes = _record_sizes(fixture)
            if fixture.evidence == "full" and evidence_entries == EVIDENCE_ENTRIES and not (
                1_000_000 <= sizes["min_bytes"] <= sizes["max_bytes"] <= 3_000_000
            ):
                raise ValueError(f"Full records fell outside 1–3 MB for {fixture.org_id}")
            samples = {operation: {} for operation in OPERATIONS}
            cases.append({"sessions": fixture.session_count, "evidence": fixture.evidence,
                          "records": sizes, "samples": samples})
            for operation in OPERATIONS:
                for phase in ("first", "repeat"):
                    dest = fixture.code_root.parent / f"reports-{phase}"
                    sample, projection, end = _measure(fixture, operation, dest, clock)
                    samples[operation][phase] = sample
                    key = (fixture.session_count, "catalog" if operation == "catalog" else "workflow")
                    if baseline.setdefault(key, projection) != projection:
                        raise ValueError(f"Projection changed with evidence mode, phase or operation: {key}")
                repeat_ends[fixture, operation] = end

        wait_start = clock()
        sleep(RETURN_SECONDS)
        waited = clock() - wait_start
        if waited < RETURN_SECONDS:
            raise ValueError("The shared return wait was shorter than 120 seconds")

        for fixture, case in zip(fixtures, cases, strict=True):
            for operation in OPERATIONS:
                dest = fixture.code_root.parent / "reports-return"
                return_start = clock()
                sample, projection, _ = _measure(fixture, operation, dest, clock)
                key = (fixture.session_count, "catalog" if operation == "catalog" else "workflow")
                if baseline[key] != projection:
                    raise ValueError(f"Projection changed after the shared wait: {key}")
                case["samples"][operation]["return"] = {
                    **sample, "seconds_since_repeat": return_start - repeat_ends[fixture, operation],
                }

        for fixture, hashes in before.items():
            if _tree_hashes(fixture.code_root) != hashes:
                raise ValueError(f"Fixture files changed during measurement: {fixture.org_id}/{fixture.evidence}")

    if root.exists():
        raise RuntimeError("Temporary dashboard fixtures were not removed")
    return {
        "scope": "Offline Python execution and payload sizes for synthetic named organizations",
        "timing": "First and repeat calls share a process and may use OS file caches; gzip and validation are untimed",
        "report_sizes": "Sum of independently gzipped JSON files from a fresh export directory for each sample",
        "return_wait_seconds": waited,
        "checks": {"session_counts_and_org_isolation": True, "equivalent_projections": True,
                   "fixture_hashes_unchanged": True, "temporary_files_removed": True},
        "cases": cases,
    }


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(run_baseline(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
