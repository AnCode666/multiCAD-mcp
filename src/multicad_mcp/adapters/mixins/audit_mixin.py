"""
Audit mixin for AutoCAD adapter.

Finds common drawing mistakes without changing anything.
"""

import logging
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Tuple

import win32com.client.dynamic

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.adapters.com_reader import iter_entities
from multicad_mcp.core import CADBusyError

logger = logging.getLogger(__name__)

_DECIMALS = 6
ZERO_LENGTH = 10**-_DECIMALS
_LENGTH_PROPERTY = {
    "AcDbLine": "Length",
    "AcDbPolyline": "Length",
    "AcDbArc": "ArcLength",
}


def rounded(value: Any) -> Any:
    """Return a value that can be compared and used as a dictionary key."""
    if isinstance(value, (tuple, list)):
        return tuple(rounded(item) for item in value)
    return round(value, _DECIMALS) if isinstance(value, float) else value


def _properties(*names: str) -> Callable[[Any], Tuple[Any, ...]]:
    return lambda entity: tuple(rounded(getattr(entity, name)) for name in names)


def _line(entity: Any) -> Tuple[Any, ...]:
    """Return both ends in a fixed order: the direction does not matter."""
    return tuple(sorted((rounded(entity.StartPoint), rounded(entity.EndPoint))))


_TEXT = _properties("TextString", "InsertionPoint", "Height", "Rotation")
_GEOMETRY: Dict[str, Callable[[Any], Tuple[Any, ...]]] = {
    "AcDbLine": _line,
    "AcDbCircle": _properties("Center", "Radius", "Normal"),
    "AcDbArc": _properties("Center", "Radius", "StartAngle", "EndAngle", "Normal"),
    "AcDbPolyline": _properties("Coordinates", "Closed", "Elevation"),
    "AcDbPoint": _properties("Coordinates"),
    "AcDbText": _TEXT,
    "AcDbMText": _TEXT,
    "AcDbBlockReference": _properties(
        "Name",
        "InsertionPoint",
        "XScaleFactor",
        "YScaleFactor",
        "ZScaleFactor",
        "Rotation",
    ),
}


def _bulges(entity: Any) -> Tuple[Any, ...]:
    polyline = win32com.client.dynamic.Dispatch(entity.com_object)
    vertices = len(entity.Coordinates) // 2
    return tuple(rounded(polyline.GetBulge(index)) for index in range(vertices))


def _attributes(entity: Any) -> Tuple[Any, ...]:
    if not entity.HasAttributes:
        return ()
    wrap = win32com.client.dynamic.Dispatch
    attributes = wrap(entity.com_object).GetAttributes()
    return tuple(wrap(item).TextString for item in attributes)


# Slow to read, so only for entities that already look the same.
_DETAILS: Dict[str, Callable[[Any], Tuple[Any, ...]]] = {
    "AcDbPolyline": _bulges,
    "AcDbBlockReference": _attributes,
}


class AuditMixin:
    """Mixin for finding drawing mistakes."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...

    def audit_drawing(self) -> Dict[str, Any]:
        """Look for common mistakes in model space and all layouts.

        Duplicates have the same type, layer, space and geometry. Only lines, circles,
        arcs, polylines, points, texts and blocks are compared.

        Returns:
            Dictionary with ``entities`` (how many were checked) and the handles in
            ``zero_length``, ``duplicates`` (one list for each group), ``layer_0`` and
            ``unreadable``.

        Raises:
            CADBusyError: If the CAD stays busy and entities cannot be read.
        """
        document = self._get_document("audit")
        busy_before = busy_timeouts()
        property_ids: Dict[Tuple[str, str], int] = {}
        total = 0
        zero_length: List[str] = []
        layer_0: List[str] = []
        unreadable: List[str] = []
        groups: Dict[Tuple[Any, ...], List[Tuple[str, Any]]] = defaultdict(list)

        def read(handle: str, action: Callable[..., None], *args: Any) -> None:
            try:
                action(*args)
            except Exception as e:
                if busy_timeouts() > busy_before:
                    raise CADBusyError("audit") from e
                logger.warning(f"audit: entity {handle} could not be read: {e}")
                unreadable.append(handle)

        def check(space: int, handle: str, entity: Any) -> None:
            kind, layer = entity.ObjectName, entity.Layer
            if layer == "0" and kind != "AcDbViewport":  # Every layout has viewports
                layer_0.append(handle)
            length = _LENGTH_PROPERTY.get(kind)
            if length and getattr(entity, length) < ZERO_LENGTH:
                zero_length.append(handle)
            elif kind in _GEOMETRY:
                key = (space, kind, layer, _GEOMETRY[kind](entity))
                groups[key].append((handle, entity))

        def compare(
            same: Dict[Tuple[Any, ...], List[str]], kind: str, handle: str, entity: Any
        ) -> None:
            details = _DETAILS[kind](entity) if kind in _DETAILS else ()
            same[details].append(handle)

        for space, layout in enumerate(document.Layouts):
            for entity in iter_entities(layout.Block, property_ids):
                total += 1
                handle = entity.Handle
                read(handle, check, space, handle, entity)

        duplicates: List[List[str]] = []
        for (_, kind, _, _), group in groups.items():
            if len(group) < 2:
                continue
            same: Dict[Tuple[Any, ...], List[str]] = defaultdict(list)
            for handle, entity in group:
                read(handle, compare, same, kind, handle, entity)
            duplicates.extend(handles for handles in same.values() if len(handles) > 1)

        return {
            "entities": total,
            "zero_length": zero_length,
            "duplicates": duplicates,
            "layer_0": layer_0,
            "unreadable": unreadable,
        }
