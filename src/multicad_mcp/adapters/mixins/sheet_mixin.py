"""
Sheet mixin, shared by all the adapters.

Creates the sheets of the layouts. Each adapter only says how to draw on them.
"""

from typing import TYPE_CHECKING, Any, ContextManager, Dict, List, Optional

from multicad_mcp.adapters.sheets import (
    Box,
    Drawing,
    Rect,
    Sheet,
    Vertex,
    check_inside,
    check_name,
    fitting_scale,
    fitting_warning,
    frame,
    paper_per_unit,
    paper_size,
    title_block,
    viewport_room,
)


class SheetMixin:
    """Mixin for sheets with a frame, a title block and viewports at a scale."""

    if TYPE_CHECKING:

        def list_layouts(self) -> List[Dict[str, Any]]: ...
        def _sheet_operation(self, operation: str) -> ContextManager[None]: ...
        def _unit_metres(self) -> Optional[float]: ...
        def _model_box(self) -> Optional[Box]: ...
        def _add_sheet(self, name: str, paper: str, landscape: bool) -> None: ...
        def _discard_sheet(self, name: str) -> None: ...
        def _sheet(self, name: str) -> Sheet: ...
        def _has_title(self, name: str) -> bool: ...
        def _draw_on_sheet(self, name: str, drawing: Drawing) -> None: ...
        def _add_window(
            self, name: str, room: Rect, center: Vertex, factor: float
        ) -> str: ...

    def create_layout(
        self,
        name: str,
        paper: str = "A3",
        orientation: str = "landscape",
        scale: str = "1:50",
        title: Optional[Dict[str, str]] = None,
        center: Optional[Vertex] = None,
        unit: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a sheet with a frame and the drawing at a scale. It becomes active.

        Args:
            name: Name of the layout.
            paper: From A4 to A0.
            orientation: "landscape" or "portrait".
            scale: Such as "1:50".
            title: ``title``, ``author``, ``date`` and ``sheet_number`` of the title
                block. Without them there is none.
            center: Point of the model at the center. By default, the one of the drawing.
            unit: Unit of the model: mm, cm, m, in or ft. By default, the one of the
                drawing.

        Returns:
            Dictionary with ``name``, ``width``, ``height``, ``viewport`` (handle),
            ``scale``, ``center`` and, if the drawing does not fit, ``warning``.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If it cannot be created. The drawing does not change.
        """
        with self._sheet_operation("create_layout"):
            names = [layout["name"] for layout in self.list_layouts()]
            name = check_name(name, names)
            paper_size(paper, orientation)
            factor = paper_per_unit(scale, self._unit_metres(), unit)
            model = self._model_box()
            try:
                self._add_sheet(name, paper.upper(), orientation.lower() == "landscape")
                sheet = self._sheet(name)
                self._draw_on_sheet(name, frame(sheet))
                if title:
                    fields = {**title, "scale": scale}
                    self._draw_on_sheet(name, title_block(sheet, fields))
                room = viewport_room(sheet, bool(title))
                viewport = self._show(name, room, model, center, factor, scale)
            except Exception:
                self._discard_sheet(name)
                raise
            size = {"width": sheet.width, "height": sheet.height}
            return {"name": name, **size, **viewport}

    def add_viewport(
        self,
        name: str,
        rect: Rect,
        scale: str = "1:50",
        center: Optional[Vertex] = None,
        unit: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Show the model in a rectangle of a layout, which becomes active.

        Args:
            name: Name of the layout.
            rect: Center and size, in millimetres from the lower left corner of the sheet.
            scale: Such as "1:50".
            center: Point of the model at the center. By default, the one of the drawing.
            unit: Unit of the model. By default, the one of the drawing.

        Returns:
            Dictionary with ``viewport`` (handle), ``scale``, ``center`` and, if the
            drawing does not fit, ``warning``.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If it is not possible.
        """
        with self._sheet_operation("add_viewport"):
            room = check_inside(self._sheet(name), Rect(*rect))
            factor = paper_per_unit(scale, self._unit_metres(), unit)
            return self._show(name, room, self._model_box(), center, factor, scale)

    def add_titleblock(self, name: str, fields: Dict[str, str]) -> None:
        """Draw the title block of a layout.

        Args:
            name: Name of the layout.
            fields: ``title``, ``author``, ``date``, ``scale`` and ``sheet_number``.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If there is no such layout, it is too small or it has one.
        """
        with self._sheet_operation("add_titleblock"):
            block = title_block(self._sheet(name), fields)
            if self._has_title(name):
                raise ValueError("the layout already has a title block")
            self._draw_on_sheet(name, block)

    def _show(
        self,
        name: str,
        room: Rect,
        model: Optional[Box],
        center: Optional[Vertex],
        factor: float,
        scale: str,
    ) -> Dict[str, Any]:
        """Add a viewport. Return what it shows."""
        if center is None:
            left, bottom, right, top = model or (0.0, 0.0, 0.0, 0.0)
            center = ((left + right) / 2, (bottom + top) / 2)
        handle = self._add_window(name, room, center, factor)
        result = {"viewport": handle, "scale": scale, "center": list(center)}
        warning = model and fitting_warning(room, model, factor)
        if model and warning:
            paper, real = (float(part) for part in scale.split(":"))
            metres = factor / 1000 * real / paper
            fits_at = fitting_scale(room, model, metres)
            result["warning"] = f"{warning}. It would fit at {fits_at}"
        return result
