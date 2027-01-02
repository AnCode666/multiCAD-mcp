"""The linked files that are not drawn: external references, images and underlays."""

from pathlib import PureWindowsPath
from typing import Any, Dict, List, Optional, Set, Tuple

from ezdxf.addons.drawing.recorder import Recorder
from ezdxf.entities import Image, Insert
from ezdxf.entities.underlay import Underlay


class LinkRecorder(Recorder):
    """Records a drawing, and the links that are seen in it, also inside blocks."""

    def __init__(self) -> None:
        super().__init__()
        self._links: Set[str] = set()
        self.images: Dict[str, str] = {}  # None are drawn
        # References that are being drawn, and the layer where each one is
        self._inside: List[Tuple[str, str]] = []

    @property
    def missing(self) -> List[str]:
        """Names of the files, without their folders: a downloaded plan has them."""
        return sorted(self._links, key=str.lower)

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
        name = _missing_file(entity)
        if name and not (entity.dxftype() == "IMAGE" and self.has_image(entity)):
            self._links.add(name)
        reference = _reference(entity)
        if reference:
            self._inside.append((reference, properties.layer))
        elif self._inside and not isinstance(entity, Insert):
            properties.layer = self._own_layer(properties.layer)

    def exit_entity(self, entity: Any) -> None:
        """Take note that an entity has been drawn."""
        if _reference(entity):
            self._inside.pop()

    def _own_layer(self, layer: str) -> str:
        """Return a layer of the reference, also for what is in the one of its place.

        The color is already chosen. This is only the name that the page shows.
        """
        name, place = self._inside[-1]
        if layer == place:  # It is in layer 0 of the reference
            return f"{name}|0"
        return layer if "|" in layer else f"{name}|{layer}"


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
    else:
        return None
    return PureWindowsPath(path).name or name


def _path(definition: Any) -> str:
    return definition.dxf.get("filename", "") if definition else ""
