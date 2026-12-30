"""
Unified session management tool.

Replaces 7 individual tools with 1:
- manage_session: connect_cad, disconnect_cad, list_supported_cads,
                  get_connection_status, zoom_extents, undo, redo (7→1)
                  plus zoom_window, zoom_center, set_view_preset, set_visual_style

Covers all non-content operations: connection lifecycle, view, and history.
"""

import base64
import io
import json
import logging
import webbrowser
from pathlib import Path
from typing import Any, Dict, List

from fastmcp.tools import ToolResult
from mcp.types import ImageContent, TextContent
from PIL import Image

from multicad_mcp.adapters.adapter_manager import (
    WITHOUT_CAD,
    cad_call,
    cad_options,
    choose_cad,
    get_active_cad_type,
    get_adapter,
    get_cad_instances,
    shutdown_all,
)
from multicad_mcp.core import get_config, get_supported_cads
from multicad_mcp.mcp_tools.decorators import annotations
from multicad_mcp.mcp_tools.helpers import parse_coordinate
from multicad_mcp.mcp_tools.inputs import OperationsInput
from multicad_mcp.mcp_tools.operations import Dispatch, Results, run_operations
from multicad_mcp.mcp_tools.shorthand import parse_session_input

logger = logging.getLogger(__name__)

_MAX_IMAGE_SIDE = 1568  # Models shrink the larger ones


def _refresh_cache_safe(reconnect: bool = True) -> None:
    """Refresh dashboard cache, ignoring errors if dashboard not loaded."""
    try:
        from multicad_mcp.web.api import refresh_dashboard_cache

        refresh_dashboard_cache(reconnect)
    except Exception as e:
        logger.debug(f"Dashboard cache refresh skipped: {e}")


def _active_adapter() -> Any:
    """Return the CAD adapter, on the drawing that is active in the CAD."""
    adapter = get_adapter()
    adapter.check_document_change()
    return adapter


def _images(results: Results) -> List[ImageContent]:
    """Return the pictures that the operations took, for the model to see them."""
    images = []
    for result in results:
        path = Path(str(result.get("path", "")))
        if not result["success"] or path.suffix != ".png":
            continue
        data = io.BytesIO()
        with Image.open(path) as picture:
            picture.thumbnail((_MAX_IMAGE_SIDE, _MAX_IMAGE_SIDE))
            picture.save(data, "PNG")
        encoded = base64.b64encode(data.getvalue()).decode()
        images.append(ImageContent(type="image", data=encoded, mime_type="image/png"))
    return images


# ========== Action Handlers ==========


