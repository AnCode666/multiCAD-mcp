"""Labels and dimensions of the DXF adapter."""

from statistics import median
from typing import Any, Dict, List, Optional, Tuple

from multicad_mcp.adapters.dxf.data import DxfDataMixin
from multicad_mcp.adapters.dxf.drawing import DxfDrawingMixin
from multicad_mcp.adapters.dxf.outlines import Outline, read_outline
from multicad_mcp.adapters.mixins.annotation_mixin import overall_sides, room_name
from multicad_mcp.adapters.mixins.entity_data_mixin import drawing_units
from multicad_mcp.adapters.outline_geometry import (
    Vertex,
    flatten,
    label_point,
    outer_sides,
)
from multicad_mcp.core import CADOperationError

_MIDDLE_CENTER = 5


class DxfAnnotationMixin(DxfDrawingMixin, DxfDataMixin):
    """Mixin for labels and dimensions of closed outlines."""

    def label_outlines(
        self,
        handles: List[str],
        height: Optional[float] = None,
        layer: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Write the name and the area of closed polylines and circles inside them.

        Same result as with a CAD, but the area is a plain text: it does not change
        when the outline does.
        """
        layer = self._annotation_layer("label", layer)
        metres = drawing_units(self.document)[1]
        skipped: Dict[str, List[str]] = {}

        def find_place(entity: Any) -> Tuple[Vertex, float, float]:
            vertices, bulges, elevation = self._model_outline(entity)
            place = label_point(flatten(vertices, bulges))
            if place is None:
                raise ValueError("it has no area")
            return (*place, elevation)

        places = self._for_each(handles, find_place, skipped)
        if not places:
            return {"labels": {}, "height": height, "skipped": skipped}
        areas = {
            i["handle"]: i["area"] for i in self.measure_areas(list(places))["items"]
        }
        metadata = self.get_entity_metadata(list(places))["metadata"]
        text_height = height or median(place[1] for place in places.values()) / 8

        labels = {}
        for handle, ((x, y), _clearance, z) in places.items():
            area = areas[handle] * (metres or 1) ** 2
            text = f"{area:.2f} m²" if metres else f"{area:.2f}"
            name = room_name(metadata.get(handle, {}))
            label = self._model.add_mtext(
                f"{name}\\P{text}" if name else text,
                dxfattribs={
                    "layer": layer,
                    "char_height": text_height,
                    "attachment_point": _MIDDLE_CENTER,
                    "insert": (x, y, z),
                },
            )
            labels[handle] = str(label.dxf.handle)
        return {"labels": labels, "height": text_height, "skipped": skipped}

    def dimension_outlines(
        self,
        handles: List[str],
        by_side: bool = False,
        offset: Optional[float] = None,
        height: Optional[float] = None,
        layer: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dimension closed polylines and circles outside. Same result as with a CAD."""
        layer = self._annotation_layer("dimension_outline", layer)
        style = self._dxf.dimstyles.get(self._dimension_style()).dxf
        style_height = style.get_default("dimtxt")
        style_scale = style.get_default("dimscale") or 1
        distance = offset or 3 * (height or style_height * style_scale)
        scale = height / style_height if height else None
        arcs: Dict[str, int] = {}
        skipped: Dict[str, List[str]] = {}

        def draw(entity: Any) -> List[str]:
            vertices, bulges, z = self._model_outline(entity)
            polygon = flatten(vertices, bulges)
            if label_point(polygon) is None:
                raise ValueError("it has no area")
            sides, curved = overall_sides(polygon), 0
            if by_side:
                sides, curved = outer_sides(vertices, bulges)
            if not sides:
                raise ValueError("it has no straight sides")
            if curved:
                arcs[str(entity.dxf.handle)] = curved
            # The outside is at the right of each side
            return [
                self._add_dimension(
                    (*start, z), (*end, z), -distance, "<>", {"layer": layer}, scale
                )
                for start, end in sides
            ]

        dimensions = self._for_each(handles, draw, skipped)
        return {"dimensions": dimensions, "arcs": arcs, "skipped": skipped}

    def _model_outline(self, entity: Any) -> Outline:
        if entity.get_layout() is not self._model:
            raise ValueError("it is not in model space")
        outline = read_outline(entity)
        if entity.dxf.extrusion.z < 1 - 1e-6 and entity.dxftype() != "CIRCLE":
            raise ValueError("it is mirrored or tilted in 3D")
        return outline

    def _annotation_layer(self, operation: str, name: Optional[str]) -> str:
        """Return the layer for the annotations, and create it if needed."""
        layer = self._use_layer(name or self._dxf.header.get("$CLAYER", "0"))
        if layer.lower() in self._locked_layers():
            raise CADOperationError(operation, f"the layer '{layer}' is locked")
        return layer
