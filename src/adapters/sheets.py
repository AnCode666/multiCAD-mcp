"""
Design of the sheets of the layouts: frame, title block and room for the drawing.

Everything is in millimetres from the lower left corner of the sheet, not from the origin
of the layout, which is the corner of the area that the plotter can print.
"""

import math
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

Vertex = Tuple[float, float]
Box = Tuple[float, float, float, float]  # Left, bottom, right, top

PAPER_MM = {  # Landscape
    "A4": (297.0, 210.0),
    "A3": (420.0, 297.0),
    "A2": (594.0, 420.0),
    "A1": (841.0, 594.0),
    "A0": (1189.0, 841.0),
}
UNIT_METRES = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "ft": 0.3048}
SHEET_LAYER = "SHEET"
VIEWPORT_LAYER = (
    "VIEWPORTS"  # It is not plotted: the frame of the viewport is not drawn
)
SCALE_LABEL = "ESCALA:"

_FRAME = 10.0
_GAP = 5.0
_TITLE_WIDTH, _TITLE_HEIGHT = 160.0, 42.0
_FORBIDDEN = set('<>/\\":;?*|,=`')
_SCALES = (1, 2, 5, 10, 20, 25, 50, 75, 100, 200, 250, 500, 1000, 2000, 5000, 10000)


class Rect(NamedTuple):
    """A rectangle by its center, as a viewport."""

    x: float
    y: float
    width: float
    height: float


class Sheet(NamedTuple):
    """The size of a sheet, and where its corner is in the coordinates of the layout."""

    width: float
    height: float
    left: float = 0.0
    bottom: float = 0.0

    def place(self, x: float, y: float) -> Vertex:
        """Return a point of the sheet in the coordinates of the layout."""
        return self.left + x, self.bottom + y


class Text(NamedTuple):
    text: str
    x: float
    y: float
    height: float


class Drawing(NamedTuple):
    """Lines (closed if they have more than two points) and texts."""

    lines: List[List[Vertex]]
    texts: List[Text]


def placed_sheet(
    size: Sequence[float],
    margins: Sequence[float],
    rotation: int = 0,
    offset: Sequence[float] = (0.0, 0.0),
) -> Sheet:
    """Return the sheet of a page setup.

    Args:
        size: Width and height of the paper, before it is rotated.
        margins: Left, bottom, right and top that the plotter cannot print.
        rotation: Quarters of a turn, counterclockwise.
        offset: Displacement of the origin.
    """
    left, bottom, right, top = margins
    corners = ((left, bottom), (bottom, right), (right, top), (top, left))
    x, y = corners[rotation]
    width, height = (size[1], size[0]) if rotation % 2 else (size[0], size[1])
    return Sheet(width, height, -x - offset[0], -y - offset[1])


def paper_name(sheet: Sheet) -> Optional[str]:
    """Return the name of the paper with this size, if it has one."""
    size = sorted((sheet.width, sheet.height), reverse=True)
    for name, paper in PAPER_MM.items():
        if max(abs(a - b) for a, b in zip(size, paper)) <= 1:
            return name
    return None


def paper_size(paper: str, orientation: str) -> Vertex:
    """Return the width and height of a paper.

    Raises:
        ValueError: If the paper or the orientation are unknown.
    """
    if paper.upper() not in PAPER_MM:
        raise ValueError(f"unknown paper '{paper}'. Use: {', '.join(PAPER_MM)}")
    if orientation.lower() not in ("landscape", "portrait"):
        raise ValueError(f"unknown orientation '{orientation}'. Use landscape/portrait")
    width, height = PAPER_MM[paper.upper()]
    return (width, height) if orientation.lower() == "landscape" else (height, width)


def check_name(name: str, existing: Sequence[str]) -> str:
    """Return a name for a new layout, without spaces around it.

    Raises:
        ValueError: If a CAD would not accept it, or it exists.
    """
    name = name.strip()
    if not name or len(name) > 255 or _FORBIDDEN & set(name):
        raise ValueError(f"'{name}' is not a valid name")
    if name.lower() in (other.lower() for other in existing):
        raise ValueError(f"the layout '{name}' already exists")
    return name


def paper_per_unit(scale: str, metres: Optional[float], unit: Optional[str]) -> float:
    """Return the millimetres on paper of a unit of the model.

    Args:
        scale: Such as "1:50".
        metres: Length of the unit of the drawing, if it is known.
        unit: Unit of the model, if it is not the one of the drawing.

    Raises:
        ValueError: If the scale is not valid or the unit is unknown.
    """
    try:
        paper, model = (float(part) for part in scale.split(":"))
        if not (0 < paper < math.inf and 0 < model < math.inf):
            raise ValueError
    except ValueError:
        raise ValueError(f"'{scale}' is not a scale such as 1:50") from None
    if unit:
        metres = UNIT_METRES.get(unit.lower())
        if metres is None:
            raise ValueError(f"unknown unit '{unit}'. Use: {', '.join(UNIT_METRES)}")
    if not metres:
        raise ValueError("the drawing has no units. Say the 'unit' of the model")
    return metres * 1000 * paper / model


