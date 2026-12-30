"""
Edit mixin for AutoCAD adapter.

Offsets, corners, explode and match properties, without typing commands: they depend on
the language of the CAD, and can leave it waiting for an answer.
"""

import logging
import math
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Set, Tuple

import pythoncom
import win32com.client

from multicad_mcp.adapters.corners import arc_of, cut_corner
from multicad_mcp.adapters.crossings import Piece, arc_pieces, mirrored, polyline_pieces
from multicad_mcp.adapters.mixins.entity_data_mixin import (
    COORDINATES_PER_VERTEX,
    is_closed,
)
from multicad_mcp.adapters.offsetting import NOT_POSSIBLE, Wanted, choose_side
from multicad_mcp.core import CADOperationError

logger = logging.getLogger(__name__)

# The layer is the last one, because it can be locked
_STYLE = (
    "TrueColor",
    "Linetype",
    "LinetypeScale",
    "Lineweight",
    "EntityTransparency",
    "Layer",
)
_TEXT_STYLE = ("StyleName", "Rotation", "ObliqueAngle", "ScaleFactor")
_LEFT_ALIGNED = 0


def com_point(point: Tuple[float, ...]) -> Any:
    kind = pythoncom.VT_ARRAY | pythoncom.VT_R8
    return win32com.client.VARIANT(kind, [float(value) for value in point])


def copy_style(source: Any, target: Any) -> None:
    for name in _STYLE:
        setattr(target, name, getattr(source, name))


def locked_layers(document: Any) -> Set[str]:
    return {item.Name.lower() for item in document.Layers if item.Lock}


def check_unlocked(entity: Any, locked: Set[str]) -> None:
    """Fail on locked layers, because BricsCAD would change them anyway."""
    if entity.Layer.lower() in locked:
        raise ValueError("its layer is locked")


def space_of(document: Any, entity: Any) -> Any:
    """Return the block that holds an entity. BricsCAD cannot find it by its id."""
    owner = entity.OwnerID
    if document.ModelSpace.ObjectID == owner:
        return document.ModelSpace
    return next(block for block in document.Blocks if block.ObjectID == owner)


def is_mirrored(entity: Any) -> bool:
    if abs(entity.Normal[2]) < 1 - 1e-6:
        raise ValueError("it is in a tilted plane")
    return bool(entity.Normal[2] < 0)


def read_path(entity: Any) -> Tuple[List[Piece], bool]:
    """Return the sides of an entity, and whether it has an inside."""
    kind = entity.ObjectName
    if kind == "AcDbLine":
        return [Piece(tuple(entity.StartPoint), tuple(entity.EndPoint))], False
    if kind == "AcDbCircle":
        is_mirrored(entity)
        return arc_pieces(tuple(entity.Center), entity.Radius, 0.0, math.tau), True
    if kind == "AcDbArc":
        x, y, z = entity.Center
        # Both ends are in world coordinates, but a mirrored arc turns clockwise
        first = entity.EndPoint if is_mirrored(entity) else entity.StartPoint
        start = math.atan2(first[1] - y, first[0] - x)
        return arc_pieces((x, y, z), entity.Radius, start, entity.TotalAngle), True
    size = COORDINATES_PER_VERTEX.get(kind)
    if size is None:
        raise ValueError("it is not a line, an arc, a circle or a polyline")
    values = entity.Coordinates
    points = [(x, y, entity.Elevation) for x, y in zip(values[::size], values[1::size])]
    bulges = [entity.GetBulge(index) for index in range(len(points))]
    pieces = polyline_pieces(points, bulges, bool(entity.Closed))
    if is_mirrored(entity):
        pieces = [mirrored(piece) for piece in pieces]
    return pieces, is_closed(entity, kind)


def _offset(entity: Any, distance: float, wanted: Wanted) -> List[Any]:
    pieces, has_inside = read_path(entity)
    side = choose_side(pieces, wanted, has_inside)
    # A positive distance is at the left of a line, but at the right of the others
    is_line = entity.ObjectName == "AcDbLine"
    if not is_line and not (
        entity.ObjectName in COORDINATES_PER_VERTEX and is_mirrored(entity)
    ):
        side = -side
    try:
        created = entity.Offset(side * distance)
    except Exception as e:
        raise ValueError(NOT_POSSIBLE) from e
    if not created:
        raise ValueError(NOT_POSSIBLE)
    return list(created)


