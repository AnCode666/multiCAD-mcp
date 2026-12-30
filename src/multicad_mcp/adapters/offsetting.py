"""
Geometry of parallel polylines, for the drawings that have no CAD to compute them.

Every side is moved, and joined to the next one. Where the result crosses itself, only
the parts that are far enough from the original stay, so one outline can become several.
"""

import math
from typing import List, Optional, Sequence, Tuple, Union

from multicad_mcp.adapters.crossings import (
    Box,
    Piece,
    Point,
    arc_pieces,
    box_of,
    crossings,
    distance_to,
    middle,
    split_piece,
)
from multicad_mcp.adapters.outline_geometry import arc_center

_TOLERANCE = 1e-6
_FAR = 1e6  # Times the distance. No corner is extended so much
NOT_POSSIBLE = "there is no room for it at this distance"
_TOO_COMPLEX = "its shape is too complex to do it without a CAD application"

Path = List[Piece]
Wanted = Union[str, Tuple[float, float]]  # "in", "out" or a point of that side


def signed_area(pieces: Sequence[Piece]) -> float:
    """Return the area of a closed path, positive if it is counterclockwise."""
    total = 0.0
    x, y, _ = pieces[0].start
    for (x1, y1, _), (x2, y2, _), bulge in pieces:
        total += ((x1 - x) * (y2 - y) - (x2 - x) * (y1 - y)) / 2
        if bulge:
            turn = 4 * math.atan(bulge)
            radius = math.dist((x1, y1), (x2, y2)) * (1 + bulge**2) / (4 * abs(bulge))
            total += radius**2 * (turn - math.sin(turn)) / 2
    return total


def choose_side(pieces: Sequence[Piece], wanted: Wanted, has_inside: bool) -> int:
    """Return 1 if the wanted side is at the left of a path, or -1 if at the right.

    Args:
        pieces: The path.
        wanted: "in", "out" or a point.
        has_inside: Whether it is closed, or it is an arc.

    Raises:
        ValueError: If the side is not clear.
    """
    if not isinstance(wanted, str):
        return _side_of(pieces, wanted[0], wanted[1])
    if not has_inside:
        raise ValueError("it is open, so it needs a point of the side to use")
    inside = 1 if signed_area(pieces) > 0 else -1
    return inside if wanted == "in" else -inside


def _side_of(pieces: Sequence[Piece], x: float, y: float) -> int:
    distances = [distance_to(piece, x, y) for piece in pieces]
    nearest = min(distances)
    if nearest <= _TOLERANCE:
        raise ValueError("the point is on it, not at one side")
    sides, corner = [], []
    for piece, distance in zip(pieces, distances):
        if distance > nearest + _TOLERANCE:
            continue
        ends = [math.dist(end[:2], (x, y)) for end in piece[:2]]
        if min(ends) > nearest + _TOLERANCE and piece.bulge:
            start, end = piece.start[:2], piece.end[:2]
            center = arc_center(start, end, piece.bulge)
            inside = math.dist(center, start) - math.dist(center, (x, y))
            sides.append(math.copysign(1, inside * piece.bulge))
            continue
        at_end = ends[1] < ends[0]
        px, py, _ = piece.end if at_end else piece.start
        ux, uy = direction_of(piece, at_end)
        cross = ux * (y - py) - uy * (x - px)
        if abs(cross) <= _TOLERANCE:
            continue
        sides.append(math.copysign(1, cross))
        corner.append((at_end, ux, uy))
    if not sides:
        raise ValueError("the point is in line with its end, not at one side")
    if len(set(sides)) == 2 and len(corner) == 2:
        # Near a sharp corner, the outer side is the opposite to the turn
        (_, ux, uy), (_, vx, vy) = sorted(corner, reverse=True)
        return -1 if ux * vy - uy * vx > 0 else 1
    return int(sides[0])


