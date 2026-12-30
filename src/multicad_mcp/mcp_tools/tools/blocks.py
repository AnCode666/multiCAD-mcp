"""
Unified block management tool.

Single manage_blocks tool replaces all 7 legacy block tools with
a simple shorthand format for ~85% token reduction.

SHORTHAND FORMAT (one per line):
    list                                          → list
    info|block_name|include                       → info|Door|both
    insert|name|point|scale|rotation|layer|color  → insert|Door|10,20|1.5|90|walls|red
    create|name|handles|point|description         → create|MyBlock|A1,B2|0,0|Desc
    get_attrs|handle                              → get_attrs|A1B2C3
    set_attrs|handle|attributes_json              → set_attrs|A1B2C3|{"TAG": "value"}
    attach|path|point|scale|rotation|name         → attach|C:/work/site.dwg|0,0
    attach_image|path|point|width|rotation        → attach_image|C:/work/photo.jpg|0,0|500
    xrefs                                         → xrefs
    reload|name                                   → reload|site
    detach|name                                   → detach|site
"""

import json
import logging
from typing import Any, Dict

from multicad_mcp.mcp_tools.decorators import cad_tool, get_current_adapter
from multicad_mcp.mcp_tools.helpers import parse_coordinate
from multicad_mcp.mcp_tools.inputs import OperationsInput
from multicad_mcp.mcp_tools.operations import Dispatch, Results, run_operations
from multicad_mcp.mcp_tools.shorthand import parse_block_ops_input

logger = logging.getLogger(__name__)


# ========== Action Handlers ==========


