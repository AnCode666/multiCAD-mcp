"""
Geometry of crossing points and snap points.

A piece is a straight side or an arc between two points, both in world coordinates. Its
bulge is the same as in a polyline: the tangent of a quarter of the angle of the arc.
"""

import math
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    Iterator,
    List,
    NamedTuple,
    Optional,
    Sequence,
    Tuple,
)

from multicad_mcp.adapters.outline_geometry import arc_center
from multicad_mcp.core import CADOperationError

Point = Tuple[float, float, float]
Box = Tuple[float, float, float, float]  # Left, bottom, right, top

_TOLERANCE = 1e-6
_PARALLEL = 1e-9  # Sine of the angle between two lines
_MAX_PAIRS = 100000


class Piece(NamedTuple):
    start: Point
    end: Point
    bulge: float = 0.0


class SnapPoint(NamedTuple):
    kind: str
    point: Point


SNAP_KINDS = ("endpoint", "midpoint", "center")


def polyline_pieces(
    points: Sequence[Point], bulges: Sequence[float], closed: bool
) -> List[Piece]:
    """Return the sides of a polyline."""
    ends = [*points[1:], points[0]] if closed else points[1:]
    return [Piece(*side) for side in zip(points, ends, bulges) if side[0] != side[1]]


def arc_pieces(center: Point, radius: float, start: float, turn: float) -> List[Piece]:
    """Return an arc in two halves, so that it can be a whole circle. In radians."""

    def at(angle: float) -> Point:
        x, y, z = center
        return x + radius * math.cos(angle), y + radius * math.sin(angle), z

    middle, bulge = start + turn / 2, math.tan(turn / 8)
    return [
        Piece(at(start), at(middle), bulge),
        Piece(at(middle), at(start + turn), bulge),
    ]


def mirrored(piece: Piece) -> Piece:
    """Return a piece seen from below, as the CAD stores the mirrored entities."""
    (x1, y1, z1), (x2, y2, z2), bulge = piece
    return Piece((-x1, y1, -z1), (-x2, y2, -z2), -bulge)


def middle(piece: Piece) -> Point:
    """Return the point halfway along a piece."""
    (x1, y1, z1), (x2, y2, z2), bulge = piece
    return (
        (x1 + x2 + bulge * (y2 - y1)) / 2,
        (y1 + y2 - bulge * (x2 - x1)) / 2,
        (z1 + z2) / 2,
    )


def box_of(pieces: Iterable[Piece]) -> Box:
    """Return a rectangle that contains some pieces. It can be larger than needed."""
    xs: List[float] = []
    ys: List[float] = []
    for start, end, bulge in pieces:
        margin = 0.0
        if bulge:
            # No point of an arc is further from its chord than its middle
            margin = math.dist(start[:2], end[:2]) * abs(bulge) / 2 + _TOLERANCE
        xs += (min(start[0], end[0]) - margin, max(start[0], end[0]) + margin)
        ys += (min(start[1], end[1]) - margin, max(start[1], end[1]) + margin)
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a: Box, b: Box) -> bool:
    return (
        a[0] <= b[2] + _TOLERANCE
        and b[0] <= a[2] + _TOLERANCE
        and a[1] <= b[3] + _TOLERANCE
        and b[1] <= a[3] + _TOLERANCE
    )


class _Side:
    """A piece in coordinates near the origin, which keeps the precision."""

    def __init__(self, piece: Piece, x: float, y: float):
        (x1, y1, self.z), (x2, y2, z2), self.bulge = piece
        self.start = (x1 - x, y1 - y)
        self.vector = (x2 - x1, y2 - y1)
        self.rise = z2 - self.z
        self.length = math.hypot(*self.vector)
        if self.bulge:
            end = (x2 - x, y2 - y)
            self.center = arc_center(self.start, end, self.bulge)
            self.radius = math.dist(self.center, self.start)
            self.turn = 4 * math.atan(self.bulge)

    def fraction(self, x: float, y: float) -> Optional[float]:
        """Return where a point of the line or circle is, or None if it is outside."""
        if self.bulge:
            from_center = (x - self.center[0], y - self.center[1])
            start = (self.start[0] - self.center[0], self.start[1] - self.center[1])
            angle = math.atan2(
                start[0] * from_center[1] - start[1] * from_center[0],
                start[0] * from_center[0] + start[1] * from_center[1],
            )
            margin = _TOLERANCE / self.radius
            angle = math.copysign(1, self.turn) * angle
            if angle < -margin:
                angle += math.tau
            return angle / abs(self.turn) if angle <= abs(self.turn) + margin else None
        along = (x - self.start[0]) * self.vector[0] + (
            y - self.start[1]
        ) * self.vector[1]
        fraction, margin = along / self.length**2, _TOLERANCE / self.length
        return fraction if -margin <= fraction <= 1 + margin else None


