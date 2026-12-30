"""
Finds the closed outline around a point, made by lines and arcs that cross each other.

It goes along the side of the lines that faces the point, turning to that side as much as
possible at each crossing, until it comes back to the start.
"""

import math
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from multicad_mcp.adapters.crossings import (
    Piece,
    Point,
    box_of,
    crossings,
    distance_to,
    length_of,
    nearest_on,
    part_of,
)
from multicad_mcp.adapters.offsetting import (
    Path,
    direction_of,
    joined_path,
    signed_area,
)
from multicad_mcp.adapters.outline_geometry import in_outline

_TOLERANCE = 1e-6
_SAME_ANGLE = 1e-6
_SAME_END = 1e-5  # Real drawings have ends that do not match exactly
_RAYS = (0.1234, 1.7321, 3.3017, 4.9012)  # Odd angles, that rarely go through a corner
_MAX_LOOSE = 5


class Outline(NamedTuple):
    path: Path
    loose_ends: List[Point]


class _Way(NamedTuple):
    """A place on a piece, and whether it goes to its end (1) or to its start (-1)."""

    piece: int
    fraction: float
    sign: int


class _Network:
    def __init__(self, pieces: Sequence[Piece]):
        self.pieces = pieces
        self._boxes = [box_of([piece]) for piece in pieces]
        self._nodes: Dict[int, List[Tuple[float, List[Tuple[int, float]]]]] = {}

    def nodes(self, index: int) -> List[Tuple[float, List[Tuple[int, float]]]]:
        """Return where a piece meets others: its fraction, and the others with theirs."""
        if index not in self._nodes:
            self._nodes[index] = self._find_nodes(index)
        return self._nodes[index]

    def _find_nodes(self, index: int) -> List[Tuple[float, List[Tuple[int, float]]]]:
        piece = self.pieces[index]
        margin = 2 * _TOLERANCE
        left, bottom, right, top = self._boxes[index]
        left, right = left - margin, right + margin
        bottom, top = bottom - margin, top + margin
        found: List[Tuple[float, List[Tuple[int, float]]]] = [(0.0, []), (1.0, [])]
        for other, (a, b, c, d) in enumerate(self._boxes):
            if a > right or c < left or b > top or d < bottom or other == index:
                continue
            across = self.pieces[other]
            for x, y, _ in [*crossings([piece], [across]), *piece[:2], *across[:2]]:
                if not (left <= x <= right and bottom <= y <= top):
                    continue
                if not (
                    a - margin <= x <= c + margin and b - margin <= y <= d + margin
                ):
                    continue
                away, fraction = nearest_on(piece, x, y)
                other_away, other_fraction = nearest_on(across, x, y)
                if max(away, other_away) <= 2 * _TOLERANCE:
                    found.append((fraction, [(other, other_fraction)]))
        length = length_of(piece)
        nodes: List[Tuple[float, List[Tuple[int, float]]]] = []
        for fraction, others in sorted(found):
            if nodes and (fraction - nodes[-1][0]) * length <= 4 * _TOLERANCE:
                same = 1.0 if fraction == 1.0 else nodes[-1][0]
                nodes[-1] = (same, nodes[-1][1] + others)
            else:
                nodes.append((fraction, others))
        return nodes

    def heading(self, way: _Way) -> Tuple[float, float, float]:
        """Return the direction of a way, and how much it curves to the left."""
        piece = self.pieces[way.piece]
        ux, uy = direction_of(piece, at_end=False)
        curve = 0.0
        if piece.bulge:
            angle = 4 * math.atan(piece.bulge) * way.fraction
            cos, sin = math.cos(angle), math.sin(angle)
            ux, uy = ux * cos - uy * sin, ux * sin + uy * cos
            chord = math.dist(piece.start[:2], piece.end[:2])
            curve = 4 * piece.bulge / (chord * (1 + piece.bulge**2))
        return ux * way.sign, uy * way.sign, curve * way.sign

    def advance(self, way: _Way, avoid: Set[_Way]) -> Tuple[float, Optional[_Way]]:
        """Go to the next node. Return where it is, and the way that is most to the left.

        There is no way at a loose end.
        """
        # A bit further, because the places on each piece are not exactly the same
        margin = 4 * _TOLERANCE / length_of(self.pieces[way.piece])
        fraction, others = min(
            (
                node
                for node in self.nodes(way.piece)
                if (node[0] - way.fraction) * way.sign > margin
            ),
            key=lambda node: abs(node[0] - way.fraction),
        )
        ways = [
            _Way(index, place, sign)
            for index, place in [(way.piece, fraction), *others]
            for sign in (1, -1)
            if _Way(index, place, sign) not in avoid
            and self._is_free(index, place, sign)
        ]
        ux, uy, curve = self.heading(_Way(way.piece, fraction, way.sign))

        def turn(option: _Way) -> Tuple[float, float]:
            vx, vy, bend = self.heading(option)
            angle = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
            if math.pi - abs(angle) <= _SAME_ANGLE:
                # It goes back: along the same line, or at one side of it
                back = bend + curve
                if abs(back) <= _SAME_ANGLE:
                    return -math.inf, 0.0
                angle = math.pi if back < 0 else -math.pi
            return round(angle / _SAME_ANGLE) * _SAME_ANGLE, bend

        best = max(ways, key=turn, default=None)
        if best is None or turn(best)[0] == -math.inf:
            return fraction, None
        return fraction, best

    def _is_free(self, index: int, fraction: float, sign: int) -> bool:
        """Return whether a piece goes on from a node."""
        piece = self.pieces[index]
        end = piece.end if sign > 0 else piece.start
        place = part_of(piece, 0.0, fraction).end
        return math.dist(end, place) > 4 * _TOLERANCE


