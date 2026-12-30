"""
Unified file management tool.

Replaces 5 individual tools with 1 using a simple shorthand format
for ~85% token reduction.

SHORTHAND FORMAT (one per line):
    save|path_or_filename|format|paper  → save|/path/to/file.dwg
    save|filename                 → save|backup.dwg
    open|path                     → open|C:/drawings/plan.dwg
    new                           → new
    close|save_changes            → close|true
    list                          → list
    switch|drawing_name           → switch|floor_plan.dwg
"""

import logging
from pathlib import Path
from typing import Any, Dict, Optional

from multicad_mcp.mcp_tools.confirm import Risks
from multicad_mcp.mcp_tools.decorators import cad_tool, get_current_adapter
from multicad_mcp.mcp_tools.inputs import OperationsInput
from multicad_mcp.mcp_tools.operations import Dispatch, run_operations
from multicad_mcp.mcp_tools.shorthand import parse_file_ops_input

logger = logging.getLogger(__name__)


# ========== Action Handlers ==========


def _warning() -> Dict[str, str]:
    """Return what was lost in the conversion of a DWG without a CAD, if anything."""
    warning = getattr(get_current_adapter(), "warning", "")
    return {"warning": warning} if warning else {}


def _save(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Save the current drawing to a file.

    Args:
        spec: Operation spec with keys: filepath (str, optional), filename (str, optional),
            format (str, optional): 'dwg', 'dxf' or 'pdf'. By default, the extension of
            the file, or the usual one of the CAD. paper (str, optional): 'A4' to 'A0', for PDF.
            overwrite (bool, optional): replace another drawing.
            Without filepath and filename, the drawing is saved in its own file.

    Returns:
        Dict with keys: success (bool), detail (str), path (str, file actually written).
    """
    filepath = spec.get("filepath", "")
    filename = spec.get("filename", "")
    extension = Path(filepath or filename).suffix.lower().lstrip(".")
    adapter = get_current_adapter()
    known = extension in ("dwg", "dxf", "pdf")
    has_name = bool(filepath or filename)
    usual = (extension if known else adapter.default_format) if has_name else ""
    fmt = spec.get("format") or usual
    original = adapter._get_document("save").FullName

    saved_path = adapter.save_drawing(
        filepath=filepath,
        filename=filename,
        format=fmt,
        paper=spec.get("paper") or "",
        overwrite=bool(spec.get("overwrite", False)),
    )

    if saved_path:
        detail = "Drawing saved"
        requested_dir = Path(filepath).expanduser().resolve().parent
        if filepath and requested_dir != Path(saved_path).resolve().parent:
            detail = (
                "Drawing saved in the configured output directory, not in the "
                "requested location. To save elsewhere, set "
                "output.allow_arbitrary_paths to true in config.json and use an "
                "absolute path"
            )
        moved = original and Path(original) != Path(saved_path)
        if moved and Path(saved_path).suffix.lower() != ".pdf":
            detail += (
                f". The open drawing is now {saved_path}: "
                f"{original} stays as it was last saved"
            )
        return {"success": True, "detail": detail, "path": saved_path, **_warning()}

    return {"success": False, "detail": "Failed to save drawing"}


def _is_drawing(path: Path) -> bool:
    """Look at the start of the file: AutoCAD hangs with a DXF that is something else."""
    with path.open("rb") as file:
        start = file.read(1024)
    if path.suffix.lower() == ".dwg":
        return start.startswith(b"AC")
    return start.startswith(b"AutoCAD Binary DXF") or b"SECTION" in start


def _open(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Open a DWG or DXF file and make it the active drawing.

    Args:
        spec: Operation spec with keys: filepath (str).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    path = Path(str(spec["filepath"])).expanduser().resolve()
    if path.suffix.lower() not in (".dwg", ".dxf"):
        return {"success": False, "error": "Only DWG and DXF files can be opened"}
    if not path.is_file():
        return {"success": False, "error": f"There is no file {path}"}
    if not _is_drawing(path):
        return {"success": False, "error": f"{path} is not a valid drawing"}
    if get_current_adapter().open_drawing(str(path)):
        return {"success": True, "detail": f"Opened {path}", **_warning()}
    return {"success": False, "error": f"The CAD could not open {path}"}


def _new(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Create a new drawing.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    success = get_current_adapter().new_drawing()
    return {
        "success": success,
        "detail": "New drawing created" if success else "Failed to create drawing",
    }


def _close(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Close the current drawing.

    Args:
        spec: Operation spec with keys: save_changes (bool, optional). Without it, it is
            an error to have unsaved changes.

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    save_changes = spec.get("save_changes")
    adapter = get_current_adapter()
    success = adapter.close_drawing(save_changes=save_changes)

    if success:
        action = "saved and closed" if save_changes else "closed"
        open_drawings = adapter.get_open_drawings()
        detail = f"Drawing {action}"
        if open_drawings:
            detail += f". Switched to: {open_drawings[0]}"
        else:
            detail += ". No other drawings open"
        return {"success": True, "detail": detail}

    return {"success": False, "detail": "Failed to close drawing"}


def _list(spec: Dict[str, Any]) -> Dict[str, Any]:
    """List all open drawings.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), count (int), drawings (list), detail (str, if none open).
    """
    drawings = get_current_adapter().get_open_drawings()
    if not drawings:
        return {
            "success": True,
            "count": 0,
            "drawings": [],
            "detail": "No drawings open",
        }
    return {"success": True, "count": len(drawings), "drawings": drawings}


def _switch(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Switch the active drawing.

    Args:
        spec: Operation spec with keys: drawing_name (str).

    Returns:
        Dict with keys: success (bool), detail (str), available (list, if not found).
    """
    drawing_name = spec["drawing_name"]
    adapter = get_current_adapter()
    success = adapter.switch_drawing(drawing_name)

    if success:
        return {"success": True, "detail": f"Switched to: {drawing_name}"}

    available = adapter.get_open_drawings()
    return {
        "success": False,
        "detail": f"Drawing '{drawing_name}' not found",
        "available": available if available else [],
    }


