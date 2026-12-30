"""
Path mixin for AutoCAD adapter.

Trims, extends and joins lines, arcs and polylines, and finds the outline around a point.
The CAD has no functions for it, only commands that can stop to ask something.
"""

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

import pythoncom
import win32com.client

from multicad_mcp.adapters.corners import arc_of
from multicad_mcp.adapters.crossings import Piece, mirrored
from multicad_mcp.adapters.mixins.edit_mixin import (
    check_unlocked,
    com_point,
    copy_style,
    is_mirrored,
    locked_layers,
    only_result,
    read_path,
    set_ends,
    space_of,
)
from multicad_mcp.adapters.offsetting import Path, signed_area
from multicad_mcp.adapters.trimming import (
    as_one_arc,
    extend_path,
    join_paths,
    trim_path,
)

if TYPE_CHECKING:
    from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter

logger = logging.getLogger(__name__)


def _numbers(values: Sequence[float]) -> Any:
    kind = pythoncom.VT_ARRAY | pythoncom.VT_R8
    return win32com.client.VARIANT(kind, [float(value) for value in values])


def _corners(path: Path, closed: bool) -> List[Tuple[float, float, float]]:
    """Return the vertices of a polyline with their bulges."""
    points = [(*piece.start[:2], piece.bulge) for piece in path]
    return points if closed else [*points, (*path[-1].end[:2], 0.0)]


def _read(entity: Any) -> Tuple[Path, bool]:
    """Return the path of an entity that can be cut, and whether it is closed."""
    path, has_inside = read_path(entity)
    kind = entity.ObjectName
    if kind == "AcDbArc":
        return as_one_arc(path), False
    if kind in ("AcDbPolyline", "AcDb2dPolyline"):
        try:
            entity.ConstantWidth
        except Exception as e:
            raise ValueError("it has sides with their own width") from e
    if kind == "AcDb2dPolyline" and entity.Type:
        raise ValueError("it is a curve, not lines and arcs")
    if not path:
        raise ValueError("it has no length")
    return path, has_inside


def _write(entity: Any, path: Path, closed: bool) -> None:
    """Give a line, an arc or a polyline another path."""
    kind = entity.ObjectName
    if kind == "AcDbLine":
        set_ends(entity, path[0])
        return
    if is_mirrored(entity):
        path = [mirrored(piece) for piece in path]
    if kind == "AcDbArc":
        _, _, entity.StartAngle, entity.EndAngle = arc_of(as_one_arc(path)[0])
        return
    corners = _corners(path, closed)
    width = entity.ConstantWidth
    entity.Closed = closed
    entity.Coordinates = _numbers([value for x, y, _ in corners for value in (x, y)])
    for index, (_, _, bulge) in enumerate(corners):
        entity.SetBulge(index, bulge)
    entity.ConstantWidth = width


def _add_polyline(space: Any, path: Path, closed: bool) -> Any:
    corners = _corners(path, closed)
    values = [value for x, y, _ in corners for value in (x, y)]
    polyline = space.AddLightWeightPolyline(_numbers(values))
    polyline.Elevation = path[0].start[2]
    polyline.Closed = closed
    for index, (_, _, bulge) in enumerate(corners):
        if bulge:
            polyline.SetBulge(index, bulge)
    return polyline


def _replace(space: Any, entity: Any, paths: List[Path], closed: bool) -> List[Any]:
    """Give an entity another path, and draw the rest of them as copies of it.

    It is a new entity if the old one cannot have that path. An error changes nothing.
    """
    kind = entity.ObjectName
    created: List[Any] = []
    try:
        if kind == "AcDbCircle":
            center, radius, start, end = arc_of(as_one_arc(paths[0])[0])
            created.append(space.AddArc(com_point(center), radius, start, end))
            copy_style(entity, created[0])
        elif kind == "AcDb2dPolyline":
            for path in paths:
                created.append(_add_polyline(space, path, closed))
                created[-1].ConstantWidth = entity.ConstantWidth
                copy_style(entity, created[-1])
        else:
            for path in paths[1:]:
                created.append(entity.Copy())
                _write(created[-1], path, closed)
            before = _read(entity)
            try:
                _write(entity, paths[0], closed)
            except Exception:
                _write(entity, *before)
                raise
            return [entity, *created]
        entity.Delete()
        return created
    except Exception:
        for item in created:
            item.Delete()
        raise


