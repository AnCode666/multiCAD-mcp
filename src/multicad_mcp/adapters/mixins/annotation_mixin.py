"""
Annotation mixin for AutoCAD adapter.

Labels and dimensions closed outlines, such as rooms.
"""

import logging
import math
from statistics import median
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple

import pythoncom
import win32com.client

from multicad_mcp.adapters.mixins.entity_data_mixin import (
    COORDINATES_PER_VERTEX,
    drawing_units,
    is_closed,
)
from multicad_mcp.adapters.outline_geometry import (
    Side,
    Vertex,
    bounds,
    flatten,
    label_point,
    outer_sides,
)
from multicad_mcp.core import CADOperationError

logger = logging.getLogger(__name__)

_MIDDLE_CENTER = 5
_NAME_KEYS = ("name", "nombre", "type", "tipo")

Outline = Tuple[List[Vertex], List[float], float]  # Vertices, bulges and elevation


def _point(x: float, y: float, z: float) -> Any:
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [x, y, z])


def _read_outline(document: Any, entity: Any) -> Outline:
    if entity.OwnerID != document.ModelSpace.ObjectID:
        raise ValueError("it is not in model space")
    kind = entity.ObjectName
    if kind == "AcDbCircle":
        x, y, z = entity.Center
        return [(x - entity.Radius, y), (x + entity.Radius, y)], [1.0, 1.0], z
    size = COORDINATES_PER_VERTEX.get(kind)
    if size is None:
        raise ValueError("it is not a polyline or a circle")
    if not is_closed(entity, kind):
        raise ValueError("it is open")
    if entity.Normal[2] < 1 - 1e-6:
        raise ValueError("it is mirrored or tilted in 3D")
    points = entity.Coordinates
    vertices = list(zip(points[::size], points[1::size]))
    return (
        vertices,
        [entity.GetBulge(i) for i in range(len(vertices))],
        entity.Elevation,
    )


def metadata_name(metadata: Dict[str, Any]) -> str:
    """Return the name of a room, or an empty text."""
    values = {key.lower(): value for key, value in metadata.items()}
    return str(next((values[key] for key in _NAME_KEYS if values.get(key)), ""))


def room_name(metadata: Dict[str, Any]) -> str:
    """Return the name of a room as MTEXT."""
    name = metadata_name(metadata)
    for special in "\\{}":
        name = name.replace(special, f"\\{special}")
    # The empty group keeps the CAD from reading a field
    return name.replace("%<", "%{}<").replace("\n", "\\P")


def _area_field(entity: Any, metres: Optional[float]) -> str:
    """Return a field that the CAD updates when the entity changes."""
    factor = f"%ct8[{metres**2:.10g}]" if metres else ""
    field = f"%<\\_ObjId {entity.ObjectID}>%"
    area = f'%<\\AcObjProp Object({field}).Area \\f "%lu2%pr2{factor}">%'
    return f"{area} m²" if metres else area


def overall_sides(polygon: List[Vertex]) -> List[Side]:
    """Return the bottom and the left of the bounding box, outside at their right."""
    (min_x, min_y), (max_x, max_y) = bounds(polygon)
    return [((min_x, min_y), (max_x, min_y)), ((min_x, max_y), (min_x, min_y))]


