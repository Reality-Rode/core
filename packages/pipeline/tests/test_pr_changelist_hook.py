"""Unit and temp-git-repo E2E tests for pipeline.pr_changelist_hook."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from pipeline.pr_changelist_hook import run_on_complete, validate_changelist_content

BASE_CONFIG: dict[str, Any] = {
    "hook": "pr-changelist",
    "changelist": "CHANGELIST.md",
    "base": "main",
    "protected_branches": ["main", "master", "exp/staging"],
}

VALID_CHANGELIST = """# Changelist

## Summary
Add PR changelist completion hook for feature delivery.

## Changes
- [`packages/pipeline/src/pipeline/pr_changelist_hook.py:L1-L40`](https://github.com/Reality-Rode/core/blob/feat/pr-hook/packages/pipeline/src/pipeline/pr_changelist_hook.py#L1-L40): implement hook validation and gh orchestration.
- [`knowledge/workflows/feature-delivery.md:L16`](https://github.com/Reality-Rode/core/blob/feat/pr-hook/knowledge/workflows/feature-delivery.md#L16): register on_complete hook.

## Why
Standardize PR descriptions with clickable GitHub source references.

## Subsystem Impact
Pipeline workflow completion and delivery governance.

## Verification
- `pytest -q tests`: passed.
"""


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )


def _init_repo(
    tmp_path: Path,
    *,
    with_remote: bool = True,
    branch: str = "feat/demo",
    changelist_text: str | None = VALID_CHANGELIST,
    commit_changelist: bool = True,
    push_branch: bool = True,
) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial")

    if with_remote:
        bare = tmp_path / "origin.git"
        bare.mkdir()
        _git(bare, "init", "--bare")
        _git(repo, "remote", "add", "origin", str(bare))
        _git(repo, "push", "-u", "origin", "main")

    if branch != "main":
        _git(repo, "checkout", "-b", branch)

    if changelist_text is not None:
        (repo / "CHANGELIST.md").write_text(changelist_text, encoding="utf-8")
        if commit_changelist:
            _git(repo, "add", "CHANGELIST.md")
            _git(repo, "commit", "-m", "add changelist")

    if with_remote and push_branch and branch != "main":
        _git(repo, "push", "-u", "origin", branch)

    return repo


# --- Skipped cases ---


def test_skipped_when_env_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RR_PR_HOOK", "off")
    res = run_on_complete(BASE_CONFIG, repo=tmp_path)
    assert res["status"] == "skipped"
    assert "RR_PR_HOOK=off" in res["reason"]


def test_skipped_when_not_a_git_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    plain = tmp_path / "plain"
    plain.mkdir()
    res = run_on_complete(BASE_CONFIG, repo=plain)
    assert res["status"] == "skipped"
    assert "not a git repository" in res["reason"]


def test_skipped_on_detached_head(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch="feat/demo")
    sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "checkout", sha)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "skipped"
    assert "detached HEAD" in res["reason"]


@pytest.mark.parametrize("branch", ["main", "master", "exp/staging"])
def test_skipped_on_protected_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, branch: str) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch=branch, push_branch=False)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "skipped"
    assert "protected branch" in res["reason"]


def test_skipped_when_no_remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, with_remote=False, push_branch=False)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "skipped"
    assert "no git remote" in res["reason"]


def test_skipped_when_gh_missing_in_live_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path)

    def fake_runner(cmd: list[str], **kwargs: Any) -> Any:
        if cmd[0] == "gh":
            raise FileNotFoundError("gh not found")
        return subprocess.run(cmd, **kwargs)

    res = run_on_complete(BASE_CONFIG, repo=repo, mode="live", runner=fake_runner)
    assert res["status"] == "skipped"
    assert "not installed" in res["reason"]


def test_skipped_when_gh_unauthenticated_in_live_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path)

    def fake_runner(cmd: list[str], **kwargs: Any) -> Any:
        if cmd[:3] == ["gh", "auth", "status"]:
            return subprocess.CompletedProcess(cmd, 1, "", "not logged in")
        return subprocess.run(cmd, **kwargs)

    res = run_on_complete(BASE_CONFIG, repo=repo, mode="live", runner=fake_runner)
    assert res["status"] == "skipped"
    assert "not authenticated" in res["reason"]


# --- Blocked cases ---


def test_blocked_when_changelist_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, changelist_text=None, commit_changelist=False)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "blocked"
    assert any("missing CHANGELIST.md" in r for r in res["reasons"])


def test_blocked_when_missing_required_sections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    incomplete = "## Summary\nShort.\n\n## Changes\n- [a:L1](https://github.com/o/r/blob/b/a.py#L1)\n"
    repo = _init_repo(tmp_path, changelist_text=incomplete)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "blocked"
    reasons = " | ".join(res["reasons"])
    assert "## Why" in reasons
    assert "## Subsystem Impact" in reasons
    assert "## Verification" in reasons


def test_blocked_when_bare_file_line_reference_without_github_blob_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    bare_ref = """## Summary
Add hook.

## Changes
- packages/pipeline/src/pipeline/pr_changelist_hook.py:L1-L20: bare text only
- [`packages/pipeline/src/pipeline/pr_changelist_hook.py:L1-L20`](packages/pipeline/src/pipeline/pr_changelist_hook.py#L1-L20): relative link only
- [file](https://github.com/Reality-Rode/core/blob/feat/x/file.py): missing line anchor

## Why
Need links.

## Subsystem Impact
Pipeline.

## Verification
pytest passed.
"""
    repo = _init_repo(tmp_path, changelist_text=bare_ref)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "blocked"
    assert any("clickable GitHub blob link" in r for r in res["reasons"])


def test_validate_accepts_single_line_and_range_github_blob_links() -> None:
    single = """## Summary
One.

## Changes
- [`a.py:L42`](https://github.com/Reality-Rode/core/blob/feat/test/a.py#L42): single line.

## Why
Reason.

## Subsystem Impact
Pipeline.

## Verification
pytest.
"""
    ranged = """## Summary
Two.

## Changes
- [`a.py:L10-L25`](https://github.com/Reality-Rode/core/blob/abc1234/dir/a.py#L10-L25): range.

## Why
Reason.

## Subsystem Impact
Pipeline.

## Verification
pytest.
"""
    assert validate_changelist_content(single) == []
    assert validate_changelist_content(ranged) == []


def test_blocked_when_changelist_untracked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, commit_changelist=False)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "blocked"
    assert any("untracked" in r for r in res["reasons"])


def test_blocked_when_changelist_has_uncommitted_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path)
    (repo / "CHANGELIST.md").write_text(VALID_CHANGELIST + "\nExtra line\n", encoding="utf-8")
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "blocked"
    assert any("uncommitted changes" in r for r in res["reasons"])


# --- Error (unpushed) ---


def test_error_when_branch_unpushed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, push_branch=False)
    res = run_on_complete(BASE_CONFIG, repo=repo)
    assert res["status"] == "error"
    assert "push branch first" in res["reason"]


# --- Dry run ---


def test_dry_run_returns_planned_commands_without_invoking_gh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch="feat/dry-run")
    gh_calls: list[list[str]] = []

    def tracking_runner(cmd: list[str], **kwargs: Any) -> Any:
        if cmd[0] == "gh":
            gh_calls.append(cmd)
            raise AssertionError("gh should not be invoked in dry_run mode")
        return subprocess.run(cmd, **kwargs)

    res = run_on_complete(BASE_CONFIG, repo=repo, mode="dry_run", runner=tracking_runner)
    assert res["status"] == "dry_run"
    assert gh_calls == []
    planned = res["planned_commands"]
    assert planned["view"][:4] == ["gh", "pr", "view", "feat/dry-run"]
    assert planned["edit"] == ["gh", "pr", "edit", "feat/dry-run", "--body-file", "CHANGELIST.md"]
    assert planned["create"][:6] == ["gh", "pr", "create", "--base", "main", "--head"]
    assert "--body-file" in planned["create"]
    assert "CHANGELIST.md" in planned["create"]
    assert "--draft" in planned["create"]


def test_auto_mode_uses_dry_run_under_pytest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch="feat/auto-dry")
    res = run_on_complete(BASE_CONFIG, repo=repo, mode="auto")
    assert res["status"] == "dry_run"


# --- Mocked live create & edit ---


def test_live_mode_creates_pr_when_none_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch="feat/new-pr")
    gh_calls: list[list[str]] = []

    def fake_runner(cmd: list[str], **kwargs: Any) -> Any:
        assert not kwargs.get("shell", False)
        if cmd[0] == "gh":
            gh_calls.append(cmd)
            if cmd[:3] == ["gh", "auth", "status"]:
                return subprocess.CompletedProcess(cmd, 0, "Logged in", "")
            if cmd[:3] == ["gh", "pr", "view"]:
                return subprocess.CompletedProcess(cmd, 1, "", "no pull requests found")
            if cmd[:3] == ["gh", "pr", "create"]:
                return subprocess.CompletedProcess(
                    cmd, 0, "https://github.com/Reality-Rode/core/pull/42\n", ""
                )
        return subprocess.run(cmd, **kwargs)

    res = run_on_complete(BASE_CONFIG, repo=repo, mode="live", runner=fake_runner)
    assert res["status"] == "created"
    assert res["action"] == "create"
    assert res["url"] == "https://github.com/Reality-Rode/core/pull/42"
    created = [c for c in gh_calls if c[:3] == ["gh", "pr", "create"]]
    assert len(created) == 1
    assert "--draft" in created[0]
    assert not any(c[:2] == ["git", "push"] for c in gh_calls)


def test_live_mode_edits_existing_pr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch="feat/existing-pr")
    gh_calls: list[list[str]] = []

    def fake_runner(cmd: list[str], **kwargs: Any) -> Any:
        assert not kwargs.get("shell", False)
        if cmd[0] == "gh":
            gh_calls.append(cmd)
            if cmd[:3] == ["gh", "auth", "status"]:
                return subprocess.CompletedProcess(cmd, 0, "Logged in", "")
            if cmd[:3] == ["gh", "pr", "view"]:
                return subprocess.CompletedProcess(
                    cmd, 0, '{"number": 7, "url": "https://github.com/Reality-Rode/core/pull/7"}', ""
                )
            if cmd[:3] == ["gh", "pr", "edit"]:
                return subprocess.CompletedProcess(
                    cmd, 0, "https://github.com/Reality-Rode/core/pull/7\n", ""
                )
        return subprocess.run(cmd, **kwargs)

    res = run_on_complete(BASE_CONFIG, repo=repo, mode="live", runner=fake_runner)
    assert res["status"] == "updated"
    assert res["action"] == "edit"
    assert res["url"] == "https://github.com/Reality-Rode/core/pull/7"
    assert any(c[:3] == ["gh", "pr", "edit"] and "--body-file" in c for c in gh_calls)
    # An existing pull request keeps its draft or ready state.
    assert not any("--draft" in c or c[:3] == ["gh", "pr", "ready"] for c in gh_calls)


def test_live_mode_reports_unsupported_drafts_without_opening_a_ready_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch="feat/no-drafts")
    creates: list[list[str]] = []
    message = "Draft pull requests are not supported in this repository."

    def fake_runner(cmd: list[str], **kwargs: Any) -> Any:
        if cmd[0] == "gh":
            if cmd[:3] == ["gh", "auth", "status"]:
                return subprocess.CompletedProcess(cmd, 0, "Logged in", "")
            if cmd[:3] == ["gh", "pr", "create"]:
                creates.append(cmd)
                return subprocess.CompletedProcess(cmd, 1, "", message)
            return subprocess.CompletedProcess(cmd, 1, "", "no pull requests found")
        return subprocess.run(cmd, **kwargs)

    res = run_on_complete(BASE_CONFIG, repo=repo, mode="live", runner=fake_runner)
    assert res["status"] == "error"
    assert res["reason"] == message
    assert len(creates) == 1
    assert "--draft" in creates[0]


def _doc_with_changes(changes: str) -> str:
    return (
        "## Summary\nSummary text.\n\n"
        "## Changes\n"
        + changes
        + "\n\n## Why\nReason.\n\n## Subsystem Impact\nPipeline.\n\n## Verification\npytest.\n"
    )


_VALID_LINK = (
    "- [`packages/pipeline/src/pipeline/pr_changelist_hook.py:L1-L40`]"
    "(https://github.com/Reality-Rode/core/blob/feat/pr-hook/packages/pipeline/src/pipeline/pr_changelist_hook.py#L1-L40): valid link."
)


def test_mixed_valid_link_and_bare_l_prefixed_reference_is_rejected() -> None:
    changes = (
        _VALID_LINK
        + "\n- packages/pipeline/src/pipeline/session_hook.py:L56-L162: bare reference entry"
    )
    reasons = validate_changelist_content(_doc_with_changes(changes))
    assert any("bare file-and-line reference" in r for r in reasons)
    assert any("session_hook.py:L56-L162" in r for r in reasons)


def test_mixed_valid_link_and_bare_numeric_range_reference_is_rejected() -> None:
    changes = _VALID_LINK + "\n- path/to/file.py:15-26: bare numeric range"
    reasons = validate_changelist_content(_doc_with_changes(changes))
    assert any("bare file-and-line reference" in r for r in reasons)
    assert any("path/to/file.py:15-26" in r for r in reasons)


def test_mixed_valid_link_and_backticked_bare_reference_is_rejected() -> None:
    changes = _VALID_LINK + "\n- `path/to/file.py:L1-L2`: backticked bare reference"
    reasons = validate_changelist_content(_doc_with_changes(changes))
    assert any("bare file-and-line reference" in r for r in reasons)


def test_prose_colons_and_timestamps_are_not_bare_references() -> None:
    changes = (
        _VALID_LINK
        + "\n- recorded at 14:51:53 with hook: pr-changelist and ok: true; anchors #Lstart-Lend and #L<line>."
    )
    assert validate_changelist_content(_doc_with_changes(changes)) == []


@pytest.mark.parametrize("anchor", ["#L0", "#L1-L0", "#L0-L4"])
def test_zero_line_anchor_is_rejected(anchor: str) -> None:
    changes = (
        "- [`a.py:L1`](https://github.com/Reality-Rode/core/blob/feat/test/a.py"
        + anchor
        + "): zero line."
    )
    reasons = validate_changelist_content(_doc_with_changes(changes))
    assert any("line numbers must be >= 1" in r for r in reasons)


def test_reversed_line_range_is_rejected() -> None:
    changes = (
        "- [`a.py:L25-L10`](https://github.com/Reality-Rode/core/blob/feat/test/a.py#L25-L10): reversed."
    )
    reasons = validate_changelist_content(_doc_with_changes(changes))
    assert any("reversed line range #L25-L10" in r for r in reasons)


def test_invalid_anchor_does_not_count_as_valid_link_beside_bare_reference() -> None:
    changes = (
        "- [`a.py:L0`](https://github.com/Reality-Rode/core/blob/feat/test/a.py#L0): zero.\n"
        + _VALID_LINK
    )
    reasons = validate_changelist_content(_doc_with_changes(changes))
    assert any("line numbers must be >= 1" in r for r in reasons)
    assert not any("must include at least one clickable" in r for r in reasons)


def test_only_invalid_anchor_is_not_counted_as_valid_link() -> None:
    changes = (
        "- [`a.py:L25-L10`](https://github.com/Reality-Rode/core/blob/feat/test/a.py#L25-L10): reversed."
    )
    reasons = validate_changelist_content(_doc_with_changes(changes))
    assert any("reversed line range" in r for r in reasons)
    assert any("must include at least one clickable" in r for r in reasons)


@pytest.mark.parametrize(
    "bad_entry",
    [
        "- [b.py](b.py#L1-L20): relative link only",
        "- b.py#L1-L20: bare hash",
        "- [b.py](https://github.com/Reality-Rode/core/blob/feat/test/b.py): no anchor",
        "- [b.py](/Reality-Rode/core/blob/feat/test/b.py#L1)",
    ],
)
def test_mixed_valid_link_and_invalid_link_or_bare_hash_is_rejected(bad_entry: str) -> None:
    reasons = validate_changelist_content(_doc_with_changes(_VALID_LINK + "\n" + bad_entry))
    assert reasons, bad_entry
    assert any(
        "markdown link(s) that are not clickable GitHub blob links" in r
        or "bare file-and-line reference" in r
        for r in reasons
    ), reasons


def test_mixed_valid_link_and_relative_markdown_link_reports_invalid_link() -> None:
    reasons = validate_changelist_content(
        _doc_with_changes(_VALID_LINK + "\n- [b.py](b.py#L1-L20): relative link only")
    )
    assert any("markdown link(s) that are not clickable GitHub blob links" in r for r in reasons)


def test_mixed_valid_link_and_bare_hash_reports_bare_reference() -> None:
    reasons = validate_changelist_content(
        _doc_with_changes(_VALID_LINK + "\n- b.py#L1-L20: bare hash")
    )
    assert any("bare file-and-line reference" in r for r in reasons)
    assert any("b.py#L1-L20" in r for r in reasons)


def test_backticked_bare_hash_reference_is_rejected() -> None:
    reasons = validate_changelist_content(
        _doc_with_changes(_VALID_LINK + "\n- `src/app.py#L4-L9`: backticked bare hash")
    )
    assert any("bare file-and-line reference" in r for r in reasons)


# --- PR title derivation & word-boundary cap (T3) ---


def test_derive_pr_title_priority_h1_summary_branch() -> None:
    from pipeline.pr_changelist_hook import derive_pr_title

    # 1. Uses non-generic H1 first
    md_h1 = "# Add git-backed enforcement\n\n## Summary\nSome summary.\n"
    assert derive_pr_title(md_h1, "feat/session-enforcement") == "Add git-backed enforcement"

    # 2. Skips generic '# Changelist' and falls back to ## Summary with markdown stripped
    md_generic = (
        "# Changelist\n\n"
        "## Summary\n"
        "- Enforce **real** [git checks](https://example.com) on `session_hook.py` turns.\n"
    )
    assert (
        derive_pr_title(md_generic, "feat/session-enforcement")
        == "Enforce real git checks on session_hook.py turns."
    )

    # 3. Falls back to humanized branch name when H1 is generic/absent and Summary is empty
    assert derive_pr_title("# Changelist\n\n## Summary\n", "feat/session-enforcement") == "Session enforcement"
    assert derive_pr_title("", "fix/pr_base-detection") == "Pr base detection"


def test_derive_pr_title_caps_at_72_chars_on_word_boundary() -> None:
    from pipeline.pr_changelist_hook import derive_pr_title

    long_summary = (
        "## Summary\n"
        "Implement git-backed session enforcement, PR base auto-detection, and bounded rework transitions cleanly."
    )
    title = derive_pr_title(long_summary, "feat/session-enforcement")
    assert len(title) <= 72
    full_words = long_summary.splitlines()[1].split()
    for word in title.split():
        assert any(fw.rstrip(",.") == word.rstrip(",.") for fw in full_words)


# --- PR base resolution priority (T3) ---


def test_resolve_pr_base_priority_override_config_ancestor_ambiguous(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RR_PR_HOOK", raising=False)
    repo = _init_repo(tmp_path, branch="main")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    # Create parent feature branch ahead of main
    _git(repo, "checkout", "-b", "feat/parent")
    (repo / "parent.txt").write_text("parent\n", encoding="utf-8")
    _git(repo, "add", "parent.txt")
    _git(repo, "commit", "-m", "parent commit")

    # Create child branch ahead of feat/parent
    _git(repo, "checkout", "-b", "feat/child")
    (repo / "child.txt").write_text("child\n", encoding="utf-8")
    _git(repo, "add", "child.txt")
    _git(repo, "commit", "-m", "child commit")
    _git(repo, "update-ref", "refs/remotes/origin/feat/child", "HEAD")

    # Level 3: unique closest ancestor strictly ahead of main -> feat/parent
    res_anc = run_on_complete(BASE_CONFIG, repo=repo, mode="dry_run")
    assert res_anc["status"] == "dry_run"
    assert res_anc["base"] == "feat/parent"
    assert res_anc["base_source"] == "ancestor"
    assert res_anc["planned_commands"]["create"][:6] == [
        "gh", "pr", "create", "--base", "feat/parent", "--head"
    ]

    # Ambiguous sibling branch at same commit as feat/parent -> fall back to config.base ('main')
    _git(repo, "branch", "feat/sibling", "feat/parent")
    res_amb = run_on_complete(BASE_CONFIG, repo=repo, mode="dry_run")
    assert res_amb["status"] == "dry_run"
    assert res_amb["base"] == "main"
    assert res_amb["base_source"] == "config"

    # Level 2: git config branch.<cur>.rr-base overrides ancestor & config
    _git(repo, "config", "branch.feat/child.rr-base", "feat/parent")
    res_gcfg = run_on_complete(BASE_CONFIG, repo=repo, mode="dry_run")
    assert res_gcfg["status"] == "dry_run"
    assert res_gcfg["base"] == "feat/parent"
    assert res_gcfg["base_source"] == "git_config"

    # Level 1: explicit base_override (--base) wins over git config
    res_ovr = run_on_complete(BASE_CONFIG, repo=repo, mode="dry_run", base_override="release/v2")
    assert res_ovr["status"] == "dry_run"
    assert res_ovr["base"] == "release/v2"
    assert res_ovr["base_source"] == "override"
    assert res_ovr["planned_commands"]["create"][:6] == [
        "gh", "pr", "create", "--base", "release/v2", "--head"
    ]


def test_cap_word_boundary_strips_dangling_stopwords_and_punctuation() -> None:
    from pipeline.pr_changelist_hook import _cap_word_boundary

    raw = "Add git-backed session enforcement, telemetry redaction, and live dashboard with extra trailing words"
    capped = _cap_word_boundary(raw, max_len=80)
    assert len(capped) <= 80
    assert not capped.lower().endswith((" with", " and", ",", ";", ":", "-", "/"))
    assert capped == "Add git-backed session enforcement, telemetry redaction, and live dashboard"

    short = _cap_word_boundary("Refactor to something very long indeed", max_len=12)
    assert short == "Refactor to"


def test_run_on_complete_title_override(tmp_path: Path) -> None:
    from pipeline.pr_changelist_hook import run_on_complete

    repo = _init_repo(tmp_path, branch="feat/title-override", push_branch=True)

    res = run_on_complete(
        {"hook": "pr-changelist", "changelist": "CHANGELIST.md"},
        repo=repo,
        mode="dry_run",
        title_override="Custom PR title for hardening",
    )
    assert res["status"] == "dry_run"
    create_cmd = res["planned_commands"]["create"]
    assert create_cmd[create_cmd.index("--title") + 1] == "Custom PR title for hardening"
