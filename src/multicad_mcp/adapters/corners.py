"""Geometry of the corner of two lines: fillets and chamfers."""

import math
from typing import NamedTuple, Optional, Tuple

from multicad_mcp.adapters.crossings import Piece, Point
from multicad_mcp.adapters.outline_geometry import arc_center

_TOLERANCE = 1e-6
_PARALLEL = 1e-9  # Sine of the angle between two lines


class Corner(NamedTuple):
    """The lines after the change, and the arc or line that connects them."""

    first: Piece
    second: Piece
    connector: Optional[Piece]


def cut_corner(
    first: Piece, second: Piece, radius: float, distances: Optional[Tuple[float, float]]
) -> Corner:
    """Trim or extend two lines to a corner, and round it or cut it.

    The longest part of each line, from the corner, is the one that stays.

    Args:
        first: A line.
        second: Another line.
        radius: Radius of the arc. 0 leaves a sharp corner.
        distances: Distance from the corner to the cut in each line, instead of an arc.

    Raises:
        ValueError: If it is not possible.
    """
    z = first.start[2]
    if any(abs(end[2] - z) > _TOLERANCE for end in (*first[:2], *second[:2])):
        raise ValueError("the lines are not at the same height")
    x, y = _corner(first, second)
    (far_1, ux, uy, length_1), (far_2, vx, vy, length_2) = (
        _from_corner(line, x, y) for line in (first, second)
    )
    cross, dot = ux * vy - uy * vx, ux * vx + uy * vy
    if distances is None:
        half = math.atan2(abs(cross), dot) / 2  # Of the angle between the lines
        distances = (radius / math.tan(half),) * 2
    if distances[0] >= length_1 - _TOLERANCE or distances[1] >= length_2 - _TOLERANCE:
        raise ValueError("the lines are too short")
    start = (x + ux * distances[0], y + uy * distances[0], z)
    end = (x + vx * distances[1], y + vy * distances[1], z)
    connector = None
    if math.dist(start, end) > _TOLERANCE:
        bulge = 0.0
        if radius:
            # From the first line to the second one, always the short way
            bulge = math.copysign(math.tan((math.pi - 2 * half) / 4), -cross)
        connector = Piece(start, end, bulge)
    return Corner(
        _replace_near_end(first, far_1, start),
        _replace_near_end(second, far_2, end),
        connector,
    )


def _corner(first: Piece, second: Piece) -> Tuple[float, float]:
    (x1, y1, _), (x2, y2, _), _ = first
    (x3, y3, _), (x4, y4, _), _ = second
    ax, ay, bx, by = x2 - x1, y2 - y1, x4 - x3, y4 - y3
    cross = ax * by - ay * bx
    if abs(cross) <= _PARALLEL * math.hypot(ax, ay) * math.hypot(bx, by):
        raise ValueError("the lines are parallel")
    t = ((x3 - x1) * by - (y3 - y1) * bx) / cross
    return x1 + t * ax, y1 + t * ay


def _from_corner(line: Piece, x: float, y: float) -> Tuple[Point, float, float, float]:
    """Return the farthest end of a line, its direction and its distance."""
    far = max(line[:2], key=lambda end: math.dist(end[:2], (x, y)))
    length = math.dist(far[:2], (x, y))
    return far, (far[0] - x) / length, (far[1] - y) / length, length


def _replace_near_end(line: Piece, far: Point, point: Point) -> Piece:
    return Piece(point, line.end) if far == line.end else Piece(line.start, point)


def arc_of(piece: Piece) -> Tuple[Point, float, float, float]:
    """Return the center, radius and angles of an arc, always counterclockwise."""
    start, end = piece.start, piece.end
    x, y = arc_center(start[:2], end[:2], piece.bulge)
    if piece.bulge < 0:
        start, end = end, start
    angles = [math.atan2(point[1] - y, point[0] - x) for point in (start, end)]
    return (x, y, start[2]), math.dist((x, y), start[:2]), angles[0], angles[1]
