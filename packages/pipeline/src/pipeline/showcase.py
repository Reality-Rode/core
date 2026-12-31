"""Images and video for the Projects page: shared by agents, or picked up from recorded changes.

Copies live in <data>/previews with an index beside them. pickup.json there remembers how far
each run log was read. Both ways in use one function to
accept a file (_accept) and one to save it (_put). Files are read and decoded before the lock
is taken, and every write to the folder happens under it. Records are only read.

A sample is an HTML file with the files in its folder, saved as one file. Only share takes one
(_accept_sample). Nothing here runs it.
"""
from __future__ import annotations

import argparse
from collections import Counter, deque
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
import struct
import sys
import time
import unicodedata
import uuid
import warnings

from .authoring import _atomic_write_bytes
from .dashboard_export import discover_worktree_roots
from .org_context import resolve_org
from .org_resolver import _DEVICES, OrgPaths, find_code_root, select_org
from .records_location import MARKER, RecordsLocationError, orgs_root, records_home
from .operator_store import _stat
from .project_board import (
    MEDIA_EXTENSIONS, PREVIEWS, Board, BoardError, _board_path, _id, _private, _raw, _save_text,
    _store_facts, _text, _time, empty_previews, media_names, parse_previews, serve,
)
from .local_paths import network_path as _network_path
from .record_backup import _io, _is_link, _waiting
from .redaction import _PROVIDER_KEY_RE
from .session_hook import _safe_session_filename
from .session_management import _read_snapshot, _session_lock
from .workflow_controller import STORE_FILENAME

VERSIONS_PER_ITEM = 10
MAX_ITEMS = 2000
MAX_BYTES = 500 * 1024 * 1024
MAX_FILE_BYTES = {"image": 20 * 1024 * 1024, "video": 100 * 1024 * 1024}
MAX_PIXELS = 50_000_000
MAX_SAMPLE_FILES = 500
MAX_SAMPLE_BYTES = 20 * 1024 * 1024
MAX_SAMPLE_HEADER = 256 * 1024
# Each scan of a progressive JPEG goes over the whole image, so a small file could take minutes to decode.
MAX_SCANS = 100
THUMB_SIDE = 480
FILES_PER_TURN = 12
FIRST_LINES = 200
_PATHS_PER_TURN = 5000
_LOG_CHUNK = 8 * 1024 * 1024
_NEWER_SECONDS = 600
_BUDGET_SECONDS = 5
_READ_ATTEMPTS = 3
# A busy file is tried again on later pickups, which are a few seconds apart.
_TRIES = 5
_PICKUP_LOCK_SECONDS = 15
_HEAD = 4096
_REMEMBERED = 5000

_KINDS = {"png": "image", "jpg": "image", "jpeg": "image", "webp": "image", "gif": "image",
          "mp4": "video", "m4v": "video", "mov": "video", "webm": "video"}
# Only a deliberate share takes these, so they stay out of _KINDS, which pickup uses.
_PAGES = {"html", "htm"}
_SAMPLE_CODE = _PAGES | {"css", "js", "mjs", "json", "map", "txt", "md", "svg", "csv", "xml",
                         "frag", "vert", "glsl", "wgsl", "obj", "mtl"}
_SAMPLE_TYPES = _SAMPLE_CODE | {
    "png", "jpg", "jpeg", "gif", "webp", "avif", "ico", "woff", "woff2", "ttf", "otf", "wasm", "glb", "gltf", "bin",
    "hdr", "ktx2", "mp3", "ogg", "wav", "m4a", "mp4", "webm"}
_SAMPLE_IGNORED = {".ds_store", "thumbs.db", "desktop.ini"}
_SECRET_NAME = re.compile(r"(?<![a-z])(?:credentials?|secrets?|passwords|id[-_ ]?(?:rsa|dsa|ecdsa|ed25519)"
                          r"|(?:service[-_ .]?account|private[-_ .]?key|api[-_ .]?key)s?|firebase[-_ .]?adminsdk|tfstate)"
                          r"(?![a-z])")
# Ordinary in the names of scripts and styles, but not of data.
_SECRET_DATA = re.compile(
    r"(?:(?<![a-z])(?:access[-_ .]?keys?|recovery[-_ .]?codes?)(?![a-z]).*"
    r"|(?:^|/)(?:(?:access|auth|refresh|session|api)[-_ .]?tokens?|token|password|passwd|auth|cookies|keystore|wallet))"
    r"\.(?:json|txt|csv|xml)$|(?:^|/)tokens\.(?:txt|csv|xml)$|(?<![a-z])env\.txt$")
# Design tools use the name tokens.json too, so its contents decide: a JWT, or a long value with a digit under a name
# like these. Names that only sign-in keys have allow more kinds of values.
_LOGIN_VALUE = re.compile(
    r"""["']eyJ[A-Za-z0-9_-]{10,1000}\.eyJ"""
    r"""|(?:token|key|secret|refresh|access|value|sess(?:ion)?[-_]?id|sid)["']?\s{0,99}:\s{0,99}["'](?:s%3A|[a-z0-9]{2,8}_)?"""
    r"""(?:(?=[a-z]{0,60}[0-9])[a-z0-9]{20}|[0-9a-f]{8}-[0-9a-f]{4}-)"""
    r"""|(?:(?:access|refresh|id|auth|session|api|bearer)[-_]?token|api[-_]?key|client[-_]?secret|password)"""
    r"""["']?\s{0,99}:\s{0,99}["'](?=[a-z._~+/=-]{0,200}[0-9])[a-z0-9._~+/=-]{16}""", re.IGNORECASE)
# A list of tokens, or one for each user, has no such names. Files of design tools do, and can hold random IDs.
_DESIGN_FILE = re.compile(r"""["']\$?(?:value|type)["']\s{0,99}:""")
_RANDOM_VALUE = re.compile(r"""["'](?=(?:[A-Za-z]{0,60}[0-9]){3})[A-Za-z0-9]{20,}["'](?!\s{0,99}:)""")
# Crypto libraries contain the first line alone. A real key goes on, in code perhaps after quotes and escapes.
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
    r"(?:[\\nr\s\"'`+,]{0,40}(?:Proc-Type|DEK-Info|Version|Comment):[^\r\n\\]{0,200}(?=[\r\n\\])){0,4}"
    r"[\\nr\s\"'`+,]{0,40}[A-Za-z0-9+/=]{40}")
# Keys with a fixed start. Formats that ordinary samples contain, such as JWTs, are left out.
_ACCESS_KEY = re.compile(
    r"(?<![A-Za-z0-9_-])(?:AIza[A-Za-z0-9_-]{35}|xox[abeoprs]-[0-9]{1,15}-[A-Za-z0-9-]{20,250}"
    r"|[rs]k_live_(?=[A-Za-z]{0,60}[0-9])[A-Za-z0-9]{20,250}|glpat-(?=[a-z_-]{0,60}[A-Z0-9])[A-Za-z0-9_-]{20,250}"
    r"|npm_[A-Za-z0-9]{36}|ASIA[A-Z0-9]{16})(?![A-Za-z0-9_-])"
    r"|(?i:secret[-_]?access[-_]?key)[\"']?\s{0,9}(?:=>|[:=])\s{0,9}[\"']?[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])")
