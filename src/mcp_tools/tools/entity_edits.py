"""Actions of manage_entities that make entities from others."""

from typing import Any, Dict, Optional, Tuple, Union

from core import InvalidParameterError
from mcp_tools.decorators import get_current_adapter
from mcp_tools.helpers import (
    grouped_handles,
    parse_coordinate,
    positive_number,
    required_handles,
)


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
}
