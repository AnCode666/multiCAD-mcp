"""The images of a drawing, reduced and as text for the page."""

import base64
import io
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional

from ezdxf.addons.drawing import Frontend
from ezdxf.entities import Image as ImageEntity
from ezdxf.math import Matrix44
from ezdxf.path import from_vertices
from PIL import Image

from multicad_mcp.adapters.dxf.missing import LinkRecorder

logger = logging.getLogger(__name__)

_MAX_PIXELS = 2048  # Of the longest side
_MARK = "picture:"  # In the place of the color, as the recording keeps it


class Picture(NamedTuple):
    """An image in its place."""

    image: str  # Key of its data
    size: List[float]  # In pixels of the original
    transform: Matrix44  # From those pixels, with the Y axis up, to the drawing
    opacity: float


class PictureRecorder(LinkRecorder):
    """Records the images too, each one as a filled area with a mark as its color.

    So the windows and the limits of the references cut them as the rest.
    """

    def __init__(self) -> None:
        super().__init__()
        self.images: Dict[str, str] = {}  # Key -> data
        self._keys: Dict[str, Optional[str]] = {}  # File -> key
        self._pictures: List[Picture] = []

    def has_image(self, entity: Any) -> bool:
        """Return whether the image of an entity can be drawn."""
        return self._key(entity) is not None

    def _key(self, entity: Any) -> Optional[str]:
        name = entity.image_def.dxf.get("filename", "") if entity.image_def else ""
        if name not in self._keys:
            data = _read(Path(name))
            # The key is seen in the page: it does not say the folder
            self._keys[name] = str(len(self.images)) if data else None
            if data:
                self.images[str(len(self.images))] = data
        return self._keys[name]

    def add(self, entity: Any, transform: Matrix44) -> str:
        """Keep the place of an image, and return its mark."""
        key = self._key(entity)
        size = entity.dxf.image_size
        opacity = (1 - entity.transparency) * (1 - entity.dxf.fade / 100)
        self._pictures.append(Picture(key or "", [size.x, size.y], transform, opacity))
        return f"{_MARK}{len(self._pictures) - 1}"

    def picture(self, color: str) -> Optional[Picture]:
        """Return the image of a mark, or None if it is a color."""
        if not color.startswith(_MARK):
            return None
        return self._pictures[int(color.removeprefix(_MARK))]


class PictureFrontend(Frontend):
    """Draws the images in a PictureRecorder."""

    def __init__(self, context: Any, out: PictureRecorder, config: Any) -> None:
        super().__init__(context, out, config=config)
        self._out = out

    def draw_image_entity(self, entity: Any, properties: Any) -> None:
        """Draw an image, or its frame and its name if it cannot be read."""
        is_on = entity.dxf.flags & ImageEntity.SHOW_IMAGE
        if not is_on or not self._out.has_image(entity):
            super().draw_image_entity(entity, properties)
            return
        transform = entity.get_wcs_transform()
        width, height = entity.dxf.image_size.x, entity.dxf.image_size.y
        corners = [(0, 0), (width, 0), (width, height), (0, height)]
        whole = list(transform.transform_vertices([(x, y, 0) for x, y in corners]))
        limits = entity.boundary_path_wcs()
        is_cut = entity.dxf.flags & ImageEntity.USE_CLIPPING_BOUNDARY
        areas = [limits if is_cut and entity.dxf.clipping else whole]
        if is_cut and entity.dxf.clipping and entity.dxf.clip_mode:  # What is inside
            areas.insert(0, whole)
        # In a layout, the windows also move what is drawn
        place = self.pipeline.clipping_portal.transform_matrix(transform)  # type: ignore
        color = properties.color
        properties.color = self._out.add(entity, place)
        self.pipeline.draw_filled_paths(
            [from_vertices(area, close=True) for area in areas], properties
        )
        properties.color = color
        self.pipeline.draw_solid_lines(list(zip(limits, limits[1:])), properties)


def _read(path: Path) -> Optional[str]:
    try:
        return _encode(path, path.stat().st_mtime_ns)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        logger.warning(f"The image {path.name} is not shown: {e}")
        return None


@lru_cache(maxsize=32)
def _encode(path: Path, _date: int) -> str:
    """Return an image as the address that a page can show."""
    with Image.open(path) as file:
        is_photo = file.mode not in ("1", "L", "P", "LA", "PA")
        image: Image.Image = file
        # shortcut: a scan of two colors keeps them, and a CAD uses the one of its layer
        if file.mode == "1":  # Its thin lines would be lost
            image = file.convert("L")
        elif file.mode in ("P", "PA"):
            image = file.convert("RGBA" if "transparency" in file.info else "RGB")
        image.thumbnail((_MAX_PIXELS, _MAX_PIXELS))
        has_alpha = image.mode in ("RGBA", "LA")
        if not has_alpha and image.mode not in ("L", "RGB"):
            image = image.convert("RGB")
        kind = "PNG" if has_alpha or not is_photo else "JPEG"
        output = io.BytesIO()
        image.save(output, kind, quality=85)
    data = base64.b64encode(output.getvalue()).decode("ascii")
    return f"data:image/{kind.lower()};base64,{data}"
