"""Finds the external references of a drawing, to show them in the page.

The drawing gives their paths, their places and the state of their layers. What they have
is read from their own files, which are never written.
"""

import logging
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, Iterable, NamedTuple, Optional

from ezdxf.layouts import BlockLayout

from multicad_mcp.adapters.dxf.base import DxfDocument
from multicad_mcp.adapters.dxf.trace import Trace
from multicad_mcp.adapters.dxf.traces import read_traces

logger = logging.getLogger(__name__)

_LOADED = 32  # Flag of a block


class Link(NamedTuple):
    """An external reference, as the main drawing has it."""

    path: Optional[Path]  # None if it is not found
    is_loaded: bool  # Or the user does not want to see it


def find_file(folder: Path, name: str) -> Optional[Path]:
    """Look for a linked file where the CAD does: its path and the drawing folder."""
    path = PureWindowsPath(name)
    if not path.name:
        return None
    for candidate in (folder / path, folder / path.name):
        try:
            if candidate.is_file():
                return candidate.resolve()
        except OSError:  # Such as a drive that is not connected
            continue
    return None


class References:
    """The references of a drawing. Their files are only read when they are seen."""

    def __init__(self, document: DxfDocument) -> None:
        self.folder = document.links_from
        self.needs_converter = False  # For some of them
        self._traces: Dict[str, Optional[Trace]] = {}
        blocks = [block for block in document.drawing.blocks if _is_reference(block)]
        # A file may not say which ones are loaded: the DWG converter loses it
        says_loaded = document.is_cad_copy or any(map(_is_loaded, blocks))
        self.links: Dict[str, Link] = {}
        for block in blocks:
            if self.folder is None:
                break
            path = find_file(self.folder, _definition(block).dxf.get("xref_path", ""))
            if path is None:
                logger.warning(f"The file of the reference {block.name} is not found")
            is_loaded = not says_loaded or _is_loaded(block)
            self.links[block.name.lower()] = Link(path, is_loaded)

    def is_known(self, name: str) -> bool:
        """Return whether its file has been read, or it is not going to be."""
        link = self.links.get(name.lower())
        is_read = name.lower() in self._traces
        return is_read or link is None or link.path is None or not link.is_loaded

    def read(self, names: Iterable[str]) -> None:
        """Read the files of some references, several at a time."""
        paths = {name.lower(): self.links[name.lower()].path for name in names}
        traces = read_traces({path for path in paths.values() if path})
        for name, path in paths.items():
            trace = traces[path] if path else None
            if isinstance(trace, Exception):
                logger.warning(f"The reference {name} is not shown: {trace}")
                self.needs_converter |= "install_cadcraft" in str(trace)
            self._traces[name] = trace if isinstance(trace, Trace) else None

    def trace(self, name: str) -> Optional[Trace]:
        """Return what a reference draws, or None."""
        return self._traces.get(name.lower())

    def is_missing(self, name: str) -> bool:
        """Return whether the CAD shows a reference, and it is not known here."""
        link = self.links.get(name.lower())
        if link is None:  # The CAD leaves out the overlays that are inside others
            return self.folder is None
        return link.path is None or (link.is_loaded and self.trace(name) is None)


def _definition(block: BlockLayout) -> Any:
    return block.block


def _is_loaded(block: BlockLayout) -> bool:
    return bool(_definition(block).dxf.flags & _LOADED)


def _is_reference(block: BlockLayout) -> bool:
    return bool(block.block and (block.block.is_xref or block.block.is_xref_overlay))
