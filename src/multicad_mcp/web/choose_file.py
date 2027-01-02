"""The window of Windows to choose a drawing.

The one of the browser gives the file without its folder, and the references of the
drawing are looked for from there.
"""

import threading
from pathlib import Path
from typing import Optional

from multicad_mcp.core import CADOperationError

_LONGEST_PATH = 32_768
_one_at_a_time = threading.Lock()


def choose_file(title: str) -> Optional[Path]:
    """Ask the user for a DWG or DXF file. Returns None if they cancel.

    Raises:
        CADOperationError: If the window is already open, or Windows cannot show it.
    """
    if not _one_at_a_time.acquire(blocking=False):
        raise CADOperationError("open", "the window to choose a file is already open")
    try:
        return _ask(title)
    finally:
        _one_at_a_time.release()


def _ask(title: str) -> Optional[Path]:
    import pythoncom
    import win32con
    import win32gui

    pythoncom.CoInitialize()
    # Without an owner that is always on top, it would open behind the browser
    owner = win32gui.CreateWindowEx(
        win32con.WS_EX_TOPMOST | win32con.WS_EX_TOOLWINDOW,
        "STATIC",
        title,
        win32con.WS_POPUP,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        None,
    )
    try:
        name, _, _ = win32gui.GetOpenFileNameW(
            hwndOwner=owner,
            Title=title,
            Filter="DWG, DXF\0*.dwg;*.dxf\0",
            MaxFile=_LONGEST_PATH,
            Flags=win32con.OFN_EXPLORER
            | win32con.OFN_FILEMUSTEXIST
            | win32con.OFN_HIDEREADONLY
            | win32con.OFN_NOCHANGEDIR,
        )
        return Path(name)
    except win32gui.error as e:
        if e.winerror == 0:  # Cancelled
            return None
        raise CADOperationError("open", f"Windows cannot show its window: {e}") from e
    finally:
        win32gui.DestroyWindow(owner)
        pythoncom.CoUninitialize()
