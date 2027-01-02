"""Writes the parts of a plan as SVG paths, many at a time."""

from typing import Any, Iterator, List, Tuple

import numpy as np
from ezdxf.addons.drawing.config import Configuration
from ezdxf.addons.drawing.pipeline import (
    ClippingStage2d,
    LinetypeStage2d,
    RenderStage2d,
)
from ezdxf.addons.drawing.properties import Properties
from ezdxf.math import Vec2
from ezdxf.npshapes import NumpyPath2d
from ezdxf.tools.clipping_portal import ClippingPortal, ClippingRect

from multicad_mcp.adapters.dxf.compose import Look, Matrix, Part, move, multiply
from multicad_mcp.adapters.dxf.hatching import within
from multicad_mcp.adapters.dxf.trace import LINE, LINES, POINT, Trace

_LETTERS = " lqcm"  # Of each command of ezdxf
_NEAR = 3000  # The texts of the numbers below this are known
_COUNTS = np.array([0, 1, 2, 3, 1])  # Points of each one
_MIN_WEIGHT = 0.05
_MOVE = 4
_TINY = 2  # Units of the page: a curve that is smaller is a line

_CELL = 50_000  # Units of the page: the lines of a hatch are joined in squares
# shortcut: with more lines, some of a hatch are left out of its square, which is already
# full of them. To see them all, the page would have to ask again when it is zoomed
_MAX_LINES = 20_000

# Number of the record, its look, its path, and its left, top, right and bottom
Piece = Tuple[int, Look, str, List[float]]


def _token(code: int, value: int) -> str:
    """Return a number after its command (0: the last one), with nothing superfluous."""
    return (_LETTERS[code] if code or value >= 0 else "") + str(value)


_TOKENS = np.array(
    [
        [_token(code, value) for value in range(-_NEAR, _NEAR + 1)]
        for code in range(len(_LETTERS))
    ],
    dtype=object,
)


def pick(starts: Any, chosen: Any) -> Tuple[Any, Any]:
    """Return the positions of everything in some groups, and the new starts."""
    counts = starts[chosen + 1] - starts[chosen]
    new = np.concatenate(([0], np.cumsum(counts)))
    positions = np.repeat(starts[chosen] - new[:-1], counts) + np.arange(new[-1])
    return positions, new


def write_parts(vertices: Any, vertex: Any, commands: Any, command: Any) -> List[str]:
    """Return an SVG path for each part, in whole numbers and with steps.

    Args:
        vertices: Points of all of them.
        vertex: Position of the first point of each part, and the end.
        commands: Commands of all of them. A part without any is a point.
        command: Position of the first command of each part, and the end.
    """
    points = np.rint(vertices).astype(np.int64)
    count = _COUNTS[commands]
    parts = len(vertex) - 1
    of_part = np.repeat(np.arange(parts), np.diff(command))
    # Position of the first point of each command: there is one more in each part
    first = np.cumsum(count) - count + of_part + 1
    steps = np.zeros_like(points)
    after = np.repeat(first, count) + within(count)
    steps[after] = points[after] - points[np.repeat(first - 1, count)]
    is_moved = np.zeros(len(commands), bool)
    if len(commands):
        size = np.abs(steps[after]).max(axis=1)
        largest = np.maximum.reduceat(size, np.cumsum(count) - count)
        is_moved = largest > 0
        is_small = (largest <= _TINY) & (count > 1)
        last = first + count - 1
        commands = np.where(is_small, 1, commands)
        first = np.where(is_small, last, first)
        count = np.where(is_small, 1, count)
        is_moved &= (count > 1) | (steps[first] != 0).any(axis=1)
    kept = np.flatnonzero(is_moved)
    ends = np.concatenate(([0], np.cumsum(np.bincount(of_part[kept], minlength=parts))))
    flat = np.repeat(first[kept], count[kept]) + within(count[kept])
    values = steps[flat].ravel()
    places = np.concatenate(([0], np.cumsum(count[kept] * 2)))
    # A command that is the same as the last one is not repeated
    orders, owner = commands[kept], of_part[kept]
    is_new = np.ones(len(kept), bool)
    is_new[1:] = (orders[1:] != orders[:-1]) | (owner[1:] != owner[:-1])
    is_new |= orders == _MOVE
    codes = np.zeros(len(values), np.int64)
    codes[places[:-1][is_new]] = orders[is_new]
    texts = _TOKENS[codes, np.clip(values, -_NEAR, _NEAR) + _NEAR]
    for index in np.flatnonzero(np.abs(values) > _NEAR).tolist():
        texts[index] = _token(int(codes[index]), int(values[index]))
    texts, bounds = texts.tolist(), places[ends].tolist()
    # A page does not draw what has no length
    return [
        f"M{x} {y}{''.join(texts[a:b]) or 'l1 0'}"
        for (x, y), a, b in zip(points[vertex[:-1]].tolist(), bounds, bounds[1:])
    ]


