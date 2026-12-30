"""Geometry to trim, extend and join paths of lines and arcs."""

import math
from typing import Dict, List, Optional, Sequence, Tuple

from multicad_mcp.adapters.crossings import (
    Piece,
    Point,
    arc_pieces,
    box_of,
    crossings,
    length_of,
    nearest_on,
    part_of,
)
from multicad_mcp.adapters.offsetting import Path
from multicad_mcp.adapters.outline_geometry import arc_center

_TOLERANCE = 1e-6


def trim_path(
    pieces: Sequence[Piece], closed: bool, limits: Sequence[Piece], x: float, y: float
) -> List[Path]:
    """Remove from a path the part at a point, up to the limits at both sides.

    Returns:
        What is left: one or two paths, all of them open.

    Raises:
        ValueError: If the limits do not cut it.
    """
    distances = [nearest_on(piece, x, y) for piece in pieces]
    index = min(range(len(pieces)), key=lambda item: distances[item][0])
    picked = index + distances[index][1]
    count = len(pieces)
    cuts = _positions(pieces, crossings(pieces, limits))
    if closed:
        cuts = _different([cut % count for cut in cuts], pieces)
        if len(cuts) > 1 and cuts[0] + count - cuts[-1] < 1e-9:
            cuts.pop()  # The same as the first one
        if len(cuts) < 2:
            raise ValueError("it is closed, so the limits must cut it at two points")
        after = min((cut for cut in cuts if cut > picked), default=cuts[0] + count)
        before = max((cut for cut in cuts if cut <= picked), default=cuts[-1] - count)
        return [_between(pieces, after % count, after % count + count - after + before)]
    ends = (_near(pieces, 0.0), _near(pieces, float(count)))
    cuts = [cut for cut in cuts if ends[0] < cut < ends[1]]
    if not cuts:
        raise ValueError("the limits do not cut it")
    first = [cut for cut in cuts if cut <= picked][-1:]
    second = [cut for cut in cuts if cut > picked][:1]
    return [_between(pieces, 0.0, cut) for cut in first] + [
        _between(pieces, cut, float(count)) for cut in second
    ]


def _positions(pieces: Sequence[Piece], points: Sequence[Point]) -> List[float]:
    """Return where some points are: the number of a piece plus a fraction of it."""
    found = [
        index + fraction
        for x, y, _ in points
        for index, piece in enumerate(pieces)
        for distance, fraction in [nearest_on(piece, x, y)]
        if distance <= 2 * _TOLERANCE
    ]
    return _different(found, pieces)


def _near(pieces: Sequence[Piece], position: float) -> float:
    """Return a position a bit inside of one of the ends of a path."""
    piece = pieces[0] if position == 0 else pieces[-1]
    margin = 4 * _TOLERANCE / max(length_of(piece), _TOLERANCE)
    return position + margin if position == 0 else position - margin


def _different(positions: Sequence[float], pieces: Sequence[Piece]) -> List[float]:
    """Sort some positions, leaving out the repeated ones."""
    result: List[float] = []
    for position in sorted(positions):
        length = length_of(pieces[int(position) % len(pieces)])
        if not result or (position - result[-1]) * length > 4 * _TOLERANCE:
            result.append(position)
    return result


def _between(pieces: Sequence[Piece], since: float, to: float) -> Path:
    """Return a part of a path. The end can be in the next turn of a closed one."""
    path = []
    for index in range(int(since), math.ceil(to)):
        piece = pieces[index % len(pieces)]
        part = part_of(piece, max(since - index, 0.0), min(to - index, 1.0))
        if math.dist(part.start, part.end) > 2 * _TOLERANCE:
            path.append(part)
    return path


def extend_path(
    pieces: Sequence[Piece],
    limits: Sequence[Piece],
    near: Optional[Tuple[float, float]] = None,
) -> Path:
    """Extend an end of an open path up to the first limit that it finds.

    Args:
        pieces: The path.
        limits: Lines and arcs to reach.
        near: Point near the end to extend. By default, the end closest to the limits.

    Raises:
        ValueError: If it does not reach them.
    """
    backwards = [reversed_piece(piece) for piece in reversed(pieces)]
    ways = [list(pieces), backwards]
    if near is not None:
        ways = [min(ways, key=lambda way: math.dist(way[-1].end[:2], near))]
    found = [
        (length_of(extension), index, extension)
        for index, way in enumerate(ways)
        for extension in [_extension(way[-1], limits)]
        if extension
    ]
    if not found:
        raise ValueError("it does not reach the limits")
    _, index, extension = min(found)
    way = ways[index]
    last = way[-1]
    turn = math.atan(last.bulge) + math.atan(extension.bulge)
    longer = [*way[:-1], Piece(last.start, extension.end, math.tan(turn))]
    if way[0] == pieces[0] and way[-1] == pieces[-1]:
        return longer
    return [reversed_piece(piece) for piece in reversed(longer)]


