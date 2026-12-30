"""
Inspection mixin for AutoCAD adapter.

Answers questions about the drawing without exporting it.
"""

import logging
import math
from collections import Counter
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterator, List, Sequence, Tuple

import win32com.client.dynamic

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.adapters.com_reader import iter_entities
from multicad_mcp.adapters.mixins.entity_data_mixin import (
    COORDINATES_PER_VERTEX,
    drawing_units,
    is_closed,
    layer_pattern,
    select_all,
    select_in_model,
)
from multicad_mcp.adapters.mixins.utility_mixin import SelectionSetManager
from multicad_mcp.adapters.outline_geometry import Vertex, in_outline
from multicad_mcp.core import CADBusyError
from multicad_mcp.mcp_tools.constants import SS_INSPECTION

logger = logging.getLogger(__name__)

DXF_TYPE, _DXF_NAME, _DXF_LAYER = 0, 2, 8
# DXF name -> names of the CAD objects
CAD_OBJECT_NAMES = {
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
_KINDS = {name: kind for kind, names in CAD_OBJECT_NAMES.items() for name in names}
_TYPE_NAMES = {
    "polyline": ["LWPOLYLINE", "POLYLINE"],
    "text": ["TEXT", "MTEXT"],
    "leader": ["LEADER", "MULTILEADER"],
    "mleader": ["MULTILEADER"],
    "block": ["INSERT"],
    "table": ["ACAD_TABLE"],
    **{name.lower(): [kind] for name, kind in _KINDS.items()},
}
_OUTLINES = "LWPOLYLINE,POLYLINE,CIRCLE"
# DXF name -> name in the dashboard
COUNTED_TYPES = {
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


def dxf_type(object_name: str) -> str:
    """Return the DXF name of a CAD object, such as LINE for AcDbLine."""
    return _KINDS.get(object_name, object_name.removeprefix("AcDb").upper())


def dxf_types(names: str) -> List[str]:
    """Return the DXF names of some types, separated by commas.

    Args:
        names: DXF names, CAD names (``AcDbLine``) or common names (``block``).
    """
    return [
        kind
        for name in filter(None, map(str.strip, names.split(",")))
        for kind in _TYPE_NAMES.get(name.lower(), [name.upper().removeprefix("ACDB")])
    ]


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
    return in_outline(x, y, vertices, bulges)


def can_select_all(document: Any, selection: Any) -> bool:
    """Return whether filters see every entity. BricsCAD skips the locked layers."""
    select_in_model(selection, DXF_TYPE, "*")
    complete = selection.Count == document.ModelSpace.Count
    selection.Clear()
    return complete


def matching_entities(
    document: Any, code: int, pattern: str | int, matches: Callable[[Any], bool]
) -> Iterator[Any]:
    """Yield the entities of model space that match a DXF code.

    Args:
        document: COM document.
        code: DXF code of the filter.
        pattern: Value of the filter.
        matches: The same condition, for the drawings that filters see in part.
    """
    with SelectionSetManager(document, SS_INSPECTION) as selection:
        if can_select_all(document, selection):
            select_in_model(selection, code, pattern)
            yield from iter_entities(selection, {}, batch_size=1)
        else:  # Slower
            yield from filter(matches, iter_entities(document.ModelSpace, {}))


def count_entities(document: Any) -> Tuple[Dict[str, int], Dict[str, int]]:
    """Return how many entities of model space there are by DXF type and by layer."""
    with SelectionSetManager(document, SS_INSPECTION) as selection:
        if can_select_all(document, selection):
            return _count_by_filter(document, selection)
        return _count_one_by_one(document)  # Slower


def _count_by_filter(document: Any, selection: Any) -> Tuple[Dict, Dict]:
    def count(code: int, pattern: str) -> int:
        selection.Clear()
        select_in_model(selection, code, pattern)
        return selection.Count

    types = {kind: count(DXF_TYPE, kind) for kind in CAD_OBJECT_NAMES}
    layers = {
        layer.Name: count(_DXF_LAYER, layer_pattern(layer.Name))
        for layer in document.Layers
    }
    return types, layers


def _count_one_by_one(document: Any) -> Tuple[Dict, Dict]:
    types: Dict[str, int] = dict.fromkeys(CAD_OBJECT_NAMES, 0)
    layers = {layer.Name: 0 for layer in document.Layers}
    for entity in iter_entities(document.ModelSpace, {}):
        layers[entity.Layer] = layers.get(entity.Layer, 0) + 1
        kind = _KINDS.get(entity.ObjectName)
        if kind:
            types[kind] += 1
    return types, layers


def count_blocks(document: Any, names: List[str]) -> Dict[str, int]:
    """Return how many times each block is inserted, in every layout."""

    def count(name: str) -> int:
        selection.Clear()
        select_all(selection, {DXF_TYPE: "INSERT", _DXF_NAME: layer_pattern(name)})
        return selection.Count

    with SelectionSetManager(document, SS_INSPECTION) as selection:
        if can_select_all(document, selection):
            return {name: count(name) for name in names}
    found = Counter(  # Slower
        entity.Name
        for layout in document.Layouts
        for entity in iter_entities(layout.Block, {})
        if dxf_type(entity.ObjectName) == "INSERT"
    )
    return {name: found[name] for name in names}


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
        types, layers = count_entities(document)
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
        # Without the filter, the reading below skips the other types
        for entity in matching_entities(document, DXF_TYPE, _OUTLINES, lambda _: True):
            try:
                if _contains(entity, x, y):
                    found.append(entity.Handle)
            except Exception as e:
                if busy_timeouts() > busy_before:
                    raise CADBusyError("at") from e
                logger.warning(f"at: an entity could not be read: {e}")
        return found
