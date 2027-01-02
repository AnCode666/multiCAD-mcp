"""The linked files that are not drawn: external references, images and underlays."""

from pathlib import PureWindowsPath
from typing import Any, Dict, List, Optional, Set

from ezdxf.addons.drawing.recorder import Recorder
from ezdxf.entities import Image, Insert
from ezdxf.entities.underlay import Underlay


class LinkRecorder(Recorder):
    """Records a drawing, and the links that are seen in it, also inside blocks."""

    def __init__(self) -> None:
        super().__init__()
        self._links: Set[str] = set()
        self.images: Dict[str, str] = {}  # None are drawn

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
