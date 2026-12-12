"""
View mixin for AutoCAD adapter.

Handles view operations (zoom, refresh, undo, redo).
"""

import logging
import base64
import os
import time
import re
import win32gui
import win32con
from typing import TYPE_CHECKING, Dict
from PIL import ImageGrab

logger = logging.getLogger(__name__)


class ViewMixin:
    """Mixin for view operations."""

    if TYPE_CHECKING:
        # Tell type checker this mixin is used with CADAdapterProtocol
        from typing import Any

        # Attributes from AutoCADAdapter
        cad_type: str

        def _get_application(self, operation: str = "operation") -> Any: ...
        def _get_document(self, operation: str = "operation") -> Any: ...
        def _simulate_autocad_click(self) -> bool: ...
        def _validate_connection(self) -> None: ...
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

            # AutoCAD: PNGOUT is an Express Tools command and is usually NOT
            # available, so plot through the COM pipeline instead.
            if self.cad_type == "autocad":
                try:
                    self._export_view_via_com_plot(filepath)
                except Exception as e:
                    logger.warning(
                        f"COM plot export failed, falling back to PNGOUT: {e}"
                    )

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

    def _export_view_via_com_plot(self, filepath: str) -> None:
        """Export the current view on AutoCAD by plotting to a PNG device.

        PNGOUT is an Express Tools command that is often unavailable in
        AutoCAD, so this drives the COM plot pipeline directly:

        1. Switch the active layout plotter to a PNG device
           (e.g. "PublishToWeb PNG.pc3", shipped with AutoCAD).
        2. Pick the largest raster media size available.
        3. Plot the current display; apply monochrome.ctb so white model
           lines stay visible on the white plot background.
        4. Force BACKGROUNDPLOT off - with background plotting enabled
           PlotToFile fails with E_FAIL (-2147467259).

        Page setup is restored afterwards so the user's plotter selection
        is not silently changed.

        Args:
            filepath: Absolute destination path (should end with .png).

        Raises:
            Exception: If no PNG plot device exists or plotting fails.
        """
        document = self._get_document("_export_view_via_com_plot")
        layout = document.ActiveLayout

        devices = list(layout.GetPlotDeviceNames())
        png_device = next((d for d in devices if "PNG" in d.upper()), None)
        if not png_device:
            raise Exception(
                "No PNG plot device found (expected 'PublishToWeb PNG.pc3')"
            )

        original = {
            "device": layout.ConfigName,
            "media": layout.CanonicalMediaName,
            "plot_type": layout.PlotType,
            "style": layout.StyleSheet,
        }

        def _pixel_area(name):
            m = re.search(r"(\d+\.?\d*)\s*x\s*(\d+\.?\d*)", str(name), re.I)
            return float(m.group(1)) * float(m.group(2)) if m else 0.0

        try:
            layout.ConfigName = png_device
            time.sleep(0.3)

            raster = [m for m in layout.GetCanonicalMediaNames() if _pixel_area(m) > 0]
            if raster:
                layout.CanonicalMediaName = max(raster, key=_pixel_area)
                time.sleep(0.2)

            layout.PlotType = 0  # acDisplay: export what is currently shown
            layout.CenterPlot = True
            layout.PlotWithPlotStyles = True
            layout.PlotWithLineweights = False

            try:
                if "monochrome.ctb" in list(layout.GetPlotStyleTableNames()):
                    layout.StyleSheet = "monochrome.ctb"
            except Exception as e:
                logger.debug(f"Could not set monochrome.ctb: {e}")

            background_plot = None
            try:
                background_plot = document.GetVariable("BACKGROUNDPLOT")
                if background_plot:
                    document.SetVariable("BACKGROUNDPLOT", 0)
            except Exception as e:
                logger.debug(f"Could not force foreground plotting: {e}")

            if os.path.exists(filepath):
                os.remove(filepath)

            try:
                document.Plot.QuietErrorMode = True
            except Exception as e:
                logger.debug(f"QuietErrorMode unavailable: {e}")

            ok = document.Plot.PlotToFile(filepath)

            # Give the plot engine a moment to flush the file
            for _ in range(10):
                if os.path.exists(filepath):
                    break
                time.sleep(0.3)

            if not os.path.exists(filepath):
                raise Exception(
                    f"PlotToFile returned {ok} but no PNG was created"
                )
        finally:
            try:
                if background_plot:
                    document.SetVariable("BACKGROUNDPLOT", background_plot)
            except Exception:
                pass
            try:
                layout.PlotType = original["plot_type"]
                layout.ConfigName = original["device"]
                try:
                    layout.CanonicalMediaName = original["media"]
                except Exception:
                    pass
                try:
                    layout.StyleSheet = original["style"]
                except Exception:
                    pass
            except Exception as e:
                logger.debug(f"Could not restore plot settings: {e}")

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