def write(part: Part, page: Matrix) -> List[Piece]:
    """Return the paths of a part of the plan, in their order."""
    trace, records = part.trace, part.records
    if not len(records):
        return []
    kind, looks = trace.kind[records], part.looks
    dashed = np.array([len(look.pattern) > 1 for look in looks])[trace.style[records]]
    is_hard = dashed & (kind == LINE)
    for limit in part.limits:
        low, high = limit.bbox().extmin, limit.bbox().extmax
        box = part.boxes[records]
        inside = (box[:, 0] >= low.x) & (box[:, 2] <= high.x)
        inside &= (box[:, 1] >= low.y) & (box[:, 3] <= high.y)
        if not isinstance(limit, ClippingRect):
            inside[:] = False
        is_hard |= ~inside
    matrix = multiply(part.matrix, page)
    boxes = move(part.boxes.reshape(-1, 2), page).reshape(-1, 4)[:, [0, 3, 2, 1]]
    pieces = _write_easy(trace, records[~is_hard], looks, matrix, boxes)
    if is_hard.any():
        for record, look, path in _write_hard(part, records[is_hard], page):
            pieces.append((record, look, path, boxes[record].tolist()))
        pieces.sort(key=lambda piece: piece[0])
    return pieces


def _write_easy(
    trace: Trace, records: Any, looks: List[Look], matrix: Matrix, boxes: Any
) -> List[Piece]:
    pieces: List[Piece] = []
    is_lines = trace.kind[records] == LINES
    plain = records[~is_lines]
    parts, ends = pick(trace.part, plain)
    points, vertex = pick(trace.vertex, parts)
    orders, command = pick(trace.command, parts)
    texts = write_parts(
        move(trace.vertices[points], matrix), vertex, trace.commands[orders], command
    )
    bounds = ends.tolist()
    styles, places = trace.style[plain].tolist(), boxes[plain].tolist()
    for index, record in enumerate(plain.tolist()):
        path = "".join(texts[bounds[index] : bounds[index + 1]])
        pieces.append((record, looks[styles[index]], path, places[index]))
    for record in records[is_lines].tolist():
        start, stop = (
            trace.vertex[trace.part[record]],
            trace.vertex[trace.part[record + 1]],
        )
        points = move(trace.vertices[start:stop], matrix)
        look = looks[trace.style[record]]
        pieces += [(record, look, *square) for square in _squares(points)]
    if is_lines.any():
        pieces.sort(key=lambda piece: piece[0])
    return pieces


def _squares(points: Any) -> List[Tuple[str, List[float]]]:
    """Return the path and the box of some loose lines, in squares of the page."""
    ends = points.reshape(-1, 4)
    cells = np.floor(ends[:, :2] / _CELL).astype(np.int64)
    _, number = np.unique(cells, axis=0, return_inverse=True)
    number = number.ravel()
    order = np.argsort(number, kind="stable")
    found = []
    for group in np.split(order, np.flatnonzero(np.diff(number[order])) + 1):
        if len(group) > _MAX_LINES:
            group = group[np.linspace(0, len(group) - 1, _MAX_LINES).astype(np.int64)]
        inside = ends[group].reshape(-1, 2)
        box = [*inside.min(axis=0).tolist(), *inside.max(axis=0).tolist()]
        found.append((write_lines(inside), box))
    return found


def write_lines(points: Any) -> str:
    """Return the path of some loose lines: each two points are one."""
    count = len(points) // 2
    whole = np.arange(count + 1)
    return "".join(write_parts(points, whole * 2, np.ones(count, np.int8), whole))


