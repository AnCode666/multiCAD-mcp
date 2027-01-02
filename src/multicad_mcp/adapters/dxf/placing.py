"""Places in a plan what a drawing, its references and its windows draw."""

from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

import numpy as np
from ezdxf.addons.drawing import RenderContext
from ezdxf.layouts import Layout, Paperspace
from ezdxf.math import Vec2
from ezdxf.path import make_path
from ezdxf.tools.clipping_portal import ClippingShape, find_best_clipping_shape

from multicad_mcp.adapters.dxf.base import DxfDocument
from multicad_mcp.adapters.dxf.compose import (
    IDENTITY,
    Look,
    Matrix,
    Part,
    View,
    move,
    multiply,
    read_looks,
    record_boxes,
    select,
)
from multicad_mcp.adapters.dxf.links import References, find_file
from multicad_mcp.adapters.dxf.missing import file_name
from multicad_mcp.adapters.dxf.pictures import read_picture
from multicad_mcp.adapters.dxf.plot import Context
from multicad_mcp.adapters.dxf.trace import (
    CHILD,
    FILL,
    MISSING,
    Trace,
    flat,
    trace_layout,
)

_SAGITTA = 0.1  # Millimetres: what a round window can lose


class Picture(NamedTuple):
    """An image in its place."""

    image: str  # Key of its data
    size: List[float]  # In pixels of the original
    matrix: Matrix  # From those pixels, with the Y axis up, to the plan
    opacity: float


class _Place(NamedTuple):
    """Where a trace is going to be."""

    trace: Trace
    matrix: Matrix
    view: View
    limits: List[ClippingShape]
    reference: str  # Its name, or nothing for the main drawing
    look: Look  # The one of the place where it is
    folder: Optional[Path]  # Where its relative paths start
    inside: Tuple[str, ...]  # The references that have it


