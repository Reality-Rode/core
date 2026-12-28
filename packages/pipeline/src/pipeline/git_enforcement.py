"""Git-backed file-change enforcement for Reality Rode sessions.

Uses only Python stdlib so it runs with PYTHONPATH=packages/pipeline/src alone.
"""

from __future__ import annotations

import fnmatch
import hashlib
import ntpath
import re
import stat
import subprocess
from pathlib import Path, PureWindowsPath
from typing import Any, Iterable

RUNTIME_PREFIXES: tuple[str, ...] = (
    "data",
    "dashboard/public/data",
    "traces",
    "results",
)

_RESERVED_WINDOWS_PATH = getattr(ntpath, "isreserved", lambda value: PureWindowsPath(value).is_reserved())


def broker_relative_path(value: object, *, allow_directory: bool = False) -> str:
    """Parse a portable exact file path or a directory claim ending in a slash."""
    if not isinstance(value, str) or not value:
        raise ValueError("broker path must be a non-empty relative path")
    path = value.replace("\\", "/")
    directory = allow_directory and path.endswith("/")
    parts = (path[:-1] if directory else path).split("/")
    for part in parts:
        if (
            not part or part in (".", "..") or part.endswith((" ", "."))
            or re.search(r'[\x00-\x1f\x7f<>:"|?*\[\]~]', part)
            or _RESERVED_WINDOWS_PATH(part)
        ):
            raise ValueError("broker path contains an unsafe component")
    return path


def inspect_broker_path(root: Path, path: str) -> bool:
    """Check each component without following links. Return whether the file exists."""
    path = broker_relative_path(path)
    current = root.absolute()
    parts = path.split("/")
    for directory in (*reversed(current.parents), current):
        if not _broker_path_stat(directory, directory=True):
            if directory == current:
                raise ValueError("broker workspace does not exist")
    for index, part in enumerate(parts):
        current /= part
        directory = index < len(parts) - 1
        if not _broker_path_stat(current, directory=directory):
            if directory:
                raise ValueError("broker destination parent does not exist")
            return False
    return True


def _broker_path_stat(path: Path, *, directory: bool) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ValueError("broker could not inspect path") from exc
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("broker path contains a link or reparse point")
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("broker parent is not a directory")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("broker target must be a regular file without hard links")
    return True


def broker_changes(repo: Path, *, baseline_head: str) -> list[str]:
    """Inspect all tracked and untracked changes in a trusted isolated Git worktree."""
    root = _resolve_worktree_root(repo)
    if root is None or root != repo.absolute():
        raise ValueError("broker inspection requires the exact Git worktree root")
    head = _run_git(root, ["rev-parse", "HEAD"])
    if head is None or head.returncode or not baseline_head or head.stdout.strip() != baseline_head:
        raise ValueError("broker worktree HEAD differs from its baseline")
    status = _run_git(root, [
        "status", "--porcelain=v1", "-z", "-uno", "--no-renames", "--ignore-submodules=none",
    ], strict_encoding=True)
    # Omitting exclusion options includes ignored files.
    extras = _run_git(root, ["ls-files", "--others", "-z"], strict_encoding=True)
    if status is None or status.returncode or extras is None or extras.returncode:
        raise ValueError("broker could not inspect Git worktree changes")
    tracked = [entry[3:] for entry in status.stdout.split("\0") if entry]
    untracked = [entry for entry in extras.stdout.split("\0") if entry]
    return sorted({broker_relative_path(path) for path in tracked + untracked})


def _norm_path(path: str) -> str:
    """Normalize a relative repository path to POSIX forward slashes."""
    p = str(path or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/") if p.startswith("/") else p


def _run_git(repo: Path, args: list[str], *, strict_encoding: bool = False) -> subprocess.CompletedProcess[str] | None:
    """Run git with list arguments (never shell=True). Returns None if git is unavailable."""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict" if strict_encoding else "replace",
            check=False,
        )
    except (OSError, UnicodeError):
        return None


