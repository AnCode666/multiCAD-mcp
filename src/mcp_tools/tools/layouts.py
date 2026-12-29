"""
Layout tool.

Creates sheets to plot: paper, frame, title block and the drawing at a scale.
"""

import json
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from mcp_tools.decorators import cad_tool, get_current_adapter
from mcp_tools.helpers import parse_coordinate
from mcp_tools.inputs import OperationsInput
from mcp_tools.shorthand import LAYOUT_OP_FIELDS, parse_layout_ops_input

logger = logging.getLogger(__name__)

_TITLE_FIELDS = ("title", "author", "date", "sheet_number")


def _center(spec: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    value = spec.get("center")
    if not value:
        return None
    x, y = (value if isinstance(value, (list, tuple)) else parse_coordinate(value))[:2]
    return float(x), float(y)


def _rect(spec: Dict[str, Any]) -> Tuple[float, ...]:
    value = spec["rect"]
    parts = value if isinstance(value, (list, tuple)) else str(value).split(",")
    try:
        x, y, width, height = (float(part) for part in parts)
    except ValueError:
        raise ValueError("'rect' is 'x,y,width,height', by its center") from None
    return x, y, width, height


def _text_fields(spec: Dict[str, Any], *names: str) -> Dict[str, str]:
    return {name: str(spec[name]) for name in names if spec.get(name)}


def _list(spec: Dict[str, Any]) -> Dict[str, Any]:
    """List the layouts.

    Returns:
        Dict with keys: success (bool), layouts (list of name, active and model).
    """
    return {"success": True, "layouts": get_current_adapter().list_layouts()}


def _create(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Create a sheet.

    Args:
        spec: Operation spec with keys: name (str), paper, orientation, scale, title,
            author, date, sheet_number, center and unit (str, optional).

    Returns:
        Dict with keys: success (bool), detail (str), name, width, height, viewport,
        scale, center and warning (if the drawing does not fit).
    """
    name = str(spec["name"])
    title = _text_fields(spec, *_TITLE_FIELDS)
    if title:
        title = {"title": name.replace("_", " "), **title}
    paper, scale = str(spec.get("paper") or "A3"), str(spec.get("scale") or "1:50")
    created = get_current_adapter().create_layout(
        name,
        paper=paper,
        orientation=str(spec.get("orientation") or "landscape"),
        scale=scale,
        title=title or None,
        center=_center(spec),
        unit=spec.get("unit"),
    )
    detail = f"Created the {paper.upper()} sheet '{created['name']}' at {scale}"
    return {"success": True, "detail": detail, **created}


def _activate(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Go to a layout.

    Args:
        spec: Operation spec with keys: name (str).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    get_current_adapter().activate_layout(str(spec["name"]))
    return {"success": True, "detail": f"'{spec['name']}' is active"}


def _delete(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Delete a layout.

    Args:
        spec: Operation spec with keys: name (str).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    get_current_adapter().delete_layout(str(spec["name"]))
    return {"success": True, "detail": f"Deleted '{spec['name']}'"}


def _viewport(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Show the model in a rectangle of a layout.

    Args:
        spec: Operation spec with keys: name (str), rect (str), scale, center and unit
            (str, optional).

    Returns:
        Dict with keys: success (bool), viewport, scale, center and warning.
    """
    added = get_current_adapter().add_viewport(
        str(spec["name"]),
        _rect(spec),
        scale=str(spec.get("scale") or "1:50"),
        center=_center(spec),
        unit=spec.get("unit"),
    )
    return {"success": True, **added}


def _titleblock(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Draw the title block of a layout.

    Args:
        spec: Operation spec with keys: name and title (str), author, scale,
            sheet_number and date (str, optional).

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    fields = _text_fields(spec, *_TITLE_FIELDS, "scale")
    get_current_adapter().add_titleblock(str(spec["name"]), fields)
    return {"success": True, "detail": f"Drew the title block of '{spec['name']}'"}


LAYOUT_DISPATCH: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "list": _list,
    "create": _create,
    "activate": _activate,
    "delete": _delete,
    "viewport": _viewport,
    "titleblock": _titleblock,
}


def _run(spec: Any) -> Dict[str, Any]:
    action = str(spec.get("action", "")).lower() if isinstance(spec, dict) else ""
    handler = LAYOUT_DISPATCH.get(action)
    if handler is None:
        known = ", ".join(LAYOUT_DISPATCH)
        error = f"Unknown action '{action}'. Supported: {known}"
        return {"action": action, "success": False, "error": error}
    fields = LAYOUT_OP_FIELDS[action]
    missing = [name for name, required, _ in fields if required and not spec.get(name)]
    if missing:
        error = f"'{action}' requires: {', '.join(missing)}"
        return {"action": action, "success": False, "error": error}
    try:
        return {"action": action, **handler(spec)}
    except Exception as e:
        logger.error(f"Error in layout op ({action}): {e}")
        return {"action": action, "success": False, "error": str(e)}


def register_layout_tools(mcp):
    """Register the layout tool with FastMCP."""

    @cad_tool(mcp, "manage_layouts")
    def manage_layouts(
        operations: OperationsInput,
    ) -> str:
        """
        Create and manage layouts: sheets to plot, with the drawing at a scale.

        Args:
            operations: Operations in SHORTHAND format (one per line):

                create|name|paper|orientation|scale|title|author|date|sheet_number|center|unit
                                              → create|Plan_01|A3|landscape|1:50|GROUND FLOOR
                list                          → list
                activate|name                 → activate|Plan_01 (or activate|Model)
                delete|name                   → delete|Plan_01
                viewport|name|rect|scale|center|unit → viewport|Plan_01|80,200,100,70|1:20|5,3
                titleblock|name|title|author|scale|sheet_number|date
                                              → titleblock|Plan_01|GROUND FLOOR

                create draws a frame, the drawing at that scale and, if there is a title
                or an author, a title block. The new layout becomes the active one.
                "paper" = "A4", "A3" (default), "A2", "A1", "A0"
                "orientation" = "landscape" (default) or "portrait"
                "scale" = "1:50" by default. If the drawing does not fit, a "warning" says
                at which one it would.
                "center" = point of the model at the center (default: of the drawing)
                "unit" = unit of the model: "mm", "cm", "m", "in", "ft" (default: the one
                of the drawing). Use it if they do not match, for example if the drawing
                says millimetres but a wall is 5 units long.
                "rect" = "x,y,width,height" by its center, in millimetres from the lower
                left corner of the sheet

                To plot the active layout at its real scale, use manage_files:
                save|plan.pdf

                JSON format is also supported.

        Returns:
            JSON result with per-operation status
        """
        try:
            specs: List[Any] = parse_layout_ops_input(operations)
        except ValueError as e:
            error = {"success": False, "error": f"Invalid input: {e}"}
            return json.dumps({**error, "total": 0, "succeeded": 0, "results": []})
        results = [{"index": i, **_run(spec)} for i, spec in enumerate(specs)]
        summary = {
            "total": len(results),
            "succeeded": sum(1 for result in results if result["success"]),
            "results": results,
        }
        return json.dumps(summary, indent=2, ensure_ascii=False)