_URL_PASSWORD = re.compile(r"(?<=[A-Za-z0-9])://[^\s:/?#@\"'`<>{}\\]{0,64}:([^\s:/?#@\"'`<>{}\\]{6,128})@([A-Za-z0-9.-]{1,253})")
_NO_PASSWORD = re.compile(r"\$.*|%[sdv].*|(?:my|your)?[-_]?(?:pass(?:word|wd)?|secret)[-_]?(?:here)?|[x*.]+|changeme|redacted",
                          re.IGNORECASE)
_EXAMPLE_HOST = re.compile(r"(?:.*\.)?(?:example(?:\.(?:com|net|org))?|test|invalid)", re.IGNORECASE)
_ONLINE_CHARS = 1024 * 1024
# What a page would load from the internet. Tags are found first and their attributes looked at after, because one
# pattern for both takes very long on some input.
_TAG = re.compile(r"<(script|img|source|video|audio|track|image|link)\b([^<>]{0,2000})", re.IGNORECASE)
_ONLINE_ATTRIBUTE = re.compile(r"""\s(?:src|srcset|href|poster)\s{0,9}=\s{0,9}["']?\s{0,9}(?:https?:)?//""", re.IGNORECASE)
_LOADING_LINK = re.compile(r"""\srel\s{0,9}=[^>]{0,100}(?:stylesheet|preload|icon)""", re.IGNORECASE)
_ONLINE_IMPORT = re.compile(
    r"""\b(?:import|from)\s{0,99}(?:\(\s{0,99})?["']https?://"""
    r"""|(?:@import\s{1,99}|\burl\(\s{0,99})["']?(?:https?:)?//""", re.IGNORECASE)
_ONLINE_MAP = re.compile(r""":\s{0,99}["']https?://""", re.IGNORECASE)
# What a sample may not use, as it runs without an origin of its own.
_STORAGE = re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\s{0,9}\.\s{0,9}cookie\b")
# Other files share this container, such as HEIC images and M4A sound.
_MP4_BRANDS = {b"isom", *(b"iso%d" % n for n in range(2, 10)), b"mp41", b"mp42", b"avc1", b"M4V ", b"M4VH", b"M4VP",
               b"MSNV", b"dash", b"msdh", b"f4v ", b"3gp4", b"3gp5", b"3gp6"}
_WEBM = re.compile(rb"\x1a\x45\xdf\xa3.{1,200}?\x42\x82(?:\x84|\x40\x04|\x20\x00\x04|\x10\x00\x00\x04|\x01\x00{6}\x04)webm",
                   re.DOTALL)
_OWN_FILE = re.compile(rf"[0-9a-f]{{64}}\.(?:{'|'.join(MEDIA_EXTENSIONS)}|thumb\.webp)|\.[0-9a-f]{{64}}\..+\.tmp")
# Game textures and build output would crowd out what people want to see.
_NOISE = {"texture", "textures", "material", "materials", "sprite", "sprites", "node_modules", "dist", "build", "library"}
# An older version can't read a list with kinds it doesn't know. Deleting the folder would lose every copy and pin.
_UNREADABLE = ("The list of saved previews can't be read. A newer version of RealityRode may have written it, "
               "so update RealityRode in this checkout first. If that does not help, restore the list from a backup. "
               "Keep the previews folder, as it holds the saved copies.")
_OUTSIDE = "The file must be inside the session's project folder."
_OWN_FOLDER = ("A sample needs its own folder, because everything in its folder is shared with it. "
               "Move the HTML file and the files it needs into a new folder inside the project.")
_IS_ONLINE = ("Samples have no internet access, but this one refers to files on the internet. "
              "Put those files in the sample's folder, refer to them there and share it again.")
_IS_STORING = ("Samples can't save anything in the browser, but this one mentions localStorage, sessionStorage, "
               "indexedDB or cookies. Using them causes an error, so catch it or the page can stay empty.")
_NO_PILLOW = "Pillow is not installed, so there is no thumbnail. Install it with: python -m pip install pillow"
_REASONS = {"too_large": "The file is too large to keep a copy. It is only listed.",
            "no_space": "There is no space left for a copy. Unpin or remove something on the Projects page.",
            "missing": "The copy could not be saved, so the file is only listed. Check the free disk space and share it again."}


class _Busy(BoardError):
    """A refusal that may pass, such as a file that is still being written."""


@dataclass(frozen=True)
class _Media:
    id: str
    name: str
    kind: str
    sha: str
    ext: str
    size: int
    mtime: int
    width: int | None
    height: int | None
    files: dict[str, bytes]  # What to save. Empty if the file is too large to keep.
    note: str | None = None


# Accepting a file


def _open_plain(path: Path) -> int:
    """Open for reading without following a final link. On Windows, others can still move or delete the file."""
    if os.name != "nt":
        return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    import ctypes
    from ctypes import wintypes
    import msvcrt

    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                       wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    generic_read, share_all, existing, open_link_itself = 0x80000000, 7, 3, 0x00200000
    handle = create(str(_io(path)), generic_read, share_all, None, existing, open_link_itself, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)


