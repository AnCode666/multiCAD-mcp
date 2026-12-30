"""
Unified entity management tool.

Single manage_entities tool replaces 13 legacy entity tools with
a simple shorthand format for ~85% token reduction.

SHORTHAND FORMAT (one per line):
    select|by|value               → select|layer|walls
    move|handles|offset_x|offset_y → move|A1,B2|10|5
    rotate|handles|angle|cx|cy    → rotate|A1|45|0|0
    scale|handles|factor|cx|cy    → scale|A1|2.0|0|0
    set_color|handles|color       → set_color|A1,B2|red
    set_layer|handles|layer       → set_layer|A1|walls
    copy|handles                  → copy|A1,B2
    delete|handles                → delete|A1,B2
    find_text|find|layer|case_sensitive|regex → find_text|Hall|A-TEXT
    replace_text|find|replace|layer|case_sensitive|regex → replace_text|Hall|Lobby
    area|handles                  → area|A1,B2 (or area|layer|ROOMS)
    set_metadata|handles|key|value → set_metadata|A1|fire|EI60
    get_metadata|handles          → get_metadata|A1
    at|x,y                        → at|10,20
    intersections|handles         → intersections|A1,B2 (or intersections|layer|WALLS)
    snap|x,y|tolerance|kinds      → snap|10,20|0.5
    label|handles|height|layer    → label|A1,B2
    dimension_outline|handles|mode|offset|height|layer → dimension_outline|A1|sides
    offset|handle|distance|side   → offset|A1|0.3|out (or in, or a point: offset|A1|0.3|5,5)
    fillet|handle1,handle2|radius → fillet|A1,B2|5 (0 or nothing = sharp corner)
    chamfer|handle1,handle2|distance1|distance2 → chamfer|A1,B2|5|3
    explode|handles               → explode|A1,B2
    matchprop|source|handles      → matchprop|A1|B2,C3
    trim|handle|limits|x,y        → trim|A1|B2,C3|5,0 (the point is on the part to remove)
    extend|handle|limits|x,y      → extend|A1|B2 (the point is optional, near the end to extend)
    join|handles|tolerance        → join|A1,B2,C3
    boundary|x,y|layer            → boundary|5,5|ROOMS
    envelope|handle|height|windows|window_height|party|north|units|filename
                                  → envelope|A1|2.7|WINDOWS|1.2|2,4
"""

import json
import logging
from typing import Optional, Dict, Any, Callable, List, Tuple


from pydantic import ValidationError

from adapters.crossings import SNAP_KINDS
from core.models import (
    FindTextRequest,
    MoveEntityRequest,
    ReplaceTextRequest,
    RotateEntityRequest,
    ScaleEntityRequest,
)
from mcp_tools.inputs import OperationsInput
from mcp_tools.decorators import cad_tool, get_current_adapter
from mcp_tools.helpers import (
    MAX_LISTED_HANDLES,
    grouped_handles,
    parse_coordinate,
    parse_handles,
    positive_number,
    required_handles,
)
from mcp_tools.shorthand import parse_entity_ops_input
from mcp_tools.tools.entity_edits import EDIT_DISPATCH
from mcp_tools.tools.entity_envelope import ENVELOPE_DISPATCH

logger = logging.getLogger(__name__)

_MAX_AREAS = 200
_MAX_CROSSINGS = 200
_MAX_SNAPS = 5


# ========== Action Handlers ==========


