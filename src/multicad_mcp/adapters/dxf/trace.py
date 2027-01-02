"""What a drawing draws, as arrays that are quick to keep, to move and to cut.

It is done once for each file. What depends on the drawing that shows it, such as the
color of the layers and which ones are on, is only marked here, and decided later.
"""

import copy
import json
import math
import re
from array import array
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np
from ezdxf import xclip
from ezdxf.addons.drawing.config import Configuration
from ezdxf.addons.drawing.frontend import UniversalFrontend
from ezdxf.addons.drawing.pipeline import (
    ClippingStage2d,
    RenderPipeline2d,
    RenderStage2d,
)
from ezdxf.addons.drawing.properties import (
    LayerProperties,
    LayoutProperties,
    Properties,
    layer_key,
)
from ezdxf.addons.drawing.recorder import Recorder
from ezdxf.document import Drawing
from ezdxf.entities import Image as ImageEntity
from ezdxf.entities import Insert
from ezdxf.entities.boundary_paths import ArcEdge, BoundaryPaths, EllipseEdge
from ezdxf.layouts import Layout
from ezdxf.math import BoundingBox2d, Matrix44, Vec2
from ezdxf.npshapes import NumpyPath2d

from multicad_mcp.adapters.dxf.hatching import hatch_lines
from multicad_mcp.adapters.dxf.missing import file_name, missing_file
from multicad_mcp.adapters.dxf.plot import Context, all_windows
from multicad_mcp.adapters.dxf.tables import read_table_links

# Colors that are not chosen yet. The ones of a layer have its number after the letter
INK, PAPER = "#fefdfc", "#030201"  # Black or white, and the background
OF_PLACE, OF_LAYER = "#B00000", "#L"
WEIGHT_OF_PLACE, WEIGHT_OF_LAYER = 900.0, 1000.0  # No line is a metre wide
LINE_OF_PLACE, LINE_OF_LAYER = "\0B", "\0L"
PLACE = "\0"  # Layer where a reference is: the one of what it has in its layer 0

# Old files have a copy of each annotative object for each scale, in a block with this.
# The layer of each copy ends with its scale, such as "TEXTS @ 0.5 (1)"
_COPIES = "AcadAnnotativeDecomposition"
_COPY = re.compile(r" @ (\d*\.?\d+)")
ALL_SCALES = (0.0, math.inf)

_NOT_CLOSED = 32  # Flag of a boundary of a hatch
_MAX_GAP = 0.1  # Of its size
_MIN_ANGLE = 1e-5  # Degrees

POINT, LINE, FILL, LINES, CHILD, MISSING = range(6)


class Style(NamedTuple):
    """How something is drawn. Its marks say what depends on the main drawing."""

    layer: str
    color: str
    weight: float
    line: str  # Name of the line type
    pattern: Tuple[float, ...]
    scale: float  # Of the line type
    inside: Tuple[str, ...]  # Layers of the blocks that have it
    file: str  # The linked file it comes from, or nothing
    scales: Tuple[float, float] = ALL_SCALES  # Of the windows that show it


class Layer(NamedTuple):
    """A layer as its own file has it, for when the main drawing does not say it."""

    name: str
    color: str
    weight: float
    line: str
    pattern: Tuple[float, ...]
    is_on: bool
    is_frozen: bool