def _add_text(space: Any, attribute: Any) -> Any:
    """Write the value of an attribute of a block as a text."""
    text = space.AddText(
        attribute.TextString, com_point(attribute.InsertionPoint), attribute.Height
    )
    for name in _TEXT_STYLE:
        setattr(text, name, getattr(attribute, name))
    if attribute.Alignment != _LEFT_ALIGNED:
        text.Alignment = attribute.Alignment
        text.TextAlignmentPoint = com_point(attribute.TextAlignmentPoint)
    copy_style(attribute, text)
    return text


def _explode(document: Any, entity: Any) -> List[str]:
    kind = entity.ObjectName
    is_block = kind == "AcDbBlockReference"
    if not is_block and not hasattr(entity, "Explode"):
        raise ValueError("it cannot be exploded")
    if is_block and not document.Blocks.Item(entity.Name).Explodable:
        raise ValueError("its block does not allow it")
    attributes = list(entity.GetAttributes()) if is_block else []
    if any(attribute.MTextAttribute for attribute in attributes):
        raise ValueError("it has multiline attributes")
    space = space_of(document, entity)
    count = space.Count
    # It keeps the original. AutoCAD does not return the parts of a block with a
    # different scale in each axis, but it draws them
    created = list(entity.Explode() or [])
    created = created or [space.Item(index) for index in range(count, space.Count)]
    try:
        if not created:
            raise ValueError("the CAD application cannot explode it")
        # Exploding brings the definitions, instead of the values
        for item in list(created):
            if item.ObjectName == "AcDbAttributeDefinition" and not item.Constant:
                created.remove(item)
                item.Delete()
        for attribute in attributes:
            if not attribute.Invisible and attribute.TextString:
                created.append(_add_text(space, attribute))
        handles = [str(item.Handle) for item in created]
        entity.Delete()
        return handles
    except Exception:
        for item in created:
            item.Delete()
        raise


