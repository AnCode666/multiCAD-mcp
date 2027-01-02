"""Model space and layouts of a DXF drawing as shapes that a web page can draw."""

from itertools import groupby
from typing import Any, Dict, Iterable, List, Optional, Tuple, Type

from ezdxf.addons.drawing import Frontend
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
from ezdxf.layouts import Paperspace
from ezdxf.math import BoundingBox2d, Matrix44
from ezdxf.path import Command

from multicad_mcp.adapters.dxf.base import DxfDocument
from multicad_mcp.adapters.dxf.data import read_metadata
from multicad_mcp.adapters.dxf.layouts import read_paper
from multicad_mcp.adapters.dxf.missing import LinkRecorder
from multicad_mcp.adapters.dxf.outlines import read_outline
from multicad_mcp.adapters.dxf.pictures import (
    Picture,
    PictureFrontend,
    PictureRecorder,
)
from multicad_mcp.adapters.dxf.plot import PathBackend, record
from multicad_mcp.adapters.dxf.tables import read_table_links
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
_SIZE = 1_000_000  # Of the longest side: whole numbers are enough
_ON_SCREEN = Configuration(
    background_policy=BackgroundPolicy.CUSTOM, custom_bg_color=BACKGROUND
)
_ON_PAPER = Configuration(background_policy=BackgroundPolicy.WHITE)

Style = Tuple[str, str, float]  # Layer, color and line weight in mm, 0 if it is filled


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
        and SVG paths; a weight of 0 means filled; or an image with its size, matrix and
        opacity, where the paths are what is seen of it) and ``outlines``: the closed
        polylines and circles, first the smallest ones, with handle, layer, name, area,
        perimeter and SVG path. A layout has no outlines: they are of the model.
    """
    configuration = _ON_SCREEN if layout is None else _ON_PAPER
    recording = LinkRecorder()
    frontend: Type[Frontend] = Frontend
    if document.links_from:
        recording, frontend = PictureRecorder(), PictureFrontend
    recording.tables = read_table_links(document.drawing)
    record(document.drawing, recording, configuration, layout, frontend)
    player = recording.player()
    paper = None if layout is None else read_paper(layout)
    box = BoundingBox2d([paper[:2], paper[2:]]) if paper else player.bbox()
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
        "missing": recording.missing,
        "not_drawn": recording.not_drawn,
        "needs_converter": document.needs_converter,
        "images": recording.images,
        "layers": [],
        "shapes": [],
        "outlines": [],
    }
    if not box.has_data:
        return plan
    scale = _SIZE / (max(box.size.x, box.size.y) or 1)
    left, top = box.extmin.x, box.extmax.y
    # The Y axis of a page goes down
    page = Matrix44.translate(-left, -top, 0) @ Matrix44.scale(scale, -scale, 1)
    player.transform(page)
    names = {layer.Name.lower(): layer.Name for layer in document.Layers}
    backend = _Shapes(names)
    player.replay(backend)
    shapes = [_with_picture(shape, recording, page) for shape in backend.shapes()]
    layers = {shape["layer"] for shape in shapes}

    def to_page(points: Iterable[Any]) -> str:
        return _polygon([((p[0] - left) * scale, (top - p[1]) * scale) for p in points])

    if paper:
        left_x, bottom, right, top_y = paper
        corners = [(left_x, bottom), (right, bottom), (right, top_y), (left_x, top_y)]
        sheet = {"layer": "", "color": _PAPER, "weight": 0, "paths": [to_page(corners)]}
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
        "size": [round(box.size.x * scale), round(box.size.y * scale)],
        "layers": sorted(layers, key=str.lower),
        "shapes": shapes,
        "outlines": sorted(outlines, key=lambda outline: outline["area"]),
    }


def _with_picture(
    shape: Dict[str, Any], recording: LinkRecorder, page: Matrix44
) -> Dict[str, Any]:
    picture: Optional[Picture] = recording.picture(shape["color"])
    if picture is None:
        return shape
    place = picture.transform @ page
    height = picture.size[1]
    # A page draws an image from its top, and down
    corner, right, down = place.transform_vertices(
        [(0, height, 0), (1, height, 0), (0, height - 1, 0)]
    )
    x, y = right - corner, down - corner
    return {
        **shape,
        "color": "",
        "image": picture.image,
        "size": picture.size,
        "matrix": [x.x, x.y, y.x, y.y, corner.x, corner.y],
        "opacity": picture.opacity,
    }


def _background(layout: Optional[Paperspace], paper: Any) -> str:
    if layout is None:
        return BACKGROUND
    return _DESK if paper else _PAPER


def _polygon(points: List[Tuple[float, float]]) -> str:
    return "M" + "L".join(f"{round(x)} {round(y)}" for x, y in points) + "Z"


class _Shapes(PathBackend):
    """Collects the drawing as SVG paths, with steps from each point to the next."""

    def __init__(self, names: Dict[str, str]) -> None:
        self._names = names  # The entities can write them with other capitals
        self._parts: List[Tuple[Style, str]] = []

    def shapes(self) -> List[Dict[str, Any]]:
        """Return a shape for all the consecutive paths with the same style.

        The lines are joined, which is faster to draw. The filled areas are not: where
        two of them overlap there would be a hole.
        """
        shapes = []
        for style, parts in groupby(self._parts, key=lambda part: part[0]):
            layer, color, weight = style
            paths = [path for _, path in parts]
            shapes.append(
                {
                    "layer": layer,
                    "color": color,
                    "weight": weight,
                    "paths": ["".join(paths)] if weight else paths,
                }
            )
        return shapes

    def _add(self, path: str, properties: Any, fill: bool) -> None:
        weight = 0.0 if fill else max(properties.lineweight, 0.05)
        places = properties.layer.split("|")
        name = "|".join(places[-2:])  # As the drawing has it: reference|layer
        layer = "|".join([*places[:-2], self._names.get(name.lower(), name)])
        self._parts.append(((layer, properties.color, weight), path))

    @staticmethod
    def _polyline(points: Iterable[Any]) -> str:
        parts: List[str] = []
        x = y = 0
        for point in points:
            new_x, new_y = round(point.x), round(point.y)
            if not parts:
                parts.append(f"M{new_x} {new_y}")
            elif (new_x, new_y) != (x, y):
                parts.append(f"l{new_x - x} {new_y - y}")
            x, y = new_x, new_y
        if len(parts) == 1:
            parts.append("l1 0")  # A page does not draw lines without length
        return "".join(parts)

    @staticmethod
    def _curves(path: Any) -> str:
        x, y = round(path.start.x), round(path.start.y)
        parts = [f"M{x} {y}"]
        for command in path.commands():
            points = [command.end]
            letter = "l"
            if command.type == Command.MOVE_TO:
                letter = "m"
            elif command.type == Command.CURVE3_TO:
                letter, points = "q", [command.ctrl, command.end]
            elif command.type == Command.CURVE4_TO:
                letter, points = "c", [command.ctrl1, command.ctrl2, command.end]
            numbers = " ".join(f"{round(p.x) - x} {round(p.y) - y}" for p in points)
            parts.append(letter + numbers)
            x, y = round(command.end.x), round(command.end.y)
        return "".join(parts)
