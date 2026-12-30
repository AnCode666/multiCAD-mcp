"""Questions about a DXF drawing."""

from collections import Counter, defaultdict
from typing import Any, Callable, Dict, List, Tuple

from ezdxf import bbox

from multicad_mcp.adapters.dxf.base import DxfBase
from multicad_mcp.adapters.dxf.outlines import (
    arc_length,
    contains,
    is_flat_polyline,
    polyline_vertices,
)
from multicad_mcp.adapters.mixins.audit_mixin import ZERO_LENGTH, rounded
from multicad_mcp.adapters.mixins.entity_data_mixin import drawing_units
from multicad_mcp.adapters.mixins.inspection_mixin import CAD_OBJECT_NAMES
from multicad_mcp.adapters.outline_geometry import outline_length


def _attributes(*names: str) -> Callable[[Any], Tuple[Any, ...]]:
    def read(entity: Any) -> Tuple[Any, ...]:
        values = (entity.dxf.get_default(name) for name in names)
        return tuple(rounded(tuple(v) if hasattr(v, "xyz") else v) for v in values)

    return read


def _line(entity: Any) -> Tuple[Any, ...]:
    """Return both ends in a fixed order: the direction does not matter."""
    return tuple(sorted(_attributes("start", "end")(entity)))


def _polyline(entity: Any) -> Tuple[Any, ...]:
    return rounded((*polyline_vertices(entity), entity.is_closed))


def _insert(entity: Any) -> Tuple[Any, ...]:
    names = ("name", "insert", "xscale", "yscale", "zscale", "rotation")
    texts = tuple(item.dxf.text for item in entity.attribs)
    return (*_attributes(*names)(entity), texts)


def _mtext(entity: Any) -> Tuple[Any, ...]:
    names = ("insert", "char_height", "rotation", "text_direction")
    return (entity.text, *_attributes(*names)(entity))


_GEOMETRY: Dict[str, Callable[[Any], Tuple[Any, ...]]] = {
    "LINE": _line,
    "CIRCLE": _attributes("center", "radius", "extrusion"),
    "ARC": _attributes("center", "radius", "start_angle", "end_angle", "extrusion"),
    "LWPOLYLINE": _polyline,
    "POINT": _attributes("location"),
    "TEXT": _attributes("text", "insert", "align_point", "height", "rotation"),
    "MTEXT": _mtext,
    "INSERT": _insert,
}


def _is_zero_length(entity: Any) -> bool:
    kind = entity.dxftype()
    if kind == "LINE":
        length = entity.dxf.start.distance(entity.dxf.end)
    elif kind == "ARC":
        length = arc_length(entity)
    elif kind == "LWPOLYLINE":
        vertices, bulges, _ = polyline_vertices(entity)
        length = outline_length(vertices, bulges, entity.is_closed) if vertices else 0
    else:
        return False
    return length < ZERO_LENGTH


class DxfInspectionMixin(DxfBase):
    """Mixin for questions about the drawing. Same results as with a CAD."""

    def get_drawing_summary(self) -> Dict[str, Any]:
        """Describe model space: units, extents, types and layers."""
        units, metres = drawing_units(self.document)
        entities = list(self._model)
        types = Counter(
            entity.dxftype() if entity.dxftype() in CAD_OBJECT_NAMES else "OTHER"
            for entity in entities
        )
        on_layer = Counter(entity.dxf.layer.lower() for entity in entities)
        layers = self.document.Layers
        frozen = {layer.Name.lower() for layer in layers if layer.Freeze}
        box = bbox.extents(e for e in entities if e.dxf.layer.lower() not in frozen)
        return {
            "name": self.document.Name,
            "units": units,
            "metres": metres,
            "space": "Model",
            "extents": (tuple(box.extmin), tuple(box.extmax)) if box.has_data else None,
            "entities": len(entities),
            "types": dict(types),
            "layers": {layer.Name: on_layer[layer.Name.lower()] for layer in layers},
        }

    def find_outlines_at(self, x: float, y: float) -> List[str]:
        """Return the closed polylines and circles of model space around a point."""
        return [
            str(entity.dxf.handle)
            for entity in self._model
            if (entity.dxftype() == "CIRCLE" or is_flat_polyline(entity))
            and contains(entity, x, y)
        ]

    def audit_drawing(self) -> Dict[str, Any]:
        """Look for zero-length entities, duplicates and entities on layer 0."""
        total = 0
        zero_length: List[str] = []
        layer_0: List[str] = []
        groups: Dict[Tuple[Any, ...], List[str]] = defaultdict(list)
        for space in self._dxf.layouts:
            for entity in space:
                total += 1
                handle, kind = str(entity.dxf.handle), entity.dxftype()
                layer = entity.dxf.layer.lower()
                if layer == "0" and kind != "VIEWPORT":  # Every layout has viewports
                    layer_0.append(handle)
                if _is_zero_length(entity):
                    zero_length.append(handle)
                elif kind in _GEOMETRY:
                    key = (space.name, kind, layer, _GEOMETRY[kind](entity))
                    groups[key].append(handle)
        return {
            "entities": total,
            "zero_length": zero_length,
            "duplicates": [handles for handles in groups.values() if len(handles) > 1],
            "layer_0": layer_0,
            "unreadable": [],
        }