def offset_path(pieces: Sequence[Piece], distance: float, closed: bool) -> List[Path]:
    """Return the paths parallel to another one, at its left if distance is positive.

    Raises:
        ValueError: If there is no result, or it is too complex.
    """
    raw = _raw_offset(pieces, distance, closed)
    cutters = [[piece] for piece in raw]
    if not closed:  # Near its ends, what is too close is round
        for x, y, z in (pieces[0].start, pieces[-1].end):
            cutters.append(arc_pieces((x, y, z), abs(distance), 0, math.tau))
    boxes = [box_of(cutter) for cutter in cutters]
    near = [(box_of([piece]), piece) for piece in pieces]
    parts: Path = []
    for index, piece in enumerate(raw):
        cuts = [
            point
            for other, cutter in enumerate(cutters)
            if other != index and _touch(boxes[index], boxes[other])
            for point in [*crossings([piece], cutter), *_ends_on(piece, cutter)]
        ]
        parts += [
            part
            for part in split_piece(piece, cuts)
            if _is_far(part, near, distance)
            and not any(_is_same(part, other) for other in parts)
        ]
    if closed:  # Where it has no width left, two sides go over each other
        backwards = [Piece(p.end, p.start, -p.bulge) for p in parts]
        parts = [p for p in parts if not any(_is_same(p, q) for q in backwards)]
    paths = _chains(parts, closed)
    if closed:
        area = signed_area(pieces)
        if distance * area > 0:  # Inward, an outline that turns around has vanished
            paths = [path for path in paths if signed_area(path) * area > 0]
    if not paths:
        raise ValueError(NOT_POSSIBLE)
    return [joined_path(path, closed) for path in paths]


def _ends_on(piece: Piece, others: Sequence[Piece]) -> List[Point]:
    """Return the ends of other pieces on this one, that can run along it."""
    return [
        end
        for other in others
        for end in other[:2]
        if distance_to(piece, end[0], end[1]) <= _TOLERANCE
    ]


def _is_same(part: Piece, other: Piece) -> bool:
    ends = zip((part.start, part.end, middle(part)), (*other[:2], middle(other)))
    return all(math.dist(a, b) <= 4 * _TOLERANCE for a, b in ends)


def _touch(a: Tuple[float, ...], b: Tuple[float, ...]) -> bool:
    margin = 2 * _TOLERANCE
    return (
        a[0] <= b[2] + margin
        and b[0] <= a[2] + margin
        and a[1] <= b[3] + margin
        and b[1] <= a[3] + margin
    )


def _is_far(part: Piece, pieces: Sequence[Tuple[Box, Piece]], distance: float) -> bool:
    x, y, _ = middle(part)
    limit = abs(distance) - 10 * _TOLERANCE
    return all(
        x < box[0] - limit
        or x > box[2] + limit
        or y < box[1] - limit
        or y > box[3] + limit
        or distance_to(piece, x, y) >= limit
        for box, piece in pieces
    )


def _moved(piece: Piece, distance: float) -> Piece:
    """Return a parallel side. An arc that disappears becomes a straight line."""
    (x1, y1, z), (x2, y2, _), bulge = piece
    if not bulge:
        length = math.dist((x1, y1), (x2, y2))
        dx, dy = -(y2 - y1) / length * distance, (x2 - x1) / length * distance
        return Piece((x1 + dx, y1 + dy, z), (x2 + dx, y2 + dy, z))
    cx, cy = arc_center((x1, y1), (x2, y2), bulge)
    radius = math.dist((cx, cy), (x1, y1))
    scale = 1 - math.copysign(distance, bulge * distance) / radius
    start = (cx + (x1 - cx) * scale, cy + (y1 - cy) * scale, z)
    end = (cx + (x2 - cx) * scale, cy + (y2 - cy) * scale, z)
    return Piece(start, end, bulge if scale * radius > _TOLERANCE else 0.0)


def direction_of(piece: Piece, at_end: bool) -> Tuple[float, float]:
    """Return the direction of a side at one of its ends."""
    (x1, y1, _), (x2, y2, _), bulge = piece
    angle = math.atan2(y2 - y1, x2 - x1)
    angle += 2 * math.atan(bulge) * (1 if at_end else -1)
    return math.cos(angle), math.sin(angle)


def _raw_offset(pieces: Sequence[Piece], distance: float, closed: bool) -> Path:
    raw = [_moved(piece, distance) for piece in pieces]
    joints: List[Optional[Piece]] = [None] * len(raw)
    for index in range(len(raw) if closed else len(raw) - 1):
        after = (index + 1) % len(raw)
        end, start = raw[index].end, raw[after].start
        if math.dist(end, start) <= _TOLERANCE:
            continue
        ux, uy = direction_of(pieces[index], at_end=True)
        vx, vy = direction_of(pieces[after], at_end=False)
        turn = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        if turn * distance < 0:  # The sides move away from each other
            corner = _extended_corner(raw[index], raw[after], abs(distance))
        else:
            corner = _nearest(crossings([raw[index]], [raw[after]]), raw[index].end)
        if corner:
            raw[index] = _with_end(raw[index], corner)
            raw[after] = _with_start(raw[after], corner)
        else:
            joints[index] = Piece(end, start, math.tan(turn / 4))
    return [
        piece
        for pair in zip(raw, joints)
        for piece in pair
        if piece and math.dist(piece.start, piece.end) > _TOLERANCE
    ]