class Trace:
    """Everything that a layout draws, one record after another."""

    def __init__(self) -> None:
        self.styles: List[Style] = []
        self.layers: List[Layer] = []
        self.base = (0.0, 0.0)  # The point that goes where the reference is inserted
        self.children: List[Dict[str, Any]] = []  # References, windows and images
        self.kind = np.zeros(0, np.int8)
        self.style = np.zeros(0, np.int32)
        self.child = np.zeros(0, np.int32)
        self.part = np.zeros(1, np.int64)  # First part of each record, and the end
        self.vertex = np.zeros(1, np.int64)  # First vertex of each part, and the end
        self.command = np.zeros(1, np.int64)
        self.vertices = np.zeros((0, 2))
        self.commands = np.zeros(0, np.int8)

    _ARRAYS = ("kind", "style", "child", "part", "vertex", "command")
    _ALL = (*_ARRAYS, "vertices", "commands")

    def save(self, path: Path) -> None:
        """Write it in a file."""
        data = {
            "styles": self.styles,
            "layers": self.layers,
            "base": self.base,
            "children": self.children,
        }
        with path.open("wb") as file:
            np.savez(
                file,
                data=np.frombuffer(json.dumps(data).encode(), np.uint8),
                **{name: getattr(self, name) for name in self._ALL},
            )

    @classmethod
    def load(cls, path: Path) -> "Trace":
        """Read what save wrote."""
        trace = cls()
        with np.load(path, allow_pickle=False) as file:
            data = json.loads(file["data"].tobytes())
            for name in cls._ALL:
                setattr(trace, name, file[name])
        for layer, color, weight, line, pattern, scale, *more in data["styles"]:
            inside, name, scales = more
            line_type = (line, tuple(pattern), scale)
            place = (tuple(inside), name, tuple(scales))
            trace.styles.append(Style(layer, color, weight, *line_type, *place))
        for name, color, weight, line, pattern, is_on, is_frozen in data["layers"]:
            look = (name, color, weight, line, tuple(pattern))
            trace.layers.append(Layer(*look, is_on, is_frozen))
        trace.children, trace.base = data["children"], tuple(data["base"])
        return trace


