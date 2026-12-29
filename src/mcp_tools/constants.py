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

# Special color constants
AC_BY_BLOCK = 0  # Color ByBlock
AC_BY_LAYER = 256  # Color ByLayer (for entities only)

# ========== Selection Set Names ==========

SS_COLOR_SELECT = "_color_select_ss"
SS_LAYER_SELECT = "_layer_select_ss"
SS_TYPE_SELECT = "_type_select_ss"
SS_COPY = "_copy_ss"
SS_SELECTION_GET = "_selection_get"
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

SELECTION_SET_IMPLIED = 3  # acSelectionSetImplied
SELECTION_SET_ALL = 5  # acSelectionSetAll

# ========== DXF Filter Codes ==========

DXF_LAYER = 8
DXF_COLOR = 62

# ========== Timing Constants (milliseconds) ==========

CLIPBOARD_DELAY = 300
CLIPBOARD_STABILITY_DELAY = 500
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
