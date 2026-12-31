"""Create an isolated Studio client interpreter in the local operator profile."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import site
import stat
import subprocess
import sys
import sysconfig
import tempfile
import venv

from . import operator_store as store, studio_worktrees, workflow_access
from .org_resolver import OrgPaths, find_code_root, validate_slug


_PACKAGES = {
    "pipeline": "pipeline",
    "knowledge": "knowledge",
    "harness": "harness",
    "metrics": "metrics",
    "closedloop": "closedloop",
    "runtime": "realityrode_runtime",
}
_PYTHON = Path("Scripts/python.exe" if os.name == "nt" else "bin/python")
_MANIFEST = "runtime.json"
_PTH = "realityrode-studio.pth"
_REFUSED = "REFUSE_RUNTIME"
_PROBE = """
import importlib.util
import json
from pathlib import Path
import site
import sys

assert sys.flags.isolated and sys.dont_write_bytecode and not site.ENABLE_USER_SITE
assert Path(sys.prefix) == Path(sys.argv[1]) and sys.prefix != sys.base_prefix
packages = json.loads(sys.argv[2])
for name, directory in packages.items():
    spec = importlib.util.find_spec(name)
    assert spec is not None
    assert {Path(path) for path in spec.submodule_search_locations or ()} == {Path(directory)}

import pipeline.session_hook
import pydantic
import yaml

