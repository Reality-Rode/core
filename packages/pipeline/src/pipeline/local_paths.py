"""Recognize local paths in text, and find a checkout's Git folders without starting Git.

Hooks import this, so it stays light.
"""
from __future__ import annotations

from pathlib import Path
import re
import unicodedata

from .redaction import redact_text

# Task text and names can quote local files. Folder names may contain spaces.
# A path starts at one of these prefixes and runs over its separators.
PATHS = re.compile(
    r"(?:file:[\\/]+|(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\|~[\\/]"
    # POSIX system folders, including after a colon.
    r"|(?<![\w./\\-])/(?=(?:home|Users|root|tmp|var|opt|mnt|srv|etc|usr|private|Volumes|workspace|workspaces"
    r"|data|media|Applications|Library)/)"
    # Git Bash drive letters, then network shares.
    r"|(?<![\w.:/\\-])/(?=[A-Za-z]/[^\s/])"
    r"|(?<![\w.:/\\-])//(?=[^\s/\\]+/[^\s/])"
    # Windows folders named without a drive.
    r"|(?<![\w.\\/-])\\(?=(?i:Users|Windows|ProgramData|Program Files|home|tmp)\\))"
    r"(?:[^\s\\/\"'<>|]*(?: [^\s\\/\"'<>|]+){0,3}[\\/])*[^\s\\/\"'<>|]*"
)


# Shown as nothing, although Unicode counts them as letters or marks: a joiner, Hangul fillers and variation selectors.
_BLANK = re.compile("[\u034f\u115f\u1160\u3164\uffa0\ufe00-\ufe0f\U000e0100-\U000e01ef]")


def visible(text: str) -> str:
    """Drop characters that can't be seen, such as zero-width ones, because they can hide a secret or path."""
    return text if text.isascii() else "".join(c for c in _BLANK.sub("", text) if unicodedata.category(c) != "Cf")


def private(name: str) -> bool:
    name = visible(name)
    return redact_text(name) != name or bool(PATHS.search(name))


def unprintable(text: str) -> bool:
    return visible(text) != text or any(unicodedata.category(c) == "Cc" for c in text)


def network_path(path: str) -> bool:
    # Opening a share named by a record would contact another machine.
    # Windows accepts either separator, also mixed.
    return path.replace("\\", "/").startswith("//")


def git_folders(root: str) -> tuple[Path, Path] | None:
    """Find a checkout's own Git directory and the common one by reading files only."""
    if network_path(root) or "\0" in root or not Path(root).is_absolute():
        return None

    def pointer(path: Path, prefix: str = "") -> str:
        with path.open("rb") as source:
            text = source.read(4096).decode("utf-8").strip()
        if not text.startswith(prefix) or network_path(target := text[len(prefix):].strip()):
            raise ValueError("Unsupported Git pointer")
        return target

    try:
        git = own = Path(root) / ".git"
        if git.is_file():
            git = own = Path(root) / pointer(git, "gitdir:")
        if (git / "commondir").is_file():
            git = git / pointer(git / "commondir")
        common = git.resolve()
        if network_path(str(common)):
            return None
        return (own, common) if (common / "HEAD").is_file() and (common / "objects").is_dir() else None
    except (OSError, ValueError, RuntimeError):
        return None