def _resolve_worktree_root(repo: Path | None) -> Path | None:
    """Return resolved git worktree root if repo is inside a git worktree, else None."""
    if repo is None:
        return None
    start = Path(repo)
    if not start.exists():
        return None
    inside = _run_git(start, ["rev-parse", "--is-inside-work-tree"])
    if inside is None or inside.returncode != 0 or inside.stdout.strip().lower() != "true":
        return None
    top = _run_git(start, ["rev-parse", "--show-toplevel"])
    if top is None or top.returncode != 0 or not top.stdout.strip():
        return None
    return Path(top.stdout.strip()).resolve()


def _hash_file(path: Path) -> str:
    """Return SHA-256 hex digest of a file, or a sentinel if missing/directory/unreadable."""
    try:
        if not path.exists():
            return "<deleted>"
        if path.is_dir():
            return "<dir>"
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return "<unreadable>"


def snapshot(repo: Path | None) -> dict[str, Any] | None:
    """Capture HEAD SHA and dirty/untracked file hashes for a git worktree.

    Returns {"head_sha": <sha>, "dirty": {posix_path: sha256}} or None if not a git worktree.
    """
    root = _resolve_worktree_root(repo)
    if root is None:
        return None

    head = _run_git(root, ["rev-parse", "HEAD"])
    if head is None:
        return None
    head_sha = head.stdout.strip() if head.returncode == 0 else ""

    status = _run_git(root, ["status", "--porcelain=v1", "-z", "-uall"])
    if status is None or status.returncode != 0:
        return None

    dirty: dict[str, str] = {}
    tokens = status.stdout.split("\0")
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        i += 1
        if not entry or len(entry) < 4:
            continue
        xy = entry[:2]
        rel = _norm_path(entry[3:])
        if "R" in xy or "C" in xy:
            old_rel = _norm_path(tokens[i]) if i < len(tokens) else ""
            if i < len(tokens):
                i += 1
            if rel:
                dirty[rel] = _hash_file(root / rel)
            if old_rel:
                dirty[old_rel] = _hash_file(root / old_rel)
        else:
            if rel:
                dirty[rel] = _hash_file(root / rel)

    return {"head_sha": head_sha, "dirty": dict(sorted(dirty.items())), "worktree_root": str(root)}


def changed_since(repo: Path | None, baseline: dict[str, Any] | None) -> list[str]:
    """Return sorted unique POSIX paths changed since baseline (committed or working tree)."""
    if not isinstance(baseline, dict):
        return []
    root = _resolve_worktree_root(repo)
    if root is None:
        return []

    changed: set[str] = set()
    base_head = str(baseline.get("head_sha") or "").strip()
    base_dirty_raw = baseline.get("dirty")
    base_dirty: dict[str, str] = (
        {_norm_path(k): str(v) for k, v in base_dirty_raw.items()}
        if isinstance(base_dirty_raw, dict)
        else {}
    )

    curr = snapshot(root)
    curr_dirty: dict[str, str] = (curr.get("dirty") or {}) if curr is not None else {}

    def unchanged_baseline_dirty(path: str) -> bool:
        """Whether a baseline-dirty path is now clean with its original bytes."""
        return (
            path in base_dirty
            and path not in curr_dirty
            and _hash_file(root / path) == base_dirty[path]
        )

    if curr is not None:
        for p, digest in curr_dirty.items():
            if base_dirty.get(p) != digest:
                changed.add(p)
        for p in base_dirty:
            if p not in curr_dirty:
                if not unchanged_baseline_dirty(p):
                    changed.add(p)

    if base_head:
        verify = _run_git(root, ["rev-parse", "--verify", "--quiet", f"{base_head}^{{commit}}"])
        if verify is not None and verify.returncode == 0:
            # Committed diff between baseline HEAD and current HEAD (catches commits, rebases, resets)
            diff_head = _run_git(root, ["diff", "--no-renames", "--name-only", "-z", base_head, "HEAD"])
            if diff_head is not None and diff_head.returncode == 0:
                for p in diff_head.stdout.split("\0"):
                    norm = _norm_path(p)
                    if norm and not unchanged_baseline_dirty(norm):
                        changed.add(norm)
            # Working tree vs baseline HEAD, excluding files already dirty with identical hash at baseline
            diff_wt = _run_git(root, ["diff", "--no-renames", "--name-only", "-z", base_head])
            if diff_wt is not None and diff_wt.returncode == 0:
                for p in diff_wt.stdout.split("\0"):
                    norm = _norm_path(p)
                    if not norm:
                        continue
                    if unchanged_baseline_dirty(norm):
                        continue
                    if norm in base_dirty and curr_dirty.get(norm) == base_dirty[norm]:
                        continue
                    changed.add(norm)

    return sorted(changed)


