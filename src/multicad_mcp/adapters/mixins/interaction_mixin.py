"""
Interaction mixin for AutoCAD adapter.

Asks the person at the CAD for a point, an entity, a distance or a text.
"""

import ctypes
import logging
import threading
from contextlib import contextmanager
from ctypes import wintypes
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterator, List, Optional

import pythoncom
import win32com.client.dynamic
import win32con
import win32gui
import win32process  # type: ignore[import-untyped]

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.core import CADBusyError, CADOperationError, Coordinate

logger = logging.getLogger(__name__)

_CANCELLED = (-2147467259, -2147352567)  # Esc: BricsCAD, AutoCAD. No description.
_EMPTY = (-2145320927, -2145320928)  # Enter: BricsCAD, AutoCAD
_ERRNO_MISSED = 7  # Value of ERRNO after a click that hits no entity
_ESCAPE_INTERVAL = 1.0
_WINDOW_TIMEOUT_MS = 1000


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


def _drawing_view(hwnd: int) -> int:
    """Return the window that shows the active drawing, or the main one if not found."""
    client = win32gui.FindWindowEx(hwnd, 0, "MDIClient", None)
    if not client:
        return hwnd
    _, drawing = win32gui.SendMessageTimeout(
        client,
        win32con.WM_MDIGETACTIVE,
        0,
        0,
        win32con.SMTO_ABORTIFHUNG,
        _WINDOW_TIMEOUT_MS,
    )
    children: List[int] = []
    if drawing:
        win32gui.EnumChildWindows(
            drawing, lambda child, found: found.append(child) or True, children
        )
    return next((child for child in children if win32gui.IsWindowVisible(child)), hwnd)


def _press_escape(hwnd: int) -> None:
    """Send Esc to the control with the keyboard focus, or to the active drawing.

    No control has the focus while the CAD is in the background or minimized.
    """
    info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
    thread_id, _ = win32process.GetWindowThreadProcessId(hwnd)
    ctypes.windll.user32.GetGUIThreadInfo(thread_id, ctypes.byref(info))
    target = info.hwndFocus or _drawing_view(hwnd)
    win32gui.PostMessage(target, win32con.WM_KEYDOWN, win32con.VK_ESCAPE, 0x00010001)
    win32gui.PostMessage(target, win32con.WM_KEYUP, win32con.VK_ESCAPE, 0xC0010001)


@contextmanager
def escape_when_late(
    hwnd: int, timeout: float, operation: str
) -> Iterator[threading.Event]:
    """Press Esc in the CAD, again and again, if what is inside takes too long.

    Yields:
        An event that is set when the time is up.
    """
    finished, timed_out = threading.Event(), threading.Event()

    def cancel_when_late() -> None:
        wait = timeout
        while not finished.wait(wait):
            timed_out.set()
            wait = _ESCAPE_INTERVAL
            try:
                _press_escape(hwnd)
            except Exception as e:
                logger.warning(f"{operation}: could not cancel the request: {e}")

    threading.Thread(target=cancel_when_late, daemon=True, name=operation).start()
    try:
        yield timed_out
    finally:
        finished.set()