class _Page(RenderStage2d):
    """Last stage of ezdxf for what has to be cut or has dashes."""

    def __init__(self, page: Matrix) -> None:
        self.page = page
        self.paths: List[str] = []

    def _add(self, paths: List[Any]) -> None:
        if not paths:
            return
        vertex = np.cumsum([0, *(len(path._vertices) for path in paths)])
        command = np.cumsum([0, *(len(path._commands) for path in paths)])
        points = move(np.concatenate([path._vertices for path in paths]), self.page)
        orders = np.concatenate([path._commands for path in paths])
        self.paths.append("".join(write_parts(points, vertex, orders, command)))

    def draw_point(self, pos: Any, properties: Any) -> None:
        self.draw_solid_lines([(pos, pos)], properties)

    def draw_line(self, start: Any, end: Any, properties: Any) -> None:
        self.draw_solid_lines([(start, end)], properties)

    def draw_solid_lines(self, lines: Any, properties: Any) -> None:
        if lines:
            points = np.array([(p.x, p.y) for line in lines for p in line])
            self.paths.append(write_lines(move(points, self.page)))

    def draw_path(self, path: Any, properties: Any) -> None:
        self._add([path] if len(path) else [])

    def draw_filled_paths(self, paths: Any, properties: Any) -> None:
        self._add([path for path in paths if len(path)])

    def draw_filled_polygon(self, points: Any, properties: Any) -> None:
        """Do nothing: a trace has them as paths."""

    def draw_image(self, image_data: Any, properties: Any) -> None:
        """Do nothing: a trace has them as areas."""


def _write_hard(part: Part, records: Any, page: Matrix) -> List[Tuple[int, Look, str]]:
    """Cut and dash one by one, with ezdxf."""
    trace, portal, last = part.trace, ClippingPortal(), _Page(page)
    for limit in reversed(part.limits):  # The last one is the first that cuts
        portal.push(limit, None)
    scale = 1.0 / max(part.window_scale, 0.0001)
    lines = LinetypeStage2d(Configuration(), lambda: scale, last)
    stage = ClippingStage2d(Configuration(), portal, lines)
    styles = [_properties(look) for look in part.looks]
    pieces: List[Tuple[int, Look, str]] = []
    for record in records.tolist():
        number = trace.style[record]
        kind, properties = trace.kind[record], styles[number]
        last.paths = []
        if kind == LINES:
            _cut_lines(part, record, stage, properties)
        elif kind == POINT:
            (path,) = _paths(part, record)
            stage.draw_point(Vec2(path._vertices[0]), properties)
        elif kind == LINE:
            for path in _paths(part, record):
                stage.draw_path(path, properties)
        else:
            stage.draw_filled_paths(list(_paths(part, record)), properties)
        if last.paths:
            pieces.append((record, part.looks[number], "".join(last.paths)))
    return pieces


def _properties(look: Look) -> Properties:
    properties = Properties()
    properties.linetype_name, properties.linetype_pattern = look.line, look.pattern
    properties.linetype_scale = look.scale
    return properties


def _paths(part: Part, record: int) -> Iterator[NumpyPath2d]:
    trace = part.trace
    for number in range(trace.part[record], trace.part[record + 1]):
        path = NumpyPath2d(None)
        a, b = trace.vertex[number], trace.vertex[number + 1]
        path._vertices = move(trace.vertices[a:b], part.matrix)
        a, b = trace.command[number], trace.command[number + 1]
        path._commands = trace.commands[a:b]
        yield path


def _cut_lines(
    part: Part, record: int, stage: RenderStage2d, properties: Properties
) -> None:
    """Cut the many lines of a hatch: first the ones that are far are left out."""
    trace = part.trace
    first, end = trace.part[record], trace.part[record + 1]
    points = move(trace.vertices[trace.vertex[first] : trace.vertex[end]], part.matrix)
    ends = points.reshape(-1, 2, 2)
    low, high = ends.min(axis=1), ends.max(axis=1)
    near = np.ones(len(ends), bool)
    for limit in part.limits:
        box = limit.bbox()
        near &= (low <= (box.extmax.x, box.extmax.y)).all(axis=1)
        near &= (high >= (box.extmin.x, box.extmin.y)).all(axis=1)
    lines = [(Vec2(a), Vec2(b)) for a, b in ends[near].tolist()]
    stage.draw_solid_lines(lines, properties)