def _opened_path(descriptor: int) -> Path:
    """Where an open file really is, asked of the system so that no link can be swapped in afterwards."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        final = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
        final.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        final.restype = wintypes.DWORD
        text = ctypes.create_unicode_buffer(32768)
        if not 0 < final(msvcrt.get_osfhandle(descriptor), text, len(text), 0) < len(text):
            raise ctypes.WinError(ctypes.get_last_error())
        path = text.value.removeprefix("\\\\?\\")
        return Path("\\\\" + path[4:] if path.startswith("UNC\\") else path)
    if sys.platform == "darwin":
        import fcntl

        return Path(os.fsdecode(fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(1024)).split(b"\0")[0]))
    return Path(os.readlink(f"/proc/self/fd/{descriptor}"))


def _project_root(org: OrgPaths, state: dict) -> Path:
    baseline = state.get("git_baseline") if isinstance(state.get("git_baseline"), dict) else {}
    root = _raw(baseline.get("worktree_root")) or str(org.target_repo_root)
    try:
        if _network_path(root) or not Path(root).is_absolute():
            raise ValueError("Unsupported project folder")
        real = Path(os.path.realpath(root, strict=True))
        # A home folder holds far more than one project.
        home = Path(os.path.realpath(os.path.expanduser("~")))
        if _network_path(str(real)) or not real.is_dir() or real == real.parent or home.is_relative_to(real):
            raise ValueError("Unsupported project folder")
    except (OSError, ValueError):
        raise BoardError("The session's project folder is missing or can't be used.") from None
    return real


def _relative(root: Path, given: str) -> Path:
    """The path below the project as written. Nothing is opened."""
    windows = os.name == "nt"
    parts = re.split(r"[\\/]" if windows else "/", given)
    if not given or "\0" in given or _network_path(given) or ".." in parts:
        raise BoardError(_OUTSIDE)
    path = Path(given)
    try:
        if path.is_absolute():
            # The project may be named through a link above it, such as /tmp on macOS.
            parent = next((p for p in path.parents if p == root), None) or next(
                (p for p in path.parents if len(p.parts) > 1 and os.path.realpath(p) == str(root)), None)
            path = path.relative_to(parent or root)
        elif PureWindowsPath(given).drive and windows or path.root:
            raise ValueError("Not below the project")
    except ValueError:
        raise BoardError(_OUTSIDE) from None
    if not path.parts or windows and any(
            ":" in part or part.endswith((".", " ")) or part.split(".")[0].casefold() in _DEVICES for part in path.parts):
        raise BoardError(_OUTSIDE)
    return path


def _harness_private(org: OrgPaths, root: Path, path: Path) -> bool:
    """Whether a file is in Git's own folder or among any harness checkout's records or organizations."""
    if any(part.casefold() == ".git" for part in path.parts):
        return True
    if any(path.is_relative_to(os.path.realpath(folder)) for folder in (org.data_dir, org.traces_dir, org.research_dir)):
        return True
    code = Path(os.path.realpath(org.code_root))
    own = org.org_id != "default" and root.is_relative_to(os.path.realpath(org.org_root))
    records = {"data", "traces", "research"}
    for parent in path.parents:
        if not own and (parent / MARKER).is_file():  # A records folder of any checkout.
            return True
        if parent == code or (parent / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            inside = [part.casefold() for part in path.relative_to(parent).parts]
            if inside[0] in records or inside[0] == "orgs" and (
                    not own or inside[2:3] and inside[2] in records):
                return True
    return False


def _identify(head: bytes) -> str | None:
    """The saved extension, decided by content alone."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp":
        return "mov" if head[8:12] == b"qt  " else "mp4" if head[8:12] in _MP4_BRANDS else None
    return "webm" if _WEBM.match(head) else None


def _header_size(ext: str, head: bytes) -> tuple[int, int] | None:
    """An image's size without decoding. Pillow reserves memory for a whole WebP as soon as it opens one."""
    try:
        if ext == "png":
            return struct.unpack(">II", head[16:24])
        if ext == "gif":
            return struct.unpack("<HH", head[6:10])
        if ext == "webp" and head[12:16] == b"VP8X":
            return int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
        if ext == "webp" and head[12:16] == b"VP8L":
            bits = struct.unpack("<I", head[21:25])[0]
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        if ext == "webp" and head[12:16] == b"VP8 ":
            width, height = struct.unpack("<HH", head[26:30])
            return width & 0x3FFF, height & 0x3FFF
    except struct.error:
        pass
    return None


def _pillow():
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None
    return Image, ImageOps


def _picture(ext: str, payload: bytes, decode: bool = True) -> tuple[int | None, int | None, bytes | None]:
    """Check an image and return its shown size and thumbnail."""
    size = _header_size(ext, payload[:_HEAD])
    too_many = BoardError("The image has too many pixels.")
    if ext != "jpg" and (size is None or 0 in size):
        raise BoardError("The file can't be read as an image.")
    if size and size[0] * size[1] > MAX_PIXELS:
        raise too_many
    if not decode or not (pillow := _pillow()):
        return *(size or (None, None)), None
    Image, ImageOps = pillow
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            image = Image.open(io.BytesIO(payload), formats=("PNG", "JPEG", "WEBP", "GIF"))
            width, height = image.size
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise too_many from None
        except Exception:
            raise BoardError("The file can't be read as an image.") from None
        if width * height > MAX_PIXELS:
            raise too_many
        if ext == "jpg" and payload.count(b"\xff\xda") > MAX_SCANS:
            return width, height, None
        try:
            if image.getexif().get(0x0112) in (5, 6, 7, 8):  # Shown on its side.
                width, height = height, width
            if image.mode.startswith("I"):  # 16-bit greyscale would be clipped to white.
                image = image.point(lambda value: value * (1 / 256)).convert("L")
                image.info.pop("transparency", None)
            image.thumbnail((THUMB_SIDE, THUMB_SIDE))
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGBA" if image.has_transparency_data else "RGB")
            image.info.clear()  # Colour profiles and other details stay out of the thumbnail.
            image.save(saved := io.BytesIO(), "WEBP", quality=80)
            return width, height, saved.getvalue()
        except Exception:
            return width, height, None  # For example a truncated image, which browsers show in part.


def _read_plain(org: OrgPaths, root: Path, below: Path, limit: int,
                check: Callable[[bytes], None] = lambda head: None) -> tuple[Path, os.stat_result, bytes, bool]:
    """Read a file that is inside the project, or refuse it. Returns where it is, its details, content and whether
    it is over the limit. Then only its size, start and end are returned as content.

    Everything is checked on, and read from, one open file, so swapping the path changes nothing.
    """
    try:
        for part in (*reversed(below.parents), below):
            # Found before opening anything, as opening a link could contact another computer.
            if part.parts and _is_link(root / part):
                raise BoardError("Links can't be shared. Use the file itself.")
        for _ in range(_READ_ATTEMPTS):
            with open(_open_plain(root / below), "rb") as source:
                before, path = os.fstat(source.fileno()), _opened_path(source.fileno())
                if (not stat.S_ISREG(before.st_mode)
                        or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        or not path.is_relative_to(root) or _harness_private(org, root, path)):
                    raise BoardError(_OUTSIDE)
                if before.st_nlink != 1:
                    raise BoardError("The file has a second name elsewhere (a hard link). Share a separate copy.")
                payload = source.read(_HEAD)
                check(payload)
                large = before.st_size > limit
                if large:  # Hashing all of it would be slow, so its size, start and end stand for it.
                    source.seek(max(0, before.st_size - _HEAD))
                    payload = b"large %d " % before.st_size + payload + source.read(_HEAD)
                else:
                    payload += source.read(limit + 1)
                after = os.fstat(source.fileno())
            if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns) and (
                    large or len(payload) == before.st_size):
                return path, before, payload, large
            time.sleep(0.1)
        raise _Busy("The file kept changing while it was read. Try again when it is finished.")
    except (FileNotFoundError, NotADirectoryError):
        raise BoardError("The file doesn't exist.") from None
    except OSError:
        raise _Busy("The file can't be read.") from None


def _plain_name(name: str) -> str:
    if len(name) > 1024 or _private(name) or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in name):
        raise BoardError("The file's name contains something private or unusual. Rename it first.")
    return name


