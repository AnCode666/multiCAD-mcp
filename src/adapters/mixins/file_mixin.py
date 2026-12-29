"""
File mixin for AutoCAD adapter.

Handles file operations (save, open, close, new, switch).
"""

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from core import CADOperationError, get_config

logger = logging.getLogger(__name__)

_FORMATS = ("dwg", "dxf", "pdf")
_SAVE_AS_DWG = 64  # AutoCAD 2018 DWG
_SAVE_AS_DXF = 65  # AutoCAD 2018 DXF


class FileMixin:
    """Mixin for file operations."""

    if TYPE_CHECKING:
        document: Any

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _get_application(self, operation: str = "operation") -> Any: ...
        def _validate_document(self) -> bool: ...
        def _plot_pdf(self, document: Any, target: Path, paper: str) -> None: ...
        def resolve_export_path(
            self, filename: str, folder_type: str = "drawings"
        ) -> str: ...

    def save_drawing(
        self,
        filepath: str = "",
        filename: str = "",
        format: str = "dwg",
        paper: str = "",
    ) -> Optional[str]:
        """Save drawing to file.

        Args:
            filepath: Full path to save file (e.g., 'C:/drawings/myfile.dwg')
            filename: Just the filename (e.g., 'myfile.dwg'). If provided without
                     filepath, uses configured output directory
            format: File format: dwg, dxf or pdf. Default: dwg
            paper: Paper size for pdf, from A4 to A0, to fit the drawing. By default, a
                layout keeps its own at its real scale, and the model is fitted to A3

        Returns:
            Path of the file written, or None if the save failed

        Raises:
            CADOperationError: If the format is unknown or the file was not written

        Note:
            - If both filepath and filename provided, filepath takes precedence
            - If only filename provided, saved to config output directory
            - If neither provided, uses current document name
        """
        format = format.lower()
        if format not in _FORMATS:
            known = ", ".join(_FORMATS)
            raise CADOperationError("save", f"unknown format '{format}'. Use: {known}")
        try:
            document = self._get_document("save_drawing")
            config = get_config()

            # SECURITY: Resolve output directory first (reference for validation)
            _output_dir = Path(config.output.directory).expanduser().resolve()

            # ========== Determine Filename ==========
            if filepath:
                save_filename = Path(filepath).name
            elif filename:
                save_filename = filename
            else:
                save_filename = None

            # If still no filename, use document name or generate one
            if not save_filename:
                if document.Name:
                    save_filename = document.Name
                else:
                    from datetime import datetime

                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    save_filename = f"drawing_{timestamp}.{format}"

            # ========== Ensure Correct File Extension ==========
            suffix = Path(save_filename).suffix
            if suffix.lower().lstrip(".") in _FORMATS:
                save_filename = save_filename[: -len(suffix)]
            save_filename = f"{save_filename}.{format}"

            # ========== Resolve Final Path ==========
            if filepath and Path(filepath).is_absolute() and getattr(config.output, "allow_arbitrary_paths", False):
                final_path = Path(filepath).with_name(save_filename)
            else:
                # Use centralized export path resolution for standard saves
                final_path_str = self.resolve_export_path(save_filename, "drawings")
                final_path = Path(final_path_str)

            # Save the drawing
            if format == "pdf":
                self._plot_pdf(document, final_path, paper)
            elif format == "dxf":
                document.SaveAs(str(final_path), _SAVE_AS_DXF)
            elif document.Name.lower().endswith(".dxf"):
                # Without the type, BricsCAD writes 'plan.dwg.dxf'
                document.SaveAs(str(final_path), _SAVE_AS_DWG)
            else:
                document.SaveAs(str(final_path))
            if not final_path.exists():
                raise CADOperationError("save", f"the CAD did not write {final_path}")
            logger.info(f"Saved drawing to {final_path}")
            return str(final_path)
        except CADOperationError:
            raise
        except Exception as e:
            logger.error(f"Failed to save drawing: {e}")
            return None

    def open_drawing(self, filepath: str) -> bool:
        """Open a drawing file in the CAD, or go to it if it is already open.

        Args:
            filepath: Absolute path to the drawing file to open (e.g. ``C:/drawings/plan.dwg``).

        Returns:
            True if the file was opened successfully, False otherwise.
        """
        try:
            application = self._get_application("open_drawing")
            path = Path(filepath).resolve()
            for document in application.Documents:
                # AutoCAD would open it twice, the second time as read only
                if document.FullName and Path(document.FullName).resolve() == path:
                    document.Activate()
                    self.document = document
                    return True
            opened = application.Documents.Open(filepath)
            if opened is None:  # BricsCAD does not raise an error
                logger.error(f"The CAD could not open {filepath}")
                return False
            self.document = opened
            logger.info(f"Opened drawing from {filepath}")
            return True
        except Exception as e:
            logger.error(f"Failed to open drawing: {e}")
            return False

    def new_drawing(self) -> bool:
        """Create a new blank drawing document in the CAD application via COM.

        Returns:
            True if the document was created successfully, False otherwise.
        """
        try:
            application = self._get_application("new_drawing")
            self.document = application.Documents.Add()
            self._refresh_document_reference()
            logger.info("Created new blank drawing")
            return True
        except Exception as e:
            logger.error(f"Failed to create new drawing: {e}")
            return False

    def _refresh_document_reference(self, auto_create: bool = True) -> bool:
        """Refresh internal document reference to ActiveDocument.

        This ensures self.document always points to the active document
        in the application. Useful after creating or switching documents.

        Args:
            auto_create: If True and no documents open, create a new one (default: True)

        Returns:
            True if successful, False otherwise
        """
        try:
            application = self._get_application("_refresh_document_reference")

            # Case 1: Documents are open, use the active one
            if application.Documents.Count > 0:
                self.document = application.ActiveDocument
                if self.document is not None:
                    logger.debug(f"Document reference refreshed: {self.document.Name}")
                return True

            # Case 2: No documents open
            if auto_create:
                logger.warning("No documents open. Creating a new blank document...")
                self.document = application.Documents.Add()
                if self.document is not None:
                    logger.info(f"Auto-created new document: {self.document.Name}")
                return True
            else:
                logger.warning("No documents open")
                return False

        except Exception as e:
            logger.error(f"Failed to refresh document reference: {e}")
            return False

    def get_open_drawings(self) -> list:
        """Get list of all open drawing filenames.

        Returns:
            List of drawing names (e.g., ["drawing1.dwg", "drawing2.dwg"])
        """
        try:
            application = self._get_application("get_open_drawings")
            drawings = []

            # Use direct iteration instead of Item indexing
            for doc in application.Documents:
                drawings.append(doc.Name)

            logger.info(f"Found {len(drawings)} open drawings: {drawings}")
            return drawings
        except Exception as e:
            logger.error(f"Failed to get open drawings: {e}")
            return []

    def switch_drawing(self, drawing_name: str) -> bool:
        """Switch to a different open drawing.

        Args:
            drawing_name: Name of the drawing to switch to (e.g., "drawing1.dwg")

        Returns:
            True if successful, False otherwise
        """
        try:
            application = self._get_application("switch_drawing")

            # Use direct iteration instead of Item indexing
            for doc in application.Documents:
                if doc.Name == drawing_name:
                    # Intenta activar a través del documento
                    doc.Activate()
                    # Intenta también forzarlo a nivel de aplicación (ZWCAD/AutoCAD)
                    try:
                        application.ActiveDocument = doc
                    except Exception:
                        pass

                    self.document = doc

                    # Pump Windows messages briefly to let CAD process the GUI switch
                    try:
                        import pythoncom

                        for _ in range(5):
                            pythoncom.PumpWaitingMessages()
                    except ImportError:
                        pass

                    logger.info(f"Switched to drawing: {drawing_name}")
                    return True

            logger.warning(f"Drawing not found: '{drawing_name}'")
            return False

        except Exception as e:
            logger.error(f"Failed to switch drawing: {e}")
            return False

    def close_drawing(self, save_changes: bool = False) -> bool:
        """Close the current drawing.

        Args:
            save_changes: Whether to save changes before closing (default: False)
                         True = save changes
                         False = discard changes without prompting

        Returns:
            True if successful, False otherwise
        """
        try:
            if not self._validate_document() or self.document is None:
                logger.warning("No document to close")
                return False

            document = self.document
            doc_name = document.Name

            # Close document using COM API
            document.Close(save_changes)

            # Try to update connection to remaining open document
            refresh_success = self._refresh_document_reference(auto_create=False)

            if refresh_success and self.document is not None:
                logger.info(
                    f"Closed drawing: {doc_name} (save_changes={save_changes}). "
                    f"Switched to: {self.document.Name}"
                )
            else:
                # No other documents open - attempt to create one to maintain connection
                logger.warning(
                    f"No other documents open after closing {doc_name}. "
                    "Attempting to create a new blank document..."
                )
                try:
                    application = self._get_application("close_drawing_reconnect")
                    self.document = application.Documents.Add()
                    logger.info(
                        f"Closed drawing: {doc_name} (save_changes={save_changes}). "
                        f"Created new document: {self.document.Name}"
                    )
                except Exception as e:
                    self.document = None
                    logger.info(
                        f"Closed drawing: {doc_name} (save_changes={save_changes}). "
                        "Could not create new document."
                    )
                    logger.debug(f"Auto-create error: {e}")

            return True

        except Exception as e:
            logger.error(f"Failed to close drawing: {e}")
            return False