def _line_and_line(a: _Side, b: _Side) -> List[Tuple[float, float]]:
    (ax, ay), (bx, by) = a.vector, b.vector
    cross = ax * by - ay * bx
    if abs(cross) <= _PARALLEL * a.length * b.length:
        return []
    dx, dy = b.start[0] - a.start[0], b.start[1] - a.start[1]
    t = (dx * by - dy * bx) / cross
    return [(a.start[0] + t * ax, a.start[1] + t * ay)]


def _around(
    foot: Tuple[float, float], direction: Tuple[float, float], squared: float, r: float
) -> List[Tuple[float, float]]:
    """Return the two points at both sides of another, or that one if they touch."""
    if squared < -2 * r * _TOLERANCE:
        return []
    if squared <= 2 * r * _TOLERANCE:
        return [foot]
    half = math.sqrt(squared)
    return [
        (foot[0] + sign * half * direction[0], foot[1] + sign * half * direction[1])
        for sign in (-1, 1)
    ]


def _line_and_arc(line: _Side, arc: _Side) -> List[Tuple[float, float]]:
    ux, uy = line.vector[0] / line.length, line.vector[1] / line.length
    dx, dy = arc.center[0] - line.start[0], arc.center[1] - line.start[1]
    along, distance = dx * ux + dy * uy, dx * uy - dy * ux
    foot = (line.start[0] + along * ux, line.start[1] + along * uy)
    return _around(foot, (ux, uy), arc.radius**2 - distance**2, arc.radius)


def _arc_and_arc(a: _Side, b: _Side) -> List[Tuple[float, float]]:
    dx, dy = b.center[0] - a.center[0], b.center[1] - a.center[1]
    distance = math.hypot(dx, dy)
    if distance <= _TOLERANCE:
        return []
    ux, uy = dx / distance, dy / distance
    along = (distance**2 + a.radius**2 - b.radius**2) / (2 * distance)
    foot = (a.center[0] + along * ux, a.center[1] + along * uy)
    return _around(foot, (-uy, ux), a.radius**2 - along**2, a.radius)


def _piece_crossings(a: Piece, b: Piece) -> Iterator[Point]:
    x, y, _ = a.start
    first, second = _Side(a, x, y), _Side(b, x, y)
    if not first.length or not second.length:  # Vertical
        return
    if first.bulge and second.bulge:
        points = _arc_and_arc(first, second)
    elif first.bulge:
        points = _line_and_arc(second, first)
    elif second.bulge:
        points = _line_and_arc(first, second)
    else:
        points = _line_and_line(first, second)
    for px, py in points:
        t, u = first.fraction(px, py), second.fraction(px, py)
        if t is None or u is None:
            continue
        height = first.z + t * first.rise
        if abs(height - second.z - u * second.rise) <= _TOLERANCE:
            yield px + x, py + y, height


def split_piece(piece: Piece, points: Iterable[Point]) -> List[Piece]:
    """Cut a piece at some of its points. The ends of the piece do not cut it."""
    x, y, _ = piece.start
    side = _Side(piece, x, y)
    cuts = {0.0: piece.start, 1.0: piece.end}
    for point in points:
        fraction = side.fraction(point[0] - x, point[1] - y)
        ends = (piece.start, piece.end)
        if fraction is not None and all(
            math.dist(point[:2], end[:2]) > 2 * _TOLERANCE for end in ends
        ):
            cuts[fraction] = point
    ordered = sorted(cuts.items())
    turn = 4 * math.atan(piece.bulge)
    return [
        Piece(start, end, math.tan(turn * (to - since) / 4))
        for (since, start), (to, end) in zip(ordered, ordered[1:])
        if math.dist(start, end) > 2 * _TOLERANCE
    ]


def length_of(piece: Piece) -> float:
    """Return the length in plan of a piece."""
    chord = math.dist(piece.start[:2], piece.end[:2])
    if not piece.bulge:
        return chord
    return chord * math.atan(piece.bulge) * (1 + piece.bulge**2) / piece.bulge


def nearest_on(piece: Piece, x: float, y: float) -> Tuple[float, float]:
    """Return the distance in plan to a piece, and where the nearest point is.

    That is a fraction of the piece, from 0 at its start to 1 at its end.
    """
    side = _Side(piece, x, y)
    nearest = None
    if side.bulge:
        to_center = math.hypot(*side.center)
        if to_center > _TOLERANCE:
            scale = 1 - side.radius / to_center
            nearest = (side.center[0] * scale, side.center[1] * scale)
    elif side.length:
        along = -(side.start[0] * side.vector[0] + side.start[1] * side.vector[1])
        fraction = along / side.length**2
        nearest = (
            side.start[0] + fraction * side.vector[0],
            side.start[1] + fraction * side.vector[1],
        )
    if nearest is not None and side.length:
        inside = side.fraction(*nearest)
        if inside is not None:
            return math.hypot(*nearest), min(1.0, max(0.0, inside))
    to_start, to_end = (math.dist(end[:2], (x, y)) for end in piece[:2])
    return (to_start, 0.0) if to_start <= to_end else (to_end, 1.0)