def trace_outline(pieces: Sequence[Piece], x: float, y: float) -> Outline:
    """Return the smallest closed outline around a point, counterclockwise.

    Raises:
        ValueError: If there is none, or the point is on a line.
    """
    flat = _welded(pieces)
    if not flat:
        raise ValueError("there are no lines around this point")
    if any(distance_to(piece, x, y) <= 2 * _TOLERANCE for piece in flat):
        raise ValueError("the point is on a line, not inside an outline")
    network = _Network(flat)
    seen: Path = []
    loose: List[Point] = []
    for index, hit in _hits(flat, x, y):
        if any(distance_to(piece, *hit[:2]) <= 2 * _TOLERANCE for piece in seen):
            continue
        path, ends = _walk(network, index, hit, (x, y))
        loose += [end for end in ends if end not in loose]
        seen += path
        for loop in _loops(path):
            if signed_area(loop) > _TOLERANCE:  # The others go around something inside
                vertices = [piece.start[:2] for piece in loop]
                if in_outline(x, y, vertices, [piece.bulge for piece in loop]):
                    return Outline(joined_path(loop, True), ends)
    reason = "there is no closed outline around this point"
    if loose:
        loose.sort(key=lambda end: math.dist(end[:2], (x, y)))
        places = " and ".join(
            f"{px:.12g},{py:.12g}" for px, py, _ in loose[:_MAX_LOOSE]
        )
        reason += f". There are loose ends at {places}"
    raise ValueError(reason)


def _welded(pieces: Sequence[Piece]) -> Path:
    """Return the pieces at height 0, with the ends that are almost the same as one."""
    known: Dict[Tuple[int, int], Point] = {}

    def weld(point: Point) -> Point:
        x, y = point[:2]
        column, row = math.floor(x / _SAME_END), math.floor(y / _SAME_END)
        for cell in ((column + i, row + j) for i in (0, -1, 1) for j in (0, -1, 1)):
            if cell in known and math.dist(known[cell][:2], (x, y)) <= _SAME_END:
                return known[cell]
        return known.setdefault((column, row), (x, y, 0.0))

    welded = [Piece(weld(start), weld(end), bulge) for start, end, bulge in pieces]
    return [
        piece for piece in welded if math.dist(piece.start, piece.end) > 4 * _TOLERANCE
    ]


def _hits(pieces: Sequence[Piece], x: float, y: float) -> List[Tuple[int, Point]]:
    """Return what a ray from a point finds, first the nearest, but never a corner."""
    left, bottom, right, top = box_of(pieces)
    reach = 1 + max(
        math.dist((x, y), (px, py)) for px in (left, right) for py in (bottom, top)
    )
    hits: List[Tuple[int, Point]] = []
    for angle in _RAYS:
        end = (x + reach * math.cos(angle), y + reach * math.sin(angle), 0.0)
        ray = [Piece((x, y, 0.0), end)]
        hits = [
            (index, point)
            for index, piece in enumerate(pieces)
            for point in crossings(ray, [piece])
        ]
        if all(
            math.dist(point, end) > 10 * _TOLERANCE
            for index, point in hits
            for end in pieces[index][:2]
        ):
            break
    return sorted(hits, key=lambda hit: math.dist(hit[1][:2], (x, y)))


def _walk(
    network: _Network, index: int, hit: Point, inside: Tuple[float, float]
) -> Tuple[Path, List[Point]]:
    """Go around, with a point at the left. Return the path and the loose ends."""
    fraction = nearest_on(network.pieces[index], *hit[:2])[1]
    ux, uy, _ = network.heading(_Way(index, fraction, 1))
    is_left = ux * (inside[1] - hit[1]) - uy * (inside[0] - hit[0]) > 0
    way = _Way(index, fraction, 1 if is_left else -1)
    if not is_left:
        ux, uy = -ux, -uy
    path: Path = []
    loose: List[Point] = []
    steps: Dict[_Way, int] = {}
    avoid: Set[_Way] = set()
    while True:
        if way in steps:
            way = _leave_sliver(steps, path, avoid, steps[way])
        place, following = network.advance(way, avoid)
        part = part_of(network.pieces[way.piece], way.fraction, place)
        if path:
            away, where = nearest_on(part, *hit[:2])
            if away <= 2 * _TOLERANCE:
                vx, vy, _ = network.heading(
                    way._replace(fraction=way.fraction + where * (place - way.fraction))
                )
                if ux * vx + uy * vy > 0:
                    return [*path[1:], part], loose
        steps[way] = len(path)
        path.append(part)
        if following is None:
            loose.append(part.end)
            following = _Way(way.piece, place, -way.sign)
        way = following


def _leave_sliver(
    steps: Dict[_Way, int], path: Path, avoid: Set[_Way], since: int
) -> _Way:
    """Go back to before a cycle, and avoid it from now on. Return the way to repeat.

    Two lines that almost match can cross more than once, and the walk stays between them.
    """
    cycle = path[since:]
    width = abs(signed_area(cycle)) / sum(length_of(piece) for piece in cycle)
    if since == 0 or width > _SAME_END:
        raise ValueError("there are lines too close to each other around this point")
    order = list(steps)
    avoid.update(order[since:])
    for way in order[since - 1 :]:
        del steps[way]
    del path[since - 1 :]
    return order[since - 1]


def _loops(path: Path) -> List[Path]:
    """Split a closed path where it goes through the same point again.

    This sets apart what it goes around inside of the outline, such as a column that
    touches a wall or a line with a loose end.
    """
    loops: List[Path] = []
    pending: Path = []
    for piece in path:
        pending.append(piece)
        for index, earlier in enumerate(pending):
            if math.dist(earlier.start, piece.end) <= 4 * _TOLERANCE:
                loops.append(pending[index:])
                pending = pending[:index]
                break
    return loops
