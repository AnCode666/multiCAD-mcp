"""The lines of the pattern of a hatch, all at once. ezdxf takes them one by one."""

from typing import Any, List, Optional, Tuple

import numpy as np
from ezdxf.render.hatching import DenseHatchingLinesError, pattern_baselines

_MAX_LINES = 3_000_000
_FLATNESS = 1e-4  # What a curve of the boundary can lose, of its size


def hatch_lines(hatch: Any, loops: List[Any]) -> Optional[Any]:
    """Return the X and Y of both ends of each line, seen from above.

    Args:
        hatch: HATCH or MPOLYGON with a pattern.
        loops: Closed paths of its boundary, in its own axes.

    Raises:
        DenseHatchingLinesError: If there are too many.
    """
    starts, ends = _sides(loops)
    found = []
    if len(starts):
        for baseline in pattern_baselines(hatch):
            found.append(_lines(baseline, starts, ends))
            if sum(map(len, found)) > _MAX_LINES:
                raise DenseHatchingLinesError("too many lines")
    if not sum(map(len, found)):
        return None
    lines = np.concatenate(found)
    axes = hatch.ocs()
    if axes.transform:
        height = hatch.dxf.elevation.z
        zero, x, y = (
            np.array(axes.to_wcs((*point, height)).vec2)
            for point in ((0, 0), (1, 0), (0, 1))
        )
        points = lines.reshape(-1, 2) @ np.array([x - zero, y - zero]) + zero
        lines = points.reshape(-1, 4)
    return lines


def _sides(loops: List[Any]) -> Tuple[Any, Any]:
    """Return the start and the end of each side of the boundary."""
    starts, ends = [np.zeros((0, 2))], [np.zeros((0, 2))]
    for loop in loops:
        corners = np.array([(p.x, p.y) for p in loop.control_vertices()])
        if loop.has_curves:
            size = float(np.ptp(corners, axis=0).max())
            flat = loop.flattening(max(size * _FLATNESS, 1e-9))
            corners = np.array([(p.x, p.y) for p in flat])
        starts.append(corners)
        ends.append(np.roll(corners, -1, axis=0))
    return np.concatenate(starts), np.concatenate(ends)


def _lines(baseline: Any, starts: Any, ends: Any) -> Any:
    """Return what one of the families of parallel lines has inside the boundary."""
    origin = np.array((baseline.origin.x, baseline.origin.y))
    along = np.array((baseline.direction.x, baseline.direction.y))
    step = np.array((baseline.offset.x, baseline.offset.y))
    across = np.array((-along[1], along[0]))
    gap = step @ across

    def place(points: Any) -> Tuple[Any, Any]:
        """Return the number of the line of each point, and how far it is along it."""
        number = (points - origin) @ across / gap
        return number, (points - origin) @ along - number * (step @ along)

    (from_line, from_far), (to_line, to_far) = place(starts), place(ends)
    # Each side has the line of its low end, and not the one of the high end. So a line
    # through a corner is counted once, or twice if the corner only touches it
    first = np.ceil(np.minimum(from_line, to_line)).astype(np.int64)
    count = np.ceil(np.maximum(from_line, to_line)).astype(np.int64) - first
    if count.sum() > 2 * _MAX_LINES:  # Each line has two
        raise DenseHatchingLinesError("too many lines")
    side = np.repeat(np.arange(len(count)), count)
    line = first[side] + within(count)
    ratio = (line - from_line[side]) / (to_line - from_line)[side]
    far = from_far[side] + ratio * (to_far - from_far)[side]
    order = np.lexsort((far, line))
    # What is inside is between each crossing and the next one: they are always even
    line, low, high = line[order][::2], far[order][::2], far[order][1::2]
    number, low, high = _dashes(line, low, high, baseline.line_pattern)
    base = origin + number[:, None] * step
    return np.hstack((base + low[:, None] * along, base + high[:, None] * along))


def _dashes(line: Any, low: Any, high: Any, pattern: List[float]) -> Tuple[Any, ...]:
    """Cut some lines in dashes (above 0), gaps (below 0) and dots (0)."""
    sizes = np.abs(pattern)
    period = sizes.sum()
    if period < 1e-9:
        is_long = high > low
        return line[is_long], low[is_long], high[is_long]
    first = np.floor(low / period)
    count = (np.floor(high / period) - first).astype(np.int64) + 1
    if count.sum() * len(pattern) > 4 * _MAX_LINES:
        raise DenseHatchingLinesError("too many lines")
    owner = np.repeat(np.arange(len(line)), count)
    begin = (first[owner] + within(count)) * period
    found = []
    for size, before in zip(pattern, np.cumsum(sizes) - sizes):
        if size < 0:
            continue
        start = np.maximum(begin + before, low[owner])
        end = np.minimum(begin + before + size, high[owner])
        is_kept = end > start if size else end >= start
        found.append((line[owner][is_kept], start[is_kept], end[is_kept]))
    return tuple(map(np.concatenate, zip(*found))) if found else (line[:0],) * 3


def within(count: Any) -> Any:
    """Return 0, 1, 2... for each group of some sizes."""
    return np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
