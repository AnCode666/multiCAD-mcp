"""
Unified layer management tool.

Single manage_layers tool replaces all 9 legacy layer tools with
a simple shorthand format for ~85% token reduction.

SHORTHAND FORMAT (one per line):
    create|name|color|lineweight  → create|walls|red|50
    delete|name                   → delete|temp
    rename|old|new                → rename|Layer1|furniture
    on|names(,sep)                → on|walls,doors
    off|names(,sep)               → off|Defpoints
    set_color|name|color          → set_color|0|white
    list                          → list
    info                          → info
    purge                         → purge
    template|name                 → template|aeco
"""

import logging
from typing import Any, Dict, List

from multicad_mcp.core.models import CreateLayerRequest
from multicad_mcp.mcp_tools.decorators import cad_tool, get_current_adapter
from multicad_mcp.mcp_tools.inputs import OperationsInput
from multicad_mcp.mcp_tools.layer_templates import (
    LAYER_TEMPLATE_ALIASES,
    LAYER_TEMPLATES,
)
from multicad_mcp.mcp_tools.operations import Dispatch, run_operations
from multicad_mcp.mcp_tools.shorthand import parse_layer_ops_input

logger = logging.getLogger(__name__)


# ========== Action Handlers ==========


def _parse_layer_names(raw: Any) -> List[str]:
    """Parse layer names from string array or object array formats."""
    if not isinstance(raw, list):
        raw = [raw]
    names = []
    for item in raw:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            name = item.get("name")
            if name is not None:
                names.append(str(name))
        else:
            names.append(str(item))
    return names


