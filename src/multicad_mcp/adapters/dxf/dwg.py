"""Read and write DWG files without a CAD, with the command line program of CADCraft."""

import logging
import subprocess
from pathlib import Path

from multicad_mcp.core import CADOperationError
from multicad_mcp.core.config import USER_DIR

logger = logging.getLogger(__name__)

# Only here, and not in the PATH: Windows looks first in the current folder
CONVERTER = USER_DIR / "cadcraft-cli.exe"
_TIMEOUT = 300
_HOW_TO = (
    "DWG files need a CAD application, or cadcraft-cli.exe from "
    f"https://github.com/storytold/cadcraft/releases in {USER_DIR}. "
    "DXF files need neither"
)


def convert(source: Path, target: Path, operation: str) -> str:
    """Convert between DWG and DXF. The extensions say which one is each.

    Returns:
        What the converter could not keep, or an empty text.

    Raises:
        CADOperationError: If there is no converter, or it did not write the file.
    """
    if not CONVERTER.is_file():
        raise CADOperationError(operation, _HOW_TO)
    try:
        done = subprocess.run(
            [str(CONVERTER), "convert", str(source), str(target)],
            stdin=subprocess.DEVNULL,  # Ours is the connection with the MCP client
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=_TIMEOUT,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CADOperationError(operation, f"the DWG converter failed: {e}") from e
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    if done.returncode or not target.is_file():
        reason = " ".join(lines) or f"exit code {done.returncode}"
        raise CADOperationError(operation, f"the DWG converter failed: {reason}")
    warning = " ".join(line for line in lines if not line.startswith("wrote "))
    if warning:
        logger.warning(f"DWG converter: {warning}")
    return warning.replace(f"{source}: ", "")
