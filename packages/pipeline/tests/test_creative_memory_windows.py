import ctypes
from ctypes import wintypes
import os
import subprocess

import pytest

from pipeline.creative_memory_windows import require_private


pytestmark = pytest.mark.skipif(os.name != "nt", reason="requires Windows filesystem ACLs")


@pytest.fixture
def memory_directory(tmp_path):
    directory = tmp_path / "creative-memory"
    directory.mkdir(mode=0o700)
    return directory


def _give_access(path, operation, trustee_access):
    subprocess.run(
        ["icacls.exe", str(path), operation, trustee_access],
        check=True,
        capture_output=True,
        timeout=10,
    )


def test_accepts_private_directory_and_inherited_file(memory_directory):
    ledger = memory_directory / "ledger.json"
    ledger.touch()
    require_private(memory_directory)
    require_private(ledger)


def test_rejects_direct_grant_on_staged_file(memory_directory):
    staged = memory_directory / "staged.json"
    staged.touch()
    _give_access(staged, "/grant", "*S-1-1-0:R")  # Everyone.
    require_private(memory_directory)
    with pytest.raises(ValueError, match="Unsafe Windows access grant"):
        require_private(staged)


def test_rejects_grant_to_builtin_users_on_directory(memory_directory):
    _give_access(memory_directory, "/grant", "*S-1-5-32-545:RX")
    with pytest.raises(ValueError, match="Unsafe Windows access grant"):
        require_private(memory_directory)


def test_rejects_inherit_only_grant_and_inherited_grant(memory_directory):
    _give_access(memory_directory, "/grant", "*S-1-1-0:(OI)(CI)(IO)R")
    ledger = memory_directory / "ledger.json"
    ledger.touch()
    for path in (memory_directory, ledger):
        with pytest.raises(ValueError, match="Unsafe Windows access grant"):
            require_private(path)


def test_deny_to_an_untrusted_trustee_does_not_grant_access(memory_directory):
    _give_access(memory_directory, "/deny", "*S-1-5-7:R")  # Anonymous Logon.
    require_private(memory_directory)


def test_rejects_null_dacl(memory_directory):
    ledger = memory_directory / "ledger.json"
    ledger.touch()
    set_security = ctypes.WinDLL("advapi32").SetNamedSecurityInfoW
    set_security.argtypes = (
        wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p,
    )
    set_security.restype = wintypes.DWORD
    # Set a protected null DACL on this empty synthetic file.
    assert set_security(str(ledger), 1, 0x80000004, None, None, None, None) == 0
    with pytest.raises(ValueError, match="Missing or invalid Windows DACL"):
        require_private(ledger)


def test_rejects_unreadable_security_descriptor(memory_directory):
    with pytest.raises(OSError):
        require_private(memory_directory / "missing")
