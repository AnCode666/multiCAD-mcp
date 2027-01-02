"""Open DXF drawings, and what every part of the DXF adapter needs from them."""

import logging
import os
import time
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    Iterator,
    List,
    NamedTuple,
    Optional,
    Set,
)

import ezdxf
from ezdxf.document import Drawing
from ezdxf.entities import Dimension, DXFGraphic
from ezdxf.layouts import Modelspace
from ezdxf.lldxf.validator import is_valid_table_name

from multicad_mcp.adapters.dxf.dwg import convert
from multicad_mcp.adapters.mixins.inspection_mixin import CAD_OBJECT_NAMES
from multicad_mcp.core import CADOperationError, LineWeight
from multicad_mcp.mcp_tools.constants import color_index

logger = logging.getLogger(__name__)

_MILLIMETRES = 4
_OBJECT_NAMES = {
    **{kind: names[0] for kind, names in CAD_OBJECT_NAMES.items()},
    "VIEWPORT": "AcDbViewport",
}
_DIMENSION_NAMES = {
    0: "AcDbRotatedDimension",
    1: "AcDbAlignedDimension",
    2: "AcDb2LineAngularDimension",
    3: "AcDbDiametricDimension",
    4: "AcDbRadialDimension",
    5: "AcDb3PointAngularDimension",
    6: "AcDbOrdinateDimension",
}


def object_name(entity: Any) -> str:
    """Return the name that a CAD gives to this kind of entity."""
    kind = entity.dxftype()
    if isinstance(entity, Dimension):
        return _DIMENSION_NAMES.get(entity.dimtype, "AcDbDimension")
    if kind == "POLYLINE":
        return str(entity.get_mode())
    return _OBJECT_NAMES.get(kind, kind)


def is_valid_name(name: str) -> bool:
    """Return whether a CAD accepts this name for a layer or a block."""
    return bool(name.strip()) and len(name) <= 255 and is_valid_table_name(name)


def unavailable(operation: str, instead: str = "") -> CADOperationError:
    """Return the error for something that only a CAD application can do."""
    reason = "it is not available without a CAD application"
    return CADOperationError(operation, f"{reason}. {instead}" if instead else reason)


class _Layer(NamedTuple):
    Name: str
    Lock: bool
    Freeze: bool


class _Block(NamedTuple):
    Name: str
    IsXRef: bool
    Path: str
    Count: int
    XRefDatabase: None = None  # The files of the references are never loaded


class DxfDocument:
    """An open drawing, with the few names that the shared code uses."""

    def __init__(self, drawing: Drawing, name: str, path: Optional[Path] = None):
        self.drawing = drawing
        self.Name = name
        self.file = path
        self.original: Optional[Path] = None  # The DWG it was read from
        # Folder of the real drawing, if its links are shown
        self.links_from: Optional[Path] = None
        self.is_cad_copy = False  # And not a file, which says less about them
        self.references: Any = None  # Of that drawing, once they are looked for
        self.traces: Dict[str, Any] = {}  # Layout -> what it draws
        self.warning = ""  # What was lost the last time it was converted

    @classmethod
    def new(cls, name: str) -> "DxfDocument":
        """Create a blank drawing in millimetres, like the CAD templates."""
        drawing = ezdxf.new("R2018", setup=["linetypes"], units=_MILLIMETRES)
        return cls(drawing, name)

    @property
    def FullName(self) -> str:
        return str(self.file) if self.file else ""

    @property
    def Path(self) -> str:
        path = self.file or self.original
        return str(path.parent) if path else ""

    @property
    def Layers(self) -> List[_Layer]:
        return [
            _Layer(layer.dxf.name, layer.is_locked(), layer.is_frozen())
            for layer in self.drawing.layers
        ]

    @property
    def Blocks(self) -> List[_Block]:
        return [
            _Block(
                block.name,
                block.block.is_xref,
                block.block.dxf.get("xref_path", ""),
                len(block),
            )
            for block in self.drawing.blocks
            if block.block is not None
        ]

    def GetVariable(self, name: str) -> Any:
        """Return a variable of the header, or None."""
        return self.drawing.header.get(f"${name}")

    def StartUndoMark(self) -> None:
        """Do nothing: there is no undo without a CAD."""

    def EndUndoMark(self) -> None:
        """Do nothing: there is no undo without a CAD."""

    def SaveAs(self, path: str, _file_type: int = 0) -> None:
        """Write the drawing. An error leaves the previous file as it was.

        Raises:
            CADOperationError: If it is the DWG that was opened, which may have things
                that were not read, or it cannot be converted.
        """
        target = Path(path)
        if self.original and target.exists() and target.samefile(self.original):
            raise CADOperationError(
                "save",
                f"without a CAD, the DWG that was opened is never replaced: {target}. "
                "Use another name",
            )
        temporary = target.with_name(f"{target.stem}.{time.time_ns()}.tmp.dxf")
        written = temporary.with_suffix(target.suffix)
        try:
            self.drawing.saveas(temporary)
            is_dwg = target.suffix.lower() == ".dwg"
            version = self.drawing.dxfversion if is_dwg else ""
            self.warning = (
                convert(temporary, written, "save", version) if is_dwg else ""
            )
            os.replace(written, target)
        finally:
            temporary.unlink(missing_ok=True)
            written.unlink(missing_ok=True)
        self.file, self.Name = target, target.name

    def Save(self) -> None:
        """Write the drawing in its own file."""
        self.SaveAs(self.FullName)


