"""The images of a drawing, reduced and as text for the page."""

import base64
import io
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

from PIL import Image

logger = logging.getLogger(__name__)

_MAX_PIXELS = 2048  # Of the longest side


def read_picture(path: Path) -> Optional[str]:
    """Return an image as the address that a page can show, or None."""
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
