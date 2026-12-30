"""Read and write DWG files without a CAD, with the command line program of CADCraft."""

import hashlib
import logging
import os
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Tuple
from urllib.request import urlopen

from multicad_mcp.core import CADOperationError
from multicad_mcp.core.config import USER_DIR

logger = logging.getLogger(__name__)

# Only here, and not in the PATH: Windows looks first in the current folder
CONVERTER = USER_DIR / "cadcraft-cli.exe"
_TIMEOUT = 300
# The version that this one works with. To change it, check _PROTOCOL too
_VERSION = "0.22.1"
_PACKAGE = f"cadcraft-{_VERSION}-windows-x64-portable"
_DOWNLOAD = (
    "https://github.com/storytold/cadcraft/releases/download/"
    f"v{_VERSION}/{_PACKAGE}.zip"
)
_SHA256 = "feb51315b88eb119a99de760734ce3dc9a10c611a5fbf7670eaeefaf6fa28bdf"
_INSTALL = (
    "Propose it to the user, and if they accept, use manage_session: install_cadcraft. "
    "It downloads the official one (97 MB)"
)
HOW_TO = (
    f"DWG files need a CAD application, or CADCraft {_VERSION}. {_INSTALL}. "
    "DXF files need neither"
)
_OTHER_VERSION = f"CADCraft has to be updated to version {_VERSION}. {_INSTALL}"

# The worker of cadcraft-cli.exe keeps the drawing as it is. Its convert command does not: it
# goes through a 2D model that loses heights. The protocol changes between versions:
# github.com/storytold/craft-libs, crates/dwg/src/worker.rs
_PROTOCOL = 2
_READ, _WRITE = 1, 2
_MAX_DWG, _MAX_DXF = 512 << 20, 2 << 30
_OLDEST_WRITTEN = "AC1018"  # Older ones have no true colors


def install() -> str:
    """Download the converter, or replace it with the version that is needed.

    Returns:
        The version.

    Raises:
        CADOperationError: If it cannot be done. The previous one stays.
    """
    operation = "install_cadcraft"
    try:
        CONVERTER.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CONVERTER.parent) as folder:
            archive = Path(folder) / "cadcraft.zip"
            with urlopen(_DOWNLOAD, timeout=60) as remote, archive.open("wb") as local:
                shutil.copyfileobj(remote, local)
            with archive.open("rb") as local:
                digest = hashlib.file_digest(local, "sha256").hexdigest()
            if digest != _SHA256:
                raise CADOperationError(
                    operation, "the download is not the official file"
                )
            with zipfile.ZipFile(archive) as files:
                program = files.extract(f"{_PACKAGE}/{CONVERTER.name}", folder)
            os.replace(program, CONVERTER)
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        raise CADOperationError(
            operation, f"{e}. Try again, or download {_DOWNLOAD}"
        ) from e
    logger.info(f"CADCraft {_VERSION} installed in {CONVERTER}")
    return _VERSION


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
        raise ValueError(_OTHER_VERSION) from e
    content = answer[position + 8 :]
    if not content or len(content) != size:
        raise ValueError(_OTHER_VERSION)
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
        reason = str(e)
        if reason != _OTHER_VERSION:
            reason = f"the DWG converter failed: {reason}"
        raise CADOperationError(operation, reason) from e
    if warning:
        logger.warning(f"DWG converter: {warning}")
    return warning
