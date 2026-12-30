"""Exercise the host boundary with real workflow stores and synthetic project data."""
from datetime import UTC, datetime, timedelta
import hashlib
import json
from shutil import copytree

import pytest

from pipeline import session_hook, workflow_access, workflow_controller, workflow_engine
from pipeline.authoring import studio_workflow
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_guard import validate_broker_operations
from pipeline.workflow_store import digest
from test_workflow_access import _fixture
from test_workflow_controller import FixtureConnection


def _grant(content, run="ticket", **changes):
    return {
        "run_id": run, "role_id": "role-first", "step_id": "first", "agent_id": "role-first",
        "revision": 1, "attempt": 1, "path": "Assets/brief.txt",
        "sha256": hashlib.sha256(content.encode()).hexdigest(),
        "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(), **changes,
    }


def _configure(config, **updates):
    profile = json.loads(config.read_text(encoding="utf-8"))
    profile["organizations"][0].update(updates)
    config.write_text(json.dumps(profile), encoding="utf-8")


@pytest.fixture
def host(tmp_path, monkeypatch):
    root = tmp_path / "repository"
    root.mkdir()
    config = _fixture(root, monkeypatch)
    authority = tmp_path / "authority"
    monkeypatch.setattr(workflow_access, "_authority_root", lambda: authority)
    return root, config, authority


def _stage(authority, root, org, content):
    namespace = digest([org, str(root.resolve())]).removeprefix("sha256:")
    folder = authority / namespace / "project-inputs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / _grant(content)["sha256"]
    path.write_bytes(content.encode())
    return path


def _dispatch(controller, run="ticket", provider="mock"):
    binding = provider_binding(controller.organization_id, provider, "fixture")
    return controller.dispatch(run, expected_version=1, provider=binding)


def test_same_organization_cannot_reuse_another_repositorys_staged_bytes(host):
    root, config, authority = host
    other = root.with_name("other-repository")
    copytree(root, other)
    content = "STAGED-ONLY-FOR-FIRST-REPOSITORY"
    _stage(authority, root, "default", content)
    profile = json.loads(config.read_text(encoding="utf-8"))
    original, = profile["organizations"]
    profile["organizations"] = [
        {**original, "repository_id": str(repo.resolve()), "project_inputs": [_grant(content)]}
        for repo in (root, other)
    ]
    config.write_text(json.dumps(profile), encoding="utf-8")
    for repo in (root, other):
        controller = workflow_access.WorkflowAccess(resolve_org(repo)).controller(private_dispatch=True)
        controller.start("ticket", "Implement a fixture")
        if repo == root:
            assert _dispatch(controller)["project_inputs"] == {"Assets/brief.txt": content}
        else:
            with pytest.raises(ValueError, match="REFUSE_INPUT: staged input could not be opened"):
                _dispatch(controller)
            assert controller.store.list_outbox("ticket")[0]["status"] == "failed"


@pytest.fixture
def paired_host(host):
    root, config, authority = host
    other = root / "orgs" / "studio"
    copytree(root / "knowledge", other / "knowledge")
    (other / "org.yaml").write_text(json.dumps({
        "id": "studio", "name": "Studio", "default_workflow": "managed",
        "active_roles": ["role-first"],
        "shared_policies": [
            {"id": name, "version": "1.0.0", "mode": "mandatory"}
            for name in ("policy-secrets", "policy-destructive-ops")
        ],
    }), encoding="utf-8")
    profile = json.loads(config.read_text(encoding="utf-8"))
    first = profile["organizations"][0]
    markers = {"default": "MARKER-engineering", "studio": "MARKER-studio"}
    profile["organizations"] = [
        {**first, "organization_id": org, "project_inputs": [_grant(text)]}
        for org, text in markers.items()
    ]
    config.write_text(json.dumps(profile), encoding="utf-8")
    (root / "Assets").mkdir()
    (root / "Assets" / "brief.txt").write_text("unapproved workspace contents", encoding="utf-8")
    for org, text in markers.items():
        _stage(authority, root, org, text)
        role = resolve_org(root, org).knowledge_dir / "role-first.md"
        with role.open("a", encoding="utf-8") as stream:
            stream.write(f"Private instructions for {org}.\n")
    return root, config, markers


