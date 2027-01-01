"""Layouts of the DXF adapter."""

from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

import ezdxf
from ezdxf import bbox
from ezdxf.layouts import Paperspace

from multicad_mcp.adapters.dxf.base import DxfBase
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
    paper_size,
    placed_sheet,
)
from multicad_mcp.core import CADOperationError

_INCHES, _MILLIMETRES = 0, 1
_TOP_VIEW_LOCKED = 0x4000 | 0x8000 | 0x20  # Locked scale, on, and with an UCS icon


def read_sheet(layout: Paperspace) -> Sheet:
    """Return the sheet of the page setup of a layout.

    Raises:
        ValueError: If it is not in millimetres.
    """
    if layout.dxf.plot_paper_units != _MILLIMETRES:
        raise ValueError(f"the page setup of '{layout.name}' is not in millimetres")
    return _sheet(layout)


def read_paper(layout: Paperspace) -> Optional[Box]:
    """Return the paper of a layout in its own units, or None without a page setup."""
    page = layout.dxf
    if page.paper_width <= 0 or page.paper_height <= 0:
        return None
    sheet = _sheet(layout)
    # The page setup is always in millimetres
    unit = 1 / 25.4 if page.plot_paper_units == _INCHES else 1.0
    if page.scale_numerator > 0 and page.scale_denominator > 0:
        unit *= page.scale_denominator / page.scale_numerator
    left, bottom = sheet.place(0, 0)
    right, top = sheet.place(sheet.width, sheet.height)
    return (left * unit, bottom * unit, right * unit, top * unit)


def _sheet(layout: Paperspace) -> Sheet:
    page = layout.dxf
    return placed_sheet(
        (page.paper_width, page.paper_height),
        (page.left_margin, page.bottom_margin, page.right_margin, page.top_margin),
        page.plot_rotation,
        (page.plot_origin_x_offset, page.plot_origin_y_offset),
    )


def active_layout(drawing: Any) -> Optional[Paperspace]:
    """Return the layout that a CAD shows when it opens the drawing, or None."""
    if drawing.header.get("$TILEMODE", 1):
        return None
    layout: Paperspace = drawing.layouts.active_layout()
    return layout


class DxfLayoutMixin(DxfBase, SheetMixin):
    """Mixin for layouts."""

    @contextmanager
    def _sheet_operation(self, operation: str) -> Iterator[None]:
        try:
            yield
        except (ValueError, ezdxf.DXFError) as e:
            raise CADOperationError(operation, str(e)) from e

    def _paper_layout(self, name: str) -> Paperspace:
        for layout in self._dxf.layouts:
            if layout.name.lower() == name.strip().lower():
                if not isinstance(layout, Paperspace):
                    raise ValueError("it is the model, not a layout")
                return layout
        raise ValueError(f"there is no layout '{name}'")

    def list_layouts(self) -> List[Dict[str, Any]]:
        """Return the layouts in the order of their tabs, with the model first."""
        active = active_layout(self._dxf) or self._model
        layouts = [
            self._dxf.layouts.get(n) for n in self._dxf.layouts.names_in_taborder()
        ]
        return [
            {
                "name": layout.name,
                "active": layout is active,
                "model": layout is self._model,
            }
            for layout in layouts
        ]

    def activate_layout(self, name: str) -> None:
        """Choose the layout that a CAD shows when it opens the file, or "Model".

        Raises:
            CADOperationError: If there is no such layout.
        """
        with self._sheet_operation("activate_layout"):
            if name.strip().lower() != "model":
                layout = self._paper_layout(name)
                self._dxf.layouts.set_active_layout(layout.name)
            self._dxf.header["$TILEMODE"] = int(name.strip().lower() == "model")

    def delete_layout(self, name: str) -> None:
        """Delete a layout with everything on it.

        Raises:
            CADOperationError: If there is no such layout, or it is the model or the only
                one.
        """
        with self._sheet_operation("delete_layout"):
            layout = self._paper_layout(name)
            was_active = layout is active_layout(self._dxf)
            self._dxf.layouts.delete(layout.name)
            if was_active:
                self._dxf.header["$TILEMODE"] = 1

    def _unit_metres(self) -> Optional[float]:
        return drawing_units(self.document)[1]

    def _model_box(self) -> Optional[Box]:
        box = bbox.extents(self._model, fast=True)
        if not box.has_data:
            return None
        return box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y

    def _add_sheet(self, name: str, paper: str, landscape: bool) -> None:
        self._previous = (
            self._dxf.layouts.active_layout().name,
            self._dxf.header.get("$TILEMODE", 1),
        )
        layout = self._dxf.layouts.new(name)
        # The plotters of the CADs only have A0 in portrait
        turned = paper == "A0" and landscape
        size = paper_size(paper, "landscape" if landscape != turned else "portrait")
        layout.page_setup(
            size=size, rotation=int(turned), name=f"ISO_full_bleed_{paper}"
        )
        if turned:
            layout.dxf.limmax = (size[1], size[0])
        self.activate_layout(name)

    def _discard_sheet(self, name: str) -> None:
        if name in self._dxf.layouts:
            active, tile_mode = self._previous
            self._dxf.layouts.set_active_layout(active)
            self._dxf.header["$TILEMODE"] = tile_mode
            self._dxf.layouts.delete(name)

    def _sheet(self, name: str) -> Sheet:
        return read_sheet(self._paper_layout(name))

    def _has_title(self, name: str) -> bool:
        return any(
            text.dxf.layer.lower() == SHEET_LAYER.lower()
            and text.dxf.text.startswith(SCALE_LABEL)
            for text in self._paper_layout(name).query("TEXT")
        )

    def _draw_on_sheet(self, name: str, drawing: Drawing) -> None:
        layout = self._paper_layout(name)
        sheet = read_sheet(layout)
        style = {"layer": self._use_layer(SHEET_LAYER)}
        for line in drawing.lines:
            points = [sheet.place(*point) for point in line]
            layout.add_lwpolyline(points, close=len(line) > 2, dxfattribs=style)
        for text, x, y, height in drawing.texts:
            item = layout.add_text(text, height=height, dxfattribs=style)
            item.set_placement(sheet.place(x, y))

    def _add_window(self, name: str, room: Rect, center: Vertex, factor: float) -> str:
        layout = self._paper_layout(name)
        is_new = not self._dxf.layers.has_entry(VIEWPORT_LAYER)
        layer = self._use_layer(VIEWPORT_LAYER)
        if is_new:
            self._dxf.layers.get(layer).dxf.plot = 0
        viewport = layout.add_viewport(
            center=read_sheet(layout).place(room.x, room.y),
            size=(room.width, room.height),
            view_center_point=center,
            view_height=room.height / factor,
            dxfattribs={"layer": layer, "flags": _TOP_VIEW_LOCKED},
        )
        self.activate_layout(name)
        return str(viewport.dxf.handle)