def _create(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Create a block from entity handles or the current selection.

    Args:
        spec: Operation spec with keys: block_name (str), entity_handles (list, optional),
            insertion_point (str, optional), description (str, optional).

    Returns:
        Dict with keys: success (bool) and block creation details.
    """
    adapter = get_current_adapter()
    block_name = spec["block_name"]
    insert_pt = parse_coordinate(spec.get("insertion_point", "0,0,0"))
    description = spec.get("description", "")

    entity_handles = spec.get("entity_handles")
    if entity_handles is not None:
        if isinstance(entity_handles, str):
            entity_handles = json.loads(entity_handles)
        if not isinstance(entity_handles, list):
            entity_handles = [entity_handles]
        entity_handles = [str(h) for h in entity_handles]

        result = adapter.create_block_from_entities(
            block_name=block_name,
            entity_handles=entity_handles,
            insertion_point=insert_pt,
            description=description,
        )
    else:
        result = adapter.create_block_from_selection(
            block_name=block_name,
            insertion_point=insert_pt,
            description=description,
        )

    return result


def _insert(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Insert a block reference at a given point.

    Args:
        spec: Operation spec with keys: block_name (str), insertion_point (str),
            scale (float, optional), rotation (float, optional),
            layer (str, optional), color (str, optional), attributes (dict, optional).

    Returns:
        Dict with keys: success (bool), handle (str), block_name (str),
            insertion_point (str), scale (float), rotation (float), layer (str).
    """
    adapter = get_current_adapter()
    block_name = spec["block_name"]
    point = parse_coordinate(spec["insertion_point"])
    scale = spec.get("scale", 1.0)
    rotation = spec.get("rotation", 0.0)
    layer = spec.get("layer", "0")
    color = spec.get("color", "white")
    attributes = spec.get("attributes")

    # Parse attributes if passed as JSON string
    if isinstance(attributes, str):
        try:
            attributes = json.loads(attributes)
        except json.JSONDecodeError:
            attributes = None

    handle = adapter.insert_block(
        block_name=block_name,
        insertion_point=point,
        scale_x=scale,
        scale_y=scale,
        scale_z=scale,
        rotation=rotation,
        layer=layer,
        color=color,
        attributes=attributes,
        _skip_refresh=True,
    )

    return {
        "success": True,
        "handle": handle,
        "block_name": block_name,
        "insertion_point": spec["insertion_point"],
        "scale": scale,
        "rotation": rotation,
        "layer": layer,
    }


def _list(spec: Dict[str, Any]) -> Dict[str, Any]:
    """List all block definitions in the drawing.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), count (int), blocks (list).
    """
    adapter = get_current_adapter()
    blocks = adapter.list_blocks()
    return {"success": True, "count": len(blocks), "blocks": blocks}


def _info(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return info and/or references for a block definition.

    Args:
        spec: Operation spec with keys: block_name (str),
            include (str, optional): 'info', 'references', or 'both'.

    Returns:
        Dict with keys: success (bool), block_name (str), and optionally
            info (dict) and/or references (list), reference_count (int).
    """
    adapter = get_current_adapter()
    block_name = spec["block_name"]
    include = spec.get("include", "info").lower()

    result: Dict[str, Any] = {"success": True, "block_name": block_name}

    if include in ("info", "both"):
        result["info"] = adapter.get_block_info(block_name)

    if include in ("references", "both"):
        refs = adapter.get_block_references(block_name)
        result["references"] = refs
        result["reference_count"] = len(refs)

    if include not in ("info", "references", "both"):
        return {
            "success": False,
            "error": f"Unknown include '{include}'. Use: info, references, both",
        }

    return result


def _get_attrs(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Get attribute values from a block reference.

    Args:
        spec: Operation spec with keys: handle (str).

    Returns:
        Dict with keys: success (bool), handle (str), attribute_count (int), attributes (dict).
    """
    adapter = get_current_adapter()
    handle = spec["handle"]
    attributes = adapter.get_block_attributes(handle)
    return {
        "success": True,
        "handle": handle,
        "attribute_count": len(attributes),
        "attributes": attributes,
    }


def _set_attrs(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Set attribute values on a block reference.

    Args:
        spec: Operation spec with keys: handle (str), attributes (dict or JSON str).

    Returns:
        Dict with keys: success (bool), handle (str), attributes_set (list).
    """
    adapter = get_current_adapter()
    handle = spec["handle"]
    attrs_raw = spec["attributes"]

    if isinstance(attrs_raw, str):
        try:
            attrs_data = json.loads(attrs_raw)
        except json.JSONDecodeError as e:
            return {"success": False, "error": f"Invalid JSON for attributes: {e}"}
    else:
        attrs_data = attrs_raw

    success = adapter.set_block_attributes(handle, attrs_data)
    return {
        "success": success,
        "handle": handle,
        "attributes_set": list(attrs_data.keys()) if success else [],
    }


def _attach(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Attach a DWG file as an external reference.

    Args:
        spec: Operation spec with keys: path (str), insertion_point (str, optional),
            scale (float, optional), rotation (float, optional), name (str, optional).

    Returns:
        Dict with keys: success (bool), name (str), path (str), handle (str).
    """
    attached = get_current_adapter().attach_xref(
        filepath=spec["path"],
        insertion_point=parse_coordinate(spec.get("insertion_point", "0,0")),
        scale=float(spec.get("scale", 1.0)),
        rotation=float(spec.get("rotation", 0.0)),
        name=spec.get("name"),
    )
    return {"success": True, **attached}


def _attach_image(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Attach an image file.

    Args:
        spec: Operation spec with keys: path (str), insertion_point (str),
            width (float), rotation (float, optional).

    Returns:
        Dict with keys: success (bool), path (str), handle (str), width (float),
            height (float).
    """
    attached = get_current_adapter().attach_image(
        filepath=spec["path"],
        insertion_point=parse_coordinate(spec["insertion_point"]),
        width=float(spec["width"]),
        rotation=float(spec.get("rotation", 0.0)),
    )
    return {"success": True, **attached}


def _xrefs(spec: Dict[str, Any]) -> Dict[str, Any]:
    """List the external references.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), count (int), xrefs (list).
    """
    xrefs = get_current_adapter().list_xrefs()
    return {"success": True, "count": len(xrefs), "xrefs": xrefs}


def _reload(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Read the file of an external reference again.

    Args:
        spec: Operation spec with keys: name (str).

    Returns:
        Dict with keys: success (bool), name (str), path (str), file_found (bool),
            loaded (bool).
    """
    return {"success": True, **get_current_adapter().reload_xref(spec["name"])}


def _detach(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Remove an external reference and all its insertions.

    Args:
        spec: Operation spec with keys: name (str).

    Returns:
        Dict with keys: success (bool), name (str), detail (str).
    """
    name = get_current_adapter().detach_xref(spec["name"])
    detail = f"Removed the reference '{name}' and all its insertions"
    return {"success": True, "name": name, "detail": detail}


_MUTATIONS = ("create", "insert", "attach", "attach_image", "reload", "detach")

# Dispatch table: action -> (handler, required_fields)
BLOCK_DISPATCH: Dispatch = {
    "create": (_create, ["block_name"]),
    "insert": (_insert, ["block_name", "insertion_point"]),
    "list": (_list, []),
    "info": (_info, ["block_name"]),
    "get_attrs": (_get_attrs, ["handle"]),
    "set_attrs": (_set_attrs, ["handle", "attributes"]),
    "attach": (_attach, ["path"]),
    "attach_image": (_attach_image, ["path", "insertion_point", "width"]),
    "xrefs": (_xrefs, []),
    "reload": (_reload, ["name"]),
    "detach": (_detach, ["name"]),
}


# ========== Tool Registration ==========


def register_block_tools(mcp) -> None:
    """Register unified block management tool with FastMCP."""

    @cad_tool(mcp, "manage_blocks", destructive=True)
    def manage_blocks(
        operations: OperationsInput,
    ) -> str:
        """
        Manage blocks and external references: create, insert, list, query, attach DWG
        files and images, and manage attributes.

        Args:
            operations: Operations in SHORTHAND format (one per line):

                list                                          → list
                info|block_name|include                       → info|Door|both
                insert|name|point|scale|rotation|layer|color  → insert|Door|10,20|1.5|90|walls|red
                create|name|handles|point|description         → create|MyBlock|A1,B2|0,0|Desc
                get_attrs|handle                              → get_attrs|A1B2C3
                set_attrs|handle|attributes_json              → set_attrs|A1B2C3|{"TAG": "value"}
                attach|path|point|scale|rotation|name         → attach|C:/work/site.dwg|0,0
                attach_image|path|point|width|rotation        → attach_image|C:/work/photo.jpg|0,0|500
                xrefs                                         → xrefs
                reload|name                                   → reload|site
                detach|name                                   → detach|site

                attach links another DWG as an external reference (xref). "xrefs" lists
                them and says if their files are found and loaded. detach removes the
                reference and all its insertions. The width of an image is in drawing
                units. A relative path starts at the folder of the drawing.

                "include" = "info" (default), "references", or "both"
                "handles" = comma-separated entity handles
                "attributes_json" = JSON object with attribute tag -> value pairs

                DEFAULTS: scale=1.0, rotation=0, layer=0, color=white, include=info

                Examples:
                    list
                    info|Door|both
                    insert|Door|10,20|1.5|90
                    insert|Door|30,20|1.0|0|walls|blue
                    get_attrs|A1B2C3
                    set_attrs|A1B2C3|{"INTENSIDAD": "25A", "POLOS": "4P"}

                JSON format also supported for backwards compatibility.

        Returns:
            JSON result with per-operation status
        """

        def refresh(results: Results) -> None:
            if any(r["success"] and r["action"] in _MUTATIONS for r in results):
                get_current_adapter().refresh_view()

        return run_operations(
            operations, parse_block_ops_input, BLOCK_DISPATCH, on_end=refresh
        )
