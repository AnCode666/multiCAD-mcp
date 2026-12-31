"""
Export mixin for AutoCAD adapter.

Handles data extraction and Excel export operations.
"""

import logging
import math
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterator, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.adapters.com_reader import iter_entities
from multicad_mcp.adapters.mixins.inspection_mixin import (
    COUNTED_TYPES,
    DXF_TYPE,
    count_entities,
    dxf_type,
    matching_entities,
)
from multicad_mcp.core import CADBusyError, CADOperationError
from multicad_mcp.mcp_tools.constants import color_name

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL = 1000
_MAX_COLUMN_WIDTH = 50

_MEASURES = ["Length", "Area", "Radius", "Circumference"]
_ENTITY_COLUMNS = ["Handle", "ObjectType", "Layer", "Color", *_MEASURES, "Name"]
_LAYER_COLUMNS = [
    "Name",
    "ObjectCount",
    "Color",
    "Linetype",
    "Lineweight",
    "IsLocked",
    "IsVisible",
]
_BLOCK_COLUMNS = ["Name", "InstanceCount", "ObjectCount", "IsXRef", "Comments"]

# CAD name -> properties of the CAD that give its length and its area
_LENGTH_AND_AREA = {
    "AcDbLine": ("Length", None),
    "AcDbPolyline": ("Length", "Area"),
    "AcDb2dPolyline": ("Length", "Area"),
    "AcDb3dPolyline": ("Length", None),
}
_BLOCKS = ("AcDbBlockReference", "AcDbMInsertBlock")


def _number(entity: Any, name: Optional[str]) -> float:
    """Return a property, or 0 if this entity does not have it."""
    try:
        return float(getattr(entity, name)) if name else 0.0
    except Exception as e:
        logger.debug(f"{entity.ObjectName} without {name}: {e}")
        return 0.0


def _measure(entity: Any) -> Dict[str, float]:
    kind = entity.ObjectName
    length = area = radius = around = 0.0
    if kind == "AcDbCircle":
        radius = _number(entity, "Radius")
        area, around = math.pi * radius**2, 2 * math.pi * radius
    elif kind == "AcDbArc":
        radius = _number(entity, "Radius")
        length = around = _number(entity, "ArcLength")
    elif kind in _LENGTH_AND_AREA:
        length, area = (_number(entity, name) for name in _LENGTH_AND_AREA[kind])
    return {
        name: round(value, 3)
        for name, value in zip(_MEASURES, (length, area, radius, around))
    }


def _read_row(entity: Any) -> Dict[str, Any]:
    kind = entity.ObjectName
    return {
        "Handle": entity.Handle,
        "ObjectType": kind,
        "Layer": entity.Layer,
        "Color": color_name(entity.Color),
        **_measure(entity),
        "Name": entity.Name if kind in _BLOCKS else "",
    }


def _write_sheet(sheet: Any, columns: List[str], rows: List[Dict[str, Any]]) -> None:
    sheet.append(columns)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", start_color="4472C4", end_color="4472C4")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in rows:
        sheet.append([row.get(column) for column in columns])
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, float):
                cell.number_format = "0.000"
            elif cell.data_type == "f":  # A text of the drawing, not a formula
                cell.data_type = "s"
    for number, column in enumerate(columns, 1):
        width = max(
            len(str(row.get(column) or "")) for row in [{column: column}, *rows]
        )
        letter = get_column_letter(number)
        sheet.column_dimensions[letter].width = min(width + 2, _MAX_COLUMN_WIDTH)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