def reversed_piece(piece: Piece) -> Piece:
    """Return the same line or arc, drawn from its end."""
    return Piece(piece.end, piece.start, -piece.bulge)


def _extension(piece: Piece, limits: Sequence[Piece]) -> Optional[Piece]:
    """Return what a line or arc needs to reach the limits from its end."""
    (x1, y1, z1), (x2, y2, z2), bulge = piece
    length = math.dist((x1, y1), (x2, y2))
    if not bulge:
        if length <= _TOLERANCE:
            return None
        left, bottom, right, top = box_of(limits)
        far = max(
            math.dist((x2, y2), (x, y)) for x in (left, right) for y in (bottom, top)
        )
        scale = (far + 1) / length
        end = (x2 + (x2 - x1) * scale, y2 + (y2 - y1) * scale, z2 + (z2 - z1) * scale)
        ways = [Piece(piece.end, end)]
    else:
        x, y = arc_center((x1, y1), (x2, y2), bulge)
        start = math.atan2(y2 - y, x2 - x)
        rest = math.copysign(math.tau, bulge) - 4 * math.atan(bulge)
        ways = arc_pieces((x, y, z2), math.dist((x, y), (x2, y2)), start, rest)
    cuts = [
        index + fraction
        for index, way in enumerate(ways)
        for px, py, _ in crossings([way], limits)
        for fraction in [nearest_on(way, px, py)[1]]
        if math.dist((px, py), (x2, y2)) > 2 * _TOLERANCE
        # The rest of a circle ends at the start of the arc
        and math.dist((px, py), (x1, y1)) > 2 * _TOLERANCE
    ]
    if not cuts:
        return None
    path = _between(ways, 0.0, min(cuts))
    turn = sum(math.atan(part.bulge) for part in path)
    return Piece(piece.end, path[-1].end, math.tan(turn))


def join_paths(paths: Dict[str, Path], tolerance: float) -> Tuple[Path, bool]:
    """Join some open paths, in any order and direction, into a single one.

    Args:
        paths: Path of each entity, by handle. The first one gives the direction.
        tolerance: Largest gap between two ends.

    Returns:
        The path, and whether it is closed.

    Raises:
        ValueError: If they do not make a single path.
    """
    heights = [end[2] for path in paths.values() for piece in path for end in piece[:2]]
    if max(heights) - min(heights) > _TOLERANCE:
        raise ValueError("they are not at the same height")
    first, *others = paths
    pending = {handle: paths[handle] for handle in others}
    path = list(paths[first])
    for _turn in range(2):  # First from its end, and then from its start
        while pending:
            found = [
                (handle, way)
                for handle, other in pending.items()
                for way in (other, [reversed_piece(p) for p in reversed(other)])
                if _gap(path[-1].end, way[0].start) <= tolerance
            ]
            if not found:
                break
            handles = {handle for handle, _ in found}
            if len(handles) > 1:
                names = ", ".join(sorted(handles))
                raise ValueError(
                    f"more than one can follow at {_shown(path[-1].end)}: {names}"
                )
            handle, way = min(
                found, key=lambda item: _gap(path[-1].end, item[1][0].start)
            )
            del pending[handle]
            path += [Piece(path[-1].end, way[0].end, way[0].bulge), *way[1:]]
        path = [reversed_piece(piece) for piece in reversed(path)]
    if pending:
        ends = (path[0].start, path[-1].end)
        gap, end, handle = min(
            (_gap(end, other_end), end, handle)
            for handle, other in pending.items()
            for other_end in (other[0].start, other[-1].end)
            for end in ends
        )
        raise ValueError(
            f"{handle} is not joined: there is a gap of {gap:.6g} at {_shown(end)}"
        )
    closed = len(path) > 1 and _gap(path[0].start, path[-1].end) <= tolerance
    if closed:
        path[-1] = Piece(path[-1].start, path[0].start, path[-1].bulge)
    return path, closed


def _gap(a: Point, b: Point) -> float:
    return math.dist(a[:2], b[:2])


def _shown(point: Point) -> str:
    return f"{point[0]:.12g},{point[1]:.12g}"


def as_one_arc(pieces: Sequence[Piece]) -> Path:
    """Return the consecutive parts of an arc as a single one."""
    turn = sum(math.atan(piece.bulge) for piece in pieces)
    return [Piece(pieces[0].start, pieces[-1].end, math.tan(turn))]
