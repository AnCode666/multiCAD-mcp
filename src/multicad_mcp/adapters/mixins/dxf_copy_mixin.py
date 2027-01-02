"""
DXF copy mixin for AutoCAD adapter.

Some questions are answered by the DXF adapter, on a temporary copy that the CAD writes.
It is faster than reading each entity, and the result is the same with every CAD: for
instance, AutoCAD only gives the crossings with the rectangle around a block.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from multicad_mcp.adapters.mixins.entity_data_mixin import drawing_units
from multicad_mcp.adapters.mixins.utility_mixin import SelectionSetManager
from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.constants import SELECTION_SET_ALL, SS_DXF_COPY

if TYPE_CHECKING:
    from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter


class DxfCopyMixin:
    """Mixin for what is computed on a copy. The open drawing does not change."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...

    def _dxf_copy(self, operation: str) -> "EzdxfAdapter":
        """Return an adapter with a copy of the drawing, with the same handles.

        Raises:
            CADOperationError: If the CAD did not write the copy.
        """
        from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter  # Slow to load

        document = self._get_document(operation)
        copy = EzdxfAdapter()
        with tempfile.TemporaryDirectory(prefix="multicad_") as folder:
            path = Path(folder) / "copy.dxf"
            with SelectionSetManager(document, SS_DXF_COPY) as selection:
                selection.Select(SELECTION_SET_ALL)
                if selection.Count:
                    # The CAD adds the extension
                    document.Export(str(path.with_suffix("")), "DXF", selection)
                    if not path.exists():
                        reason = "the CAD did not write a DXF copy"
                        raise CADOperationError(operation, reason)
                    copy.open_drawing(str(path))
        copy.document.Name = document.Name
        # Without a folder, only the full paths of the links are found
        copy.document.is_cad_copy = True
        copy.document.links_from = path.parent
        if document.FullName:
            copy.document.links_from = Path(document.Path)
        return copy

    def find_intersections(
        self, handles: Optional[List[str]] = None, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """Find where some entities of model space cross or touch each other."""
        copy = self._dxf_copy("intersections")
        return copy.find_intersections(handles=handles, layer=layer)

    def find_snap_points(
        self, x: float, y: float, tolerance: float
    ) -> List[Dict[str, Any]]:
        """Return the ends, midpoints and centers of model space near a point."""
        return self._dxf_copy("snap").find_snap_points(x, y, tolerance)

    def measure_envelope(
        self,
        handle: str,
        windows: Optional[str] = None,
        metres: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Measure the sides of a closed outline, and the windows on each one."""
        metres = metres or drawing_units(self._get_document("envelope"))[1]
        return self._dxf_copy("envelope").measure_envelope(handle, windows, metres)

    def reading_copy(self) -> Any:
        """Return a copy that gives all the data of the drawing at once."""
        copy = self._dxf_copy("read")
        # The CAD does not write a drawing without entities, and that one is fast to read
        return copy if copy.document.FullName else self

    def get_plan(self, layout: Optional[str] = None) -> Dict[str, Any]:
        """Return the model, or a layout, for the web page of the dashboard."""
        return self._dxf_copy("plan").get_plan(layout)