def test_same_job_and_logical_path_in_two_organizations_share_no_bytes_or_authority(paired_host):
    root, config, markers = paired_host
    first = json.loads(config.read_bytes())["organizations"][0]
    for org, text in markers.items():
        access = workflow_access.WorkflowAccess(resolve_org(root, org))
        controller = access.controller(private_dispatch=True)
        controller.start("ticket", "Implement a fixture", "managed")
        response = _dispatch(controller)
        assert response.pop("project_inputs") == {"Assets/brief.txt": text}
        assert response["assignment"]["organization_id"] == org
        serialized = json.dumps(response)
        assert first["operator_token_sha256"] not in serialized
        assert "MARKER-" not in serialized and "unapproved workspace" not in serialized
        assert "Assets/brief.txt" not in serialized
        assert b"MARKER-" not in controller.store.path.read_bytes()
        assert "MARKER-" not in json.dumps(controller.store.list_outbox("ticket"))


def _paired_runs(root, markers):
    runs = {}
    for org in markers:
        controller = workflow_access.WorkflowAccess(resolve_org(root, org)).controller(private_dispatch=True)
        controller.start("ticket", "Implement a fixture", "managed")
        runs[org] = controller
    return runs


def _queue_retry(controller):
    # The private operator received the envelope, but the worker did not.
    claimed, = controller.store.list_outbox("ticket")
    assert claimed["status"] == "claimed"
    controller.reconcile(
        "ticket", expected_version=controller.inspect("ticket")["version"],
        effect_id=claimed["effect_id"], outcome="not_delivered",
        reason="Fixture stopped before worker delivery", event_id="confirmed",
    )
    return claimed["effect_id"]


def _retry(controller, effect_id):
    return controller.retry_dispatch(
        "ticket", expected_version=controller.inspect("ticket")["version"], effect_id=effect_id,
    )


def _assert_private(response, org, markers):
    assert response["assignment"]["organization_id"] == org
    assert response["project_inputs"] == {"Assets/brief.txt": markers[org]}
    assert f"Private instructions for {org}." in json.dumps(response["pack"]["injected"])
    for other in markers.keys() - {org}:
        assert markers[other] not in json.dumps(response)
        assert f"Private instructions for {other}." not in json.dumps(response)


def test_interleaved_private_envelopes_and_traces_survive_reconciled_retry(paired_host, monkeypatch):
    from agents.tracing.provider import DefaultTraceProvider
    from realityrode_runtime import tracing

    root, _, markers = paired_host
    runs = _paired_runs(root, markers)
    provider = DefaultTraceProvider()
    monkeypatch.setattr(tracing, "add_trace_processor", provider.register_processor)
    paths = {org: resolve_org(root, org).traces_dir / "spans.jsonl" for org in runs}
    with pytest.raises(ValueError, match="REFUSE_PROVIDER"):
        runs["default"].dispatch("ticket", expected_version=1, provider=provider_binding("studio", "mock"))
    assert not runs["default"].store.list_outbox("ticket")

    def deliver(org, phase, effect_id=None):
        trace = provider.create_trace(f"{phase}-{org}")
        with tracing.trace_sink(paths[org], trace), trace:
            response = _dispatch(runs[org]) if effect_id is None else _retry(runs[org], effect_id)
            _assert_private(response, org, markers)
            return response["operation_id"]

    initial = {org: deliver(org, "first") for org in runs}
    effects = {org: _queue_retry(controller) for org, controller in runs.items()}
    with pytest.raises(ValueError, match="REFUSE_OUTBOX"):
        _retry(runs["studio"], effects["default"])
    for org in reversed(runs):
        assert deliver(org, "retry", effects[org]) == initial[org]
    for org, path in paths.items():
        events = [json.loads(line) for line in path.read_bytes().splitlines()]
        assert [row["event"] for row in events] == ["trace_start", "trace_end"] * 2
        assert [row["name"] for row in events] == [f"first-{org}"] * 2 + [f"retry-{org}"] * 2
        assert "MARKER-" not in json.dumps(events)
        assert "Private instructions" not in json.dumps(events)


