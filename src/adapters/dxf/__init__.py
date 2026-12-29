"""Parts of the adapter that works on DXF files without a CAD application."""

from .annotation import DxfAnnotationMixin
from .blocks import DxfBlockMixin
from .entities import DxfEntityMixin
from .files import DxfFileMixin
from .inspection import DxfInspectionMixin
from .layers import DxfLayerMixin

__all__ = [
    "DxfAnnotationMixin",
    "DxfBlockMixin",
    "DxfEntityMixin",
    "DxfFileMixin",
    "DxfInspectionMixin",
    "DxfLayerMixin",
]
