"""
Constants and configuration for multiCAD-MCP server.

Centralized storage for colors, selection set names, timing, and other constants.
"""

# ========== AutoCAD Color Index (ACI) ==========

COLOR_MAP = {
    "black": 0,
    "red": 1,
    "yellow": 2,
    "green": 3,
    "cyan": 4,
    "blue": 5,
    "magenta": 6,
    "white": 7,
    "gray": 8,
    "light_gray": 252,
    "dark_gray": 251,
    "orange": 30,
    "bylayer": 256,  # Special value for entities to inherit layer color
}


def color_index(color: str | int) -> int:
    """Return the ACI number (0-256) of a color, given by its name or its number.

    Raises:
        ValueError: If there is no such color.
    """
    if isinstance(color, str):
        name = color.strip().lower().replace(" ", "_")
        if name in COLOR_MAP:
            return COLOR_MAP[name]
        if not name.isdecimal():
            known = ", ".join(sorted(COLOR_MAP))
            raise ValueError(
                f"Invalid color name '{color}'. Valid colors: {known}, or 0-256"
            )
        color = int(name)
    if not 0 <= color <= 256:
        raise ValueError(f"ACI color index must be 0-256, got {color}")
    return color


_COLOR_NAMES = {number: name for name, number in COLOR_MAP.items()}


def color_name(color: int) -> str:
    """Return the name of an ACI color, or its number if it has none."""
    return "ByLayer" if color == AC_BY_LAYER else _COLOR_NAMES.get(color, str(color))


# Special color constants
AC_BY_BLOCK = 0  # Color ByBlock
AC_BY_LAYER = 256  # Color ByLayer (for entities only)

# ========== Selection Set Names ==========

SS_TEXT_SEARCH = "_text_search_ss"
SS_AREA = "_area_ss"
SS_INSPECTION = "_inspection_ss"
SS_DXF_COPY = "_dxf_copy_ss"

# ========== AutoCAD Window Classes ==========

AUTOCAD_WINDOW_CLASSES = [
    "AutoCAD Main Window",
    "ACAD:Main",
    "AutoCADMainFrame",
    "AfxMDIFrame",  # AutoCAD 2023/2027 MFC 主窗口类 (如 AfxMDIFrame140u)
]

# ========== Selection Set Modes ==========

SELECTION_SET_ALL = 5  # acSelectionSetAll

# ========== DXF Filter Codes ==========

DXF_LAYER = 8
DXF_COLOR = 62

# ========== Timing Constants (milliseconds) ==========

CLICK_DELAY = 50
CLICK_HOLD_DELAY = 20
COMMAND_EXECUTE_DELAY = 100
EXPORT_WRITE_DELAY = 1500
COM_INIT_TIMEOUT = 20000

# ========== CAD Window Search Terms ==========

CAD_WINDOW_SEARCH_TERMS = {
    "autocad": "Autodesk AutoCAD",
    "zwcad": "ZWCAD",
    "gcad": "GstarCAD",
    "bricscad": "BricsCAD",
}
