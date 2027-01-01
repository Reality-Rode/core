"""Git-backed file-change enforcement for Reality Rode sessions.

Uses only Python stdlib so it runs with PYTHONPATH=packages/pipeline/src alone.
"""

from __future__ import annotations

import fnmatch
import hashlib
import ntpath
import os
import posixpath
import re
import stat
import subprocess
import unicodedata
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Iterable

RUNTIME_PREFIXES: tuple[str, ...] = (
    "data",
    "dashboard/public/data",
    "traces",
    "results",
)

_RESERVED_WINDOWS_PATH = getattr(ntpath, "isreserved", lambda value: PureWindowsPath(value).is_reserved())
_PASSIVE_GIT_TIMEOUT_SECONDS = 120


class _GitInspectionError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code

    def diagnostic(self) -> dict[str, Any]:
        return {"diagnostic": self.code, "reasons": [str(self)]}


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


def _run_git(repo: Path, args: list[str], *, strict_encoding: bool = False, passive: bool = False) -> subprocess.CompletedProcess[str] | None:
    """Run git with list arguments (never shell=True). Returns None if git is unavailable."""
    try:
        command = ["git"]
        env = None
        if passive:
            command.extend(["-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false"])
            env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
            env.update(
                GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
                GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0",
                GIT_TERMINAL_PROMPT="0",
            )
            if args[0] == "diff":
                args = ["diff", "--no-ext-diff", "--no-textconv", *args[1:]]
        result = subprocess.run(
            [*command, *args],
            cwd=str(repo),
            env=env,
            capture_output=True,
            text=not passive,
            encoding=None if passive else "utf-8",
            errors=None if passive else ("strict" if strict_encoding else "replace"),
            timeout=_PASSIVE_GIT_TIMEOUT_SECONDS if passive else None,
            check=False,
        )
        if passive:
            return subprocess.CompletedProcess(
                result.args, result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8"),
            )
        return result
    except subprocess.TimeoutExpired:
        raise _GitInspectionError("git-timeout", f"Git inspection timed out running git {args[0]}") from None
    except (OSError, UnicodeError):
        return None


def _resolve_worktree_root(repo: Path | None, *, passive: bool = False) -> Path | None:
    """Return resolved git worktree root if repo is inside a git worktree, else None."""
    if repo is None:
        return None
    start = Path(repo)
    try:
        if not start.exists():
            return None
    except OSError:
        return None
    inside = _run_git(start, ["rev-parse", "--is-inside-work-tree"], passive=passive)
    if inside is None or inside.returncode != 0 or inside.stdout.strip().lower() != "true":
        return None
    top = _run_git(start, ["rev-parse", "--show-toplevel"], passive=passive)
    if top is None or top.returncode != 0 or not top.stdout.strip():
        return None
    try:
        root = Path(top.stdout.rstrip("\r\n")).resolve()
        return None if passive and root != start.resolve() else root
    except (OSError, RuntimeError, ValueError):
        return None