def distance_to(piece: Piece, x: float, y: float) -> float:
    """Return the distance in plan from a point to a piece."""
    return nearest_on(piece, x, y)[0]


def part_of(piece: Piece, since: float, to: float) -> Piece:
    """Return the part of a piece between two fractions, backwards if needed."""

    def at(fraction: float) -> Point:
        if fraction in (0.0, 1.0):
            return piece.end if fraction else piece.start
        (x1, y1, z1), (x2, y2, z2), bulge = piece
        z = z1 + fraction * (z2 - z1)
        if not bulge:
            return x1 + fraction * (x2 - x1), y1 + fraction * (y2 - y1), z
        x, y = arc_center((x1, y1), (x2, y2), bulge)
        angle = 4 * math.atan(bulge) * fraction
        cos, sin = math.cos(angle), math.sin(angle)
        dx, dy = x1 - x, y1 - y
        return x + dx * cos - dy * sin, y + dx * sin + dy * cos, z

    return Piece(at(since), at(to), math.tan(math.atan(piece.bulge) * (to - since)))


def crossings(first: Sequence[Piece], second: Sequence[Piece]) -> List[Point]:
    """Return the points where two entities cross or touch.

    As in AutoCAD, two lines along the same line have none.
    """
    first_box, second_box = box_of(first), box_of(second)
    near_first = [(p, box_of([p])) for p in first if _overlap(box_of([p]), second_box)]
    near_second = [(p, box_of([p])) for p in second if _overlap(box_of([p]), first_box)]
    return [
        point
        for a, a_box in near_first
        for b, b_box in near_second
        if _overlap(a_box, b_box)
        for point in _piece_crossings(a, b)
    ]


def _different(points: Iterable[Point]) -> List[Point]:
    """Leave out the repeated points, such as a corner that belongs to two sides."""
    found: List[Point] = []
    for point in points:
        if all(math.dist(point, other) > 2 * _TOLERANCE for other in found):
            found.append(point)
    return found


def _pairs(boxes: Dict[str, Box]) -> List[Tuple[str, str]]:
    """Return the entities that are near each other.

    Raises:
        CADOperationError: If there are too many.
    """
    pairs = []
    active: List[str] = []
    for handle in sorted(boxes, key=lambda item: boxes[item][0]):
        left = boxes[handle][0] - _TOLERANCE
        active = [other for other in active if boxes[other][2] >= left]
        pairs += [
            (other, handle) for other in active if _overlap(boxes[other], boxes[handle])
        ]
        if len(pairs) > _MAX_PAIRS:
            raise CADOperationError(
                "intersections",
                f"more than {_MAX_PAIRS} pairs of entities are near each other. "
                "Choose fewer entities",
            )
        active.append(handle)
    return pairs


def find_crossings(
    boxes: Dict[str, Box], cross: Callable[[str, str], Iterable[Point]]
) -> List[Dict[str, Any]]:
    """Return the crossing points of every pair of entities.

    Args:
        boxes: Rectangle around each entity, by handle.
        cross: Function that returns the crossing points of two of them.
    """
    return [
        {"point": point, "handles": list(pair)}
        for pair in _pairs(boxes)
        for point in _different(cross(*pair))
    ]


def snap_points(
    pieces: Sequence[Piece],
    ends: Sequence[Point] = (),
    center: Optional[Point] = None,
) -> Iterator[SnapPoint]:
    """Return the snap points of an entity.

    Args:
        pieces: Its lines and arcs.
        ends: Its ends, if it is another kind of curve.
        center: Its center, if it has one.
    """
    for point in dict.fromkeys([p for piece in pieces for p in piece[:2]] + [*ends]):
        yield SnapPoint("endpoint", point)
    for piece in pieces:
        yield SnapPoint("midpoint", middle(piece))
    if center:
        yield SnapPoint("center", center)


def nearest_snaps(
    found: Iterable[Tuple[str, SnapPoint]], x: float, y: float, tolerance: float
) -> List[Dict[str, Any]]:
    """Return the snap points near another point, first the nearest ones.

    Args:
        found: Handle of an entity and one of its points.
        x: X coordinate.
        y: Y coordinate.
        tolerance: Largest distance, measured in plan.
    """
    near: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for handle, (kind, point) in found:
        distance = math.hypot(point[0] - x, point[1] - y)
        if distance <= tolerance:
            key = (kind, *(round(value / _TOLERANCE) for value in point))
            snap = {"kind": kind, "point": point, "distance": distance, "handles": []}
            handles = near.setdefault(key, snap)["handles"]
            if handle not in handles:
                handles.append(handle)
    return sorted(near.values(), key=lambda snap: snap["distance"])
