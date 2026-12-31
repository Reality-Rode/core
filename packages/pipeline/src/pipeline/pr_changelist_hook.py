"""Workflow completion hook for validating CHANGELIST.md and opening/updating a PR.

Uses only Python stdlib so it runs with PYTHONPATH=packages/pipeline/src alone.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable

REQUIRED_SECTIONS: tuple[str, ...] = (
    "## Summary",
    "## Changes",
    "## Why",
    "## Subsystem Impact",
    "## Verification",
)

DEFAULT_PROTECTED_BRANCHES: tuple[str, ...] = (
    "main",
    "master",
    "exp/staging",
)

_SECTION_HEADING_RE = re.compile(r"^(##\s+.+?)\s*$", re.MULTILINE)

# Clickable markdown link to a GitHub blob URL with a line or line-range anchor:
# [label](https://github.com/<owner>/<repo>/blob/<ref>/<path>#L<n>)
# or [label](https://github.com/<owner>/<repo>/blob/<ref>/<path>#L<n>-L<m>)
_GITHUB_BLOB_LINE_LINK_RE = re.compile(
    r"\[[^\]]+\]\(https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/blob/[^\s)#]+/[^\s)#]+#L(\d+)(?:-L(\d+))?\)"
)

# Any remaining markdown link after valid GitHub blob line links are removed.
_ANY_MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\([^)]*\)")

# Bare file-and-line references outside clickable links, e.g.
# path/to/file.py:L56-L162, path/to/file.py:15-26, CHANGELIST.md:L1-L5, path:L1-L2.
_BARE_FILE_LINE_RE = re.compile(
    r"(?<![\w./\\-])"
    r"(?:"
    r"(?:[A-Za-z0-9_.-]+[\\/])+[A-Za-z0-9_.-]+"
    r"|[A-Za-z0-9_-]+\.[A-Za-z0-9]+"
    r"|path"
    r")"
    r"(?::L?\d+(?:-L?\d+)?|#L\d+(?:-L\d+)?)"
    r"(?!\d)"
)


def _run_cmd(
    runner: Callable[..., Any],
    cmd: list[str],
    cwd: Path,
) -> subprocess.CompletedProcess[str] | None:
    """Invoke a subprocess command with list args (never shell=True).

    Returns None if the executable is not found.
    """
    try:
        return runner(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None


def _parse_sections(markdown_text: str) -> dict[str, str]:
    """Extract level-2 markdown headings (## ...) and their trimmed bodies."""
    matches = list(_SECTION_HEADING_RE.finditer(markdown_text))
    sections: dict[str, str] = {}
    for idx, match in enumerate(matches):
        heading = re.sub(r"\s+", " ", match.group(1).strip())
        body_start = match.end()
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown_text)
        body = markdown_text[body_start:body_end].strip()
        sections[heading] = body
    return sections