def _accept(org: OrgPaths, root: Path, given: str, look: Callable = _picture) -> _Media:
    """Read an image or video that is inside the project, or refuse it."""
    below = _relative(root, given)
    kind = _KINDS.get(below.suffix[1:].lower())
    if not kind:
        raise BoardError("Only PNG, JPEG, WebP, GIF, MP4, MOV, WebM and HTML files can be shared.")

    ext = None

    def check(head: bytes) -> None:
        nonlocal ext
        ext = _identify(head)
        if MEDIA_EXTENSIONS.get(ext) != kind:
            raise BoardError("The file's contents don't match its extension.")

    path, before, payload, large = _read_plain(org, root, below, MAX_FILE_BYTES[kind], check)
    name = _plain_name(path.relative_to(root).as_posix())
    sha, width, height, files = hashlib.sha256(payload).hexdigest(), None, None, {}
    if not large:
        files[f"{sha}.{ext}"] = payload
        if kind == "image":
            width, height, thumb = look(ext, payload)
            if thumb:
                files[f"{sha}.thumb.webp"] = thumb
    return _Media(_item_id(root, name), name, kind, sha, ext, before.st_size, before.st_mtime_ns, width, height, files)


def _sample_name(name: str, file: bool = True) -> str:
    """The name of a file or folder inside a sample, or a refusal."""
    _plain_name(name)
    if "\\" in name:  # Possible outside Windows.
        raise BoardError("A file's name contains a backslash. Rename it first.")
    if any(part.startswith(".") for part in name.split("/")):
        raise BoardError(f"{name}: names that start with a dot can't be in a sample, as they are often private. "
                         "Move it out of the folder.")
    if file:
        kind = PurePosixPath(name).suffix[1:].lower()
        words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name).lower()
        if (kind in _SAMPLE_CODE or kind not in _SAMPLE_TYPES) and _SECRET_NAME.search(words) or _SECRET_DATA.search(words):
            raise BoardError(f"{name}: this looks like a file with passwords or keys. Move it out of the folder, "
                             "or rename it if it has none.")
        if kind not in _SAMPLE_TYPES:
            raise BoardError(f"{name}: this type of file can't be in a sample. Move it out of the folder.")
    return name


def _sample_files(folder: Path) -> list[str]:
    """The names of everything in a sample's folder. Nothing is opened."""
    found, pending = [], [""]
    while pending:
        inside = pending.pop()
        for child in os.listdir(_io(folder / inside)):
            name = f"{inside}/{child}" if inside else child
            path = _io(folder / name)
            info = path.lstat()
            if _is_link(path):
                raise BoardError(f"{_sample_name(name, False)}: links can't be shared. Use the file or folder itself.")
            if stat.S_ISDIR(info.st_mode):
                pending.append(_sample_name(name, False))
            elif child.lower() in _SAMPLE_IGNORED:
                continue
            elif not stat.S_ISREG(info.st_mode):
                raise BoardError(f"{_sample_name(name, False)}: this is not a regular file.")
            else:
                found.append(_sample_name(name))
                if len(found) > MAX_SAMPLE_FILES:
                    raise BoardError(f"A sample can have at most {MAX_SAMPLE_FILES} files, "
                                     "counting everything in its folder.")
    return found


def _sample_texts(payload: bytes) -> list[str]:
    """Every way to read a file that a search needs, the best one for text last. Any bytes are accepted."""
    texts = [payload.decode("latin-1")]
    if b"\0" in payload:  # Without zero bytes, UTF-16 without a mark reads like plain text.
        texts.append(payload.replace(b"\0", b"").decode("latin-1"))
    if payload[:2] in (b"\xff\xfe", b"\xfe\xff"):
        texts.append(payload.decode("utf-16", "replace"))
    return texts


def _is_online(text: str) -> bool:
    if _ONLINE_IMPORT.search(text):
        return True
    for tag in _TAG.finditer(text):
        name, attributes = tag[1].lower(), tag[2]
        if _ONLINE_ATTRIBUTE.search(attributes) and (name != "link" or _LOADING_LINK.search(attributes)):
            return True
        if name == "script" and "importmap" in attributes.lower():
            end = text.find("<", tag.end(), tag.end() + 20_000)
            if _ONLINE_MAP.search(text, tag.end(), end if end >= 0 else tag.end() + 20_000):
                return True
    return False


def _has_secret(text: str) -> bool:
    if _PRIVATE_KEY.search(text) or _ACCESS_KEY.search(text):
        return True
    if any(not _NO_PASSWORD.fullmatch(url[1]) and not _EXAMPLE_HOST.fullmatch(url[2]) for url in _URL_PASSWORD.finditer(text)):
        return True
    for match in _PROVIDER_KEY_RE.finditer(text):
        key = match[0]
        # Style names such as sk-folding-cube-container start like a key, and so can any part of encoded data.
        if not key.startswith("sk-") or len(key) <= 256 and sum(c.isdigit() for c in key) >= 3:
            return True
    return False


def _has_login(text: str) -> bool:
    return bool(_LOGIN_VALUE.search(text) or not _DESIGN_FILE.search(text) and _RANDOM_VALUE.search(text))


def _accept_sample(org: OrgPaths, root: Path, given: str) -> _Media:
    """Read an HTML file and everything in its folder, or refuse all of it.

    The one file that is saved starts with a line that names the format and a line of JSON that lists the files.
    Their contents follow in that order.
    """
    page, info, _payload, _large = _read_plain(org, root, _relative(root, given), MAX_SAMPLE_BYTES)
    title, folder = _plain_name(page.relative_to(root).as_posix()), page.parent
    if folder == root:
        raise BoardError(_OWN_FOLDER)
    files: dict[str, bytes] = {}
    used, online, storing = 0, False, False
    try:
        listed = _sample_files(folder)
    except OSError:
        raise _Busy("The sample's folder can't be read, or changed while it was read. Try again.") from None
    for name in listed:
        try:
            path, _info, payload, large = _read_plain(
                org, root, folder.relative_to(root) / name, MAX_SAMPLE_BYTES - used)
        except BoardError as exc:
            raise type(exc)(f"{name}: {exc}") from None
        if not path.is_relative_to(folder):
            raise BoardError(f"{name}: this file is outside the sample's folder.")
        if large:
            raise BoardError(f"A sample can have at most {MAX_SAMPLE_BYTES // 1024 ** 2} MB, "
                             "counting everything in its folder.")
        name = _sample_name(path.relative_to(folder).as_posix())  # What was opened decides, not what was listed.
        if name in files:
            raise _Busy("The sample's folder changed while it was read. Try again.")
        texts = _sample_texts(payload)
        if any(map(_has_secret, texts)):
            raise BoardError(f"{name}: this file seems to contain a private key, an access key or a password. "
                             "Remove it first.")
        if PurePosixPath(name).name.lower() == "tokens.json" and any(map(_has_login, texts)):
            raise BoardError(f"{name}: this file seems to contain sign-in keys. Move it out of the folder, "
                             "or rename it if it has none.")
        if (kind := PurePosixPath(name).suffix[1:].lower()) in _PAGES | {"css", "js", "mjs"}:
            # Only for a note, so the start of a very large file is enough.
            online = online or _is_online(texts[-1][:_ONLINE_CHARS])
            storing = storing or kind != "css" and bool(_STORAGE.search(texts[-1]))
        files[name], used = payload, used + len(payload)
    if page.name not in files:
        raise _Busy("The sample's folder changed while it was read. Try again.")
    names = sorted(files)
    header = json.dumps({"entry": page.name, "files": [[name, len(files[name])] for name in names]},
                        separators=(",", ":")).encode() + b"\n"
    if len(header) > MAX_SAMPLE_HEADER:
        raise BoardError("The names of the sample's files are too long. Use shorter names.")
    content = b"".join((b"RRSAMPLE1\n", header, *(files[name] for name in names)))
    sha = hashlib.sha256(content).hexdigest()
    return _Media(_item_id(root, title), title, "sample", sha, "sample", len(content), info.st_mtime_ns, None, None,
                  {f"{sha}.sample": content}, " ".join([_IS_ONLINE] * online + [_IS_STORING] * storing) or None)


