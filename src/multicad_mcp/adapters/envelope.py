"""Outer walls of a floor and their windows, measured from its outline."""

import math
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from multicad_mcp.adapters.crossings import Piece
from multicad_mcp.adapters.offsetting import signed_area
from multicad_mcp.adapters.outline_geometry import arc_center

Vertex = Tuple[float, float]

_TOLERANCE = 1e-6
_WALL_TURN = math.pi / 4  # A curved wall faces one direction in each part
_FINE_TURN = math.pi / 32


def _split(piece: Piece, largest_turn: float) -> List[Piece]:
    """Return an arc in equal parts that turn up to an angle, or a straight side."""
    turn = 4 * math.atan(piece.bulge)
    parts = math.ceil(abs(turn) / largest_turn - _TOLERANCE)
    if parts < 2:
        return [piece]
    (x1, y1, z), end, bulge = piece
    x, y = arc_center((x1, y1), end[:2], bulge)
    radius, first = math.dist((x, y), (x1, y1)), math.atan2(y1 - y, x1 - x)
    angles = [first + turn * number / parts for number in range(1, parts)]
    points = [
        piece.start,
        *((x + radius * math.cos(a), y + radius * math.sin(a), z) for a in angles),
        end,
    ]
    part_bulge = math.tan(turn / parts / 4)
    return [Piece(a, b, part_bulge) for a, b in zip(points, points[1:])]


def _length(piece: Piece) -> float:
    chord = math.dist(piece.start[:2], piece.end[:2])
    bulge = abs(piece.bulge)
    if not bulge:
        return chord
    return chord * (1 + bulge**2) / (4 * bulge) * 4 * math.atan(bulge)


def _along(piece: Piece, x: float, y: float) -> float:
    (x1, y1, _), (x2, y2, _), _ = piece
    chord = math.dist((x1, y1), (x2, y2))
    return ((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / chord


def _distance(piece: Piece, x: float, y: float) -> float:
    (x1, y1, _), (x2, y2, _), _ = piece
    chord = math.dist((x1, y1), (x2, y2))
    ratio = min(max(_along(piece, x, y) / chord, 0.0), 1.0)
    return math.dist((x, y), (x1 + ratio * (x2 - x1), y1 + ratio * (y2 - y1)))


def _joined(spans: Iterable[Tuple[float, float, str]]) -> List[Dict[str, Any]]:
    """Return the widths that some spans cover. Those that touch are one window."""
    found: List[Tuple[float, float, List[str]]] = []
    for start, end, handle in sorted(spans):
        if found and start <= found[-1][1] + _TOLERANCE:
            first, last, handles = found[-1]
            found[-1] = (first, max(last, end), [*handles, handle])
        else:
            found.append((start, end, [handle]))
    return [{"width": end - start, "handles": handles} for start, end, handles in found]


def measure_walls(
    outline: Sequence[Piece], windows: Dict[str, List[Piece]], reach: float
) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
    """Measure the sides of a closed outline, and the windows on each one.

    Args:
        outline: Sides of the outline, in order.
        windows: Handle -> lines and arcs of what is drawn as windows. Each one goes to
            the nearest side, and its width is measured along it.
        reach: Largest distance from the middle of a window to its side.

    Returns:
        The sides, with start, end, length, facing (direction of the outer side in
        degrees, 0 to the right and 90 up) and windows (width and handles), and what
        was not measured (reason -> handles).
    """
    sides = [part for piece in outline for part in _split(piece, _WALL_TURN)]
    outer = -90 if signed_area(outline) > 0 else 90
    spans: List[List[Tuple[float, float, str]]] = [[] for _ in sides]
    skipped: Dict[str, List[str]] = {}
    for handle, pieces in windows.items():
        fine = [part for piece in pieces for part in _split(piece, _FINE_TURN)]
        points = [point[:2] for part in fine for point in (part.start, part.end)]
        xs, ys = zip(*points)
        x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        distances = [_distance(side, x, y) for side in sides]
        nearest = distances.index(min(distances))
        if distances[nearest] > reach:
            skipped.setdefault("it is far from the outline", []).append(handle)
            continue
        along = [_along(sides[nearest], *point) for point in points]
        spans[nearest].append((min(along), max(along), handle))
    openings = [_joined(found) for found in spans]
    for window in (item for found in openings for item in found):
        if window["width"] <= _TOLERANCE:  # Such as a loose line across the wall
            reason = "it has no width along the wall"
            skipped.setdefault(reason, []).extend(window["handles"])
    walls = [
        {
            "start": side.start[:2],
            "end": side.end[:2],
            "length": _length(side),
            "facing": outer
            + math.degrees(
                math.atan2(side.end[1] - side.start[1], side.end[0] - side.start[0])
            ),
            "windows": [item for item in found if item["width"] > _TOLERANCE],
        }
        for side, found in zip(sides, openings)
    ]
    return walls, skipped