assert callable(pipeline.session_hook.main)
assert Path(pipeline.session_hook.__file__).resolve() == Path(packages["pipeline"]) / "session_hook.py"
"""


def _scope(org: OrgPaths) -> list[str]:
    return [
        os.path.normcase(str(org.code_root.resolve())),
        validate_slug(org.org_id),
        os.path.normcase(str(org.target_repo_root.resolve())),
    ]


def _project_key(org: OrgPaths) -> str:
    return hashlib.sha256(json.dumps(_scope(org)).encode("ascii")).hexdigest()[:32]


def _host_identity() -> list:
    return [list(sys.version_info[:3]), str(Path(sys._base_executable).resolve()),
            sysconfig.get_path("purelib"), sysconfig.get_path("platlib")]


def runtime_key(org: OrgPaths) -> str:
    """Keep the project binding stable and give a changed host installation its own environment."""
    host = json.dumps(_host_identity()).encode("ascii")
    return _project_key(org) + hashlib.sha256(host).hexdigest()[:32]


def check_client(org: OrgPaths | None) -> None:
    """Never let a dedicated session fall back to the active org after a routing change."""
    prefix = Path(sys.prefix)
    if prefix.parent != workflow_access._profile_directory() / "project-runtimes":
        return
    # The client has its own sys.prefix and site paths. Compare only the project
    # portion of the key, which is identical in the host and the client.
    if (org is None or not prefix.name.startswith(_project_key(org))
            or not Path.cwd().resolve().is_relative_to(org.target_repo_root)
            and studio_worktrees.find(org.target_repo_root, Path.cwd()) is None):
        raise ValueError("Project Python no longer matches this folder. Check Team directories in Studio.")


def _runtime_root(org: OrgPaths, *, create: bool = False) -> Path:
    profile = workflow_access._profile_directory()
    home = profile.parent
    if not home.is_absolute() or str(home).startswith(("//", "\\\\")):
        raise ValueError(_REFUSED)
    if os.name == "nt":
        from ctypes import windll

        if windll.kernel32.GetDriveTypeW(home.anchor) not in (2, 3, 6):
            raise ValueError(_REFUSED)
    store._plain_directory(home)
    for path in (*home.parents, home):
        if path in (org.code_root, org.target_repo_root) or store._checkout_or_org(path):
            raise ValueError(_REFUSED)
    if create:
        profile.mkdir(mode=0o700, exist_ok=True)
    root = profile / "project-runtimes"
    # The profile may also contain legacy settings. Its owner must control
    # replacement of the private runtime directory itself.
    metadata = store._stat(profile, directory=True, private=os.name == "nt")
    if os.name != "nt" and (metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022):
        raise ValueError(_REFUSED)
    if store._checkout_or_org(profile):
        raise ValueError(_REFUSED)
    if create:
        store._private_directory(root)
    store._stat(root, directory=True, private=True)
    if store._checkout_or_org(root):
        raise ValueError(_REFUSED)
    return root


def _import_paths(org: OrgPaths) -> tuple[dict[str, str], bytes]:
    store._plain_directory(org.code_root)
    store._plain_directory(org.target_repo_root)
    if org.code_root != find_code_root():
        raise ValueError(_REFUSED)
    paths = {name: org.code_root / "packages" / package / "src" for package, name in _PACKAGES.items()}
    dependencies = tuple(dict.fromkeys(Path(sysconfig.get_path(name)) for name in ("purelib", "platlib")))
    for source in (*paths.values(), *dependencies):
        store._plain_directory(source)
        # Each .pth line must be an absolute, ordinary path.
        if not str(source).isprintable() or source.is_relative_to(org.target_repo_root):
            raise ValueError(_REFUSED)
    prefix = Path(sys.prefix).resolve()
    user_site = Path(site.getusersitepackages()).resolve()
    if any(not dependency.is_relative_to(prefix) or dependency == user_site for dependency in dependencies):
        raise ValueError(_REFUSED)
    package_dirs = {name: str(source / name) for name, source in paths.items()}
    for directory in package_dirs.values():
        store._plain_directory(Path(directory))
    store._stat(Path(package_dirs["pipeline"]) / "session_hook.py")
    return package_dirs, ("\n".join(map(str, (*paths.values(), *dependencies))) + "\n").encode("utf-8")


def _runtime_site(directory: Path) -> Path:
    return Path(sysconfig.get_path("purelib", "venv", vars={"base": str(directory), "platbase": str(directory)}))


def _read(path: Path, limit: int) -> bytes:
    with store._open_checked(path, os.O_RDONLY) as descriptor:
        with open(descriptor, "rb", closefd=False) as stream:
            data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(_REFUSED)
    return data


def _entries(directory: Path, *, normalize: bool = False) -> tuple[set[str], set[str]]:
    folders = set()
    files = set()
    pending = [directory]
    while pending:
        folder = pending.pop()
        store._stat(folder, directory=True, private=True)
        for path in folder.iterdir():
            relative = path.relative_to(directory).as_posix()
            if relative == _MANIFEST:
                continue
            if len(files) + len(folders) >= 128 or path.name.startswith("."):
                raise ValueError(_REFUSED)
            is_dir = stat.S_ISDIR(path.lstat().st_mode)
            metadata = store._stat(path, directory=is_dir, private=not normalize)
            if normalize and os.name != "nt":
                path.chmod(0o700 if is_dir or metadata.st_mode & stat.S_IXUSR else 0o600)
            if is_dir:
                folders.add(relative)
                pending.append(path)
            else:
                files.add(relative)
    return folders, files


def _snapshot(directory: Path, files: set[str]) -> dict[str, list]:
    return {
        name: [stat.S_IMODE((directory / name).lstat().st_mode), hashlib.sha256(
            _read(directory / name, 64 * 1024 * 1024)
        ).hexdigest()]
        for name in sorted(files)
    }


def _identity(org: OrgPaths) -> list:
    return [runtime_key(org), *_host_identity()]


def _verified(directory: Path, org: OrgPaths, pth: bytes) -> Path:
    folders, files = _entries(directory)
    manifest = store._decode(_read(directory / _MANIFEST, 64 * 1024))
    interpreter = directory / _PYTHON
    if (
        not isinstance(manifest, dict)
        or manifest.keys() != {"version", "identity", "directories", "files"}
        or type(manifest["version"]) is not int or manifest["version"] != 1
        or manifest["identity"] != _identity(org)
        or manifest["directories"] != sorted(folders)
        or not isinstance(manifest["files"], dict) or manifest["files"].keys() != files
        or _PYTHON.as_posix() not in files
        or _read(_runtime_site(directory) / _PTH, 64 * 1024) != pth
        or manifest["files"] != _snapshot(directory, files)
    ):
        raise ValueError(_REFUSED)
    return interpreter


class _ClientEnvBuilder(venv.EnvBuilder):
    def setup_scripts(self, context) -> None:
        # Studio invokes the interpreter by absolute path. Activation scripts
        # generated by venv contain the staging path and would be invalid.
        pass


def _build(directory: Path, org: OrgPaths, packages: dict[str, str], pth: bytes) -> None:
    directory.mkdir(mode=0o700)
    store._stat(directory, directory=True, private=True)
    _ClientEnvBuilder(symlinks=False, with_pip=False).create(directory)
    alias = directory / "lib64"
    if alias.is_symlink() and os.readlink(alias) == "lib":
        alias.unlink()  # venv creates this compatibility alias even in copy mode.
    cfg = directory / "pyvenv.cfg"
    cfg.write_text(
        "".join(line for line in cfg.read_text(encoding="utf-8").splitlines(keepends=True)
                if not line.startswith("command = ")),
        encoding="utf-8",
    )
    (_runtime_site(directory) / _PTH).write_bytes(pth)
    folders, files = _entries(directory, normalize=True)
    environment = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
    subprocess.run(
        [str(directory / _PYTHON), "-I", "-B", "-c", _PROBE, str(directory), json.dumps(packages)],
        cwd=directory, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=12, check=True,
    )
    manifest = {"version": 1, "identity": _identity(org), "directories": sorted(folders),
                "files": _snapshot(directory, files)}
    with open(directory / _MANIFEST, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        stream.write(json.dumps(manifest).encode("utf-8"))
    _verified(directory, org, pth)


def runtime_python(org: OrgPaths) -> Path | None:
    """Report a verified installation without creating files or running Python."""
    try:
        directory = _runtime_root(org) / runtime_key(org)
        if not os.path.lexists(directory):
            return None
        _, pth = _import_paths(org)
        return _verified(directory, org, pth)
    except (OSError, RuntimeError, ValueError):
        return None


def ensure_runtime(org: OrgPaths) -> Path:
    """Return the installed client interpreter or provision it atomically."""
    try:
        packages, pth = _import_paths(org)
        root = _runtime_root(org, create=True)
        key = runtime_key(org)
        directory = root / key
        with store._lock(root / f"{key}.lock"):
            if os.path.lexists(directory):
                try:
                    return _verified(directory, org, pth)
                except (OSError, ValueError, RuntimeError, KeyError):
                    raise ValueError("REFUSE_RUNTIME_CONFLICT") from None
            with tempfile.TemporaryDirectory(dir=root, prefix=".stage-") as temporary:
                parent = Path(temporary)
                store._stat(parent, directory=True, private=True)
                staged = parent / "runtime"
                _build(staged, org, packages, pth)
                if os.path.lexists(directory):
                    raise ValueError(_REFUSED)
                staged.rename(directory)
            return directory / _PYTHON
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        if str(exc) == "REFUSE_RUNTIME_CONFLICT":
            raise
        raise ValueError(_REFUSED) from None