class PathMixin:
    """Mixin for the operations that cut and join lines, arcs and polylines."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _dxf_copy(self, operation: str) -> "EzdxfAdapter": ...
        def _annotation_layer(
            self, document: Any, operation: str, name: Optional[str]
        ) -> str: ...
        def _found(
            self, document: Any, handles: List[str], operation: str
        ) -> List[Any]: ...
        def _edit_each(
            self, operation: str, handles: List[str], action: Any
        ) -> Dict[str, Any]: ...

    def _limits(self, target: Any, limits: List[Any], operation: str) -> List[Piece]:
        """Return the lines and arcs of some entities. Other curves are approximate."""
        pieces: List[Piece] = []
        copy = None
        for entity in limits:
            if entity.OwnerID != target.OwnerID:
                raise ValueError("the limits are not in the same space")
            try:
                pieces += read_path(entity)[0]
            except ValueError:  # Blocks, ellipses and splines
                copy = copy or self._dxf_copy(operation)
                pieces += copy.pieces_of(entity.Handle)
        if not pieces:
            raise ValueError("the limits have no lines or curves")
        return pieces

    def trim_entity(
        self, handle: str, limits: List[str], x: float, y: float
    ) -> List[str]:
        """Remove the part of an entity at a point, up to the limits at both sides.

        Args:
            handle: Line, arc, circle or polyline to trim.
            limits: Entities that cut it.
            x: X coordinate of a point of the part to remove.
            y: Y coordinate.

        Returns:
            Handles of what is left: one or two entities.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If it is not possible. The entity does not change.
        """
        document = self._get_document("trim")
        others = self._found(document, limits, "trim")

        def trim(entity: Any) -> List[str]:
            path, closed = _read(entity)
            cutters = self._limits(entity, others, "trim")
            left = trim_path(path, closed, cutters, x, y)
            space = space_of(document, entity)
            return [str(i.Handle) for i in _replace(space, entity, left, False)]

        return only_result(self._edit_each("trim", [handle], trim), "trim")

    def extend_entity(
        self,
        handle: str,
        limits: List[str],
        near: Optional[Tuple[float, float]] = None,
    ) -> str:
        """Extend an end of an entity up to the first limit that it finds.

        Args:
            handle: Line, arc or open polyline to extend.
            limits: Entities to reach.
            near: Point near the end to extend. By default, the closest to the limits.

        Returns:
            Handle of the entity.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If it is not possible. The entity does not change.
        """
        document = self._get_document("extend")
        others = self._found(document, limits, "extend")

        def extend(entity: Any) -> str:
            path, closed = _read(entity)
            if closed:
                raise ValueError("it is closed")
            longer = extend_path(path, self._limits(entity, others, "extend"), near)
            space = space_of(document, entity)
            return str(_replace(space, entity, [longer], False)[0].Handle)

        return only_result(self._edit_each("extend", [handle], extend), "extend")

    def join_entities(self, handles: List[str], tolerance: float) -> Dict[str, Any]:
        """Join lines, arcs and open polylines into a single polyline.

        Args:
            handles: Entities to join, in any order. The first one gives the layer, the
                color and, if it is a polyline, the entity that stays.
            tolerance: Largest gap between two ends.

        Returns:
            Dictionary with ``handle`` and ``closed``.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If they do not make a single path. Nothing changes.
        """
        document = self._get_document("join")
        entities = self._found(document, handles, "join")

        def join(first: Any) -> Dict[str, Any]:
            locked = locked_layers(document)
            paths: Dict[str, Path] = {}
            for entity in entities:
                check_unlocked(entity, locked)
                path, closed = _read(entity)
                if closed:
                    raise ValueError(f"{entity.Handle} is closed")
                if entity.OwnerID != first.OwnerID:
                    raise ValueError("they are not in the same space")
                paths[str(entity.Handle)] = path
            joined, closed = join_paths(paths, tolerance)
            if first.ObjectName == "AcDbPolyline":
                space = space_of(document, first)
                (result,) = _replace(space, first, [joined], closed)
                rest = [item for item in entities if item.Handle != first.Handle]
            else:
                result = _add_polyline(space_of(document, first), joined, closed)
                copy_style(first, result)
                rest = entities
            for entity in {item.Handle: item for item in rest}.values():
                entity.Delete()
            return {"handle": str(result.Handle), "closed": closed}

        return only_result(self._edit_each("join", handles[:1], join), "join")

    def draw_boundary(
        self, x: float, y: float, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """Draw a closed polyline along the lines around a point of model space.

        Args:
            x: X coordinate of a point inside.
            y: Y coordinate.
            layer: Layer of the polyline, created if needed. By default, the current one.

        Returns:
            Dictionary with ``handle``, ``area`` and ``loose_ends``.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If there is no closed outline around the point.
        """
        outline = self._dxf_copy("boundary").outline_at(x, y)
        document = self._get_document("boundary")
        document.StartUndoMark()
        try:
            name = self._annotation_layer(document, "boundary", layer)
            polyline = _add_polyline(document.ModelSpace, outline.path, True)
            polyline.Layer = name
        finally:
            document.EndUndoMark()
        return {
            "handle": str(polyline.Handle),
            "area": signed_area(outline.path),
            "loose_ends": outline.loose_ends,
        }