def _item_id(root: Path, name: str) -> str:
    return _id("v-", f"{os.path.normcase(root)}\0{name}")


# The saved copies


def _load(org: OrgPaths) -> dict:
    try:
        path = _board_path(org.data_dir, "index.json", PREVIEWS)
        if not os.path.lexists(path):
            return empty_previews()
        return parse_previews(_read_snapshot(path)[1])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        # Starting over would delete every copy, so that is left to the owner.
        raise BoardError(_UNREADABLE) from None


def _write(org: OrgPaths, index: dict) -> None:
    marks = _load_marks(org)
    current = _same_index(marks, index)
    index.update(revision=index["revision"] + 1, previous=index["id"], id=uuid.uuid4().hex)
    _save_text(_board_path(org.data_dir, "index.json", PREVIEWS), json.dumps(index, separators=(",", ":")))
    if current and marks["logs"]:
        _save_marks(org, {**marks, "revision": index["revision"], "id": index["id"]})


@contextmanager
def _lock(org: OrgPaths, seconds: float | None = None):
    _board_path(org.data_dir, "index.json", PREVIEWS)
    with _waiting(lambda: _session_lock(org.data_dir.absolute() / PREVIEWS / ".lock"), seconds):
        yield


@contextmanager
def _locked(org: OrgPaths, seconds: float | None = None):
    with _lock(org, seconds):
        yield _load(org)


def _sizes(folder: Path) -> dict[str, int]:
    with os.scandir(folder) as entries:
        return {entry.name: entry.stat(follow_symlinks=False).st_size
                for entry in entries if entry.is_file(follow_symlinks=False)}


def _make_room(index: dict, disk: dict[str, int], new: dict, keep: set[str], need: int, shared: bool) -> list | None:
    """The copies to give up so that the new files fit, least important first. None if they never will."""
    stored = [(item, version) for item in index["items"] for version in item["versions"] if version["stored"]]
    uses = Counter(name for _item, version in stored for name in media_names(version))
    used = sum(size for name, size in disk.items() if name in uses or name in keep or not _OWN_FILE.fullmatch(name))
    victims = []
    for item, version in sorted(stored, key=lambda pair: (pair[0]["source"] == "shared", _age(pair[1]))):
        if used + need <= MAX_BYTES:
            break
        if item["pinned"] or version["sha"] == new["sha"]:
            continue
        # A picked up file only replaces older ones like it.
        if not shared and (item["source"] == "shared" or _age(version) >= _age(new)):
            continue
        victims.append((item, version))
        for name in media_names(version):
            uses[name] -= 1
            if not uses[name] and name not in keep:
                used -= disk.get(name, 0)
    return victims if used + need <= MAX_BYTES else None


def _age(version: dict) -> tuple:
    return version["at"], version["mtime"]


def _commit(org: OrgPaths, index: dict, new: dict | None = None, files: dict[str, bytes] | None = None,
            shared: bool = True) -> None:
    """Save the index and make the media folder match it, adding one version's files if they fit.

    Room is made on disk before anything is written, so the limit holds at every moment. The index
    never promises a file before it is there. After a crash, copies that are there are used again,
    a file that was about to be saved counts as missing, and anything else is removed.
    """
    files = files or {}
    folder = _board_path(org.data_dir, "media", PREVIEWS)
    if files or os.path.lexists(folder):
        folder.mkdir(exist_ok=True)
        _stat(folder, directory=True)
        disk = _sizes(folder)
    else:
        disk = {}
    for item in index["items"]:
        for version in item["versions"]:
            there = disk.get(f"{version['sha']}.{version['ext']}") == version["size"] and version["reason"] != "too_large"
            if there or version["stored"]:
                version.update(stored=there, reason=None if there else "missing")
            version["thumb"] = there and f"{version['sha']}.thumb.webp" in disk
    missing = {name: content for name, content in files.items()
               if disk.get(name) != len(content) and not (name.endswith(".thumb.webp") and name in disk)}
    need, victims, keep = sum(map(len, missing.values())), [], set()
    if missing:
        keep = {f"{new['sha']}.{new['ext']}", f"{new['sha']}.thumb.webp"}
        victims = _make_room(index, disk, new, keep, need, shared)
        if victims is None:
            keep = set()
        else:
            freed = sum(disk.get(name, 0) for _item, version in victims for name in media_names(version))
            if shutil.disk_usage(folder).free + freed < need:
                victims, missing = [], {}  # Giving up other copies would not help.
        if not new["stored"]:
            new["reason"] = "no_space" if victims is None else "missing"
    for item, version in victims or ():
        if version is item["versions"][-1]:
            version.update(stored=False, thumb=False, reason="no_space")
        else:
            item["versions"].remove(version)
    wanted = {name for item in index["items"] for version in item["versions"] for name in media_names(version)}
    stale = [name for name in disk.keys() - wanted - keep if _OWN_FILE.fullmatch(name)]
    if stale:
        _write(org, index)
        for name in stale:
            try:
                (folder / name).unlink()
            except OSError:
                pass  # Still open somewhere. It keeps counting until it can be removed.
    if missing and victims is not None and sum(_sizes(folder).values()) + need <= MAX_BYTES:
        try:
            for name, content in missing.items():
                _atomic_write_bytes(folder / name, content)
            new.update(stored=True, thumb=any(name.endswith(".thumb.webp") for name in files.keys() | disk.keys() & keep),
                       reason=None)
        except OSError:  # The disk is full, for example. Later attempts can still save it.
            for name in missing.keys() - wanted:
                (folder / name).unlink(missing_ok=True)
    _write(org, index)