class EditMixin:
    """Mixin for the operations that make entities from others."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _for_each(
            self, document: Any, handles: List[str], operation: str, action: Any
        ) -> Dict[str, Any]: ...
        def _entities_by_handle(
            self,
            document: Any,
            handles: List[str],
            operation: str,
            skipped: Dict[str, List[str]],
        ) -> Iterator[Tuple[str, Any]]: ...

    def offset_entity(self, handle: str, distance: float, side: Wanted) -> List[str]:
        """Draw a parallel line, arc, circle or polyline.

        Args:
            handle: Entity to follow. It does not change.
            distance: Distance to it, greater than 0.
            side: "in" or "out" for closed entities and arcs, or a point of that side.

        Returns:
            Handles of the new entities. A polyline can give several.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If it is not possible.
        """

        def offset(entity: Any) -> List[str]:
            return [str(item.Handle) for item in _offset(entity, distance, side)]

        found = self._edit_each("offset", [handle], offset)
        return only_result(found, "offset")

    def connect_lines(
        self,
        first: str,
        second: str,
        radius: float = 0.0,
        distances: Optional[Tuple[float, float]] = None,
    ) -> Optional[str]:
        """Trim or extend two lines to their corner, and round it or cut it.

        Args:
            first: A line.
            second: Another line.
            radius: Radius of the arc. 0 leaves a sharp corner.
            distances: Distance from the corner to the cut in each line, instead of an
                arc.

        Returns:
            Handle of the new arc or line, or None if the corner is sharp.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If it is not possible. The lines do not change.
        """
        operation = "chamfer" if distances else "fillet"

        document = self._get_document(operation)
        line, *others = self._found(document, [first, second], operation)

        def connect(line: Any) -> Optional[str]:
            if not others or others[0].Handle == line.Handle:
                raise ValueError("it needs two different lines")
            other = others[0]
            check_unlocked(other, locked_layers(document))
            if {line.ObjectName, other.ObjectName} != {"AcDbLine"}:
                raise ValueError("both must be lines")
            if line.OwnerID != other.OwnerID:
                raise ValueError("the lines are not in the same space")
            return _connect(document, line, other, radius, distances)

        return only_result(
            self._edit_each(operation, [line.Handle], connect), operation
        )

    def explode_entities(self, handles: List[str]) -> Dict[str, Any]:
        """Replace blocks and polylines by their parts.

        The visible attributes of a block become texts with their values.

        Args:
            handles: Entities to explode.

        Returns:
            Dictionary with ``exploded`` (handle -> handles of its parts) and
            ``skipped`` (reason -> handles).

        Raises:
            CADBusyError: If the CAD stays busy.
        """
        document = self._get_document("explode")
        found = self._edit_each(
            "explode", handles, lambda entity: _explode(document, entity)
        )
        return {"exploded": found["metadata"], "skipped": found["skipped"]}

    def match_properties(self, source: str, targets: List[str]) -> Dict[str, Any]:
        """Give some entities the layer, color, linetype and lineweight of another.

        Args:
            source: Entity to copy from.
            targets: Entities to change.

        Returns:
            Dictionary with ``changed`` (handles) and ``skipped`` (reason -> handles).

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If there is no such source.
        """
        operation = "matchprop"
        document = self._get_document(operation)
        (origin,) = self._found(document, [source], operation)
        style = {name: getattr(origin, name) for name in _STYLE}

        def match(entity: Any) -> None:
            before = {name: getattr(entity, name) for name in _STYLE}
            try:
                for name, value in style.items():
                    setattr(entity, name, value)
            except Exception:
                for name, value in before.items():
                    setattr(entity, name, value)
                raise

        result = self._edit_each(operation, targets, match)
        return {"changed": list(result["metadata"]), "skipped": result["skipped"]}

    def _found(self, document: Any, handles: List[str], operation: str) -> List[Any]:
        missing: Dict[str, List[str]] = {}
        found = self._entities_by_handle(document, handles, operation, missing)
        entities = [entity for _handle, entity in found]
        for reason, items in missing.items():
            raise CADOperationError(operation, f"{', '.join(items)}: {reason}")
        return entities

    def _edit_each(
        self, operation: str, handles: List[str], action: Any
    ) -> Dict[str, Any]:
        """Change some entities as a single undo step."""
        document = self._get_document(operation)
        locked = locked_layers(document)

        def edit(entity: Any) -> Any:
            check_unlocked(entity, locked)
            return action(entity)

        document.StartUndoMark()
        try:
            return self._for_each(document, handles, operation, edit)
        finally:
            document.EndUndoMark()


def only_result(found: Dict[str, Any], operation: str) -> Any:
    """Return the result of the only entity, or raise why there is none."""
    if found["skipped"]:
        ((reason, handles),) = found["skipped"].items()
        raise CADOperationError(operation, f"{handles[0]}: {reason}")
    return next(iter(found["metadata"].values()))


def _connect(
    document: Any,
    first: Any,
    second: Any,
    radius: float,
    distances: Optional[Tuple[float, float]],
) -> Optional[str]:
    lines = [(first, read_path(first)[0][0]), (second, read_path(second)[0][0])]
    corner = cut_corner(lines[0][1], lines[1][1], radius, distances)
    created = None
    try:
        if corner.connector:
            space = space_of(document, first)
            created = _add_piece(space, corner.connector)
            copy_style(first, created)
        set_ends(first, corner.first)
        set_ends(second, corner.second)
        return str(created.Handle) if created else None
    except Exception:
        if created:
            created.Delete()
        for line, piece in lines:
            set_ends(line, piece)
        raise


def set_ends(line: Any, piece: Piece) -> None:
    line.StartPoint, line.EndPoint = com_point(piece.start), com_point(piece.end)


def _add_piece(space: Any, piece: Piece) -> Any:
    if not piece.bulge:
        return space.AddLine(com_point(piece.start), com_point(piece.end))
    center, radius, start, end = arc_of(piece)
    return space.AddArc(com_point(center), radius, start, end)
