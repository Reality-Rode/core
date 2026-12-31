"""Host authorization for managed workflows. Request fields never grant operator access."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from yaml import YAMLError

from .managed_providers import live_provider
from .org_context import resolve_org
from .org_resolver import OrgPaths, confined_path
from .records_location import overlaps_engine
from .role_injection_export import discover_active_docs
from .workflow_checks import TrustedChecks, validate_issuers
from .workflow_controller import STORE_FILENAME, WorkflowController
from .workflow_inputs import validate_grants
from .workflow_store import digest, read_assignment

_HEX_256 = re.compile(r"[0-9a-f]{64}")
_BASE_POLICIES = {"policy-destructive-ops": "1.0.0", "policy-secrets": "1.0.0"}
_OPERATOR_TOKEN = "RR_WORKFLOW_OPERATOR_TOKEN"
# A broad write assignment in the harness checkout must not reach another
# organization's data, or change the policy used to authorize the assignment.
_CONTROL_PATHS = ("orgs/", "knowledge/", "shared/policies/", ".reality-rode/")


def _profile_directory() -> Path:
    # Resolve the OS principal's home independently of request or shell environment overrides.
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        security = ctypes.WinDLL("advapi32", use_last_error=True)
        profile = ctypes.WinDLL("userenv", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        profile.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        token = wintypes.HANDLE()
        if not security.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            raise OSError("OS profile is unavailable")
        try:
            buffer = ctypes.create_unicode_buffer(32_768)
            size = wintypes.DWORD(len(buffer))
            if not profile.GetUserProfileDirectoryW(token, buffer, ctypes.byref(size)):
                raise OSError("OS profile is unavailable")
            home = Path(buffer.value)
        finally:
            kernel.CloseHandle(token)
    else:
        import pwd

        home = Path(pwd.getpwuid(os.geteuid()).pw_dir)
    return home / ".reality-rode"


def _access_path() -> Path:
    return _profile_directory() / "workflow-access.json"


def _rollout_record(org: OrgPaths) -> dict[str, Any]:
    try:
        source = _access_path()
        if source.is_symlink() or source.parent.resolve() != source.parent or not source.is_file():
            raise ValueError
        with source.open("rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise ValueError
            if os.name != "nt" and (metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077):
                raise ValueError
            data = stream.read(64 * 1024 + 1)
        if len(data) > 64 * 1024:
            raise ValueError
        config = json.loads(data)
        if not isinstance(config, dict) or config.get("version") != 1 or not isinstance(config.get("organizations"), list):
            raise ValueError
        matches = [
            item for item in config["organizations"]
            if isinstance(item, dict) and item.get("organization_id") == org.org_id
            and isinstance(item.get("repository_id"), str)
            and Path(item["repository_id"]).is_absolute()
            and Path(item["repository_id"]) == org.target_repo_root.resolve()
        ]
        if len(matches) != 1:
            raise ValueError
        return matches[0]
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise ValueError("REFUSE_ROLLOUT: managed workflows require a local organization rollout") from exc


def _authority_root() -> Path:
    return _profile_directory() / "workflow-authority"


class WorkflowAccess:
    """Revalidate organization policy for every controller catalog check."""

    def __init__(self, org: OrgPaths):
        self.org = org

    def require_operator(self) -> None:
        record = _rollout_record(self.org)
        token = os.environ.get(_OPERATOR_TOKEN, "")
        verifier = record.get("operator_token_sha256")
        try:
            expiry = datetime.fromisoformat(record["expires_at"])
            now = datetime.now(UTC)
            valid_window = now < expiry <= now + timedelta(hours=24)
        except (KeyError, TypeError, ValueError):
            valid_window = False
        if (
            not valid_window or not isinstance(verifier, str) or not _HEX_256.fullmatch(verifier)
            or not _HEX_256.fullmatch(token)
            or not hmac.compare_digest(hashlib.sha256(token.encode("ascii")).hexdigest(), verifier)
        ):
            raise ValueError("REFUSE_OPERATOR: an active local operator credential is required")

    def require_mock(self) -> None:
        record = _rollout_record(self.org)
        if record.get("allow_mock") is not True:
            raise ValueError("REFUSE_ROLLOUT: offline mock workflows require explicit opt-in")

    def require_live(self, provider: dict[str, Any]) -> None:
        """Some live providers stay off until the operator names them in the private access file."""
        known = live_provider(provider)
        allowed = _rollout_record(self.org).get("live_providers", [])
        if known is None or known.opt_in and (not isinstance(allowed, list) or known.provider_id not in allowed):
            raise ValueError("REFUSE_ROLLOUT: this live provider requires explicit opt-in")

    def _organization(self) -> OrgPaths:
        try:
            current = resolve_org(self.org.code_root, self.org.org_id)
        except (OSError, ValueError, YAMLError) as exc:
            raise ValueError("REFUSE_ORGANIZATION: managed workflow organization is unavailable") from exc
        if (
            current.target_repo_root != self.org.target_repo_root or current.knowledge_dir != self.org.knowledge_dir
            or current.data_dir != self.org.data_dir or (current.manifest and current.manifest.status != "active")
        ):
            raise ValueError("REFUSE_ORGANIZATION: managed workflow organization is inactive or changed")
        return current

    def shared_policies(self) -> dict[str, Path]:
        current = self._organization()
        manifest = current.manifest
        mandatory = dict(_BASE_POLICIES)
        if manifest:
            pins = {pin.id: pin for pin in manifest.shared_policies}
            if len(pins) != len(manifest.shared_policies) or any(
                pin.id in _BASE_POLICIES and (pin.mode != "mandatory" or pin.version != _BASE_POLICIES[pin.id])
                for pin in pins.values()
            ):
                raise ValueError("REFUSE_POLICY: mandatory shared policy pins are invalid")
            mandatory.update({pin.id: pin.version for pin in pins.values() if pin.mode == "mandatory"})

        active = {doc["id"]: doc for doc in discover_active_docs(current.knowledge_dir)}
        sources = {}
        for policy_id, version in mandatory.items():
            if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]{0,63}", version):
                raise ValueError("REFUSE_POLICY: a mandatory shared policy version is invalid")
            path = confined_path(current.code_root, f"shared/policies/{policy_id}/{version}.md")
            doc = active.get(policy_id)
            if (
                not path.is_file() or doc is None or doc["type"] != "policy"
                or doc["effective_from"] > datetime.now(UTC).date().isoformat()
                or (manifest and policy_id in manifest.excluded_ids)
                or doc["text"] != path.read_text(encoding="utf-8")
            ):
                raise ValueError("REFUSE_POLICY: a mandatory shared policy is missing or differs from its pin")
            sources[policy_id] = path
        return sources

    def authorization(self) -> dict[str, Any]:
        current = self._organization()
        rollout = _rollout_record(current)
        if rollout.get("enabled") is not True:
            raise ValueError("REFUSE_ROLLOUT: managed workflow rollout is disabled")
        manifest = current.manifest
        issuers = validate_issuers(rollout.get("trusted_check_issuers"))
        grants = validate_grants(rollout.get("project_inputs", []))
        restrictions = {"required_policy_ids": sorted(self.shared_policies())}
        if current.target_repo_root == current.code_root:
            restrictions["denied_paths"] = list(_CONTROL_PATHS)
            if any(grant["path"].casefold().startswith(_CONTROL_PATHS) for grant in grants):
                raise ValueError("REFUSE_INPUT: protected project path")
        return {
            "organization_id": current.org_id,
            "repository_id": str(current.target_repo_root),
            "active_role_ids": sorted(manifest.active_roles) if manifest else None,
            "excluded_ids": sorted(manifest.excluded_ids) if manifest else [],
            "allow_mock": rollout.get("allow_mock") is True,
            **({"project_inputs": grants} if grants else {}),
            **({"trusted_check_issuers": issuers} if issuers else {}),
            "restrictions": [restrictions],
        }

    def authorize_demo(self) -> None:
        self.require_operator()
        self.require_mock()
        self.authorization()

    def _authorize_delivery(self, assignment: dict[str, Any]) -> None:
        """Check the current operator proof again at delivery, including queued retries."""
        self.require_operator()
        if assignment["provider"]["transport_kind"] == "mock":
            self.require_mock()
        else:
            self.require_live(assignment["provider"])

    def resolve_team(self, workflow_id: str, team_id: str | None = None) -> str | None:
        """Resolve attribution against the installed teams of the authorized organization."""
        from .team_maps import build_team_map, export_teams, installed_teams, workflow_team_id

        current = self._organization()
        manifest = current.manifest
        try:
            teams, _ = installed_teams(current.org_root, manifest)
        except ValueError:
            if team_id is None:
                return None
            raise ValueError("REFUSE_TEAM: installed teams are unavailable") from None
        if not teams:
            return workflow_team_id([], workflow_id, team_id)
        team_map = build_team_map(
            current.knowledge_dir, organization_id=current.org_id,
            active_role_ids=manifest.active_roles if manifest else None,
            excluded_ids=manifest.excluded_ids if manifest else (),
        )
        if not any(
            workflow["id"] == workflow_id and workflow["communication"] is not None
            for workflow in team_map["workflows"]
        ):
            return workflow_team_id([], workflow_id, team_id)
        return workflow_team_id(export_teams(teams, team_map), workflow_id, team_id)

    def live_input_root(self) -> Path:
        org = self.org
        namespace = digest([org.org_id, str(org.target_repo_root)]).removeprefix("sha256:")
        root = _authority_root().absolute() / namespace / "live-project-inputs"
        if root.resolve() != root or root.is_relative_to(org.target_repo_root) or overlaps_engine(org.code_root, root):
            raise ValueError("REFUSE_INPUT: live catalog storage must be outside both repositories")
        return root

    def live_read(self, run: dict, assignment: dict):
        from .studio_documents import studio_live_read
        from .workflow_references import select_grant

        current = self._organization()
        record = _rollout_record(current)
        if (record.get("enabled") is not True or run["organization_id"] != current.org_id
                or run["repository_id"] != str(current.target_repo_root)):
            raise ValueError("REFUSE_INPUT: live project reads are unavailable")
        manual = None
        if "live_project_reads" in record:
            self.require_operator()
            manual = select_grant(record["live_project_reads"], run, assignment,
                                  self.live_input_root(), self.resolve_team)
        studio = studio_live_read(self, run, assignment)
        if manual is not None and studio is not None:
            raise ValueError("REFUSE_CONFLICT: overlapping manual and Studio document grants")
        return manual or studio

    def controller(self, *, private_dispatch: bool = False, **kwargs: Any) -> WorkflowController:
        org = self.org
        manifest = org.manifest
        # The authority location is selected by the local OS profile, never by a request or a repository.
        namespace = digest([org.org_id, str(org.target_repo_root)]).removeprefix("sha256:")
        authority = _authority_root().absolute() / namespace
        if authority.resolve() != authority or authority.is_relative_to(org.target_repo_root):
            raise ValueError("REFUSE_EVIDENCE: workflow authority must be outside the target repository")
        try:
            issuers = validate_issuers(_rollout_record(org).get("trusted_check_issuers"))
        except ValueError:
            # Controller policy revalidation owns revocation after rollout drift.
            issuers = {}
        return WorkflowController(
            organization_id=org.org_id, repository=org.target_repo_root,
            knowledge_dir=org.knowledge_dir, data_dir=org.data_dir,
            active_role_ids=manifest.active_roles if manifest else None,
            default_workflow_id=manifest.default_workflow if manifest else "feature-delivery",
            excluded_ids=manifest.excluded_ids if manifest else (),
            patch_storage=authority / "patches",
            # The Studio subprocess can inherit operator credentials. Its response
            # channel is shared, so only the direct operator CLI opts in to bytes.
            project_input_root=authority / "project-inputs" if private_dispatch else None,
            authorize_delivery=self._authorize_delivery, live_read=self.live_read,
            trusted_checks=TrustedChecks(authority / "evidence", issuers) if issuers else None,
            authorization=self.authorization, team_resolver=self.resolve_team, **kwargs,
        )

    def require_worker(self, run_id: str, request: dict[str, Any]) -> None:
        """The assignment's random session identifier is its offline worker capability."""
        assignment_id = request.get("assignment_id")
        session_id = request.get("session_id")
        if not isinstance(assignment_id, str) or not isinstance(session_id, str) or not session_id.isascii():
            raise ValueError("REFUSE_ASSIGNMENT: a worker assignment credential is required")
        path = self.org.data_dir / STORE_FILENAME
        try:
            if not path.is_file() or path.resolve().parent != self.org.data_dir:
                raise ValueError
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                assignment = read_assignment(db, assignment_id)
        except (OSError, sqlite3.Error, ValueError) as exc:
            raise ValueError("REFUSE_ASSIGNMENT: a worker assignment credential is required") from exc
        if (
            assignment is None or assignment["run_id"] != run_id or assignment["organization_id"] != self.org.org_id
            or assignment["provider"]["transport_kind"] != "mock"
            or not hmac.compare_digest(assignment["session_id"], session_id)
        ):
            raise ValueError("REFUSE_ASSIGNMENT: a worker assignment credential is required")
        self.require_mock()
