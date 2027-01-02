"""Model space and layouts of a DXF drawing as shapes that a web page can draw."""

from math import ceil, floor
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ezdxf.addons.drawing.properties import LayoutProperties
from ezdxf.layouts import Paperspace

from multicad_mcp.adapters.dxf.base import DxfDocument
from multicad_mcp.adapters.dxf.compose import multiply
from multicad_mcp.adapters.dxf.data import read_metadata
from multicad_mcp.adapters.dxf.layouts import read_paper
from multicad_mcp.adapters.dxf.outlines import read_outline
from multicad_mcp.adapters.dxf.placing import Picture, Placing
from multicad_mcp.adapters.dxf.svg import write
from multicad_mcp.adapters.dxf.trace import FILL
from multicad_mcp.adapters.mixins.annotation_mixin import metadata_name
from multicad_mcp.adapters.mixins.entity_data_mixin import drawing_units
from multicad_mcp.adapters.outline_geometry import (
    flatten,
    outline_area,
    outline_length,
)

BACKGROUND = "#0f172a"  # The one of the dashboard
_DESK = "#475569"  # Around the paper of a layout
_PAPER = "#ffffff"
_SIZE = 1_000_000  # Of the longest side
_STEP = 0.001  # Units of the drawing: nothing should lose more than this
_MIN_WEIGHT = 0.05  # In mm. 0 is for what is filled


def build_plan(
    document: DxfDocument, layout: Optional[Paperspace] = None
) -> Dict[str, Any]:
    """Return the visible part of model space, or a layout with its paper.

    Returns:
        Dictionary with ``name``, ``layout`` (None for the model), ``layouts`` (names,
        in the order of their tabs), ``units`` and ``metres`` (None if unknown), ``size`` (width and
        height), ``background``, ``missing`` (names of the linked files that are seen in
        the CAD and not here), ``not_drawn`` (the same, after the references that have
        them: ``topo|photo.png``), ``needs_converter`` (if it would show some of them),
        ``images`` (key and data), ``layers`` (names. The ones of a reference go after it,
        ``topo|WALLS``, and an image or a linked table has its file instead,
        ``file:photo.png``), ``shapes`` (layer, color, weight
        and SVG paths, with the left, top, right and bottom of each one in ``boxes``, and
        where it starts to count and its steps in each unit in ``places``; a
        weight of 0 means filled; or an image with its size, matrix and
        opacity, where the paths are what is seen of it) and ``outlines``: the closed
        polylines and circles, first the smallest ones, with handle, layer, name, area,
        perimeter and SVG path. A layout has no outlines: they are of the model.
    """
    color = BACKGROUND if layout is None else _PAPER
    ink = LayoutProperties("", color).default_color
    placing = Placing(document, layout, ink)
    space = document.drawing.modelspace() if layout is None else layout
    placing.place(space, color)
    paper = None if layout is None else read_paper(layout)
    box = paper or placing.box()
    units, metres = drawing_units(document)
    names_in_order = document.drawing.layouts.names_in_taborder()
    plan: Dict[str, Any] = {
        "name": document.Name,
        "layout": None if layout is None else layout.name,
        "layouts": [name for name in names_in_order if name != "Model"],
        "units": units,
        "metres": metres,
        "size": [0, 0],
        "background": _background(layout, paper),
        "missing": placing.missing,
        "not_drawn": placing.not_drawn,
        "needs_converter": placing.references.needs_converter,
        "images": placing.images,
        "layers": [],
        "shapes": [],
        "outlines": [],
    }
    if not box:
        return plan
    left, bottom, right, top = box
    width, height = right - left, top - bottom
    scale = _SIZE / (max(width, height) or 1)
    # The Y axis of a page goes down
    page = [scale, 0, 0, -scale, -left * scale, top * scale]
    shapes = _shapes(placing, page, _detail(scale))
    layers = {shape["layer"] for shape in shapes}
    names = {layer.Name.lower(): layer.Name for layer in document.Layers}

    def to_page(points: Iterable[Any]) -> str:
        return _polygon([((p[0] - left) * scale, (top - p[1]) * scale) for p in points])

    if paper:
        corners = [(left, bottom), (right, bottom), (right, top), (left, top)]
        sheet = {"layer": "", "color": _PAPER, "weight": 0, "paths": [to_page(corners)]}
        sheet["boxes"] = [[0, 0, round(width * scale), round(height * scale)]]
        sheet["places"] = [[0, 0, 1]]
        shapes = [sheet, *shapes]
    outlines = []
    for entity in document.drawing.modelspace() if layout is None else ():
        layer = names.get(entity.dxf.layer.lower(), entity.dxf.layer)
        if layer not in layers:
            continue
        try:
            vertices, bulges, _ = read_outline(entity)
        except ValueError:  # Not a closed polyline or circle
            continue
        axes = entity.ocs()
        outlines.append(
            {
                "handle": entity.dxf.handle,
                "layer": layer,
                "name": metadata_name(read_metadata(entity)),
                "area": outline_area(vertices, bulges),
                "perimeter": outline_length(vertices, bulges),
                "path": to_page(
                    axes.to_wcs((x, y, 0)) for x, y in flatten(vertices, bulges)
                ),
            }
        )
    return {
        **plan,
        "size": [round(width * scale), round(height * scale)],
        "layers": sorted(layers, key=str.lower),
        "shapes": shapes,
        "outlines": sorted(outlines, key=lambda outline: outline["area"]),
    }


