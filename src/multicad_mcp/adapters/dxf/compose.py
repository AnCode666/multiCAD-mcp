"""Puts the traces of a drawing and of its references in their place, cut and with colors."""

from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

import numpy as np
from ezdxf.addons.drawing.properties import LayerProperties, layer_key
from ezdxf.tools.clipping_portal import ClippingShape

from multicad_mcp.adapters.dxf.trace import (
    CHILD,
    INK,
    LINE_OF_LAYER,
    LINE_OF_PLACE,
    OF_LAYER,
    OF_PLACE,
    PAPER,
    PLACE,
    WEIGHT_OF_LAYER,
    WEIGHT_OF_PLACE,
    Style,
    Trace,
)

FILE = "file:"  # Before the name of a file, in the place of a layer. None can have it
Matrix = List[float]  # What it does to X, to Y and to the origin
IDENTITY: Matrix = [1, 0, 0, 1, 0, 0]


class Look(NamedTuple):
    """How a style is seen in its place."""

    is_seen: bool
    is_passed: bool  # If it is a block, whether it shows what it has
    label: str  # Layer, after the references it is inside of. Or a file instead
    plain: str  # The layer, also if it has a file
    color: str
    weight: float
    line: str
    pattern: Tuple[float, ...]
    scale: float
    layer: Optional[LayerProperties]


class View(NamedTuple):
    """What decides the look: the layers of the main drawing, and the colors."""

    layers: Dict[str, LayerProperties]
    is_passed: Callable[[str], bool]  # If the blocks of a layer show what they have
    ink: str
    paper: str
    line_scale: float  # Of the line types
    window_scale: float = 1.0


class Part(NamedTuple):
    """Consecutive records of a trace, in their place."""

    trace: Trace
    records: Any  # Their numbers: the ones that are seen
    boxes: Any
    matrix: Matrix
    looks: List[Look]
    limits: List[ClippingShape]
    window_scale: float


def multiply(first: Matrix, then: Matrix) -> Matrix:
    """Return the matrix that does the first one, and then the other."""
    a, b, c, d, e, f = first
    g, h, i, j, k, m = then
    return [
        a * g + b * i,
        a * h + b * j,
        c * g + d * i,
        c * h + d * j,
        e * g + f * i + k,
        e * h + f * j + m,
    ]


def move(points: Any, matrix: Matrix) -> Any:
    """Return some points after a matrix."""
    a, b, c, d, e, f = matrix
    x, y = points[:, 0], points[:, 1]
    return np.column_stack((a * x + c * y + e, b * x + d * y + f))


def record_boxes(trace: Trace, matrix: Matrix) -> Any:
    """Return the left, bottom, right and top of each record, in its place."""
    if not len(trace.kind):
        return np.zeros((0, 4))
    points = move(trace.vertices, matrix)
    starts = trace.vertex[trace.part[:-1]]
    return np.column_stack(
        (np.minimum.reduceat(points, starts), np.maximum.reduceat(points, starts))
    )


def read_looks(trace: Trace, reference: str, place: Look, view: View) -> List[Look]:
    """Decide the look of each style of a trace.

    Args:
        trace: What is going to be drawn.
        reference: Its name in the main drawing, or nothing for the main one.
        place: The look of the place where it is.
        view: What the main drawing says.
    """
    own = {layer_key(layer.name): layer for layer in trace.layers}

    def find(name: str) -> Tuple[Optional[LayerProperties], bool, bool]:
        """Return a layer, and whether what it has and what its blocks have is seen."""
        if name == PLACE:
            return place.layer, True, True
        key = layer_key(name)
        known = f"{layer_key(reference)}|{key}" if reference else key
        if known not in view.layers and key in ("0", "defpoints"):
            known = key  # They are the same ones in all the drawings
        if known in view.layers:
            return (
                view.layers[known],
                view.layers[known].is_visible,
                view.is_passed(known),
            )
        layer = own.get(key)
        if layer is None:
            return None, True, True
        props = LayerProperties()
        props.layer, props.color, props.lineweight = (
            layer.name,
            layer.color,
            layer.weight,
        )
        props.linetype_name, props.linetype_pattern = layer.line, layer.pattern
        return props, layer.is_on and not layer.is_frozen, not layer.is_frozen

    found = [find(layer.name) for layer in trace.layers]
    of_place = find(PLACE)

    def look(style: Style) -> Look:
        layer, is_on, is_passed = find(style.layer)
        is_inside = all(find(name)[2] for name in style.inside)
        color = style.color
        if color.startswith(OF_LAYER):
            number = int(color[2:7])
            source = (of_place if number >= len(found) else found[number])[0]
            base = _layer_color(source, view)
        elif color.startswith(OF_PLACE):
            base = place.color
        else:
            base = color
        # What does not say its transparency has the one of its layer
        alpha = color[7:] or (layer.color[7:] if layer else "")
        base = {INK: view.ink, PAPER: view.paper}.get(base[:7], base[:7])
        weight, line, pattern = style.weight, style.line, style.pattern
        if weight >= WEIGHT_OF_LAYER:
            number = round(weight - WEIGHT_OF_LAYER)
            source = (of_place if number >= len(found) else found[number])[0]
            weight = source.lineweight if source else 0.25
        elif weight == WEIGHT_OF_PLACE:
            weight = place.weight
        if line == LINE_OF_PLACE:
            line, pattern = place.line, place.pattern
        elif line.startswith(LINE_OF_LAYER):
            number = int(line[len(LINE_OF_LAYER) :])
            source = (of_place if number >= len(found) else found[number])[0]
            line = source.linetype_name if source else ""
            pattern = tuple(source.linetype_pattern) if source else ()
        name = layer.layer if layer and style.layer != PLACE else style.layer
        plain = place.label + ("0" if style.layer == PLACE else name.rpartition("|")[2])
        label = f"{place.label}{FILE}{style.file}" if style.file else plain
        scale = style.scale * view.line_scale
        low, high = style.scales
        is_for_this = low <= 1 / max(view.window_scale, 1e-9) < high
        return Look(
            is_on and is_inside and is_for_this,
            is_passed and is_inside,
            label,
            plain,
            base + alpha,
            weight,
            line,
            pattern,
            scale,
            layer,
        )

    return [look(style) for style in trace.styles]


def _layer_color(layer: Optional[LayerProperties], view: View) -> str:
    if layer is None:
        return view.ink
    return view.ink if layer.has_aci_color_7 else layer.color


def select(
    trace: Trace,
    looks: List[Look],
    limits: List[ClippingShape],
    start: int,
    stop: int,
    boxes: Any,
) -> Any:
    """Return the numbers of the records that are seen, inside the limits."""
    seen = np.array([look.is_seen for look in looks] or [False])
    is_kept = seen[trace.style[start:stop]] & (trace.kind[start:stop] < CHILD)
    for limit in limits:
        low, high = limit.bbox().extmin, limit.bbox().extmax
        part = boxes[start:stop]
        is_kept &= (part[:, 0] <= high.x) & (part[:, 2] >= low.x)
        is_kept &= (part[:, 1] <= high.y) & (part[:, 3] >= low.y)
    return np.flatnonzero(is_kept) + start