def viewport_room(sheet: Sheet, has_title: bool) -> Rect:
    """Return the room for the drawing: inside of the frame and above the title block."""
    side = _FRAME + _GAP
    bottom = side + (_TITLE_HEIGHT if has_title else 0.0)
    height = sheet.height - side - bottom
    return Rect(sheet.width / 2, bottom + height / 2, sheet.width - 2 * side, height)


def check_inside(sheet: Sheet, room: Rect) -> Rect:
    """Raise ValueError if a viewport is not on the sheet."""
    x, y, width, height = room
    if not (width > 0 and height > 0):
        raise ValueError("the width and height of the viewport must be positive")
    if (
        min(x - width / 2, y - height / 2) < -1e-6
        or x + width / 2 > sheet.width + 1e-6
        or y + height / 2 > sheet.height + 1e-6
    ):
        size = f"{sheet.width:g} x {sheet.height:g} mm"
        raise ValueError(f"the viewport is not inside of the sheet, of {size}")
    return room


def fitting_warning(room: Rect, model: Box, factor: float) -> Optional[str]:
    """Return a warning if the whole model does not fit in a viewport.

    Args:
        room: Viewport.
        model: What the model occupies.
        factor: Millimetres on paper of a unit of the model.
    """
    width, height = (model[2] - model[0]) * factor, (model[3] - model[1]) * factor
    excess = max(width / room.width, height / room.height)
    if excess <= 1 + 1e-9:
        return None
    return (
        f"The drawing does not fit: at this scale it needs {width:.0f} x {height:.0f} mm "
        f"and there are {room.width:.0f} x {room.height:.0f} mm"
    )


def fitting_scale(room: Rect, model: Box, metres_per_unit: float) -> str:
    """Return the first usual scale at which the whole model fits in a viewport."""
    size = metres_per_unit * 1000
    needed = max(
        (model[2] - model[0]) * size / room.width,
        (model[3] - model[1]) * size / room.height,
    )
    usual = (scale for scale in _SCALES if scale >= needed * (1 - 1e-9))
    return f"1:{next(usual, math.ceil(needed))}"


def frame(sheet: Sheet) -> Drawing:
    """Return the frame of a sheet."""
    right, top = sheet.width - _FRAME, sheet.height - _FRAME
    corners = [(_FRAME, _FRAME), (right, _FRAME), (right, top), (_FRAME, top)]
    return Drawing([corners], [])


def title_block(sheet: Sheet, fields: Dict[str, str]) -> Drawing:
    """Return the title block, in the lower right corner of the frame.

    Designed by Jose Manuel Caamaño (pull request #19).

    Args:
        sheet: Sheet to draw on.
        fields: ``title``, ``author``, ``date``, ``scale`` and ``sheet_number``.

    Raises:
        ValueError: If the sheet is too small.
    """
    x, y = sheet.width - _FRAME - _TITLE_WIDTH, _FRAME
    if x < _FRAME or sheet.height < _TITLE_HEIGHT + 2 * _FRAME:
        raise ValueError("the sheet is too small for the title block")
    right, top, middle = x + _TITLE_WIDTH, y + _TITLE_HEIGHT, x + 95
    lines: List[List[Vertex]] = [
        [(x, y), (right, y), (right, top), (x, top)],
        [(x, y + 24), (right, y + 24)],
        [(x, y + 12), (right, y + 12)],
        [(middle, y), (middle, y + 24)],
    ]
    values = {key: " ".join(str(value).split()) for key, value in fields.items()}

    def text(label: str, field: str, tx: float, ty: float, size: float, room: float):
        content = f"{label} {values.get(field, '')}".strip()
        # No letter of the usual fonts is wider than high, so it always fits
        return Text(content, tx, ty, min(size, room / max(len(content), 1)))

    texts = [
        text("AUTOR:", "author", x + 4, y + 16, 2.2, 87),
        text("FECHA:", "date", middle + 4, y + 16, 2.2, 57),
        text(SCALE_LABEL, "scale", x + 4, y + 4.5, 2.2, 87),
        text("PLANO:", "sheet_number", middle + 4, y + 4.5, 2.2, 57),
    ]
    if values.get("title"):
        title = text("", "title", x + 4, y + 30, 3.5, 152)
        texts.insert(0, title._replace(text=title.text.upper()))
    return Drawing(lines, texts)