class Placing:
    """A plan whose parts are in their place."""

    def __init__(self, document: DxfDocument, layout: Optional[Paperspace], ink: str):
        self.parts: List[Part] = []
        self.pictures: Dict[Tuple[int, int], Picture] = {}  # Of a part and a record
        self.images: Dict[str, str] = {}  # Key -> data
        self._keys: Dict[Path, str] = {}  # File -> key
        self._links: Set[Tuple[str, str]] = set()  # Where each one is, and its name
        self._document = document
        self._ink, self._paper = ink, ""
        self._nowhere = Look(True, True, "", "", ink, 0.25, "", (), 1.0, None)
        self._views: Dict[str, View] = {}
        self.references = document.references or References(document)
        document.references = self.references

    @property
    def missing(self) -> List[str]:
        """Names of the files that the CAD shows and are not drawn."""
        return sorted({name for _, name in self._links}, key=str.lower)

    @property
    def not_drawn(self) -> List[str]:
        """The same files, each one after the references it is inside of."""
        return sorted((place + name for place, name in self._links), key=str.lower)

    def place(self, layout: Layout, paper: str) -> None:
        """Place all that a layout shows."""
        self._paper = paper
        document, drawing = self._document, self._document.drawing
        context = Context(drawing)
        context.set_current_layout(layout)
        main = _Place(
            trace=self._main_trace(layout),
            matrix=IDENTITY,
            view=self._view(context),
            limits=[],
            reference="",
            look=self._nowhere,
            folder=document.links_from,
            inside=(),
        )
        self._context = context
        # Each time, the references that are inside the last ones are known
        while True:
            wanted: Set[str] = set()
            self._look_for(main, wanted)
            if not wanted:
                break
            self.references.read(wanted)
        self._put(main)

    def _main_trace(self, layout: Layout) -> Trace:
        document = self._document
        # The other drawings can change
        kept = document.traces if document.links_from else {}
        if layout.name not in kept:
            kept[layout.name] = trace_layout(document.drawing, layout, False)
        return kept[layout.name]

    def _view(self, context: RenderContext, window_scale: float = 1.0) -> View:
        table, layers = self._document.drawing.layers, context.layers

        def is_passed(key: str) -> bool:
            look = layers.get(key)
            if look is None or look.is_visible or not table.has_entry(look.layer):
                return True
            # When the layer is only off, what its blocks have in other ones is seen
            layer = table.get(look.layer)
            return layer.is_off() and not layer.is_frozen()

        scale = context.linetype_scale
        return View(layers, is_passed, self._ink, self._paper, scale, window_scale)

    # ----- What is inside -----

    def _children(self, place: _Place, looks: List[Look]) -> List[Tuple[int, _Place]]:
        """Return the references and windows that are seen in a place."""
        found = []
        for record in np.flatnonzero(place.trace.kind == CHILD).tolist():
            child = place.trace.children[place.trace.child[record]]
            if "window" in child:
                window = self._window(child["window"])
                if window:
                    found.append((record, window))
                continue
            look = looks[place.trace.style[record]]
            name = child["reference"]
            if not look.is_passed or name.lower() in place.inside:
                continue
            inner = self._reference(place, child, look)
            if inner:
                found.append((record, inner))
        return found

    def _window(self, handle: str) -> Optional[_Place]:
        vp: Any = self._document.drawing.entitydb.get(handle)
        outline = make_path(vp)
        points = Vec2.list(outline.control_vertices())
        if outline.has_curves:
            points = Vec2.list(outline.flattening(_SAGITTA))
        if len(points) < 3 or not vp.get_scale():
            return None
        if handle not in self._views:
            context = self._context.from_viewport(vp)
            self._views[handle] = self._view(context, vp.get_scale())
        drawing = self._document.drawing
        return _Place(
            trace=self._main_trace(drawing.modelspace()),
            matrix=flat(vp.get_transformation_matrix()),
            view=self._views[handle],
            limits=[find_best_clipping_shape(points)],
            reference="",
            look=self._nowhere,
            folder=self._document.links_from,
            inside=(),
        )

    def _reference(
        self, place: _Place, child: Dict[str, Any], look: Look
    ) -> Optional[_Place]:
        name = child["reference"]
        trace = self.references.trace(name)
        prefix = place.look.label + f"{name}|"
        if trace is None:
            if self.references.is_known(name) and self.references.is_missing(name):
                file = file_name(child["path"]) or name
                self._links.add((place.look.label, file))
            elif not self.references.is_known(name):
                self._wanted.add(name.lower())
            return None
        # What was in the origin of the block is now the base point of the file
        matrix = child["matrix"]
        a, b, c, d, e, f = matrix
        x, y = child["base"][0] - trace.base[0], child["base"][1] - trace.base[1]
        matrix = [a, b, c, d, e + a * x + c * y, f + b * x + d * y]
        limits = place.limits
        if child["limits"]:
            points = move(np.array(child["limits"]), place.matrix)
            limits = [*limits, find_best_clipping_shape(Vec2.list(points))]
        link = self.references.links[name.lower()]
        return _Place(
            trace=trace,
            matrix=multiply(matrix, place.matrix),
            view=place.view,
            limits=limits,
            reference=name,
            look=look._replace(label=prefix),
            folder=link.path.parent if link.path else None,
            inside=(*place.inside, name.lower()),
        )

    def _look_for(self, place: _Place, wanted: Set[str]) -> None:
        """Find the references that are seen and are not read yet."""
        self._wanted = wanted
        looks = self._looks(place)
        for _, inner in self._children(place, looks):
            self._look_for(inner, wanted)

    @staticmethod
    def _looks(place: _Place) -> List[Look]:
        return read_looks(place.trace, place.reference, place.look, place.view)

    # ----- What is drawn -----

    def _put(self, place: _Place) -> None:
        trace, looks = place.trace, self._name_lost(place, self._looks(place))
        boxes = record_boxes(trace, place.matrix)
        start = 0
        for record, inner in self._children(place, looks):
            self._put_records(place, looks, boxes, start, record)
            self._put(inner)
            start = record + 1
        self._put_records(place, looks, boxes, start, len(trace.kind))
        for record in np.flatnonzero(trace.kind == MISSING).tolist():
            if looks[trace.style[record]].is_seen:
                name = trace.children[trace.child[record]]["name"]
                self._links.add((place.look.label, name))

    def _put_records(
        self, place: _Place, looks: List[Look], boxes: Any, start: int, stop: int
    ) -> None:
        trace = place.trace
        records = select(trace, looks, place.limits, start, stop, boxes)
        if not len(records):
            return
        records = records[self._with_pictures(place, records)]
        scale = place.view.window_scale
        self.parts.append(
            Part(trace, records, boxes, place.matrix, looks, place.limits, scale)
        )

    def _name_lost(self, place: _Place, looks: List[Look]) -> List[Look]:
        """Take note of the images that cannot be read. Their frames have their layer."""
        trace, lost = place.trace, set()
        for record in np.flatnonzero(trace.kind == FILL).tolist():
            child = (
                trace.children[trace.child[record]] if trace.child[record] >= 0 else {}
            )
            if child and looks[trace.style[record]].is_seen:
                if not self._picture_file(place, child):
                    lost.add(file_name(child["image"]))
        self._links.update((place.look.label, name) for name in lost)
        return [
            look._replace(label=look.plain) if style.file in lost else look
            for style, look in zip(trace.styles, looks)
        ]

    @staticmethod
    def _picture_file(place: _Place, child: Dict[str, Any]) -> Optional[Path]:
        path = find_file(place.folder, child["image"]) if place.folder else None
        return path if path and read_picture(path) else None

    def _with_pictures(self, place: _Place, records: Any) -> Any:
        """Keep the place of the images. The records of the lost ones are left out."""
        trace = place.trace
        is_kept = np.ones(len(records), bool)
        for index in np.flatnonzero(trace.child[records] >= 0).tolist():
            record = int(records[index])
            child = trace.children[trace.child[record]]
            path = self._picture_file(place, child)
            if path is None:
                is_kept[index] = False
                continue
            # The key is seen in the page: it does not say the folder
            key = self._keys.setdefault(path, str(len(self._keys)))
            self.images[key] = read_picture(path) or ""
            matrix = multiply(child["matrix"], place.matrix)
            self.pictures[len(self.parts), record] = Picture(
                key, child["size"], matrix, child["opacity"]
            )
        return is_kept

    def box(self) -> Optional[Tuple[float, float, float, float]]:
        """Return the left, bottom, right and top of what is seen, or None."""
        found = []
        for part in self.parts:
            boxes = part.boxes[part.records]
            low, high = boxes[:, :2].min(axis=0), boxes[:, 2:].max(axis=0)
            for limit in part.limits:
                box = limit.bbox()
                low = np.maximum(low, (box.extmin.x, box.extmin.y))
                high = np.minimum(high, (box.extmax.x, box.extmax.y))
            found.append((*low, *high))
        if not found:
            return None
        lows, highs = np.array(found)[:, :2], np.array(found)[:, 2:]
        left, bottom = lows.min(axis=0).tolist()
        right, top = highs.max(axis=0).tolist()
        return left, bottom, right, top
