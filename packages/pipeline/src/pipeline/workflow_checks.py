"""Host-provisioned observations for managed feature delivery gates."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from .workflow_spec import WorkflowContractError
from .workflow_store import Record, canonical_json, digest

CHECK_KINDS = {
    "trusted-test": "test-execution",
    "trusted-review": "code-review",
    "trusted-security": "security-review",
}
_ISSUER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_LIMIT = 64 * 1024


def _unique_fields(items: list[tuple[str, object]]) -> Record:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate JSON field")
    return result


def _parse_document(payload: bytes) -> object:
    return json.loads(payload, object_pairs_hook=_unique_fields)


def validate_issuers(value: object) -> dict[str, str]:
    if value is None:
        return {}
    if (
        not isinstance(value, dict) or set(value) != set(CHECK_KINDS)
        or any(not isinstance(item, str) or not _ISSUER.fullmatch(item) for item in value.values())
        or len(set(value.values())) != len(value)
    ):
        raise WorkflowContractError("REFUSE_EVIDENCE: configure an independent issuer for every production check")
    return dict(value)


def _protected(path: Path, *, directory: bool) -> os.stat_result:
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (not directory and info.st_nlink != 1)
        or (os.name != "nt" and (info.st_uid != os.geteuid() or info.st_mode & 0o077))
    ):
        raise OSError("unprotected host evidence path")
    return info


class TrustedChecks:
    """Read immutable records from the local operator's protected evidence directory."""

    def __init__(self, directory: Path, issuers: Mapping[str, str]):
        self.directory = directory.absolute()
        self.issuers = validate_issuers(dict(issuers))

    def _path(self, binding: Record) -> Path:
        if self.directory.resolve() != self.directory:
            raise OSError("host evidence directory is redirected")
        return self.directory / digest(binding).removeprefix("sha256:") / "observation.json"

    def _validate(self, binding: Record, raw: object) -> Record:
        check_id = binding["check_id"]
        if not isinstance(raw, dict) or set(raw) != {
            "version", "binding", "issuer", "kind", "observed_result", "exit_code", "source_digest",
        }:
            raise WorkflowContractError("REFUSE_EVIDENCE: evidence fields are invalid")
        verdict = raw["observed_result"]
        exit_code = raw["exit_code"]
        if (
            type(raw["version"]) is not int or raw["version"] != 1
            or canonical_json(raw["binding"]) != canonical_json(binding)
            or check_id not in self.issuers or raw["issuer"] != self.issuers[check_id]
            or raw["kind"] != CHECK_KINDS[check_id]
            or verdict not in ("pass", "fail") or type(exit_code) is not int
            or (exit_code == 0) != (verdict == "pass")
            or not isinstance(raw["source_digest"], str) or not _DIGEST.fullmatch(raw["source_digest"])
        ):
            raise WorkflowContractError("REFUSE_EVIDENCE: evidence does not match the configured issuer and exact gate binding")
        return raw

    def observe(self, binding: Record) -> Record:
        try:
            path = self._path(binding)
            _protected(self.directory, directory=True)
            _protected(path.parent, directory=True)
            initial = _protected(path, directory=False)
            with path.open("rb") as file:
                if not os.path.samestat(initial, os.fstat(file.fileno())):
                    raise OSError("host evidence changed during open")
                payload = file.read(_LIMIT + 1)
            if len(payload) > _LIMIT:
                raise OSError("host evidence exceeds its limit")
            raw = _parse_document(payload)
        except FileNotFoundError as exc:
            raise WorkflowContractError("REFUSE_EVIDENCE: waiting for the independent gate observation") from exc
        except (OSError, ValueError, RecursionError) as exc:
            raise WorkflowContractError("REFUSE_EVIDENCE: host evidence cannot be read safely") from exc
        evidence = self._validate(binding, raw)
        return {
            "check_id": binding["check_id"], "observed_result": evidence["observed_result"],
            "exit_code": evidence["exit_code"], "evidence_digest": digest(evidence),
        }

    def provision(self, binding: Record, raw: object) -> Record:
        evidence = self._validate(binding, raw)
        content = canonical_json(evidence).encode()
        if len(content) > _LIMIT:
            raise WorkflowContractError("REFUSE_EVIDENCE: host evidence exceeds its limit")
        try:
            path = self._path(binding)
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            _protected(self.directory, directory=True)
            with TemporaryDirectory(dir=self.directory, prefix=".pending-") as temporary:
                staging = Path(temporary) / "evidence"
                staging.mkdir(mode=0o700)
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                descriptor = os.open(staging / path.name, flags, 0o600)
                with os.fdopen(descriptor, "wb") as file:
                    file.write(content)
                    file.flush()
                    os.fsync(file.fileno())
                # Publishing the nonempty directory is atomic and cannot replace a prior observation.
                try:
                    staging.rename(path.parent)
                except OSError:
                    if not path.is_file():
                        raise
        except OSError as exc:
            raise WorkflowContractError("REFUSE_EVIDENCE: host evidence could not be published safely") from exc
        observation = self.observe(binding)
        if observation["evidence_digest"] != digest(evidence):
            raise WorkflowContractError("REFUSE_EVIDENCE: an independent observation is already sealed for this binding")
        return observation


def main(argv: list[str] | None = None) -> int:
    from .org_context import resolve_org
    from .org_resolver import find_code_root
    from .workflow_access import WorkflowAccess
    from .workflow_controller import refusal

    parser = argparse.ArgumentParser(prog="python -m pipeline.workflow_checks")
    parser.add_argument("operation", choices=("challenge", "attest"))
    parser.add_argument("--org", required=True)
    parser.add_argument("--run", required=True)
    args = parser.parse_args(argv)
    try:
        access = WorkflowAccess(resolve_org(find_code_root(), args.org))
        access.require_operator()
        access.authorization()
        controller = access.controller()
        if args.operation == "challenge":
            output = {"ok": True, **controller.gate_challenge(args.run)}
        else:
            payload = sys.stdin.buffer.read(_LIMIT + 1)
            if len(payload) > _LIMIT:
                raise WorkflowContractError("REFUSE_EVIDENCE: host evidence exceeds its limit")
            try:
                raw = _parse_document(payload)
            except (ValueError, RecursionError) as exc:
                raise WorkflowContractError("REFUSE_EVIDENCE: expected a JSON evidence record") from exc
            challenge = controller.gate_challenge(args.run)
            output = {"ok": True, "observation": controller.trusted_checks.provision(challenge["binding"], raw)}
    except (OSError, ValueError) as exc:
        output = refusal(exc)
    print(json.dumps(output))
    return 0 if output["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
