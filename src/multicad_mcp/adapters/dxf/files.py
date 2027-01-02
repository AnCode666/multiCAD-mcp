"""Files, saved view and output of the DXF adapter."""

import logging
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, ContextManager, Dict, List, Optional

import ezdxf
from ezdxf import zoom
from ezdxf.document import Drawing
from ezdxf.layouts import Paperspace

from multicad_mcp.adapters.dxf.base import DxfBase, DxfDocument, unavailable
from multicad_mcp.adapters.dxf.dwg import convert
from multicad_mcp.adapters.dxf.layouts import active_layout
from multicad_mcp.adapters.dxf.links import load_references
from multicad_mcp.adapters.dxf.plot import write_pdf, write_sheet, write_svg
from multicad_mcp.adapters.dxf.web_plan import build_plan
from multicad_mcp.adapters.mixins.file_mixin import FileMixin
from multicad_mcp.adapters.mixins.plot_mixin import DEFAULT_PAPER, PAPER_SIZES
from multicad_mcp.core import CADInterface, CADOperationError, Coordinate

logger = logging.getLogger(__name__)


class DxfFileMixin(DxfBase, FileMixin):
    """Mixin for DXF files. The path of a saved file is chosen as with a CAD."""

    if TYPE_CHECKING:

        def _sheet_operation(self, operation: str) -> ContextManager[None]: ...

        def _paper_layout(self, name: str) -> Paperspace: ...

    document: DxfDocument
    _documents: List[DxfDocument]

    @property
    def warning(self) -> str:
        """What the active drawing lost when it was converted from or to DWG."""
        return self.document.warning

    def _new_document(self) -> DxfDocument:
        names = {document.Name for document in self._documents}
        number = 1
        while f"Drawing{number}.dxf" in names:
            number += 1
        document = DxfDocument.new(f"Drawing{number}.dxf")
        self._documents.append(document)
        return document

    def _activate(self, document: DxfDocument) -> None:
        self.document = document
        self._selected = []

    def new_drawing(self) -> bool:
        """Create a blank drawing and make it the active one."""
        self._activate(self._new_document())
        return True

    @staticmethod
    def _read(path: Path) -> Drawing:
        try:
            return ezdxf.readfile(path)
        except (OSError, ezdxf.DXFError, UnicodeDecodeError) as e:
            raise CADOperationError("open", f"{path} cannot be read: {e}") from e

    def open_drawing(self, filepath: str) -> bool:
        """Open a DXF or DWG file, or go to it if it is already open.

        A DWG is converted, and what is saved later is always another file.

        Raises:
            CADOperationError: If the file cannot be read.
        """
        path = Path(filepath).expanduser().resolve()
        for document in self._documents:
            if path == (document.file or document.original):
                self._activate(document)
                return True
        if path.suffix.lower() == ".dwg":
            with tempfile.TemporaryDirectory() as folder:
                converted = Path(folder) / "drawing.dxf"
                warning = convert(path, converted, "open")
                document = DxfDocument(self._read(converted), path.name)
            document.original, document.warning = path, warning
        else:
            document = DxfDocument(self._read(path), path.name, path)
        self._documents.append(document)
        self._activate(document)
        return True

    def save_drawing(
        self,
        filepath: str = "",
        filename: str = "",
        format: str = "",
        paper: str = "",
        overwrite: bool = False,
    ) -> Optional[str]:
        """Save the drawing as DXF, DWG or PDF, in the same folder as with a CAD.

        Raises:
            CADOperationError: If the format is not available or cannot be written.
        """
        if self.document.original and not (self.document.file or filepath or filename):
            format = format or "dwg"  # As it was opened
        return super().save_drawing(filepath, filename, format, paper, overwrite)

    def _plot_pdf(self, document: Any, target: Path, paper: str) -> None:
        layout = active_layout(document.drawing)
        if layout is not None and not paper:
            try:
                write_sheet(document.drawing, target, layout)
            except ValueError as e:
                raise CADOperationError("save", f"{e}. Say the paper to fit it") from e
            return
        paper = paper or DEFAULT_PAPER
        if paper.upper() not in PAPER_SIZES:
            known = ", ".join(PAPER_SIZES)
            raise CADOperationError("save", f"unknown paper '{paper}'. Use: {known}")
        write_pdf(document.drawing, target, paper.upper(), layout)

    def get_open_drawings(self) -> list:
        """Return the names of the open drawings."""
        return [document.Name for document in self._documents]

    def switch_drawing(self, drawing_name: str) -> bool:
        """Make another open drawing the active one."""
        for document in self._documents:
            if document.Name.lower() == drawing_name.strip().lower():
                self._activate(document)
                return True
        return False

    def close_drawing(self, save_changes: Optional[bool] = None) -> bool:
        """Close the active drawing. There is always one open: if needed, a blank one.

        Raises:
            CADOperationError: If it is not said what to do with the changes, or they
                are to be saved and it has no file yet.
        """
        document = self.document
        # shortcut: a DXF does not say if it changed, so ask unless it is blank
        if document.file is not None or len(self._model) or save_changes:
            self._check_changes(save_changes, document.file is not None)
        if save_changes:
            document.Save()
        self._documents.remove(document)
        self._activate(self._documents[-1] if self._documents else self._new_document())
        return True

    # The view is the one that a CAD shows when it opens the file

    def zoom_extents(self) -> bool:
        """Save a view with the whole drawing."""
        if not len(self._model):
            return False
        zoom.extents(self._model, factor=1.05)
        return True

    def zoom_window(self, corner1: Coordinate, corner2: Coordinate) -> None:
        """Save a view with the rectangle between two corners."""
        points = [CADInterface.normalize_coordinate(p) for p in (corner1, corner2)]
        zoom.window(self._model, *points)

    def zoom_center(self, center: Coordinate, height: Optional[float] = None) -> None:
        """Save a view around a point."""
        size = height or self._dxf.header.get("$VIEWSIZE", 0) or 1000.0
        point = CADInterface.normalize_coordinate(center)
        zoom.center(self._model, point, (size * 1.5, size))

    def set_view_preset(self, preset: str) -> None:
        """Fail: only a CAD has 3D views."""
        raise unavailable("set_view_preset")

    def set_visual_style(self, style: str) -> None:
        """Fail: only a CAD has visual styles."""
        raise unavailable("set_visual_style")

    def refresh_view(self) -> bool:
        """Do nothing: there is no window."""
        return True

    def export_view(self) -> Dict[str, str]:
        """Write the drawing as SVG.

        Returns:
            Dictionary with ``path``.
        """
        path = Path(
            self.resolve_export_path(f"{Path(self.document.Name).stem}.svg", "images")
        )
        write_svg(self._dxf, path)
        return {"path": str(path)}

    def reading_copy(self) -> Any:
        """Return this adapter, which is fast enough."""
        return self

    def get_plan(self, layout: Optional[str] = None) -> Dict[str, Any]:
        """Return the model, or a layout, for the web page of the dashboard.

        Raises:
            CADOperationError: If the layout is not there.
        """
        document = self.document
        if document.links_from and not document.has_links:
            document.needs_converter = load_references(document, document.links_from)
            document.has_links = True
        if layout is None:
            return build_plan(document)
        with self._sheet_operation("plan"):
            sheet = self._paper_layout(layout)
        return build_plan(document, sheet)

    def get_screenshot(self) -> Dict[str, str]:
        """Fail: there is no window."""
        raise unavailable("screenshot", "Use export_view")

    def undo(self, count: int = 1) -> bool:
        """Fail: there is no history."""
        raise unavailable("undo", "Close the drawing without saving to discard changes")

    def redo(self, count: int = 1) -> bool:
        """Fail: there is no history."""
        raise unavailable("redo")