class InteractionMixin:
    """Mixin for asking the person at the CAD."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _get_application(self, operation: str = "operation") -> Any: ...
        def _to_variant_array(self, point: Any) -> Any: ...

    def prompt_point(
        self, prompt: str, base_point: Optional[Coordinate] = None, timeout: float = 60
    ) -> Dict[str, Any]:
        """Ask for a point.

        Args:
            prompt: Message shown in the CAD.
            base_point: Point to draw a rubber band line from.
            timeout: Seconds to wait before cancelling the request.

        Returns:
            Dictionary with ``success`` and ``point``. Without an answer, ``error`` and
            ``cancelled``, ``empty`` or ``timed_out``.

        Raises:
            CADBusyError: If the CAD is running another command.
            CADOperationError: If the CAD rejects the request.
        """

        def ask(utility: Any) -> Dict[str, Any]:
            point = utility.GetPoint(self._base_point(base_point), prompt)
            return {"point": [float(value) for value in point]}

        return self._ask_user("prompt_point", ask, timeout)

    def prompt_distance(
        self, prompt: str, base_point: Optional[Coordinate] = None, timeout: float = 60
    ) -> Dict[str, Any]:
        """Ask for a distance, typed or measured with two points.

        See ``prompt_point``. The answer is in ``distance``.
        """

        def ask(utility: Any) -> Dict[str, Any]:
            distance = utility.GetDistance(self._base_point(base_point), prompt)
            return {"distance": float(distance)}

        return self._ask_user("prompt_distance", ask, timeout)

    def prompt_string(self, prompt: str, timeout: float = 60) -> Dict[str, Any]:
        """Ask for a text, which can have spaces.

        See ``prompt_point``. The answer is in ``string``.
        """

        def ask(utility: Any) -> Dict[str, Any]:
            return {"string": str(utility.GetString(1, prompt))}

        return self._ask_user("prompt_string", ask, timeout)

    def prompt_entity(self, prompt: str, timeout: float = 60) -> Dict[str, Any]:
        """Ask for an entity.

        See ``prompt_point``. The answer is in ``handle``, ``type``, ``layer`` and
        ``picked_point``. A click on an empty area gives ``missed``. AutoCAD does not
        tell Enter from Esc here: both give ``cancelled``.
        """

        def ask(utility: Any) -> Dict[str, Any]:
            # GetEntity answers through two output parameters, which need InvokeTypes.
            com_object = utility._oleobj_
            output = pythoncom.VT_BYREF
            picked, point = com_object.InvokeTypes(
                com_object.GetIDsOfNames("GetEntity"),
                0,
                pythoncom.DISPATCH_METHOD,
                (pythoncom.VT_VOID, 0),
                (
                    (output | pythoncom.VT_DISPATCH, pythoncom.PARAMFLAG_FOUT),
                    (output | pythoncom.VT_VARIANT, pythoncom.PARAMFLAG_FOUT),
                    (pythoncom.VT_VARIANT, pythoncom.PARAMFLAG_FIN),
                ),
                pythoncom.Missing,
                pythoncom.Missing,
                prompt,
            )
            entity = win32com.client.dynamic.Dispatch(picked)
            return {
                "handle": entity.Handle,
                "type": entity.ObjectName,
                "layer": entity.Layer,
                "picked_point": [float(value) for value in point],
            }

        return self._ask_user("prompt_entity", ask, timeout)

    def _base_point(self, point: Optional[Coordinate]) -> Any:
        """Return the optional first argument of GetPoint and GetDistance."""
        if point is None:
            return pythoncom.Missing
        return self._to_variant_array((*point, 0.0)[:3])

    def _missed(self, document: Any) -> bool:
        """Return whether the last entity request ended in a click on an empty area."""
        try:
            return bool(document.GetVariable("ERRNO") == _ERRNO_MISSED)
        except (pythoncom.com_error, AttributeError) as e:
            logger.debug(f"ERRNO is not available: {e}")
            return False

    def _ask_user(
        self, operation: str, ask: Callable[[Any], Dict[str, Any]], timeout: float
    ) -> Dict[str, Any]:
        """Run a request that blocks until the person answers, cancels or time is up."""
        busy_before = busy_timeouts()
        timed_out = threading.Event()
        try:
            document = self._get_document(operation)
            # Otherwise the request would mix with the command the user is running.
            if document.GetVariable("CMDACTIVE"):
                raise CADBusyError(operation)
            utility = win32com.client.dynamic.Dispatch(document.Utility)
            hwnd = int(self._get_application(operation).HWND)
            win32gui.FlashWindow(hwnd, True)
            with escape_when_late(hwnd, timeout, operation) as timed_out:
                return {"success": True, **ask(utility)}
        except (pythoncom.com_error, AttributeError) as e:
            if timed_out.is_set():
                error = f"nobody answered in the CAD within {timeout:g} seconds"
                return {"success": False, "timed_out": True, "error": error}
            if busy_timeouts() > busy_before:
                raise CADBusyError(operation) from e
            details = getattr(e, "excepinfo", None)
            code = details[5] if details else getattr(e, "hresult", None)
            if code in _EMPTY:
                error = "the user pressed Enter without giving a value"
                return {"success": False, "empty": True, "error": error}
            if code in _CANCELLED and not (details and details[2]):
                if operation == "prompt_entity" and self._missed(document):
                    error = "the user clicked where there is no entity"
                    return {"success": False, "missed": True, "error": error}
                error = "the user cancelled the request"
                return {"success": False, "cancelled": True, "error": error}
            raise CADOperationError(operation, str(e)) from e
