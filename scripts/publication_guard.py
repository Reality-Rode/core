"""Reject local state and marked private material before publication. Standard library only."""
from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

# Public history at introduction. Its runtime blobs must not return under new names.
BASE = "c133b3b0e2338bce91b825abb39a72f294895000"
EXAMPLES = {"data/.gitkeep", "data/production/.gitkeep", "data/sor.example.json"}
PRIVATE = {"private", "proprietary", "intelligence", ".private", "confidential"}
LOCAL = {"role-sessions", "traces", ".original-main-data", "receipts", "node_modules", "results"}
MARKER = re.compile(rb"(?im)^[ \t]*(?:[#/*;<!-]+[ \t]*)?(?:rr-private|rr-proprietary)\s*:")


def git(*args, input_bytes=None):
    return subprocess.check_output(["git", "--no-replace-objects", *args], input=input_bytes, stderr=subprocess.DEVNULL)


def blocked(path, private=False):
    path = path.replace("\\", "/").casefold()
    parts = path.split("/")
    name = parts[-1]
    return (
        any(p in LOCAL or p == "data" and (private or path not in EXAMPLES) for p in parts)
        or not private and any(p in PRIVATE for p in parts)
        or name == ".env" or name.startswith(".env.")
        or name in {"role-runs.jsonl", "role-sessions.json", "id_rsa", "id_ed25519"}
        or ".sqlite" in name
        or name.endswith((".rrpack.json", ".log", ".pem", ".key", ".p12", ".pfx"))
        or private and any(p in {"orgs", "exports", "output", "sessions"} for p in parts)
        or path.startswith(("dashboard/dist/", "output/", "orgs/"))
        or any(p.endswith((".private", ".proprietary")) for p in parts)
    )


def sensitive(blob, private=False):
    blob = blob.removeprefix(b"\xef\xbb\xbf")
    if blob.startswith((b"\xff\xfe", b"\xfe\xff")):
        blob = blob.decode("utf-16", errors="replace").encode()
    if not private and MARKER.search(blob):
        return True
    if not blob.lstrip().startswith((b"{", b"[")):
        return False
    # Look for actual records even when renamed. Never log the matched data.
    keys = set(re.findall(rb'"([a-z_]+)"\s*:', blob))
    return (b"pack_text" in keys and bool(keys & {b"role_id", b"session_id", b"task"})
            or {b"trace_id", b"span_id"} <= keys
            or {b"agent_id", b"task_id", b"actions"} <= keys
            or {b"session_id", b"role_id", b"task"} <= keys)


def fail():
    raise SystemExit("Publication blocked. Check local data, private files and outgoing history. "
                     "No matched contents were printed.")


def baseline():
    return subprocess.run(["git", "cat-file", "-e", BASE + "^{commit}"],
                          stderr=subprocess.DEVNULL).returncode == 0


def protected_blobs():
    result = set()
    if baseline():
        result.update(git("ls-tree", "-r", "--format=%(objectname)", BASE, "--",
                          "dashboard/public/data", "data/role-sessions", "data/role-runs.jsonl").split())
    # Optional machine-local list, populated by the installed hook outside the checkout.
    local = Path(__file__).with_name("private-source")
    if Path(__file__).name == "guard.py" and local.is_file():
        repo = local.read_text(encoding="utf-8").strip()
        env = os.environ.copy()
        for key in git("rev-parse", "--local-env-vars").decode().splitlines():
            env.pop(key, None)
        ids = subprocess.check_output(
            ["git", "-C", repo, "rev-list", "--objects", "--all", "--no-object-names"],
            env=env, stderr=subprocess.DEVNULL,
        )
        staged = subprocess.check_output(
            ["git", "-C", repo, "ls-files", "--format=%(objectname)"],
            env=env, stderr=subprocess.DEVNULL,
        )
        result.update(ids.split())
        result.update(staged.split())
        result.discard(git("hash-object", "--stdin", input_bytes=b"").strip())
    return result


