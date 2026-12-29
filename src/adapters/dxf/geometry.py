"""Crossing points and snap points of the DXF adapter."""

import math
from typing import Any, Dict, Iterator, List, Optional, Tuple

import ezdxf
from ezdxf import path as dxf_path

from adapters.crossings import (
    Piece,
    SnapPoint,
    arc_pieces,
    box_of,
    crossings,
    find_crossings,
    nearest_snaps,
    polyline_pieces,
    snap_points,
)
from adapters.dxf.base import DxfBase
from adapters.dxf.outlines import (
    flattened,
    is_closed,
    is_flat_polyline,
    polyline_vertices,
)

_CURVES = ("LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE")


def _is_mirrored(entity: Any) -> bool:
    """Return whether an entity is drawn from below, as mirrored ones often are.

    Raises:
        ValueError: If its plane is tilted.
    """
    x, y, z = entity.dxf.extrusion
    if math.hypot(x, y) > 1e-6:
        raise ValueError("it is in a tilted plane")
    return bool(z < 0)


def _mirror(piece: Piece) -> Piece:
    (x1, y1, z1), (x2, y2, z2), bulge = piece
    return Piece((-x1, y1, -z1), (-x2, y2, -z2), -bulge)


def _pieces(entity: Any) -> List[Piece]:
    """Return the lines and arcs of an entity. The other curves are approximate."""
    kind = entity.dxftype()
    if kind == "INSERT":
        copies = entity.multi_insert() if entity.mcount > 1 else [entity]
        return [
            piece
            for copy in copies
            for part in copy.virtual_entities()
            if part.dxftype() in (*_CURVES, "INSERT")
            for piece in _pieces(part)
        ]
    if kind == "LINE":
        return [Piece(tuple(entity.dxf.start), tuple(entity.dxf.end))]
    if kind == "POLYLINE" and entity.is_3d_polyline:
        points = [tuple(vertex.dxf.location) for vertex in entity.vertices]
        return polyline_pieces(points, [0.0] * len(points), entity.is_closed)
    if kind in ("ELLIPSE", "SPLINE"):
        curve = dxf_path.make_path(entity)
        points = [(x, y, curve.start.z) for x, y in flattened(curve)]
        return polyline_pieces(points, [0.0] * len(points), False)
    if kind in ("CIRCLE", "ARC"):
        start, turn = 0.0, math.tau
        if kind == "ARC":
            start = math.radians(entity.dxf.start_angle)
            turn = math.radians(entity.dxf.end_angle) - start
            turn = turn % math.tau or math.tau
        pieces = arc_pieces(tuple(entity.dxf.center), entity.dxf.radius, start, turn)
    elif is_flat_polyline(entity):
        vertices, bulges, height = polyline_vertices(entity)
        points = [(x, y, height) for x, y in vertices]
        pieces = polyline_pieces(points, bulges, entity.is_closed)
    else:
        raise ValueError("it is not a line, a curve or a block")
    return [_mirror(piece) for piece in pieces] if _is_mirrored(entity) else pieces


def _snaps(entity: Any) -> Iterator[SnapPoint]:
    kind = entity.dxftype()
    if kind == "CIRCLE":
        return snap_points([], center=tuple(entity.ocs().to_wcs(entity.dxf.center)))
    if kind == "ARC":
        whole = _pieces(entity)
        turn = 4 * math.atan(whole[0].bulge) * 2
        arc = Piece(whole[0].start, whole[1].end, math.tan(turn / 4))
        center = tuple(entity.ocs().to_wcs(entity.dxf.center))
        return snap_points([arc], center=center)
    if kind == "ELLIPSE":
        ends = [] if is_closed(entity) else [entity.start_point, entity.end_point]
        center = tuple(entity.dxf.center)
        return snap_points([], [tuple(end) for end in ends], center)
    if kind == "SPLINE":
        curve = entity.construction_tool()
        ends = [] if is_closed(entity) else [curve.point(0), curve.point(curve.max_t)]
        return snap_points([], [tuple(end) for end in ends])
    return snap_points(_pieces(entity))


class DxfGeometryMixin(DxfBase):
    """Mixin for crossing points and snap points. The other adapters use it too."""

    def find_intersections(
        self, handles: Optional[List[str]] = None, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """Find where some entities cross or touch each other.

        Ellipses and splines are approximate.

        Raises:
            CADOperationError: If the layer does not exist or there are too many.
        """
        skipped: Dict[str, List[str]] = {}
        if layer:
            handles = self._handles_on_layer(layer, "intersections")

        def read(entity: Any) -> List[Piece]:
            pieces = _pieces(entity)
            if not pieces:
                raise ValueError("it has no lines or curves")
            return pieces

        pieces = self._for_each(handles or [], read, skipped)
        points = find_crossings(
            {handle: box_of(found) for handle, found in pieces.items()},
            lambda a, b: crossings(pieces[a], pieces[b]),
        )
        return {"compared": len(pieces), "points": points, "skipped": skipped}

    def find_snap_points(
        self, x: float, y: float, tolerance: float
    ) -> List[Dict[str, Any]]:
        """Return the ends, midpoints and centers of model space near a point."""

        def every() -> Iterator[Tuple[str, SnapPoint]]:
            for entity in self._model:
                if entity.dxftype() in _CURVES:
                    try:
                        points = list(_snaps(entity))
                    except (ValueError, ezdxf.DXFError):  # Meshes and tilted planes
                        continue
                    for point in points:
                        yield str(entity.dxf.handle), point

        return nearest_snaps(every(), x, y, tolerance)