def _put(org: OrgPaths, index: dict, media: _Media, *, session: str, run: str | None, at: str,
         shared: bool = False, title: str | None = None) -> tuple[dict, bool] | None:
    """Record a file under the lock. Returns its item and whether this added a version."""
    if (removed := f"{media.id}:{media.sha}") in index["removed"]:
        if not shared:
            return None
        index["removed"].remove(removed)
    items = index["items"]
    item = next((item for item in items if item["id"] == media.id), None)
    if item is None:
        item = {"id": media.id, "session": session, "run": run, "source": "auto", "name": media.name, "title": None,
                "kind": media.kind, "pinned": False, "versions": []}
        items.append(item)
    if shared:
        item["source"], item["title"] = "shared", title or item["title"]
    versions = item["versions"]
    latest = versions[-1] if versions else None
    version = next((version for version in versions if version["sha"] == media.sha), None)
    added = version is None
    if added:
        version = {"sha": media.sha, "ext": media.ext, "size": media.size, "width": media.width, "height": media.height,
                   "at": at, "thumb": False, "stored": False, "reason": "no_space" if media.files else "too_large",
                   "session": session, "run": run, "also": [],
                   "mtime": media.mtime}
    elif version is not latest or shared:
        # The same content again. It stays one version, which every session that brought it keeps showing.
        version["also"] = [sid for sid in dict.fromkeys((*version["also"], version["session"])) if sid != session][-20:]
        version.update(at=at, session=session, run=run)
    if latest and version is not latest:
        version["at"] = max(at, latest["at"])
    version["mtime"] = media.mtime
    item["session"], item["run"] = version["session"], version["run"]
    kept = [old for old in versions if old is not version and (old["stored"] or old["reason"] != "no_space")]
    item["versions"] = [*kept, version][-VERSIONS_PER_ITEM:]
    while len(items) > MAX_ITEMS:
        oldest = min((old for old in items if old is not item and not old["pinned"]),
                     key=lambda old: (old["source"] == "shared", _age(old["versions"][-1])), default=None)
        if not shared and (oldest is None or oldest["source"] == "shared" or _age(oldest["versions"][-1]) >= _age(version)):
            return None
        if oldest is None:
            raise BoardError("Every place is taken by a pinned item. Unpin or remove something on the Projects page.")
        items.remove(oldest)
    _commit(org, index, version, media.files, shared)
    return item, added


# Sessions


def _compared(folders: list[Path], org: OrgPaths) -> set[str]:
    """Sessions and runs of managed work, which the board leaves out because they can be blind comparisons."""
    found: set[str] = set()
    for data in folders:
        if os.path.lexists(data / STORE_FILENAME):
            found |= _store_facts(data / STORE_FILENAME, org.org_id)["compatibility"]
    return found


def _session(org: OrgPaths, data: Path, session: str) -> dict | None:
    """A session's record if it belongs to this organization."""
    path = data / "role-sessions" / f"{_safe_session_filename(session)}.json"
    if not os.path.lexists(path) or path.parent.resolve() != data.resolve() / "role-sessions":
        return None
    snapshot = _read_snapshot(path)
    state = json.loads(snapshot[1].decode("utf-8-sig")) if snapshot else None
    if not isinstance(state, dict) or state.get("org_id", "default") != org.org_id:
        return None
    sid = _raw(state.get("session_id"))
    return state if sid and _safe_session_filename(sid) == path.stem else None


def _hidden(state: dict, compared: set[str]) -> bool:
    return bool(state.get("experiment_id")) or not compared.isdisjoint(
        value for value in (state["session_id"], state.get("workflow_run_id")) if isinstance(value, str))


def find_session(org: OrgPaths, session: str) -> tuple[Path, dict, bool]:
    """Return a session's data folder and record, and whether the board leaves it out."""
    folders = sorted({org.data_dir, *Board(org).data_dirs()}, key=lambda data: (data != org.data_dir, str(data)))
    try:
        found = next(((data, state) for data in folders if (state := _session(org, data, session))), None)
        compared = _compared(folders, org)
    except Exception:
        raise BoardError("The session's record can't be read right now. Try again.") from None
    if found is None:
        raise BoardError("No session with that ID was found in this organization.")
    return *found, _hidden(found[1], compared)


def share(org: OrgPaths, session: str, file: str, caption: str = "") -> dict:
    """Show one file on the Projects page for a session."""
    _data, state, hidden = find_session(org, session)
    if hidden:
        raise BoardError("Sessions of experiments and managed runs can't share files.")
    accept = _accept_sample if PurePosixPath(file).suffix[1:].lower() in _PAGES else _accept
    media = accept(org, _project_root(org, state), file)
    with _locked(org) as index:
        item, _added = _put(org, index, media, session=state["session_id"], run=_raw(state.get("workflow_run_id")),
                            at=_time(time.time()), shared=True, title=_text(caption, 300) or None)
    version = item["versions"][-1]
    reply = {"ok": True, "id": item["id"], "name": item["name"], "title": item["title"], "kind": item["kind"],
             "version": len(item["versions"]), "stored": version["stored"], "thumbnail": version["thumb"]}
    no_pillow = media.kind == "image" and version["stored"] and not version["thumb"] and not _pillow()
    if notes := [note for note in (media.note, _REASONS.get(version["reason"]), no_pillow and _NO_PILLOW,
                                 _checkout_note(org)) if note]:
        reply["note"] = " ".join(notes)
    return reply


def _checkout_note(org: OrgPaths) -> str | None:
    """Each checkout keeps its own previews, so a share can end up where no dashboard looks."""
    if records_home(org.code_root):
        return None  # Every checkout that uses this records folder shows it.
    inside = org.data_dir.relative_to(org.code_root) / PREVIEWS / "index.json"

    def has_previews(root: Path) -> bool:
        try:
            home = records_home(root)
        except RecordsLocationError:
            return False
        if home is None:
            return (root / inside).is_file()
        return ((home if org.org_id != "default" else home / "default") / inside).is_file()

    if not (org.code_root / ".git").is_file() and not any(
            has_previews(root) for root in discover_worktree_roots(org.code_root) if root != org.code_root):
        return None
    return (f"This shows only in a dashboard that runs from this checkout ({org.code_root.name}). "
            "If yours runs from another one, share the file again with --repo set to that checkout.")


# Automatic pickup


def _in_folder(name: str, folder: str) -> bool:
    return name.casefold().startswith(folder.casefold() + "/")


def _load_marks(org: OrgPaths) -> dict:
    """How far each run log was read, and how often decoding an image began without ending. Losing this only costs a second look."""
    try:
        marks = json.loads(_read_snapshot(_board_path(org.data_dir, "pickup.json", PREVIEWS))[1])
        if type(marks["revision"]) is int and isinstance(marks["logs"], dict) and isinstance(marks["trying"], dict)\
                and isinstance(marks["id"], str):
            return marks
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        pass
    return {"revision": 0, "id": "", "logs": {}, "trying": {}}


def _save_marks(org: OrgPaths, marks: dict) -> None:
    _save_text(_board_path(org.data_dir, "pickup.json", PREVIEWS), json.dumps(marks, separators=(",", ":")))


def _same_index(marks: dict, index: dict) -> bool:
    """Whether the marks belong to this index, or to the one before it if a crash kept them from following.

    An older index that was put back may lack what they passed.
    """
    return marks["id"] in (index["id"], index["previous"]) and marks["revision"] <= index["revision"]