class DxfBase:
    """Access to the active drawing."""

    document: DxfDocument
    _selected: List[str]

    @property
    def _dxf(self) -> Drawing:
        return self.document.drawing

    @property
    def _model(self) -> Modelspace:
        return self._dxf.modelspace()

    def _get_document(self, operation: str = "operation") -> DxfDocument:
        return self.document

    def _entity(self, handle: str) -> DXFGraphic:
        entity = self._dxf.entitydb.get(str(handle).strip().upper())
        if not isinstance(entity, DXFGraphic) or not entity.is_alive:
            raise ValueError("there is no such entity")
        return entity

    def _handles_on_layer(self, layer: str, operation: str) -> List[str]:
        name = layer.strip().lower()
        if not self._dxf.layers.has_entry(name):
            raise CADOperationError(operation, f"there is no layer '{layer}'")
        return [e.dxf.handle for e in self._model if e.dxf.layer.lower() == name]

    def _locked_layers(self) -> Set[str]:
        return {layer.Name.lower() for layer in self.document.Layers if layer.Lock}

    def _for_each(
        self,
        handles: Iterable[str],
        action: Callable[[Any], Any],
        skipped: Dict[str, List[str]],
        editing: bool = False,
    ) -> Dict[str, Any]:
        """Return what an action gives for each entity. The errors go to skipped."""
        locked = self._locked_layers() if editing else set()
        done: Dict[str, Any] = {}
        for handle in dict.fromkeys(str(item).strip().upper() for item in handles):
            try:
                entity = self._entity(handle)
                if entity.dxf.layer.lower() in locked:
                    raise ValueError("its layer is locked")
                done[handle] = action(entity)
            except (ValueError, TypeError, AttributeError, ezdxf.DXFError) as e:
                level = logging.WARNING if editing else logging.DEBUG
                logger.log(level, f"Entity {handle} skipped: {e}")
                skipped.setdefault(str(e), []).append(handle)
        return done

    def _edit(
        self, handles: Iterable[str], action: Callable[[Any], Any]
    ) -> Dict[str, Any]:
        """Change some entities. Return which ones changed, and why the others did not."""
        skipped: Dict[str, List[str]] = {}
        done = self._for_each(handles, action, skipped, editing=True)
        return {"changed": list(done), "skipped": skipped}

    def _all_entities(self) -> Iterator[Any]:
        for layout in self._dxf.layouts:
            yield from list(layout)

    def _color(self, color: str | int) -> int:
        return color_index(color)

    def _use_layer(self, name: str) -> str:
        """Return the name of a layer as it is in the drawing. Create it if needed."""
        layers = self._dxf.layers
        if not layers.has_entry(name):
            if not is_valid_name(name):
                raise CADOperationError("layer", f"'{name}' is not a valid name")
            layers.add(name)
        return str(layers.get(name).dxf.name)

    def _attributes(
        self, layer: str, color: str | int, lineweight: int = 0
    ) -> Dict[str, Any]:
        attributes = {"layer": self._use_layer(layer), "color": self._color(color)}
        if lineweight > 0 and LineWeight.is_valid(lineweight):
            attributes["lineweight"] = lineweight
        return attributes
