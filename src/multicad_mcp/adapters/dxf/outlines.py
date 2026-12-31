"""Outlines and measures of the entities of a DXF file."""

import math
from typing import Any, List, Optional, Tuple

from ezdxf import path as dxf_path

from multicad_mcp.adapters.outline_geometry import (
    Vertex,
    in_outline,
    outline_area,
    outline_length,
)

_TOLERANCE = 1e-6
_FLATTENING = 1e-6  # Of the size of the curve
_SPLINE_FRAME = 16  # Flag of the vertices that only control the curve
_IGNORE_INNER = 2  # Style of the hatches that fill everything
_ONLY_OUTER = 1

Outline = Tuple[List[Vertex], List[float], float]  # Vertices, bulges and elevation


def polyline_vertices(entity: Any) -> Outline:
    """Return the points of a flat polyline, which can be open."""
    if entity.dxftype() == "LWPOLYLINE":
        # Without get_points, which is slow: it reads the format again for each point
        points = [(float(p[0]), float(p[1]), float(p[4])) for p in entity.lwpoints]
        elevation = entity.dxf.elevation
    else:
        points = [
            (v.dxf.location.x, v.dxf.location.y, v.dxf.bulge)
            for v in entity.vertices
            if not v.dxf.flags & _SPLINE_FRAME
        ]
        elevation = entity.dxf.elevation.z
    return [(x, y) for x, y, _ in points], [b for _, _, b in points], elevation


def arc_length(entity: Any) -> float:
    """Return the length of an arc."""
    turn = (entity.dxf.end_angle - entity.dxf.start_angle) % 360 or 360
    return float(entity.dxf.radius * math.radians(turn))


def is_flat_polyline(entity: Any) -> bool:
    """Return whether an entity is a polyline with all its points in a plane."""
    kind = entity.dxftype()
    return kind == "LWPOLYLINE" or (kind == "POLYLINE" and entity.is_2d_polyline)


def is_closed(entity: Any) -> bool:
    """Return whether an entity with area is closed."""
    kind = entity.dxftype()
    if kind == "ELLIPSE":
        turn = abs(entity.dxf.end_param - entity.dxf.start_param)
        return abs(turn - math.tau) < _TOLERANCE
    if kind == "SPLINE":
        curve = entity.construction_tool()
        start, end = curve.point(0), curve.point(curve.max_t)
        return entity.closed or start.isclose(end, abs_tol=_TOLERANCE)
    if not is_flat_polyline(entity) or entity.is_closed:
        return True
    return _comes_back(polyline_vertices(entity)[0])


def _comes_back(vertices: List[Vertex]) -> bool:
    """Return whether it is drawn back to the first point, often without closing it."""
    return len(vertices) > 2 and math.dist(vertices[0], vertices[-1]) < _TOLERANCE


def read_outline(entity: Any) -> Outline:
    """Return a closed polyline or a circle.

    Raises:
        ValueError: If it is something else.
    """
    if entity.dxftype() == "CIRCLE":
        (x, y, z), radius = entity.dxf.center, entity.dxf.radius
        return [(x - radius, y), (x + radius, y)], [1.0, 1.0], z
    if not is_flat_polyline(entity):
        raise ValueError("it is not a polyline or a circle")
    outline = polyline_vertices(entity)
    if not entity.is_closed and not _comes_back(outline[0]):
        raise ValueError("it is open")
    if not outline[0]:
        raise ValueError("it has no points")
    return outline


def contains(entity: Any, x: float, y: float) -> bool:
    """Return whether a point is inside a closed polyline or a circle."""
    try:
        vertices, bulges, _ = read_outline(entity)
    except ValueError:
        return False
    return in_outline(x, y, vertices, bulges)


def flattened(path: Any) -> List[Vertex]:
    """Return a curve as a polygon."""
    if not len(path):
        return []
    points = list(path.control_vertices())
    size = max(
        max(p[axis] for p in points) - min(p[axis] for p in points) for axis in (0, 1)
    )
    if size <= 0:
        return []
    return [(p.x, p.y) for p in path.flattening(size * _FLATTENING)]


def curve_points(entity: Any) -> List[Vertex]:
    """Return a closed ellipse or spline as a polygon."""
    return flattened(dxf_path.make_path(entity))


def _hatch_loops(entity: Any) -> List[Tuple[List[Vertex], List[float]]]:
    loops = []
    for boundary in entity.paths:
        if hasattr(boundary, "vertices"):  # The others are made of edges
            points = boundary.vertices
            loops.append(([(p[0], p[1]) for p in points], [p[2] for p in points]))
        else:
            points = flattened(dxf_path.from_hatch_boundary_path(boundary))
            loops.append((points, [0.0] * len(points)))
    return [loop for loop in loops if len(loop[0]) > 1]


def _hatch_area(entity: Any) -> float:
    """Return the filled area: the loops inside others are holes, and so on."""
    loops = _hatch_loops(entity)
    deepest = {_ONLY_OUTER: 1, _IGNORE_INNER: 0}.get(entity.dxf.hatch_style, len(loops))
    total = 0.0
    for index, (vertices, bulges) in enumerate(loops):
        (x1, y1), (x2, y2) = vertices[:2]
        x, y = (x1 + x2) / 2, (y1 + y2) / 2
        depth = sum(
            in_outline(x, y, *other) for i, other in enumerate(loops) if i != index
        )
        if depth <= deepest:
            total += (-1) ** depth * outline_area(vertices, bulges)
    return total


def measure(entity: Any) -> Tuple[float, Optional[float]]:
    """Return the area and the perimeter of a closed entity.

    The perimeter is None for the same entities as with a CAD.

    Raises:
        ValueError: If it has no area or it is open.
    """
    kind = entity.dxftype()
    if kind == "REGION":
        raise ValueError("the area of a region needs a CAD application")
    if kind == "HATCH":
        return _hatch_area(entity), None
    if kind not in ("CIRCLE", "ELLIPSE", "SPLINE") and not is_flat_polyline(entity):
        raise ValueError("it has no area")
    if not is_closed(entity):
        raise ValueError("it is open")
    if kind == "ELLIPSE":
        return math.pi * entity.dxf.major_axis.magnitude**2 * entity.dxf.ratio, None
    if kind == "SPLINE":
        points = curve_points(entity)
        return outline_area(points, [0.0] * len(points)) if points else 0.0, None
    vertices, bulges, _ = read_outline(entity)
    return outline_area(vertices, bulges), outline_length(vertices, bulges)
