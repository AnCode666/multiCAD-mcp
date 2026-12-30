"""Offsets, corners, explode and match properties of the DXF adapter."""

import math
from typing import Any, Dict, List, Optional, Tuple

from ezdxf.explode import attrib_to_text

from multicad_mcp.adapters.corners import arc_of, cut_corner
from multicad_mcp.adapters.crossings import Piece, mirrored
from multicad_mcp.adapters.dxf.base import DxfBase
from multicad_mcp.adapters.dxf.geometry import is_mirrored, read_pieces
from multicad_mcp.adapters.dxf.outlines import is_closed, is_flat_polyline
from multicad_mcp.adapters.offsetting import (
    NOT_POSSIBLE,
    Wanted,
    choose_side,
    offset_path,
)
from multicad_mcp.core import CADOperationError

_STYLE = (
    "layer",
    "color",
    "true_color",
    "linetype",
    "ltscale",
    "lineweight",
    "transparency",
)
_MIRRORED = (0, 0, -1)
_CURVE_FLAGS = 2 | 4  # Polylines drawn as a curve


def style_of(entity: Any) -> Dict[str, Any]:
    return {name: entity.dxf.get(name) for name in _STYLE if entity.dxf.hasattr(name)}


def _offset(entity: Any, distance: float, wanted: Wanted) -> List[Any]:
    kind = entity.dxftype()
    is_round = kind in ("CIRCLE", "ARC")
    if not is_round and kind != "LINE" and not is_flat_polyline(entity):
        raise ValueError("it is not a line, an arc, a circle or a polyline")
    pieces = read_pieces(entity)
    has_inside = is_round or (kind != "LINE" and is_closed(entity))
    side = choose_side(pieces, wanted, has_inside)
    space, style = entity.get_layout(), style_of(entity)
    if kind == "LINE":
        (x1, y1, z1), (x2, y2, z2), _ = pieces[0]
        length = math.dist((x1, y1), (x2, y2))
        dx, dy = -(y2 - y1) / length * distance, (x2 - x1) / length * distance
        start = (x1 + side * dx, y1 + side * dy, z1)
        end = (x2 + side * dx, y2 + side * dy, z2)
        return [space.add_line(start, end, dxfattribs=style)]
    if is_round:
        inward = side == choose_side(pieces, "in", True)
        radius = entity.dxf.radius + (-distance if inward else distance)
        if radius <= 1e-6:
            raise ValueError(NOT_POSSIBLE)
        style |= {"extrusion": entity.dxf.extrusion}
        if kind == "CIRCLE":
            return [space.add_circle(entity.dxf.center, radius, dxfattribs=style)]
        angles = entity.dxf.start_angle, entity.dxf.end_angle
        return [space.add_arc(entity.dxf.center, radius, *angles, dxfattribs=style)]
    return _offset_polyline(entity, pieces, side * distance, has_inside, style)


def constant_width(entity: Any) -> float:
    """Return the width of a flat polyline.

    Raises:
        ValueError: If its sides have different ones, or it is a curve.
    """
    if entity.dxftype() == "LWPOLYLINE":
        width = entity.dxf.const_width
        sizes = {size for point in entity.get_points("se") for size in point}
    else:
        width = 0.0
        sizes = {
            vertex.dxf.get(name, 0)
            for vertex in entity.vertices
            for name in ("start_width", "end_width")
        }
        if entity.dxf.flags & _CURVE_FLAGS:
            raise ValueError("it is a curve, which needs a CAD application")
    if sizes - {0}:
        raise ValueError("it has sides with their own width")
    return float(width)


def _offset_polyline(
    entity: Any, pieces: List[Piece], distance: float, closed: bool, style: Any
) -> List[Any]:
    width = constant_width(entity)
    paths = offset_path(pieces, distance, closed)
    if is_mirrored(entity):
        paths = [[mirrored(piece) for piece in path] for path in paths]
        style |= {"extrusion": _MIRRORED}
    created = []
    for path in paths:
        points = [(*piece.start[:2], piece.bulge) for piece in path]
        if not closed:
            points.append((*path[-1].end[:2], 0.0))
        attributes = {**style, "elevation": path[0].start[2], "const_width": width}
        created.append(
            entity.get_layout().add_lwpolyline(
                points, "xyb", close=closed, dxfattribs=attributes
            )
        )
    return created


