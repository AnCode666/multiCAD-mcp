"""
Inspection mixin for AutoCAD adapter.

Answers questions about the drawing without exporting it.
"""

import logging
import math
from typing import Any, Dict, List, Sequence, Tuple, TYPE_CHECKING

import win32com.client.dynamic

from adapters.com_busy import busy_timeouts
from adapters.com_reader import iter_entities
from adapters.mixins.entity_data_mixin import (
    COORDINATES_PER_VERTEX,
    drawing_units,
    is_closed,
    layer_pattern,
    select_in_model,
)
from adapters.mixins.utility_mixin import SelectionSetManager
from core import CADBusyError
from mcp_tools.constants import SS_INSPECTION

logger = logging.getLogger(__name__)

_DXF_TYPE, _DXF_LAYER = 0, 8
# DXF name -> names of the CAD objects
_TYPES = {
    "LINE": ("AcDbLine",),
    "LWPOLYLINE": ("AcDbPolyline",),
    "POLYLINE": (
        "AcDb2dPolyline",
        "AcDb3dPolyline",
        "AcDbPolygonMesh",
        "AcDbPolyFaceMesh",
    ),
    "CIRCLE": ("AcDbCircle",),
    "ARC": ("AcDbArc",),
    "ELLIPSE": ("AcDbEllipse",),
    "SPLINE": ("AcDbSpline",),
    "POINT": ("AcDbPoint",),
    "TEXT": ("AcDbText",),
    "MTEXT": ("AcDbMText",),
    "INSERT": ("AcDbBlockReference", "AcDbMInsertBlock"),
    "HATCH": ("AcDbHatch",),
    "DIMENSION": (
        "AcDbRotatedDimension",
        "AcDbAlignedDimension",
        "AcDb2LineAngularDimension",
        "AcDb3PointAngularDimension",
        "AcDbDiametricDimension",
        "AcDbRadialDimension",
        "AcDbOrdinateDimension",
    ),
    "LEADER": ("AcDbLeader",),
    "MULTILEADER": ("AcDbMLeader",),
    "ACAD_TABLE": ("AcDbTable",),
    "IMAGE": ("AcDbRasterImage",),
    "REGION": ("AcDbRegion",),
    "SOLID": ("AcDbTrace", "AcDbSolid"),
    "3DSOLID": ("AcDb3dSolid",),
    "3DFACE": ("AcDbFace",),
}
_OUTLINES = "LWPOLYLINE,POLYLINE,CIRCLE"

Vertex = Tuple[float, float]