class ExportMixin:
    """Mixin for data extraction and export operations."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...

        def get_layers_info(self, entity_data: Any = None) -> List[Dict[str, Any]]: ...

        def resolve_export_path(
            self, filename: str, folder_type: str = "drawings"
        ) -> str: ...

        def list_blocks(self) -> List[str]: ...

        def get_block_counts(
            self, block_names: List[str] | None = None
        ) -> Dict[str, int]: ...

        def get_block_info(self, block_name: str) -> Dict[str, Any]: ...

    def get_entity_counts(self) -> Dict[str, int]:
        """Return how many entities there are of each type."""
        types = count_entities(self._get_document("get_entity_counts"))[0]
        return {
            COUNTED_TYPES.get(kind, kind): count
            for kind, count in types.items()
            if count
        }

    def _entities(
        self, only_selected: bool, entity_type: Optional[str]
    ) -> Iterator[Any]:
        document = self._get_document("extract_drawing_data")
        kind = entity_type.upper() if entity_type else None
        if only_selected:
            found = iter_entities(document.PickfirstSelectionSet, {}, batch_size=1)
            return (e for e in found if kind in (None, dxf_type(e.ObjectName)))
        if kind:
            return matching_entities(
                document, DXF_TYPE, kind, lambda e: dxf_type(e.ObjectName) == kind
            )
        return iter_entities(document.ModelSpace, {})

    def extract_drawing_data(
        self,
        only_selected: bool = False,
        limit: int = 500,
        offset: int = 0,
        entity_type: Optional[str] = None,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Return a row for each entity of model space.

        Args:
            only_selected: Read only the entities that the user has selected.
            limit: Maximum number of rows, or 0 for all.
            offset: Entities to skip.
            entity_type: Only this DXF type, such as ``LWPOLYLINE``.
            progress_callback: Called with the rows that are done and the total.

        Returns:
            List of dictionaries with ``Handle``, ``ObjectType`` (CAD name), ``Layer``,
            ``Color`` (name or ACI number), ``Length``, ``Area``, ``Radius``,
            ``Circumference`` (length of the arc for arcs) and ``Name`` (of the block).

        Raises:
            CADBusyError: If the CAD stayed busy, rather than return wrong values.
        """
        busy_before = busy_timeouts()

        def check_busy() -> None:
            if busy_timeouts() != busy_before:
                raise CADBusyError("extract_drawing_data")

        end = offset + limit if limit > 0 else None
        entities = list(islice(self._entities(only_selected, entity_type), offset, end))
        check_busy()

        rows = []
        for number, entity in enumerate(entities, 1):
            try:
                rows.append(_read_row(entity))
            except Exception as e:
                logger.warning(f"Entity {number} could not be read: {e}")
            check_busy()
            done = number == len(entities) or number % PROGRESS_INTERVAL == 0
            if progress_callback and done:
                progress_callback(number, len(entities))
        return rows

    def export_to_excel(
        self,
        filepath: str = "",
        only_selected: bool = False,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> str:
        """Write the entities to an Excel file, and the layers and blocks of the drawing.

        Args:
            filepath: Name of the file, in the ``sheets`` folder of the output directory.
                By default, the name of the drawing with ``_data.xlsx``.
            only_selected: Write only the entities that the user has selected, without
                the sheets of layers and blocks.
            progress_callback: Called with the entities that are done and the total.

        Returns:
            Path of the file.

        Raises:
            CADOperationError: If there are no entities, or the file cannot be there.
            CADBusyError: If the CAD stayed busy, rather than write wrong values.
        """
        if not filepath:
            drawing = Path(self._get_document("export_to_excel").Name).stem
            filepath = f"{drawing or 'drawing'}_data.xlsx"
        path = Path(self.resolve_export_path(filepath, "sheets"))

        entities = self.extract_drawing_data(
            only_selected, limit=0, progress_callback=progress_callback
        )
        if not entities:
            raise CADOperationError("export", "there are no entities to export")

        workbook = Workbook()
        sheet: Any = workbook.active
        sheet.title = "Selected Data" if only_selected else "Drawing Data"
        _write_sheet(sheet, _ENTITY_COLUMNS, entities)
        if not only_selected:
            layers = self.get_layers_info(entity_data=entities)
            _write_sheet(workbook.create_sheet("Layers"), _LAYER_COLUMNS, layers)
            _write_sheet(
                workbook.create_sheet("Blocks"), _BLOCK_COLUMNS, self._block_rows()
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(path)
        logger.info(f"Exported {len(entities)} entities to {path}")
        return str(path)

    def _block_rows(self) -> List[Dict[str, Any]]:
        names = self.list_blocks()
        counts = self.get_block_counts(names)
        return [
            {
                **self.get_block_info(name),
                "Name": name,
                "InstanceCount": counts.get(name, 0),
            }
            for name in names
        ]
