"""Local broker for organization-scoped managed workflow operations."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Collection, Mapping
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from pathlib import Path
from types import MappingProxyType

from . import workflow_engine as engine
from .codex_provider import CodexProvider
from .git_enforcement import snapshot
from .injector import _parse_frontmatter
from .redaction import redact_obj, redact_text
from .role_injection_export import discover_active_docs
from .workflow_channels import deliver_message
from .workflow_guard import build_assignment_pack, validate_result_envelope
from .workflow_spec import (
    WorkflowConflictError,
    WorkflowContractError,
    parse_workflow_spec,
    resolve_workflow,
    validate_workflow_spec,
)
from .workflow_store import Record, WorkflowStore, canonical_json, digest

STORE_FILENAME = "workflow-v2.sqlite3"
PACK_BYTES = 32_000
MAX_ARTIFACT_BYTES = 256_000
Check = Callable[[Mapping[str, bytes], Mapping[str, bytes]], int]
Hook = Callable[[Record], None]
Authorization = Callable[[], Mapping[str, object]]
def _object_schema(**properties: Record) -> Record:
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def _optional_schema(schema: Record) -> Record:
    return {"anyOf": [schema, {"type": "null"}]}


_TEXT = {"type": "string"}
_TEXT_LIST = {"type": "array", "items": _TEXT}
_LIVE_SCHEMA = _object_schema(
    action={"type": "string", "enum": ["submit", "reject", "message"]},
    submit=_optional_schema(_object_schema(
        artifact_id=_TEXT,
        content=_TEXT,
        finding_dispositions={
            "type": "array",
            "items": _object_schema(
                finding_id=_TEXT, disposition={"type": "string", "enum": ["fixed", "addressed"]},
            ),
        },
    )),
    reject=_optional_schema(_object_schema(
        submission_id=_TEXT,
        finding_ids=_TEXT_LIST,
        category=_TEXT,
        affected_artifact_id=_TEXT,
        failed_check=_TEXT,
        expected=_TEXT,
        observed=_TEXT,
        evidence_digest=_TEXT,
        acceptance_conditions=_TEXT_LIST,
    )),
    message=_optional_schema(_object_schema(
        recipient_step_id=_TEXT,
        correlation_id=_TEXT,
        kind={"type": "string", "enum": ["question", "answer", "feedback"]},
        body=_TEXT,
    )),
)


def _refuse(code: str, detail: str) -> None:
    raise WorkflowContractError(f"{code}: {detail}")


def refusal(exc: ValueError | OSError) -> Record:
    response = {"ok": False, "error": redact_text(str(exc))}
    if isinstance(exc, WorkflowConflictError) and exc.candidates:
        response["candidates"] = exc.candidates
    return response


def managed_session(data_dir: Path, *identifiers: str | None) -> bool:
    """Block legacy commands by SQLite authority even without a session JSON row."""
    path = Path(data_dir) / STORE_FILENAME
    keys = tuple(identifier for identifier in identifiers if identifier)
    if not keys or not path.is_file():
        return False
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        return any(
            db.execute("SELECT 1 FROM runs WHERE run_id = ?", (key,)).fetchone()
            or db.execute(
                "SELECT 1 FROM assignments WHERE json_extract(snapshot, '$.session_id') = ?",
                (key,),
            ).fetchone()
            for key in keys
        )


def has_managed_definitions(knowledge_dir: Path) -> bool:
    workflow_dir = knowledge_dir / "workflows"
    for path in workflow_dir.glob("*.md"):
        if not path.resolve().is_relative_to(knowledge_dir.resolve()):
            _refuse("REFUSE_WORKFLOW", "workflow document escapes the knowledge directory")
        frontmatter = _parse_frontmatter(path.read_text(encoding="utf-8"))
        if isinstance(frontmatter, Mapping) and frontmatter.get("schema_version") is not None:
            return True
    return False


def provider_binding(organization_id: str, provider: str, model: str | None = None) -> Record:
    if provider == "mock":
        return {
            "organization_id": organization_id, "provider_id": "mock", "transport_kind": "mock",
            "auth_mode": "offline", "requested_model": model or "offline",
        }
    if provider != "codex-local" or not model:
        _refuse("REFUSE_PROVIDER", "select mock explicitly or supply a Codex model")
    return {
        "organization_id": organization_id, "provider_id": "codex-local",
        "transport_kind": "app_server_stdio", "auth_mode": "managed_oauth", "requested_model": model,
        "executable_id": "approved-codex-cli", "approved_arguments": ["app-server"],
        "capabilities": ["fresh_thread", "tool_denial", "structured_result"],
    }


def _nonempty(artifacts: Mapping[str, bytes], inputs: Mapping[str, bytes]) -> int:
    return int(not artifacts or any(not content.strip() for content in artifacts.values()))


class WorkflowController:
    """Trusted local entry point. Check and hook registries are host code."""

    def __init__(
        self, *, organization_id: str, repository: Path, knowledge_dir: Path, data_dir: Path,
        active_role_ids: Collection[str] | None = None, default_workflow_id: str | None = None,
        excluded_ids: Collection[str] = (), checks: Mapping[str, Check] | None = None,
        hooks: Mapping[str, Hook] | None = None,
        codex_connection: Callable[[Record], CodexProvider] = CodexProvider,
        authorization: Authorization | None = None,
    ):
        self.organization_id = organization_id
        self.repository = Path(repository).resolve()
        self.repository_id = str(self.repository)
        self.knowledge_dir = Path(knowledge_dir).resolve()
        self.active_role_ids = None if active_role_ids is None else frozenset(active_role_ids)
        self.default_workflow_id = default_workflow_id
        self.excluded_ids = frozenset(excluded_ids)
        self.checks = {"artifact-nonempty": _nonempty, **(checks or {})}
        self.hooks = dict(hooks or {})
        self.codex_connection = codex_connection
        self.authorization = authorization
        self._store_path = Path(data_dir) / STORE_FILENAME

    @cached_property
    def store(self) -> WorkflowStore:
        store = WorkflowStore(self._store_path)
        with store.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS broker_artifacts (digest TEXT PRIMARY KEY, content BLOB)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS broker_results ("
                "assignment_id TEXT REFERENCES assignments(assignment_id), result_id TEXT,"
                " request_digest TEXT, result TEXT, PRIMARY KEY (assignment_id, result_id))"
            )
        return store

    def _catalog(self) -> tuple[list[Record], dict[str, Record], set[str], set[str]]:
        today = date.today().isoformat()
        docs = {
            doc["id"]: doc for doc in discover_active_docs(self.knowledge_dir)
            if doc["id"] not in self.excluded_ids and doc["effective_from"] <= today
        }
        specs = []
        for doc in docs.values():
            if doc["type"] != "workflow":
                continue
            raw = doc["frontmatter"]
            spec = parse_workflow_spec(raw, organization_id=self.organization_id)
            if "default" in raw:
                spec["default"] = raw["default"]
            elif spec["workflow_id"] == self.default_workflow_id:
                spec["default"] = True
            specs.append(spec)
        roles = {key for key, doc in docs.items() if doc["type"] == "role"}
        if self.active_role_ids is not None:
            roles &= self.active_role_ids
        policies = {key for key, doc in docs.items() if doc["type"] == "policy"}
        return specs, docs, roles, policies

    def _authorization(self) -> Record:
        if self.authorization is None:
            return {"restrictions": []}
        authorization = self.authorization()
        if (
            not isinstance(authorization, Mapping)
            or authorization.get("organization_id") != self.organization_id
            or authorization.get("repository_id") != self.repository_id
            or not isinstance(authorization.get("restrictions"), list)
            or any(not isinstance(layer, Mapping) for layer in authorization["restrictions"])
        ):
            _refuse("REFUSE_POLICY", "organization authorization does not match the repository")
        return dict(authorization)

    def _resolve(self, task: str, workflow_id: str | None) -> tuple[Record, str | None]:
        authorization = self._authorization()
        specs, docs, roles, policies = self._catalog()
        preview = resolve_workflow(
            organization_id=self.organization_id, repository_id=self.repository_id,
            request_text=task, explicit_workflow_id=workflow_id, active_specs=specs,
        )
        spec = preview["workflow"]
        if spec["legacy"]:
            return preview, None
        validate_workflow_spec(spec, active_role_ids=roles, known_policy_ids=policies)
        engine.validate_feature_gates(spec)
        catalog_parts = []
        for step in spec["steps"]:
            pack = self._pack(
                {"allowed_actions": ["read"], "exclusive_paths": step["exclusive_paths"],
                 "required_policy_ids": step["required_policy_ids"]},
                step["role_id"], "", authorization=authorization,
            )
            catalog_parts.append(pack["injected"])
        source = docs[spec["workflow_id"]]["text"]
        catalog = {"workflow": source, "knowledge": catalog_parts}
        if self.authorization is not None:
            catalog["authorization"] = authorization
        return preview, digest(catalog)

    def preview(self, task: str, workflow_id: str | None = None) -> Record:
        preview, _ = self._resolve(task, workflow_id)
        return preview

    def start(self, run_id: str, task: str, workflow_id: str | None = None) -> Record:
        preview, catalog_digest = self._resolve(task, workflow_id)
        spec = preview["workflow"]
        if spec["legacy"]:
            _refuse("REFUSE_WORKFLOW", "use legacy admission for this workflow")
        if preview["plan_only"]:
            first = spec["steps"][0]
            if first["exclusive_paths"] or first.get("workers"):
                _refuse("REFUSE_WORKFLOW", "planning requires a workflow with a read-only first step")
            spec["steps"] = [first]
            spec["communication"] = {"default": "deny", "edges": []}
            spec["completion"]["hook_id"] = "none"
        safe_task = redact_text(task)
        if not safe_task.strip() or len(safe_task.encode()) > PACK_BYTES:
            _refuse("REFUSE_WORKFLOW", "task is missing or exceeds its size limit")
        baseline = digest({
            "repository": snapshot(self.repository), "catalog": catalog_digest, "task": safe_task,
        })
        run = engine.create_run(
            self.store, organization_id=self.organization_id, repository_id=self.repository_id,
            root_session_id=run_id, spec=spec, baseline_digest=baseline,
            broker_metadata=(catalog_digest, safe_task),
            plan_only=preview["plan_only"],
        )
        return run

    def inspect(self, run_id: str) -> Record:
        run = self.store.get_run(run_id, organization_id=self.organization_id)
        if run is None or run["repository_id"] != self.repository_id:
            _refuse("REFUSE_RUN", "managed run is unavailable in this organization and repository")
        return run

    def _policy(self, run: Record) -> str:
        with self.store.transaction(write=False) as db:
            saved = db.execute(
                "SELECT catalog_digest, task FROM broker_runs WHERE run_id = ?", (run["run_id"],)
            ).fetchone()
        try:
            _, current = self._resolve("", run["workflow_id"])
        except (ValueError, OSError):
            current = None
        if not saved or current != saved[0]:
            if not run["revoked"] and run["status"] in {"ready", "running", "paused", "completion_pending"}:
                engine.revoke_run(
                    self.store, run_id=run["run_id"], expected_version=run["version"],
                    reason="workflow or required knowledge changed or is unavailable",
                )
            _refuse("REFUSE_POLICY", "workflow or required knowledge changed or is unavailable")
        return saved[1]

    def _pack(
        self, assignment: Record, role_id: str, task: str, *,
        handoff: str | None = None, authorization: Record | None = None,
    ) -> Record:
        if authorization is None:
            authorization = self._authorization()
        pack = build_assignment_pack(
            self.knowledge_dir, assignment=assignment, role_id=role_id, task=task,
            restrictions=authorization["restrictions"],
            max_pack_bytes=PACK_BYTES, budget_notes=0, handoff=handoff, provider="openai",
        )
        if self.excluded_ids.intersection(pack["injected_ids"]):
            _refuse("REFUSE_POLICY", "a required document is excluded by the organization")
        return pack

    def _actor(
        self, run: Record, assignment_id: str, session_id: str, action: str, *, trusted_live: bool = False,
    ) -> Record:
        assignment = self.store.get_assignment(assignment_id)
        if (
            assignment is None or assignment["session_id"] != session_id
            or assignment["run_id"] != run["run_id"]
            or assignment["organization_id"] != self.organization_id
        ):
            _refuse("REFUSE_ASSIGNMENT", "assignment does not belong to this session and run")
        if assignment["provider"]["transport_kind"] != "mock" and not trusted_live:
            _refuse("REFUSE_ASSIGNMENT", "only the live broker can act for this assignment")
        pack = self._pack(assignment, assignment["role_id"], "")
        if action not in pack["permissions"]["allowed_actions"]:
            _refuse("REFUSE_POLICY", "action is outside assignment permissions")
        return assignment

    @staticmethod
    def _step(run: Record, step_id: str) -> tuple[int, Record]:
        for index, step in enumerate(run["spec"]["steps"]):
            if step["step_id"] == step_id:
                return index, step
        _refuse("REFUSE_STEP", "step is not available")

    @staticmethod
    def _worker(step: Record, worker_id: str | None) -> str:
        workers = step.get("workers", [])
        allowed = [worker["id"] for worker in workers] or [step["role_id"]]
        if worker_id is None and len(allowed) == 1:
            return allowed[0]
        if worker_id not in allowed:
            _refuse("REFUSE_ASSIGNMENT", "select an authorized worker")
        return worker_id

    def dispatch(
        self, run_id: str, *, expected_version: int, provider: Mapping[str, object],
        worker_id: str | None = None,
    ) -> Record:
        with ExitStack() as stack:
            return self._dispatch(stack, run_id, expected_version, provider, worker_id)

    def _dispatch(
        self, stack: ExitStack, run_id: str, expected_version: int, provider: Mapping[str, object],
        worker_id: str | None,
    ) -> Record:
        run = self.inspect(run_id)
        task = self._policy(run)
        index, step = self._step(run, run["active_step_id"])
        worker = self._worker(step, worker_id)
        binding = engine._provider(run, provider)
        if binding["transport_kind"] == "mock" and binding["provider_id"] != "mock":
            _refuse("REFUSE_PROVIDER", "offline mock must be selected explicitly")
        engine.feature_gate(run, step)
        missing = set(step["required_checks"]) - self.checks.keys()
        if missing:
            _refuse("REFUSE_RESULT", "no trusted runner for " + ", ".join(sorted(missing)))
        steps = run["spec"]["steps"]
        previous = list(run["accepted"].get(steps[index - 1]["step_id"], {}).values()) if index else []
        artifacts = [entry for submission in previous for entry in submission["artifacts"]]
        findings = [
            run["findings"][key] for key in run["repairs"].get(step["step_id"], [])
            if run["findings"][key]["target_agents"].get(step["step_id"]) == worker
        ]
        handoff = canonical_json(redact_obj({"predecessors": previous, "findings": findings})) if previous or findings else None
        paths = next(
            (item["assigned_paths"] for item in step.get("workers", []) if item["id"] == worker),
            step["exclusive_paths"],
        )
        preview_pack = self._pack(
            {"allowed_actions": ["read", "submit", "reject", "message", "propose_patch"],
             "exclusive_paths": paths, "required_policy_ids": step["required_policy_ids"]},
            step["role_id"], task, handoff=handoff,
        )
        if "submit" not in preview_pack["permissions"]["allowed_actions"]:
            _refuse("REFUSE_POLICY", "the role cannot submit from this assignment")
        connection = None
        if binding["transport_kind"] == "app_server_stdio":
            connection = stack.enter_context(self.codex_connection(binding))
            self._require_live(connection)
        self._policy(self.inspect(run_id))
        assignment = engine.create_assignment(
            self.store, run_id=run_id, expected_version=expected_version,
            step_id=step["step_id"], agent_id=worker, provider=binding,
            input_artifact_ids=[entry["artifact_id"] for entry in artifacts],
        )
        dispatch = self._dispatch_payload(run, assignment, task, handoff=handoff)
        self._policy(self.inspect(run_id))
        if connection is not None:
            return self._execute_live(connection, dispatch, expected_version=assignment["run_version"])
        effect = self._pending_dispatch(assignment)
        engine.claim_outbox(self.store, effect_id=effect["effect_id"], expected_version=assignment["run_version"])
        return dispatch

    def _dispatch_payload(
        self, run: Record, assignment: Record, task: str, *, handoff: str | None = None,
    ) -> Record:
        # Keep the transmitted pack limited to this assignment and redacted dependencies.
        pack_assignment = dict(assignment)
        pack_assignment["rejected_submissions"] = redact_obj(pack_assignment["rejected_submissions"])
        pack_assignment["rejection_findings"] = redact_obj(pack_assignment["rejection_findings"])
        try:
            pack = self._pack(pack_assignment, assignment["role_id"], task, handoff=handoff)
        except WorkflowContractError:
            engine.revoke_run(
                self.store, run_id=run["run_id"], expected_version=self.inspect(run["run_id"])["version"],
                reason="assignment pack could not be issued safely",
            )
            raise
        inputs = self._inputs(assignment)
        for old in assignment["rejected_submissions"]:
            prior = old["artifacts"]
            inputs.update({entry["artifact_id"]: self._content(entry["digest"]) for entry in prior})
        return {
            "assignment": assignment, "pack": pack, "task": task,
            "inputs": {key: value.decode("utf-8") for key, value in inputs.items()},
        }

    @staticmethod
    def _require_live(connection: CodexProvider) -> None:
        status = connection.status()
        if status["states"].get("execution_permitted") is not True:
            _refuse(status["refusal"] or "REFUSE_TOOL_ISOLATION", "managed live dispatch is unavailable")

    def _pending_dispatch(self, assignment: Record) -> Record:
        effect = next((
            effect for effect in self.store.list_outbox(assignment["run_id"])
            if effect["kind"] == "dispatch" and effect["payload"]["assignment_id"] == assignment["assignment_id"]
            and effect["status"] == "pending"
        ), None)
        if effect is None:
            _refuse("REFUSE_OUTBOX", "dispatch no longer has a pending delivery")
        return effect

    def _execute_live(
        self, connection: CodexProvider, dispatch: Record, *,
        expected_version: int, effect: Record | None = None,
    ) -> Record:
        assignment = dispatch["assignment"]
        assignment_id = assignment["assignment_id"]
        run_id = assignment["run_id"]
        if effect is None:
            effect = self._pending_dispatch(assignment)
        prompt_pack = {key: dispatch["pack"][key] for key in ("injected", "permissions", "forbidden")}
        role_pack = canonical_json(prompt_pack)
        task_input = canonical_json({
            "task": dispatch["task"], "inputs": redact_obj(dispatch["inputs"]),
            "rejection_findings": redact_obj(assignment["rejection_findings"]),
            "revision": assignment["revision"],
            "predecessor_submission_ids": assignment["predecessor_submission_ids"],
            "input_artifact_digests": assignment["input_artifact_digests"],
            "output_contract": assignment["output_contract"],
        })
        self._policy(self.inspect(run_id))
        effect_id = effect["effect_id"]
        engine.claim_outbox(self.store, effect_id=effect_id, expected_version=expected_version)
        try:
            turn = connection.run_turn(
                role_pack=role_pack, task_input=task_input, output_schema=_LIVE_SCHEMA,
                validate_result=_live_payload, timeout_seconds=assignment["remaining_budget"]["seconds"],
            )
        except Exception:
            engine.reconcile_outbox(self.store, effect_id=effect_id, outcome="uncertain")
            raise
        try:
            receipt = self._apply_live_action(assignment, effect_id, turn["result"], turn["usage"])
        except Exception:
            engine.reconcile_outbox(self.store, effect_id=effect_id, outcome="failed")
            raise
        engine.reconcile_outbox(self.store, effect_id=effect_id, outcome="succeeded")
        return {"assignment_id": assignment_id, "receipt": receipt}

    def _apply_live_action(
        self, assignment: Record, effect_id: str, output: Record, usage: Mapping[str, object] | None,
    ) -> Record:
        run_id = assignment["run_id"]
        assignment_id = assignment["assignment_id"]
        actor = {"assignment_id": assignment_id, "session_id": assignment["session_id"]}
        output = _live_payload(output)
        action = output["action"]
        payload = output[action]
        if action == "reject":
            packet = {**payload, "event_id": effect_id, "revision": assignment["revision"]}
            submission_id = packet.pop("submission_id")
            packet["sanitized_evidence"] = {"evidence_digest": packet.pop("evidence_digest")}
            return self._reject(run_id, **actor, submission_id=submission_id, rejection=packet, trusted_live=True)
        if action == "message":
            recipient = payload["recipient_step_id"]
            now = datetime.now(UTC)
            run = self.inspect(run_id)
            seconds = min(
                (
                    edge.get("max_elapsed_seconds", 600) for edge in run["spec"]["communication"]["edges"]
                    if edge["from_step_id"] == assignment["step_id"] and edge["to_step_id"] == recipient
                    and payload["kind"] in edge["kinds"]
                ),
                default=0,
            )
            message = {
                **payload, "message_id": effect_id, "created_at": now.isoformat(),
                "expires_at": (now + timedelta(seconds=min(seconds, 30))).isoformat(),
            }
            return self._message(run_id, **actor, recipient_step_id=recipient, message=message, trusted_live=True)
        artifact_id, content = payload["artifact_id"], payload["content"]
        rejected = assignment["rejected_submissions"]
        result = {
            "assignment_id": assignment_id, "result_id": effect_id,
            "output_contract_version": assignment["output_contract"],
            "artifacts": [{"artifact_id": artifact_id, "digest": _content_digest(content.encode()), "immutable": True}],
            "finding_dispositions": payload["finding_dispositions"],
        }
        if rejected:
            result["supersedes_submission_id"] = rejected[0]["submission_id"]
        return self._record(
            run_id, **actor, result=result, artifacts={artifact_id: content},
            trusted_usage=usage, trusted_live=True,
        )

    def _content(self, content_digest: str) -> bytes:
        with self.store.transaction(write=False) as db:
            row = db.execute("SELECT content FROM broker_artifacts WHERE digest = ?", (content_digest,)).fetchone()
        if row is None or _content_digest(row[0]) != content_digest:
            _refuse("REFUSE_RESULT", "stored dependency is missing or does not match its digest")
        return row[0]

    def _inputs(self, assignment: Record) -> dict[str, bytes]:
        return {
            artifact_id: self._content(content_digest)
            for artifact_id, content_digest in zip(
                assignment["input_artifact_ids"], assignment["input_artifact_digests"], strict=True,
            )
        }

    def record(
        self, run_id: str, *, assignment_id: str, session_id: str, result: Mapping[str, object],
        artifacts: Mapping[str, str],
    ) -> Record:
        return self._record(run_id, assignment_id=assignment_id, session_id=session_id,
                            result=result, artifacts=artifacts)

    def _record(
        self, run_id: str, *, assignment_id: str, session_id: str, result: Mapping[str, object],
        artifacts: Mapping[str, str], trusted_usage: Mapping[str, object] | None = None,
        trusted_live: bool = False,
    ) -> Record:
        run = self.inspect(run_id)
        self._policy(run)
        assignment = self._actor(run, assignment_id, session_id, "submit", trusted_live=trusted_live)
        if not isinstance(result, Mapping) or not isinstance(artifacts, Mapping):
            _refuse("REFUSE_RESULT", "result and artifact payloads must be objects")
        raw = {**result, "checks": [], "usage": trusted_usage}
        draft = validate_result_envelope(
            raw, assignment={**assignment, "required_checks": []},
            output_contract=assignment["output_contract"],
        )
        content_by_id = _artifact_bytes(draft["artifacts"], artifacts)
        _, step = self._step(run, assignment["step_id"])
        verdict = None
        if engine.feature_gate(run, step):
            if len(content_by_id) != 1:
                _refuse("REFUSE_RESULT", "gate requires exactly one verdict artifact")
            try:
                verdict = json.loads(next(iter(content_by_id.values())))
            except (ValueError, RecursionError):
                _refuse("REFUSE_RESULT", "gate verdict artifact must be JSON")
            verdict = engine.validate_feature_verdict(assignment, verdict)
        request_digest = digest(draft)
        result_id = draft["result_id"]
        stored = self._saved_result(assignment_id, result_id, request_digest)
        if stored is not None:
            return engine.submit_result(self.store, assignment_id=assignment_id, result=stored)
        if (
            assignment_id not in run["assignment_ids"].values()
            or assignment["revision"] != run["revision"] or run["status"] != "running"
        ):
            _refuse("REFUSE_STALE", "assignment is not current")
        inputs = self._inputs(assignment)
        observations = []
        for check_id in assignment["required_checks"]:
            check = self.checks.get(check_id)
            if check is None:
                _refuse("REFUSE_RESULT", f"no trusted runner for {check_id}")
            exit_code = check(MappingProxyType(content_by_id), MappingProxyType(inputs))
            if type(exit_code) is not int or exit_code != 0:
                _refuse("REFUSE_RESULT", f"required server check did not pass: {check_id}")
            observations.append({
                "check_id": check_id, "observed_result": "pass", "exit_code": exit_code,
                "evidence_digest": digest({
                    "assignment_id": assignment_id, "result_id": result_id,
                    "check_id": check_id, "exit_code": exit_code, "artifacts": draft["artifacts"],
                    "inputs": assignment["input_artifact_digests"],
                }),
            })
        verified = validate_result_envelope(
            {**draft, "checks": observations}, assignment=assignment,
            output_contract=assignment["output_contract"],
        )
        if verdict is not None:
            verified["gate_verdict"] = verdict
        self._policy(self.inspect(run_id))
        with self.store.transaction() as db:
            for entry in draft["artifacts"]:
                db.execute(
                    "INSERT OR IGNORE INTO broker_artifacts VALUES (?, ?)",
                    (entry["digest"], content_by_id[entry["artifact_id"]]),
                )
            db.execute(
                "INSERT OR IGNORE INTO broker_results VALUES (?, ?, ?, ?)",
                (assignment_id, result_id, request_digest, canonical_json(verified)),
            )
        stored = self._saved_result(assignment_id, result_id, request_digest)
        return engine.submit_result(self.store, assignment_id=assignment_id, result=stored)

    def _saved_result(self, assignment_id: str, result_id: str, request_digest: str) -> Record | None:
        with self.store.transaction(write=False) as db:
            row = db.execute(
                "SELECT request_digest, result FROM broker_results WHERE assignment_id = ? AND result_id = ?",
                (assignment_id, result_id),
            ).fetchone()
        if row is None:
            return None
        if row[0] != request_digest:
            _refuse("REFUSE_STALE", "result identifier already binds a different command")
        return json.loads(row[1])

    def reject(
        self, run_id: str, *, assignment_id: str, session_id: str, submission_id: str,
        rejection: Mapping[str, object],
    ) -> Record:
        return self._reject(run_id, assignment_id=assignment_id, session_id=session_id,
                            submission_id=submission_id, rejection=rejection)

    def _reject(
        self, run_id: str, *, assignment_id: str, session_id: str, submission_id: str,
        rejection: Mapping[str, object], trusted_live: bool = False,
    ) -> Record:
        run = self.inspect(run_id)
        self._policy(run)
        self._actor(run, assignment_id, session_id, "reject", trusted_live=trusted_live)
        return engine.reject_submission(
            self.store, reviewer_assignment_id=assignment_id,
            submission_id=submission_id, rejection=redact_obj(rejection),
        )

    def assign_peer(
        self, run_id: str, *, expected_version: int, step_id: str,
        provider: Mapping[str, object], worker_id: str | None = None,
    ) -> Record:
        run = self.inspect(run_id)
        self._policy(run)
        binding = engine._provider(run, provider)
        if binding["transport_kind"] != "mock" or binding["provider_id"] != "mock":
            _refuse("REFUSE_PROVIDER", "only explicit offline participants can be assigned")
        _, step = self._step(run, step_id)
        pack = self._pack(
            {"allowed_actions": ["message"], "exclusive_paths": [],
             "required_policy_ids": step["required_policy_ids"]},
            step["role_id"], "",
        )
        if "message" not in pack["permissions"]["allowed_actions"]:
            _refuse("REFUSE_POLICY", "the peer role cannot message")
        return engine.create_message_assignment(
            self.store, run_id=run_id, expected_version=expected_version, step_id=step_id,
            agent_id=self._worker(step, worker_id), provider=binding,
        )

    def message(
        self, run_id: str, *, assignment_id: str, session_id: str, recipient_step_id: str,
        message: Mapping[str, object],
    ) -> Record:
        return self._message(run_id, assignment_id=assignment_id, session_id=session_id,
                             recipient_step_id=recipient_step_id, message=message)

    def _message(
        self, run_id: str, *, assignment_id: str, session_id: str, recipient_step_id: str,
        message: Mapping[str, object], trusted_live: bool = False,
    ) -> Record:
        run = self.inspect(run_id)
        self._policy(run)
        assignment = self._actor(run, assignment_id, session_id, "message", trusted_live=trusted_live)
        return deliver_message(
            self.store, assignment=assignment, recipient_step_id=recipient_step_id, message=message,
        )

    def resume(self, run_id: str, *, expected_version: int, reason: str, event_id: str) -> Record:
        run = self.inspect(run_id)
        self._policy(run)
        return engine.resume_run(
            self.store, run_id=run_id, expected_version=expected_version,
            decision={"actor_id": "local-operator", "reason": redact_text(reason),
                      "event_id": event_id, "policy_resolved": True},
        )

    def reconcile(
        self, run_id: str, *, expected_version: int, effect_id: str,
        outcome: str, reason: str, event_id: str,
    ) -> Record:
        run = self.inspect(run_id)
        # An operator may resolve what already happened even after the run has been revoked.
        if not run["revoked"] and run["status"] not in {"cancelled", "complete"}:
            try:
                self._policy(run)
            except WorkflowContractError:
                run = self.inspect(run_id)
                if not run["revoked"]:
                    raise
        return engine.reconcile_outbox(
            self.store, run_id=run_id, expected_version=expected_version, effect_id=effect_id,
            outcome=outcome, decision={
                "event_id": event_id, "actor_id": "local-operator", "reason": redact_text(reason),
            },
        )

    def retry_dispatch(self, run_id: str, *, expected_version: int, effect_id: str) -> Record:
        run = self.inspect(run_id)
        task = self._policy(run)
        effects = self.store.list_outbox(run_id)
        effect = next((
            entry for entry in effects if entry["kind"] == "dispatch" and entry["status"] == "pending"
            and (entry["effect_id"] == effect_id or entry.get("replaces_effect_id") == effect_id)
        ), None)
        if effect is None:
            _refuse("REFUSE_OUTBOX", "no authorized pending dispatch")
        assignment = self.store.get_assignment(effect["payload"]["assignment_id"])
        engine._current(run, assignment, "submit")
        _, step = self._step(run, assignment["step_id"])
        engine.feature_gate(run, step)
        missing = set(assignment["required_checks"]) - self.checks.keys()
        if missing:
            _refuse("REFUSE_RESULT", "no trusted runner for " + ", ".join(sorted(missing)))
        predecessors = [run["submissions"][key] for key in assignment["predecessor_submission_ids"]]
        payload = {"predecessors": predecessors, "findings": assignment["rejection_findings"]}
        handoff = canonical_json(redact_obj(payload)) if predecessors or payload["findings"] else None
        dispatch = self._dispatch_payload(run, assignment, task, handoff=handoff)
        if assignment["provider"]["transport_kind"] == "app_server_stdio":
            with self.codex_connection(assignment["provider"]) as connection:
                self._require_live(connection)
                return self._execute_live(connection, dispatch, expected_version=expected_version, effect=effect)
        self._policy(self.inspect(run_id))
        engine.claim_outbox(self.store, effect_id=effect["effect_id"], expected_version=expected_version)
        return dispatch

    def complete(self, run_id: str) -> Record:
        run = self.inspect(run_id)
        if run["status"] == "complete":
            return run
        self._policy(run)
        if run["status"] != "completion_pending":
            _refuse("REFUSE_HOOK", "run is not awaiting completion")
        effects = [
            effect for effect in self.store.list_outbox(run_id)
            if effect["kind"] == "hook" and effect["revision"] == run["revision"]
            and effect["status"] != "not_delivered"
        ]
        if len(effects) != 1 or effects[0]["status"] != "pending":
            _refuse("REFUSE_HOOK", "the completion effect needs reconciliation")
        effect = effects[0]
        hook_id = effect["payload"]["hook_id"]
        hook = self.hooks.get(hook_id)
        if hook_id != "none" and hook is None:
            _refuse("REFUSE_HOOK", "completion hook has no trusted handler")
        effect_id = effect["effect_id"]
        self._policy(self.inspect(run_id))
        engine.claim_outbox(self.store, effect_id=effect_id, expected_version=run["version"])
        try:
            if hook is not None and hook_id != "none":
                hook(run)
        except Exception:
            engine.reconcile_outbox(self.store, effect_id=effect_id, outcome="uncertain")
            _refuse("REFUSE_HOOK", "completion effect could not be verified")
        engine.reconcile_outbox(self.store, effect_id=effect_id, outcome="succeeded")
        return self.inspect(run_id)


def _content_digest(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def _live_payload(raw: Mapping[str, object]) -> Record:
    if not isinstance(raw, Mapping) or set(raw) != set(_LIVE_SCHEMA["required"]):
        _refuse("REFUSE_RESULT", "live output has unexpected fields")
    action = raw["action"]
    if action not in ("submit", "reject", "message"):
        _refuse("REFUSE_RESULT", "live output has an unknown action")
    if any(raw[field] is not None for field in ("submit", "reject", "message") if field != action):
        _refuse("REFUSE_RESULT", "live output must select exactly one action")
    payload = raw[action]
    schema = _LIVE_SCHEMA["properties"][action]["anyOf"][0]
    if not isinstance(payload, Mapping) or set(payload) != set(schema["required"]):
        _refuse("REFUSE_RESULT", "live action has unexpected fields")
    for field, rule in schema["properties"].items():
        value = payload[field]
        if (
            rule["type"] == "string" and not isinstance(value, str)
            or rule["type"] == "array" and not isinstance(value, list)
            or "enum" in rule and value not in rule["enum"]
        ):
            _refuse("REFUSE_RESULT", "live action has invalid fields")
    if action == "submit" and len(payload["content"].encode()) > MAX_ARTIFACT_BYTES:
        _refuse("REFUSE_RESULT", "live artifact exceeds its size limit")
    return dict(raw)


def _artifact_bytes(references: list[Record], artifacts: Mapping[str, str]) -> dict[str, bytes]:
    if set(artifacts) != {entry["artifact_id"] for entry in references}:
        _refuse("REFUSE_RESULT", "artifact payloads must match their references")
    payloads: dict[str, bytes] = {}
    for entry in references:
        key = entry["artifact_id"]
        value = artifacts[key]
        if not isinstance(value, str):
            _refuse("REFUSE_RESULT", "artifact payloads must be UTF-8 text")
        try:
            content = value.encode("utf-8")
        except UnicodeEncodeError:
            _refuse("REFUSE_RESULT", "artifact payloads must be UTF-8 text")
        if len(content) > MAX_ARTIFACT_BYTES or _content_digest(content) != entry["digest"]:
            _refuse("REFUSE_RESULT", "artifact payload exceeds its limit or has a mismatched digest")
        payloads[key] = content
    if sum(map(len, payloads.values())) > MAX_ARTIFACT_BYTES:
        _refuse("REFUSE_RESULT", "combined artifact payload exceeds its limit")
    return payloads
