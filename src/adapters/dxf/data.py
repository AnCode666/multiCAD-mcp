"""Areas, custom data and tables of the DXF adapter."""

import json
import logging
from collections import Counter
from typing import Any, Callable, Dict, List, Optional

from adapters.dxf.base import DxfBase, object_name
from adapters.dxf.layers import color_name
from adapters.dxf.outlines import (
    arc_length,
    is_flat_polyline,
    measure,
    polyline_vertices,
)
from adapters.mixins.entity_data_mixin import (
    METADATA_APP,
    XDATA_TEXT,
    drawing_units,
    update_metadata,
)
from adapters.mixins.export_mixin import ExportMixin
from adapters.outline_geometry import outline_area, outline_length
from core import CADOperationError

logger = logging.getLogger(__name__)

_COUNTED_TYPES = {
    "LINE": "Line",
    "LWPOLYLINE": "Polyline",
    "POLYLINE": "Polyline2D",
    "CIRCLE": "Circle",
    "ARC": "Arc",
    "TEXT": "Text",
    "MTEXT": "MText",
    "INSERT": "Block",
    "SPLINE": "Spline",
    "ELLIPSE": "Ellipse",
    "HATCH": "Hatch",
    "DIMENSION": "Dimension",
}
_PROGRESS_INTERVAL = 1000


def _read_metadata(entity: Any) -> Dict[str, Any]:
    if not entity.has_xdata(METADATA_APP):
        return {}
    tags = entity.get_xdata(METADATA_APP)
    text = "".join(tag.value for tag in tags if tag.code == XDATA_TEXT)
    return json.loads(text) if text else {}


def _measures(entity: Any) -> Dict[str, float]:
    kind = entity.dxftype()
    length = area = radius = around = 0.0
    if kind == "LINE":
        length = entity.dxf.start.distance(entity.dxf.end)
    elif kind == "CIRCLE":
        radius = entity.dxf.radius
        area, around = measure(entity)[0], measure(entity)[1] or 0.0
    elif kind == "ARC":
        radius = entity.dxf.radius
        length = around = arc_length(entity)
    elif is_flat_polyline(entity):
        vertices, bulges, _ = polyline_vertices(entity)
        if vertices:
            length = outline_length(vertices, bulges, entity.is_closed)
            if not entity.is_closed:
                bulges = [*bulges[:-1], 0.0]
            area = outline_area(vertices, bulges)
    return {
        "Length": round(length, 3),
        "Area": round(area, 3),
        "Radius": round(radius, 3),
        "Circumference": round(around, 3),
    }


class DxfDataMixin(DxfBase, ExportMixin):
    """Mixin for data. The Excel file is written as with a CAD."""

    def measure_areas(
        self, handles: Optional[List[str]] = None, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """Measure closed entities, given by handle or by their layer in model space.

        Same result as with a CAD. The areas of splines, and of hatches with curves
        that are not arcs, are approximate.

        Raises:
            CADOperationError: If the layer does not exist.
        """
        units, metres = drawing_units(self.document)
        skipped: Dict[str, List[str]] = {}
        if layer:
            name = layer.strip().lower()
            if not self._dxf.layers.has_entry(name):
                raise CADOperationError("area", f"there is no layer '{layer}'")
            handles = [e.dxf.handle for e in self._model if e.dxf.layer.lower() == name]

        def read(entity: Any) -> Dict[str, Any]:
            if layer and entity.dxftype() == "HATCH":
                raise ValueError("hatch, measured only by handle")
            area, perimeter = measure(entity)
            return {
                "handle": entity.dxf.handle,
                "layer": entity.dxf.layer,
                "type": object_name(entity),
                "area": area,
                "perimeter": perimeter,
            }

        items = list(self._for_each(handles or [], read, skipped).values())
        return {"units": units, "metres": metres, "items": items, "skipped": skipped}

    def set_entity_metadata(
        self, handles: List[str], values: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Add custom data to entities, in the same format as with a CAD.

        Returns:
            Dictionary with ``metadata`` (handle -> all its data) and ``skipped``
            (reason -> handles).
        """
        if not self._dxf.appids.has_entry(METADATA_APP):
            self._dxf.appids.add(METADATA_APP)

        def update(entity: Any) -> Dict[str, Any]:
            data, chunks = update_metadata(_read_metadata(entity), values)
            if chunks:
                entity.set_xdata(METADATA_APP, [(XDATA_TEXT, text) for text in chunks])
            else:
                entity.discard_xdata(METADATA_APP)
            return data

        skipped: Dict[str, List[str]] = {}
        metadata = self._for_each(handles, update, skipped, editing=True)
        return {"metadata": metadata, "skipped": skipped}

    def get_entity_metadata(self, handles: List[str]) -> Dict[str, Any]:
        """Return the custom data of some entities, and the ``skipped`` ones."""
        skipped: Dict[str, List[str]] = {}
        metadata = self._for_each(handles, _read_metadata, skipped)
        return {"metadata": metadata, "skipped": skipped}

    def get_entity_counts(self) -> Dict[str, int]:
        """Return how many entities there are of the most common types."""
        counts = Counter(entity.dxftype() for entity in self._all_entities())
        return {
            name: counts[kind] for kind, name in _COUNTED_TYPES.items() if counts[kind]
        }

    def extract_drawing_data(
        self,
        only_selected: bool = False,
        limit: int = 500,
        offset: int = 0,
        entity_type: Optional[str] = None,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Return a row for each entity of model space. A limit of 0 means all."""
        entities: List[Any] = (
            [self._entity(handle) for handle in self.get_selected_entity_handles()]
            if only_selected
            else list(self._model)
        )
        if entity_type:
            entities = [e for e in entities if e.dxftype() == entity_type.upper()]
        entities = entities[offset : offset + limit if limit > 0 else None]
        rows = []
        for number, entity in enumerate(entities, 1):
            color = entity.dxf.color
            rows.append(
                {
                    "Handle": entity.dxf.handle,
                    "ObjectType": object_name(entity),
                    "Layer": entity.dxf.layer,
                    "Color": "ByLayer" if color == 256 else color_name(color),
                    **_measures(entity),
                    "Name": entity.dxf.name if entity.dxftype() == "INSERT" else "",
                }
            )
            done = number == len(entities) or number % _PROGRESS_INTERVAL == 0
            if progress_callback and done:
                progress_callback(number, len(entities))
        return rows
