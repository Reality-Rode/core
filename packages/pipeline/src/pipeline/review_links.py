"""Tie a separate reviewer session to the exact work of one author session.

Specialist tickets have no workflow handoff, so nothing else connects a verdict to the
person whose work came back. The reviewer names the author at admission. The harness
fingerprints the files, opens the ledger request and fills in its identifiers when the
verdict is recorded.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from . import git_enforcement, review_events

MAX_FILES = 5_000
MAX_BYTES = 8 * 1024**3
_CLOSED = ("completed", "cancelled")


def is_reviewer(state: dict) -> bool:
    return review_events.gate_for_role(state.get("role_id")) is not None


def check_author(author: dict | None, author_id: str, reviewer_id: str, *, org_id: str, team_id: str | None) -> None:
    """Refuse an unusable author before the reviewer is admitted."""
    if author_id == reviewer_id:
        raise ValueError("A session cannot review its own work")
    if (not author or author.get("session_id") != author_id or author.get("org_id", "default") != org_id
            or author.get("team_id") != team_id):
        raise ValueError("--reviews needs an admitted author session in the same organization and team")
    if author.get("experiment_id"):
        raise ValueError("Experiment sessions use review-request")
    if any(author.get(key) for key in _CLOSED) or not author.get("role_id"):
        raise ValueError("The author session is no longer active")
    if not author.get("turn"):
        raise ValueError("Record the author's turn before starting its review")


def _changed(author: dict) -> set[str]:
    """List the author's changes. A Studio project folder is shared, so changes elsewhere are someone else's."""
    changed = set((author.get("last_git_check") or {}).get("changed") or [])
    assigned = author.get("assigned_paths") or []
    if not author.get("studio_mode") or not assigned or {".", "./"}.intersection(assigned):
        return changed
    return {path for path in changed if git_enforcement.path_allowed(path, assigned)}


def _assigned_folders(author: dict) -> set[str]:
    folders = set()
    for raw in author.get("assigned_paths") or []:
        path = raw.replace("\\", "/").removeprefix("./")
        path = path[:-2] if path.endswith("/**") else path
        if path not in ("", ".") and not any(char in path for char in "*?["):
            folders.add(path)
    return folders


def _submitted_paths(author: dict) -> list[str]:
    """Git can ignore large assets, so a ticket's own folders count as well as its changed files."""
    changed = _changed(author)
    if author.get("studio_mode") == "ticket" and not author.get("assigned_paths"):
        return []  # A read-only ticket shares the folder, so the changes are someone else's.
    if changed and author.get("studio_mode") != "ticket":
        return sorted(changed)
    return sorted(changed | _assigned_folders(author))


def _files(root: Path, paths: list[str]) -> list[Path]:
    found: dict[str, Path] = {}
    for raw in paths:
        relative = git_enforcement.broker_relative_path(raw, allow_directory=True).rstrip("/")
        path = root / relative
        if not os.path.lexists(path):
            continue
        # Never follow a link out of the project while reading a submission.
        current = root
        for part in Path(relative).parts:
            current /= part
            if current.is_symlink() or current.is_junction():
                raise ValueError(f"The submission path uses a link: {raw}")
        if not path.is_dir():
            found[relative] = path
            continue

        def unreadable(error: OSError) -> None:
            raise ValueError(f"The submission folder could not be read: {raw}") from error

        for folder, folders, names in os.walk(path, onerror=unreadable):
            base = Path(folder)
            if any((base / name).is_symlink() or (base / name).is_junction() for name in folders):
                raise ValueError(f"The submission folder contains a link: {raw}")
            for name in names:
                found[(base / name).relative_to(root).as_posix()] = base / name
                if len(found) > MAX_FILES:
                    raise ValueError(f"The submission has more than {MAX_FILES} files. Name fewer with --submission")
    return [found[key] for key in sorted(found)]