class _Writer(RenderStage2d):
    """Last stage of ezdxf: it adds each thing to the arrays."""

    def __init__(self) -> None:
        self.numbers: Dict[Style, int] = {}
        self.children: List[Dict[str, Any]] = []
        self.inside: Tuple[str, ...] = ()
        self.file = ""
        self.scales = ALL_SCALES
        self._kind, self._style, self._child = array("b"), array("i"), array("i")
        self._part, self._vertex, self._command = (array("q", [0]) for _ in range(3))
        self._vertices, self._commands = array("d"), array("b")

    def _end_part(self) -> None:
        self._vertex.append(len(self._vertices) // 2)
        self._command.append(len(self._commands))

    def _end(self, kind: int, properties: Properties, child: int = -1) -> None:
        style = Style(
            properties.layer,
            properties.color,
            properties.lineweight,
            properties.linetype_name,
            tuple(properties.linetype_pattern),
            properties.linetype_scale,
            self.inside,
            self.file,
            self.scales,
        )
        self._kind.append(kind)
        self._style.append(self.numbers.setdefault(style, len(self.numbers)))
        self._child.append(child)
        self._part.append(len(self._vertex) - 1)

    def draw_point(self, pos: Any, properties: Properties) -> None:
        self._vertices.extend((pos.x, pos.y))
        self._end_part()
        self._end(POINT, properties)

    def draw_line(self, start: Any, end: Any, properties: Properties) -> None:
        self._vertices.extend((start.x, start.y, end.x, end.y))
        self._commands.append(1)
        self._end_part()
        self._end(LINE, properties)

    def draw_solid_lines(self, lines: Any, properties: Properties) -> None:
        for start, end in lines:
            self._vertices.extend((start.x, start.y, end.x, end.y))
        if lines:
            self._end_part()
            self._end(LINES, properties)

    def add_lines(self, lines: Any, properties: Properties) -> None:
        """Add the lines of a hatch: each row has both ends of one."""
        self._vertices.frombytes(np.ascontiguousarray(lines).tobytes())
        self._end_part()
        self._end(LINES, properties)

    def _add_path(self, path: Any) -> None:
        self._vertices.frombytes(np.ascontiguousarray(path._vertices).tobytes())
        self._commands.frombytes(np.ascontiguousarray(path._commands).tobytes())
        self._end_part()

    def draw_path(self, path: Any, properties: Properties) -> None:
        if len(path):
            self._add_path(path)
            self._end(LINE, properties)

    def draw_filled_paths(self, paths: Any, properties: Properties) -> None:
        paths = [path for path in paths if len(path)]
        for path in paths:
            self._add_path(path)
        if paths:
            self._end(FILL, properties)

    def draw_filled_polygon(self, points: Any, properties: Properties) -> None:
        self.draw_filled_paths(
            [NumpyPath2d.from_vertices(points.vertices(), close=True)], properties
        )

    def draw_image(self, image_data: Any, properties: Properties) -> None:
        """Do nothing: TraceFrontend does it."""

    def add_child(
        self, kind: int, child: Dict[str, Any], properties: Properties
    ) -> None:
        self._vertices.extend((0, 0))
        self._end_part()
        self._end(kind, properties, len(self.children))
        self.children.append(child)

    def add_picture(
        self, child: Dict[str, Any], areas: Sequence[Any], properties: Properties
    ) -> None:
        for area in areas:
            self._add_path(NumpyPath2d.from_vertices(area, close=True))
        self._end(FILL, properties, len(self.children))
        self.children.append(child)

    def fill(self, trace: Trace) -> None:
        trace.styles, trace.children = list(self.numbers), self.children
        trace.kind = np.array(self._kind, np.int8)
        trace.style = np.array(self._style, np.int32)
        trace.child = np.array(self._child, np.int32)
        trace.part = np.array(self._part, np.int64)
        trace.vertex = np.array(self._vertex, np.int64)
        trace.command = np.array(self._command, np.int64)
        trace.vertices = np.frombuffer(self._vertices, np.float64).reshape(-1, 2)
        trace.commands = np.frombuffer(self._commands, np.int8)


class _Pipeline(RenderPipeline2d):
    def __init__(self, writer: _Writer) -> None:
        self.writer = writer
        super().__init__(Recorder())

    def build_render_pipeline(self) -> RenderStage2d:
        return ClippingStage2d(self.config, self.clipping_portal, self.writer)


class _Frontend(UniversalFrontend):
    """Leaves for later the references, the windows and the images."""

    def __init__(self, context: Any, writer: _Writer, drawing: Drawing) -> None:
        super().__init__(context, _Pipeline(writer), Configuration())
        self._writer = writer
        self._tables = read_table_links(drawing)

    def draw_entity(self, entity: Any, properties: Properties) -> None:
        """Draw an entity, and take note of the linked file it comes from."""
        writer = self._writer
        before = writer.file
        writer.file = before or self._tables.get(entity.dxf.handle, "")
        name = missing_file(entity)
        if name:
            writer.add_child(MISSING, {"name": name}, properties)
        super().draw_entity(entity, properties)
        writer.file = before

    def draw_composite_entity(self, entity: Any, properties: Properties) -> None:
        """Draw a block, or take note of where a reference is."""
        if not isinstance(entity, Insert):
            super().draw_composite_entity(entity, properties)
            return
        block = entity.block()
        if block is not None and not len(block) and _is_reference(block.block):
            self._add_reference(entity, block, properties)
            return
        before = self._writer.inside
        if properties.layer not in before:
            self._writer.inside = (*before, properties.layer)
        if entity.has_xdata(_COPIES):
            self._draw_copies(entity, properties)
        else:
            super().draw_composite_entity(entity, properties)
        self._writer.inside = before

    def _draw_copies(self, entity: Any, properties: Properties) -> None:
        """Draw each copy of an annotative object for the windows that show it."""
        copies = list(entity.virtual_entities())
        scales = _windows_of_each([each.dxf.layer for each in copies])
        self.ctx.push_state(properties)
        for each, seen in zip(copies, scales):
            if seen:
                each.dxf.layer = entity.dxf.layer
                self._writer.scales = seen
                self.draw_entities([each])
        self._writer.scales = ALL_SCALES
        self.ctx.pop_state()

    def draw_hatch_entity(
        self, entity: Any, properties: Properties, *, loops: Any = None
    ) -> None:
        """Draw a hatch without the boundaries that do not enclose anything.

        A CAD keeps the ones that failed. To close them would fill what is not theirs.
        """
        paths = entity.paths
        closed = [_without_dots(path) for path in paths if not _is_open(path)]
        entity.paths = BoundaryPaths(
            [path for path in closed if getattr(path, "edges", True)]
        )
        try:
            super().draw_hatch_entity(entity, properties, loops=loops)
        finally:
            entity.paths = paths

    def draw_hatch_pattern(
        self, polygon: Any, paths: Any, properties: Properties
    ) -> None:
        """Draw the lines of a hatch."""
        lines = hatch_lines(polygon, paths)
        properties.linetype_pattern = ()
        if lines is None:
            return
        pipeline: Any = self.pipeline
        if pipeline.clipping_portal.is_active:
            ends = [(Vec2(row[:2]), Vec2(row[2:])) for row in lines.tolist()]
            pipeline.draw_solid_lines(ends, properties)
        else:
            self._writer.add_lines(lines, properties)

    def _add_reference(self, entity: Any, block: Any, properties: Properties) -> None:
        clip = xclip.XClip(entity)
        limits = None
        if clip.has_clipping_path and clip.is_clipping_enabled:
            path = clip.get_wcs_clipping_path()
            if not path.is_inverted_clip:
                limits = [[p.x, p.y] for p in path.vertices]
        for insert in entity.multi_insert() if entity.mcount > 1 else (entity,):
            child = {
                "reference": block.name,
                "path": block.block.dxf.get("xref_path", ""),
                "base": list(block.block.dxf.base_point),
                "matrix": flat(insert.matrix44()),
                "limits": limits,
            }
            self._writer.add_child(CHILD, child, properties)

    def draw_viewport(self, vp: Any) -> None:
        """Take note of a window of a sheet. What it shows is placed later."""
        if vp.dxf.status > 0 and vp.is_top_view:
            self._writer.add_child(CHILD, {"window": vp.dxf.handle}, Properties())

    def draw_image_entity(self, entity: Any, properties: Properties) -> None:
        """Take note of an image, or draw its frame if it is off."""
        path = entity.image_def.dxf.get("filename", "") if entity.image_def else ""
        if not entity.dxf.flags & ImageEntity.SHOW_IMAGE or not path:
            super().draw_image_entity(entity, properties)
            return
        transform = entity.get_wcs_transform()
        width, height = entity.dxf.image_size.x, entity.dxf.image_size.y
        corners = [(0, 0), (width, 0), (width, height), (0, height)]
        whole = list(transform.transform_vertices([(x, y, 0) for x, y in corners]))
        limits = entity.boundary_path_wcs()
        is_cut = entity.dxf.flags & ImageEntity.USE_CLIPPING_BOUNDARY
        is_cut = is_cut and entity.dxf.clipping
        areas = [limits if is_cut else whole]
        if is_cut and entity.dxf.clip_mode:  # What is inside
            areas.insert(0, whole)
        child = {
            "image": path,
            "size": [width, height],
            "matrix": flat(transform),
            "opacity": (1 - entity.transparency) * (1 - entity.dxf.fade / 100),
        }
        before = self._writer.file
        self._writer.file = before or file_name(path)
        self._writer.add_picture(child, areas, properties)
        self.pipeline.draw_solid_lines(list(zip(limits, limits[1:])), properties)
        self._writer.file = before


def _windows_of_each(layers: List[str]) -> List[Optional[Tuple[float, float]]]:
    """Return the scales of the windows that show each copy: its own, and the nearest.

    There can be several for the same scale: only the one with the shortest name is seen.
    """
    chosen: Dict[float, int] = {}
    for index in sorted(range(len(layers)), key=lambda index: len(layers[index])):
        found = _COPY.search(layers[index])
        if found and float(found[1]):
            chosen.setdefault(float(found[1]), index)
    result: List[Optional[Tuple[float, float]]] = [
        None if _COPY.search(layer) else ALL_SCALES for layer in layers
    ]
    known = sorted(chosen)
    limits = [0.0, *(math.sqrt(a * b) for a, b in zip(known, known[1:])), math.inf]
    for scale, low, high in zip(known, limits, limits[1:]):
        result[chosen[scale]] = (low, high)
    return result


def _is_open(path: Any) -> bool:
    """Return whether the ends of a boundary of a hatch are far from each other."""
    if not path.path_type_flags & _NOT_CLOSED or not getattr(path, "edges", None):
        return False
    points = [edge.start_point for edge in path.edges]
    start, end = points[0], path.edges[-1].end_point
    size = BoundingBox2d([*points, end]).size.magnitude
    return bool((end - start).magnitude > _MAX_GAP * size)


def _without_dots(path: Any) -> Any:
    """Return a boundary without its arcs of no length: ezdxf has them in the origin."""
    edges = getattr(path, "edges", [])
    kept = [edge for edge in edges if not _is_dot(edge)]
    if len(kept) == len(edges):
        return path
    path = copy.copy(path)
    path.edges = kept
    return path


def _is_dot(edge: Any) -> bool:
    is_arc = isinstance(edge, (ArcEdge, EllipseEdge))
    return is_arc and abs(edge.end_angle - edge.start_angle) < _MIN_ANGLE


def _is_reference(block: Any) -> bool:
    return bool(block and (block.is_xref or block.is_xref_overlay))


def flat(matrix: Matrix44) -> List[float]:
    """Return what the matrix does to X, to Y and to the origin, seen from above."""
    # shortcut: what is tilted in 3D inside a reference loses its height, as in a plan
    x, y, origin = (matrix.get_row(row) for row in (0, 1, 3))
    return [x[0], x[1], y[0], y[1], origin[0], origin[1]]


def trace_layout(drawing: Drawing, layout: Layout, is_reference: bool) -> Trace:
    """Return what a layout draws. The drawing does not change.

    Args:
        drawing: Drawing of the layout.
        layout: Model space or a sheet.
        is_reference: Whether it is going to be inside another drawing. What it has in
            layer 0 is then as the place where it is.
    """
    trace, writer = Trace(), _Writer()
    context = Context(drawing)
    own = LayoutProperties("", PAPER, INK, context.units)
    context.current_layout_properties = own
    context.linetype_scale = 1.0  # The one of the main drawing is used
    for number, layer in enumerate(drawing.layers):
        name = layer.dxf.name
        look = context.resolve_layer_properties(layer)
        trace.layers.append(
            Layer(
                name,
                look.color,
                look.lineweight,
                look.linetype_name,
                tuple(look.linetype_pattern),
                layer.is_on(),
                layer.is_frozen(),
            )
        )
        context.layers[layer_key(name)] = _marked(name, number)
    if is_reference:
        context.layers[PLACE] = _marked(PLACE, 99999)
        place = Properties()
        place.layer, place.color = PLACE, OF_PLACE
        place.lineweight, place.linetype_name = WEIGHT_OF_PLACE, LINE_OF_PLACE
        context.push_state(place)
        trace.base = tuple(drawing.header.get("$INSBASE", (0, 0, 0))[:2])
    with all_windows(layout):
        _Frontend(context, writer, drawing).draw_layout(
            layout, finalize=False, layout_properties=own
        )
    writer.fill(trace)
    return trace


def _marked(name: str, number: int) -> LayerProperties:
    look = LayerProperties()
    look.layer, look.color = name, f"{OF_LAYER}{number:05d}"
    look.lineweight = WEIGHT_OF_LAYER + number
    look.linetype_name, look.linetype_pattern = f"{LINE_OF_LAYER}{number}", ()
    return look