def _parts(entity: Any) -> List[Any]:
    """Return new entities with the parts of a block or a polyline."""
    kind = entity.dxftype()
    if kind in ("LWPOLYLINE", "POLYLINE"):
        if kind == "POLYLINE" and entity.dxf.flags & _CURVE_FLAGS:
            raise ValueError("it is a curve, which needs a CAD application")
        return list(entity.virtual_entities())
    if kind != "INSERT":
        raise ValueError("it cannot be exploded without a CAD application")
    block = entity.block()
    if block is None or block.block.is_xref or entity.mcount > 1:
        raise ValueError("it is a reference to a file or an array of blocks")
    if not block.block_record.dxf.get("explode", 1):
        raise ValueError("its block does not allow it")
    if any(attribute.has_embedded_mtext_entity for attribute in entity.attribs):
        raise ValueError("it has multiline attributes")

    if any(definition.is_const for definition in block.attdefs()):
        raise ValueError("it has constant attributes, which need a CAD application")

    def fail(part: Any, _reason: str) -> None:
        raise ValueError(f"its {part.dxftype()} needs a CAD application")

    parts = list(entity.virtual_entities(skipped_entity_callback=fail))
    visible = [
        attribute
        for attribute in entity.attribs
        if attribute.dxf.text and not attribute.is_invisible
    ]
    return parts + [attrib_to_text(attribute) for attribute in visible]


class DxfEditMixin(DxfBase):
    """Mixin for the operations that make entities from others."""

    def offset_entity(self, handle: str, distance: float, side: Wanted) -> List[str]:
        """Draw a parallel line, arc, circle or polyline. Return the new handles.

        Raises:
            CADOperationError: If it is not possible.
        """
        created = self._edit_one(
            "offset", handle, lambda entity: _offset(entity, distance, side)
        )
        return [str(entity.dxf.handle) for entity in created]

    def connect_lines(
        self,
        first: str,
        second: str,
        radius: float = 0.0,
        distances: Optional[Tuple[float, float]] = None,
    ) -> Optional[str]:
        """Trim or extend two lines to their corner, and round it or cut it.

        Returns:
            Handle of the new arc or line, or None if the corner is sharp.

        Raises:
            CADOperationError: If it is not possible. The lines do not change.
        """
        operation = "chamfer" if distances else "fillet"
        other = self._edit_one(operation, second, lambda entity: entity)

        def connect(line: Any) -> Optional[str]:
            if line is other:
                raise ValueError("it needs two different lines")
            if {line.dxftype(), other.dxftype()} != {"LINE"}:
                raise ValueError("both must be lines")
            space = line.get_layout()
            if space is None or space is not other.get_layout():
                raise ValueError("the lines are not in the same space")
            pieces = read_pieces(line)[0], read_pieces(other)[0]
            corner = cut_corner(*pieces, radius, distances)
            for entity, piece in ((line, corner.first), (other, corner.second)):
                entity.dxf.start, entity.dxf.end = piece.start, piece.end
            if corner.connector is None:
                return None
            if corner.connector.bulge:
                center, size, *angles = arc_of(corner.connector)
                start, end = map(math.degrees, angles)
                arc = space.add_arc(center, size, start, end, dxfattribs=style_of(line))
                return str(arc.dxf.handle)
            ends = corner.connector.start, corner.connector.end
            return str(space.add_line(*ends, dxfattribs=style_of(line)).dxf.handle)

        return self._edit_one(operation, first, connect)

    def explode_entities(self, handles: List[str]) -> Dict[str, Any]:
        """Replace blocks and polylines by their parts.

        Returns:
            Dictionary with ``exploded`` (handle -> handles of its parts) and
            ``skipped`` (reason -> handles).
        """
        skipped: Dict[str, List[str]] = {}

        def explode(entity: Any) -> List[str]:
            space = entity.get_layout()
            if space is None:
                raise ValueError("it is part of another entity")
            parts = _parts(entity)
            if not parts:
                raise ValueError("it has no parts")
            for part in parts:
                space.add_entity(part)
                if part.dxftype() == "DIMENSION":
                    part.render()  # It needs its own picture
            space.delete_entity(entity)
            return [str(part.dxf.handle) for part in parts]

        exploded = self._for_each(handles, explode, skipped, editing=True)
        return {"exploded": exploded, "skipped": skipped}

    def match_properties(self, source: str, targets: List[str]) -> Dict[str, Any]:
        """Give some entities the layer, color, linetype and lineweight of another.

        Returns:
            Dictionary with ``changed`` (handles) and ``skipped`` (reason -> handles).

        Raises:
            CADOperationError: If there is no such source.
        """
        try:
            style = style_of(self._entity(source))
        except ValueError as e:
            raise CADOperationError("matchprop", f"{source}: {e}") from e
        skipped: Dict[str, List[str]] = {}

        def match(entity: Any) -> None:
            for name in _STYLE:
                entity.dxf.discard(name)
            entity.update_dxf_attribs(style)

        changed = self._for_each(targets, match, skipped, editing=True)
        return {"changed": list(changed), "skipped": skipped}

    def _edit_one(self, operation: str, handle: str, action: Any) -> Any:
        """Return what an action gives for an entity, or raise why it failed."""
        skipped: Dict[str, List[str]] = {}
        done = self._for_each([handle], action, skipped, editing=True)
        if skipped:
            raise CADOperationError(operation, f"{handle}: {next(iter(skipped))}")
        return next(iter(done.values()))
