"""
Entity data mixin for AutoCAD adapter.

Measures areas, and keeps custom data inside the entities of the drawing.
"""

import json
import logging
import math
import re
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Tuple

import pythoncom
import win32com.client

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.adapters.com_reader import EntityReader, iter_entities
from multicad_mcp.adapters.mixins.utility_mixin import SelectionSetManager
from multicad_mcp.core import CADBusyError, CADOperationError
from multicad_mcp.mcp_tools.constants import SELECTION_SET_ALL, SS_AREA

logger = logging.getLogger(__name__)

_TOLERANCE = 1e-6
_DXF_LAYER, _DXF_LAYOUT = 8, 410
# INSUNITS value -> name and length in metres
_UNITS = {
    1: ("in", 0.0254),
    2: ("ft", 0.3048),
    4: ("mm", 0.001),
    5: ("cm", 0.01),
    6: ("m", 1.0),
    7: ("km", 1000.0),
    10: ("yd", 0.9144),
    14: ("dm", 0.1),
}
_PERIMETER_PROPERTY = {
    "AcDbPolyline": "Length",
    "AcDb2dPolyline": "Length",
    "AcDbCircle": "Circumference",
    "AcDbRegion": "Perimeter",
}
COORDINATES_PER_VERTEX = {"AcDbPolyline": 2, "AcDb2dPolyline": 3}
_WITH_AREA = {*_PERIMETER_PROPERTY, "AcDbEllipse", "AcDbSpline", "AcDbHatch"}

METADATA_APP = "MULTICAD_BIM"
_XDATA_APP, XDATA_TEXT = 1001, 1000
_XDATA_CHUNK = 250  # Older formats allow 255 characters for each text
_MAX_METADATA = 15000  # An entity holds 16 KB, shared with other applications


def drawing_units(document: Any) -> Tuple[Optional[str], Optional[float]]:
    """Return the name and the length in metres of the drawing units, if known."""
    return _UNITS.get(document.GetVariable("INSUNITS"), (None, None))


def layer_pattern(name: str) -> str:
    """Return a selection filter that only matches this layer."""
    return re.sub(r"([#@.*?~\[\],`-])", r"`\1", name)


def select_all(selection: Any, filters: Dict[int, str | int]) -> None:
    """Add to a selection set the entities of every layout that match some DXF codes."""
    origin = _array(pythoncom.VT_R8, [0.0, 0.0, 0.0])
    selection.Select(
        SELECTION_SET_ALL,
        origin,
        origin,
        _array(pythoncom.VT_I2, list(filters)),
        _array(pythoncom.VT_VARIANT, list(filters.values())),
    )


def select_in_model(selection: Any, code: int, pattern: str | int) -> None:
    """Add to a selection set the entities of model space that match a DXF code."""
    select_all(selection, {code: pattern, _DXF_LAYOUT: "Model"})


def is_closed(entity: Any, kind: str) -> bool:
    """Return whether an entity with area is closed."""
    if kind == "AcDbEllipse":
        turn = abs(entity.EndAngle - entity.StartAngle)
        return abs(turn - 2 * math.pi) < _TOLERANCE
    if kind == "AcDbSpline":
        return bool(entity.Closed)
    size = COORDINATES_PER_VERTEX.get(kind)
    if size is None or entity.Closed:
        return True
    # Often drawn back to the first point without closing it
    points = entity.Coordinates
    return all(abs(points[i] - points[i - size]) < _TOLERANCE for i in range(size))


def _array(kind: int, items: List[Any]) -> Any:
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | kind, items)


def _read_metadata(entity: Any) -> Dict[str, Any]:
    _types, values = entity.GetXData(METADATA_APP)
    text = "".join(values[1:]) if values else ""
    return json.loads(text) if text else {}


def update_metadata(
    current: Dict[str, Any], values: Dict[str, Any]
) -> Tuple[Dict[str, Any], List[str]]:
    """Return the data with some changes, and the texts that store it as XDATA."""
    merged = {**current, **values}
    data = {k: v for k, v in merged.items() if v is not None and v != ""}
    text = json.dumps(data) if data else ""  # ASCII only, so any DWG keeps it
    if len(text) > _MAX_METADATA:
        raise ValueError(f"too much data: {len(text)} of {_MAX_METADATA} characters")
    chunks = [text[i : i + _XDATA_CHUNK] for i in range(0, len(text), _XDATA_CHUNK)]
    return data, chunks