_H1_HEADING_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
_MD_LINK_RE = re.compile(r"!?\[([^\]]+)\]\([^)]*\)")
_MD_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_BOLD_STAR_RE = re.compile(r"\*\*(.+?)\*\*")
_MD_BOLD_UNDER_RE = re.compile(r"__(.+?)__")
_MD_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def _strip_markdown(text: str) -> str:
    """Strip common inline markdown formatting while preserving readable text."""
    s = _MD_LINK_RE.sub(r"\1", text)
    s = _MD_INLINE_CODE_RE.sub(r"\1", s)
    s = _MD_BOLD_STAR_RE.sub(r"\1", s)
    s = _MD_BOLD_UNDER_RE.sub(r"\1", s)
    s = _MD_ITALIC_STAR_RE.sub(r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


_TRAILING_STOPWORDS = {
    "and", "or", "for", "with", "to", "of", "in", "on", "at", "by",
    "the", "a", "an", "from", "into", "as", "via",
}
_TRAILING_PUNCT = " .,;:/-–—([{"


def _cap_word_boundary(text: str, max_len: int = 72) -> str:
    """Cap text at max_len characters on a word boundary, stripping dangling punctuation/stopwords."""
    s = re.sub(r"\s+", " ", text).strip()
    if len(s) <= max_len:
        return s
    window = s[: max_len + 1]
    cut = window.rfind(" ")
    if cut > 0:
        trimmed = window[:cut].rstrip(_TRAILING_PUNCT)
    else:
        trimmed = s[:max_len].rstrip(_TRAILING_PUNCT)
    if not trimmed:
        return s[:max_len].rstrip()
    words = trimmed.split(" ")
    while len(words) > 2:
        last_clean = words[-1].rstrip(_TRAILING_PUNCT).lower()
        if last_clean in _TRAILING_STOPWORDS:
            words.pop()
            if words:
                words[-1] = words[-1].rstrip(_TRAILING_PUNCT)
        else:
            break
    result = " ".join(w for w in words if w).rstrip(_TRAILING_PUNCT)
    return result or trimmed


def _humanize_branch(branch: str) -> str:
    """Turn a branch name like 'feat/session-enforcement' into 'Session enforcement'."""
    name = (branch or "").strip()
    if "/" in name:
        _, remainder = name.split("/", 1)
        if remainder.strip():
            name = remainder
    words = re.sub(r"[-_/]+", " ", name).strip()
    words = re.sub(r"\s+", " ", words)
    if not words:
        return branch
    return words[0].upper() + words[1:]


def derive_pr_title(content: str, branch: str, max_len: int = 72) -> str:
    """Derive a concise single-line PR title with priority:

    1. First H1 heading (# ...), skipping generic 'Changelist'
    2. First non-empty line under ## Summary (markdown stripped)
    3. Humanized branch name (e.g. feat/session-enforcement -> Session enforcement)

    Always capped at max_len characters on a word boundary.
    """
    # 1. First H1 heading (outside fenced code blocks)
    in_fence = False
    for raw_line in (content or "").splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _H1_HEADING_RE.match(raw_line)
        if m:
            candidate = _strip_markdown(m.group(1))
            if candidate and candidate.lower() not in {"changelist", "changelist.md"}:
                return _cap_word_boundary(candidate, max_len=max_len)
            break

    # 2. First non-empty line under ## Summary
    sections = _parse_sections(content or "")
    summary = sections.get("## Summary", "")
    for raw_line in summary.splitlines():
        line = raw_line.strip().lstrip("-*# ").strip()
        if line:
            cleaned = _strip_markdown(line)
            if cleaned:
                return _cap_word_boundary(cleaned, max_len=max_len)

    # 3. Humanized branch name
    return _cap_word_boundary(_humanize_branch(branch), max_len=max_len)


def _extract_pr_title(sections: dict[str, str], branch: str, content: str = "") -> str:
    """Derive a concise single-line PR title (backward-compatible wrapper)."""
    if content:
        return derive_pr_title(content, branch)
    summary = sections.get("## Summary", "")
    synthetic = f"## Summary\n{summary}" if summary else ""
    return derive_pr_title(synthetic, branch)


def resolve_pr_base(
    repo_root: Path,
    branch: str,
    config: dict[str, Any],
    *,
    base_override: str | None = None,
    runner: Callable[..., Any] = subprocess.run,
    remotes: list[str] | None = None,
) -> tuple[str, str]:
    """Resolve PR base branch and its source.

    Priority:
    1. Explicit base_override (--base) -> 'override'
    2. git config branch.<cur>.rr-base -> 'git_config'
    3. Closest uniquely unambiguous ancestor branch strictly ahead of merge-base with main -> 'ancestor'
    4. config.get('base') or 'main' -> 'config' / 'default'
    """
    if base_override is not None and str(base_override).strip():
        return (str(base_override).strip(), "override")

    cfg_key = f"branch.{branch}.rr-base"
    git_cfg = _run_cmd(runner, ["git", "config", "--get", cfg_key], repo_root)
    if git_cfg is not None and git_cfg.returncode == 0 and git_cfg.stdout.strip():
        return (git_cfg.stdout.strip(), "git_config")

    # Priority 3: closest ancestor local/remote branch strictly ahead of merge-base with origin/main (or main)
    main_ref: str | None = None
    for cand_main in ("origin/main", "main", "origin/master", "master"):
        ver = _run_cmd(runner, ["git", "rev-parse", "--verify", "--quiet", cand_main], repo_root)
        if ver is not None and ver.returncode == 0 and ver.stdout.strip():
            main_ref = cand_main
            break

    if main_ref is not None:
        mb = _run_cmd(runner, ["git", "merge-base", "HEAD", main_ref], repo_root)
        main_mb = mb.stdout.strip() if (mb is not None and mb.returncode == 0) else ""
        if main_mb:
            known_remotes = list(remotes or [])
            if not known_remotes:
                rem = _run_cmd(runner, ["git", "remote"], repo_root)
                if rem is not None and rem.returncode == 0:
                    known_remotes = [l.strip() for l in rem.stdout.splitlines() if l.strip()]

            refs_proc = _run_cmd(
                runner,
                ["git", "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes"],
                repo_root,
            )
            if refs_proc is not None and refs_proc.returncode == 0:
                distances: dict[str, int] = {}
                for raw_ref in refs_proc.stdout.splitlines():
                    ref = raw_ref.strip()
                    if not ref or ref == "HEAD" or ref.endswith("/HEAD"):
                        continue
                    logical = ref
                    for rname in known_remotes:
                        prefix = f"{rname}/"
                        if ref.startswith(prefix):
                            logical = ref[len(prefix):]
                            break
                    if not logical or logical == branch or logical in {"main", "master", "HEAD"}:
                        continue

                    # Must be an ancestor of HEAD
                    is_anc = _run_cmd(runner, ["git", "merge-base", "--is-ancestor", ref, "HEAD"], repo_root)
                    if is_anc is None or is_anc.returncode != 0:
                        continue

                    # Must be strictly ahead of merge-base(HEAD, main_ref)
                    ahead_mb = _run_cmd(runner, ["git", "rev-list", "--count", f"{main_mb}..{ref}"], repo_root)
                    if ahead_mb is None or ahead_mb.returncode != 0:
                        continue
                    try:
                        ahead_count = int(ahead_mb.stdout.strip() or "0")
                    except ValueError:
                        continue
                    if ahead_count <= 0:
                        continue

                    # Distance from ref to HEAD
                    dist_proc = _run_cmd(runner, ["git", "rev-list", "--count", f"{ref}..HEAD"], repo_root)
                    if dist_proc is None or dist_proc.returncode != 0:
                        continue
                    try:
                        dist = int(dist_proc.stdout.strip() or "0")
                    except ValueError:
                        continue
                    if logical not in distances or dist < distances[logical]:
                        distances[logical] = dist

                if distances:
                    min_dist = min(distances.values())
                    closest = sorted(name for name, d in distances.items() if d == min_dist)
                    if len(closest) == 1:
                        return (closest[0], "ancestor")

    cfg_base = str(config.get("base") or "").strip()
    if cfg_base:
        return (cfg_base, "config")
    return ("main", "default")


def _line_anchor_problem(start_text: str, end_text: str | None) -> str | None:
    """Return a reason if a GitHub blob line anchor is invalid, else None."""
    start = int(start_text)
    end = int(end_text) if end_text is not None else None
    if start < 1 or (end is not None and end < 1):
        anchor = f"#L{start}" if end is None else f"#L{start}-L{end}"
        return f"invalid line anchor {anchor}: line numbers must be >= 1"
    if end is not None and end < start:
        return f"reversed line range #L{start}-L{end}: end line must be >= start line"
    return None


def validate_changelist_content(markdown_text: str) -> list[str]:
    """Validate required sections and clickable GitHub blob line links."""
    reasons: list[str] = []
    sections = _parse_sections(markdown_text)

    for heading in REQUIRED_SECTIONS:
        if heading not in sections:
            reasons.append(f"missing required section: {heading}")
        elif not sections[heading]:
            reasons.append(f"empty required section: {heading}")

    changes_body = sections.get("## Changes", "")
    valid_links = 0
    if changes_body:
        for match in _GITHUB_BLOB_LINE_LINK_RE.finditer(changes_body):
            problem = _line_anchor_problem(match.group(1), match.group(2))
            if problem is None:
                valid_links += 1
            elif problem not in reasons:
                reasons.append(problem)

        if valid_links == 0:
            reasons.append(
                "## Changes must include at least one clickable GitHub blob link with line anchor "
                "([`path:Lstart-Lend`](https://github.com/<owner>/<repo>/blob/<ref>/<path>#Lstart-Lend))"
            )

        pieces: list[str] = []
        cursor = 0
        for match in _GITHUB_BLOB_LINE_LINK_RE.finditer(changes_body):
            if _line_anchor_problem(match.group(1), match.group(2)) is not None:
                continue
            pieces.append(changes_body[cursor:match.start()])
            pieces.append(" ")
            cursor = match.end()
        pieces.append(changes_body[cursor:])
        non_link_text = "".join(pieces)

        leftover_links: list[str] = []
        for link in _ANY_MARKDOWN_LINK_RE.finditer(non_link_text):
            token = link.group(0)
            if token not in leftover_links:
                leftover_links.append(token)
        if leftover_links:
            reasons.append(
                "## Changes contains markdown link(s) that are not clickable GitHub blob links "
                "with a valid line anchor: "
                + ", ".join(leftover_links)
            )

        # Drop leftover markdown links before scanning bare references so a link
        # target is reported once, as an invalid link, rather than also as a bare ref.
        non_link_text = _ANY_MARKDOWN_LINK_RE.sub(" ", non_link_text)
        bare_refs: list[str] = []
        for bare in _BARE_FILE_LINE_RE.finditer(non_link_text):
            token = bare.group(0)
            if token not in bare_refs:
                bare_refs.append(token)
        if bare_refs:
            reasons.append(
                "## Changes contains bare file-and-line reference(s) outside a clickable GitHub blob link: "
                + ", ".join(bare_refs)
                + ". Use [`path:Lstart-Lend`](https://github.com/<owner>/<repo>/blob/<ref>/<path>#Lstart-Lend) instead."
            )

    return reasons


def _resolve_effective_mode(mode: str) -> tuple[str, bool]:
    """Return (effective_mode, is_off)."""
    env_val = os.environ.get("RR_PR_HOOK", "").strip().lower()
    if env_val == "off":
        return ("off", True)

    normalized = (mode or "auto").strip().lower()
    if normalized in {"dry_run", "dry-run"}:
        return ("dry_run", False)
    if normalized == "live":
        return ("live", False)

    if env_val in {"dry-run", "dry_run"} or os.environ.get("PYTEST_CURRENT_TEST"):
        return ("dry_run", False)
    return ("live", False)


def _is_branch_pushed(
    runner: Callable[..., Any],
    repo_root: Path,
    branch: str,
    remotes: list[str],
) -> bool:
    """Check whether HEAD on branch is pushed to an upstream or remote-tracking ref."""
    upstream = _run_cmd(
        runner,
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
        repo_root,
    )
    remote_ref: str | None = None
    if upstream is not None and upstream.returncode == 0 and upstream.stdout.strip():
        remote_ref = upstream.stdout.strip()
    else:
        for remote in remotes:
            candidate = f"refs/remotes/{remote}/{branch}"
            verify = _run_cmd(
                runner,
                ["git", "rev-parse", "--verify", "--quiet", candidate],
                repo_root,
            )
            if verify is not None and verify.returncode == 0:
                remote_ref = candidate
                break

    if not remote_ref:
        return False

    ahead = _run_cmd(
        runner,
        ["git", "rev-list", "--count", f"{remote_ref}..HEAD"],
        repo_root,
    )
    if ahead is None or ahead.returncode != 0:
        return False
    try:
        return int(ahead.stdout.strip() or "0") == 0
    except ValueError:
        return False


def _extract_pr_url(stdout: str) -> str | None:
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("url"):
            return str(parsed["url"])
    except Exception:
        pass
    match = re.search(r"https://github\.com/[^\s]+/pull/\d+", text)
    return match.group(0) if match else None


def run_on_complete(
    config: dict[str, Any],
    *,
    repo: Path | None = None,
    mode: str = "auto",
    runner: Callable[..., Any] = subprocess.run,
    base_override: str | None = None,
    title_override: str | None = None,
) -> dict[str, Any]:
    """Run the pr-changelist workflow completion hook.

    Returns a JSON-serializable status dict with status in:
    skipped, blocked, error, dry_run, created, updated.
    Never pushes branches or merges PRs.
    """
    effective_mode, is_off = _resolve_effective_mode(mode)
    if is_off:
        return {"status": "skipped", "reason": "RR_PR_HOOK=off"}

    hook_name = str(config.get("hook") or "pr-changelist").strip()
    if hook_name != "pr-changelist":
        return {"status": "skipped", "reason": f"unsupported hook: {hook_name}"}

    changelist_rel = str(config.get("changelist") or "CHANGELIST.md").strip()
    raw_protected = config.get("protected_branches")
    if isinstance(raw_protected, (list, tuple, set)):
        protected_branches = {str(b).strip() for b in raw_protected if str(b).strip()}
    else:
        protected_branches = set(DEFAULT_PROTECTED_BRANCHES)

    start_dir = Path(repo) if repo is not None else Path.cwd()
    if not start_dir.exists():
        return {"status": "skipped", "reason": "not a git repository"}

    top = _run_cmd(runner, ["git", "rev-parse", "--show-toplevel"], start_dir)
    if top is None or top.returncode != 0 or not top.stdout.strip():
        return {"status": "skipped", "reason": "not a git repository"}
    repo_root = Path(top.stdout.strip()).resolve()

    sym = _run_cmd(runner, ["git", "symbolic-ref", "--short", "HEAD"], repo_root)
    if sym is None or sym.returncode != 0 or not sym.stdout.strip():
        return {"status": "skipped", "reason": "detached HEAD"}
    branch = sym.stdout.strip()
    if branch == "HEAD":
        return {"status": "skipped", "reason": "detached HEAD"}

    if branch in protected_branches:
        return {"status": "skipped", "branch": branch, "reason": f"protected branch: {branch}"}

    rem = _run_cmd(runner, ["git", "remote"], repo_root)
    remotes = [line.strip() for line in (rem.stdout.splitlines() if rem and rem.returncode == 0 else []) if line.strip()]
    if not remotes:
        return {"status": "skipped", "branch": branch, "reason": "no git remote configured"}

    # Validate changelist path and contents
    reasons: list[str] = []
    changelist_path = (repo_root / changelist_rel).resolve()
    try:
        changelist_path.relative_to(repo_root)
    except ValueError:
        return {
            "status": "blocked",
            "branch": branch,
            "changelist": changelist_rel,
            "reasons": [f"{changelist_rel} must be inside repository root"],
        }

    content = ""
    sections: dict[str, str] = {}
    if not changelist_path.is_file():
        reasons.append(f"missing {changelist_rel}")
    else:
        content = changelist_path.read_text(encoding="utf-8")
        sections = _parse_sections(content)
        reasons.extend(validate_changelist_content(content))

        tracked = _run_cmd(
            runner,
            ["git", "ls-files", "--error-unmatch", "--", changelist_rel],
            repo_root,
        )
        is_untracked = tracked is None or tracked.returncode != 0
        if is_untracked:
            reasons.append(f"{changelist_rel} is untracked")

        porcelain = _run_cmd(
            runner,
            ["git", "status", "--porcelain", "--", changelist_rel],
            repo_root,
        )
        if not is_untracked and porcelain is not None and porcelain.returncode == 0 and porcelain.stdout.strip():
            reasons.append(f"{changelist_rel} has uncommitted changes")

    if reasons:
        return {
            "status": "blocked",
            "branch": branch,
            "changelist": changelist_rel,
            "reasons": reasons,
        }

    if not _is_branch_pushed(runner, repo_root, branch, remotes):
        return {
            "status": "error",
            "branch": branch,
            "changelist": changelist_rel,
            "reason": "push branch first",
        }

    base_branch, base_source = resolve_pr_base(
        repo_root,
        branch,
        config,
        base_override=base_override,
        runner=runner,
        remotes=remotes,
    )
    if title_override is not None and title_override.strip():
        pr_title = _cap_word_boundary(title_override.strip())
    else:
        pr_title = derive_pr_title(content, branch)
    view_cmd = ["gh", "pr", "view", branch, "--json", "url,number"]
    edit_cmd = ["gh", "pr", "edit", branch, "--body-file", changelist_rel]
    create_cmd = [
        "gh",
        "pr",
        "create",
        "--base",
        base_branch,
        "--head",
        branch,
        "--title",
        pr_title,
        "--body-file",
        changelist_rel,
        "--draft",
    ]

    if effective_mode == "dry_run":
        return {
            "status": "dry_run",
            "branch": branch,
            "base": base_branch,
            "base_source": base_source,
            "changelist": changelist_rel,
            "planned_commands": {
                "view": view_cmd,
                "edit": edit_cmd,
                "create": create_cmd,
            },
        }

    # Live mode: check gh CLI availability and auth
    auth = _run_cmd(runner, ["gh", "auth", "status"], repo_root)
    if auth is None:
        return {"status": "skipped", "branch": branch, "reason": "gh CLI not installed"}
    if auth.returncode != 0:
        return {"status": "skipped", "branch": branch, "reason": "gh CLI not authenticated"}

    view = _run_cmd(runner, view_cmd, repo_root)
    if view is not None and view.returncode == 0:
        edit = _run_cmd(runner, edit_cmd, repo_root)
        if edit is not None and edit.returncode == 0:
            url = _extract_pr_url(edit.stdout) or _extract_pr_url(view.stdout)
            return {
                "status": "updated",
                "action": "edit",
                "branch": branch,
                "base": base_branch,
                "base_source": base_source,
                "changelist": changelist_rel,
                "command": edit_cmd,
                "url": url,
            }
        err_msg = (edit.stderr.strip() if edit and edit.stderr else "") or "gh pr edit failed"
        return {
            "status": "error",
            "action": "edit",
            "branch": branch,
            "changelist": changelist_rel,
            "command": edit_cmd,
            "reason": err_msg,
        }

    create = _run_cmd(runner, create_cmd, repo_root)
    if create is not None and create.returncode == 0:
        url = _extract_pr_url(create.stdout)
        return {
            "status": "created",
            "action": "create",
            "branch": branch,
            "base": base_branch,
            "base_source": base_source,
            "changelist": changelist_rel,
            "command": create_cmd,
            "url": url,
        }
    err_msg = (create.stderr.strip() if create and create.stderr else "") or "gh pr create failed"
    return {
        "status": "error",
        "action": "create",
        "branch": branch,
        "changelist": changelist_rel,
        "command": create_cmd,
        "reason": err_msg,
    }
