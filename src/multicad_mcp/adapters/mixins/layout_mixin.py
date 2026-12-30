"""
Layout mixin for AutoCAD adapter.

Handles the layouts of the drawing, and draws their sheets.
"""

import logging
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Sequence

import pythoncom
import win32com.client

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.adapters.mixins.edit_mixin import com_point
from multicad_mcp.adapters.mixins.entity_data_mixin import drawing_units
from multicad_mcp.adapters.mixins.sheet_mixin import SheetMixin
from multicad_mcp.adapters.sheets import (
    SCALE_LABEL,
    SHEET_LAYER,
    VIEWPORT_LAYER,
    Box,
    Drawing,
    Rect,
    Sheet,
    Vertex,
    placed_sheet,
)
from multicad_mcp.core import CADBusyError, CADOperationError

logger = logging.getLogger(__name__)

_MILLIMETRES = 1
_CUSTOM_SCALE = 1
_BY_LAYER = 256


def com_numbers(values: Sequence[float]) -> Any:
    kind = pythoncom.VT_ARRAY | pythoncom.VT_R8
    return win32com.client.VARIANT(kind, [float(value) for value in values])


def read_sheet(layout: Any) -> Sheet:
    """Return the sheet of the page setup of a layout.

    Raises:
        ValueError: If it is not in millimetres.
    """
    if layout.PaperUnits != _MILLIMETRES:
        raise ValueError(f"the page setup of '{layout.Name}' is not in millimetres")
    low, high = layout.GetPaperMargins()
    return placed_sheet(
        layout.GetPaperSize(), (*low, *high), layout.PlotRotation, layout.PlotOrigin
    )


