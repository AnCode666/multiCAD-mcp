"""Read and write DWG files without a CAD, with the command line program of CADCraft."""

import logging
import struct
import subprocess
from pathlib import Path
from typing import Tuple

from multicad_mcp.core import CADOperationError
from multicad_mcp.core.config import USER_DIR

logger = logging.getLogger(__name__)

# Only here, and not in the PATH: Windows looks first in the current folder
CONVERTER = USER_DIR / "cadcraft-cli.exe"
_TIMEOUT = 300
HOW_TO = (
    "DWG files need a CAD application, or cadcraft-cli.exe 0.22.1 from "
    f"https://github.com/storytold/cadcraft/releases in {USER_DIR}. "
    "DXF files need neither"
)
_OTHER_VERSION = "cadcraft-cli.exe has to be version 0.22.1"

# The worker of cadcraft-cli.exe keeps the drawing as it is. Its convert command does not: it
# goes through a 2D model that loses heights. The protocol changes between versions:
# github.com/storytold/craft-libs, crates/dwg/src/worker.rs
_PROTOCOL = 2
_READ, _WRITE = 1, 2
_MAX_DWG, _MAX_DXF = 512 << 20, 2 << 30
_OLDEST_WRITTEN = "AC1018"  # Older ones have no true colors


def _ask_worker(request: int, data: bytes, version: str) -> Tuple[bytes, str]:
    """Return the converted file, and what could not be kept.

    Raises:
        ValueError: If it does not answer with a file.
    """
    header = struct.pack("<BBQQ", _PROTOCOL, request, _MAX_DWG, _MAX_DXF)
    header += bytes([len(version)]) + version.encode()
    if request == _WRITE:
        header += b"\0"  # The DXF already declares its version
    answer = subprocess.run(
        [str(CONVERTER), "--dwg-worker"],
        input=header + data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=_TIMEOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    if answer[:1] == b"\1":
        reason = answer[1:].decode("utf-8", "replace")
        raise ValueError(_OTHER_VERSION if "bridge version" in reason else reason)
    try:
        (count,) = struct.unpack_from("<I", answer, 1)
        position, notes = 5, []
        for _ in range(count):
            (size,) = struct.unpack_from("<I", answer, position)
            position += 4 + size
            notes.append(answer[position - size : position].decode("utf-8", "replace"))
        (size,) = struct.unpack_from("<Q", answer, position)
    except struct.error as e:
        raise ValueError(f"unknown answer. {_OTHER_VERSION}") from e
    content = answer[position + 8 :]
    if not content or len(content) != size:
        raise ValueError(f"incomplete answer. {_OTHER_VERSION}")
    if request == _WRITE and notes:  # Each one is "TYPE<tab>count"
        return content, f"Not written: {', '.join(notes)}".replace("\t", " x ")
    return content, " ".join(notes)


def convert(source: Path, target: Path, operation: str, version: str = "") -> str:
    """Convert between DWG and DXF.

    Args:
        source: File to read.
        target: File to write.
        operation: Name for the errors.
        version: Of the DWG to write, such as "AC1032". Without it, a DWG is read.

    Returns:
        What could not be kept, or an empty text.

    Raises:
        CADOperationError: If there is no converter, or it did not write the file.
    """
    if not CONVERTER.is_file():
        raise CADOperationError(operation, HOW_TO)
    try:
        request = _WRITE if version else _READ
        version = version and max(version, _OLDEST_WRITTEN)
        content, warning = _ask_worker(request, source.read_bytes(), version)
        target.write_bytes(content)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise CADOperationError(operation, f"the DWG converter failed: {e}") from e
    if warning:
        logger.warning(f"DWG converter: {warning}")
    return warning
