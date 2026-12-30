"""Prepare and score a comparison in private, trusted operator storage."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import stat
import sys

from harness import studio_evaluation as evaluation

from . import studio_review
from .org_resolver import find_code_root
from .records_location import overlaps_engine


_JSON_LIMIT = 1024 * 1024
_FRAME_LIMIT = 4 * 1024 * 1024
_MEDIA_LIMIT = 256 * 1024 * 1024
_DIGEST = re.compile(r"[0-9a-f]{64}")
_READ_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


class _OperatorError(Exception):
    """A diagnostic that is safe to display without revealing any inputs."""


class _MissingFrame(OSError):
    """A claimed frame leaf was absent from a validated directory."""


@contextmanager
def _stage(message: str):
    try:
        yield
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        raise _OperatorError(message) from exc


def _plain_entry(info: os.stat_result, *, directory: bool) -> bool:
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    return (
        expected_type(info.st_mode)
        and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        and (directory or info.st_nlink == 1)
    )


def _plain_directory(path: Path) -> None:
    for directory in (*reversed(path.parents), path):
        if not _plain_entry(directory.lstat(), directory=True):
            raise ValueError("Unsafe directory")


def _checkout_or_org(directory: Path) -> bool:
    marker = directory / ".git"
    try:
        info = marker.lstat()
    except FileNotFoundError:
        return os.path.lexists(directory / "org.yaml")
    # Linked worktrees use a .git file. A plain directory needs a HEAD marker.
    return (
        not _plain_entry(info, directory=True)
        or os.path.lexists(marker / "HEAD")
        or os.path.lexists(directory / "org.yaml")
    )


def _operator_path(path: Path) -> Path:
    with _stage("Use a plain local path in private operator storage outside checkouts and organizations."):
        if ".." in path.parts or path.drive and not path.is_absolute():
            raise ValueError("Unstable path")
        path = path.absolute()
        if str(path).startswith(("//", "\\\\")):
            raise ValueError("Network or device path")
        if os.name == "nt":
            # Refuse remote mapped drives before looking at any directory entries.
            from ctypes import windll

            if windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
                raise ValueError("Non-local drive")
            reserved = getattr(os.path, "isreserved", lambda value: Path(value).is_reserved())
            for part in path.parts[1:]:
                if ":" in part or part.rstrip(" .") != part or reserved(part):
                    raise ValueError("Reserved path")
        if overlaps_engine(find_code_root(), path):
            raise ValueError("Path is in the engine checkout")
        if any(part.casefold() == ".env" or part.casefold().startswith(".env.") for part in path.parts):
            raise ValueError("Environment file")
        _plain_directory(path.parent)
        if any(_checkout_or_org(directory) for directory in path.parents):
            raise ValueError("Path is in a checkout or organization")
    return path


def _read_bytes(path: Path, limit: int, *, initial: os.stat_result | None = None) -> bytes:
    if initial is None:
        initial = path.lstat()
    if not _plain_entry(initial, directory=False) or initial.st_size > limit:
        raise ValueError("Unsafe or oversized file")
    with open(
        path, "rb", opener=lambda filename, flags: os.open(filename, flags | _READ_FLAGS),
    ) as stream:
        opened = os.fstat(stream.fileno())
        if not _plain_entry(opened, directory=False) or not os.path.samestat(initial, opened):
            raise ValueError("File changed during open")
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError("File exceeds size limit")
    return content


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return obj


def _json_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("Non-finite JSON number")
    return value


def _read_json(path: Path, label: str, expected_type: type):
    path = _operator_path(path)
    with _stage(f"{label} must be a plain UTF-8 JSON file within 1 MiB, with valid values and unique fields."):
        value = json.loads(
            _read_bytes(path, _JSON_LIMIT).decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_float=_json_float,
            parse_constant=_json_float,
        )
        if type(value) is not expected_type:
            raise ValueError("Wrong JSON type")
    return value


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _write_new(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
    except OSError:
        path.unlink()
        raise


def _write_json(path: Path, value: object) -> None:
    with _stage("The output file must be new and writable."):
        _write_new(_operator_path(path), _json_bytes(value))


def _read_frame(media: Path, digest: str) -> bytes:
    if not _DIGEST.fullmatch(digest):
        raise ValueError("Invalid frame digest")
    _plain_directory(media)
    path = media / f"{digest}.png"
    try:
        initial = path.lstat()
    except FileNotFoundError as exc:
        _plain_directory(media)
        raise _MissingFrame from exc
    return _read_bytes(path, _FRAME_LIMIT, initial=initial)


def _study_inputs(args: argparse.Namespace) -> tuple[dict, list[dict], list[dict], Path]:
    plan = _read_json(args.plan, "The frozen plan", dict)
    attempts = _read_json(args.attempts, "The attempt list", list)
    with _stage("The frozen plan or attempt receipts failed validation."):
        pairs = evaluation.eligible_pairs(plan, attempts)
    media = _operator_path(args.media / "_frame").parent
    missing = set()
    with _stage("A claimed frame is unsafe, unreadable, too large, or fails PNG or digest validation."):
        remaining = _MEDIA_LIMIT
        for digest in dict.fromkeys(digest for attempt in attempts for digest in attempt["frames"]):
            try:
                raw = _read_frame(media, digest)
            except _MissingFrame:
                missing.add(digest)
                continue
            remaining -= len(raw)
            if remaining < 0:
                raise _OperatorError("Claimed media exceed the 256 MiB verification limit.")
            studio_review.validate_frame(digest, raw)
    if missing:
        attempts = [
            {**attempt, "frames": []} if missing.intersection(attempt["frames"]) else attempt
            for attempt in attempts
        ]
        with _stage("The frozen plan or attempt receipts failed validation."):
            pairs = evaluation.eligible_pairs(plan, attempts)
    return plan, attempts, pairs, media


def _freeze(args: argparse.Namespace) -> None:
    config = _read_json(args.config, "The configuration", dict)
    with _stage("The configuration failed validation."):
        plan = evaluation.freeze(config)
    _write_json(args.out, plan)


def _review(args: argparse.Namespace) -> None:
    plan, _, pairs, media = _study_inputs(args)
    with _stage("The eligible comparisons could not be prepared for review."):
        html, key = studio_review.make_review(plan["plan_id"], pairs, lambda digest: _read_frame(media, digest))
        page, private_key = html.encode("utf-8"), _json_bytes(key)
    destination = _operator_path(args.out)
    with _stage("The review output must be a new, writable directory."):
        destination.mkdir(mode=0o700)
        key_path = destination / "private-key.json"
        try:
            _write_new(key_path, private_key)
            try:
                _write_new(destination / "review.html", page)
            except OSError:
                key_path.unlink()
                raise
        except OSError:
            destination.rmdir()
            raise


def _score(args: argparse.Namespace) -> None:
    if (args.key is None) != (args.answers is None):
        raise _OperatorError("Supply both --key and --answers to include director judgments.")
    plan, attempts, pairs, _ = _study_inputs(args)
    judgments = []
    if args.key is not None:
        key = _read_json(args.key, "The private review key", dict)
        answers = _read_json(args.answers, "The director answers", dict)
        with _stage("The director answers or private key are invalid or stale for this review and its evidence."):
            judgments = studio_review.read_review(plan["plan_id"], pairs, key, answers)
    with _stage("The study evidence could not be scored."):
        aggregate = evaluation.score(plan, attempts, judgments)
    _write_json(args.out, aggregate)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("freeze", help="Freeze the six-ticket trial plan", allow_abbrev=False)
    freeze.add_argument("--config", type=Path, required=True, help="Private study configuration JSON")
    freeze.add_argument("--out", type=Path, required=True, help="New frozen plan file")
    freeze.set_defaults(run=_freeze)
    review = commands.add_parser("review", help="Prepare a local blind review and private key", allow_abbrev=False)
    score = commands.add_parser("score", help="Score the evidence and optional director answers", allow_abbrev=False)
    for command in (review, score):
        command.add_argument("--plan", type=Path, required=True, help="Frozen plan JSON")
        command.add_argument("--attempts", type=Path, required=True, help="Operator-verified attempt receipts JSON")
        command.add_argument("--media", type=Path, required=True, help="Private directory of PNGs named by digest")
    review.add_argument("--out", type=Path, required=True, help="New private directory for the review page and key")
    score.add_argument("--out", type=Path, required=True, help="New aggregate score file")
    review.set_defaults(run=_review)
    score.add_argument("--key", type=Path, help="Operator-only key issued with this review")
    score.add_argument("--answers", type=Path, help="Director answers downloaded from the review page")
    score.set_defaults(run=_score)
    commands.add_parser("check", help="Run the offline evidence controls", allow_abbrev=False)
    args = parser.parse_args(argv)
    if args.command == "check":
        rows = evaluation.controls()
        sys.stdout.write(_json_bytes(rows).decode("utf-8"))
        return 0 if rows and all(row["passed"] for row in rows) else 1
    try:
        args.run(args)
    except _OperatorError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