def changes(commit):
    options = ["--raw", "--no-abbrev", "-z", "--no-renames", "--diff-filter=ACMT"]
    if commit is None:
        raw = git("diff", "--cached", *options)
    else:
        raw = git("diff-tree", "--root", "-m", "-r", "--no-commit-id", *options, commit)
    items = raw.split(b"\0")[:-1]
    for meta, path in zip(items[::2], items[1::2], strict=True):
        _, mode, _, oid, _ = meta.split()
        yield path.decode("utf-8", "surrogateescape"), mode, oid


def check(commits, private=False):
    protected = set() if private else protected_blobs()
    checked = set()
    for commit in commits:
        for path, mode, oid in changes(commit):
            if blocked(path, private) or oid in protected or mode == b"160000":
                fail()
            if oid not in checked:
                checked.add(oid)
                if sensitive(git("cat-file", "blob", oid.decode()), private):
                    fail()


def range_commit(value, role):
    if re.fullmatch("0{40}|0{64}", value):
        return value
    error = f"Range {role} is not a commit in this repository."
    try:
        oid = git("rev-parse", "--verify", "--end-of-options", value).strip()
        if not re.fullmatch(b"[0-9a-f]{40}|[0-9a-f]{64}", oid):
            raise SystemExit(error)
        return git("rev-parse", "--verify", oid.decode() + "^{commit}").decode().strip()
    except subprocess.CalledProcessError:
        # A force push can leave CI without the previous commit.
        if role == "base" and re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", value):
            if subprocess.run(["git", "--no-replace-objects", "cat-file", "-e", value],
                              stderr=subprocess.DEVNULL).returncode != 0:
                return None
        raise SystemExit(error)


def outgoing(tip, old=None, private=False):
    if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", tip):
        fail()
    if not tip.strip("0"):
        return []
    # Tag targets must resolve to commits. No tree/blob refs.
    head = git("rev-parse", "--verify", tip + "^{commit}").decode().strip()
    revs = [head]
    if old and old.strip("0") and re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", old):
        if subprocess.run(["git", "cat-file", "-e", old + "^{commit}"],
                          stderr=subprocess.DEVNULL).returncode == 0:
            revs.append("^" + old)
    if not private and baseline():
        revs.append("^" + BASE)
    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        fail()
    return git("rev-list", *revs).decode().splitlines()


def install():
    hooks = Path(git("rev-parse", "--git-path", "hooks").decode().strip()).resolve()
    hooks.mkdir(parents=True, exist_ok=True)
    scripts = {"pre-commit": "staged", "pre-push": "push"}
    if any((hooks / n).exists() or (hooks / n).is_symlink() for n in [*scripts, "guard.py"]):
        raise SystemExit("Existing hooks found. Review and chain them manually.")
    shutil.copyfile(__file__, hooks / "guard.py")
    python = Path(sys.executable).as_posix().replace("'", "'\"'\"'")
    for name, mode in scripts.items():
        dest = hooks / name
        dest.write_text(f"#!/bin/sh\nexec '{python}' -I -B \"$(dirname \"$0\")/guard.py\" {mode}\n",
                        encoding="utf-8", newline="\n")
        dest.chmod(0o755)


def main():
    mode, *args = sys.argv[1:]
    private = args == ["--private-repository"]
    if mode == "install":
        install()
    elif mode == "staged":
        check([None], private)
    elif mode == "push":
        for line in sys.stdin:
            _, tip, _, old = line.split()
            check(outgoing(tip, old, private), private)
    elif mode == "range":
        if len(args) not in (1, 2):
            raise SystemExit("Usage: range <tip> [<base>]")
        head = range_commit(args[0], "tip")
        base = range_commit(args[1], "base") if len(args) == 2 else None
        check(outgoing(head, base))
    else:
        fail()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError):
        raise SystemExit("Publication check could not inspect Git state. Push or commit stopped.")
