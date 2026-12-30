"""Build and check the supervised Studio Dash Win64 playtest locally."""

import ctypes
from ctypes import wintypes
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import stat
import struct
import subprocess
import time
import uuid
import zlib


EDITOR_VERSION = "6000.4.11f1"
_PROJECT = "examples/studio-dash"
_TRIAL = Path("Assets/Resources/Trial.json")
_REPORT_LIMIT = 256 * 1024
_ENV_KEYS = {
    "ALLUSERSPROFILE", "APPDATA", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "PUBLIC", "SYSTEMDRIVE", "SYSTEMROOT", "USERPROFILE", "WINDIR",
}
_TRIALS = {(30, "gap"), (30, "wall"), (60, "gap"), (60, "wall")}
_FRAME_FIELDS = {"frame", "held", "paused", "started", "x", "ready", "cue"}


def verify_replay(report: object, run_id: str, revision: str) -> None:
    """Check freshness, completeness, and every frame against the trial contract."""
    _verify_trials(report, run_id, revision, inverted=False)


def _verify_trials(report: object, run_id: str, revision: str, *, inverted: bool) -> None:
    if not _identifier(run_id, 32) or not _identifier(revision, 40):
        raise ValueError("Invalid expected run ID or commit revision")
    if type(report) is not dict or report.keys() != {"schema", "run_id", "revision", "trials"}:
        raise ValueError("Invalid replay fields")
    if type(report["schema"]) is not int or report["schema"] != 1:
        raise ValueError("Unsupported replay schema")
    if report["run_id"] != run_id or report["revision"] != revision:
        raise ValueError("Replay belongs to another run or revision")
    trials = report["trials"]
    if type(trials) is not list or len(trials) != len(_TRIALS):
        raise ValueError("Expected four replay trials")

    remaining = _TRIALS.copy()
    for trial in trials:
        if type(trial) is not dict or trial.keys() != {"fps", "lane", "frames"}:
            raise ValueError("Invalid replay trial fields")
        fps, lane = trial["fps"], trial["lane"]
        if type(fps) is not int or type(lane) is not str or (fps, lane) not in remaining:
            raise ValueError("Unexpected or duplicate replay trial")
        remaining.remove((fps, lane))
        frames = trial["frames"]
        if type(frames) is not list or len(frames) != 2 * fps:
            raise ValueError(f"Incomplete {fps} fps {lane} trial")
        for index, frame in enumerate(frames):
            _verify_frame(frame, index, fps, lane, inverted)


