"""PDF and SVG files of a DXF drawing, without a CAD application."""

import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, List, Optional, Tuple

from ezdxf.addons.drawing import Frontend, RenderContext, layout, recorder
from ezdxf.addons.drawing.backend import BackendInterface
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
from ezdxf.addons.drawing.svg import SVGBackend
from ezdxf.document import Drawing
from ezdxf.entities import Insert
from ezdxf.layouts import Layout, Paperspace
from ezdxf.lldxf.validator import make_table_key
from ezdxf.math import Matrix44
from ezdxf.path import Command

from multicad_mcp.adapters.dxf.layouts import read_sheet
from multicad_mcp.adapters.sheets import PAPER_MM
from multicad_mcp.core import CADOperationError

_MARGIN_MM = 10
_POINTS_PER_MM = 72 / 25.4
_MAIN = 1  # Number of the window that is the sheet itself
_OFF = 0x20000  # Flag of a window
_CONFIGURATION = Configuration(background_policy=BackgroundPolicy.WHITE)


class _Context(RenderContext):
    """Hides the blocks of the frozen layers, which ezdxf draws."""

    def resolve_visible(
        self, entity: Any, *, resolved_layer: Optional[str] = None
    ) -> bool:
        """Return whether an entity is seen in the CAD."""
        if not super().resolve_visible(entity, resolved_layer=resolved_layer):
            return False
        if not isinstance(entity, Insert):
            return True
        name = resolved_layer or self.resolve_layer(entity)
        here = self.layers.get(make_table_key(name))  # As the window shows it
        if here is None or here.is_visible or entity.doc is None:
            return True
        # When the layer is only off, what the block has in other layers is seen
        layer = entity.doc.layers.get(name)
        return bool(layer.is_off() and not layer.is_frozen())


def record(
    drawing: Drawing,
    backend: BackendInterface,
    configuration: Configuration = _CONFIGURATION,
    space: Optional[Layout] = None,
    frontend: Callable[..., Frontend] = Frontend,
) -> None:
    """Send a layout, or model space by default, to a backend."""
    context = _Context(drawing)
    if space is None:  # An empty layout is False
        space = drawing.modelspace()
    with _all_windows(space):
        frontend(context, backend, config=configuration).draw_layout(space)


@contextmanager
def _all_windows(space: Layout) -> Iterator[None]:
    """Let ezdxf draw all the windows of a sheet that are on.

    It leaves out the ones without a place on the screen of the CAD, such as all the
    windows of a sheet that was never open. The drawing is then put back as it was.
    """
    windows = list(space.viewports()) if isinstance(space, Paperspace) else []
    before = [window.dxf.get("status") for window in windows]
    # A sheet that was never open has no numbers, and its own one goes first
    has_numbers = any(window.dxf.id for window in windows)
    try:
        for index, window in enumerate(windows):
            is_main = window.dxf.id == _MAIN if has_numbers else index == 0
            is_off = window.dxf.flags & _OFF
            window.dxf.status = 1 if is_main else 0 if is_off else index + 2
        yield
    finally:
        for window, status in zip(windows, before):
            if status is None:
                window.dxf.discard("status")
            else:
                window.dxf.status = status


def write_svg(drawing: Drawing, path: Path) -> None:
    """Write model space as SVG, with its own proportions."""
    backend = SVGBackend()
    record(drawing, backend)
    page = layout.Page(0, 0, max_width=420, max_height=420)
    path.write_text(backend.get_string(page), encoding="utf-8")


def write_sheet(drawing: Drawing, path: Path, layout: Paperspace) -> None:
    """Write a layout as a vector PDF, with its own paper size and at its real scale.

    Raises:
        ValueError: If its page setup is not in millimetres.
    """
    sheet = read_sheet(layout)
    recording = recorder.Recorder()
    record(drawing, recording, space=layout)
    player = recording.player()
    scale = _POINTS_PER_MM
    player.transform(
        Matrix44.translate(-sheet.left, -sheet.bottom, 0)
        @ Matrix44.scale(scale, scale, 1)
    )
    pdf = _PdfPage()
    player.replay(pdf)
    path.write_bytes(pdf.document(sheet.width * scale, sheet.height * scale))


def write_pdf(
    drawing: Drawing, path: Path, paper: str, space: Optional[Layout] = None
) -> None:
    """Write a layout, or model space, as a vector PDF, scaled to fit a paper size.

    Raises:
        CADOperationError: If there is nothing to draw.
    """
    recording = recorder.Recorder()
    record(drawing, recording, space=space)
    player = recording.player()
    box = player.bbox()
    if not box.has_data:
        raise CADOperationError("save", "the drawing is empty")
    width, height = PAPER_MM[paper]
    if box.size.y > box.size.x:
        width, height = height, width
    page = layout.Page(width, height, margins=layout.Margins.all(_MARGIN_MM))
    settings = layout.Settings(
        output_coordinate_space=max(width, height) * _POINTS_PER_MM
    )
    placement = layout.Layout(box, flip_y=False)
    player.transform(placement.get_placement_matrix(page, settings, top_origin=False))
    pdf = _PdfPage()
    player.replay(pdf)
    path.write_bytes(pdf.document(width * _POINTS_PER_MM, height * _POINTS_PER_MM))


