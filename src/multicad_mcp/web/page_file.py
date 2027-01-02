"""The file that the user opens in the page, apart from the CAD and the assistant."""

import logging
import tempfile
import threading
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, Optional

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from multicad_mcp.core import CADOperationError
from multicad_mcp.web.details import read_details

logger = logging.getLogger(__name__)

MAX_SIZE = 512 << 20  # The DWG converter does not read more
_TYPES = (".dwg", ".dxf")


class PageFile:
    """The last file that was opened. It is a copy: the original is never written."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.details: Optional[Dict[str, Any]] = None  # None without a file
        self.path: Optional[Path] = (
            None  # The last one that was chosen in this computer
        )
        self._adapter: Any = None
        self._plans: Dict[Optional[str], Dict[str, Any]] = {}

    @property
    def adapter(self) -> Any:
        """What to read the file from.

        Raises:
            CADOperationError: If there is no file.
        """
        if self._adapter is None:
            raise CADOperationError("read", "no file is open in the page")
        return self._adapter

    async def receive(self, request: Request, name: str) -> None:
        """Open what the browser sends. After an error, the previous file stays.

        Raises:
            CADOperationError: If it is not a drawing, or it cannot be read.
        """
        name = PureWindowsPath(name).name
        suffix = PureWindowsPath(name).suffix.lower()
        if suffix not in _TYPES:
            raise CADOperationError("open", "only DWG and DXF files can be opened")
        with tempfile.TemporaryDirectory(prefix="multicad_") as folder:
            path = Path(folder) / f"drawing{suffix}"
            size = 0
            with path.open("wb") as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_SIZE:
                        reason = f"the file has more than {MAX_SIZE >> 20} MB"
                        raise CADOperationError("open", reason)
                    file.write(chunk)
            await run_in_threadpool(self._open, path, name)

    def open_path(self, path: Path) -> None:
        """Open a file of this computer, with what it links. It is only read.

        Raises:
            CADOperationError: If it is not a drawing, or it cannot be read.
        """
        self.path = path
        if path.suffix.lower() not in _TYPES:
            raise CADOperationError("open", "only DWG and DXF files can be opened")
        try:
            if path.stat().st_size > MAX_SIZE:
                reason = f"the file has more than {MAX_SIZE >> 20} MB"
                raise CADOperationError("open", reason)
        except OSError as e:
            raise CADOperationError("open", f"{path.name} cannot be read: {e}") from e
        self._open(path, path.name, path.parent)

    def _open(self, path: Path, name: str, folder: Optional[Path] = None) -> None:
        from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter  # Slow to load

        adapter = EzdxfAdapter()
        adapter.open_drawing(str(path))
        adapter.document.Name = name
        adapter.document.links_from = folder
        details = {
            "name": name,
            "warning": adapter.document.warning,
            **read_details(adapter, []),
        }
        with self.lock:
            self._adapter, self.details, self._plans = adapter, details, {}
        logger.info(f"The page shows the file {name}")

    def plan(self, layout: Optional[str]) -> Dict[str, Any]:
        """Return the model or a layout. Each one is prepared once."""
        with self.lock:
            plan = self._plans.get(layout) or self.adapter.get_plan(layout)
            self._plans[layout] = plan
            return plan
