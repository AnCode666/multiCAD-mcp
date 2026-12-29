"""
View mixin for AutoCAD adapter.

Handles view operations (zoom, refresh, undo, redo).
"""

import logging
import base64
import math
import os
import time
import re
import win32gui
import win32con
from typing import TYPE_CHECKING, Any, Dict, Optional
from PIL import ImageGrab

from core import CADOperationError, Coordinate, InvalidParameterError

logger = logging.getLogger(__name__)

# Preset -> direction from the target towards the viewer, in world coordinates
VIEW_DIRECTIONS = {
    "top": (0.0, 0.0, 1.0),
    "bottom": (0.0, 0.0, -1.0),
    "front": (0.0, -1.0, 0.0),
    "back": (0.0, 1.0, 0.0),
    "left": (-1.0, 0.0, 0.0),
    "right": (1.0, 0.0, 0.0),
    "sw_iso": (-1.0, -1.0, 1.0),
    "se_iso": (1.0, -1.0, 1.0),
    "ne_iso": (1.0, 1.0, 1.0),
    "nw_iso": (-1.0, 1.0, 1.0),
}
VIEW_ALIASES = {f"iso_{c}": f"{c}_iso" for c in ("sw", "se", "ne", "nw")}

# Style -> VSCURRENT option. The CAD keeps asking when it does not know the option.
VISUAL_STYLES = {
    "2d": "_2dwireframe",
    "wireframe": "_wireframe",
    "hidden": "_hidden",
    "realistic": "_realistic",
    "conceptual": "_conceptual",
    "shaded": "_shaded",
    "xray": "_X-ray",
}


def _same_direction(a: Coordinate, b: Coordinate) -> bool:
    """Tell whether two 3D vectors point the same way, whatever their length."""
    lengths = math.hypot(*a) * math.hypot(*b)
    return lengths > 0 and sum(x * y for x, y in zip(a, b)) / lengths > 0.999999