def _connect(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Connect to the CAD that is open, or to the one that is said, opening it.

    Args:
        spec: Operation spec with keys: cad (str, optional), "dxf" to work without one.

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    try:
        if spec.get("cad"):
            choose_cad(str(spec["cad"]))
        else:
            get_adapter()
        cad_type = get_active_cad_type()
        logger.info(f"Connected to {cad_type}")
        _refresh_cache_safe()
        return {"success": True, "detail": f"Connected to {cad_type}"}
    except Exception as e:
        return {"success": False, "detail": str(e)}


def _disconnect(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Disconnect from the active CAD application.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    try:
        shutdown_all()
        _refresh_cache_safe(reconnect=False)
        return {"success": True, "detail": "Disconnected."}
    except Exception as e:
        logger.error(f"Disconnection error: {e}")
        return {"success": False, "detail": f"Error disconnecting: {e}"}


def _status(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return the current connection status for all CAD instances.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), status (dict mapping cad type to status string).
    """
    instances = get_cad_instances()
    if instances:
        return {"success": True, "status": {k: "connected" for k in instances.keys()}}
    return {"success": True, "status": {"all": "disconnected"}}


def _list_supported(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return the list of supported CAD application types.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), supported (list).
    """
    supported = get_supported_cads()
    return {"success": True, "supported": [*supported, WITHOUT_CAD]}


def _zoom_extents(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Zoom the view to show all entities in the drawing.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    adapter = _active_adapter()
    success = adapter.zoom_extents()
    return {
        "success": success,
        "detail": "Zoomed to extents" if success else "Failed to zoom",
    }


def _zoom_window(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Zoom to the rectangle between two corners."""
    corner1 = parse_coordinate(str(spec["corner1"]))
    corner2 = parse_coordinate(str(spec["corner2"]))
    _active_adapter().zoom_window(corner1, corner2)
    return {"success": True, "detail": f"Zoomed to window {corner1} - {corner2}"}


def _zoom_center(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Center the view on a point, optionally with a given view height."""
    center = parse_coordinate(str(spec["center"]))
    height = spec.get("height")
    _active_adapter().zoom_center(center, None if height is None else float(height))
    return {"success": True, "detail": f"Centered view on {center}"}


def _set_view_preset(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Look at the model from a standard direction."""
    preset = str(spec["preset"])
    _active_adapter().set_view_preset(preset)
    return {"success": True, "detail": f"View set to '{preset}'"}


def _set_visual_style(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Request a visual style."""
    style = str(spec["style"])
    _active_adapter().set_visual_style(style)
    return {
        "success": True,
        "detail": f"Visual style '{style}' requested (the CAD does not confirm it)",
    }


def _undo(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Undo one or more recent actions.

    Args:
        spec: Operation spec with keys: count (int, optional, default 1).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    adapter = _active_adapter()
    count = spec.get("count", 1)
    success = adapter.undo(count=count)
    if success:
        detail = "Action undone" if count == 1 else f"{count} actions undone"
    else:
        detail = "Failed to undo"
    return {"success": success, "detail": detail}


def _redo(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Redo one or more previously undone actions.

    Args:
        spec: Operation spec with keys: count (int, optional, default 1).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    adapter = _active_adapter()
    count = spec.get("count", 1)
    success = adapter.redo(count=count)
    if success:
        detail = "Action redone" if count == 1 else f"{count} actions redone"
    else:
        detail = "Failed to redo"
    return {"success": success, "detail": detail}


def _screenshot(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Capture window screenshot including UI chrome."""
    adapter = _active_adapter()
    try:
        result = adapter.get_screenshot()
        return {
            "success": True,
            "detail": f"Screenshot saved to {result['path']}",
            "path": result["path"],
        }
    except Exception as e:
        return {"success": False, "detail": str(e)}


def _export_view(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Export view using internal rendering (no UI, works when obscured)."""
    adapter = _active_adapter()
    try:
        result = adapter.export_view()
        return {
            "success": True,
            "detail": f"View exported to {result['path']}",
            "path": result["path"],
        }
    except Exception as e:
        return {"success": False, "detail": str(e)}


def _check_running(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Say what can be used on this computer, without opening or connecting anything."""
    options = cad_options()
    running = [item["cad"] for item in options if item["state"].startswith("open")]
    return {
        "success": True,
        "any_running": bool(running),
        "running_cad_types": running,
        "in_use": get_active_cad_type(),
        "options": options,
    }


def _install_cadcraft(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Install or update what reads and writes DWG files without a CAD."""
    from multicad_mcp.adapters.dxf.dwg import install

    return {"success": True, "detail": f"CADCraft {install()} is ready. Try again"}


def _open_dashboard(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Open the web dashboard in the default browser."""
    # import webbrowser

    config = get_config()
    host = spec.get("host", config.dashboard.host)
    port = spec.get("port", config.dashboard.port)
    url = f"http://{host}:{port}"
    try:
        webbrowser.open(url)
        return {"success": True, "detail": f"Dashboard opened at {url}"}
    except Exception as e:
        return {"success": False, "detail": f"Failed to open dashboard: {e}"}


_MAX_LAYERS = 100


def _summary(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Describe the drawing: units, size and entities by type and layer.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), name (str), units (str), space (str), min, max
        and size (lists, if it is not empty), size_m (list, if the units are known),
        entities (int), types (dict), layers (dict, those with most entities first),
        empty_layers (int) and layers_not_listed (int, if any).
    """
    found = _active_adapter().get_drawing_summary()
    result: Dict[str, Any] = {
        "success": True,
        "name": found["name"],
        "units": found["units"] or "not set in the drawing",
        "space": found["space"],
    }
    if found["extents"]:
        low, high = found["extents"]
        size = [b - a for a, b in zip(low, high)]
        result["min"] = [round(value, 4) for value in low]
        result["max"] = [round(value, 4) for value in high]
        result["size"] = [round(value, 4) for value in size]
        if found["metres"]:
            result["size_m"] = [round(value * found["metres"], 4) for value in size]
    used = [item for item in found["layers"].items() if item[1]]
    used.sort(key=lambda item: -item[1])
    result["entities"] = found["entities"]
    result["types"] = found["types"]
    result["layers"] = dict(used[:_MAX_LAYERS])
    if len(used) > _MAX_LAYERS:
        result["layers_not_listed"] = len(used) - _MAX_LAYERS
    result["empty_layers"] = len(found["layers"]) - len(used)
    return result


# Dispatch table: action -> (handler, required_fields)
SESSION_DISPATCH: Dispatch = {
    "connect": (_connect, []),
    "disconnect": (_disconnect, []),
    "status": (_status, []),
    "summary": (_summary, []),
    "list_supported": (_list_supported, []),
    "check_running": (_check_running, []),
    "zoom_extents": (_zoom_extents, []),
    "zoom_window": (_zoom_window, ["corner1", "corner2"]),
    "zoom_center": (_zoom_center, ["center"]),
    "set_view_preset": (_set_view_preset, ["preset"]),
    "set_visual_style": (_set_visual_style, ["style"]),
    "undo": (_undo, []),
    "redo": (_redo, []),
    "screenshot": (_screenshot, []),
    "export_view": (_export_view, []),
    "install_cadcraft": (_install_cadcraft, []),
    "open_dashboard": (_open_dashboard, []),
}


# ========== Tool Registration ==========


def register_session_tools(mcp):
    """Register unified session management tool with FastMCP."""

    @mcp.tool(annotations=annotations())
    @cad_call()
    def manage_session(
        operations: OperationsInput,
    ) -> Any:
        """
        Manage CAD session: connection, view, and history operations.

        Args:
            operations: One operation per line in shorthand (action|field|field),
                        or a JSON array of objects with an "action" field.

                Supported actions and their fields:

                Connection:
                - connect:        [cad] — autocad, bricscad, zwcad, gcad: use that program,
                                  and open it if needed. "dxf": work on DXF and DWG files
                                  without any program. Without "cad", the one that is open.
                                  Use the one that the user says. If nobody said it and
                                  there is a doubt, look at check_running and propose
                - disconnect:     (no fields) — disconnects from CAD
                - status:         (no fields) — shows connection status
                - summary:        (no fields) — describes the drawing: units, size and
                                  entities by type and layer. Use it first to get oriented
                - list_supported: (no fields) — lists available CAD applications
                - check_running:  (no fields) — what this computer has: which CAD is open or
                                  installed, and if DWG files can be used without one
                - install_cadcraft: (no fields) — download or update what DWG files need
                                  without a CAD. Only when an answer says that it is
                                  missing or old, and the user accepts

                View:
                - zoom_extents:   (no fields) — zoom to show all entities (short: ze)
                - zoom_window:    corner1, corner2 — zoom to a rectangle (short: zw)
                - zoom_center:    center, [height] — center on a point; height is the
                                  view height in drawing units (short: zc)
                - set_view_preset: preset — top, bottom, front, back, left, right,
                                  sw_iso, se_iso, ne_iso, nw_iso (short: view, preset)
                - set_visual_style: style — 2d, wireframe, hidden, realistic,
                                  conceptual, shaded, xray (short: style)
                - screenshot:     (no fields) — capture window screenshot (includes UI chrome)
                - export_view:    (no fields) — export view using internal rendering (pure drawing, works when window is obscured)

                History:
                - undo:           [count] (default count: 1)
                - redo:           [count] (default count: 1)

                Dashboard:
                - open_dashboard: [host, port] — open the web dashboard of this server in the browser. It finds its address: say host or port only if the user does

                Shorthand example:
                connect|bricscad
                zw|0,0|100,50
                zc|50,25|30
                view|sw_iso
                style|conceptual
                undo|3

                JSON example:
                [
                    {"action": "connect"},
                    {"action": "zoom_extents"},
                    {"action": "undo", "count": 3}
                ]

                Operations execute sequentially.

        Returns:
            JSON result with per-operation status
        """
        answer = run_operations(operations, parse_session_input, SESSION_DISPATCH)
        images = _images(json.loads(answer)["results"])
        if not images:
            return answer
        return ToolResult(content=[TextContent(type="text", text=answer), *images])