def fingerprint(work: dict) -> tuple[str, int]:
    """Hash the submitted file names and contents, with the author's turn."""
    root = Path(work["root"])
    files = _files(root, work["paths"])
    if sum(path.lstat().st_size for path in files) > MAX_BYTES:
        raise ValueError("The submission is larger than 8 GB. Name fewer files with --submission")
    # A deleted file is part of the submission too.
    manifest = [[path, "missing"] for path in work["paths"] if not os.path.lexists(root / path)]
    for path in files:
        digest = git_enforcement._hash_file(path, passive_root=root)
        if digest.startswith("<"):
            raise ValueError(f"A submitted file could not be read safely: {path.relative_to(root).as_posix()}")
        manifest.append([path.relative_to(root).as_posix(), digest])
    body = json.dumps([work["author_session"], work["author_turn"], manifest], separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest(), len(files)


def _holds(root: Path, raw: str) -> bool:
    """Check for any file without the full checks, which apply only to the chosen folder."""
    path = root / git_enforcement.broker_relative_path(raw, allow_directory=True).rstrip("/")
    if not path.is_dir():
        return os.path.lexists(path)
    return any(names for _, _, names in os.walk(path))


def _absent(root: Path, paths: list[str], author: dict) -> tuple[list[str], list[str]]:
    """Split the paths without files into missing ones and deletions that Git recorded for the author."""
    gone = [path for path in paths if not _holds(root, path)]
    commit = (author.get("git_baseline") or {}).get("head_sha")
    removed = {path for path in _changed(author) if not os.path.lexists(root / path)}
    if not gone or not commit or not removed:
        return gone, []
    listed = git_enforcement._run_git(root, ["ls-tree", "-r", "--name-only", "-z", commit], passive=True)
    if listed is None or listed.returncode != 0:
        return gone, []
    # A file that Git never tracked is lost, not deleted. A file it did not report is only not checked out.
    removed &= set(listed.stdout.split("\0"))
    covered = removed | {parent.as_posix() for path in removed for parent in Path(path).parents}
    missing, deleted = [], []
    for path in gone:
        (deleted if path.replace("\\", "/").rstrip("/") in covered else missing).append(path)
    return missing, deleted


def _worktrees(root: Path) -> list[Path] | None:
    """List the other checkouts of this repository, or None if Git can't. Artists often save drafts in one."""
    listed = git_enforcement._run_git(root, ["worktree", "list", "--porcelain"], passive=True)
    if listed is None or listed.returncode != 0:
        return None
    found = [Path(line.removeprefix("worktree ")).resolve()
             for line in listed.stdout.splitlines() if line.startswith("worktree ")]
    return [path for path in found if path != root and path.is_dir()]


def _some(items: list) -> str:
    return ", ".join(map(str, items[:5])) + (f" and {len(items) - 5} more" if len(items) > 5 else "")


def _recorded(author: dict) -> str | None:
    """Return the checkout that surely holds the work. Studio authors in the project folder may have saved elsewhere."""
    if author.get("studio_mode"):
        return author.get("studio_worktree")
    return (author.get("git_baseline") or {}).get("worktree_root")


def _checkout(root: Path, author: dict) -> Path:
    """An author who worked in a known checkout is reviewed there. Never read another copy instead."""
    recorded = _recorded(author)
    if not recorded:
        return root
    own = Path(recorded).resolve()
    if own == root or own in (_worktrees(root) or []):
        return own
    if author.get("studio_mode"):
        raise ValueError(f"The author's worktree is missing: {own}. Restore it, or have a session in the project folder "
                         "record the imported work and review that session")
    raise ValueError(f"The author worked in {own}, which is not a known worktree of {root}. "
                     "If it still exists, start a new reviewer session with --repo set to that folder")


def _locate(root: Path, author: dict) -> tuple[Path, list[str], str]:
    """Find the author's files. Return their folder, their paths and a caution for the reviewer."""
    paths = _submitted_paths(author)
    if not paths:
        if author.get("assigned_paths"):
            raise ValueError("The author's assigned paths don't name a folder to review. "
                             "Name the files with --submission")
        return root, [], ""
    ticket = author.get("studio_mode") == "ticket"
    claims = (sorted(_assigned_folders(author)) if ticket else []) or paths
    missing, deleted = _absent(root, claims, author)
    # A recorded checkout is certain, so only guess without one.
    known = _recorded(author)
    worktrees = [] if known else _worktrees(root)
    # Other worktrees normally still have a deleted file, so only a ticket's whole folder is in doubt.
    doubtful = missing + (deleted if ticket else [])
    holders = [tree for tree in worktrees or [] if any(_holds(tree, path) for path in doubtful)]
    choose = ("Name the right files with --submission. If their worktree is outside the project folder, "
              "copy them into the project folder first")
    if holders and (deleted or len(missing) < len(claims)):
        raise ValueError("The project folder lacks some of the assigned paths. "
                         f"Worktrees that have them: {_some(holders)}. {choose}")
    if len(holders) > 1:
        raise ValueError(f"Several worktrees hold these files: {_some(holders)}. {choose}")
    if holders:
        absent = [path for path in claims if not _holds(holders[0], path)]
        return holders[0], claims, (f"Nothing was found at {_some(absent)}. " if absent else "") + (
            "These files are in a worktree, not the project folder. The harness can't tell who saved them, "
            "so confirm that they are this author's work before you judge them. ")
    if len(missing) == len(claims):
        if worktrees is None:
            raise ValueError(f"No submitted files were found in {root}, and Git could not list its worktrees. "
                             "Check access to the repository, or name the files with --submission")
        raise ValueError(f"No submitted files were found in {root}" + (" or its worktrees" if worktrees else "")
                         + ". Save the work in the author's assigned paths, or name the files with --submission")
    caution = f"Nothing was found at {_some(missing)}. " if missing else ""
    # Git saw changed files in this checkout. A folder with no recorded change may hold an old copy.
    by_folder = ticket or not _changed(author)
    if by_folder and worktrees is None:
        caution += "Git could not list the worktrees, so a newer copy may exist elsewhere. "
    copies = [tree for tree in worktrees or [] if by_folder and any(_holds(tree, path) for path in claims)]
    if copies:
        caution += (f"These worktrees also have files at the same paths: {_some(copies)}. If the author saved there, "
                    "stop and start a new reviewer session with --submission. ")
    return root, paths, caution


def _check_named(root: Path, paths: list[str], author: dict) -> None:
    """A mistyped path must not silently shrink the review."""
    if not paths:
        raise ValueError("--submission names no files")
    if missing := _absent(root, paths, author)[0]:
        raise ValueError(f"No files were found at {_some(missing)} in {root}. Check --submission")


def _view(state: dict, work: dict) -> dict:
    """Specialists and reviewers can hold tickets from different workflows of one team."""
    return {**state, "workflow_run_id": work["workflow_run_id"], "workflow_id": work["workflow_id"]}


def scope(state: dict) -> dict:
    work = state.get("review_assignment")
    return _view(state, work) if work else state


def link(data: Path, author: dict, reviewer: dict, root: Path, *,
         work_item: str | None = None, paths: list[str] | None = None) -> dict:
    """Open the request and return the assignment to save on the reviewer's session."""
    gate = review_events.gate_for_role(reviewer.get("role_id"))
    if gate is None:
        raise ValueError(f"--reviews needs a tester or reviewer role, not {reviewer.get('role_id')}")
    if reviewer.get("experiment_id"):
        raise ValueError("Experiment sessions use review-request")
    author_id, turn = author["session_id"], int(author["turn"])
    previous = reviewer.get("review_assignment")
    if previous:
        same = previous["author_session"] == author_id and previous["author_turn"] == turn
        if same and work_item in (None, previous["work_item_id"]) and paths in (None, previous["paths"]):
            return previous
        if not previous.get("decision"):
            raise ValueError("Record a verdict on the current review before starting another")
        if same:
            raise ValueError("This session already reviewed that turn")
    root = _checkout(Path(root).resolve(), author)
    caution = ""
    if paths is None:
        root, paths, caution = _locate(root, author)
    else:
        _check_named(root, paths, author)
    work = {
        "author_session": author_id, "author_role": author["role_id"], "author_turn": turn,
        "gate": gate, "work_item_id": work_item or author_id, "paths": paths,
        "workflow_id": author["workflow_id"], "root": str(root), "caution": caution,
    }
    try:
        digest, count = fingerprint(work)
    except ValueError as exc:
        raise ValueError(f"In {root}: {exc}") from exc
    if paths and not count:
        work["caution"] += "Every submitted file was deleted, so confirm that the deletion was intended. "
    submission = f"{author_id}:{turn}"
    run, parent = _round(data, author, reviewer, work, submission)
    work["workflow_run_id"] = run
    request = review_events.open_request(data, _view(author, work), _view(reviewer, work), {
        "work_item_id": work["work_item_id"], "submission_id": submission, "submission_digest": digest,
        "parent_submission_id": parent, "gate": gate,
        "brief_revision": "task:" + hashlib.sha256(str(author.get("task") or "").encode()).hexdigest()[:16],
    }, automatic=True)
    return {**work, "request_id": request["request_id"], "round": request["round"],
            "submission_digest": digest, "files": count}


def _round(data: Path, author: dict, reviewer: dict, work: dict, submission: str) -> tuple[str, str | None]:
    """Continue the job's last returned round. Anything else starts a new first round."""
    rows = [
        row for row in review_events.load_reviews(data, author.get("org_id", "default"))
        if row["source"] == "legacy" and row["team_id"] == (author.get("team_id") or "default")
        and row["work_item_id"] == work["work_item_id"] and row["gate"] == work["gate"]
    ]
    if rows and rows[-1]["decision"] == "return" and rows[-1]["submission_id"] != submission:
        last = rows[-1]
        work["workflow_id"] = last["workflow_id"]
        return last["workflow_run_id"], last["submission_id"]
    run = author.get("workflow_run_id") or author["session_id"]
    if any(row["workflow_run_id"] == run for row in rows):
        # An abandoned or accepted review stays as it was recorded.
        run = f"{reviewer['session_id']}:{submission}"
    return run, None


def decision(state: dict, payload: dict | None, outcome: str) -> dict | None:
    """Fill in a linked verdict, or refuse to finish the review without one."""
    work = state.get("review_assignment")
    if not work:
        return payload
    if payload is None:
        if outcome == "unknown" or work.get("decision"):
            return None
        raise ValueError(
            f"This session reviews {work['author_session']}. Add --review-decision-json with "
            "a decision of accept or return, and say what was wrong if you return it"
        )
    if payload.get("request_id", work["request_id"]) != work["request_id"]:
        return payload
    verdict = payload.get("decision")
    findings = payload.get("findings", [])
    if not isinstance(findings, list) or not all(isinstance(row, dict) for row in findings):
        raise ValueError("findings must be an array of objects")
    findings = [_finding(row, verdict) for row in findings]
    if verdict == "return" and not any(row["caused_return"] for row in findings):
        raise ValueError("A return needs at least one finding that says what was wrong")
    if verdict == "accept" and not work.get("decision") and fingerprint(work)[0] != work["submission_digest"]:
        # A return still describes the version that was read. An acceptance would cover unread files.
        raise ValueError("The submitted files changed during the review. Start a new review of the current files")
    return {
        "event_id": work["request_id"] + ":verdict",
        **({"repair_destination": work["author_role"]} if verdict == "return" else {}),
        **payload,
        "request_id": work["request_id"],
        "submission_digest": payload.get("submission_digest", work["submission_digest"]),
        "findings": findings,
    }


def _finding(row: dict, verdict: object) -> dict:
    filled = {"category": "general", "caused_return": verdict == "return", **row}
    if filled.get("criterion_id") is None:
        filled.setdefault("optional_item", "Reviewer finding")
    # The same defect keeps one ID across rounds, and different defects never share one.
    text = json.dumps([filled.get(key) for key in ("criterion_id", "expected", "observed")])
    filled.setdefault("finding_id", "finding-" + hashlib.sha256(text.encode()).hexdigest()[:16])
    return filled


def instructions(state: dict) -> str:
    work = state.get("review_assignment")
    if not work or work.get("decision") or state.get("completed"):
        return ""
    return (
        "\n\n## Review assignment\n"
        f"You are reviewing {work['author_role']} session {work['author_session']}, round {work['round']}. "
        f"The submission in {work['root']} was fingerprinted when you were admitted. Files: {work['files']}. "
        f"{work.get('caution', '')}"
        "Finish with the usual record command and add `--review-decision-json -`. Send one JSON object on stdin. "
        'To accept, send `{"decision":"accept"}`. To send work back, send '
        '`{"decision":"return","findings":[{"severity":"high","expected":"Lids touch the eyes",'
        '"observed":"A gap shows in the side view"}]}`. Severity is high, medium, low or unknown. '
        "List each defect separately and keep private details out. "
        "A passed or failed turn is refused until the verdict is included."
    )


def note(state: dict) -> str | None:
    """Tell a ticket holder how the next review gets connected."""
    if state.get("studio_mode") != "ticket" or state.get("completed") or state.get("review_assignment"):
        return None
    if is_reviewer(state):
        return ("No author is linked, so this verdict will not count for anyone's work. If you are reviewing another "
                "session, admit this session again with --reviews <author-session>.")
    if state.get("last_outcome") == "passed":
        return (f"To send this for review, admit the reviewer with --reviews {state['session_id']}. For a correction, "
                "give every review of the job the same --work-item.")
    return None