# Dispatch table: action -> (handler, required_fields)
FILE_DISPATCH: Dispatch = {
    "save": (_save, []),
    "open": (_open, ["filepath"]),
    "new": (_new, []),
    "close": (_close, []),
    "list": (_list, []),
    "switch": (_switch, ["drawing_name"]),
}


def _save_risk(spec: Dict[str, Any]) -> Optional[str]:
    if not spec.get("overwrite"):
        return None
    name = spec.get("filepath") or spec.get("filename") or "with its name"
    return f"save the drawing, replacing the file {name!r} if there is one"


def _close_risk(spec: Dict[str, Any]) -> Optional[str]:
    save_changes = spec.get("save_changes")
    if save_changes is None or save_changes:
        return None  # Without an answer, it is an error to have unsaved changes
    return "close the active drawing and lose its unsaved changes"


# What the user has to confirm
FILE_RISKS: Risks = {"save": _save_risk, "close": _close_risk}


# ========== Tool Registration ==========


def register_file_tools(mcp):
    """Register unified file management tool with FastMCP."""

    @cad_tool(
        mcp,
        "manage_files",
        destructive=True,
        confirm=(parse_file_ops_input, FILE_RISKS),
    )
    def manage_files(
        operations: OperationsInput,
    ) -> str:
        """
        Manage drawing files with one or more operations in a single call.

        Args:
            operations: Operations in SHORTHAND format (one per line):

                save                          → save (in its own file)
                save|path_or_filename|format|paper|overwrite → save|plan.pdf|pdf|A1
                open|path                     → open|C:/drawings/plan.dwg
                new                           → new
                close|save_changes            → close|true
                list                          → list
                switch|drawing_name           → switch|floor_plan.dwg

                "format" = "dwg", "dxf", "pdf" (default: the extension, or "dwg".
                Without a CAD application, "dxf")
                "warning" in the answer = what a DWG lost without a CAD: tell the user
                "paper" = "A4", "A3", "A2", "A1", "A0", only for PDF: the drawing is scaled
                to fit it. Without it, an active layout is plotted on its own sheet at its
                real scale, and the model is fitted to A3.
                "overwrite" = true to replace another drawing. Without it, that is an error
                "save_changes" = true to save, false to discard the changes. Without it,
                closing a drawing with unsaved changes is an error

                Example:
                    save|backup.dwg
                    new
                    switch|floor_plan.dwg

                JSON format also supported for backwards compatibility.



        Returns:
            JSON result with per-operation status
        """
        return run_operations(operations, parse_file_ops_input, FILE_DISPATCH)
