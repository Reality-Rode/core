"""Exercise studio routing and evals through the named organization export."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from pipeline.authoring import preview_proposal
from pipeline.export_ui import main as export_main
from pipeline.injection_benchmark import SuiteSchemaError, load_suite
from pipeline.org_context import resolve_org
from pipeline.orgs import create

ROOT = Path(__file__).resolve().parents[3]
STUDIO_ROLES = {
    "role-producer",
    "role-game-designer",
    "role-gameplay-engineer",
    "role-ui-effects-artist",
    "role-qa-tester",
    "role-reviewer",
    "role-security-reviewer",
}


@pytest.fixture
def studio(tmp_path):
    root = tmp_path / "engine"
    target = tmp_path / "game"
    subprocess.run(
        ["git", "clone", "--quiet", "--shared", "--no-checkout", str(ROOT), str(root)],
        check=True,
    )
    subprocess.run(["git", "init", "--quiet", str(target)], check=True)
    template = "game-dev-studio"
    shutil.copytree(ROOT / "templates" / template, root / "templates" / template)
    create(root, "pilot-studio", "Pilot Studio", template=template, target_repo=str(target))
    return resolve_org(root, "pilot-studio")


def _export(studio, dest):
    assert export_main([
        "--repo", str(studio.code_root), "--org", studio.org_id, "--out", str(dest),
    ]) == 0


def _read_export(dest, filename):
    return json.loads((dest / filename).read_text(encoding="utf-8"))


def test_studio_export_routes_real_tickets_and_evaluates_every_role(studio, tmp_path):
    # Contaminate the disposable workspace to prove the manifest constrains evaluation.
    shutil.copyfile(
        ROOT / "knowledge" / "roles" / "role-implementer.md",
        studio.knowledge_dir / "roles" / "role-implementer.md",
    )
    default_traces = studio.code_root / "traces"
    default_traces.mkdir()
    (default_traces / "policy-spans.jsonl").write_text(
        json.dumps({"trace_id": "private-default-trace", "event": "trace_start"}) + "\n",
        encoding="utf-8",
    )

    out = tmp_path / "dashboard"
    _export(studio, out)
    report = _read_export(out, "injection_benchmark.json")
    evals = _read_export(out, "evals.json")
    traces = _read_export(out, "traces.json")
    workflow = _read_export(out, "workflow.json")

    assert workflow["workflow_id"] == "game-delivery"
    assert workflow["role_id"] == "role-producer"
    assert {step["role_id"] for step in workflow["steps"]} == STUDIO_ROLES
    assert report["gate"]["passed"], report["gate"]
    assert report["holdout_ratio"] >= 0.20
    suite = load_suite(studio.org_root / studio.manifest.evals.injection_suite)
    assert all(case["knowledge_dir"] is None for case in suite)
    assert {row["id"] for row in report["cases"]} == {case["id"] for case in suite}
    for tag in ("natural-ticket", "explicit-role"):
        results = [row for row in report["cases"] if tag in row["tags"] and row["split"] == "dev"]
        assert {row["expected"] for row in results} == STUDIO_ROLES
        assert all(row["passed"] and row["actual"] == row["expected"] for row in results), results
    assert all(row["actual"] != "role-implementer" for row in report["cases"])
    excluded = next(row for row in report["cases"] if "excluded-role" in row["tags"])
    assert excluded["passed"] and excluded["actual"] == excluded["expected"] == "REFUSE_ROLE"

    axes = STUDIO_ROLES | {"unknown"}
    matrix = report["routing"]["confusion_matrix"]
    assert set(report["routing"]["roles"]) == set(matrix) == axes
    assert all(set(row) == axes for row in matrix.values())
    assert sum(sum(row.values()) for row in matrix.values()) == report["routing"]["n"]
    assert all(matrix[role][role] >= 2 for role in STUDIO_ROLES)
    assert matrix["unknown"]["unknown"] >= 2

    cases_by_role = {role: [] for role in STUDIO_ROLES}
    for row in evals:
        if row["agent_id"] in cases_by_role:
            cases_by_role[row["agent_id"]].append(row)
    traces_by_id = {row["id"]: row for row in traces}
    for role in STUDIO_ROLES:
        contract = traces_by_id[f"injector-{role}-studio-contract"]
        assert contract["passed"]
        assert any(row["passed"] and row["task_id"] == contract["task_id"] for row in cases_by_role[role])
        assert contract["spans"][0]["injected_ids"][0] == role
        assert "policy-studio-authorization" in contract["spans"][0]["injected_ids"]
    assert not any(row["agent_id"] == "role-implementer" for row in evals + traces)
    assert all("role-implementer" not in span.get("injected_ids", []) for row in traces for span in row["spans"])
    assert "injector-feature-delivery-on-complete-pr-changelist" not in traces_by_id
    assert "private-default-trace" not in traces_by_id


@pytest.mark.parametrize("kind, name", [("role", "role-gameplay-engineer"), ("workflow", "game-delivery"), ("role", "role-new")])
def test_a_preview_skips_checks_for_parts_the_studio_left_out(studio, kind, name):
    live = studio.knowledge_dir / f"{kind}s" / f"{name}.md"
    text = live.read_text(encoding="utf-8") if live.is_file() else (
        "---\nid: role-new\ntype: role\nsource: internal\nowner: system\nconfidence: 0.9\neffective_from: 2026-01-01\nrequired_ids: []\n---\nDo new work.\n")
    summary = preview_proposal(kind=kind, target_id=name, artifact_markdown=text + "\nOne more line.\n",
                               knowledge_dir=studio.knowledge_dir, evals_dir=studio.evals_dir / "roles", org=studio)["dry_run_summary"]
    assert summary["before_passed"] == summary["before_total"]
    assert summary["after_passed"] == summary["after_total"] and not summary["newly_failing"]
    assert ("role-new" in summary["affected_roles"] and summary["after_total"] > summary["before_total"]) is (name == "role-new")


def test_studio_exports_failed_checks_and_router_errors(studio, tmp_path):
    sidecar = studio.evals_dir / "roles" / "role-gameplay-engineer.yaml"
    spec = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    spec["cases"][0]["expect_injected"].append("policy-missing-for-control")
    sidecar.write_text(yaml.safe_dump(spec), encoding="utf-8")
    (studio.knowledge_dir / "workflows" / "game-delivery.md").unlink()

    out = tmp_path / "dashboard"
    _export(studio, out)
    failed_trace = next(
        row for row in _read_export(out, "traces.json")
        if row["id"] == "injector-role-gameplay-engineer-studio-contract"
    )
    failed_eval = next(
        row for row in _read_export(out, "evals.json") if row["task_id"] == failed_trace["task_id"]
    )
    assert failed_eval["passed"] is False
    assert failed_trace["passed"] is False
    assert "policy-missing-for-control" in failed_trace["reason"]
    report = _read_export(out, "injection_benchmark.json")
    assert report["gate"]["passed"] is False
    assert report["routing"]["abstain_accuracy"] == 0.0
    assert not any(row["passed"] for row in report["cases"])


def test_named_suite_cannot_route_using_knowledge_outside_fixtures(studio):
    suite_dir = studio.org_root / studio.manifest.evals.injection_suite
    cases_path = suite_dir / "cases" / "routing.yaml"
    spec = yaml.safe_load(cases_path.read_text(encoding="utf-8"))
    spec["cases"][0]["knowledge_dir"] = "../../knowledge"
    cases_path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(SuiteSchemaError, match="escapes fixtures"):
        load_suite(suite_dir)
