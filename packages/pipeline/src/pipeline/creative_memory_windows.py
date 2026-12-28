"""Check the Windows owner and DACL on private creative memory entries."""

import ctypes
from ctypes import wintypes
from functools import cache
import os
from pathlib import Path

_SE_FILE_OBJECT = 1
_OWNER_AND_DACL_SECURITY_INFORMATION = 0x01 | 0x04
_TOKEN_USER = 1
_ERROR_INSUFFICIENT_BUFFER = 122
# GetCurrentThreadEffectiveToken() is an inline Windows SDK function.
_EFFECTIVE_TOKEN = -6
_WIN_LOCAL_SYSTEM_SID = 22
_WIN_BUILTIN_ADMINISTRATORS_SID = 26
_WIN_CREATOR_OWNER_RIGHTS_SID = 71
_ACCESS_ALLOWED_ACE_TYPE = 0
_ACCESS_DENIED_ACE_TYPE = 1
_ACE_INHERITANCE_FLAGS = 0x1F
_SID_OFFSET_IN_ACCESS_ACE = 8  # ACE_HEADER followed by a DWORD access mask.
_SID_HEADER_SIZE = 8


class _ACL(ctypes.Structure):
    _fields_ = [
        ("revision", wintypes.BYTE),
        ("reserved", wintypes.BYTE),
        ("size", wintypes.WORD),
        ("ace_count", wintypes.WORD),
        ("reserved2", wintypes.WORD),
    ]


class _ACE_HEADER(ctypes.Structure):
    _fields_ = [
        ("kind", wintypes.BYTE),
        ("flags", wintypes.BYTE),
        ("size", wintypes.WORD),
    ]


class _TOKEN_USER_INFO(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]


def _bind(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.argtypes = arguments
    function.restype = result
    return function


class _Security:
    def __init__(self):
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        pointer = ctypes.c_void_p
        out_pointer = ctypes.POINTER(pointer)
        self.get_security = _bind(
            advapi, "GetNamedSecurityInfoW", wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_int,
            wintypes.DWORD, out_pointer, out_pointer, out_pointer, out_pointer, out_pointer,
        )
        self.local_free = _bind(kernel, "LocalFree", wintypes.HLOCAL, wintypes.HLOCAL)
        self.get_token_info = _bind(
            advapi, "GetTokenInformation", wintypes.BOOL, wintypes.HANDLE, ctypes.c_int,
            pointer, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        )
        self.valid_acl = _bind(advapi, "IsValidAcl", wintypes.BOOL, pointer)
        self.get_ace = _bind(advapi, "GetAce", wintypes.BOOL, pointer, wintypes.DWORD, out_pointer)
        self.valid_sid = _bind(advapi, "IsValidSid", wintypes.BOOL, pointer)
        self.equal_sid = _bind(advapi, "EqualSid", wintypes.BOOL, pointer, pointer)
        self.well_known_sid = _bind(advapi, "IsWellKnownSid", wintypes.BOOL, pointer, ctypes.c_int)

    def user_token(self):
        required = wintypes.DWORD()
        if (
            self.get_token_info(_EFFECTIVE_TOKEN, _TOKEN_USER, None, 0, ctypes.byref(required))
            or ctypes.get_last_error() != _ERROR_INSUFFICIENT_BUFFER
            or required.value < ctypes.sizeof(_TOKEN_USER_INFO)
        ):
            raise ValueError("Cannot determine the Windows operator")
        token = ctypes.create_string_buffer(required.value)
        if not self.get_token_info(
            _EFFECTIVE_TOKEN, _TOKEN_USER, token, len(token), ctypes.byref(required)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return token

    def trusted_sid(self, sid, operator):
        return (
            self.equal_sid(sid, operator)
            or self.well_known_sid(sid, _WIN_LOCAL_SYSTEM_SID)
            or self.well_known_sid(sid, _WIN_BUILTIN_ADMINISTRATORS_SID)
        )

    def check_dacl(self, dacl, operator):
        if not dacl.value or not self.valid_acl(dacl):
            raise ValueError("Missing or invalid Windows DACL")
        acl = _ACL.from_address(dacl.value)
        first_ace = dacl.value + ctypes.sizeof(_ACL)
        acl_end = dacl.value + acl.size
        for index in range(acl.ace_count):
            pointer = ctypes.c_void_p()
            if not self.get_ace(dacl, index, ctypes.byref(pointer)):
                raise ctypes.WinError(ctypes.get_last_error())
            address = pointer.value
            if not address or not first_ace <= address <= acl_end - ctypes.sizeof(_ACE_HEADER):
                raise ValueError("Invalid Windows access control entry")
            ace = _ACE_HEADER.from_address(address)
            if (
                ace.kind not in (_ACCESS_ALLOWED_ACE_TYPE, _ACCESS_DENIED_ACE_TYPE)
                or ace.flags & ~_ACE_INHERITANCE_FLAGS
                or ace.size < _SID_OFFSET_IN_ACCESS_ACE + _SID_HEADER_SIZE
                or address + ace.size > acl_end
            ):
                raise ValueError("Unsupported Windows access control entry")
            sid = address + _SID_OFFSET_IN_ACCESS_ACE
            subauthority_count = ctypes.c_ubyte.from_address(sid + 1).value
            if (
                ace.size != _SID_OFFSET_IN_ACCESS_ACE + _SID_HEADER_SIZE + 4 * subauthority_count
                or not self.valid_sid(sid)
            ):
                raise ValueError("Invalid Windows access control trustee")
            # OWNER RIGHTS can grant access to the owner validated by require_private.
            # Check inherit-only grants too because new files can inherit them.
            if (
                ace.kind == _ACCESS_ALLOWED_ACE_TYPE
                and not self.trusted_sid(sid, operator)
                and not self.well_known_sid(sid, _WIN_CREATOR_OWNER_RIGHTS_SID)
            ):
                raise ValueError("Unsafe Windows access grant")


@cache
def _security() -> _Security:
    return _Security()


def require_private(path: Path) -> None:
    """Fail closed on Windows if the owner or DACL allows an untrusted trustee."""
    if os.name != "nt":
        raise ValueError("Windows security descriptors require Windows")
    security = _security()
    token = security.user_token()
    operator = _TOKEN_USER_INFO.from_buffer(token).sid
    if not operator or not security.valid_sid(operator):
        raise ValueError("Cannot determine the Windows operator")
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    try:
        result = security.get_security(
            str(path), _SE_FILE_OBJECT, _OWNER_AND_DACL_SECURITY_INFORMATION, ctypes.byref(owner),
            None, ctypes.byref(dacl), None, ctypes.byref(descriptor),
        )
        if result:
            raise ctypes.WinError(result)
        if not descriptor.value or not owner.value or not security.valid_sid(owner):
            raise ValueError("Missing or invalid Windows owner")
        if not security.trusted_sid(owner, operator):
            raise ValueError("Unsafe Windows owner")
        security.check_dacl(dacl, operator)
    finally:
        if descriptor.value:
            security.local_free(descriptor)
