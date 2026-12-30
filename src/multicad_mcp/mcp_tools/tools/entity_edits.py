"""Actions of manage_entities that make entities from others."""

from typing import Any, Dict, List, Optional, Tuple, Union

from multicad_mcp.core import InvalidParameterError
from multicad_mcp.mcp_tools.decorators import get_current_adapter
from multicad_mcp.mcp_tools.helpers import (
    grouped_handles,
    parse_coordinate,
    positive_number,
    required_handles,
)

_TOUCHING = 1e-6  # Drawing units
_MAX_LOOSE_ENDS = 20


def _required_number(spec: Dict[str, Any], field: str) -> float:
    value = positive_number(spec, field)
    if value is None:
        raise ValueError(f"'{field}' is empty")
    return value


def _two_lines(spec: Dict[str, Any]) -> Tuple[str, str]:
    handles = required_handles(spec)
    if len(handles) != 2:
        raise ValueError(f"It needs the handles of two lines, not {len(handles)}")
    return handles[0], handles[1]


def _connected(handle: Optional[str], detail: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {"success": True, "count": 2}
    if handle:
        result["handle"] = handle
    return {**result, "detail": detail}


def offset(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Draw a parallel line, arc, circle or polyline.

    Args:
        spec: Operation spec with keys: handle (str), distance (float) and side ("out",
            "in" or a point of that side).

    Returns:
        Dict with keys: success (bool), count (int), handles (list) and detail (str).
    """
    side: Union[str, Tuple[float, float]] = str(spec["side"]).strip().lower()
    if side not in ("in", "out"):
        try:
            side = parse_coordinate(str(spec["side"]))[:2]
        except InvalidParameterError as e:
            raise ValueError("'side' must be 'in', 'out' or a point like 5,5") from e
    distance = _required_number(spec, "distance")
    handles = get_current_adapter().offset_entity(
        str(spec["handle"]).strip(), distance, side
    )
    return {
        "success": True,
        "count": len(handles),
        "handles": handles,
        "detail": f"Drew {len(handles)} parallel at {distance:g}",
    }


def fillet(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Join two lines with an arc, or in a sharp corner.

    Args:
        spec: Operation spec with keys: handles (str or list) and radius (float,
            optional: 0 is a sharp corner).

    Returns:
        Dict with keys: success (bool), count (int), handle (of the arc, if any) and
        detail (str).
    """
    first, second = _two_lines(spec)
    is_sharp = str(spec.get("radius") or 0).strip() in ("0", "0.0")
    radius = 0.0 if is_sharp else _required_number(spec, "radius")
    arc = get_current_adapter().connect_lines(first, second, radius=radius)
    corner = f"an arc of radius {radius:g}" if radius else "a sharp corner"
    return _connected(arc, f"Joined the lines with {corner}")


def chamfer(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Join two lines with another one that cuts their corner.

    Args:
        spec: Operation spec with keys: handles (str or list), distance1 (float) and
            distance2 (float, optional: the same by default).

    Returns:
        Dict with keys: success (bool), count (int), handle (of the new line) and
        detail (str).
    """
    first, second = _two_lines(spec)
    distance1 = _required_number(spec, "distance1")
    distance2 = positive_number(spec, "distance2") or distance1
    line = get_current_adapter().connect_lines(
        first, second, distances=(distance1, distance2)
    )
    return _connected(line, f"Cut the corner at {distance1:g} and {distance2:g}")


def explode(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Replace blocks and polylines by their parts.

    Args:
        spec: Operation spec with key handles (str or list).

    Returns:
        Dict with keys: success (bool), count (int), exploded (handle -> handles of its
        parts), skipped (dict, if any) and detail (str).
    """
    found = get_current_adapter().explode_entities(required_handles(spec))
    exploded = found["exploded"]
    parts = sum(len(handles) for handles in exploded.values())
    return _result(
        {"exploded": exploded},
        len(exploded),
        found["skipped"],
        f"Exploded {len(exploded)} entities into {parts}",
    )


def matchprop(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Give some entities the general properties of another.

    Args:
        spec: Operation spec with keys: source (str) and handles (str or list).

    Returns:
        Dict with keys: success (bool), count (int), skipped (dict, if any) and detail
        (str).
    """
    source = str(spec["source"]).strip()
    found = get_current_adapter().match_properties(source, required_handles(spec))
    count = len(found["changed"])
    detail = f"{count} entities now look like {source}"
    return _result({}, count, found["skipped"], detail)


def _limits(spec: Dict[str, Any]) -> List[str]:
    try:
        return required_handles({"handles": spec["limits"]})
    except ValueError as e:
        raise ValueError("'limits' is empty") from e


def trim(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Remove the part of an entity at a point, up to the limits at both sides.

    Args:
        spec: Operation spec with keys: handle (str), limits (str or list) and point
            (str, of the part to remove).

    Returns:
        Dict with keys: success (bool), count (int), handles (list) and detail (str).
    """
    x, y = parse_coordinate(str(spec["point"]))[:2]
    handles = get_current_adapter().trim_entity(
        str(spec["handle"]).strip(), _limits(spec), x, y
    )
    return {
        "success": True,
        "count": len(handles),
        "handles": handles,
        "detail": f"Trimmed, {len(handles)} left",
    }


def extend(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Extend an end of an entity up to the first limit that it finds.

    Args:
        spec: Operation spec with keys: handle (str), limits (str or list) and point
            (str, optional: near the end to extend).

    Returns:
        Dict with keys: success (bool), count (int), handle (str) and detail (str).
    """
    point = spec.get("point")
    near = parse_coordinate(str(point))[:2] if point else None
    handle = get_current_adapter().extend_entity(
        str(spec["handle"]).strip(), _limits(spec), near
    )
    return {"success": True, "count": 1, "handle": handle, "detail": "Extended"}


def join(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Join lines, arcs and open polylines into a single polyline.

    Args:
        spec: Operation spec with keys: handles (str or list) and tolerance (float,
            optional: largest gap between two ends).

    Returns:
        Dict with keys: success (bool), count (int), handle (str), closed (bool) and
        detail (str).
    """
    handles = list(dict.fromkeys(item.upper() for item in required_handles(spec)))
    if len(handles) < 2:
        raise ValueError("It needs the handles of two entities or more")
    tolerance = positive_number(spec, "tolerance") or _TOUCHING
    joined = get_current_adapter().join_entities(handles, tolerance)
    kind = "a closed" if joined["closed"] else "an open"
    detail = f"Joined {len(handles)} entities into {kind} polyline"
    return {"success": True, "count": len(handles), **joined, "detail": detail}


def boundary(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Draw a closed polyline along the lines around a point.

    Args:
        spec: Operation spec with keys: point (str) and layer (str, optional).

    Returns:
        Dict with keys: success (bool), count (int), handle (str), area (float, in
        drawing units), loose_ends (list, if any) and detail (str).
    """
    x, y = parse_coordinate(str(spec["point"]))[:2]
    drawn = get_current_adapter().draw_boundary(x, y, layer=spec.get("layer"))
    result = {
        "success": True,
        "count": 1,
        "handle": drawn["handle"],
        "area": round(drawn["area"], 4),
        "detail": "Drew the outline around this point",
    }
    if drawn["loose_ends"]:
        result["loose_ends"] = [
            [round(value, 6) for value in end[:2]]
            for end in drawn["loose_ends"][:_MAX_LOOSE_ENDS]
        ]
    return result


def _result(
    done: Dict[str, Any], count: int, skipped: Dict[str, Any], detail: str
) -> Dict[str, Any]:
    result = {"success": count > 0, "count": count, **done, "detail": detail}
    if skipped:
        result["skipped"] = grouped_handles(skipped)
    if not count:
        result["error"] = "; ".join(skipped)
    return result


EDIT_DISPATCH = {
    "offset": (offset, ["handle", "distance", "side"]),
    "fillet": (fillet, ["handles"]),
    "chamfer": (chamfer, ["handles", "distance1"]),
    "explode": (explode, ["handles"]),
    "matchprop": (matchprop, ["source", "handles"]),
    "trim": (trim, ["handle", "limits", "point"]),
    "extend": (extend, ["handle", "limits"]),
    "join": (join, ["handles"]),
    "boundary": (boundary, ["point"]),
}