def _hash_file(path: Path, *, passive_root: Path | None = None) -> str:
    """Return SHA-256 hex digest of a file, or a sentinel if missing/directory/unreadable."""
    try:
        if passive_root is not None:
            current = passive_root
            relative = path.relative_to(passive_root)
            if not relative.parts or ".." in relative.parts:
                return "<unsafe>"
            for name in relative.parts:
                current /= name
                info = current.lstat()
                if stat.S_ISLNK(info.st_mode) or (
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    return "<unsafe>"
            if not stat.S_ISREG(info.st_mode):
                return "<unsafe>"
        if not path.exists():
            return "<deleted>"
        if path.is_dir():
            return "<dir>"
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except ValueError:
        return "<unsafe>"
    except FileNotFoundError:
        return "<deleted>"
    except OSError:
        return "<unreadable>"


def snapshot(
    repo: Path | None, *, passive: bool = False, failure: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Capture HEAD SHA and dirty/untracked file hashes for a git worktree.

    Returns {"head_sha": <sha>, "dirty": {posix_path: sha256}} or None if not a git worktree.
    """
    result, error = snapshot_with_diagnostic(repo, passive=passive)
    if failure is not None and error:
        failure.update(error)
    return result


def snapshot_with_diagnostic(
    repo: Path | None, *, passive: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return a snapshot or a safe diagnostic about why it was unavailable."""
    try:
        root = _resolve_worktree_root(repo, passive=passive)
        if root is None:
            raise _GitInspectionError("worktree-unavailable", "Cannot locate the Git worktree")
        return _snapshot_at_root(root, passive=passive), None
    except _GitInspectionError as exc:
        return None, exc.diagnostic()


def _require_file_digest(digest: str) -> str:
    if digest == "<unsafe>":
        raise _GitInspectionError(
            "file-unsafe", "Cannot inspect a changed file through an unsafe path or file type",
        )
    if digest == "<unreadable>":
        raise _GitInspectionError("file-unreadable", "Cannot read a changed file in the Git worktree")
    return digest


def _head_history(root: Path, limit: int) -> list[str]:
    # With an empty HEAD log, Git can silently show the branch log as
    # HEAD history. A branch log cannot establish worktree-local movement.
    location = _run_git(root, ["rev-parse", "--git-path", "logs/HEAD"], strict_encoding=True)
    if location is None or location.returncode or not location.stdout.strip():
        return []
    try:
        info = (root / location.stdout.rstrip("\n")).lstat()
    except OSError:
        return []
    if not stat.S_ISREG(info.st_mode) or not info.st_size:
        return []
    # Include the reflog time so that returning to a previous commit does not
    # by itself re-establish the admission point. Never persist log messages.
    log = _run_git(root, [
        "reflog", "show", "--no-show-signature", "--date=raw", "--format=%H %gD %gs",
        "-n", str(limit), "HEAD",
    ], strict_encoding=True)
    if log is None or log.returncode:
        return []
    return log.stdout.splitlines()


def _capture_branch(root: Path, result: dict[str, Any]) -> None:
    refs = _run_git(root, [
        "for-each-ref", "--format=%(HEAD) %(refname) %(upstream)", "--points-at=HEAD", "refs/heads/",
    ], strict_encoding=True)
    if refs is None or refs.returncode:
        return
    for line in refs.stdout.splitlines():
        if not line.startswith("* "):
            continue
        branch, _, upstream = line[2:].partition(" ")
        result["branch"] = branch
        if upstream.startswith("refs/remotes/"):
            history = _head_history(root, 1)
            if history and history[0].startswith(result["head_sha"] + " "):
                result["upstream"] = upstream
                result["reflog_anchor"] = hashlib.sha256(history[0].encode()).hexdigest()
        return


def _fetched_upstream(root: Path, upstream: str, end: str) -> bool:
    # A later fetch can advance the tracking branch without moving HEAD.
    # Accept a recent, uninterrupted fetch history through the exact commit.
    remote = _run_git(root, [
        "reflog", "show", "--no-show-signature", "-n", "33", "--format=%H %gs", upstream,
    ], strict_encoding=True)
    if remote is None or remote.returncode:
        return False
    tip = _run_git(root, ["rev-parse", "--verify", upstream])
    if tip is None or tip.returncode or not remote.stdout.startswith(tip.stdout.strip() + " "):
        return False
    for entry in remote.stdout.splitlines():
        if not re.fullmatch(r"[0-9a-f]+ (?:fetch|pull)(?: .*?)?: fast-forward", entry, re.IGNORECASE):
            return False
        if entry.startswith(end + " "):
            if end == tip.stdout.strip():
                return True
            ancestry = _run_git(root, ["merge-base", "--is-ancestor", end, tip.stdout.strip()])
            return ancestry is not None and ancestry.returncode == 0
    return False


def _verified_fast_forward(root: Path, before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Require both fetched upstream history and uninterrupted local fast-forwards."""
    upstream = after.get("upstream")
    start, end = before.get("head_sha"), after.get("head_sha")
    if (
        not upstream or start == end or not before.get("reflog_anchor")
        or before.get("upstream") != upstream or before.get("branch") != after.get("branch")
    ):
        return False
    # Mere ancestry would also accept a local commit. Even equality with the
    # tracking ref can be caused by pushing the local commit from this checkout.
    if not _fetched_upstream(root, upstream, end):
        return False
    # A long-lived reader can span several updates. Fail closed on truncated
    # history, a checkout/reset/commit in the interval, or a missing anchor.
    history = _head_history(root, 33)
    if not history or hashlib.sha256(history[0].encode()).hexdigest() != after.get("reflog_anchor"):
        return False
    for entry in history:
        if hashlib.sha256(entry.encode()).hexdigest() == before["reflog_anchor"]:
            ancestry = _run_git(root, ["merge-base", "--is-ancestor", start, end])
            return entry.startswith(start + " ") and ancestry is not None and ancestry.returncode == 0
        if not re.fullmatch(r"[0-9a-f]+ HEAD@\{[^}]+\} (?:merge|pull)(?: .*?)?: Fast-forward", entry):
            return False
    return False


def _snapshot_at_root(root: Path, *, passive: bool) -> dict[str, Any]:
    head_args = ["rev-parse", "--verify", "HEAD^{commit}"] if passive else ["rev-parse", "HEAD"]
    head = _run_git(root, head_args, passive=passive)
    if head is None:
        raise _GitInspectionError("head-unavailable", "Cannot resolve the current Git HEAD")
    head_sha = head.stdout.strip() if head.returncode == 0 else ""
    if passive and not head_sha:
        raise _GitInspectionError("head-unavailable", "Cannot resolve the current Git HEAD to a commit")

    status_args = ["status", "--porcelain=v1", "-z", "-uall"]
    if passive:
        status_args.extend(["--no-renames", "--ignore-submodules=none"])
    status = _run_git(root, status_args, passive=passive)
    if status is None or status.returncode != 0:
        raise _GitInspectionError("status-unavailable", "Cannot inspect Git worktree status")

    dirty_paths: set[str] = set()
    index: dict[str, list[str]] = {}
    tokens = status.stdout.split("\0")
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        i += 1
        if not entry:
            continue
        if len(entry) < 4 or entry[2] != " ":
            if passive:
                raise _GitInspectionError("status-unavailable", "Cannot parse Git worktree status")
            continue
        xy = entry[:2]
        rel = entry[3:]
        dirty_paths.add(rel)
        # A staged deletion with an untracked replacement reports both
        # entries for the same path. Preserve both, including for receipts.
        index.setdefault(rel, []).append(xy)
        if "R" in xy or "C" in xy:
            old_rel = tokens[i] if i < len(tokens) else ""
            if i < len(tokens):
                i += 1
            if old_rel:
                dirty_paths.add(old_rel)

    dirty: dict[str, str] = {}
    for path in sorted(dirty_paths):
        digest = _hash_file(root / path, passive_root=root if passive else None)
        if passive and digest == "<deleted>" and any("D" not in xy for xy in index.get(path, ())):
            raise _GitInspectionError("file-unavailable", "A changed file disappeared while Git was being checked")
        dirty[path] = _require_file_digest(digest) if passive else digest

    result = {"head_sha": head_sha, "dirty": dirty, "worktree_root": str(root)}
    if not passive and head_sha:
        _capture_branch(root, result)
    if passive or any(entries != ["??"] for entries in index.values()):
        staged = _run_git(root, ["ls-files", "--stage", "-z"], passive=passive, strict_encoding=True)
        if staged is None or staged.returncode:
            if not passive:
                return result
            raise _GitInspectionError("index-unavailable", "Cannot inspect the current Git index")
        # Keep index metadata for dirty paths only. Mode, blob ID and stage
        # stay stable across Git's stat-cache refreshes.
        for entry in staged.stdout.split("\0"):
            if not entry:
                continue
            metadata, delimiter, path = entry.partition("\t")
            if not delimiter or not path:
                if not passive:
                    return result
                raise _GitInspectionError("index-unavailable", "Cannot parse the current Git index")
            if path in index:
                index[path].append(metadata)
    # Never accept an ordinary snapshot as a passive Studio baseline.
    result["index" if passive else "worktree_index"] = index
    return result


def changed_since(repo: Path | None, baseline: dict[str, Any] | None, *, passive: bool = False) -> list[str]:
    """Return sorted unique POSIX paths changed since baseline (committed or working tree)."""
    if not isinstance(baseline, dict):
        return []
    root = _resolve_worktree_root(repo, passive=passive)
    if root is None:
        if passive:
            raise ValueError("Cannot locate Git worktree")
        return []
    changed, _ = _compare_snapshot(root, baseline, passive=passive)
    return changed


def _compare_snapshot(
    root: Path, baseline: dict[str, Any], *, passive: bool,
) -> tuple[list[str], dict[str, Any] | None]:
    changed: set[str] = set()
    base_head = str(baseline.get("head_sha") or "").strip()
    base_dirty_raw = baseline.get("dirty")
    base_dirty: dict[str, str] = (
        {k: str(v) for k, v in base_dirty_raw.items()}
        if isinstance(base_dirty_raw, dict)
        else {}
    )

    if passive:
        if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base_head):
            raise _GitInspectionError("baseline-head-invalid", "Cannot identify the committed Git baseline")
        if not isinstance(base_dirty_raw, dict):
            raise _GitInspectionError("baseline-files-unavailable", "Cannot inspect the baseline Git file hashes")
        base_index = baseline.get("index")
        if not isinstance(base_index, dict):
            raise _GitInspectionError("baseline-index-unavailable", "Cannot inspect the baseline Git index")
        curr = _snapshot_at_root(root, passive=True)
        current_index = curr["index"]
        changed.update(
            path for path in base_index.keys() | current_index.keys()
            if base_index.get(path) != current_index.get(path)
        )
    else:
        curr = snapshot(root)
        if curr is not None and isinstance(baseline.get("worktree_index"), dict):
            previous = baseline["worktree_index"]
            # A different staged blob can be hidden behind identical dirty
            # working bytes. Keep the existing clean-commit exception below.
            changed.update(
                path for path, entry in curr.get("worktree_index", {}).items()
                if previous.get(path) != entry
            )
    curr_dirty: dict[str, str] = (curr.get("dirty") or {}) if curr is not None else {}
    clean_digests: dict[str, str] = {}

    def unchanged_baseline_dirty(path: str) -> bool:
        """Whether a baseline-dirty path is now clean with its original bytes."""
        if path not in base_dirty or path in curr_dirty:
            return False
        if path not in clean_digests:
            digest = _hash_file(root / path, passive_root=root if passive else None)
            clean_digests[path] = _require_file_digest(digest) if passive else digest
        return clean_digests[path] == base_dirty[path]

    if curr is not None:
        for p, digest in curr_dirty.items():
            if base_dirty.get(p) != digest:
                changed.add(p)
        for p in base_dirty:
            if p not in curr_dirty:
                if not unchanged_baseline_dirty(p):
                    changed.add(p)

    if base_head and (not passive or base_head != curr["head_sha"]):
        verify = _run_git(root, ["rev-parse", "--verify", "--quiet", f"{base_head}^{{commit}}"], passive=passive)
        if passive and (verify is None or verify.returncode):
            raise _GitInspectionError("baseline-head-unavailable", "Cannot verify the committed Git baseline")
        if verify is not None and verify.returncode == 0:
            # Committed diff between baseline HEAD and current HEAD (catches commits, rebases, resets)
            target_head = (curr or {}).get("head_sha") or "HEAD"
            diff_head = _run_git(
                root, ["diff", "--no-renames", "--name-only", "-z", base_head, target_head], passive=passive,
            )
            if passive and (diff_head is None or diff_head.returncode):
                raise _GitInspectionError("committed-diff-unavailable", "Cannot compare committed Git changes")
            if diff_head is not None and diff_head.returncode == 0:
                for path in diff_head.stdout.split("\0"):
                    if path and (passive or not unchanged_baseline_dirty(path)):
                        changed.add(path)
        # Passive status, hashes and index metadata already capture worktree
        # changes. A name-only worktree diff can list content-identical files
        # when Git needs to refresh their index stat entries.
        if not passive and verify is not None and verify.returncode == 0:
            # Working tree vs baseline HEAD, excluding files already dirty with identical hash at baseline
            diff_wt = _run_git(root, ["diff", "--no-renames", "--name-only", "-z", base_head])
            if diff_wt is not None and diff_wt.returncode == 0:
                for path in diff_wt.stdout.split("\0"):
                    if not path:
                        continue
                    if unchanged_baseline_dirty(path):
                        continue
                    if path in base_dirty and curr_dirty.get(path) == base_dirty[path]:
                        continue
                    changed.add(path)

    return sorted(changed), curr


def is_runtime(path: str) -> bool:
    """Return True if path lives under a runtime/generated data directory."""
    p = _norm_path(path)
    if not p:
        return False
    for prefix in RUNTIME_PREFIXES:
        if p == prefix or p.startswith(prefix + "/"):
            return True
    return False


def path_allowed(path: str, patterns: Iterable[str], *, literal: bool = False) -> bool:
    """Return True if path matches any allowed path pattern.

    Normalizes backslashes to forward slashes. A plain path covers itself and,
    if it is a folder, everything inside it, with or without a final '/' or '/**'.
    Patterns containing '*', '?' or '[' use fnmatchcase.
    """
    p = path if literal else _norm_path(path)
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
        elif not any(char in pat for char in "*?[") and p.startswith(pat + "/"):
            return True
    return False


def worktree_mismatch(baseline: dict[str, Any] | None, repo: Path | None, *, passive: bool = False) -> str | None:
    """Explain when a rooted baseline cannot safely be used for repo."""
    if not isinstance(baseline, dict) or not baseline.get("worktree_root"):
        return None
    try:
        current = _resolve_worktree_root(repo, passive=passive)
    except _GitInspectionError as exc:
        return f"git check: {exc.code}; {exc}"
    return _worktree_mismatch(baseline, current)


def _worktree_mismatch(baseline: dict[str, Any], current: Path | None) -> str | None:
    if not baseline.get("worktree_root"):
        return None
    try:
        expected = Path(str(baseline["worktree_root"])).resolve()
    except (OSError, RuntimeError, ValueError):
        return "git check: worktree-mismatch; cannot resolve the baseline Git worktree"
    if current is None:
        return f"git check: worktree-mismatch; expected worktree {expected}, supplied repo is not a git worktree"
    if current != expected:
        return f"git check: worktree-mismatch; baseline was captured in {expected}, current worktree is {current}"
    return None


def _document_index_state(entry: list[str] | None) -> bool:
    if entry is None or entry == ["??"]:
        return True
    if len(entry) != 2 or entry[0] not in {" A", " M", "A ", "AM", "M ", "MM"}:
        return False
    metadata = entry[1].split()
    return len(metadata) == 3 and metadata[0] == "100644" and metadata[2] == "0"


def _document_changes_outside_scope(
    repo: Path, root: Path, paths: list[str], assigned_paths: Iterable[str], baseline: dict[str, Any],
    current: dict[str, Any],
) -> list[str]:
    from .edit_scope import is_document, names_document

    if not paths:
        return []
    try:
        assigned = {broker_relative_path(path, allow_directory=True) for path in assigned_paths}
    except ValueError:
        return paths
    if not assigned:
        return paths
    # A clean baseline has no per-path index entry. Inspect the committed mode
    # too so staging a regular file over an executable or link cannot qualify.
    tree = _run_git(
        root, ["ls-tree", "-r", "-z", baseline["head_sha"], "--", "docs/"], passive=True,
    )
    if tree is None or tree.returncode:
        return paths
    non_document_modes = set()
    for entry in filter(None, tree.stdout.split("\0")):
        metadata, delimiter, path = entry.partition("\t")
        if not delimiter or not path:
            return paths
        if not metadata.startswith("100644 blob "):
            non_document_modes.add(path)
    directories = tuple(
        path.rstrip("/") + "/" for path in assigned
        if (path == "docs" or path.startswith("docs/")) and (path.endswith("/") or not names_document(path))
    )
    return [
        path for path in paths
        # Git uses '/' separators. A backslash in its evidence names a literal
        # POSIX character and must never be treated as an assignment separator.
        if "\\" in path
        or (path not in assigned and not path.startswith(directories))
        or not is_document(repo, path)
        or path in non_document_modes
        or not _document_index_state(baseline["index"].get(path))
        or not _document_index_state(current["index"].get(path))
    ]


def _external_changes(
    root: Path, baseline: dict[str, Any], current: dict[str, Any], paths: list[str],
    attributed_paths: Callable[[dict[str, Any], list[str]], set[str]] | None, *, passive: bool, upstream: bool,
    tool_files: Iterable[str] = (),
) -> dict[str, list[str]]:
    """Explain observed changes. Only the files that the organization's owner listed are excused by their path alone."""
    index = "index" if passive else "worktree_index"
    if not paths or any(not isinstance(s.get(index), dict) for s in (baseline, current)):
        return {}
    external: dict[str, list[str]] = {}
    remaining = set(paths)
    if upstream and _verified_fast_forward(root, baseline, current):
        # A local edit on top of an incoming change must still be checked.
        # Re-read the immutable commit pair, not the moving working tree.
        diff = _run_git(root, [
            "diff", "--no-renames", "--name-only", "-z", baseline["head_sha"], current["head_sha"],
        ], strict_encoding=True)
        if diff is not None and not diff.returncode:
            incoming = remaining.intersection(diff.stdout.split("\0"))
            for state in (baseline, current):
                incoming.difference_update(state["dirty"], state["worktree_index"])
            if incoming:
                external["upstream_fast_forward"] = sorted(incoming)
                remaining.difference_update(incoming)
    if attributed_paths and remaining:
        authorized = remaining.intersection(attributed_paths(current, sorted(remaining)))
        if authorized:
            external["authorized_writer"] = sorted(authorized)
            remaining.difference_update(authorized)
    if listed := _tool_written(root, baseline, current, sorted(remaining.intersection(tool_files)), index, passive):
        external["tool_written"] = listed
    # Do not explain away a later overwrite or a racing HEAD/index update.
    if external and snapshot(root, passive=passive) != current:
        return {}
    return external


_PLAIN = "100644"


def _tool_written(
    root: Path, baseline: dict[str, Any], current: dict[str, Any], paths: list[str], index: str, passive: bool,
) -> list[str]:
    """Return the listed files that are plain files on disk and in Git.

    A tool only writes content. It does not delete a file, put a link in its place or make it executable.
    """
    if not paths:
        return []
    before, after = (_modes(root, ["ls-tree", "-z", state["head_sha"]], paths, passive) for state in (baseline, current))
    on_disk = _modes(root, ["diff-index", "-z", current["head_sha"]], paths, passive)
    if before is None or after is None or on_disk is None:
        return []

    def plain(path: str) -> bool:
        try:
            if not inspect_broker_path(root, path):
                return False
        except (OSError, ValueError):
            return False
        if any(modes.get(path, _PLAIN) != _PLAIN for modes in (before, after, on_disk)):
            return False
        entry = current[index].get(path)
        if entry is None:
            return path in after
        if entry == ["??"]:
            return path not in before and path not in after and baseline[index].get(path) in (None, ["??"])
        return (path in after or path not in before) and len(entry) == 2 and bool(
            re.fullmatch(r"[ MA]{2}", entry[0]) and re.fullmatch(_PLAIN + r" [0-9a-f]+ 0", entry[1]))

    return [path for path in paths if plain(path)]


def _modes(root: Path, command: list[str], paths: list[str], passive: bool) -> dict[str, str] | None:
    """Return each file's mode in a commit (ls-tree), or its current mode if it differs from the commit (diff-index)."""
    result = _run_git(root, [*command, "--", *paths], passive=passive, strict_encoding=True)
    if result is None or result.returncode:
        return None
    if command[0] == "ls-tree":
        return {path: entry.split(" ", 1)[0] for entry, _, path in
                (line.partition("\t") for line in result.stdout.split("\0") if line)}
    fields = result.stdout.split("\0")
    return {path: entry.split(" ")[1] for entry, path in zip(fields[::2], fields[1::2])}


def same_file_name(path: str) -> str:
    """Return one spelling for the names that open the same file, such as "a.txt." and "a.txt::$DATA" on Windows."""
    parts = (part.split(":")[0].rstrip(" .") for part in path.replace("\\", "/").split("/"))
    return unicodedata.normalize("NFC", "/".join(filter(None, parts))).casefold()


def _may_mean(path: str, declared: Iterable[str]) -> bool:
    """Return True if a reported path covers this file, or names it without its folder or under another one."""
    path = same_file_name(path)
    name = posixpath.basename(path)
    declared = [same_file_name(item) for item in declared]
    return is_declared(path, declared) or any(
        posixpath.basename(item) == name or ("/" not in item and is_declared(name, [item]))
        for item in declared
    )


def is_declared(path: str, declared: Iterable[str]) -> bool:
    """Return True if a reported file, folder or pattern covers the path. Case does not matter."""
    path = path.casefold()
    return any(
        path == claim or path.startswith(claim.rstrip("/") + "/") or fnmatch.fnmatchcase(path, claim)
        for claim in (str(item).casefold() for item in declared)
    )


def split_by_author(
    paths: list[str], declared: Iterable[str], evidence: dict[str, Any], proven_reason: str, unknown_reason: str,
) -> list[str]:
    """Separate changes that the session declared from changes whose author is unknown."""
    declared = list(declared)
    proven = [path for path in paths if is_declared(path, declared)]
    unknown = [path for path in paths if path not in proven]
    evidence.update({key: found for key, found in (("declared", proven), ("ambiguous", unknown)) if found})
    return [reason + ", ".join(found) for reason, found in ((proven_reason, proven), (unknown_reason, unknown)) if found]


def check_turn(
    repo: Path | None,
    baseline: dict[str, Any] | None,
    *,
    forbidden: Iterable[str] = (),
    assigned_paths: Iterable[str] | None = None,
    exclude_runtime: bool = True,
    passive: bool = False,
    docs_only: bool = False,
) -> dict[str, Any]:
    """Evaluate Git file changes against forbidden actions and assigned paths."""
    result, _ = check_turn_with_snapshot(
        repo, baseline, forbidden=forbidden, assigned_paths=assigned_paths,
        exclude_runtime=exclude_runtime, passive=passive, docs_only=docs_only,
    )
    return result


def check_turn_with_snapshot(
    repo: Path | None,
    baseline: dict[str, Any] | None,
    *,
    forbidden: Iterable[str] = (),
    assigned_paths: Iterable[str] | None = None,
    exclude_runtime: bool = True,
    passive: bool = False,
    docs_only: bool = False,
    attributed_paths: Callable[[dict[str, Any], list[str]], set[str]] | None = None,
    declared: Iterable[str] = (),
    tool_files: Iterable[str] = (),
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return the evaluation and the actual snapshot it compared against the baseline.

    Declared paths are those the checked session reports writing. Other unexplained changes have an unknown author.
    Tool files are those that the organization's tools write by themselves. Reporting one as a write keeps it checked.
    """
    if docs_only and not passive:
        raise ValueError("Docs-only edits require passive Git enforcement")

    try:
        if not isinstance(baseline, dict):
            raise _GitInspectionError("baseline-unavailable", "Cannot find a Git baseline for this turn")

        root = _resolve_worktree_root(repo, passive=passive)
        mismatch = _worktree_mismatch(baseline, root)
        if mismatch:
            return {
                "active": True,
                "changed": [],
                "violations": ["worktree-mismatch"],
                "reasons": [mismatch],
            }, None

        if root is None:
            raise _GitInspectionError("worktree-unavailable", "Cannot locate the Git worktree")
        if not baseline.get("head_sha"):
            raise _GitInspectionError("baseline-head-unavailable", "Cannot find the baseline Git HEAD")

        all_changed, current = _compare_snapshot(root, baseline, passive=passive)
    except _GitInspectionError as exc:
        return {"active": False, "changed": [], "violations": [], **exc.diagnostic()}, None
    forb_set = {str(f).strip().lower() for f in forbidden if str(f).strip()}
    docs_exception = docs_only and "edit-code" in forb_set and "edit-docs" not in forb_set
    checked_paths = all_changed
    if exclude_runtime and not (docs_only and "edit-code" in forb_set):
        checked_paths = [p for p in all_changed if not is_runtime(p)]

    violations: list[str] = []
    reasons: list[str] = []
    evidence: dict[str, Any] = {}
    declared = list(declared)
    tool_files = [path for path in tool_files if not _may_mean(path, declared)]

    def without_external(paths: list[str], *, upstream: bool = False) -> list[str]:
        """Leave out changes that Git or another session's record explains."""
        external = {} if current is None else _external_changes(
            root, baseline, current, paths, attributed_paths, passive=passive, upstream=upstream, tool_files=tool_files,
        )
        if external:
            evidence["external"] = external
            if "upstream_fast_forward" in external:
                reasons.append("Git verified an upstream fast-forward during this turn.")
            if "authorized_writer" in external:
                reasons.append("Another authorized session recorded matching file changes.")
            if "tool_written" in external:
                reasons.append("Changed files that the project's tools write, which do not fail a session: "
                               + ", ".join(external["tool_written"]))
        return sorted(set(paths).difference(*external.values()))

    if "edit-code" in forb_set:
        prohibited = without_external(checked_paths, upstream=not passive)
        head_changed = False
        if docs_exception and current is not None and repo is not None:
            head_changed = current["head_sha"] != baseline["head_sha"]
            if not head_changed:
                try:
                    prohibited = _document_changes_outside_scope(
                        repo, root, prohibited, assigned_paths or (), baseline, current,
                    )
                except _GitInspectionError as exc:
                    return {"active": False, "changed": [], "violations": [], **exc.diagnostic()}, None
        if prohibited or head_changed:
            violations.append("edit-code")
        if head_changed:
            reasons.append("git check: docs-only edits require HEAD to stay at its baseline")
        reasons.extend(split_by_author(
            prohibited, declared, evidence, "git check: forbidden action 'edit-code' violated by changes to: ",
            "git check: edit-code is restricted. Unknown author for changes to ",
        ))
    else:
        allowed = [str(p).strip() for p in (assigned_paths or []) if str(p).strip()]
        if allowed:
            outside = without_external([p for p in checked_paths if not path_allowed(p, allowed, literal=True)])
            if outside:
                violations.append("assigned-paths")
                reasons.extend(split_by_author(
                    outside, declared, evidence, "git check: modified files outside assigned_paths: ",
                    "git check: unknown author for changes outside assigned_paths: ",
                ))
        elif passive:
            # Studio decides what a step without assigned paths may change.
            without_external(checked_paths)

    return {
        "active": True,
        "changed": checked_paths,
        "violations": violations,
        "reasons": reasons,
        **evidence,
    }, current