@pytest.mark.parametrize("withdraw", ["after_claim", "before_retry", "after_retry_claim"])
def test_withdrawal_blocks_snapshot_and_preserves_other_organization(paired_host, monkeypatch, withdraw):
    root, config, markers = paired_host
    runs = _paired_runs(root, markers)
    affected = runs["default"]
    peer = runs["studio"]
    _assert_private(_dispatch(peer), "studio", markers)
    peer_effect = _queue_retry(peer)
    if withdraw != "after_claim":
        _assert_private(_dispatch(affected), "default", markers)
        effect = _queue_retry(affected)

    with monkeypatch.context() as boundary:
        if withdraw == "before_retry":
            _configure(config, project_inputs=[])
        else:
            claim = workflow_engine.claim_outbox

            def revoke(*args, **kwargs):
                claimed = claim(*args, **kwargs)
                _configure(config, project_inputs=[])
                return claimed

            boundary.setattr(workflow_engine, "claim_outbox", revoke)
        boundary.setattr(workflow_controller, "read_inputs", lambda *args: pytest.fail("stale snapshot read"))
        with pytest.raises(ValueError, match="REFUSE_POLICY") as exc:
            if withdraw == "after_claim":
                _dispatch(affected)
            else:
                _retry(affected, effect)
    assert affected.inspect("ticket")["revoked"] is True
    outbox = affected.store.list_outbox("ticket")
    assert "MARKER-" not in str(exc.value) + json.dumps(outbox)
    if withdraw != "before_retry":
        assert any(row["status"] == "failed" for row in outbox)
    _assert_private(_retry(peer, peer_effect), "studio", markers)


def test_missing_snapshot_never_falls_back_to_another_project_or_worktree(host):
    root, config, authority = host
    content = "FOREIGN-MARKER"
    _stage(authority, root, "studio", content)
    _stage(authority, root.parent, "default", content)
    _configure(config, project_inputs=[_grant(content)])
    controller = workflow_access.WorkflowAccess(resolve_org(root)).controller(private_dispatch=True)
    controller.start("ticket", "Implement a fixture")
    with pytest.raises(ValueError, match="REFUSE_INPUT") as exc:
        _dispatch(controller)
    assert content not in str(exc.value)
    assert controller.store.list_outbox("ticket")[0]["status"] == "failed"
    assert controller.inspect("ticket")["status"] == "paused"


def test_only_private_cli_can_dispatch_staged_text_even_with_operator_enabled_studio(host, capsys):
    root, config, authority = host
    content = "PRIVATE-CLI-ONLY"
    _stage(authority, root, "default", content)
    _configure(config, project_inputs=[_grant(content)])
    org = resolve_org(root)
    controller = workflow_access.WorkflowAccess(org).controller()
    controller.start("ticket", "Implement a fixture")
    with pytest.raises(ValueError, match="REFUSE_INPUT: project inputs require a private operator response"):
        studio_workflow(
            org, "workflow/dispatch", {"id": "ticket", "expected_version": 1, "provider": "mock"},
            codex_connection=lambda _: pytest.fail("live connection attempted"), model=None,
        )
    assert not controller.store.list_outbox("ticket")
    assert controller.inspect("ticket")["version"] == 1
    session_hook.main([
        "workflow", "dispatch", "--org", "default", "--run", "ticket", "--provider", "mock",
        "--request-json", '{"expected_version":1}',
    ])
    response = json.loads(capsys.readouterr().out)
    assert response["ok"] and response.pop("project_inputs") == {"Assets/brief.txt": content}
    assert content not in json.dumps(response)


@pytest.mark.parametrize("path", [
    "orgs/studio/data/production/evidence.jsonl", "orgs/studio/traces/run.jsonl",
    "orgs/studio/Assets/brief.txt", "knowledge/role-first.md", "shared/policies/new.md",
])
def test_host_denies_control_paths_even_if_a_step_claims_the_parent(host, path):
    root, _, _ = host
    restrictions = workflow_access.WorkflowAccess(resolve_org(root)).authorization()["restrictions"]
    assignment = {"allowed_actions": ["propose_patch"], "exclusive_paths": [path.split("/")[0] + "/"]}
    with pytest.raises(ValueError, match="outside assignment scope"):
        validate_broker_operations(
            root, assignment=assignment, restrictions=restrictions,
            operations=[{"kind": "create", "path": path}],
        )


def test_logical_input_cannot_claim_another_organizations_namespace(host):
    root, config, _ = host
    _configure(config, project_inputs=[_grant("test", path="Orgs/studio/Assets/brief.txt")])
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        workflow_access.WorkflowAccess(resolve_org(root)).authorization()


def test_offline_run_cannot_open_live_provider_even_for_a_later_grant(host):
    root, config, _ = host
    _configure(config, project_inputs=[_grant("private", step_id="later")])
    controller = workflow_access.WorkflowAccess(resolve_org(root)).controller(
        codex_connection=lambda _: pytest.fail("live connection attempted"),
    )
    controller.start("ticket", "Implement a fixture")
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        _dispatch(controller, provider="codex-local")
    assert not controller.store.list_outbox("ticket")