def _create(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Create a new layer with the given name, color, and lineweight.

    Args:
        spec: Operation spec with keys: name (str), color (str, optional), lineweight (int, optional).

    Returns:
        Dict with keys: name (str), success (bool).
    """
    validated = CreateLayerRequest(
        name=spec["name"],
        color=spec.get("color", "white"),
        lineweight=spec.get("lineweight", 25),
    )
    success = get_current_adapter().create_layer(
        validated.name, validated.color, validated.lineweight
    )
    return {"name": spec["name"], "success": success}


def _rename(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Rename an existing layer.

    Args:
        spec: Operation spec with keys: old_name (str), new_name (str).

    Returns:
        Dict with keys: old_name (str), new_name (str), success (bool).
    """
    old_name = spec["old_name"]
    new_name = spec["new_name"]
    success = get_current_adapter().rename_layer(old_name, new_name)
    return {"old_name": old_name, "new_name": new_name, "success": success}


def _delete(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Delete a layer by name.

    Args:
        spec: Operation spec with keys: name (str).

    Returns:
        Dict with keys: name (str), success (bool).
    """
    name = spec["name"]
    success = get_current_adapter().delete_layer(name)
    return {"name": name, "success": success}


def _turn_on(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Turn on (make visible) one or more layers.

    Args:
        spec: Operation spec with keys: names (str or list).

    Returns:
        Dict with keys: success (bool), count (int), layers (list).
    """
    names = _parse_layer_names(spec["names"])
    results = []
    for name in names:
        success = get_current_adapter().turn_layer_on(name)
        results.append({"name": name, "success": success})
    ok = sum(1 for r in results if r["success"])
    return {"success": ok == len(names), "count": ok, "layers": results}


def _turn_off(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Turn off (hide) one or more layers.

    Args:
        spec: Operation spec with keys: names (str or list).

    Returns:
        Dict with keys: success (bool), count (int), layers (list).
    """
    names = _parse_layer_names(spec["names"])
    results = []
    for name in names:
        success = get_current_adapter().turn_layer_off(name)
        results.append({"name": name, "success": success})
    ok = sum(1 for r in results if r["success"])
    return {"success": ok == len(names), "count": ok, "layers": results}


def _set_color(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Set the color of a layer.

    Args:
        spec: Operation spec with keys: name (str), color (str).

    Returns:
        Dict with keys: name (str), color (str), success (bool).
    """
    name = spec["name"]
    color = spec["color"]
    success = get_current_adapter().set_layer_color(name, color)
    return {"name": name, "color": color, "success": success}


def _list(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return a list of all layers in the drawing.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), count (int), layers (list).
    """
    layers = get_current_adapter().list_layers()
    return {"success": True, "count": len(layers), "layers": layers}


def _is_on(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Check whether a layer is currently visible.

    Args:
        spec: Operation spec with keys: name (str).

    Returns:
        Dict with keys: success (bool), name (str), on (bool), detail (str).
    """
    name = spec["name"]
    is_on = get_current_adapter().is_layer_on(name)
    return {
        "success": True,
        "name": name,
        "on": is_on,
        "detail": f"Layer '{name}' is {'on (visible)' if is_on else 'off (hidden)'}",
    }


def _info(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return detailed info (color, lock, freeze) for all layers.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), count (int), layers (list).
    """

    adapter = get_current_adapter()
    layer_names = adapter.list_layers()

    layers = []
    for name in layer_names:
        try:
            layer_info = {
                "name": name,
                "on": adapter.is_layer_on(name),
            }
            try:
                doc = adapter.get_document()
                layer = doc.Layers.Item(name)
                layer_info["color"] = layer.color
                layer_info["locked"] = layer.Lock
                layer_info["frozen"] = layer.Freeze
                layer_info["current"] = doc.ActiveLayer.Name == name
            except Exception:
                pass
            layers.append(layer_info)
        except Exception as e:
            logger.debug(f"Error getting info for layer {name}: {e}")
            layers.append({"name": name, "on": True})

    return {
        "success": True,
        "count": len(layers),
        "layers": layers,
    }


def _purge(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Delete the unused layers.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), purged (list), kept (dict: reason to names),
        detail (str).
    """
    result = get_current_adapter().purge_layers()
    kept = sum(len(names) for names in result["kept"].values())
    detail = f"Purged {len(result['purged'])} layer(s), kept {kept}"
    return {"success": True, **result, "detail": detail}


def _template(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Create the layers of a template. Those that exist do not change.

    Args:
        spec: Operation spec with keys: name (str).

    Returns:
        Dict with keys: success (bool), detail (str), created, existing and failed
        (lists of names), layers (dict: name to its use).
    """
    name = str(spec["name"]).strip().lower()
    name = LAYER_TEMPLATE_ALIASES.get(name, name)
    if name not in LAYER_TEMPLATES:
        known = ", ".join(LAYER_TEMPLATES)
        return {"success": False, "error": f"Unknown template '{name}'. Use: {known}"}
    layers = LAYER_TEMPLATES[name]
    result = get_current_adapter().create_missing_layers([spec[:3] for spec in layers])
    detail = f"Created {len(result['created'])} layer(s)"
    if result["existing"]:
        detail += f". {len(result['existing'])} already existed and did not change"
    if result["failed"]:
        detail += f". {len(result['failed'])} could not be created"
    return {
        "success": not result["failed"],
        "detail": detail,
        **result,
        "layers": {layer.name: layer.description for layer in layers},
    }


# Dispatch table: action -> (handler, required_fields)
LAYER_DISPATCH: Dispatch = {
    "create": (_create, ["name"]),
    "rename": (_rename, ["old_name", "new_name"]),
    "delete": (_delete, ["name"]),
    "turn_on": (_turn_on, ["names"]),
    "turn_off": (_turn_off, ["names"]),
    "set_color": (_set_color, ["name", "color"]),
    "list": (_list, []),
    "is_on": (_is_on, ["name"]),
    "info": (_info, []),
    "purge": (_purge, []),
    "template": (_template, ["name"]),
}


# ========== Tool Registration ==========


def register_layer_tools(mcp):
    """Register unified layer management tool with FastMCP."""

    @cad_tool(mcp, "manage_layers", destructive=True)
    def manage_layers(
        operations: OperationsInput,
    ) -> str:
        """
        Manage layers: create, modify, query, or change visibility.

        Args:
            operations: Operations in SHORTHAND format (one per line):

                create|name|color|lineweight  → create|walls|red|50
                delete|name                   → delete|temp
                rename|old|new                → rename|Layer1|furniture
                on|names(,sep)                → on|walls,doors
                off|names(,sep)               → off|Defpoints
                set_color|name|color          → set_color|0|white
                is_on|name                    → is_on|walls
                list                          → list
                info                          → info
                purge                         → purge (delete all unused layers)
                template|name                 → template|aeco

                template creates a set of layers with their colors and lineweights:
                "aeco" (architecture, names in Spanish), "aia" (names in the style of the
                AIA) or "mep" (services). The layers that exist do not change.

                DEFAULTS: color=white, lineweight=25

                Example:
                    create|walls|red
                    create|doors|blue
                    off|Defpoints,notes
                    set_color|0|white

                JSON format also supported for backwards compatibility.



        Returns:
            JSON result with per-operation status
        """
        return run_operations(operations, parse_layer_ops_input, LAYER_DISPATCH)
