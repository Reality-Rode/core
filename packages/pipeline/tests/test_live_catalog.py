import io
import json

import pytest

from pipeline import economics, export_ui, live_catalog, usage
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import WorkflowController


def _write_document(path, metadata, content):
    metadata = {
        "source": "fixture", "owner": "fixture", "confidence": 1.0,
        "effective_from": "2025-01-01", **metadata,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{json.dumps(metadata)}\n---\n{content}\n", encoding="utf-8")


@pytest.fixture
def organizations(tmp_path):
    for org_id in ("default", "studio"):
        root = tmp_path if org_id == "default" else tmp_path / "orgs" / org_id
        knowledge = root / "knowledge"
        role_id = f"role-{org_id}"
        _write_document(knowledge / f"{role_id}.md", {"id": role_id, "type": "role"}, f"Role for {org_id}.")
        _write_document(knowledge / "workflows/managed.md", {
            "id": "managed", "type": "workflow", "schema_version": 2, "default": True,
            "steps": [{
                "step_id": "first", "role_id": role_id, "required_policy_ids": [], "exclusive_paths": [],
                "output_contract": "report", "required_checks": ["artifact-nonempty"], "attempt_limit": 2,
            }],
            "budgets": {
                "max_corrective_retries_per_edge": 2, "max_rejection_events": 4, "max_transport_retries": 2,
            },
            "completion": {"hook_id": "none", "require_all_steps_accepted": True},
        }, "Managed fixture.")
        if org_id == "studio":
            (root / "org.yaml").write_text(json.dumps({
                "id": org_id, "name": "Stúdio", "default_workflow": "managed", "active_roles": [role_id],
                "teams": [{"id": "studio-team", "name": "Studio", "role_ids": [role_id], "workflow_ids": ["managed"]}],
            }), encoding="utf-8")
        data = root / "data"
        sessions = data / "role-sessions"
        sessions.mkdir(parents=True)
        for session_org in ("default", "studio"):
            (sessions / f"{session_org}.json").write_text(json.dumps({
                "org_id": session_org, "session_id": f"{session_org}-session",
                "role_id": f"role-{session_org}", "workflow_id": "managed",
            }), encoding="utf-8")
        controller = WorkflowController(
            organization_id=org_id, repository=root, knowledge_dir=knowledge,
            data_dir=data, default_workflow_id="managed",
        )
        controller.start(f"{org_id}-run", "Verify the live workflow projection")
    return tmp_path


@pytest.mark.parametrize("org_id", ["default", "studio"])
def test_live_projections_match_generated_dashboard(organizations, tmp_path, monkeypatch, org_id):
    monkeypatch.setattr(usage, "collect", lambda *args, **kwargs: {})
    output = tmp_path / f"output-{org_id}"
    org = resolve_org(organizations, org_id)
    # This checkout fixture has one data directory and no default team settings or templates.
    # An explicit data directory leaves the fixture's expected projection intact.
    export_options = {"data_dir": org.data_dir} if org_id == "default" else {}
    export_ui.export_ui(output, org=org, **export_options)

    generated_workflow = json.loads((output / "workflow.json").read_text(encoding="utf-8"))
    generated_knowledge = json.loads((output / "knowledge.json").read_text(encoding="utf-8"))
    assert generated_knowledge
    catalog = live_catalog.project_request(organizations, {"kind": "catalog", "org": org_id})
    workflow = live_catalog.project_request(organizations, {"kind": "workflow", "org": org_id})

    assert set(catalog) == {"workflow", "knowledge"}
    assert catalog["workflow"].pop("generated_at").endswith("Z")
    assert workflow.pop("generated_at").endswith("Z")
    generated_workflow.pop("generated_at")
    assert workflow == generated_workflow
    assert catalog["workflow"] == {
        key: value for key, value in generated_workflow.items()
        if key in {"team_maps", "teams", "workflow_assignment_team_ids", "workflows", "default_workflow"}
    }
    assert catalog["knowledge"] == [
        {key: value for key, value in row.items() if key != "consult_count"} for row in generated_knowledge
    ]
    assert {row["session_id"] for row in workflow["sessions"]} == {f"{org_id}-session"}
    assert {row["run_id"] for row in workflow["managed_runs"]} == {f"{org_id}-run"}


def _exchange(root, *lines):
    responses = io.BytesIO()
    live_catalog.serve(root, io.BytesIO(b"\n".join(lines) + b"\n"), responses)
    return [json.loads(line) for line in responses.getvalue().decode("ascii").splitlines()]


def test_orgs_omits_corrupt_siblings_and_updates_when_an_org_is_deleted(organizations):
    corrupt = organizations / "orgs" / "broken"
    corrupt.mkdir()
    (corrupt / "org.yaml").write_text("invalid: [", encoding="utf-8")
    orgs = b'{"kind":"orgs"}'
    studio = b'{"kind":"catalog","org":"studio"}'
    listing, catalog = _exchange(organizations, orgs, studio)
    assert listing == {"ok": True, "data": [
        {"id": "default", "name": "Default"}, {"id": "studio", "name": "Stúdio"},
    ]}
    assert catalog["ok"] is True

    (organizations / "orgs/studio/org.yaml").unlink()
    assert _exchange(organizations, studio, orgs) == [
        {"ok": False, "error": "unavailable"},
        {"ok": True, "data": [{"id": "default", "name": "Default"}]},
    ]


def test_workflow_history_survives_a_retired_definition(organizations):
    sessions = organizations / "orgs/studio/data/role-sessions"
    (sessions / "retired.json").write_text(json.dumps({
        "org_id": "studio", "session_id": "retired", "workflow_id": "removed-workflow",
        "role_id": "role-studio",
    }), encoding="utf-8")
    result, = _exchange(organizations, b'{"kind":"workflow","org":"studio"}')
    assert result["ok"]
    sessions = {row["session_id"]: row for row in result["data"]["sessions"]}
    assert sessions["retired"]["role_id"] == "role-studio"
    assert sessions["retired"]["steps"] == []
    assert sessions["studio-session"]["steps"][0]["role_id"] == "role-studio"


def test_bad_legacy_definitions_do_not_hide_other_catalog_entries(organizations):
    knowledge = organizations / "orgs/studio/knowledge"
    for name, steps in (("broken", []), ("scalar", 42)):
        _write_document(knowledge / f"workflows/{name}.md", {
            "id": name, "type": "workflow", "steps": steps,
        }, "Invalid legacy definition.")

    result, = _exchange(organizations, b'{"kind":"catalog","org":"studio"}')
    assert result["ok"]
    catalog = result["data"]
    assert [row["id"] for row in catalog["workflow"]["workflows"]] == ["managed"]
    assert [row["id"] for row in catalog["workflow"]["teams"]] == ["studio-team"]
    assert "role-studio" in {row["id"] for row in catalog["knowledge"]}


def test_usage_and_full_reports_can_be_exported_independently(organizations, tmp_path, monkeypatch):
    org = resolve_org(organizations, "studio")
    output = tmp_path / "usage-output"
    payload = {"rows": [], "missing": ["studio-only"], "pricing": []}

    def collect(root, *, org_id, data_dir, keep_receipts):
        assert (root, org_id, data_dir) == (organizations, "studio", org.data_dir)
        return payload

    def unexpected(*args, **kwargs):
        pytest.fail("Export invoked work outside the requested report mode")

    with monkeypatch.context() as usage_only:
        usage_only.setattr(usage, "collect", collect)
        usage_only.setattr(export_ui, "export_ui", unexpected)
        assert export_ui.main([
            "--repo", str(organizations), "--org", "studio", "--out", str(output), "--usage-only",
        ]) == 0
    assert list(output.iterdir()) == [output / "usage.json"]
    assert json.loads((output / "usage.json").read_text(encoding="utf-8")) == payload

    monkeypatch.setattr(usage, "collect", unexpected)
    assert export_ui.main([
        "--repo", str(organizations), "--org", "studio", "--out", str(output), "--skip-usage",
    ]) == 0
    assert (output / "metrics.json").is_file()
    assert json.loads((output / "usage.json").read_text(encoding="utf-8")) == payload


def test_usage_only_can_include_paired_economics_for_selected_org(organizations, tmp_path, monkeypatch):
    org = resolve_org(organizations, "studio")
    output = tmp_path / "paired-output"
    usage_payload = {"rows": [], "missing": [], "pricing": []}
    economics_payload = [{"task_id": "safe", "cost": 0.5}]

    def collect(root, *, org_id, data_dir, keep_receipts):
        assert (root, org_id, data_dir) == (organizations, "studio", org.data_dir)
        return usage_payload

    def export(root, shared):
        assert (root, shared) == (org.data_dir, organizations / "data")
        return economics_payload

    monkeypatch.setattr(usage, "collect", collect)
    monkeypatch.setattr(economics, "export_economics", export)
    monkeypatch.setattr(export_ui, "export_ui", lambda *a, **k: pytest.fail("full export was invoked"))
    assert export_ui.main([
        "--repo", str(organizations), "--org", "studio", "--out", str(output),
        "--usage-only", "--include-economics",
    ]) == 0
    assert {path.name for path in output.iterdir()} == {"usage.json", "economics.json"}
    assert json.loads((output / "usage.json").read_text(encoding="utf-8")) == usage_payload
    assert json.loads((output / "economics.json").read_text(encoding="utf-8")) == economics_payload


@pytest.mark.parametrize("args", [
    ["--include-economics"],
    ["--include-economics", "--skip-usage"],
])
def test_include_economics_requires_usage_only(args):
    with pytest.raises(SystemExit) as error:
        export_ui.main(args)
    assert error.value.code == 2


def test_requests_skip_unneeded_history_and_reports_and_reload_changed_knowledge(organizations, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Live request invoked work outside the requested projection")

    for name in ("role_injection_records", "role_injection_traces", "run_injection_benchmark", "export_ui"):
        monkeypatch.setattr(export_ui, name, unexpected)
    monkeypatch.setattr(usage, "collect", unexpected)

    with monkeypatch.context() as catalog_only:
        for name in (
            "discover_data_dirs", "load_managed_workflow_traces", "load_workflow_runs", "project_workflow_history",
        ):
            catalog_only.setattr(live_catalog, name, unexpected)
        request = b'{"kind":"catalog","org":"default"}'
        before, = _exchange(organizations, request)
        assert before["ok"]
        _write_document(
            organizations / "knowledge/new-policy.md", {"id": "new-policy", "type": "policy"},
            "New guidance. DEMO_TOKEN=example-value",
        )
        after, = _exchange(organizations, request)
    row, = (row for row in after["data"]["knowledge"] if row["id"] == "new-policy")
    assert row["content"] == "New guidance. DEMO_TOKEN=[REDACTED]"
    assert all(row["id"] != "new-policy" for row in before["data"]["knowledge"])

    monkeypatch.setattr(live_catalog, "project_knowledge", unexpected)
    workflow, = _exchange(organizations, b'{"kind":"workflow","org":"default"}')
    assert workflow["ok"]
    assert {row["run_id"] for row in workflow["data"]["managed_runs"]} == {"default-run"}


def test_bad_or_oversized_requests_get_one_generic_error_and_preserve_framing(organizations, monkeypatch):
    def corrupt_catalog(*args, **kwargs):
        raise ValueError("local filesystem diagnostic")

    monkeypatch.setattr(live_catalog, "load_workflows_catalog", corrupt_catalog)
    responses = _exchange(
        organizations,
        b"[bad json",
        b'{"kind":"workflow","org":"../studio"}',
        b'{"kind":"catalog","org":"default","repo":"anywhere"}',
        b'{"kind":"catalog","org":"default"}',
        b" " * 9000,
        b'{"kind":"orgs"}',
    )
    assert responses[:-1] == [{"ok": False, "error": "unavailable"}] * 5
    assert responses[-1]["ok"] is True


def test_saved_titles_are_listed_for_every_document_type(tmp_path):
    from pipeline.live_catalog import project_knowledge

    for kind in ("policy", "role", "procedure", "fact"):
        (tmp_path / f"{kind}.md").write_text(
            f"---\nid: sample-{kind}\ntype: {kind}\ntitle: My {kind}\nsource: studio\nowner: team\nconfidence: 0.9\n"
            "effective_from: 2026-01-01\n---\nText.\n", encoding="utf-8")
    assert {row["id"]: row["title"] for row in project_knowledge(tmp_path)} == {
        f"sample-{kind}": f"My {kind}" for kind in ("policy", "role", "procedure", "fact")}