def test_operator_grant_cannot_override_the_active_roles_read_denial(host):
    root, config, authority = host
    role = root / "knowledge" / "role-first.md"
    role.write_text("---\nid: role-first\ntype: role\nforbidden: [read]\n---\nRole.\n", encoding="utf-8")
    _configure(config, project_inputs=[_grant("restricted")])
    _stage(authority, root, "default", "restricted")
    controller = workflow_access.WorkflowAccess(resolve_org(root)).controller(private_dispatch=True)
    controller.start("ticket", "Implement a fixture")
    with pytest.raises(ValueError, match="REFUSE_INPUT: assignment cannot receive"):
        _dispatch(controller)
    assert controller.store.list_outbox("ticket")[0]["status"] == "failed"


def _interrupt_before_claim(controller, monkeypatch, provider):
    with monkeypatch.context() as before:
        def interrupt(*args, **kwargs):
            raise InterruptedError
        before.setattr(workflow_engine, "claim_outbox", interrupt)
        with pytest.raises(InterruptedError):
            _dispatch(controller, provider=provider)
    pending, = controller.store.list_outbox("ticket")
    assert pending["status"] == "pending"
    return pending["effect_id"]


def test_recovered_claim_delivers_only_the_current_assignments_snapshot(host, monkeypatch):
    root, config, authority = host
    content = "AUTHORIZED-RETRY"
    _configure(config, project_inputs=[_grant(content), _grant("future", attempt=2)])
    _stage(authority, root, "default", content)
    controller = workflow_access.WorkflowAccess(resolve_org(root)).controller(private_dispatch=True)
    controller.start("ticket", "Implement a fixture")
    effect_id = _interrupt_before_claim(controller, monkeypatch, "mock")
    shared = workflow_access.WorkflowAccess(resolve_org(root)).controller()
    with pytest.raises(ValueError, match="REFUSE_INPUT: project inputs require a private operator response"):
        shared.retry_dispatch("ticket", expected_version=shared.inspect("ticket")["version"],
                              effect_id=effect_id)
    retried = controller.retry_dispatch("ticket", expected_version=controller.inspect("ticket")["version"],
                                        effect_id=effect_id)
    assert retried.pop("project_inputs") == {"Assets/brief.txt": content}
    assert content not in json.dumps([retried, controller.store.list_outbox("ticket")])


@pytest.mark.parametrize("provider", ["mock", "codex-local"])
@pytest.mark.parametrize("retry", [False, True])
def test_operator_revoked_after_claim_blocks_every_delivery(host, monkeypatch, provider, retry):
    root, config, _ = host
    controller = workflow_access.WorkflowAccess(resolve_org(root)).controller(
        codex_connection=lambda _: FixtureConnection(lambda: pytest.fail("provider received the turn")),
    )
    controller.start("ticket", "Implement a fixture")
    if retry:
        effect_id = _interrupt_before_claim(controller, monkeypatch, provider)
    original = workflow_engine.claim_outbox

    def revoke(*args, **kwargs):
        effect = original(*args, **kwargs)
        _configure(config, expires_at=(datetime.now(UTC) - timedelta(minutes=1)).isoformat())
        return effect

    monkeypatch.setattr(workflow_engine, "claim_outbox", revoke)
    with pytest.raises(ValueError, match="REFUSE_OPERATOR"):
        if retry:
            controller.retry_dispatch("ticket", expected_version=controller.inspect("ticket")["version"],
                                      effect_id=effect_id)
        else:
            _dispatch(controller, provider=provider)
    effect, = controller.store.list_outbox("ticket")
    assert effect["status"] == "failed"
    assert controller.inspect("ticket")["status"] == "paused"


def test_grant_withdrawal_during_read_discards_output_and_revokes_only_that_run(host, monkeypatch):
    root, config, authority = host
    _configure(config, project_inputs=[_grant("LOCAL-MARKER")])
    _stage(authority, root, "default", "LOCAL-MARKER")
    controller = workflow_access.WorkflowAccess(resolve_org(root)).controller(private_dispatch=True)
    for run in ("ticket", "other"):
        controller.start(run, "Implement a fixture")
    original = workflow_controller.read_inputs

    def withdraw(*args):
        values = original(*args)
        assert values == {"Assets/brief.txt": "LOCAL-MARKER"}
        _configure(config, project_inputs=[])
        return values

    monkeypatch.setattr(workflow_controller, "read_inputs", withdraw)
    with pytest.raises(ValueError, match="REFUSE_POLICY") as exc:
        _dispatch(controller)
    assert "LOCAL-MARKER" not in str(exc.value)
    assert controller.inspect("ticket")["revoked"] is True
    assert controller.store.list_outbox("ticket")[0]["status"] == "failed"
    assert "project_inputs" not in _dispatch(controller, run="other")