class AnnotationMixin:
    """Mixin for labels and dimensions of closed outlines."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...
        def get_entity_metadata(self, handles: List[str]) -> Dict[str, Any]: ...
        def _for_each(
            self, document: Any, handles: List[str], operation: str, action: Any
        ) -> Dict[str, Any]: ...

    def label_outlines(
        self,
        handles: List[str],
        height: Optional[float] = None,
        layer: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Write the name and the area of closed polylines and circles inside them.

        Args:
            handles: Entities to label. The name comes from their metadata.
            height: Height of the text. By default it depends on the size of the rooms.
            layer: Layer of the labels, created if needed. By default, the current one.

        Returns:
            Dictionary with ``labels`` (outline -> handle of its label), ``height`` and
            ``skipped`` (reason -> handles).

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If the layer cannot be used.
        """
        document = self._get_document("label")
        handles = [handle.upper() for handle in handles]  # As the CAD gives them
        layer = self._annotation_layer(document, "label", layer)
        metres = drawing_units(document)[1]

        def find_place(entity: Any) -> Tuple[Vertex, float, float]:
            vertices, bulges, elevation = _read_outline(document, entity)
            place = label_point(flatten(vertices, bulges))
            if place is None:
                raise ValueError("it has no area")
            return (*place, elevation)

        found = self._for_each(document, handles, "label", find_place)
        places, skipped = found["metadata"], found["skipped"]
        if not places:
            return {"labels": {}, "height": height, "skipped": skipped}
        metadata = self.get_entity_metadata(list(places))["metadata"]
        text_height = height or median(place[1] for place in places.values()) / 8

        def write(entity: Any, created: List[Any]) -> str:
            handle = str(entity.Handle)
            (x, y), _clearance, z = places[handle]
            name = room_name(metadata.get(handle, {}))
            text = _area_field(entity, metres)
            label = document.ModelSpace.AddMText(
                _point(x, y, z), 0.0, f"{name}\\P{text}" if name else text
            )
            created.append(label)
            label.Height = text_height
            label.AttachmentPoint = _MIDDLE_CENTER
            label.InsertionPoint = _point(x, y, z)
            label.Layer = layer
            return str(label.Handle)

        labels = self._annotate(document, list(places), "label", write, skipped)
        return {"labels": labels, "height": text_height, "skipped": skipped}

    def dimension_outlines(
        self,
        handles: List[str],
        by_side: bool = False,
        offset: Optional[float] = None,
        height: Optional[float] = None,
        layer: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dimension closed polylines and circles, always on their outer side.

        Args:
            handles: Entities to dimension.
            by_side: Dimension each straight side instead of the overall size.
            offset: Distance to the dimension line. By default, 3 times the text height.
            height: Height of the text, which scales the arrows too. By default, the one
                of the dimension style.
            layer: Layer of the dimensions, created if needed. By default, the current
                one.

        Returns:
            Dictionary with ``dimensions`` (outline -> handles), ``arcs`` (outline ->
            sides left out because they are arcs) and ``skipped`` (reason -> handles).

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If the layer cannot be used.
        """
        operation = "dimension_outline"
        document = self._get_document(operation)
        layer = self._annotation_layer(document, operation, layer)
        style_height = document.GetVariable("DIMTXT")
        text_height = height or style_height * (document.GetVariable("DIMSCALE") or 1)
        distance = offset or 3 * text_height
        arcs: Dict[str, int] = {}
        skipped: Dict[str, List[str]] = {}

        def draw(entity: Any, created: List[Any]) -> List[str]:
            vertices, bulges, z = _read_outline(document, entity)
            polygon = flatten(vertices, bulges)
            if label_point(polygon) is None:
                raise ValueError("it has no area")
            sides, curved = overall_sides(polygon), 0
            if by_side:
                sides, curved = outer_sides(vertices, bulges)
            if not sides:
                raise ValueError("it has no straight sides")
            for (x1, y1), (x2, y2) in sides:
                length = math.hypot(x2 - x1, y2 - y1)
                line = _point(
                    (x1 + x2) / 2 + (y2 - y1) / length * distance,
                    (y1 + y2) / 2 - (x2 - x1) / length * distance,
                    z,
                )
                dimension = document.ModelSpace.AddDimAligned(
                    _point(x1, y1, z), _point(x2, y2, z), line
                )
                created.append(dimension)
                if height:
                    dimension.ScaleFactor = height / style_height
                dimension.Layer = layer
            if curved:
                arcs[str(entity.Handle)] = curved
            return [str(dimension.Handle) for dimension in created]

        dimensions = self._annotate(document, handles, operation, draw, skipped)
        return {"dimensions": dimensions, "arcs": arcs, "skipped": skipped}

    def _annotation_layer(
        self, document: Any, operation: str, name: Optional[str]
    ) -> str:
        """Return the layer for the annotations, and create it if needed."""
        if not name:
            layer = document.ActiveLayer
        else:
            try:
                layer = document.Layers.Add(name)  # Returns it if it exists
            except Exception as e:
                reason = f"the layer '{name}' cannot be created: {e}"
                raise CADOperationError(operation, reason) from e
        if layer.Lock:
            raise CADOperationError(operation, f"the layer '{layer.Name}' is locked")
        return str(layer.Name)

    def _annotate(
        self,
        document: Any,
        handles: List[str],
        operation: str,
        action: Callable[[Any, List[Any]], Any],
        skipped: Dict[str, List[str]],
    ) -> Dict[str, Any]:
        """Annotate each entity completely or not at all, as a single undo step."""

        def complete(entity: Any) -> Any:
            created: List[Any] = []
            try:
                return action(entity, created)
            except Exception:
                for item in created:
                    item.Delete()
                raise

        document.StartUndoMark()
        try:
            found = self._for_each(document, handles, operation, complete)
            if found["metadata"]:
                # Shows the value of the fields. AutoCAD undoes it as one more step
                document.Regen(1)
        finally:
            document.EndUndoMark()
        for reason, items in found["skipped"].items():
            skipped.setdefault(reason, []).extend(items)
        return found["metadata"]
