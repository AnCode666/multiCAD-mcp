"""Parts of the adapter that works on DXF files without a CAD application."""

from .annotation import DxfAnnotationMixin
from .blocks import DxfBlockMixin
from .edits import DxfEditMixin
from .entities import DxfEntityMixin
from .files import DxfFileMixin
from .geometry import DxfGeometryMixin
from .inspection import DxfInspectionMixin
from .layers import DxfLayerMixin
from .layouts import DxfLayoutMixin
from .paths import DxfPathMixin

__all__ = [
    "DxfAnnotationMixin",
    "DxfBlockMixin",
    "DxfEditMixin",
    "DxfEntityMixin",
    "DxfFileMixin",
    "DxfGeometryMixin",
    "DxfInspectionMixin",
    "DxfLayerMixin",
    "DxfLayoutMixin",
    "DxfPathMixin",
]