class EntityDataMixin:
    """Mixin for areas and custom data of entities."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...

    def measure_areas(
        self, handles: Optional[List[str]] = None, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """Measure closed entities, given by handle or by their layer in model space.

        Args:
            handles: Entities to measure.
            layer: Layer to measure instead. Its hatches are left out, because they
                usually fill an outline that is measured too.

        Returns:
            Dictionary with ``units`` (None if the drawing has none), ``metres`` (length
            of a unit), ``items`` (handle, layer, type, area and perimeter, which is None
            if the CAD does not give it) and ``skipped`` (reason -> handles).

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If the layer does not exist.
        """
        document = self._get_document("area")
        busy_before = busy_timeouts()
        units, metres = drawing_units(document)
        items: List[Dict[str, Any]] = []
        skipped: Dict[str, List[str]] = {}

        if layer:
            entities = self._entities_on_layer(document, layer)
        else:
            ids: Dict[Tuple[str, str], int] = {}
            entities = (
                (handle, EntityReader(entity._oleobj_, ids))
                for handle, entity in self._entities_by_handle(
                    document, handles or [], "area", skipped
                )
            )
        for handle, entity in entities:
            try:
                kind = entity.ObjectName
                if kind not in _WITH_AREA:
                    reason = "it has no area"
                elif layer and kind == "AcDbHatch":
                    reason = "hatch, measured only by handle"
                elif not is_closed(entity, kind):
                    reason = "it is open"
                else:
                    perimeter = _PERIMETER_PROPERTY.get(kind)
                    items.append(
                        {
                            "handle": handle,
                            "layer": entity.Layer,
                            "type": kind,
                            "area": abs(entity.Area),
                            "perimeter": getattr(entity, perimeter)
                            if perimeter
                            else None,
                        }
                    )
                    continue
            except Exception as e:
                if busy_timeouts() > busy_before:
                    raise CADBusyError("area") from e
                logger.warning(f"area: entity {handle} could not be read: {e}")
                reason = "the CAD could not measure it"
            skipped.setdefault(reason, []).append(handle)

        return {"units": units, "metres": metres, "items": items, "skipped": skipped}

    def set_entity_metadata(
        self, handles: List[str], values: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Add custom data to entities. It is saved in the drawing, as XDATA.

        Args:
            handles: Entities to change.
            values: Data to add to what each entity has. None or "" deletes a key.

        Returns:
            Dictionary with ``metadata`` (handle -> all its data) and ``skipped``
            (reason -> handles).

        Raises:
            CADBusyError: If the CAD stays busy.
        """
        document = self._get_document("set_metadata")
        document.RegisteredApplications.Add(METADATA_APP)
        locked = {item.Name.lower() for item in document.Layers if item.Lock}

        def update(entity: Any) -> Dict[str, Any]:
            if entity.Layer.lower() in locked:  # BricsCAD would change it anyway
                raise ValueError("its layer is locked")
            data, chunks = update_metadata(_read_metadata(entity), values)
            entity.SetXData(
                _array(pythoncom.VT_I2, [_XDATA_APP] + [XDATA_TEXT] * len(chunks)),
                _array(pythoncom.VT_VARIANT, [METADATA_APP, *chunks]),
            )
            return data

        document.StartUndoMark()
        try:
            return self._for_each(document, handles, "set_metadata", update)
        finally:
            document.EndUndoMark()

    def get_entity_metadata(self, handles: List[str]) -> Dict[str, Any]:
        """Return the data that ``set_entity_metadata`` stored in some entities.

        Args:
            handles: Entities to read.

        Returns:
            Dictionary with ``metadata`` (handle -> data) and ``skipped``
            (reason -> handles).

        Raises:
            CADBusyError: If the CAD stays busy.
        """
        document = self._get_document("get_metadata")
        return self._for_each(document, handles, "get_metadata", _read_metadata)

    def _for_each(
        self, document: Any, handles: List[str], operation: str, action: Any
    ) -> Dict[str, Any]:
        busy_before = busy_timeouts()
        metadata: Dict[str, Any] = {}
        skipped: Dict[str, List[str]] = {}
        for handle, entity in self._entities_by_handle(
            document, handles, operation, skipped
        ):
            try:
                metadata[handle] = action(entity)
            except Exception as e:
                if busy_timeouts() > busy_before:
                    raise CADBusyError(operation) from e
                logger.warning(f"{operation}: entity {handle} skipped: {e}")
                skipped.setdefault(str(e), []).append(handle)
        return {"metadata": metadata, "skipped": skipped}

    def _entities_by_handle(
        self,
        document: Any,
        handles: List[str],
        operation: str,
        skipped: Dict[str, List[str]],
    ) -> Iterator[Tuple[str, Any]]:
        busy_before = busy_timeouts()
        for handle in dict.fromkeys(handles):
            try:
                entity = document.HandleToObject(handle)
            except Exception as e:
                if busy_timeouts() > busy_before:
                    raise CADBusyError(operation) from e
                skipped.setdefault("there is no such entity", []).append(handle)
                continue
            yield handle, entity

    def _entities_on_layer(
        self, document: Any, layer: str
    ) -> Iterator[Tuple[str, Any]]:
        name = layer.strip().lower()
        found = next((x for x in document.Layers if x.Name.lower() == name), None)
        if found is None:
            raise CADOperationError("area", f"there is no layer '{layer}'")

        if found.Lock or found.Freeze:
            # Slower, but the selection can leave out these layers
            for entity in iter_entities(document.ModelSpace, {}):
                if entity.Layer.lower() == name:
                    yield entity.Handle, entity
            return

        with SelectionSetManager(document, SS_AREA) as selection:
            select_in_model(selection, _DXF_LAYER, layer_pattern(found.Name))
            for entity in iter_entities(selection, {}, batch_size=1):
                yield entity.Handle, entity