def run_unity(
    repo: Path, revision: str, editor: Path, output: Path, *, timeout: float = 600, rehearse: bool = False,
) -> dict:
    """Run an operator-trusted committed project in a fresh private directory.

    With rehearse=True, open two graphical players after the headless proof.
    Keep their private control key and measurements out of the technical result.
    """
    if not _identifier(revision, 40):
        raise ValueError("Revision must be the full lowercase Git commit SHA")
    if type(timeout) not in (int, float) or not 0 < timeout < math.inf:
        raise ValueError("Timeout must be positive and finite")
    deadline = time.monotonic() + timeout
    repo = Path(os.path.abspath(repo))
    editor = Path(os.path.abspath(editor))
    output = Path(os.path.abspath(output))
    _plain_path(repo, directory=True)
    _plain_path(editor, directory=False)
    _plain_path(output.parent, directory=True)
    repo = repo.resolve(strict=True)
    output = output.parent.resolve(strict=True) / output.name
    if output.is_relative_to(repo) or os.path.lexists(output):
        raise ValueError("Output must be a new directory outside the checkout")
    _safe_component(output.name)
    product_version = _editor_product_version(editor)
    if not re.fullmatch(re.escape(EDITOR_VERSION) + r"(?:_[0-9a-f]{12})?", product_version):
        raise ValueError(f"Expected Unity editor {EDITOR_VERSION}")

    git = shutil.which("git")
    if git is None:
        raise RuntimeError("Git executable is required")
    git_prefix = [str(Path(git).resolve()), "--no-replace-objects", "--no-optional-locks",
                  "-c", "core.fsmonitor=false"]
    git_env = _local_env(repo)
    git_env["GIT_TERMINAL_PROMPT"] = "0"

    def git_read(*args: str) -> bytes:
        return _run(git_prefix + list(args), repo, git_env, deadline, "Git", capture=True)

    if git_read("rev-parse", "--show-prefix").strip():
        raise ValueError("Repository path must be the root of a Git checkout")
    if git_read("rev-parse", "--verify", "HEAD").strip() != revision.encode("ascii"):
        raise ValueError("Revision must match the checkout HEAD")
    if git_read("status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("Unity build requires a clean Git checkout")
    entries = _tracked_files(git_read("ls-tree", "-r", "-z", "--full-tree", revision, "--", _PROJECT))
    for relative in entries:
        _plain_path(repo / _PROJECT / relative, directory=False)
    version_path = Path("ProjectSettings/ProjectVersion.txt")
    try:
        version_blob = entries[version_path]
    except KeyError as exc:
        raise ValueError("Committed Unity project version is missing") from exc
    version_file = git_read("cat-file", "blob", version_blob).decode("utf-8-sig")
    versions = [line for line in version_file.splitlines() if line.startswith("m_EditorVersion:")]
    if versions != [f"m_EditorVersion: {EDITOR_VERSION}"]:
        raise ValueError(f"Expected committed Unity project version {EDITOR_VERSION}")

    output.mkdir(mode=0o700)
    project = output / "project"
    project.mkdir()
    for relative, oid in entries.items():
        destination = project / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(git_read("cat-file", "blob", oid))

    run_id = uuid.uuid4().hex
    trial_path = project / _TRIAL
    trial_path.parent.mkdir(parents=True, exist_ok=True)
    with trial_path.open("x", encoding="utf-8") as stream:
        json.dump({"run_id": run_id, "revision": revision}, stream)

    player_dir = output / "player"
    player_dir.mkdir()
    player = player_dir / "StudioDash.exe"
    replay = output / "replay.json"
    temp_dir = output / "temp"
    temp_dir.mkdir()
    env = _local_env(temp_dir)
    _run(
        [str(editor), "-batchmode", "-nographics", "-quit", "-buildTarget", "Win64",
         "-projectPath", str(project), "-executeMethod", "StudioDashBuilder.Build",
         "-rrBuildPath", str(player), "-logFile", str(output / "build.log")],
        output, env, deadline, "Unity build",
    )
    _plain_path(player, directory=False)
    if os.path.lexists(replay):
        raise ValueError("Replay path already exists before player launch")
    build_digest = _tree_digest(player_dir)
    _run(
        [str(player), "-batchmode", "-nographics", "-rrReport", str(replay),
         "-logFile", str(output / "player.log")],
        output, env, deadline, "Unity player",
    )
    if _tree_digest(player_dir) != build_digest:
        raise ValueError("Built player files changed during the replay")
    _plain_path(replay, directory=False)
    with replay.open("rb") as stream:
        raw_report = stream.read(_REPORT_LIMIT + 1)
    if len(raw_report) > _REPORT_LIMIT:
        raise ValueError("Replay report exceeds the size limit")
    try:
        report = json.loads(raw_report.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Malformed replay report") from exc
    verify_replay(report, run_id, revision)

    result = {
        "schema": 1, "run_id": run_id, "revision": revision, "editor_version": EDITOR_VERSION,
        "platform": "Win64", "build_sha256": build_digest,
        "report_sha256": hashlib.sha256(raw_report).hexdigest(), "report": report,
    }
    with (output / "result.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    if rehearse:
        _rehearse(output, result, env, deadline)
    return result


_HARDWARE = {"cpu", "gpu", "api", "os", "quality", "width", "height"}
_WIDTH, _HEIGHT = 1100, 700


def _read_private(path: Path, limit: int) -> bytes:
    _plain_path(path, directory=False)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Rehearsal file exceeds the size limit")
    return data


def _check_control(data: dict, result: dict, inverted: bool) -> list[dict]:
    fields = _HARDWARE | {"run_id", "revision", "inverted", "trials", "timing"}
    if type(data) is not dict or data.keys() != fields or data["inverted"] is not inverted:
        raise ValueError("Unexpected rehearsal fields or control")
    if any(
        type(data[key]) is not str or data[key].strip().lower() in {"", "null", "n/a"}
        for key in _HARDWARE - {"width", "height"}
    ) or (data["width"], data["height"]) != (_WIDTH, _HEIGHT):
        raise ValueError("Missing graphics or unexpected rehearsal environment")

    report = dict(schema=1, run_id=data["run_id"], revision=data["revision"], trials=data["trials"])
    # Check all frames against the specified fault before testing the normal gate.
    _verify_trials(report, result["run_id"], result["revision"], inverted=inverted)
    # The fixture emits timing rows in rate-then-lane order, unlike a headless
    # replay, which allows arbitrary order. Do not relabel intervals on a swap.
    if [(t["fps"], t["lane"]) for t in data["trials"]] != sorted(_TRIALS):
        raise ValueError("Unexpected rehearsal trial order")
    if inverted:
        try:
            verify_replay(report, result["run_id"], result["revision"])
        except ValueError:
            pass
        else:
            raise ValueError("Broken cue passed replay verification")

    timing = data["timing"]
    if type(timing) is not list or len(timing) != len(data["trials"]):
        raise ValueError("Missing timing trials")
    summaries = []
    for trial, row in zip(data["trials"], timing):
        if type(row) is not dict or row.keys() != {"fps", "lane", "ms"}:
            raise ValueError("Invalid timing fields")
        if type(row["fps"]) is not int or row["fps"] != trial["fps"] or row["lane"] != trial["lane"]:
            raise ValueError("Timing does not match the replay trial")
        values = row["ms"]
        if type(values) is not list or len(values) != len(trial["frames"]) or any(
            type(ms) not in (int, float) or not 0 < ms < math.inf for ms in values
        ):
            raise ValueError("Missing or invalid frame interval")
        ordered = sorted(values)
        summaries.append(dict(lane=trial["lane"], target_fps=trial["fps"], frames=len(values),
                              p50_ms=ordered[len(values) // 2 - 1], p95_ms=ordered[len(values) * 95 // 100 - 1],
                              worst_ms=ordered[-1]))
    return summaries


def _png(rgb: bytes) -> bytes:
    """Encode only the fixed-size bottom-up RGB buffer, without identifying metadata."""
    stride = 3 * _WIDTH
    if len(rgb) != stride * _HEIGHT:
        raise ValueError("Incomplete rehearsal capture")

    if rgb == rgb[:3] * (_WIDTH * _HEIGHT):
        raise ValueError("Uniform rehearsal capture")

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    rows = b"".join(b"\0" + rgb[i:i + stride] for i in range(len(rgb) - stride, -1, -stride))
    header = struct.pack(">IIBBBBB", _WIDTH, _HEIGHT, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def _rehearse(output: Path, result: dict, env: dict, deadline: float) -> None:
    player = output / "player/StudioDash.exe"
    controls = {}
    captures = {}
    hardware = None
    broken_side = secrets.choice(("left", "right"))
    for side in ("left", "right"):
        inverted = side == broken_side
        folder = output / side
        folder.mkdir()
        path = folder / "rendered.json"
        _run([str(player), "-screen-fullscreen", "0", "-screen-width", str(_WIDTH),
              "-screen-height", str(_HEIGHT), "-rrRehearse", str(path),
              "-logFile", str(folder / "player.log")] + (["-rrInvertCue"] if inverted else []),
             output, env, deadline, "Unity rehearsal")
        if _tree_digest(player.parent) != result["build_sha256"]:
            raise ValueError("Player changed during rehearsal")
        raw = _read_private(path, _REPORT_LIMIT)
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        summary = _check_control(data, result, inverted)
        current = {k: data[k] for k in _HARDWARE}
        if hardware is not None and current != hardware:
            raise ValueError("Rehearsal environments differ")
        hardware = current
        controls[side] = dict(report_sha256=hashlib.sha256(raw).hexdigest(), intervals=summary)
        for frame in (2, 90):
            rgb = _read_private(folder / f"rendered.json.{frame}", 3 * _WIDTH * _HEIGHT)
            captures[f"{side}-{frame}.png"] = _png(rgb)

    if len(set(captures.values())) != len(captures):
        raise ValueError("Repeated rehearsal captures")
    packet = output / "blind"
    packet.mkdir()
    for name, png in captures.items():
        with (packet / name).open("xb") as stream:
            stream.write(png)
    readiness = {k: v for k, v in result.items() if k != "report"}
    readiness.update(hardware=hardware, controls=controls, inverted_side=broken_side,
                     captures={k: hashlib.sha256(v).hexdigest() for k, v in captures.items()},
                     representative_hardware=None, player_observations=None, visual_review=None)
    with (output / "rehearsal.json").open("x", encoding="utf-8") as stream:
        json.dump(readiness, stream, indent=2, allow_nan=False)


def _verify_frame(frame: object, index: int, fps: int, lane: str, inverted: bool) -> None:
    label = f"{fps} fps {lane} frame {index}"
    if type(frame) is not dict or frame.keys() != _FRAME_FIELDS:
        raise ValueError(f"Invalid fields at {label}")
    if type(frame["frame"]) is not int or frame["frame"] != index:
        raise ValueError(f"Unexpected frame number at {label}")

    ready_at = 3 * fps // 2
    ready = ready_at <= index <= ready_at + 2
    expected = {
        "held": index not in (fps // 3, ready_at + 2),
        "paused": fps // 2 <= index < fps,
        "started": index in (0, ready_at + 3),
        "ready": ready,
        "cue": ready != inverted,
    }
    for key, value in expected.items():
        if frame[key] is not value:
            raise ValueError(f"Unexpected {key} at {label}")

    dash_ticks = fps // 5
    first_dash = min(index + 1, dash_ticks)
    second_dash = min(max(0, index - ready_at - 2), dash_ticks)
    position = 15 * (first_dash + second_dash) / fps
    if lane == "wall":
        position = min(position, 1.75)
    measured = frame["x"]
    if type(measured) not in (float, int) or not -1 <= measured <= 7 or not math.isclose(
        measured, position, rel_tol=0, abs_tol=1e-5,
    ):
        raise ValueError(f"Unexpected position at {label}")


def _identifier(value: object, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and re.fullmatch(r"[0-9a-f]+", value) is not None


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return fields


def _safe_component(name: str) -> None:
    device = name.split(".", 1)[0].rstrip().upper()
    if (
        not name or name[-1] in " ." or any(ord(char) < 32 or char in '<>:"/\\|?*' for char in name)
        or device in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
        or re.fullmatch(r"(?:COM|LPT)[1-9¹²³]", device)
    ):
        raise ValueError("Unsafe Windows path component")


def _tracked_files(raw: bytes) -> dict[Path, str]:
    tree = {}
    spellings = {}
    directory_keys = set()
    file_keys = set()
    for record in raw.split(b"\0")[:-1]:
        header, path = record.split(b"\t", 1)
        mode, kind, oid = header.decode("ascii").split()
        if mode not in ("100644", "100755") or kind != "blob" or not _identifier(oid, 40):
            raise ValueError("Unity project must contain only tracked regular files")
        prefix = f"{_PROJECT}/"
        path_text = path.decode("utf-8")
        if not path_text.startswith(prefix):
            raise ValueError("Unexpected committed project path")
        parts = path_text[len(prefix):].split("/")
        for part in parts:
            _safe_component(part)
            if part.casefold() in {".git", ".env"} or part.casefold().startswith(".env."):
                raise ValueError("Forbidden file in committed project")
        relative = PurePosixPath(*parts)
        for entry in reversed(relative.parents[:-1]):
            entry_text = entry.as_posix()
            key = entry_text.casefold()
            if spellings.setdefault(key, entry_text) != entry_text or key in file_keys:
                raise ValueError("Conflicting committed project paths")
            directory_keys.add(key)
        entry_text = relative.as_posix()
        key = entry_text.casefold()
        if key in file_keys or key in directory_keys:
            raise ValueError("Conflicting committed project paths")
        if key == _TRIAL.as_posix().casefold():
            raise ValueError("Committed project cannot supply the generated trial asset")
        file_keys.add(key)
        tree[Path(*parts)] = oid
    return tree


def _plain_info(path: Path, *, directory: bool) -> os.stat_result:
    info = path.lstat()
    attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Link or reparse point in playtest path: {path}")
    regular = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not regular or (not directory and info.st_nlink != 1):
        raise ValueError(f"Expected an unlinked {'directory' if directory else 'regular file'}: {path}")
    return info


def _plain_path(path: Path, *, directory: bool) -> None:
    for parent in reversed(path.parents):
        _plain_info(parent, directory=True)
    _plain_info(path, directory=directory)


def _tree_digest(root: Path) -> str:
    _plain_path(root, directory=True)
    files = []
    pending = [root]
    while pending:
        for path in pending.pop().iterdir():
            _safe_component(path.name)
            if stat.S_ISDIR(path.lstat().st_mode):
                _plain_info(path, directory=True)
                pending.append(path)
            else:
                _plain_info(path, directory=False)
                files.append(path.relative_to(root).as_posix())
    digest = hashlib.sha256()
    for relative in sorted(files):
        name = relative.encode("utf-8")
        digest.update(len(name).to_bytes(8, "big"))
        digest.update(name)
        with (root / relative).open("rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def _local_env(temp: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key.upper() in _ENV_KEYS}
    path = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32") if os.name == "nt" else os.defpath
    return env | {"PATH": path, "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)}


def _run(
    argv: list[str], cwd: Path, env: dict[str, str], deadline: float, label: str, *, capture: bool = False,
) -> bytes:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError(f"{label} timed out")
    try:
        result = subprocess.run(
            argv, cwd=cwd, env=env, timeout=remaining, shell=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{label} timed out") from exc
    if result.returncode:
        raise RuntimeError(f"{label} failed (exit {result.returncode})")
    return result.stdout if capture else b""


def _editor_product_version(editor: Path) -> str:
    if os.name != "nt" or editor.name.casefold() != "unity.exe":
        raise ValueError("Supply a Windows Unity.exe editor")
    version = ctypes.WinDLL("version", use_last_error=True)
    size_of = version.GetFileVersionInfoSizeW
    size_of.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    size_of.restype = wintypes.DWORD
    read = version.GetFileVersionInfoW
    read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID]
    read.restype = wintypes.BOOL
    query = version.VerQueryValueW
    query.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                      ctypes.POINTER(wintypes.UINT)]
    query.restype = wintypes.BOOL

    size = size_of(str(editor), None)
    if not size:
        raise ValueError("Unity editor has no Windows version metadata")
    data = ctypes.create_string_buffer(size)
    if not read(str(editor), 0, size, data):
        raise ValueError("Could not read Unity editor version metadata")
    pointer = ctypes.c_void_p()
    length = wintypes.UINT()
    if query(data, r"\VarFileInfo\Translation", ctypes.byref(pointer), ctypes.byref(length)):
        translations = list((wintypes.WORD * (length.value // 2)).from_address(pointer.value))
        for language, charset in zip(translations[::2], translations[1::2]):
            key = rf"\StringFileInfo\{language:04x}{charset:04x}\ProductVersion"
            if query(data, key, ctypes.byref(pointer), ctypes.byref(length)):
                return ctypes.wstring_at(pointer.value, length.value).rstrip("\0")
    raise ValueError("Unity editor has no ProductVersion metadata")