def _select(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Select entities by color, layer, or type criterion.

    Args:
        spec: Operation spec with keys: by (str), value (str).

    Returns:
        Dict with keys: success (bool), count (int), handles (list), detail (str).
    """
    adapter = get_current_adapter()
    by = spec["by"].lower()

    select_map = {
        "color": ("color", lambda v: adapter.select_by_color(v)),
        "layer": ("layer_name", lambda v: adapter.select_by_layer(v)),
        "type": ("entity_type", lambda v: adapter.select_by_type(v)),
    }

    entry = select_map.get(by)
    if not entry:
        return {
            "success": False,
            "error": f"Unknown selection criteria '{by}'. Supported: color, layer, type",
        }

    _, handler = entry
    value = spec["value"]
    handles = handler(value)

    if handles:
        return {
            "success": True,
            "count": len(handles),
            "handles": handles,
            "detail": f"Selected {len(handles)} entities by {by}='{value}'",
        }
    return {
        "success": True,
        "count": 0,
        "handles": [],
        "detail": f"No entities found with {by}='{value}'",
    }


def _edit_result(found: Dict[str, Any], detail: str) -> Dict[str, Any]:
    """Build the result of a change to several entities. It fails if none changed."""
    changed, skipped = found["changed"], found["skipped"]
    result: Dict[str, Any] = {
        "success": bool(changed),
        "count": len(changed),
        "detail": detail,
    }
    if skipped:
        result["skipped"] = grouped_handles(skipped)
        result["detail"] += f", skipped {sum(map(len, skipped.values()))}"
    if not changed:
        result["error"] = "; ".join(skipped) or "no entities given"
    return result


def _move(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Move entities by a displacement offset.

    Args:
        spec: Operation spec with keys: handles (str), offset_x (float), offset_y (float).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handle_list = parse_handles(spec["handles"])
    validated = MoveEntityRequest(
        handles=handle_list,
        displacement=(spec["offset_x"], spec["offset_y"]),
    )
    found = get_current_adapter().move_entities(
        validated.handles, spec["offset_x"], spec["offset_y"]
    )
    return _edit_result(found, f"Moved by ({spec['offset_x']}, {spec['offset_y']})")


def _rotate(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Rotate entities around a center point.

    Args:
        spec: Operation spec with keys: handles (str), angle (float), center_x (float), center_y (float).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handle_list = parse_handles(spec["handles"])
    validated = RotateEntityRequest(
        handles=handle_list,
        base_point=(spec["center_x"], spec["center_y"]),
        angle=spec["angle"],
    )
    found = get_current_adapter().rotate_entities(
        validated.handles, spec["center_x"], spec["center_y"], validated.angle
    )
    return _edit_result(
        found,
        f"Rotated {spec['angle']}° around ({spec['center_x']}, {spec['center_y']})",
    )


def _scale(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Scale entities around a center point.

    Args:
        spec: Operation spec with keys: handles (str), scale_factor (float), center_x (float), center_y (float).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handle_list = parse_handles(spec["handles"])
    validated = ScaleEntityRequest(
        handles=handle_list,
        base_point=(spec["center_x"], spec["center_y"]),
        scale_factor=spec["scale_factor"],
    )
    found = get_current_adapter().scale_entities(
        validated.handles,
        spec["center_x"],
        spec["center_y"],
        validated.scale_factor,
    )
    return _edit_result(
        found,
        f"Scaled {spec['scale_factor']}x around ({spec['center_x']}, {spec['center_y']})",
    )


def _set_color(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Change the color of entities.

    Args:
        spec: Operation spec with keys: handles (str), color (str).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handle_list = parse_handles(spec["handles"])
    color = spec["color"]
    found = get_current_adapter().change_entity_color(handle_list, color)
    return _edit_result(found, f"Color set to '{color}'")


def _set_layer(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Move entities to a different layer.

    Args:
        spec: Operation spec with keys: handles (str), layer_name (str).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handle_list = parse_handles(spec["handles"])
    layer_name = spec["layer_name"]
    found = get_current_adapter().change_entity_layer(handle_list, layer_name)
    return _edit_result(found, f"Moved to layer '{layer_name}'")


def _set_color_bylayer(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Reset entity colors to ByLayer.

    Args:
        spec: Operation spec with keys: handles (str or list).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handles_raw = spec["handles"]
    try:
        if isinstance(handles_raw, str):
            if handles_raw.startswith("["):
                handles_list = json.loads(handles_raw)
            else:
                handles_list = parse_handles(handles_raw)
        else:
            handles_list = handles_raw
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning(f"Failed to parse handles in set_color_bylayer: {e}")
        return {"success": False, "error": f"Invalid handles format: {e}"}

    result = get_current_adapter().set_entities_color_bylayer(handles_list)
    found: Dict[str, Any] = {"changed": [], "skipped": {}}
    for item in result["results"]:
        if item["success"]:
            found["changed"].append(item["handle"])
        else:
            found["skipped"].setdefault(item["error"], []).append(item["handle"])
    return _edit_result(found, "Color set to ByLayer")


def _copy(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Remember entities, to paste them in this or in another open drawing.

    Args:
        spec: Operation spec with keys: handles (str).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handle_list = parse_handles(spec["handles"])
    found = get_current_adapter().copy_entities(handle_list)
    return _edit_result(found, "Copied, ready to paste")


def _paste(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Paste entities at a base point.

    Args:
        spec: Operation spec with keys: base_point (str, format 'x,y').

    Returns:
        Dict with keys: success (bool), detail (str).
    """
    base_point = spec["base_point"]
    parts = str(base_point).split(",")
    if len(parts) < 2:
        return {"success": False, "error": "base_point must be 'x,y' format"}
    try:
        bx, by = float(parts[0].strip()), float(parts[1].strip())
    except (ValueError, IndexError) as e:
        return {"success": False, "error": f"Invalid base_point coordinates: {e}"}

    handles = get_current_adapter().paste_entities(bx, by)
    return {
        "success": True,
        "count": len(handles),
        "handles": handles,
        "detail": f"Pasted with the lower left corner at ({bx}, {by})",
    }


def _delete(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Delete entities by handle.

    Args:
        spec: Operation spec with keys: handles (str).

    Returns:
        Dict with keys: success (bool), count (int), detail (str).
    """
    handle_list = parse_handles(spec["handles"])
    adapter = get_current_adapter()
    changed: List[str] = []
    failed: List[str] = []
    for handle in handle_list:
        (changed if adapter.delete_entity(handle) else failed).append(handle)
    skipped = {"it does not exist or cannot be deleted": failed} if failed else {}
    found = {"changed": changed, "skipped": skipped}
    return _edit_result(found, f"Deleted {len(changed)} entities")


def _text_options(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return the spec with its handles as a list, ready to validate."""
    handles = spec.get("handles") or []
    if isinstance(handles, str):
        handles = parse_handles(handles)
    return {**spec, "handles": handles}


def _text_result(found: Dict[str, Any], key: str, verb: str) -> Dict[str, Any]:
    """Build the result of a text search. It fails if every match was skipped."""
    matches, skipped = found["matches"], found["skipped"]
    detail = f"{verb} {len(matches)} text(s)"
    result: Dict[str, Any] = {
        "success": bool(matches) or not skipped,
        "count": len(matches),
        key: matches,
        "detail": detail,
    }
    if skipped:
        result["skipped"] = skipped
        result["detail"] = f"{detail}, skipped {len(skipped)}"
        if not matches:
            result["error"] = f"{len(skipped)} text(s) skipped, see 'skipped'"
    return result


def _find_text(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Find text in TEXT, MTEXT and block attributes.

    Args:
        spec: Operation spec with keys: find (str), layer (str, optional),
            case_sensitive (bool, optional), regex (bool, optional), handles (optional).

    Returns:
        Dict with keys: success (bool), count (int), matches (list), detail (str),
        skipped (list, only if some text could not be read).
    """
    request = FindTextRequest(**_text_options(spec))
    found = get_current_adapter().find_text_entities(
        request.find,
        layer=request.layer,
        case_sensitive=request.case_sensitive,
        use_regex=request.regex,
        handles=request.handles,
    )
    return _text_result(found, "matches", "Found")


def _replace_text(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Replace text in TEXT, MTEXT and block attributes.

    Args:
        spec: Same keys as ``_find_text``, plus replace (str).

    Returns:
        Dict with keys: success (bool), count (int), replacements (list), detail (str),
        skipped (list, only if some text was left as it was).
    """
    request = ReplaceTextRequest(**_text_options(spec))
    found = get_current_adapter().replace_text_entities(
        request.find,
        request.replace,
        layer=request.layer,
        case_sensitive=request.case_sensitive,
        use_regex=request.regex,
        handles=request.handles,
    )
    return _text_result(found, "replacements", "Changed")


def _audit(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Look for common drawing mistakes, without changing anything.

    Args:
        spec: Operation spec (no required keys).

    Returns:
        Dict with keys: success (bool), entities (int), detail (str) and, for each
        check that found something, its count and first handles.
    """
    found = get_current_adapter().audit_drawing()
    entities = found["entities"]
    checks = {name: items for name, items in found.items() if name != "entities"}
    summary = ", ".join(f"{name}: {len(items)}" for name, items in checks.items())
    return {
        "success": True,
        "entities": entities,
        **{
            name: {"count": len(items), "handles": items[:MAX_LISTED_HANDLES]}
            for name, items in checks.items()
            if items
        },
        "detail": f"Checked {entities} entities. {summary}",
    }


def _area(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Measure closed entities.

    Args:
        spec: Operation spec with key handles (str or list) or layer (str).

    Returns:
        Dict with keys: success (bool), count (int), total_area and total_perimeter in
        drawing units, total_area_m2 if the units are known, items (list), skipped
        (dict, if any) and detail (str).
    """
    layer = spec.get("layer")
    return _area_result(
        get_current_adapter().measure_areas(
            handles=None if layer else required_handles(spec), layer=layer
        )
    )


def _area_result(found: Dict[str, Any]) -> Dict[str, Any]:
    items, units, metres = found["items"], found["units"], found["metres"]
    total = sum(item["area"] for item in items)
    result: Dict[str, Any] = {
        "success": bool(items),
        "count": len(items),
        "units": units or "not set in the drawing",
        "total_area": round(total, 4),
    }
    if metres:
        result["total_area_m2"] = round(total * metres**2, 4)
    if all(item["perimeter"] is not None for item in items):
        perimeter = sum(item["perimeter"] for item in items)
        result["total_perimeter"] = round(perimeter, 4)
    result["items"] = [
        {
            **item,
            "area": round(item["area"], 4),
            **({"area_m2": round(item["area"] * metres**2, 4)} if metres else {}),
            "perimeter": item["perimeter"] and round(item["perimeter"], 4),
        }
        for item in items[:_MAX_AREAS]
    ]
    if found["skipped"]:
        result["skipped"] = grouped_handles(found["skipped"])
    if not items:
        result["error"] = "No closed entity to measure"
        return result
    shown = (
        f". Only the first {_MAX_AREAS} are listed" if len(items) > _MAX_AREAS else ""
    )
    result["detail"] = f"Measured {len(items)} entities{shown}"
    return result


def _metadata_result(found: Dict[str, Any], verb: str) -> Dict[str, Any]:
    metadata, skipped = found["metadata"], found["skipped"]
    result = {
        "success": bool(metadata),
        "metadata": metadata,
        "detail": f"{verb} the metadata of {len(metadata)} entities",
    }
    if skipped:
        result["skipped"] = grouped_handles(skipped)
    if not metadata:
        result["error"] = "; ".join(skipped)
    return result


def _set_metadata(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Add custom data to entities.

    Args:
        spec: Operation spec with keys: handles (str or list) and either key (str) and
            value, or metadata (dict). An empty value deletes the key.

    Returns:
        Dict with keys: success (bool), metadata (handle -> all its data), skipped
        (dict, if any) and detail (str).
    """
    values = spec.get("metadata")
    if values is None:
        if not spec.get("key") or "value" not in spec:
            raise ValueError("'set_metadata' requires 'key' and 'value', or 'metadata'")
        values = {str(spec["key"]): spec["value"]}
    if not isinstance(values, dict) or not values:
        raise ValueError("'metadata' must be an object with at least one key")
    found = get_current_adapter().set_entity_metadata(required_handles(spec), values)
    return _metadata_result(found, "Updated")


def _get_metadata(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return the custom data of entities.

    Args:
        spec: Operation spec with key handles (str or list).

    Returns:
        Dict with keys: success (bool), metadata (handle -> data), skipped (dict, if
        any) and detail (str).
    """
    found = get_current_adapter().get_entity_metadata(required_handles(spec))
    return _metadata_result(found, "Read")


def _at(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Find the closed outlines around a point, such as the room at that place.

    Args:
        spec: Operation spec with key point (str).

    Returns:
        Same as _area without the totals, with the smallest outline first and the
        metadata of each item.
        If there are none, only success (bool), count (int) and detail (str).
    """
    adapter = get_current_adapter()
    x, y = parse_coordinate(str(spec["point"]))[:2]
    handles = adapter.find_outlines_at(x, y)
    if not handles:
        detail = "No closed polyline or circle around this point"
        return {"success": True, "count": 0, "detail": detail}
    found = adapter.measure_areas(handles=handles)
    metadata = adapter.get_entity_metadata(handles)["metadata"]
    items = [
        {**item, "metadata": metadata.get(item["handle"], {})}
        for item in sorted(found["items"], key=lambda item: item["area"])
    ]
    result = _area_result({**found, "items": items})
    # They are usually one inside another, so adding them up means nothing
    return {key: value for key, value in result.items() if not key.startswith("total")}


def _intersections(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Find where some entities cross or touch each other.

    Args:
        spec: Operation spec with key handles (str or list) or layer (str).

    Returns:
        Dict with keys: success (bool), count (int), points (list with the point and
        the handles of each one), skipped (dict, if any) and detail (str).
    """
    layer = spec.get("layer")
    found = get_current_adapter().find_intersections(
        handles=None if layer else required_handles(spec), layer=layer
    )
    compared, points = found["compared"], found["points"]
    result: Dict[str, Any] = {"success": compared > 1, "count": len(points)}
    if points:
        result["points"] = [_rounded(item) for item in points[:_MAX_CROSSINGS]]
    if found["skipped"]:
        result["skipped"] = grouped_handles(found["skipped"])
    if compared < 2:
        result["error"] = "It needs at least two lines, curves or blocks"
        return result
    shown = (
        f". Only the first {_MAX_CROSSINGS} are listed"
        if len(points) > _MAX_CROSSINGS
        else ""
    )
    result["detail"] = f"{len(points)} points between {compared} entities{shown}"
    return result


def _rounded(item: Dict[str, Any]) -> Dict[str, Any]:
    return {**item, "point": [round(value, 6) for value in item["point"]]}


def _snap(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Find the exact ends, midpoints and centers near a point.

    Args:
        spec: Operation spec with keys: point (str), tolerance (float) and kinds (str,
            optional: some of "endpoint", "midpoint" and "center").

    Returns:
        Dict with keys: success (bool), count (int), snaps (list with the kind, point,
        distance and handles, first the nearest ones) and detail (str).
    """
    x, y = parse_coordinate(str(spec["point"]))[:2]
    tolerance = positive_number(spec, "tolerance")
    if tolerance is None:
        raise ValueError("'tolerance' is empty")
    kinds = parse_handles(str(spec.get("kinds") or ",".join(SNAP_KINDS)).lower())
    unknown = set(kinds) - set(SNAP_KINDS)
    if unknown:
        known = ", ".join(SNAP_KINDS)
        raise ValueError(f"Unknown kinds: {', '.join(sorted(unknown))}. Use: {known}")
    snaps = [
        {**_rounded(snap), "distance": round(snap["distance"], 6)}
        for snap in get_current_adapter().find_snap_points(x, y, tolerance)
        if snap["kind"] in kinds
    ]
    if not snaps:
        detail = f"No {', '.join(kinds)} within {tolerance:g} of this point"
        return {"success": True, "count": 0, "detail": detail}
    detail = f"The nearest is a {snaps[0]['kind']}"
    if len(snaps) > _MAX_SNAPS:
        detail += f". Only the first {_MAX_SNAPS} are listed"
    return {
        "success": True,
        "count": len(snaps),
        "snaps": snaps[:_MAX_SNAPS],
        "detail": detail,
    }


def _annotation_result(
    done: Dict[str, Any], skipped: Dict[str, List[str]], key: str, verb: str
) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "success": bool(done),
        "count": len(done),
        key: done,
        "detail": f"{verb} {len(done)} outline(s)",
    }
    if skipped:
        result["skipped"] = grouped_handles(skipped)
    if not done:
        result["error"] = "; ".join(skipped)
    return result


def _label(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Write the name and the area of closed outlines inside them.

    Args:
        spec: Operation spec with keys: handles (str or list), height (float, optional),
            layer (str, optional).

    Returns:
        Dict with keys: success (bool), count (int), labels (outline -> label), height
        (float), skipped (dict, if any) and detail (str).
    """
    found = get_current_adapter().label_outlines(
        required_handles(spec),
        height=positive_number(spec, "height"),
        layer=spec.get("layer"),
    )
    result = _annotation_result(found["labels"], found["skipped"], "labels", "Labelled")
    if found["labels"]:
        result["height"] = round(found["height"], 4)
    return result


def _dimension_outline(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Dimension closed outlines on their outer side.

    Args:
        spec: Operation spec with keys: handles (str or list), mode ("overall" or
            "sides"), offset, height (float) and layer (str), all optional but handles.

    Returns:
        Dict with keys: success (bool), count (int), dimensions (outline -> handles),
        arcs_not_dimensioned (outline -> count, if any), skipped (dict, if any) and
        detail (str).
    """
    mode = str(spec.get("mode") or "overall").lower()
    if mode not in ("overall", "sides"):
        raise ValueError(f"Unknown mode '{mode}'. Supported: overall, sides")
    found = get_current_adapter().dimension_outlines(
        required_handles(spec),
        by_side=mode == "sides",
        offset=positive_number(spec, "offset"),
        height=positive_number(spec, "height"),
        layer=spec.get("layer"),
    )
    result = _annotation_result(
        found["dimensions"], found["skipped"], "dimensions", "Dimensioned"
    )
    if found["arcs"]:
        result["arcs_not_dimensioned"] = found["arcs"]
    return result


# Dispatch table: action -> (handler, required_fields)
ENTITY_DISPATCH: Dict[str, Tuple[Callable, List[str]]] = {
    "select": (_select, ["by", "value"]),
    "move": (_move, ["handles", "offset_x", "offset_y"]),
    "rotate": (_rotate, ["handles", "center_x", "center_y", "angle"]),
    "scale": (_scale, ["handles", "center_x", "center_y", "scale_factor"]),
    "set_color": (_set_color, ["handles", "color"]),
    "set_layer": (_set_layer, ["handles", "layer_name"]),
    "set_color_bylayer": (_set_color_bylayer, ["handles"]),
    "copy": (_copy, ["handles"]),
    "paste": (_paste, ["base_point"]),
    "delete": (_delete, ["handles"]),
    "find_text": (_find_text, ["find"]),
    "replace_text": (_replace_text, ["find", "replace"]),
    "audit": (_audit, []),
    "area": (_area, []),
    "set_metadata": (_set_metadata, ["handles"]),
    "get_metadata": (_get_metadata, ["handles"]),
    "at": (_at, ["point"]),
    "intersections": (_intersections, []),
    "snap": (_snap, ["point", "tolerance"]),
    "label": (_label, ["handles"]),
    "dimension_outline": (_dimension_outline, ["handles"]),
    **EDIT_DISPATCH,
    **ENVELOPE_DISPATCH,
}


def _validate_required_fields(
    spec: Dict[str, Any], required: List[str], action: str
) -> Optional[str]:
    """Validate that required fields are present in spec.

    Args:
        spec: Operation spec dict to validate.
        required: List of field names that must be present.
        action: Action name used in the error message.

    Returns:
        Error message string if any fields are missing, otherwise None.
    """
    missing = [f for f in required if f not in spec]
    if missing:
        return f"'{action}' requires fields: {', '.join(missing)}"
    return None


# ========== Tool Registration ==========


def register_entity_tools(mcp):
    """Register unified entity management tool with FastMCP."""

    @cad_tool(mcp, "manage_entities")
    def manage_entities(
        operations: OperationsInput,
    ) -> str:
        """
        Manage entities: select, transform, restyle, copy/paste, find and replace text.

        Args:
            operations: Operations in SHORTHAND format (one per line):

                select|by|value               → select|layer|walls
                move|handles|offset_x|offset_y → move|A1,B2|10|5
                rotate|handles|angle|cx|cy    → rotate|A1|45|0|0
                scale|handles|factor|cx|cy    → scale|A1|2.0|0|0
                set_color|handles|color       → set_color|A1,B2|red
                set_layer|handles|layer       → set_layer|A1|walls
                set_color_bylayer|handles     → set_color_bylayer|A1,B2
                copy|handles                  → copy|A1,B2
                paste|base_point              → paste|100,200
                delete|handles                → delete|A1,B2
                find_text|find|layer|case_sensitive|regex → find_text|Hall|A-TEXT
                replace_text|find|replace|layer|case_sensitive|regex → replace_text|Hall|Lobby
                audit                         → audit
                area|handles                  → area|A1,B2 (or area|layer|ROOMS)
                set_metadata|handles|key|value → set_metadata|A1|fire|EI60
                get_metadata|handles          → get_metadata|A1
                at|x,y                        → at|10,20
                intersections|handles         → intersections|A1,B2 (or intersections|layer|WALLS)
                snap|x,y|tolerance|kinds      → snap|10,20|0.5 (or snap|10,20|0.5|endpoint)
                label|handles|height|layer    → label|A1,B2
                dimension_outline|handles|mode|offset|height|layer → dimension_outline|A1|sides
                offset|handle|distance|side   → offset|A1|0.3|out (or in, or a point: offset|A1|0.3|5,5)
                fillet|handle1,handle2|radius → fillet|A1,B2|5 (0 or nothing = sharp corner)
                chamfer|handle1,handle2|distance1|distance2 → chamfer|A1,B2|5|3
                explode|handles               → explode|A1,B2
                matchprop|source|handles      → matchprop|A1|B2,C3
                trim|handle|limits|x,y        → trim|A1|B2,C3|5,0 (the point is on the part to remove)
                extend|handle|limits|x,y      → extend|A1|B2 (the point is optional, near the end to extend)
                join|handles|tolerance        → join|A1,B2,C3
                boundary|x,y|layer            → boundary|5,5|ROOMS
                envelope|handle|height|windows|window_height|party|north|units|filename
                                              → envelope|A1|2.7|WINDOWS|1.2|2,4

                "color" = name, bylayer or number from 0 to 256. set_layer creates the
                layer if needed. "count" is how many changed: the others are in "skipped".

                paste puts the lower left corner of what was copied at the point, also in
                another open drawing, and returns the new handles.

                find_text and replace_text cover TEXT, MTEXT and block attributes in
                model space and layouts, and ignore case by default. Run find_text
                first to preview. For texts with "|", line breaks or outer spaces, or
                to limit it to some "handles", use JSON:
                    [{"action": "replace_text", "find": "Hall", "replace": "Lobby",
                      "handles": "A1,B2"}]

                audit looks for zero-length lines, duplicates and entities on layer 0,
                without changing anything. It lists up to 50 handles for each check.

                area measures closed entities, in drawing units and, if the drawing has
                units, in m2. Open ones are listed in "skipped" and not added up.

                at finds the closed polylines and circles around a point, such as the
                room at that place, with their area and metadata. Smallest first.

                intersections finds the points where lines, curves and blocks cross or
                touch, in model space. Two lines along the same line have none.

                snap finds the exact ends, midpoints and centers near a point, first the
                nearest, to draw from them. Tolerance is in drawing units. "kinds" =
                endpoint, midpoint and center by default. It does not look inside blocks.

                label writes the name and the area inside closed polylines and circles.
                The name is the metadata "name", set before with set_metadata. The area
                updates itself when the outline changes, so do not label it again.

                dimension_outline puts dimensions outside closed polylines and circles.
                "mode" = "overall" (width and height, default) or "sides" (each straight
                side). Offset, height and layer are optional in both.

                offset draws a parallel line, arc, circle or polyline. "side" = "out" or
                "in" for closed entities and arcs, or a point of that side, which open
                ones need. fillet and chamfer trim or extend two lines to their corner,
                keeping the longest part of each one.

                explode replaces blocks and polylines by their parts. matchprop copies
                the layer, color, linetype, lineweight and transparency.

                trim and extend change lines, arcs and polylines (and trim, circles) up
                to other entities, the "limits". join makes one polyline from lines, arcs
                and polylines whose ends touch, or are closer than "tolerance".

                boundary draws a closed polyline along the visible lines around a point,
                such as the walls of a room, even if they are longer than the room. It
                needs no gaps: if there is one, it says where the loose ends are.

                envelope measures the outer walls and windows of a floor, for the CE3X
                energy certificate. "handle" is its closed outline and "windows" the
                layer of the windows. Heights are in metres. "party" = numbers of the
                sides that touch other buildings: run it first without them to see the
                number and the ends of each side. "north" = angle of the north arrow, 90
                (up) by default. "units" = mm, cm or m, if those of the drawing are
                wrong: check floor_area_m2. The area of a wall includes its windows, as
                CE3X asks. Never make up the U values: ask the user.

                set_metadata stores custom data in the entity, saved with the drawing.
                An empty value deletes the key. For several keys, use JSON:
                    [{"action": "set_metadata", "handles": "A1,B2",
                      "metadata": {"fire": "EI60", "u_value": 0.28}}]

                "handles" = comma-separated entity handles (e.g. "A1B2,C3D4")
                "by" = "color", "layer", or "type"

                Example:
                    select|layer|walls
                    move|A1B2,C3D4|10|5
                    set_color|A1B2,C3D4|red

                JSON format also supported for backwards compatibility.



        Returns:
            JSON result with per-operation status
        """
        try:
            ops_data = parse_entity_ops_input(operations)
        except Exception as e:
            return json.dumps(
                {
                    "success": False,
                    "error": f"Invalid input: {str(e)}",
                    "total": 0,
                    "succeeded": 0,
                    "results": [],
                },
                indent=2,
            )

        results = []

        for i, spec in enumerate(ops_data):
            action = spec.get("action")

            if not action:
                results.append(
                    {
                        "index": i,
                        "success": False,
                        "error": "Missing 'action' field. Supported: "
                        + ", ".join(ENTITY_DISPATCH.keys()),
                    }
                )
                continue

            action_lower = action.lower()
            dispatch_entry = ENTITY_DISPATCH.get(action_lower)

            if not dispatch_entry:
                results.append(
                    {
                        "index": i,
                        "action": action_lower,
                        "success": False,
                        "error": f"Unknown action '{action}'. Supported: "
                        + ", ".join(ENTITY_DISPATCH.keys()),
                    }
                )
                continue

            handler, required_fields = dispatch_entry

            field_error = _validate_required_fields(spec, required_fields, action_lower)
            if field_error:
                results.append(
                    {
                        "index": i,
                        "action": action_lower,
                        "success": False,
                        "error": field_error,
                    }
                )
                continue

            try:
                result = handler(spec)
                results.append({"index": i, "action": action_lower, **result})
            except ValidationError as e:
                error_msg = f"Validation error: {e.errors()[0]['msg']}"
                logger.error(
                    f"Validation error in entity op {i} ({action_lower}): {error_msg}"
                )
                results.append(
                    {
                        "index": i,
                        "action": action_lower,
                        "success": False,
                        "error": error_msg,
                    }
                )
            except Exception as e:
                logger.error(f"Error in entity op {i} ({action_lower}): {e}")
                results.append(
                    {
                        "index": i,
                        "action": action_lower,
                        "success": False,
                        "error": str(e),
                    }
                )

        return json.dumps(
            {
                "total": len(ops_data),
                "succeeded": sum(1 for r in results if r.get("success")),
                "results": results,
            },
            indent=2,
        )
