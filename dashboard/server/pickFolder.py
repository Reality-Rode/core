"""List one local directory level for the authenticated desktop wizard."""

import json
import os
import re
import shutil
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parents[2]
BLOCKED = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM | stat.FILE_ATTRIBUTE_REPARSE_POINT


def records():
    # This helper runs isolated from the package path, so load the one module by file.
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "records_location", ROOT / "packages" / "pipeline" / "src" / "pipeline" / "records_location.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_drives():
    if os.name != "nt":
        return ["/"]
    from ctypes import windll
    return [drive for drive in os.listdrives() if windll.kernel32.GetDriveTypeW(drive) in (2, 3, 6)]


def directory(path: Path):
    info = path.lstat()
    return (stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & BLOCKED
            and not path.name.startswith((".", "$")) and path.name.isprintable()
            and path != ROOT and not path.is_symlink())


def browse(value, new_id=None):
    if not isinstance(value, str) or len(value) > 4096 or not value.isprintable():
        raise ValueError
    drives = local_drives()
    if not value and new_id is None:
        return {"path": "", "parent": "", "folders": drives, "truncated": False}
    path = Path(value)
    if (not path.is_absolute() or path.anchor.casefold() not in {item.casefold() for item in drives}
            or any(part == ".." or part.startswith((".", "$")) for part in path.parts[1:])):
        raise ValueError
    if os.name == "nt":
        from pathlib import PureWindowsPath
        reserved = getattr(os.path, "isreserved", lambda part: PureWindowsPath(part).is_reserved())
        if any(reserved(p) or ":" in p or p.rstrip(" .") != p for p in path.parts[1:]):
            raise ValueError
    for folder in [*reversed(path.parents), path]:
        if folder != Path(path.anchor) and not directory(folder):
            raise ValueError
    home = records().records_home(ROOT)
    if path.resolve(strict=True) != path or path.is_relative_to(ROOT) or home and path.is_relative_to(home):
        raise ValueError
    if new_id is not None:
        if not isinstance(new_id, str) or not re.fullmatch("[a-z0-9][a-z0-9-]{0,79}", new_id):
            raise ValueError
        if os.path.lexists(records().orgs_root(ROOT) / new_id) or new_id == "default":
            return {"ok": False, "error": "That project link is in use. Choose another folder name."}
        if os.path.lexists(path / new_id):
            return {"ok": False, "error": "That folder already exists. Change the new folder name or choose another parent."}
        if not os.access(path, os.W_OK):
            return {"ok": False, "error": "Choose a folder where you can save files."}
        if not shutil.which("git"):
            return {"ok": False, "error": "This computer is missing Git. Ask the desktop administrator to install it before setup."}
        return {}
    entries = []
    with os.scandir(path) as children:
        for child in children:
            try:
                if child.is_dir(follow_symlinks=False) and directory(Path(child.path)):
                    entries.append(child.name)
                    if len(entries) > 500:
                        break
            except OSError:
                continue
    return {"path": str(path), "parent": str(path.parent) if path.parent != path else "",
            "folders": sorted(entries[:500], key=str.casefold), "truncated": len(entries) > 500}


if __name__ == "__main__":
    try:
        request = json.loads(sys.stdin.buffer.read(16384))
        if (not isinstance(request, dict) or request.keys() not in ({"path"}, {"path", "new_id"})
                or ("new_id" in request and not isinstance(request["new_id"], str))):
            raise ValueError
        print(json.dumps({"ok": True, **browse(request["path"], request.get("new_id"))}))
    except (ValueError, OSError, RuntimeError):
        print(json.dumps({"ok": False, "error": "Choose an accessible local folder outside RealityRode."}))