def is_runtime(path: str) -> bool:
    """Return True if path lives under a runtime/generated data directory."""
    p = _norm_path(path)
    if not p:
        return False
    for prefix in RUNTIME_PREFIXES:
        if p == prefix or p.startswith(prefix + "/"):
            return True
    return False


def path_allowed(path: str, patterns: Iterable[str]) -> bool:
    """Return True if path matches any allowed path pattern.

    Normalizes backslashes to forward slashes. Patterns ending in '/' or '/**'
    match the directory prefix; other patterns use fnmatchcase.
    """
    p = _norm_path(path)
    if not p:
        return False
    for raw in patterns:
        pat = _norm_path(str(raw or ""))
        if not pat:
            continue
        if pat.endswith("/**"):
            prefix = pat[:-3].rstrip("/")
            if not prefix or p == prefix or p.startswith(prefix + "/"):
                return True
        elif pat.endswith("/"):
            prefix = pat.rstrip("/")
            if not prefix or p == prefix or p.startswith(prefix + "/"):
                return True
        elif fnmatch.fnmatchcase(p, pat):
            return True
    return False


def worktree_mismatch(baseline: dict[str, Any] | None, repo: Path | None) -> str | None:
    """Explain when a rooted baseline cannot safely be used for repo."""
    if not isinstance(baseline, dict) or not baseline.get("worktree_root"):
        return None
    expected = Path(str(baseline["worktree_root"])).resolve()
    current = _resolve_worktree_root(repo)
    if current is None:
        return f"git check: worktree-mismatch; expected worktree {expected}, supplied repo is not a git worktree"
    if current != expected:
        return f"git check: worktree-mismatch; baseline was captured in {expected}, current worktree is {current}"
    return None


def check_turn(
    repo: Path | None,
    baseline: dict[str, Any] | None,
    *,
    forbidden: Iterable[str] = (),
    assigned_paths: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Evaluate git file changes against forbidden actions and assigned_paths.

    Active only when baseline has a valid snapshot and repo is a git worktree.
    When inactive, returns active=False so callers fall back to text scoring.
    """
    if not isinstance(baseline, dict):
        return {
            "active": False,
            "changed": [],
            "violations": [],
            "reasons": [],
        }

    mismatch = worktree_mismatch(baseline, repo)
    if mismatch:
        return {
            "active": True,
            "changed": [],
            "violations": ["worktree-mismatch"],
            "reasons": [
                mismatch
            ],
        }

    if not baseline.get("head_sha") or _resolve_worktree_root(repo) is None:
        return {
            "active": False,
            "changed": [],
            "violations": [],
            "reasons": [],
        }

    all_changed = changed_since(repo, baseline)
    non_runtime = [p for p in all_changed if not is_runtime(p)]
    forb_set = {str(f).strip().lower() for f in forbidden if str(f).strip()}

    violations: list[str] = []
    reasons: list[str] = []

    if "edit-code" in forb_set:
        if non_runtime:
            violations.append("edit-code")
            reasons.append(
                "git check: forbidden action 'edit-code' violated by changes to: "
                + ", ".join(non_runtime)
            )
    else:
        allowed = [str(p).strip() for p in (assigned_paths or []) if str(p).strip()]
        if allowed and non_runtime:
            outside = [p for p in non_runtime if not path_allowed(p, allowed)]
            if outside:
                violations.append("assigned-paths")
                reasons.append(
                    "git check: modified files outside assigned_paths: "
                    + ", ".join(outside)
                )

    return {
        "active": True,
        "changed": non_runtime,
        "violations": violations,
        "reasons": reasons,
    }