class ViewMixin:
    """Mixin for view operations."""

    if TYPE_CHECKING:
        # Tell type checker this mixin is used with CADAdapterProtocol
        # Attributes from AutoCADAdapter
        cad_type: str

        def _get_application(self, operation: str = "operation") -> Any: ...
        def _get_document(self, operation: str = "operation") -> Any: ...
        def _simulate_autocad_click(self) -> bool: ...
        def _validate_connection(self) -> None: ...
        def _to_variant_array(self, point: Any) -> Any: ...
        def resolve_export_path(
            self, filename: str, folder_type: str = "drawings"
        ) -> str: ...

    def _sanitize_command_input(self, user_input: str) -> str:
        """Sanitize input for SendCommand to prevent command injection.

        Restricts input to safe characters that are common in file paths and CAD commands.
        Non-matching characters are removed.

        Args:
            user_input: The user-provided input to sanitize

        Returns:
            str: The sanitized input safe for SendCommand
        """
        safe_pattern = re.compile(r"^[a-zA-Z0-9\s\\/._\-:()]+$")
        if not safe_pattern.match(user_input):
            logger.warning(f"Input sanitized due to unsafe characters: {user_input}")
            # Remove all characters that don't match safe pattern
            sanitized = re.sub(r"[^a-zA-Z0-9\s\\/._\-:()]", "", user_input)
            logger.debug(f"Sanitized to: {sanitized}")
            return sanitized
        return user_input

    def _find_cad_window(self) -> int:
        """Find CAD application window with strict matching.

        Uses both window title and class name matching to avoid VBA and other windows.
        Returns the handle of the main CAD window.

        Returns:
            int: Window handle (HWND) of the CAD application, 0 if not found

        Raises:
            Exception: If CAD window cannot be found
        """
        from mcp_tools.constants import CAD_WINDOW_SEARCH_TERMS, AUTOCAD_WINDOW_CLASSES

        search_term = CAD_WINDOW_SEARCH_TERMS.get(self.cad_type, "")
        hwnd = 0

        def enum_windows_callback(h, result):
            nonlocal hwnd
            if hwnd or not win32gui.IsWindowVisible(h):
                return

            title = win32gui.GetWindowText(h)
            class_name = win32gui.GetClassName(h)

            # Matching: title contains search term AND class is a CAD window class
            title_match = search_term.lower() in title.lower()
            class_match = any(p in class_name for p in AUTOCAD_WINDOW_CLASSES)

            # Exclude VBA editor and other non-main windows
            if title_match and class_match and "VBA" not in title:
                hwnd = h
                logger.debug(
                    f"Found CAD window: title='{title}', class='{class_name}', hwnd={h}"
                )

        win32gui.EnumWindows(enum_windows_callback, None)

        if not hwnd:
            raise Exception(f"Could not find window for {self.cad_type}")

        return hwnd

    def get_screenshot(self) -> Dict[str, str]:
        """
        Capture a screenshot of the CAD application window.

        Returns:
            dict: Dictionary with 'path' and 'data' (base64)

        Raises:
            Exception: If screenshot fails
        """
        try:
            self._validate_connection()

            # Find the CAD window using strict matching
            hwnd = self._find_cad_window()

            # Bring to front (optional, but good for clean screenshot)
            # Handle minimized state
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception as e:
                logger.warning(f"Could not bring window to front: {e}")

            # Get window bounds
            rect = win32gui.GetWindowRect(hwnd)
            x, y, w, h = rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1]
            logger.debug(f"Capturing screenshot for HWND {hwnd} at {x},{y} {w}x{h}")

            # Capture
            image = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)

            # Prepare filename and resolve path using centralized utility
            filename = f"cad_screenshot_{os.getpid()}.png"
            filepath = self.resolve_export_path(filename, "images")

            image.save(filepath, "PNG")

            # Convert to base64
            with open(filepath, "rb") as image_file:
                encoded_string = base64.b64encode(image_file.read()).decode("utf-8")

            logger.info(f"Screenshot saved to {filepath}")

            return {"path": filepath, "data": encoded_string}

        except Exception as e:
            logger.error(f"Screenshot failed: {e}")
            raise Exception(f"Failed to capture screenshot: {e}")

    def export_view(self) -> Dict[str, str]:
        """Export current view using internal PNGOUT command.

        This method uses ZWCAD's built-in PNGOUT command to export the drawing
        view to a PNG file. Unlike get_screenshot(), this method:
        - Works even if the window is minimized or obscured
        - Captures only the drawing content (no UI chrome)
        - Uses the CAD application's internal rendering

        Returns:
            Dictionary with 'path' and 'data' (base64 encoded image)

        Raises:
            Exception: If export fails
        """
        try:
            self._validate_connection()
            document = self._get_document("export_view")

            # Prepare filename and resolve path using centralized utility
            filename = f"cad_export_{os.getpid()}.png"
            filepath = self.resolve_export_path(filename, "images")

            # Ensure path uses backslashes for CAD command and is absolute
            filepath_cad = filepath.replace("/", "\\")

            logger.debug(f"Exporting view to {filepath_cad}")

            # Find the CAD window for focusing (with error handling for headless mode)
            try:
                hwnd = self._find_cad_window()
                try:
                    if win32gui.IsIconic(hwnd):
                        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(hwnd)
                    time.sleep(0.5)
                except Exception as e:
                    logger.warning(f"Could not focus window for export: {e}")
            except Exception as e:
                logger.debug(f"Could not find CAD window for focusing: {e}")

            # Use ESC ESC to clear any pending commands
            document.SendCommand("\x1b\x1b")
            time.sleep(0.1)

            # Disable file dialog
            document.SendCommand("FILEDIA 0\n")
            time.sleep(0.1)

            # Execute PNGOUT command with file path
            # Sequence: command, path, selection (all), finish selection
            safe_path = self._sanitize_command_input(filepath_cad)
            document.SendCommand(f"_PNGOUT\n{safe_path}\n_ALL\n\n")

            # Wait briefly for file to be written
            time.sleep(1.5)  # Increased wait for render

            # Re-enable file dialog
            document.SendCommand("FILEDIA 1\n")

            # Verify file was created
            if not os.path.exists(filepath):
                # Try fallback: maybe it didn't like _ALL, try just \n\n
                logger.debug(
                    "PNGOUT with _ALL failed, trying with default selection..."
                )
                safe_path_fallback = self._sanitize_command_input(filepath_cad)
                document.SendCommand(f"_PNGOUT\n{safe_path_fallback}\n\n")
                time.sleep(1.5)

            if not os.path.exists(filepath):
                raise Exception(f"Export file was not created at {filepath}")

            # Convert to base64
            with open(filepath, "rb") as image_file:
                encoded_string = base64.b64encode(image_file.read()).decode("utf-8")

            logger.info(f"View exported to {filepath}")

            return {"path": filepath, "data": encoded_string}

        except Exception as e:
            logger.error(f"Export view failed: {e}")
            raise Exception(f"Failed to export view: {e}")

    def zoom_extents(self) -> bool:
        """Zoom the active viewport to fit all drawing entities via COM.

        Returns:
            True if successful, False otherwise.
        """
        try:
            application = self._get_application("zoom_extents")
            application.ZoomExtents()
            logger.debug("Zoomed to extents")
            return True
        except Exception as e:
            logger.error(f"Failed to zoom extents: {e}")
            return False

    def zoom_window(self, corner1: Coordinate, corner2: Coordinate) -> None:
        """Zoom to the rectangle defined by two opposite corners.

        Raises:
            InvalidParameterError: If the rectangle has no width or no height
        """
        if corner1[0] == corner2[0] or corner1[1] == corner2[1]:
            raise InvalidParameterError(
                "corner2", corner2, "a corner that forms a rectangle with corner1"
            )
        application = self._get_application("zoom_window")
        application.ZoomWindow(self._view_point(corner1), self._view_point(corner2))

    def zoom_center(self, center: Coordinate, height: Optional[float] = None) -> None:
        """Center the view on a point.

        Args:
            center: Point to center on
            height: View height in drawing units (default: keep the current zoom)

        Raises:
            InvalidParameterError: If height is not a positive number
            CADOperationError: If the CAD did not apply the height
        """
        if height is not None and not (math.isfinite(height) and height > 0):
            raise InvalidParameterError("height", height, "positive number")

        document = self._get_document("zoom_center")
        if height is None:
            height = float(document.GetVariable("VIEWSIZE"))
        application = self._get_application("zoom_center")
        application.ZoomCenter(self._view_point(center), height)

        actual = float(document.GetVariable("VIEWSIZE"))
        if not math.isclose(actual, height, rel_tol=1e-3):
            raise CADOperationError(
                "zoom_center",
                f"the view height is {actual:g} instead of {height:g}. "
                "Restore the CAD window if it is minimized",
            )

    def set_view_preset(self, preset: str) -> None:
        """Look at the model from a standard direction and zoom to extents.

        Uses the viewport instead of the VIEW command, which opens a dialog in
        some CADs. The user coordinate system does not change.

        Raises:
            InvalidParameterError: If the preset is unknown
            CADOperationError: If a layout is active or the view did not change
        """
        name = preset.lower().strip().replace("-", "_")
        name = VIEW_ALIASES.get(name, name)
        if name not in VIEW_DIRECTIONS:
            raise InvalidParameterError("preset", preset, ", ".join(VIEW_DIRECTIONS))
        direction = VIEW_DIRECTIONS[name]

        document = self._get_document("set_view_preset")
        if not document.GetVariable("TILEMODE"):
            raise CADOperationError(
                "set_view_preset", "a layout is active. Switch to the Model tab"
            )
        viewport = document.ActiveViewport
        viewport.Direction = self._to_variant_array(direction)
        document.ActiveViewport = viewport  # The CAD only redraws on reassignment
        self._get_application("set_view_preset").ZoomExtents()

        if not _same_direction(document.ActiveViewport.Direction, direction):
            raise CADOperationError("set_view_preset", "the CAD did not turn the view")

    def set_visual_style(self, style: str) -> None:
        """Send the command that changes the visual style.

        The CADs offer no way to read the style back, so this cannot confirm it.

        Raises:
            InvalidParameterError: If the style is unknown
            CADOperationError: If another command is running, or the CAD does not
                accept the option
        """
        option = VISUAL_STYLES.get(style.lower().strip().replace("-", ""))
        if option is None:
            raise InvalidParameterError("style", style, ", ".join(VISUAL_STYLES))

        document = self._get_document("set_visual_style")
        if document.GetVariable("CMDACTIVE"):
            raise CADOperationError(
                "set_visual_style", "another command is running in the CAD"
            )
        # Do not add a cancel at the end: AutoCAD rejects the ESC character here, and
        # an empty AutoLISP (command) leaves it refusing every later COM call.
        document.SendCommand(f"_.VSCURRENT\n{option}\n")
        if document.GetVariable("CMDACTIVE"):
            raise CADOperationError(
                "set_visual_style",
                f"the CAD did not accept the style '{style}'; press Esc in the CAD",
            )

    def _view_point(self, point: Coordinate) -> Any:
        """Convert a 2D or 3D point to a COM array."""
        return self._to_variant_array((*point, 0.0)[:3])

    def refresh_view(self) -> bool:
        """Refresh the view using multiple techniques for maximum compatibility.

        Uses a combination of techniques in fallback order:
        1. Application.Refresh() (COM API - no undo/redo impact)
        2. SendCommand with REDRAW (most reliable visual update)
        3. Window click simulation (forces UI update)

        Note: REDRAW command is not wrapped in UNDO to avoid complicating
        the undo/redo stack. If refresh_view is called during user operations,
        the REDRAW will be undone by the user's undo command anyway.

        Returns:
            True if refresh was attempted (best effort approach)
        """
        try:
            application = self._get_application("refresh_view")
            document = self._get_document("refresh_view")

            # Technique 1: COM API Refresh (doesn't affect undo/redo)
            try:
                application.Refresh()
                logger.debug("Refresh: COM Refresh executed")
            except Exception as e:
                logger.debug(f"COM Refresh failed: {e}")

            # Technique 2: Send REDRAW command (most reliable visual update)
            try:
                document.SendCommand("_redraw\n")
                logger.debug("Refresh: REDRAW command sent")
            except Exception as e:
                logger.debug(f"REDRAW command failed: {e}")

            # Technique 3: Simulate click on CAD window (forces UI update)
            self._simulate_autocad_click()

            return True
        except Exception as e:
            logger.debug(f"refresh_view error: {e}")
            return False

    def undo(self, count: int = 1) -> bool:
        """Undo last action(s).

        Args:
            count: Number of operations to undo (default: 1)

        Returns:
            True if successful, False otherwise
        """
        try:
            self._validate_connection()
            if count < 1:
                logger.warning(f"Invalid undo count: {count}. Must be >= 1")
                return False

            app = self._get_application("undo")
            app.ActiveDocument.SendCommand(f"_undo {count}\n")
            logger.info(f"Undo executed ({count} operation(s))")
            return True
        except Exception as e:
            logger.error(f"Failed to undo: {e}")
            return False

    def redo(self, count: int = 1) -> bool:
        """Redo last undone action(s).

        Args:
            count: Number of operations to redo (default: 1)

        Returns:
            True if successful, False otherwise
        """
        try:
            self._validate_connection()
            if count < 1:
                logger.warning(f"Invalid redo count: {count}. Must be >= 1")
                return False

            app = self._get_application("redo")
            app.ActiveDocument.SendCommand(f"_redo {count}\n")
            logger.info(f"Redo executed ({count} operation(s))")
            return True
        except Exception as e:
            logger.error(f"Failed to redo: {e}")
            return False
