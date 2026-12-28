"""Retry COM calls that a busy CAD application rejects.

While it redraws or runs a command, a CAD application rejects incoming COM
calls. COM asks the caller's message filter what to do and, without one, the
call fails at once. pywin32 may even report that failure as a missing attribute,
so callers would take a default value for real data.

pywin32 cannot implement IMessageFilter, hence ctypes.
"""

import ctypes
import logging
import threading
from ctypes import wintypes

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 10_000
RETRY_DELAY_MS = 100  # COM retries at once, without waiting, below 100

_SERVERCALL_ISHANDLED = 0
_SERVERCALL_RETRYLATER = 2
_SERVERCALL_REJECTED = 1
_PENDINGMSG_WAITDEFPROCESS = 2
_CANCEL_CALL = 0xFFFFFFFF
_S_OK = 0
_E_NOINTERFACE = -2147467262
_ACCEPTED_IIDS = (
    b"\x00\x00\x00\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46",  # IUnknown
    b"\x16\x00\x00\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46",  # IMessageFilter
)

_state = threading.local()


def busy_timeouts() -> int:
    """Number of calls from this thread abandoned because the CAD stayed busy."""
    return getattr(_state, "timeouts", 0)


def _query_interface(this, iid, out):
    if ctypes.string_at(iid, 16) in _ACCEPTED_IIDS:
        out[0] = this
        return _S_OK
    out[0] = None
    return _E_NOINTERFACE


def _keep_alive(_this):
    return 1  # The filter is a module global and is never freed


def _handle_incoming_call(_this, _call_type, _caller, _elapsed, _info):
    return _SERVERCALL_ISHANDLED


def _retry_rejected_call(_this, _callee, elapsed_ms, reject_type):
    if (
        reject_type in (_SERVERCALL_REJECTED, _SERVERCALL_RETRYLATER)
        and elapsed_ms < BUSY_TIMEOUT_MS
    ):
        return RETRY_DELAY_MS
    _state.timeouts = busy_timeouts() + 1
    return _CANCEL_CALL


def _message_pending(_this, _callee, _elapsed, _pending_type):
    return _PENDINGMSG_WAITDEFPROCESS


_ptr, _dword = ctypes.c_void_p, wintypes.DWORD
_METHODS = (
    ctypes.WINFUNCTYPE(ctypes.c_long, _ptr, _ptr, ctypes.POINTER(_ptr))(
        _query_interface
    ),
    ctypes.WINFUNCTYPE(ctypes.c_ulong, _ptr)(_keep_alive),  # AddRef
    ctypes.WINFUNCTYPE(ctypes.c_ulong, _ptr)(_keep_alive),  # Release
    ctypes.WINFUNCTYPE(_dword, _ptr, _dword, _ptr, _dword, _ptr)(_handle_incoming_call),
    ctypes.WINFUNCTYPE(_dword, _ptr, _ptr, _dword, _dword)(_retry_rejected_call),
    ctypes.WINFUNCTYPE(_dword, _ptr, _ptr, _dword, _dword)(_message_pending),
)
_VTABLE = (_ptr * len(_METHODS))(*(ctypes.cast(m, _ptr).value for m in _METHODS))
_FILTER = _ptr(ctypes.addressof(_VTABLE))

_register = ctypes.WinDLL("ole32").CoRegisterMessageFilter
_register.argtypes = [_ptr, ctypes.POINTER(_ptr)]
_register.restype = ctypes.c_long


def retry_while_busy() -> None:
    """Make COM retry rejected calls made from this thread.

    Call it after CoInitialize. Calling it again on the same thread is harmless.
    """
    result = _register(ctypes.byref(_FILTER), None)
    if result != _S_OK:
        logger.warning(
            f"Calls to a busy CAD will not be retried (0x{result & 0xFFFFFFFF:08X})"
        )
