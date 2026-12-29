"""
Geometry of closed outlines: polylines that can have arcs.

An outline is a list of vertices and the bulge of the side that starts at each one. A
bulge is the tangent of a quarter of the angle of the arc, positive if counterclockwise.
"""

import heapq
import math
from typing import List, Optional, Sequence, Tuple

Vertex = Tuple[float, float]
Side = Tuple[Vertex, Vertex]

_ARC_STEP = math.radians(10)
_MAX_CELLS = 20000


def _in_polygon(x: float, y: float, vertices: Sequence[Vertex]) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(vertices, [*vertices[1:], vertices[0]]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def arc_center(start: Vertex, end: Vertex, bulge: float) -> Vertex:
    offset = (1 - bulge**2) / (4 * bulge)
    return (
        (start[0] + end[0]) / 2 - (end[1] - start[1]) * offset,
        (start[1] + end[1]) / 2 + (end[0] - start[0]) * offset,
    )


def _between_chord_and_arc(
    x: float, y: float, start: Vertex, end: Vertex, bulge: float
) -> bool:
    dx, dy = end[0] - start[0], end[1] - start[1]
    chord = math.hypot(dx, dy)
    if not bulge or not chord:
        return False
    side = dx * (y - start[1]) - dy * (x - start[0])  # Positive at the left
    # A point on the chord goes to one side, the same as in _in_polygon
    side = side or -dy or dx
    if side * bulge >= 0:  # A positive bulge is at the right
        return False
    center_x, center_y = arc_center(start, end, bulge)
    radius = chord * (1 + bulge**2) / (4 * abs(bulge))
    return math.hypot(x - center_x, y - center_y) < radius


def in_outline(
    x: float, y: float, vertices: Sequence[Vertex], bulges: Sequence[float]
) -> bool:
    """Return whether a point is inside a closed outline."""
    inside = _in_polygon(x, y, vertices)
    ends = [*vertices[1:], vertices[0]]
    for start, end, bulge in zip(vertices, ends, bulges):
        if _between_chord_and_arc(x, y, start, end, bulge):
            inside = not inside
    return inside


def flatten(vertices: Sequence[Vertex], bulges: Sequence[float]) -> List[Vertex]:
    """Return the outline as a polygon, with short sides instead of arcs."""
    points: List[Vertex] = []
    for start, end, bulge in zip(vertices, [*vertices[1:], vertices[0]], bulges):
        if start == end:
            continue
        points.append(start)
        if not bulge:
            continue
        center_x, center_y = arc_center(start, end, bulge)
        dx, dy = start[0] - center_x, start[1] - center_y
        angle = 4 * math.atan(bulge)
        steps = math.ceil(abs(angle) / _ARC_STEP)
        for step in range(1, steps):
            cos, sin = math.cos(angle * step / steps), math.sin(angle * step / steps)
            points.append(
                (center_x + dx * cos - dy * sin, center_y + dx * sin + dy * cos)
            )
    return points


def bounds(polygon: Sequence[Vertex]) -> Tuple[Vertex, Vertex]:
    """Return the lower left and the upper right corners."""
    xs, ys = zip(*polygon)
    return (min(xs), min(ys)), (max(xs), max(ys))


def _signed_area_and_centroid(polygon: Sequence[Vertex]) -> Tuple[float, Vertex]:
    # Relative to a vertex, because map coordinates would lose precision
    x0, y0 = polygon[0]
    area = x = y = 0.0
    for (x1, y1), (x2, y2) in zip(polygon, [*polygon[1:], polygon[0]]):
        cross = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        area += cross / 2
        x += (x1 + x2 - 2 * x0) * cross / 6
        y += (y1 + y2 - 2 * y0) * cross / 6
    return area, (x0 + x / area, y0 + y / area) if area else (x0, y0)


def _clearance(x: float, y: float, polygon: Sequence[Vertex]) -> float:
    """Return the distance to the nearest side, negative if the point is outside."""
    nearest = math.inf
    for (x1, y1), (x2, y2) in zip(polygon, [*polygon[1:], polygon[0]]):
        dx, dy = x2 - x1, y2 - y1
        length = dx * dx + dy * dy
        along = ((x - x1) * dx + (y - y1) * dy) / length if length else 0.0
        along = min(1.0, max(0.0, along))
        nearest = min(nearest, math.hypot(x - x1 - along * dx, y - y1 - along * dy))
    return nearest if _in_polygon(x, y, polygon) else -nearest


def label_point(polygon: Sequence[Vertex]) -> Optional[Tuple[Vertex, float]]:
    """Return a point for a text and its distance to the nearest side.

    It is the centroid, unless that is outside or too close to a side, as in rooms with
    an L or U shape. Then it is the point that is furthest from all sides.
    """
    (min_x, min_y), (max_x, max_y) = bounds(polygon)
    width, height = max_x - min_x, max_y - min_y
    if not width or not height:
        return None
    half = max(min(width, height), max(width, height) / 50) / 2
    centroid = _signed_area_and_centroid(polygon)[1]
    centered = _clearance(*centroid, polygon)
    best, point = centered, centroid

    # Split the cells that can improve the best point, starting with the most promising
    cells: List[Tuple[float, float, float, float]] = []

    def add(x: float, y: float, half: float) -> None:
        nonlocal best, point
        clearance = _clearance(x, y, polygon)
        if clearance > best:
            best, point = clearance, (x, y)
        heapq.heappush(cells, (-(clearance + half * math.sqrt(2)), x, y, half))

    for row in range(math.ceil(height / (2 * half))):
        for column in range(math.ceil(width / (2 * half))):
            add(min_x + (2 * column + 1) * half, min_y + (2 * row + 1) * half, half)
    for _ in range(_MAX_CELLS // 4):
        potential, x, y, half = heapq.heappop(cells)
        if best > 0 and -potential <= best * 1.05:
            break
        quarter = half / 2
        for dx in (-quarter, quarter):
            for dy in (-quarter, quarter):
                add(x + dx, y + dy, quarter)
    if best <= 0:
        return None
    return (centroid, centered) if centered >= best * 0.7 else (point, best)


def outer_sides(
    vertices: Sequence[Vertex], bulges: Sequence[float]
) -> Tuple[List[Side], int]:
    """Return the straight sides, with the outside at their right, and how many arcs."""
    clockwise = _signed_area_and_centroid(flatten(vertices, bulges))[0] < 0
    sides, arcs = [], 0
    for start, end, bulge in zip(vertices, [*vertices[1:], vertices[0]], bulges):
        if start == end:
            continue
        if bulge:
            arcs += 1
        else:
            sides.append((end, start) if clockwise else (start, end))
    return sides, arcs


def outline_area(vertices: Sequence[Vertex], bulges: Sequence[float]) -> float:
    """Return the exact area of a closed outline."""
    area = _signed_area_and_centroid(vertices)[0]
    for start, end, bulge in zip(vertices, [*vertices[1:], vertices[0]], bulges):
        if bulge:
            radius = math.dist(start, end) * (1 + bulge**2) / (4 * abs(bulge))
            angle = 4 * math.atan(bulge)
            area += radius**2 * (angle - math.sin(angle)) / 2
    return abs(area)


def outline_length(
    vertices: Sequence[Vertex], bulges: Sequence[float], closed: bool = True
) -> float:
    """Return the exact length of the sides. The last one is only in a closed outline."""
    ends = [*vertices[1:], vertices[0]] if closed else vertices[1:]
    length = 0.0
    for start, end, bulge in zip(vertices, ends, bulges):
        chord = math.dist(start, end)
        arc = math.atan(bulge) * (1 + bulge**2) / bulge if bulge else 1.0
        length += chord * arc
    return length
