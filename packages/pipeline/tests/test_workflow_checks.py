import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from shutil import copytree

import pytest

from pipeline import session_hook, workflow_access, workflow_checks
from pipeline.authoring import studio_workflow
from pipeline.org_context import resolve_org
from pipeline.workflow_store import digest
from test_workflow_access import enable_rollout
from test_workflow_controller import committed_patch_fixture


def test_feature_delivery_uses_exact_host_evidence_through_cli_and_studio(tmp_path, tmp_path_factory, monkeypatch, capsys):
    repository = tmp_path / "target"
    target = committed_patch_fixture(repository)
    bundled = Path(__file__).resolve().parents[3] / "knowledge"
    copytree(bundled, repository / "knowledge")
    config = enable_rollout(repository, monkeypatch, "default")
    rollout = json.loads(config.read_text(encoding="utf-8"))
    rollout["organizations"][0]["trusted_check_issuers"] = {
        "trusted-test": "fixture-test-runner", "trusted-review": "fixture-reviewer",
        "trusted-security": "fixture-security-reviewer",
    }
    config.write_text(json.dumps(rollout), encoding="utf-8")
    authority_directory = tmp_path_factory.mktemp("a")
    monkeypatch.setattr(workflow_access, "_authority_root", lambda: authority_directory)
    monkeypatch.setattr(session_hook, "find_core_root", lambda: repository)
    monkeypatch.setattr("pipeline.org_resolver.find_code_root", lambda: repository)
    org = resolve_org(repository, "default")

    def forbidden_connection(binding):
        raise AssertionError("Missing independent evidence must block live dispatch before provider startup")

    monkeypatch.setattr("pipeline.codex_provider.CodexProvider", forbidden_connection)
    run = studio_workflow(org, "workflow/start", {
        "task": "Implement the synthetic feature delivery v2 fixture", "workflow_id": "feature-delivery-v2",
    }, codex_connection=forbidden_connection, model=None)["run"]
    run_id = run["run_id"]

    def invoke(operation, *args, request=None):
        cli = ["workflow", operation, "--org", "default", "--run", run_id, *args]
        if request is not None:
            cli += ["--request-json", json.dumps(request)]
        session_hook.main(cli)
        return json.loads(capsys.readouterr().out)

    def dispatch(provider="mock"):
        current = invoke("inspect")["run"]
        return invoke("dispatch", "--provider", provider, "--model", "fixture",
                      request={"expected_version": current["version"]})

    def record(work, content, **fields):
        assignment = work["assignment"]
        artifact_id = f"{assignment['step_id']}-{assignment['revision']}"
        result = {
            "assignment_id": assignment["assignment_id"], "result_id": artifact_id,
            "output_contract_version": assignment["output_contract"],
            "artifacts": [{"artifact_id": artifact_id, "immutable": True,
                           "digest": "sha256:" + hashlib.sha256(content.encode()).hexdigest()}],
            **fields,
        }
        with monkeypatch.context() as worker:
            worker.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
            return invoke("record", request={"assignment_id": assignment["assignment_id"],
                                             "session_id": assignment["session_id"], "result": result,
                                             "artifacts": {artifact_id: content}})

    def reject(work, submission_id, packet):
        assignment = work["assignment"]
        with monkeypatch.context() as worker:
            worker.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
            return invoke("reject", request={"assignment_id": assignment["assignment_id"],
                                             "session_id": assignment["session_id"],
                                             "submission_id": submission_id, "rejection": packet})

    def evidence_cli(operation, evidence=None):
        if evidence is None:
            workflow_checks.main([operation, "--org", "default", "--run", run_id])
        else:
            with monkeypatch.context() as stdin:
                stdin.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(evidence).encode())))
                workflow_checks.main([operation, "--org", "default", "--run", run_id])
        return json.loads(capsys.readouterr().out)

    def patch(work, content):
        return json.dumps({**work["contract"]["content"], "operations": [
            {"kind": "modify", "path": "src/fixture.txt", "content": content},
        ]})

    def test_evidence(challenge):
        candidate = Path(challenge["candidate_workspaces"][0]) / "src" / "fixture.txt"
        command = "import pathlib, sys; sys.exit(pathlib.Path(sys.argv[1]).read_bytes() != b'corrected\\n')"
        execution = subprocess.run([sys.executable, "-I", "-c", command, str(candidate)], capture_output=True, check=False)
        report = {"check": "exact fixture bytes", "exit_code": execution.returncode,
                  "observed_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()}
        return {
            "version": 1, "binding": challenge["binding"], "issuer": challenge["issuer"], "kind": challenge["kind"],
            "observed_result": "pass" if execution.returncode == 0 else "fail",
            "exit_code": execution.returncode, "source_digest": digest(report),
        }

    for step in ("plan", "coordinate"):
        work = dispatch()
        assert work["assignment"]["step_id"] == step
        assert record(work, f"Synthetic {step}")["ok"]
    implement = dispatch()
    first_patch = record(implement, patch(implement, "wrong\n"))
    assert first_patch["ok"], first_patch
    assert first_patch["patch"]["changed_paths"] == ["src/fixture.txt"]
    assert target.read_bytes() == b"baseline\n"

    dispatched_version = invoke("inspect")["run"]["version"]
    assert dispatch("codex-local")["error"].startswith("REFUSE_EVIDENCE")
    with pytest.raises(ValueError, match="REFUSE_EVIDENCE"):
        studio_workflow(org, "workflow/dispatch", {"id": run_id, "expected_version": dispatched_version,
                                                 "provider": "codex-local"},
                        codex_connection=forbidden_connection, model="fixture")
    assert invoke("inspect")["run"]["version"] == dispatched_version
    challenge = evidence_cli("challenge")
    first_evidence = test_evidence(challenge)
    assert first_evidence["exit_code"] == 1
    test = dispatch()
    candidate, = test["contract"]["candidates"]
    assert "patch" not in candidate and candidate["artifact"]["artifact_id"] in test["inputs"]
    packet = {
        "event_id": "reject-first-test", "finding_ids": ["fixture-defect"], "revision": test["assignment"]["revision"],
        "category": "fixture_failure", "affected_artifact_id": "implement-1", "failed_check": "trusted-test",
        "expected": "corrected bytes", "observed": "wrong bytes",
        "sanitized_evidence": {"evidence_digest": digest(first_evidence)},
        "acceptance_conditions": ["Produce corrected bytes"],
    }
    assert reject(test, first_patch["submission_id"], packet)["error"].startswith("REFUSE_EVIDENCE")
    with monkeypatch.context() as worker:
        worker.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        assert evidence_cli("attest", first_evidence)["error"].startswith("REFUSE_OPERATOR")
    assert evidence_cli("attest", {**first_evidence, "exit_code": 0})["error"].startswith("REFUSE_EVIDENCE")
    observation = evidence_cli("attest", first_evidence)["observation"]
    assert observation["observed_result"] == "fail"

    forged = {"check_id": "trusted-test", "observed_result": "pass", "exit_code": 0}
    worker_verdict = json.dumps(test["contract"]["content"])
    assert record(test, worker_verdict, checks=[forged])["error"].startswith("REFUSE_RESULT")
    assert reject(test, first_patch["submission_id"], {
        **packet, "sanitized_evidence": {"evidence_digest": digest({"forged": True})},
    })["error"].startswith("REFUSE_EVIDENCE")
    rejected = reject(test, first_patch["submission_id"], packet)
    assert rejected["active_step_id"] == "implement"
    assert reject(test, first_patch["submission_id"], packet) == rejected
    correction = dispatch()
    assert correction["assignment"]["session_id"] != implement["assignment"]["session_id"]
    corrected_patch = record(correction, patch(correction, "corrected\n"),
                             supersedes_submission_id=first_patch["submission_id"],
                             finding_dispositions=[{"finding_id": "fixture-defect", "disposition": "fixed"}])
    assert corrected_patch["ok"]
    assert corrected_patch["patch"]["application_digest"] != first_patch["patch"]["application_digest"]

    challenge = evidence_cli("challenge")
    assert challenge["binding"]["revision"] != first_evidence["binding"]["revision"]
    assert evidence_cli("attest", first_evidence)["error"].startswith("REFUSE_EVIDENCE")
    corrected_evidence = test_evidence(challenge)
    assert corrected_evidence["exit_code"] == 0
    assert evidence_cli("attest", corrected_evidence)["ok"]
    test = dispatch()
    assert reject(test, corrected_patch["submission_id"], {
        **packet, "event_id": "reject-passing-test", "affected_artifact_id": "implement-2",
        "revision": test["assignment"]["revision"], "sanitized_evidence": {"evidence_digest": digest(corrected_evidence)},
    })["error"].startswith("REFUSE_EVIDENCE")
    candidate = Path(challenge["candidate_workspaces"][0]) / "src" / "fixture.txt"
    candidate.write_bytes(b"tampered\n")
    assert not record(test, json.dumps(test["contract"]["content"]))["ok"]
    candidate.write_bytes(b"corrected\n")
    assert record(test, json.dumps(test["contract"]["content"]))["ok"]

    for role in ("review", "security-review"):
        challenge = evidence_cli("challenge")
        assert challenge["binding"]["step_id"] == role
        assert challenge["binding"]["candidates"][0]["application_digest"] == corrected_patch["patch"]["application_digest"]
        assert evidence_cli("attest", corrected_evidence)["error"].startswith("REFUSE_EVIDENCE")
        # Human decisions are independent approvals, represented by separate fixture issuers.
        review = {"reviewer": challenge["issuer"], "decision": "pass", "kind": challenge["kind"]}
        assert evidence_cli("attest", {
            "version": 1, "binding": challenge["binding"], "issuer": challenge["issuer"], "kind": challenge["kind"],
            "observed_result": "pass", "exit_code": 0, "source_digest": digest(review),
        })["ok"]
        if role == "review":
            assignment = dispatch()
            assert "patch" in assignment["contract"]["candidates"][0]
            assert record(assignment, json.dumps(assignment["contract"]["content"]))["ok"]

    provider_calls = []

    class ExplicitCliConnection:
        def __init__(self, binding):
            assert binding["requested_model"] == "fixture"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def probe(self, *, synthetic_input, timeout_seconds):
            assert synthetic_input == "rr_managed_dispatch"
            provider_calls.append("probe")
            return {"states": {"execution_permitted": True}, "refusal": None}

        def status(self):
            assert provider_calls == ["probe"]
            return {"states": {"execution_permitted": True}, "refusal": None}

        def run_turn(self, *, task_input, validate_result, **kwargs):
            provider_calls.append("turn")
            contract = json.loads(task_input)["contract"]
            assert contract["independent_observation"]["check_id"] == "trusted-security"
            output = {"action": "submit", "submit": {"artifact_id": "security-verdict-2",
                                                    "content": json.dumps(contract["content"]),
                                                    "finding_dispositions": []},
                      "reject": None, "message": None}
            return {"result": validate_result(output), "usage": None}

    monkeypatch.setattr("pipeline.codex_provider.CodexProvider", ExplicitCliConnection)
    assert dispatch("codex-local")["receipt"]["status"] == "complete"
    assert provider_calls == ["probe", "turn"]

    final = studio_workflow(org, "workflow/run", {"id": run_id},
                            codex_connection=forbidden_connection, model=None)["run"]
    assert final["status"] == "complete" and final["findings"]["fixture-defect"]["status"] == "resolved"
    assert target.read_bytes() == b"baseline\n"