class Pickup:
    """Finds images and video that recorded turns changed, a few seconds of work at a time.

    How far each run log was read is saved once everything found there is dealt with. After a
    crash the same lines are read again, which adds nothing twice.
    """

    def __init__(self, org: OrgPaths):
        self.org, self.board = org, Board(org)
        # Each entry starts with how often it was tried.
        self.turns: deque[tuple] = deque()
        self.files: deque[tuple] = deque()
        self.later: list[tuple[deque, tuple]] = []
        self.seen: set[str] = set()
        self.marks: dict[str, dict] = {}
        self.more: dict[str, int] = {}
        self.compared: set[str] | None = None
        self.unfinished = False

    def run(self) -> dict:
        deadline = time.monotonic() + _BUDGET_SECONDS
        index, added = _load(self.org), 0
        if not (self.turns or self.files):
            self._read(index)
            for queue, entry in self.later:
                queue.append(entry)
            self.later = []
        if self.turns and self.compared is None:
            self.compared = _compared(self.board.data_dirs(), self.org)
        while queue := self.files or self.turns:
            if time.monotonic() >= deadline:
                return {"more": True, "added": added}
            tries, *entry = queue.popleft()
            try:
                if queue is self.files:
                    added += self._take(*entry)
                else:
                    self._choose(index, *entry)
            except (OSError, ValueError, RecursionError) as exc:
                # A refusal is final. Anything else, such as a locked file, may pass.
                if (not isinstance(exc, BoardError) or isinstance(exc, _Busy)) and tries + 1 < _TRIES:
                    self.later.append((queue, (tries + 1, *entry)))
        if self.marks and not self.later:
            with _locked(self.org, _PICKUP_LOCK_SECONDS) as index:
                more = {session: max(count, index["more"].get(session, 0)) for session, count in self.more.items()}
                if not more.items() <= index["more"].items():
                    kept = {session: count for session, count in index["more"].items() if session not in more}
                    index["more"] = dict([*kept.items(), *more.items()][-_REMEMBERED:])
                    _write(self.org, index)
                known = {self._log_key(data) for data in self.board.data_dirs()}
                marks = _load_marks(self.org)
                logs = {**(marks["logs"] if _same_index(marks, index) else {}), **self.marks}
                # The index comes first, so the marks never run ahead of it in a crash.
                marks.update(revision=index["revision"], id=index["id"],
                             logs={key: mark for key, mark in logs.items() if key in known})
                _save_marks(self.org, marks)
            self.marks, self.more = {}, {}
        return {"more": self.unfinished and not self.later, "added": added}

    @staticmethod
    def _log_key(data: Path) -> str:
        return _id("l-", os.path.normcase(data.resolve()))

    def _read(self, index: dict) -> None:
        """Queue the turns in new complete lines, newest first."""
        self.seen, self.compared, self.unfinished = set(), None, False
        marks = _load_marks(self.org)
        # What was read while a busy file waits is not saved yet.
        logs = {**(marks["logs"] if _same_index(marks, index) else {}), **self.marks}
        found = []
        for data in self.board.data_dirs():
            path, key = data / "role-runs.jsonl", self._log_key(data)
            try:
                _stat(path)
                with open(_open_plain(path), "rb") as log:
                    lines = self._new_lines(log, key, logs.get(key))
            except (OSError, ValueError):
                continue
            for line in lines:
                if turn := self._turn(data, line):
                    found.append(turn)
        self.turns.extend((0, *turn) for turn in sorted(found, key=lambda turn: turn[0], reverse=True))

    def _new_lines(self, log, key: str, mark: object) -> list[bytes]:
        info = os.fstat(log.fileno())
        identity = f"{info.st_dev}:{info.st_ino}"

        def ending(offset: int) -> str:
            log.seek(max(0, offset - 64))
            return hashlib.sha256(log.read(min(offset, 64))).hexdigest()[:16]

        offset = mark.get("offset") if isinstance(mark, dict) and mark.get("log") == identity else None
        # A log that was cut short or rewritten is read like a new one.
        follow = type(offset) is int and 0 <= offset <= info.st_size and mark.get("ending") == ending(offset)
        start = offset if follow else max(0, info.st_size - _LOG_CHUNK)
        log.seek(start)
        chunk = log.read(_LOG_CHUNK)
        end = chunk.rfind(b"\n") + 1  # A half-written last line waits.
        if not end:
            if len(chunk) < _LOG_CHUNK:
                return []
            end = len(chunk)  # No turn is this long.
        self.marks[key] = {"log": identity, "offset": start + end, "ending": ending(start + end)}
        if follow:
            self.unfinished = self.unfinished or len(chunk) == _LOG_CHUNK
            return chunk[:end].split(b"\n")
        return chunk[:end].split(b"\n")[-FIRST_LINES - 1:]

    def _turn(self, data: Path, line: bytes) -> tuple | None:
        if b'"git_check"' not in line:
            return None
        try:
            row = json.loads(line)
            if row.get("org_id", "default") != self.org.org_id or row.get("experiment_id"):
                return None
            session = re.fullmatch(r"run-(.+)-\d+", row["id"])[1]
            # Git showed that others made these changes.
            others = {name for names in (row["git_check"].get("external") or {}).values() for name in names}
            names = [name for name in row["git_check"]["changed"]
                     if isinstance(name, str) and name not in others and name.rpartition(".")[2].lower() in _KINDS]
            at = _time(row["timestamp"])
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return None
        return (at, data, session, names[:_PATHS_PER_TURN]) if at and names else None

    def _choose(self, index: dict, at: str, data: Path, session: str, names: list[str]) -> None:
        """Queue a turn's newest files that people may want to see."""
        state = _session(self.org, data, session)
        if state is None or _hidden(state, self.compared):
            return
        root = _project_root(self.org, state)
        excluded = index["settings"]["excluded_folders"]
        latest = datetime.fromisoformat(at).timestamp() + _NEWER_SECONDS
        plain = {root: True}

        def is_plain(folder: Path) -> bool:
            if folder not in plain:
                plain[folder] = is_plain(folder.parent) and not _is_link(folder)
            return plain[folder]

        found = []
        for name in names:
            folders = name.casefold().split("/")[:-1]
            item = _item_id(root, name)
            if item in self.seen or any(folder in _NOISE or folder.startswith(".") for folder in folders) or any(
                    _in_folder(name, folder) for folder in excluded):
                continue
            self.seen.add(item)
            try:
                path = root / _relative(root, name)
                if not is_plain(path.parent):
                    continue
                info = path.lstat()
            except (OSError, BoardError):
                continue
            # A much newer file belongs to a later turn.
            if stat.S_ISREG(info.st_mode) and info.st_mtime <= latest:
                found.append((info.st_mtime_ns, info.st_size, item, name))
        found.sort(reverse=True)
        if len(found) > FILES_PER_TURN:
            self.more[state["session_id"]] = max(self.more.get(state["session_id"], 0), len(found) - FILES_PER_TURN)
        known = {item["id"]: item["versions"][-1] for item in index["items"]}
        for mtime, size, item, name in found[:FILES_PER_TURN]:
            version = known.get(item)
            # Turns keep listing files that are not committed yet.
            if not version or (version["mtime"], version["size"]) != (mtime, size) or version["reason"] == "missing":
                # A busy file is already waiting. Turns that list it again must not start its tries over.
                if any(queue is self.files and entry[1] == item for queue, entry in self.later):
                    continue
                self.files.append((0, item, root, name, state["session_id"],
                                   _raw(state.get("workflow_run_id")), at))

    def _trying(self, sha: str, now: bool) -> int:
        """Note that an image is being decoded, or no longer is. Returns how many notes there were."""
        with _lock(self.org, _PICKUP_LOCK_SECONDS):
            marks = _load_marks(self.org)
            before = marks["trying"].pop(sha, 0)
            if now:
                marks["trying"] = dict([*marks["trying"].items(), (sha, before + 1)][-_REMEMBERED:])
            _save_marks(self.org, marks)
        return before

    def _look(self, ext: str, payload: bytes) -> tuple[int | None, int | None, bytes | None]:
        """Decode an image unless that already stopped the whole process twice, which leaves the notes behind.

        Notes that prevented decoding stay, so a later turn can't bring the image back.
        """
        sha = hashlib.sha256(payload).hexdigest()
        before = self._trying(sha, True)
        try:
            return _picture(ext, payload, before < 2)
        finally:
            if before < 2:
                self._trying(sha, False)

    def _take(self, _item: str, root: Path, name: str, session: str, run: str | None, at: str) -> bool:
        media = _accept(self.org, root, name, self._look)
        with _locked(self.org, _PICKUP_LOCK_SECONDS) as index:
            if any(_in_folder(media.name, folder) for folder in index["settings"]["excluded_folders"]):
                return False
            placed = _put(self.org, index, media, session=session, run=run, at=at)
        if placed and placed[0]["versions"][-1]["reason"] == "missing":
            raise _Busy(_REASONS["missing"])
        return bool(placed and placed[1])


