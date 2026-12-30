"""
Xref mixin for AutoCAD adapter.

Handles external references (other DWG files) and images.
"""

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional

import pythoncom

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.core import CADBusyError, CADInterface, CADOperationError

logger = logging.getLogger(__name__)


@contextmanager
def _undo_step(document: Any, operation: str) -> Iterator[None]:
    """Make the changes a single undo step, and explain the errors of the CAD.

    Without it, BricsCAD undoes everything done through COM at once.
    """
    busy_before = busy_timeouts()
    document.StartUndoMark()
    try:
        yield
    except pythoncom.com_error as e:
        if busy_timeouts() > busy_before:
            raise CADBusyError(operation) from e
        reason = e.excepinfo[2] if e.excepinfo and e.excepinfo[2] else str(e)
        raise CADOperationError(operation, reason) from e
    finally:
        document.EndUndoMark()


class XrefMixin:
    """Mixin for external references and images."""

    if TYPE_CHECKING:
        from multicad_mcp.core.cad_interface import Coordinate

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _to_variant_array(self, point: Any) -> Any: ...
        def _to_radians(self, degrees: float) -> float: ...

    def attach_xref(
        self,
        filepath: str,
        insertion_point: "Coordinate",
        scale: float = 1.0,
        rotation: float = 0.0,
        name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Attach a DWG file as an external reference.

        Args:
            filepath: DWG file. A relative path starts at the folder of the drawing.
            insertion_point: Where to insert it.
            scale: Scale factor.
            rotation: Angle in degrees.
            name: Name of the reference. By default, the name of the file.

        Returns:
            Dictionary with ``name``, ``path`` and ``handle`` of the insertion.

        Raises:
            CADOperationError: If the file does not exist, is the drawing itself or
                cannot be read, or if the name is already used for something else.
        """
        document = self._get_document("attach")
        path = self._existing_file(document, filepath, "attach")
        if path.suffix.lower() != ".dwg":
            raise CADOperationError("attach", f"'{path.name}' is not a DWG file")
        if document.FullName and path == Path(document.FullName).resolve():
            raise CADOperationError("attach", "a drawing cannot reference itself")

        name = name or path.stem
        used = self._find_block(document, name)
        if used is not None and not (
            used.IsXRef and path in self._candidates(document, used.Path)
        ):
            raise CADOperationError(
                "attach", f"there is already a block '{name}'. Give another name"
            )

        point = self._to_variant_array(
            CADInterface.normalize_coordinate(insertion_point)
        )
        angle = self._to_radians(rotation)
        with _undo_step(document, "attach"):
            insertion = document.ModelSpace.AttachExternalReference(
                str(path), name, point, scale, scale, scale, angle, False
            )
            if used is None:
                # BricsCAD accepts files that it cannot read
                block = self._find_xref(document, name, "attach")
                if not self._describe(document, block)["loaded"]:
                    block.Detach()
                    raise CADOperationError("attach", f"the CAD could not load {path}")
            return {"name": name, "path": str(path), "handle": insertion.Handle}

    def attach_image(
        self,
        filepath: str,
        insertion_point: "Coordinate",
        width: float,
        rotation: float = 0.0,
    ) -> Dict[str, Any]:
        """Attach an image file.

        Args:
            filepath: Image. A relative path starts at the folder of the drawing.
            insertion_point: Bottom left corner.
            width: Width in drawing units. The height keeps the proportions.
            rotation: Angle in degrees.

        Returns:
            Dictionary with ``path``, ``handle``, ``width`` and ``height``.

        Raises:
            CADOperationError: If the file does not exist or the width is not positive.
        """
        if width <= 0:
            raise CADOperationError("attach_image", "the width must be positive")
        document = self._get_document("attach_image")
        path = self._existing_file(document, filepath, "attach_image")
        point = self._to_variant_array(
            CADInterface.normalize_coordinate(insertion_point)
        )
        with _undo_step(document, "attach_image"):
            # The scale factor of an image is its width
            image = document.ModelSpace.AddRaster(
                str(path), point, width, self._to_radians(rotation)
            )
            return {
                "path": str(path),
                "handle": image.Handle,
                "width": image.ImageWidth,
                "height": image.ImageHeight,
            }

    def list_xrefs(self) -> List[Dict[str, Any]]:
        """Return the external references of the drawing.

        Returns:
            One dictionary for each, with ``name``, ``path`` (as saved in the drawing),
            ``file_found`` and ``loaded``.
        """
        document = self._get_document("xrefs")
        return [
            self._describe(document, block) for block in document.Blocks if block.IsXRef
        ]

    def reload_xref(self, name: str) -> Dict[str, Any]:
        """Read the file of an external reference again.

        Args:
            name: Name of the reference.

        Returns:
            Same dictionary as in ``list_xrefs``.

        Raises:
            CADOperationError: If there is no such reference, or it cannot be loaded.
        """
        document = self._get_document("reload")
        block = self._find_xref(document, name, "reload")
        # BricsCAD does not complain about a missing file, and empties the reference
        if not self._describe(document, block)["file_found"]:
            raise CADOperationError("reload", f"the file is missing: {block.Path}")
        with _undo_step(document, "reload"):
            block.Reload()
        state = self._describe(document, block)
        if not state["loaded"]:
            raise CADOperationError("reload", f"the CAD could not load {block.Path}")
        return state

    def detach_xref(self, name: str) -> str:
        """Remove an external reference and all its insertions.

        Args:
            name: Name of the reference.

        Returns:
            Its name, as it was in the drawing.

        Raises:
            CADOperationError: If there is no such reference.
        """
        document = self._get_document("detach")
        block = self._find_xref(document, name, "detach")
        real_name = block.Name
        with _undo_step(document, "detach"):
            block.Detach()
        return real_name

    def _candidates(self, document: Any, filepath: str) -> List[Path]:
        """Return where the CAD looks for a file: its path and the drawing folder."""
        path = Path(filepath)
        folder = Path(document.Path) if document.FullName else None
        if folder is None:
            return [path.resolve()] if path.is_absolute() else []
        return [(folder / path).resolve(), (folder / path.name).resolve()]

    def _existing_file(self, document: Any, filepath: str, operation: str) -> Path:
        path = Path(filepath)
        if not path.is_absolute():
            if not document.FullName:
                raise CADOperationError(
                    operation, "save the drawing first, or give the full path"
                )
            path = Path(document.Path) / path
        if not path.is_file():
            raise CADOperationError(operation, f"there is no file {path}")
        return path.resolve()

    def _describe(self, document: Any, block: Any) -> Dict[str, Any]:
        found = any(path.is_file() for path in self._candidates(document, block.Path))
        try:
            loaded = block.XRefDatabase is not None
        except Exception:  # Not loaded
            loaded = False
        return {
            "name": block.Name,
            "path": block.Path,
            "file_found": found,
            # AutoCAD keeps an empty database if the file is missing
            "loaded": loaded and (found or block.Count > 0),
        }

    def _find_block(self, document: Any, name: str) -> Any:
        return next(
            (x for x in document.Blocks if x.Name.lower() == name.lower()), None
        )

    def _find_xref(self, document: Any, name: str, operation: str) -> Any:
        block = self._find_block(document, name)
        if block is None or not block.IsXRef:
            names = [x.Name for x in document.Blocks if x.IsXRef]
            known = ", ".join(names) or "none"
            raise CADOperationError(
                operation,
                f"there is no external reference '{name}'. There are: {known}",
            )
        return block