def _in_polygon(x: float, y: float, vertices: Sequence[Vertex]) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(vertices, [*vertices[1:], vertices[0]]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _between_chord_and_arc(
    x: float, y: float, start: Vertex, end: Vertex, bulge: float
) -> bool:
    dx, dy = end[0] - start[0], end[1] - start[1]
    chord = math.hypot(dx, dy)
    if not bulge or not chord:
        return False
    side = dx * (y - start[1]) - dy * (x - start[0])  # Positive at the left
    if side * bulge >= 0:  # A positive bulge is at the right
        return False
    offset = (1 - bulge**2) / (4 * bulge)
    center_x = (start[0] + end[0]) / 2 - dy * offset
    center_y = (start[1] + end[1]) / 2 + dx * offset
    radius = chord * (1 + bulge**2) / (4 * abs(bulge))
    return math.hypot(x - center_x, y - center_y) < radius


def _in_outline(
    x: float, y: float, vertices: Sequence[Vertex], bulges: Sequence[float]
) -> bool:
    """Return whether a point is inside a closed polyline, which can have arcs."""
    inside = _in_polygon(x, y, vertices)
    ends = [*vertices[1:], vertices[0]]
    for start, end, bulge in zip(vertices, ends, bulges):
        if _between_chord_and_arc(x, y, start, end, bulge):
            inside = not inside
    return inside


def _is_near(x: float, y: float, vertices: Sequence[Vertex]) -> bool:
    """Discard most outlines without reading more from the CAD."""
    xs, ys = zip(*vertices)
    # shortcut: covers arcs up to 250 degrees, use the real extents for longer ones
    margin = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    return (
        min(xs) - margin <= x <= max(xs) + margin
        and min(ys) - margin <= y <= max(ys) + margin
    )


def _contains(entity: Any, x: float, y: float) -> bool:
    kind = entity.ObjectName
    if kind == "AcDbCircle":
        center = entity.Center
        return math.hypot(x - center[0], y - center[1]) < entity.Radius
    size = COORDINATES_PER_VERTEX.get(kind)
    if size is None:  # 3D polylines and meshes
        return False
    # shortcut: ignores the normal, transform the points if someone needs tilted ones
    points = entity.Coordinates
    vertices = list(zip(points[::size], points[1::size]))
    if not _is_near(x, y, vertices) or not is_closed(entity, kind):
        return False
    polyline = win32com.client.dynamic.Dispatch(entity.com_object)
    bulges = [polyline.GetBulge(index) for index in range(len(vertices))]
    return _in_outline(x, y, vertices, bulges)


def _can_select_all(document: Any, selection: Any) -> bool:
    """Return whether filters see every entity. BricsCAD skips the locked layers."""
    select_in_model(selection, _DXF_TYPE, "*")
    complete = selection.Count == document.ModelSpace.Count
    selection.Clear()
    return complete


def _count_by_filter(document: Any, selection: Any) -> Tuple[Dict, Dict]:
    def count(code: int, pattern: str) -> int:
        selection.Clear()
        select_in_model(selection, code, pattern)
        return selection.Count

    types = {kind: count(_DXF_TYPE, kind) for kind in _TYPES}
    layers = {
        layer.Name: count(_DXF_LAYER, layer_pattern(layer.Name))
        for layer in document.Layers
    }
    return types, layers


def _count_one_by_one(document: Any) -> Tuple[Dict, Dict]:
    kinds = {name: kind for kind, names in _TYPES.items() for name in names}
    types: Dict[str, int] = dict.fromkeys(_TYPES, 0)
    layers = {layer.Name: 0 for layer in document.Layers}
    for entity in iter_entities(document.ModelSpace, {}):
        layers[entity.Layer] = layers.get(entity.Layer, 0) + 1
        kind = kinds.get(entity.ObjectName)
        if kind:
            types[kind] += 1
    return types, layers


class InspectionMixin:
    """Mixin for questions about the drawing."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...

    def get_drawing_summary(self) -> Dict[str, Any]:
        """Describe the drawing: units, extents and entities of model space.

        Returns:
            Dictionary with ``name``, ``units`` (None if the drawing has none),
            ``metres`` (length of a unit), ``space`` (active layout), ``extents`` of that
            space (both corners, or None if it is empty), ``entities`` (total), ``types``
            and ``layers`` (name -> entities, also for empty layers).
        """
        document = self._get_document("summary")
        units, metres = drawing_units(document)
        document.Regen(1)  # Updates the extents
        low, high = document.GetVariable("EXTMIN"), document.GetVariable("EXTMAX")
        total = document.ModelSpace.Count
        with SelectionSetManager(document, SS_INSPECTION) as selection:
            types, layers = (
                _count_by_filter(document, selection)
                if _can_select_all(document, selection)
                else _count_one_by_one(document)  # Slower
            )
        types["OTHER"] = total - sum(types.values())
        return {
            "name": document.Name,
            "units": units,
            "metres": metres,
            "space": document.ActiveLayout.Name,
            "extents": None if low[0] > high[0] else (tuple(low), tuple(high)),
            "entities": total,
            "types": {kind: number for kind, number in types.items() if number},
            "layers": layers,
        }

    def find_outlines_at(self, x: float, y: float) -> List[str]:
        """Return the closed polylines and circles of model space around a point.

        Args:
            x: X coordinate.
            y: Y coordinate.

        Returns:
            Handles of the entities, also on layers that are off, frozen or locked.

        Raises:
            CADBusyError: If the CAD stays busy.
        """
        document = self._get_document("at")
        busy_before = busy_timeouts()
        found = []
        with SelectionSetManager(document, SS_INSPECTION) as selection:
            if _can_select_all(document, selection):
                select_in_model(selection, _DXF_TYPE, _OUTLINES)
                entities = iter_entities(selection, {}, batch_size=1)
            else:  # Slower
                entities = iter_entities(document.ModelSpace, {})
            for entity in entities:
                try:
                    if _contains(entity, x, y):
                        found.append(entity.Handle)
                except Exception as e:
                    if busy_timeouts() > busy_before:
                        raise CADBusyError("at") from e
                    logger.warning(f"at: an entity could not be read: {e}")
        return found
