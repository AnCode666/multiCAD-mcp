"""
Adapter that works on DXF files without any CAD application, with ezdxf.

Based on the headless engine of Jose Manuel Caamaño (pull request #7).
"""

import threading
from functools import wraps
from typing import Any, Callable, Dict, List, Optional

from multicad_mcp.adapters.dxf import (
    DxfBlockMixin,
    DxfEntityMixin,
    DxfFileMixin,
    DxfGeometryMixin,
    DxfInspectionMixin,
    DxfLayerMixin,
    DxfLayoutMixin,
    DxfPathMixin,
)
from multicad_mcp.adapters.dxf.base import DxfDocument, unavailable
from multicad_mcp.adapters.mixins.utility_mixin import UtilityMixin
from multicad_mcp.core import CADInterface, Coordinate


def _one_at_a_time(method: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(method)
    def locked(self: "EzdxfAdapter", *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return locked


class EzdxfAdapter(
    DxfPathMixin,  # With the ones for edits, annotations, drawing and data
    DxfLayerMixin,
    DxfLayoutMixin,
    DxfFileMixin,
    DxfEntityMixin,
    DxfBlockMixin,
    DxfGeometryMixin,
    DxfInspectionMixin,
    UtilityMixin,
    CADInterface,
):
    """Adapter for DXF files. The drawings are open in memory until they are saved."""

    default_format = "dxf"

    def __init__(self) -> None:
        self.cad_type = "dxf"
        # The dashboard and the tools use the same drawings from different threads
        self._lock = threading.RLock()
        self._connected = False
        self._documents: List[DxfDocument] = []
        self._clipboard = (None, [])
        self.new_drawing()

    def connect(self, only_if_running: bool = False) -> bool:
        """Start to use the adapter. It is always available."""
        self._connected = True
        return True

    def disconnect(self) -> bool:
        """Stop using the adapter. The drawings stay open."""
        self._connected = False
        return True

    def is_connected(self) -> bool:
        """Return whether the adapter is in use."""
        return self._connected

    def check_document_change(self) -> bool:
        """Return False: only the tools can change the active drawing."""
        return False

    def prompt_point(
        self,
        prompt: str,
        base_point: Optional[Coordinate] = None,
        timeout: float = 60,
    ) -> Dict[str, Any]:
        """Fail: there is nobody at a CAD."""
        raise unavailable("prompt_point")

    def prompt_distance(
        self,
        prompt: str,
        base_point: Optional[Coordinate] = None,
        timeout: float = 60,
    ) -> Dict[str, Any]:
        """Fail: there is nobody at a CAD."""
        raise unavailable("prompt_distance")

    def prompt_string(self, prompt: str, timeout: float = 60) -> Dict[str, Any]:
        """Fail: there is nobody at a CAD."""
        raise unavailable("prompt_string")

    def prompt_entity(self, prompt: str, timeout: float = 60) -> Dict[str, Any]:
        """Fail: there is nobody at a CAD."""
        raise unavailable("prompt_entity")

    def run_lisp(self, code: str, timeout: float = 60) -> Dict[str, Any]:
        """Fail: only a CAD runs AutoLISP."""
        raise unavailable("run_lisp")


for _name in dir(EzdxfAdapter):
    if not _name.startswith("_") and callable(getattr(EzdxfAdapter, _name)):
        if _name != "normalize_coordinate":  # Static, and it uses no drawing
            setattr(EzdxfAdapter, _name, _one_at_a_time(getattr(EzdxfAdapter, _name)))