def _detail(scale: float) -> int:
    """Return the steps in each unit of the page: more of them if the drawing is large."""
    return next((steps for steps in (1, 10) if scale * steps * _STEP >= 1), 100)


def _shapes(placing: Placing, page: List[float], detail: int) -> List[Dict[str, Any]]:
    """Return a shape for all the paths with the same style that can be together.

    Something can only go before what was there if both have the same color: nobody sees
    the difference. The lines of each square of the page are joined, which is faster to
    draw. The filled areas are not: where two of them overlap there would be a hole.
    """
    shapes: List[Dict[str, Any]] = []
    known: Dict[Any, Any] = {}  # The shapes after the last change of color
    joined: Dict[Any, int] = {}  # Style and square -> position of its path
    color = None
    for index, part in enumerate(placing.parts):
        is_fill = (part.trace.kind == FILL).tolist()
        for record, look, path, box, where in write(part, page, detail):
            picture = placing.pictures.get((index, record))
            if picture or look.color != color:
                known, joined = {}, {}
                color = None if picture else look.color
            weight = 0.0 if is_fill[record] else max(look.weight, _MIN_WEIGHT)
            style = (look.label, weight)
            if style not in known:
                shape: Dict[str, Any] = {"layer": look.label, "color": look.color}
                shape["weight"] = weight
                more = _picture(picture, page) if picture else {}
                known[style] = {**shape, "paths": [], "boxes": [], "places": []}
                known[style].update(more)
                shapes.append(known[style])
            paths, boxes = known[style]["paths"], known[style]["boxes"]
            place = (style, where) if weight else None
            box = [floor(box[0]), floor(box[1]), ceil(box[2]), ceil(box[3])]
            if place in joined:
                position = joined[place]
                paths[position].append(path)
                a, b, c, d = boxes[position]
                e, f, g, h = box
                boxes[position] = [min(a, e), min(b, f), max(c, g), max(d, h)]
                continue
            if place:
                joined[place] = len(paths)
            paths.append([path])
            boxes.append(box)
            known[style]["places"].append(list(where[:3]))
    for shape in shapes:
        shape["paths"] = ["".join(path) for path in shape["paths"]]
    return shapes


def _picture(picture: Picture, page: List[float]) -> Dict[str, Any]:
    a, b, c, d, e, f = multiply(picture.matrix, page)
    height = picture.size[1]
    return {
        "color": "",
        "image": picture.image,
        "size": picture.size,
        # A page draws an image from its top, and down
        "matrix": [a, b, -c, -d, e + c * height, f + d * height],
        "opacity": picture.opacity,
    }


def _background(layout: Optional[Paperspace], paper: Any) -> str:
    if layout is None:
        return BACKGROUND
    return _DESK if paper else _PAPER


def _polygon(points: List[Tuple[float, float]]) -> str:
    return (
        "M" + "L".join(f"{round(x, 2):.9g} {round(y, 2):.9g}" for x, y in points) + "Z"
    )
