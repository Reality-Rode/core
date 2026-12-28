"""Rehearse one authorized project or compare two owner-attested offline trials."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import secrets

from . import portability_checks
from .studio_playtest import _json, _plain_directory, _read_bytes
from .trial_projects import Project, parse_project


def _read(path: Path) -> bytes:
    _plain_directory(path.absolute().parent)
    return _read_bytes(path, 16 * 1024)


def _pin(digest: str, mode: str, nonce: str) -> dict:
    if mode not in ("independent", "rehearsal") or not re.fullmatch("[0-9a-f]{32}", nonce):
        raise ValueError("Invalid trial")
    raw = f"project-trial-v1/{mode}/{digest}/{nonce}".encode("ascii")
    return {"mode": mode, "nonce": nonce, "project_sha256": digest,
            "trial_id": hashlib.sha256(raw).hexdigest()}


def _binding(digest: str, pin: dict, project: Project, evidence: dict) -> bool:
    if type(pin) is not dict or type(evidence) is not dict:
        return False
    if type(pin.get("nonce")) is not str or pin.get("mode") not in ("rehearsal", "independent"):
        return False
    return (
        pin == _pin(digest, pin["mode"], pin["nonce"])
        and evidence.keys() == {"trial_id", "revision", "verifier", "before", "observed", "after_retry",
                                "applications", "decision"}
        and evidence["trial_id"] == pin["trial_id"]
        and evidence["revision"] == project.revision and evidence["verifier"] == project.verifier
        and all(type(evidence[k]) is str and re.fullmatch("[a-z0-9][a-z0-9-]{0,39}", evidence[k])
                for k in ("before", "observed", "after_retry"))
        and type(evidence["applications"]) is int and evidence["applications"] >= 0
        and evidence["decision"] in ("accepted", "rejected", "pending")
    )


def _pair(scene: Project, other: Project, scene_mode: str, other_mode: str) -> bool:
    return (
        scene_mode == other_mode == "independent"
        and scene.domain == "scene" and other.domain == "non-code"
        and scene.owner != other.owner and scene.project != other.project
    )


def _snapshot(path: Path) -> tuple[Project, str]:
    raw = _read(path)
    return parse_project(_json(raw)), hashlib.sha256(raw).hexdigest()


def _exercise(project: Project, digest: str) -> dict[str, bool]:
    checks = portability_checks.exercise_project(project.domain, project.adapter, digest)
    if (checks.keys() != {"delivery", "scope", "revocation", "recovery", "evidence"}
            or any(type(value) is not bool for value in checks.values())):
        raise ValueError("Incomplete controls")
    return checks


@dataclass(frozen=True)
class _Trial:
    project: Project
    digest: str
    mode: str
    evidence: dict

    def result(self) -> dict:
        checks = _exercise(self.project, self.digest)
        observed = self.evidence
        effect = (
            observed["before"] == self.project.initial
            and observed["observed"] == observed["after_retry"] == self.project.expected
        )
        once = observed["applications"] == 1
        return {
            "domain": self.project.domain, "mode": self.mode, "controls": checks,
            "effect_matches": effect, "applied_once": once, "owner_decision": observed["decision"],
            "passed": all(checks.values()) and effect and once and observed["decision"] == "accepted",
        }


def _load(project_path: Path, pin_path: Path, evidence_path: Path) -> _Trial:
    project, digest = _snapshot(project_path)
    pin, evidence = _json(_read(pin_path)), _json(_read(evidence_path))
    if not _binding(digest, pin, project, evidence):
        raise ValueError("Evidence does not match the pinned trial")
    return _Trial(project, digest, pin["mode"], evidence)


def _run(args: argparse.Namespace) -> dict:
    if args.command == "prepare":
        project, digest = _snapshot(args.project)
        checks = _exercise(project, digest)
        if not all(checks.values()):
            return {"passed": False, "controls": checks}
        mode = "independent" if args.confirm_independent else "rehearsal"
        return _pin(digest, mode, secrets.token_hex(16))
    if args.command == "verify":
        return _load(*args.trial).result()
    scene, other = _load(*args.scene), _load(*args.non_code)
    if not _pair(scene.project, other.project, scene.mode, other.mode):
        raise ValueError("Two independently owned trials are required")
    results = [scene.result(), other.result()]
    return {"trials": results, "passed": all(item["passed"] for item in results)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Check a snapshot and print its private trial pin")
    prepare.add_argument("--project", type=Path, required=True)
    prepare.add_argument("--confirm-permission", required=True, action="store_true",
                         help="You have permission to use this sanitized snapshot in isolation")
    prepare.add_argument("--confirm-independent", action="store_true",
                         help="The snapshot belongs to a separate team and has an independent verifier")
    triple = {"nargs": 3, "type": Path, "metavar": ("PROJECT", "PIN", "EVIDENCE"), "required": True}
    commands.add_parser("verify").add_argument("--trial", **triple)
    compare = commands.add_parser("compare")
    compare.add_argument("--scene", **triple)
    compare.add_argument("--non-code", **triple)
    args = parser.parse_args(argv)
    try:
        report = _run(args)
    except (OSError, ValueError, RecursionError, OverflowError):
        report = {"passed": False, "error": "Trial input refused. Check files, ownership and evidence binding."}
    print(json.dumps(report, indent=2))
    return 0 if report.get("passed", True) else 1


def controls() -> list[dict]:
    """Test the comparison rules on synthetic records. Never load private trial files here."""
    binding = independent = False
    try:
        fields = dict(owner="alpha", project="room", revision="a" * 40, domain="scene",
                      verifier="replay", initial="empty", expected="open", request="unlock",
                      refused="skip", transitions={"unlock": "open"})
        scene = parse_project(fields)
        other = parse_project({**fields, "owner": "beta", "project": "calendar", "domain": "non-code"})
        same = parse_project({**fields, "project": "calendar", "domain": "non-code"})
        digest = "a" * 64
        pin = _pin(digest, "independent", "1" * 32)
        evidence = dict(trial_id=pin["trial_id"], revision=scene.revision, verifier=scene.verifier,
                        before="empty", observed="open", after_retry="open", applications=1, decision="accepted")
        binding = (
            _binding(digest, pin, scene, evidence)
            and not _binding("b" * 64, pin, scene, evidence)
            and not _binding(digest, pin, scene, {**evidence, "revision": "b" * 40})
            and not _binding(digest, _pin(digest, "independent", "2" * 32), scene, evidence)
        )
        independent = (
            _pair(scene, other, "independent", "independent")
            and not _pair(scene, other, "rehearsal", "independent")
            and not _pair(scene, other, "independent", "rehearsal")
            and not _pair(scene, same, "independent", "independent")
        )
    except (ValueError, TypeError, KeyError):
        pass
    return [
        {"task_id": "trial-" + name, "agent_id": "trial", "passed": passed, "score": float(passed),
         "faults": [] if passed else ["Synthetic trial evidence check failed."], "timestamp": None}
        for name, passed in (("binding", binding), ("independence", independent))
    ]


if __name__ == "__main__":
    raise SystemExit(main())