class LayoutMixin(SheetMixin):
    """Mixin for layouts."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _get_application(self, operation: str = "operation") -> Any: ...
        def _set_up_sheet(self, layout: Any, paper: str, wide: bool) -> None: ...

    @contextmanager
    def _sheet_operation(self, operation: str) -> Iterator[None]:
        """Make a single undo step, and raise the errors of the adapter."""
        document = self._get_document(operation)
        busy_before = busy_timeouts()
        document.StartUndoMark()
        try:
            yield
        except (CADOperationError, CADBusyError):
            raise
        except Exception as e:
            if busy_timeouts() > busy_before:
                raise CADBusyError(operation) from e
            raise CADOperationError(operation, str(e)) from e
        finally:
            document.EndUndoMark()

    def _layout(self, name: str) -> Any:
        for layout in self._get_document("layouts").Layouts:
            if layout.Name.lower() == name.strip().lower():
                return layout
        raise ValueError(f"there is no layout '{name}'")

    def _paper_layout(self, name: str) -> Any:
        layout = self._layout(name)
        if layout.ModelType:
            raise ValueError("it is the model, not a layout")
        return layout

    def list_layouts(self) -> List[Dict[str, Any]]:
        """Return the layouts in the order of their tabs, with the model first.

        Returns:
            Dictionaries with ``name``, ``active`` and ``model`` (bool).

        Raises:
            CADBusyError: If the CAD stays busy.
        """
        document = self._get_document("list_layouts")
        active = document.ActiveLayout.Name
        layouts = sorted(document.Layouts, key=lambda layout: layout.TabOrder)
        return [
            {
                "name": layout.Name,
                "active": layout.Name == active,
                "model": bool(layout.ModelType),
            }
            for layout in layouts
        ]

    def activate_layout(self, name: str) -> None:
        """Go to a layout, or to the model with "Model".

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If there is no such layout.
        """
        with self._sheet_operation("activate_layout"):
            document = self._get_document("activate_layout")
            document.ActiveLayout = self._layout(name)

    def delete_layout(self, name: str) -> None:
        """Delete a layout with everything on it.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If there is no such layout, or it is the model.
        """
        with self._sheet_operation("delete_layout"):
            self._paper_layout(name).Delete()

    def _unit_metres(self) -> Optional[float]:
        return drawing_units(self._get_document("layouts"))[1]

    def _model_box(self) -> Optional[Box]:
        """Return what the model occupies. The CAD only knows it for the active tab."""
        document = self._get_document("layouts")
        previous = document.ActiveLayout
        if not previous.ModelType:
            document.ActiveLayout = next(x for x in document.Layouts if x.ModelType)
        try:
            document.Regen(1)
            low, high = document.GetVariable("EXTMIN"), document.GetVariable("EXTMAX")
        finally:
            if not previous.ModelType:
                document.ActiveLayout = previous
        return None if low[0] > high[0] else (low[0], low[1], high[0], high[1])

    def _add_sheet(self, name: str, paper: str, landscape: bool) -> None:
        document = self._get_document("create_layout")
        self._previous_layout = document.ActiveLayout.Name
        layout = document.Layouts.Add(name)
        document.ActiveLayout = layout  # First: BricsCAD can refuse the plotter if not
        self._set_up_sheet(layout, paper, landscape)
        # The first viewport is the sheet. The CAD can add another when it is activated
        space = document.PaperSpace
        for item in [space.Item(i) for i in range(1, space.Count)]:
            item.Delete()

    def _discard_sheet(self, name: str) -> None:
        """Delete a sheet that could not be finished, if it was created."""
        document = self._get_document("create_layout")
        try:
            layout = self._layout(name)
            document.ActiveLayout = self._layout(self._previous_layout)
            layout.Delete()
        except Exception as e:  # The first error is the one that matters
            logger.warning(f"The layout '{name}' could not be deleted: {e}")

    def _sheet(self, name: str) -> Sheet:
        return read_sheet(self._paper_layout(name))

    def _has_title(self, name: str) -> bool:
        return any(
            item.ObjectName == "AcDbText" and item.TextString.startswith(SCALE_LABEL)
            for item in self._paper_layout(name).Block
            if item.Layer == SHEET_LAYER
        )

    def _sheet_layer(self, name: str, plottable: bool) -> str:
        """Return a layer for the sheets, and create it if needed."""
        layers = self._get_document("layouts").Layers
        for layer in layers:
            if layer.Name.lower() == name.lower():
                return str(layer.Name)
        layer = layers.Add(name)
        layer.Plottable = plottable
        return name

    def _draw_on_sheet(self, name: str, drawing: Drawing) -> None:
        layout = self._paper_layout(name)
        sheet, space = read_sheet(layout), layout.Block
        layer = self._sheet_layer(SHEET_LAYER, True)
        created: List[Any] = []
        try:
            for line in drawing.lines:
                points = [value for point in line for value in sheet.place(*point)]
                item = space.AddLightWeightPolyline(com_numbers(points))
                created.append(item)
                item.Closed = len(line) > 2
            for text, x, y, height in drawing.texts:
                place = com_point((*sheet.place(x, y), 0.0))
                created.append(space.AddText(text, place, height))
            for item in created:
                item.Layer = layer
                item.Color = _BY_LAYER
        except Exception:
            for item in created:
                item.Delete()
            raise

    def _add_window(self, name: str, room: Rect, center: Vertex, factor: float) -> str:
        document = self._get_document("add_viewport")
        layout = self._paper_layout(name)
        layer = self._sheet_layer(VIEWPORT_LAYER, False)
        document.ActiveLayout = layout
        sheet = read_sheet(layout)
        application = self._get_application("add_viewport")
        # AutoCAD does not go into a viewport that is out of the screen
        corners = sheet.place(0, 0), sheet.place(sheet.width, sheet.height)
        application.ZoomWindow(*(com_point((*corner, 0.0)) for corner in corners))
        place = com_point((*sheet.place(room.x, room.y), 0.0))
        viewport = document.PaperSpace.AddPViewport(place, room.width, room.height)
        try:
            viewport.Layer = layer
            viewport.Display(True)
            document.MSpace = True
            try:
                document.ActivePViewport = viewport
                application.ZoomCenter(com_point((*center, 0.0)), room.height / factor)
            finally:
                document.MSpace = False
            viewport.StandardScale = _CUSTOM_SCALE
            viewport.CustomScale = factor
            viewport.DisplayLocked = True  # A zoom inside of it would change the scale
        except Exception:
            viewport.Delete()
            raise
        return str(viewport.Handle)
