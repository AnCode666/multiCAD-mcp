"""Envelope of a floor for the energy certificate, with the names that CE3X uses."""

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Set

from multicad_mcp.mcp_tools.decorators import get_current_adapter
from multicad_mcp.mcp_tools.helpers import (
    grouped_handles,
    parse_handles,
    positive_number,
)

_ORIENTATIONS = ("N", "NE", "E", "SE", "S", "SO", "O", "NO")
_UNITS = {"mm": 0.001, "cm": 0.01, "m": 1.0}
_UP = 90.0


def _orientation(facing: float, north: float) -> str:
    """Return where a wall looks, from two angles as the CAD measures them."""
    clockwise = round((north - facing) % 360, 6)
    return _ORIENTATIONS[int((clockwise + 22.5) // 45) % 8]


def _north(spec: Dict[str, Any]) -> float:
    value = spec.get("north")
    try:
        north = _UP if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        north = math.nan
    if not math.isfinite(north):
        raise ValueError("'north' must be an angle in degrees, such as 90")
    return north


def _party_walls(spec: Dict[str, Any], count: int) -> Set[int]:
    value = spec.get("party") or []
    items = value if isinstance(value, list) else parse_handles(str(value))
    numbers = {int(item) if str(item).strip().isdigit() else 0 for item in items}
    if not numbers <= set(range(1, count + 1)):
        raise ValueError(f"'party' must be numbers of sides, from 1 to {count}")
    return numbers


def _metres(spec: Dict[str, Any]) -> Any:
    units = str(spec.get("units") or "").strip().lower()
    if units and units not in _UNITS:
        raise ValueError(f"'units' must be one of: {', '.join(_UNITS)}")
    return _UNITS.get(units)


def _heights(spec: Dict[str, Any]) -> tuple:
    height = positive_number(spec, "height")
    if height is None:
        raise ValueError("'height' is empty")
    window_height = positive_number(spec, "window_height")
    if spec.get("windows") and window_height is None:
        raise ValueError("'windows' also needs 'window_height', in metres")
    if window_height and window_height > height:
        raise ValueError("the windows cannot be higher than the walls")
    return height, window_height or 0.0


def _rows(
    walls: List[Dict[str, Any]],
    metres: float,
    heights: tuple,
    north: float,
    party: Set[int],
) -> tuple:
    height, window_height = heights
    opaque, openings = [], []
    for number, wall in enumerate(walls, 1):
        name = f"{'Medianera' if number in party else 'Fachada'} {number}"
        length = wall["length"] * metres
        orientation = _orientation(wall["facing"], north)
        opaque.append(
            {
                "nombre": name,
                "tipo": "Medianera" if number in party else "FachadaAire",
                "orientacion": orientation,
                "superficie": round(length * height, 2),
                "longitud": round(length, 3),
                "altura": height,
                "start": [round(value, 4) for value in wall["start"]],
                "end": [round(value, 4) for value in wall["end"]],
            }
        )
        for index, window in enumerate(wall["windows"], 1):
            width = window["width"] * metres
            openings.append(
                {
                    "nombre": f"Hueco {number}.{index}",
                    "cerramiento": name,
                    "orientacion": orientation,
                    "superficie": round(width * window_height, 2),
                    "longitud": round(width, 3),
                    "altura": window_height,
                    "handles": window["handles"],
                }
            )
    return opaque, openings


def _warnings(
    opaque: List[Dict[str, Any]], openings: List[Dict[str, Any]]
) -> List[str]:
    warnings = [
        "The thermal transmittance (U) of walls and windows, and the solar factor, are "
        "not in the drawing: the technician must give them"
    ]
    for wall in opaque:
        inside = [item for item in openings if item["cerramiento"] == wall["nombre"]]
        if inside and wall["tipo"] == "Medianera":
            warnings.append(f"{wall['nombre']} is a party wall with windows")
        if sum(item["longitud"] for item in inside) > wall["longitud"] + 0.01:
            warnings.append(f"{wall['nombre']} is shorter than its windows")
    return warnings


def envelope(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Measure the outer walls and the windows of a floor.

    Args:
        spec: Operation spec with keys: handle (str, closed outline of the floor), height
            (float, in metres), and optionally windows (str, layer), window_height
            (float, in metres), party (numbers of the sides that touch other buildings),
            north (float, angle of the north arrow), units ("mm", "cm" or "m", if those
            of the drawing are not right) and filename (str, JSON file to write).

    Returns:
        Dict with keys: success (bool), count (int), floor_area_m2 (float), opacos and
        huecos (lists, in metres), by_orientation (dict), warnings (list), skipped (dict,
        if any), file (str, if any) and detail (str).
    """
    heights, north, metres = _heights(spec), _north(spec), _metres(spec)
    adapter = get_current_adapter()
    found = adapter.measure_envelope(
        str(spec["handle"]).strip(), windows=spec.get("windows") or None, metres=metres
    )
    party = _party_walls(spec, len(found["walls"]))
    opaque, openings = _rows(found["walls"], found["metres"], heights, north, party)

    totals: Dict[str, Dict[str, float]] = {}
    outside = {item["nombre"] for item in opaque if item["tipo"] == "FachadaAire"}
    for key, items in (("opacos", opaque), ("huecos", openings)):
        for item in items:
            if item.get("cerramiento", item["nombre"]) in outside:
                total = totals.setdefault(
                    item["orientacion"], {"opacos": 0, "huecos": 0}
                )
                total[key] = round(total[key] + item["superficie"], 2)

    data = {
        "floor_area_m2": round(found["area"] * found["metres"] ** 2, 2),
        "opacos": opaque,
        "huecos": openings,
        "by_orientation": totals,
        "warnings": _warnings(opaque, openings),
    }
    if found["skipped"]:
        data["skipped"] = grouped_handles(found["skipped"])
    result = {"success": True, "count": len(opaque), **data}
    if spec.get("filename"):
        path = Path(adapter.resolve_export_path(str(spec["filename"]), "data"))
        path = path if path.suffix.lower() == ".json" else Path(f"{path}.json")
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
        result["file"] = str(path)
    result["detail"] = f"Measured {len(opaque)} walls and {len(openings)} windows"
    return result


ENVELOPE_DISPATCH = {"envelope": (envelope, ["handle", "height"])}