# The owner's choices


_ACTIONS = {"pin": {"id", "pinned"}, "remove": {"id"}, "exclude": {"folder", "excluded"}}


def save(org: OrgPaths, request: object) -> dict:
    action = request.get("action") if isinstance(request, dict) else None
    if not isinstance(action, str) or action not in _ACTIONS or request.keys() != _ACTIONS[action] | {"action"}:
        raise BoardError("Invalid previews request.")
    if any(type(request[key]) is not bool for key in ("pinned", "excluded") if key in request):
        raise BoardError("Invalid previews request.")
    with _locked(org) as index:
        excluded = index["settings"]["excluded_folders"]
        if action == "exclude":
            folder = request["folder"]
            if (not isinstance(folder, str) or not 0 < len(folder) <= 1024 or _private(folder) or "\\" in folder
                    or any(part in ("", ".", "..") for part in folder.split("/"))
                    or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in folder)):
                raise BoardError("Choose a folder inside the project.")
            excluded[:] = [old for old in excluded if old.casefold() != folder.casefold()] + [folder] * request["excluded"]
            _write(org, index)
        else:
            item = next((item for item in index["items"] if item["id"] == request["id"]), None)
            if item is None:
                raise BoardError("That file is no longer listed. Refresh and try again.")
            if action == "pin":
                item["pinned"] = request["pinned"]
                _write(org, index)
            else:
                index["items"].remove(item)
                shas = [f"{item['id']}:{version['sha']}" for version in item["versions"]]
                index["removed"] = list(dict.fromkeys((*index["removed"], *shas)))[-_REMEMBERED:]
                _commit(org, index)
    return {"ok": True, "excluded_folders": excluded}


# Processes


def _answer(root: Path, pickups: dict[str, Pickup], request: object) -> dict:
    if not isinstance(request, dict) or not isinstance(request.get("org"), str):
        raise ValueError("Invalid request")
    org = resolve_org(root, request["org"])
    if request.get("kind") == "save" and request.keys() == {"kind", "org", "request"}:
        try:
            return save(org, request["request"])
        except BoardError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception:
            return {"ok": False, "error": "Could not save this change. Try again."}
    if request.get("kind") != "pickup" or request.keys() != {"kind", "org"}:
        raise ValueError("Invalid request")
    pickup = pickups.get(org.org_id)
    if pickup is None or pickup.org != org:
        pickup = pickups[org.org_id] = Pickup(org)
    return pickup.run()


def _resolve(repo: Path | None, requested: str | None) -> OrgPaths:
    """The organization that session_hook uses for the same --org, --repo and current folder."""
    from .session_hook import STUDIO_TEMPLATE, _session_route

    host = root = find_code_root()
    route = _session_route(host, repo, requested or os.environ.get("RR_ORG"))
    if route is not None:
        if any(value is not None and value != route.org_id for value in (requested, os.environ.get("RR_ORG"))):
            raise ValueError("Requested organization conflicts with the directory assignment")
        return resolve_org(root, route.org_id)
    selected = select_org(requested, pointer=Path.home() / ".reality-rode" / "active-org")
    if repo and (repo / "packages" / "pipeline" / "src" / "pipeline").is_dir():
        root = repo
    if selected != "default" and root != host and (orgs_root(host) / selected).exists():
        template = resolve_org(host, selected).manifest.template
        if template and template.id == STUDIO_TEMPLATE:
            root = host
    return resolve_org(root, selected)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.showcase",
                                     description="Show images, video and HTML samples on the dashboard's Projects page.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("add", "list", "serve"):
        command = commands.add_parser(name)
        command.add_argument("--repo", type=Path)
        if name != "serve":
            command.add_argument("--org")
            command.add_argument("--session", required=name == "add")
        if name == "add":
            command.add_argument("--file", required=True, help="Path inside the session's project, absolute or relative to it. "
                                      "An HTML file is shared with everything in its folder")
            command.add_argument("--caption", default="", help="One plain sentence about what it shows")
    args = parser.parse_args(argv)
    if args.command == "serve":
        serve(args.repo.resolve() if args.repo else find_code_root(), sys.stdin.buffer, sys.stdout.buffer, _answer)
        return 0
    try:
        org = _resolve(args.repo, args.org)
        if args.command == "add":
            reply = share(org, args.session, args.file, args.caption)
        else:
            index = _load(org)
            reply = {"ok": True, "previews": [
                {**{key: item[key] for key in ("id", "session", "source", "name", "title", "kind", "pinned")},
                 "versions": [{key: version[key] for key in ("sha", "at", "size", "stored", "reason")}
                              for version in item["versions"]]}
                for item in index["items"] if args.session in (None, *(
                    sid for version in item["versions"] for sid in (version["session"], *version["also"])))
            ], "excluded_folders": index["settings"]["excluded_folders"]}
    except ValueError as exc:
        reply = {"ok": False, "error": str(exc)}
    except Exception as exc:
        reply = {"ok": False, "error": getattr(exc, "strerror", None) or "The previews could not be saved. Try again."}
    print(json.dumps(reply))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