class PathBackend(BackendInterface):
    """Turns everything into lines and filled areas. The texts arrive as outlines."""

    def _add(self, path: str, properties: Any, fill: bool) -> None:
        raise NotImplementedError

    @staticmethod
    def _polyline(points: Iterable[Any]) -> str:
        raise NotImplementedError

    @staticmethod
    def _curves(path: Any) -> str:
        raise NotImplementedError

    def draw_point(self, pos: Any, properties: Any) -> None:
        self._add(self._polyline([pos, pos]), properties, fill=False)

    def draw_line(self, start: Any, end: Any, properties: Any) -> None:
        self._add(self._polyline([start, end]), properties, fill=False)

    def draw_solid_lines(
        self, lines: Iterable[Tuple[Any, Any]], properties: Any
    ) -> None:
        path = " ".join(self._polyline(line) for line in lines)
        if path:
            self._add(path, properties, fill=False)

    def draw_path(self, path: Any, properties: Any) -> None:
        if len(path):
            self._add(self._curves(path), properties, fill=False)

    def draw_filled_paths(self, paths: Iterable[Any], properties: Any) -> None:
        path = " ".join(self._curves(item) for item in paths if len(item))
        if path:
            self._add(path, properties, fill=True)

    def draw_filled_polygon(self, points: Any, properties: Any) -> None:
        path = self._polyline(points.vertices())
        if path:
            self._add(path, properties, fill=True)

    def draw_image(self, image_data: Any, properties: Any) -> None:
        """Do nothing: images are not drawn, only their frames."""

    def configure(self, config: Any) -> None:
        """Do nothing: the colors and weights arrive resolved."""

    def enter_entity(self, entity: Any, properties: Any) -> None:
        """Do nothing."""

    def exit_entity(self, entity: Any) -> None:
        """Do nothing."""

    def set_background(self, color: Any) -> None:
        """Do nothing: it is chosen in the configuration."""

    def clear(self) -> None:
        """Do nothing."""

    def finalize(self) -> None:
        """Do nothing."""


class _PdfPage(PathBackend):
    """Collects the drawing as PDF operators."""

    def __init__(self) -> None:
        self._commands: List[str] = ["1 J 1 j"]  # Round ends and joins

    def _add(self, path: str, properties: Any, fill: bool) -> None:
        color = properties.color
        rgb = " ".join(f"{int(color[i : i + 2], 16) / 255:.3g}" for i in (1, 3, 5))
        if fill:
            self._commands.append(f"{rgb} rg {path} f*")
        else:
            weight = max(properties.lineweight, 0.05) * _POINTS_PER_MM
            self._commands.append(f"{rgb} RG {weight:.2f} w {path} S")

    @staticmethod
    def _polyline(points: Iterable[Any]) -> str:
        return " ".join(
            f"{p.x:.2f} {p.y:.2f} {'l' if i else 'm'}" for i, p in enumerate(points)
        )

    @staticmethod
    def _curves(path: Any) -> str:
        if not len(path):
            return ""
        current = path.start
        parts = [f"{current.x:.2f} {current.y:.2f} m"]
        for command in path.commands():
            end = command.end
            if command.type == Command.LINE_TO:
                parts.append(f"{end.x:.2f} {end.y:.2f} l")
            elif command.type == Command.MOVE_TO:
                parts.append(f"{end.x:.2f} {end.y:.2f} m")
            else:
                if command.type == Command.CURVE3_TO:  # PDF only has cubic curves
                    first = current + (command.ctrl - current) * (2 / 3)
                    second = end + (command.ctrl - end) * (2 / 3)
                else:
                    first, second = command.ctrl1, command.ctrl2
                numbers = (first.x, first.y, second.x, second.y, end.x, end.y)
                parts.append(" ".join(f"{n:.2f}" for n in numbers) + " c")
            current = end
        return " ".join(parts)

    def document(self, width: float, height: float) -> bytes:
        """Return a PDF file with a single page, sized in points."""
        content = zlib.compress("\n".join(self._commands).encode("ascii"))
        page = (
            f"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << >> "
            f"/MediaBox [0 0 {width:.2f} {height:.2f}] >>"
        )
        header = f"<< /Length {len(content)} /Filter /FlateDecode >>\nstream\n"
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            page.encode("ascii"),
            header.encode("ascii") + content + b"\nendstream",
        ]
        output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for number, body in enumerate(objects, 1):
            offsets.append(len(output))
            output += b"%d 0 obj\n%s\nendobj\n" % (number, body)
        start = len(output)
        output += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        for offset in offsets:
            output += b"%010d 00000 n \n" % offset
        output += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
        output += b"startxref\n%d\n%%%%EOF\n" % start
        return bytes(output)