def _extended_corner(first: Piece, second: Piece, distance: float) -> Optional[Point]:
    """Return the first point where two sides would meet if they were longer."""
    reach = _FAR * distance
    z = first.end[2]
    longer = []
    for piece, at_end in ((first, True), (second, False)):
        if piece.bulge:
            start, end = piece.start[:2], piece.end[:2]
            cx, cy = arc_center(start, end, piece.bulge)
            radius = math.dist((cx, cy), start)
            longer.append(arc_pieces((cx, cy, z), radius, 0, math.tau))
        else:
            ux, uy = direction_of(piece, at_end)
            sign = 1 if at_end else -1
            px, py, _ = piece.end if at_end else piece.start
            longer.append(
                [
                    Piece(
                        (px, py, z), (px + sign * ux * reach, py + sign * uy * reach, z)
                    )
                ]
            )
    return _nearest(crossings(*longer), first.end)


def _nearest(points: Sequence[Point], point: Point) -> Optional[Point]:
    return min(points, key=lambda other: math.dist(other, point), default=None)


def _with_end(piece: Piece, end: Point) -> Piece:
    if not piece.bulge:
        return Piece(piece.start, end)
    cx, cy = arc_center(piece.start[:2], piece.end[:2], piece.bulge)
    angles = [math.atan2(p[1] - cy, p[0] - cx) for p in (piece.start, end)]
    sign = math.copysign(1, piece.bulge)
    turn = (sign * (angles[1] - angles[0])) % math.tau
    return Piece(piece.start, end, sign * math.tan(turn / 4))


def _with_start(piece: Piece, start: Point) -> Piece:
    turned = _with_end(Piece(piece.end, piece.start, -piece.bulge), start)
    return Piece(start, piece.end, -turned.bulge)


def joined_path(path: Path, closed: bool) -> Path:
    """Join the consecutive parts of a path that are the same line or arc."""
    result: Path = []
    for part in path:
        if result and _continues(result[-1], part):
            part = _merged(result.pop(), part)
        result.append(part)
    if closed and len(result) > 2 and _continues(result[-1], result[0]):
        result = [_merged(result[-1], result[0]), *result[1:-1]]
    return result


def _continues(first: Piece, second: Piece) -> bool:
    if (first.bulge > 0) != (second.bulge > 0) or (first.bulge < 0) != (
        second.bulge < 0
    ):
        return False
    if first.bulge:
        centers = [arc_center(p.start[:2], p.end[:2], p.bulge) for p in (first, second)]
        turn = math.atan(first.bulge) + math.atan(second.bulge)
        if math.dist(*centers) > 10 * _TOLERANCE or abs(turn) >= math.pi / 2 - 0.01:
            return False
    ux, uy = direction_of(first, at_end=True)
    vx, vy = direction_of(second, at_end=False)
    return abs(ux * vy - uy * vx) <= _TOLERANCE and ux * vx + uy * vy > 0


def _merged(first: Piece, second: Piece) -> Piece:
    turn = math.atan(first.bulge) + math.atan(second.bulge)
    return Piece(first.start, second.end, math.tan(turn))


def _chains(parts: Path, closed: bool) -> List[Path]:
    """Join the parts that start where another one ends."""
    margin = 20 * _TOLERANCE
    following: List[Optional[int]] = []
    for part in parts:
        found = [
            index
            for index, other in enumerate(parts)
            if other is not part and math.dist(part.end, other.start) <= margin
        ]
        if len(found) > 1 or (closed and not found):
            raise ValueError(_TOO_COMPLEX)
        following.append(found[0] if found else None)
    if len({index for index in following if index is not None}) < len(
        [index for index in following if index is not None]
    ):
        raise ValueError(_TOO_COMPLEX)
    pending = set(range(len(parts)))
    # First the ones that nothing precedes: the starts of the open paths
    order = sorted(pending, key=lambda index: index in following)
    paths = []
    for first in order:
        path: Path = []
        index: Optional[int] = first
        while index is not None and index in pending:
            pending.remove(index)
            path.append(parts[index])
            index = following[index]
        if path:
            paths.append(path)
    return paths
