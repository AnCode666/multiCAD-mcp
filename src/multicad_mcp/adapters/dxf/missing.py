"""The linked files of a drawing: external references, images, underlays and tables."""

from pathlib import PureWindowsPath
from typing import Any, Dict, List, Optional, Set, Tuple

from ezdxf.addons.drawing.recorder import Recorder
from ezdxf.entities import Image, Insert
from ezdxf.entities.oleframe import OLE2Frame
from ezdxf.entities.underlay import Underlay

from multicad_mcp.adapters.dxf.tables import marked_file

FILE = "file:"  # Before the name of a file, in the place of a layer. None can have it


class LinkRecorder(Recorder):
    """Records a drawing, and the links that are seen in it, also inside blocks."""

    def __init__(self) -> None:
        super().__init__()
        self._links: Set[Tuple[str, str]] = set()  # Where each one is, and its name
        self.tables: Dict[str, str] = {}  # Handle -> file that its data come from
        self._files: List[str] = []  # The ones of the tables that are being drawn
        self.images: Dict[str, str] = {}  # None are drawn
        # References that are being drawn, and the layer where each one is
        self._inside: List[Tuple[str, str]] = []

    @property
    def missing(self) -> List[str]:
        """Names of the files, without their folders: a downloaded plan has them."""
        return sorted({name for _, name in self._links}, key=str.lower)

    @property
    def not_drawn(self) -> List[str]:
        """The same files, each one after the references it is inside of."""
        return sorted((place + name for place, name in self._links), key=str.lower)

    def has_image(self, entity: Any) -> bool:
        """Return whether the image of an entity can be drawn."""
        return False

    def picture(self, color: str) -> Any:
        """Return the image that a color stands for, or None."""
        return None

    def enter_entity(self, entity: Any, properties: Any) -> None:
        """Take note of an entity that is going to be drawn."""
        # shortcut: a layout also names the images of the model that are out of its
        # windows, as ezdxf sends them all. Compare with the window if it confuses
        is_image = entity.dxftype() == "IMAGE" and self.has_image(entity)
        name = _missing_file(entity)
        if name and not is_image:
            self._links.add((self._place(), name))
        table = self._table_file(entity)
        if table:
            self._files.append(table)
        reference = _reference(entity)
        if reference:
            self._inside.append((reference, properties.layer))
        elif isinstance(entity, Insert):
            return  # What it has can take its layer
        elif self._files or (is_image and name):
            file = self._files[-1] if self._files else name
            properties.layer = f"{self._place()}{FILE}{file}"
        elif self._inside:
            properties.layer = self._own_layer(properties.layer)

    def exit_entity(self, entity: Any) -> None:
        """Take note that an entity has been drawn."""
        if _reference(entity):
            self._inside.pop()
        if self._table_file(entity):
            self._files.pop()

    def _table_file(self, entity: Any) -> Optional[str]:
        return self.tables.get(entity.dxf.handle) or marked_file(entity)

    def _place(self) -> str:
        return "".join(f"{name}|" for name, _ in self._inside)

    def _own_layer(self, layer: str) -> str:
        """Return a layer after all the references that it is inside of: topo|sub|WALLS.

        The color is already chosen. This is only the name that the page shows.
        """
        _, place = self._inside[-1]
        # What has the layer of its place is in layer 0 of the reference
        own = "0" if layer == place else layer.rpartition("|")[2]
        return self._place() + own


def _reference(entity: Any) -> Optional[str]:
    """Return the name of the reference that an entity inserts, or None."""
    block = entity.block() if isinstance(entity, Insert) else None
    if block is None or block.block is None:
        return None
    return block.name if block.block.dxf.get("xref_path") else None


def _missing_file(entity: Any) -> Optional[str]:
    """Return the file that an entity would show, or None if nothing is missing."""
    if isinstance(entity, Insert):
        block = entity.block()
        if block is None or block.block is None or len(block):  # It has its content
            return None
        if not (block.block.is_xref or block.block.is_xref_overlay):
            return None
        path, name = block.block.dxf.get("xref_path", ""), block.name
    elif entity.dxftype() == "IMAGE":  # A wipeout is an Image too, and is drawn
        if not entity.dxf.flags & Image.SHOW_IMAGE:
            return None
        path, name = _path(entity.image_def), "IMAGE"
    elif isinstance(entity, Underlay):
        if not entity.on:
            return None
        path, name = _path(entity.get_underlay_def()), entity.dxftype()
    elif isinstance(entity, OLE2Frame):  # It says its program, and not its file
        path, name = "", _linked_object(entity)
    else:
        return None
    return PureWindowsPath(path).name or name


def _linked_object(entity: OLE2Frame) -> str:
    """Return what a linked object is, or nothing if the drawing has it inside."""
    values = dict(entity.acdb_ole2frame or ())
    return str(values.get(3) or "OLE") if values.get(71) == 1 else ""


def _path(definition: Any) -> str:
    return definition.dxf.get("filename", "") if definition else ""
