"""
Abstract base class for CAD application adapters.
Defines the common interface that all CAD adapters must implement.
"""

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple, Union


class LineWeight(Enum):
    """Standard CAD line weights."""

    THIN = 0
    THIN_1 = 5
    THIN_2 = 9
    THIN_3 = 13
    THIN_4 = 15
    THIN_5 = 18
    THIN_6 = 20
    MEDIUM_1 = 25
    MEDIUM_2 = 30
    MEDIUM_3 = 35
    MEDIUM_4 = 40
    MEDIUM_5 = 50
    THICK_1 = 53
    THICK_2 = 60
    THICK_3 = 70
    THICK_4 = 80
    THICK_5 = 90
    THICK_6 = 100
    THICK_7 = 106
    THICK_8 = 120
    THICK_9 = 140
    THICK_10 = 158
    THICK_11 = 200
    THICK_12 = 211

    @staticmethod
    def is_valid(weight: int) -> bool:
        """Check if weight is valid."""
        return weight in [w.value for w in LineWeight]


class Color(Enum):
    """Standard CAD colors."""

    BLACK = (0, 0, 0)
    RED = (255, 0, 0)
    GREEN = (0, 255, 0)
    BLUE = (0, 0, 255)
    YELLOW = (255, 255, 0)
    MAGENTA = (255, 0, 255)
    CYAN = (0, 255, 255)
    WHITE = (255, 255, 255)
    GRAY = (128, 128, 128)
    LIGHT_GRAY = (192, 192, 192)
    DARK_GRAY = (64, 64, 64)
    ORANGE = (255, 165, 0)


Coordinate = Tuple[float, float] | Tuple[float, float, float]
Point = Tuple[float, float, float]  # Always 3D internally


class CADInterface(ABC):
    """Abstract interface for CAD application adapters."""

    default_format = "dwg"  # Of the files that are saved without an extension

    # ========== Connection Management ==========

    @abstractmethod
    def connect(self) -> bool:
        """
        Connect to a CAD application.
        Try to get existing instance first, then start new if needed.

        Returns:
            bool: True if connection successful, False otherwise
        """
        pass

    @abstractmethod
    def disconnect(self) -> bool:
        """
        Disconnect from CAD application.

        Returns:
            bool: True if disconnection successful
        """
        pass

    @abstractmethod
    def is_connected(self) -> bool:
        """
        Check if currently connected to CAD.

        Returns:
            bool: True if connected
        """
        pass

    # ========== Drawing Operations ==========

    @abstractmethod
    def draw_line(
        self,
        start: Coordinate,
        end: Coordinate,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a line from start to end point.

        Args:
            start: Start point (x, y) or (x, y, z)
            end: End point (x, y) or (x, y, z)
            layer: Layer name
            color: Color name or index
            lineweight: Line weight value
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_circle(
        self,
        center: Coordinate,
        radius: float,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a circle.

        Args:
            center: Center point (x, y) or (x, y, z)
            radius: Circle radius
            layer: Layer name
            color: Color name or index
            lineweight: Line weight value
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_arc(
        self,
        center: Coordinate,
        radius: float,
        start_angle: float,
        end_angle: float,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw an arc.

        Args:
            center: Center point
            radius: Arc radius
            start_angle: Start angle in degrees
            end_angle: End angle in degrees
            layer: Layer name
            color: Color name or index
            lineweight: Line weight value
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_rectangle(
        self,
        corner1: Coordinate,
        corner2: Coordinate,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a rectangle from two opposite corners.

        Args:
            corner1: First corner (x, y)
            corner2: Opposite corner (x, y)
            layer: Layer name
            color: Color name or index
            lineweight: Line weight value
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID (may be multiple for rectangle polyline)
        """
        pass

    @abstractmethod
    def draw_polyline(
        self,
        points: List[Coordinate],
        closed: bool = False,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a polyline through multiple points.

        Args:
            points: List of points
            closed: Whether to close the polyline
            layer: Layer name
            color: Color name or index
            lineweight: Line weight value
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_ellipse(
        self,
        center: Coordinate,
        major_axis_end: Coordinate,
        minor_axis_ratio: float,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
    ) -> str:
        """
        Draw an ellipse.

        Args:
            center: Center point
            major_axis_end: End of major axis vector
            minor_axis_ratio: Ratio of minor to major axis (0-1)
            layer: Layer name
            color: Color name or index
            lineweight: Line weight value

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_text(
        self,
        position: Coordinate,
        text: str,
        height: float = 2.5,
        rotation: float = 0.0,
        layer: str = "0",
        color: str | int = "white",
        _skip_refresh: bool = False,
    ) -> str:
        """
        Add text to the drawing.

        Args:
            position: Text position
            text: Text content
            height: Text height
            rotation: Rotation angle in degrees
            layer: Layer name
            color: Color name or index
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_hatch(
        self,
        boundary: List[Coordinate] | str,
        pattern: str = "SOLID",
        scale: float = 1.0,
        angle: float = 0.0,
        color: str | int = "white",
        layer: str = "0",
        _skip_refresh: bool = False,
    ) -> str:
        """
        Create a hatch (filled area) with pattern.

        Args:
            boundary: Points of the polygon to fill, or handle of a closed entity
            pattern: Hatch pattern name (SOLID, ANSI31, etc.)
            scale: Pattern scale
            angle: Pattern angle in degrees
            color: Fill color
            layer: Layer name

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def add_dimension(
        self,
        start: Coordinate,
        end: Coordinate,
        text: Optional[str] = None,
        layer: str = "0",
        color: str | int = "white",
        offset: float = 10.0,
    ) -> str:
        """
        Add a dimension annotation.

        Args:
            start: Start point
            end: End point
            text: Optional custom text
            layer: Layer name
            color: Color name or index
            offset: Distance to offset the dimension line from the edge (default: 10.0)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_spline(
        self,
        points: List[Coordinate],
        closed: bool = False,
        degree: int = 3,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a spline curve through points.

        Args:
            points: List of control points (minimum 2)
            closed: Whether the spline should be closed
            degree: Degree of the spline (only 3 = cubic)
            layer: Layer name
            color: Color name or index
            lineweight: Line weight value
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_leader(
        self,
        points: List[Coordinate],
        text: Optional[str] = None,
        text_height: float = 2.5,
        layer: str = "0",
        color: str | int = "white",
        leader_type: str = "line_with_arrow",
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a leader (dimension leader line) with optional text annotation.

        Args:
            points: List of control points (minimum 2 for simple, multiple for multi-arrow)
            text: Optional annotation text
            text_height: Height of annotation text (default: 2.5)
            layer: Layer name
            color: Color name or index
            leader_type: Type of leader:
                - "line_with_arrow": Straight lines with arrow (default)
                - "line_no_arrow": Straight lines without arrow
                - "spline_with_arrow": Smooth spline with arrow
                - "spline_no_arrow": Smooth spline without arrow
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_mleader(
        self,
        base_point: Coordinate,
        leader_groups: List[List[Coordinate]],
        text: Optional[str] = None,
        text_height: float = 2.5,
        layer: str = "0",
        color: str | int = "white",
        arrow_style: str = "_ARROW",
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a multi-leader with multiple arrow lines pointing to same annotation.

        Args:
            base_point: Base point where annotation text is placed
            leader_groups: List of leader line paths, each with 2+ points
                Example: [[(0,0), (10,10)], [(0,0), (20,-5)], [(0,0), (15,20)]]
            text: Optional annotation text
            text_height: Height of annotation text (default: 2.5)
            layer: Layer name
            color: Color name or index
            arrow_style: Arrow head style (default: "_ARROW")
                Supported: "_ARROW", "_DOT", "_CLOSED_FILLED", "_OBLIQUE", "_OPEN", etc.
            _skip_refresh: Internal flag to skip view refresh (used for batch operations)

        Returns:
            str: Entity handle/ID
        """
        pass

    @abstractmethod
    def draw_table(
        self,
        insertion_point: Coordinate,
        num_rows: int,
        num_cols: int,
        row_height: float,
        col_width: float,
        data: Optional[List[List[str]]] = None,
        title: Optional[str] = None,
        headers: Optional[List[str]] = None,
        layer: str = "0",
        color: str | int = "white",
        _skip_refresh: bool = False,
    ) -> str:
        """
        Draw a table at the insertion point, setting values for cells.

        Args:
            insertion_point: Insertion coordinate (x, y) or (x, y, z)
            num_rows: Number of rows
            num_cols: Number of columns
            row_height: Default row height
            col_width: Default column width
            data: 2D list of strings containing cell contents for data cells
            title: Table title (first row)
            headers: Column headers (second row)
            layer: Layer name
            color: Color name or index
            _skip_refresh: Internal flag to skip view refresh

        Returns:
            str: Entity handle/ID
        """
        pass

    # ========== Array Operations ==========

    @abstractmethod
    def create_rectangular_array(
        self,
        handles: List[str],
        rows: int,
        columns: int,
        row_spacing: float,
        column_spacing: float,
    ) -> List[str]:
        """
        Create a rectangular array of entities.

        Args:
            handles: Entity handles to array
            rows: Number of rows
            columns: Number of columns
            row_spacing: Distance between rows
            column_spacing: Distance between columns

        Returns:
            List[str]: Handles of all created copies
        """
        pass

    @abstractmethod
    def create_polar_array(
        self,
        handles: List[str],
        center_x: float,
        center_y: float,
        count: int,
        angle_to_fill: float = 360.0,
        rotate_items: bool = True,
    ) -> List[str]:
        """
        Create a polar (circular) array of entities.

        Args:
            handles: Entity handles to array
            center_x: X coordinate of rotation center
            center_y: Y coordinate of rotation center
            count: Number of items in the array
            angle_to_fill: Total angle to fill (default: 360 degrees)
            rotate_items: Whether to rotate items as they are copied

        Returns:
            List[str]: Handles of all created copies
        """
        pass

    @abstractmethod
    def create_path_array(
        self,
        handles: List[str],
        path_points: List[Coordinate],
        count: int,
        align_items: bool = True,
    ) -> List[str]:
        """
        Create an array of entities along a path.

        Args:
            handles: Entity handles to array
            path_points: Points defining the path
            count: Number of items in the array
            align_items: Whether to align items to path direction

        Returns:
            List[str]: Handles of all created copies
        """
        pass

    # ========== Layer Management ==========

    @abstractmethod
    def create_layer(
        self,
        name: str,
        color: str | int = "white",
        lineweight: int = 0,
    ) -> bool:
        """
        Create a new layer.

        Args:
            name: Layer name
            color: Layer color
            lineweight: Layer lineweight

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def create_missing_layers(
        self, layers: List[Tuple[str, str, int]]
    ) -> Dict[str, List[str]]:
        """Create several layers (name, color, lineweight). Existing ones do not change."""
        pass

    @abstractmethod
    def set_current_layer(self, name: str) -> bool:
        """
        Set the active/current layer.

        Args:
            name: Layer name

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def get_current_layer(self) -> str:
        """
        Get the name of the current active layer.

        Returns:
            str: Layer name
        """
        pass

    @abstractmethod
    def list_layers(self) -> List[str]:
        """
        Get list of all layers in the drawing.

        Returns:
            List[str]: Layer names
        """
        pass

    @abstractmethod
    def rename_layer(self, old_name: str, new_name: str) -> bool:
        """
        Rename an existing layer.

        Args:
            old_name: Current layer name
            new_name: New layer name

        Returns:
            bool: True if successful

        Raises:
            LayerError: If layer not found or cannot be renamed
        """
        pass

    @abstractmethod
    def delete_layer(self, name: str) -> bool:
        """
        Delete a layer from the drawing.
        Cannot delete layer 0 (standard layer).

        Args:
            name: Layer name to delete

        Returns:
            bool: True if successful

        Raises:
            LayerError: If layer not found, is in use, or cannot be deleted
        """
        pass

    @abstractmethod
    def purge_layers(self) -> Dict[str, Any]:
        """
        Delete every unused layer.

        Returns:
            Dict: "purged" names and "kept" names for each reason

        Raises:
            CADBusyError: If the CAD stays busy
        """
        pass

    @abstractmethod
    def turn_layer_on(self, name: str) -> bool:
        """
        Turn on (make visible) a layer.

        Args:
            name: Layer name

        Returns:
            bool: True if successful

        Raises:
            LayerError: If layer not found
        """
        pass

    @abstractmethod
    def turn_layer_off(self, name: str) -> bool:
        """
        Turn off (hide) a layer.

        Args:
            name: Layer name

        Returns:
            bool: True if successful

        Raises:
            LayerError: If layer not found
        """
        pass

    @abstractmethod
    def is_layer_on(self, name: str) -> bool:
        """
        Check if a layer is visible (turned on).

        Args:
            name: Layer name

        Returns:
            bool: True if layer is on, False if off

        Raises:
            LayerError: If layer not found
        """
        pass

    @abstractmethod
    def set_layer_color(self, layer_name: str, color: str | int) -> bool:
        """
        Set the color of a layer.

        Args:
            layer_name: Name of the layer to modify
            color: Color name (from COLOR_MAP) or ACI index (1-255)

        Returns:
            bool: True if successful

        Raises:
            LayerError: If layer not found
            ColorError: If color is invalid
        """
        pass

    @abstractmethod
    def set_entities_color_bylayer(self, handles: List[str]) -> Dict[str, Any]:
        """
        Set entities to use their layer's color (ByLayer).

        Args:
            handles: List of entity handles to modify

        Returns:
            dict: Result summary with counts and details

        Raises:
            CADOperationError: If operation fails
        """
        pass

    # ========== File Operations ==========

    @abstractmethod
    def save_drawing(
        self,
        filepath: str = "",
        filename: str = "",
        format: str = "",
        paper: str = "",
        overwrite: bool = False,
    ) -> Optional[str]:
        """
        Save the current drawing to a file.

        Args:
            filepath: Full path where to save (e.g., 'C:/drawings/myfile.dwg')
            filename: Just the filename (e.g., 'myfile.dwg'). Uses configured output directory
            format: File format: dwg, dxf or pdf. By default, the one of the drawing
            paper: Paper size for pdf, from A4 to A0, to fit the drawing. By default, a
                layout keeps its own at its real scale, and the model is fitted to A3
            overwrite: Whether to replace another drawing. A PDF is always replaced

        Returns:
            Path of the file written, or None if the save failed

        Raises:
            CADOperationError: If the format is unknown, the file was not written, or it
                would replace another drawing

        Note:
            - If both filepath and filename provided, filepath takes precedence
            - If only filename provided, saved to config output directory
            - If neither provided, the drawing is saved in its own file. If it has none,
              in the output directory with its current name
        """
        pass

    @abstractmethod
    def open_drawing(self, filepath: str) -> bool:
        """
        Open an existing drawing file.

        Args:
            filepath: Path to the drawing file

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def new_drawing(self) -> bool:
        """
        Create a new blank drawing.

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def close_drawing(self, save_changes: Optional[bool] = None) -> bool:
        """
        Close the current drawing.

        Args:
            save_changes: Whether to save changes before closing. By default, it is an
                error to have any

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def get_open_drawings(self) -> list:
        """
        Get list of all open drawing filenames.

        Returns:
            list: Drawing names (e.g., ["drawing1.dwg", "drawing2.dwg"])
        """
        pass

    @abstractmethod
    def switch_drawing(self, drawing_name: str) -> bool:
        """
        Switch to a different open drawing.

        Args:
            drawing_name: Name of the drawing to switch to

        Returns:
            bool: True if successful
        """
        pass

    # ========== View Management ==========

    @abstractmethod
    def zoom_extents(self) -> bool:
        """
        Zoom to show all entities in view.

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def zoom_window(self, corner1: Coordinate, corner2: Coordinate) -> None:
        """Zoom to the rectangle between two corners. Raises on failure."""
        pass

    @abstractmethod
    def zoom_center(self, center: Coordinate, height: Optional[float] = None) -> None:
        """Center the view on a point, with an optional view height. Raises on failure."""
        pass

    @abstractmethod
    def set_view_preset(self, preset: str) -> None:
        """Look at the model from a standard direction. Raises on failure."""
        pass

    @abstractmethod
    def set_visual_style(self, style: str) -> None:
        """Request a visual style. Raises if it cannot be sent."""
        pass

    @abstractmethod
    def refresh_view(self) -> bool:
        """
        Refresh/redraw the current view.

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def get_screenshot(self) -> Dict[str, str]:
        """
        Capture a screenshot of the CAD application window.

        Returns:
            Dictionary with ``path``, where the image is
        """
        pass

    # ========== Entity Management ==========

    @abstractmethod
    def delete_entity(self, handle: str) -> bool:
        """
        Delete an entity by its handle.

        Args:
            handle: Entity handle/ID

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def get_entity_properties(self, handle: str) -> Dict[str, Any]:
        """
        Get properties of an entity.

        Args:
            handle: Entity handle/ID

        Returns:
            Dict: Entity properties
        """
        pass

    @abstractmethod
    def set_entity_properties(self, handle: str, properties: Dict[str, Any]) -> bool:
        """
        Modify entity properties.

        Args:
            handle: Entity handle/ID
            properties: Properties to set

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def audit_drawing(self) -> Dict[str, Any]:
        """
        Look for zero-length entities, duplicates and entities on layer 0.

        Returns:
            Dict: Number of entities checked and the handles found by each check

        Raises:
            CADBusyError: If the CAD stays busy
        """
        pass

    @abstractmethod
    def attach_xref(
        self,
        filepath: str,
        insertion_point: Coordinate,
        scale: float = 1.0,
        rotation: float = 0.0,
        name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Attach a DWG file as an external reference.

        Returns:
            Dict: name, path and handle of the insertion
        """
        pass

    @abstractmethod
    def attach_image(
        self,
        filepath: str,
        insertion_point: Coordinate,
        width: float,
        rotation: float = 0.0,
    ) -> Dict[str, Any]:
        """
        Attach an image file, with its width in drawing units.

        Returns:
            Dict: path, handle, width and height
        """
        pass

    @abstractmethod
    def list_xrefs(self) -> List[Dict[str, Any]]:
        """
        Return the external references of the drawing.

        Returns:
            List: name, path, file_found and loaded of each one
        """
        pass

    @abstractmethod
    def reload_xref(self, name: str) -> Dict[str, Any]:
        """
        Read the file of an external reference again.

        Returns:
            Dict: Its state, as in list_xrefs
        """
        pass

    @abstractmethod
    def detach_xref(self, name: str) -> str:
        """
        Remove an external reference and all its insertions.

        Returns:
            str: Its name
        """
        pass

    @abstractmethod
    def get_drawing_summary(self) -> Dict[str, Any]:
        """
        Describe the drawing.

        Returns:
            Dict: name, units, metres, space, extents, entities, types and layers
        """
        pass

    @abstractmethod
    def find_outlines_at(self, x: float, y: float) -> List[str]:
        """
        Return the closed polylines and circles around a point.

        Returns:
            List: Handles of the entities
        """
        pass

    @abstractmethod
    def find_intersections(
        self, handles: Optional[List[str]] = None, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Find where some entities cross or touch each other.

        Returns:
            Dict: compared (number of entities), points (point and handles of each one)
            and skipped (reason -> handles)
        """
        pass

    @abstractmethod
    def find_snap_points(
        self, x: float, y: float, tolerance: float
    ) -> List[Dict[str, Any]]:
        """
        Return the ends, midpoints and centers near a point, first the nearest ones.

        Returns:
            List: kind, point, distance and handles of each one
        """
        pass

    @abstractmethod
    def measure_envelope(
        self,
        handle: str,
        windows: Optional[str] = None,
        metres: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Measure the sides of a closed outline, and the windows on each one.

        Args:
            handle: Closed polyline or circle
            windows: Layer with the windows (optional)
            metres: Length of a drawing unit, if the one of the drawing is not right

        Returns:
            Dict: metres, area and walls in drawing units (see
            adapters.envelope.measure_walls) and skipped (reason -> handles)
        """
        pass

    @abstractmethod
    def reading_copy(self) -> Any:
        """
        Return an adapter to read the whole drawing. Its changes would be lost.

        Asking a CAD for each object takes a minute in a large drawing.
        """
        pass

    @abstractmethod
    def get_plan(self, layout: Optional[str] = None) -> Dict[str, Any]:
        """
        Return model space as shapes that a web page can draw.

        Args:
            layout: Name of a layout, to return it instead of the model.

        Returns:
            Dict: See adapters.dxf.web_plan.build_plan
        """
        pass

    @abstractmethod
    def offset_entity(
        self, handle: str, distance: float, side: Union[str, Tuple[float, float]]
    ) -> List[str]:
        """
        Draw a parallel line, arc, circle or polyline.

        Args:
            handle: Entity to follow
            distance: Distance to it
            side: "in" or "out" for closed entities and arcs, or a point of that side

        Returns:
            List[str]: Handles of the new entities
        """
        pass

    @abstractmethod
    def connect_lines(
        self,
        first: str,
        second: str,
        radius: float = 0.0,
        distances: Optional[Tuple[float, float]] = None,
    ) -> Optional[str]:
        """
        Trim or extend two lines to their corner, and round it or cut it.

        Args:
            first: Handle of a line
            second: Handle of the other line
            radius: Radius of the arc, 0 for a sharp corner
            distances: Distance to the cut in each line, instead of an arc

        Returns:
            Optional[str]: Handle of the new arc or line, if any
        """
        pass

    @abstractmethod
    def explode_entities(self, handles: List[str]) -> Dict[str, Any]:
        """
        Replace blocks and polylines by their parts.

        Returns:
            Dict: exploded (handle -> handles of its parts) and skipped (reason ->
                handles)
        """
        pass

    @abstractmethod
    def match_properties(self, source: str, targets: List[str]) -> Dict[str, Any]:
        """
        Give some entities the layer, color, linetype and lineweight of another.

        Returns:
            Dict: changed (handles) and skipped (reason -> handles)
        """
        pass

    @abstractmethod
    def trim_entity(
        self, handle: str, limits: List[str], x: float, y: float
    ) -> List[str]:
        """
        Remove the part of an entity at a point, up to the limits at both sides.

        Returns:
            List[str]: Handles of what is left, one or two entities
        """
        pass

    @abstractmethod
    def extend_entity(
        self,
        handle: str,
        limits: List[str],
        near: Optional[Tuple[float, float]] = None,
    ) -> str:
        """
        Extend an end of an entity up to the first limit that it finds.

        Args:
            handle: Line, arc or open polyline to extend
            limits: Handles of the entities to reach
            near: Point near the end to extend, by default the closest to the limits

        Returns:
            str: Handle of the entity
        """
        pass

    @abstractmethod
    def join_entities(self, handles: List[str], tolerance: float) -> Dict[str, Any]:
        """
        Join lines, arcs and open polylines into a single polyline.

        Returns:
            Dict: handle and closed
        """
        pass

    @abstractmethod
    def draw_boundary(
        self, x: float, y: float, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Draw a closed polyline along the lines around a point of model space.

        Returns:
            Dict: handle, area and loose_ends
        """
        pass

    @abstractmethod
    def label_outlines(
        self,
        handles: List[str],
        height: Optional[float] = None,
        layer: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Write the name and the area of closed outlines inside them.

        Returns:
            Dict: labels (outline -> handle), height and skipped (reason -> handles)
        """
        pass

    @abstractmethod
    def dimension_outlines(
        self,
        handles: List[str],
        by_side: bool = False,
        offset: Optional[float] = None,
        height: Optional[float] = None,
        layer: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Dimension the overall size or each straight side of closed outlines.

        Returns:
            Dict: dimensions (outline -> handles), arcs (outline -> sides left out) and
            skipped (reason -> handles)
        """
        pass

    @abstractmethod
    def measure_areas(
        self, handles: Optional[List[str]] = None, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Measure closed entities, given by handle or by their layer.

        Args:
            handles: Entities to measure
            layer: Layer to measure instead

        Returns:
            Dict: units, metres (length of a unit), items and skipped
        """
        pass

    @abstractmethod
    def set_entity_metadata(
        self, handles: List[str], values: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Add custom data to entities, saved in the drawing.

        Args:
            handles: Entities to change
            values: Data to add. None or "" deletes a key

        Returns:
            Dict: metadata (handle -> data) and skipped (reason -> handles)
        """
        pass

    @abstractmethod
    def get_entity_metadata(self, handles: List[str]) -> Dict[str, Any]:
        """
        Return the custom data of some entities.

        Args:
            handles: Entities to read

        Returns:
            Dict: metadata (handle -> data) and skipped (reason -> handles)
        """
        pass

    @abstractmethod
    def find_text_entities(
        self,
        search_pattern: str,
        layer: Optional[str] = None,
        case_sensitive: bool = False,
        use_regex: bool = False,
        handles: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Find text in TEXT, MTEXT and block attributes.

        Args:
            search_pattern: Text or regular expression to look for
            layer: Only entities on this layer
            case_sensitive: Whether upper and lower case must match
            use_regex: Whether search_pattern is a regular expression
            handles: Only these entities

        Returns:
            Dict: "matches" and "skipped" texts
        """
        pass

    @abstractmethod
    def replace_text_entities(
        self,
        search_pattern: str,
        replacement: str,
        layer: Optional[str] = None,
        case_sensitive: bool = False,
        use_regex: bool = False,
        handles: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Replace text in TEXT, MTEXT and block attributes.

        Args:
            search_pattern: Text or regular expression to look for
            replacement: New text
            layer: Only entities on this layer
            case_sensitive: Whether upper and lower case must match
            use_regex: Whether search_pattern is a regular expression
            handles: Only these entities

        Returns:
            Dict: "matches" (changed) and "skipped" texts
        """
        pass

    # ========== AutoLISP ==========

    @abstractmethod
    def run_lisp(self, code: str, timeout: float = 60) -> Dict[str, Any]:
        """
        Run AutoLISP code in the active drawing.

        Args:
            code: One or more expressions
            timeout: Seconds to wait before cancelling it

        Returns:
            Dict: "success" and "value", or "error"
        """
        pass

    # ========== User Interaction ==========

    @abstractmethod
    def prompt_point(
        self, prompt: str, base_point: Optional[Coordinate] = None, timeout: float = 60
    ) -> Dict[str, Any]:
        """
        Ask the person at the CAD for a point.

        Args:
            prompt: Message shown in the CAD
            base_point: Point to draw a rubber band line from
            timeout: Seconds to wait before cancelling the request

        Returns:
            Dict: The answer, or why there is none
        """
        pass

    @abstractmethod
    def prompt_distance(
        self, prompt: str, base_point: Optional[Coordinate] = None, timeout: float = 60
    ) -> Dict[str, Any]:
        """
        Ask the person at the CAD for a distance.

        Args:
            prompt: Message shown in the CAD
            base_point: Point to draw a rubber band line from
            timeout: Seconds to wait before cancelling the request

        Returns:
            Dict: The answer, or why there is none
        """
        pass

    @abstractmethod
    def prompt_string(self, prompt: str, timeout: float = 60) -> Dict[str, Any]:
        """
        Ask the person at the CAD for a text.

        Args:
            prompt: Message shown in the CAD
            timeout: Seconds to wait before cancelling the request

        Returns:
            Dict: The answer, or why there is none
        """
        pass

    @abstractmethod
    def prompt_entity(self, prompt: str, timeout: float = 60) -> Dict[str, Any]:
        """
        Ask the person at the CAD for an entity.

        Args:
            prompt: Message shown in the CAD
            timeout: Seconds to wait before cancelling the request

        Returns:
            Dict: The answer, or why there is none
        """
        pass

    # ========== Entity Selection ==========

    @abstractmethod
    def select_by_color(self, color: str | int) -> List[str]:
        """
        Select all entities of a specific color.

        Args:
            color: Color name or index

        Returns:
            List[str]: List of entity handles
        """
        pass

    @abstractmethod
    def select_by_layer(self, layer_name: str) -> List[str]:
        """
        Select all entities on a specific layer.

        Args:
            layer_name: Layer name

        Returns:
            List[str]: List of entity handles
        """
        pass

    @abstractmethod
    def select_by_type(self, entity_type: str) -> List[str]:
        """
        Select all entities of a specific type.

        Args:
            entity_type: Types separated by commas: DXF names (LWPOLYLINE), CAD names
                (AcDbPolyline) or common names (polyline)

        Returns:
            List[str]: List of entity handles
        """
        pass

    # ========== Block Creation ==========

    @abstractmethod
    def create_block_from_entities(
        self,
        block_name: str,
        entity_handles: List[str],
        insertion_point: Coordinate = (0.0, 0.0, 0.0),
        description: str = "",
    ) -> Dict[str, Any]:
        """
        Create a block from specified entities.

        Args:
            block_name: Name for the new block
            entity_handles: List of entity handles to include in block
            insertion_point: Base point for block definition (default: 0,0,0)
            description: Optional block description

        Returns:
            Dict[str, Any]: Dictionary with operation status and details
                - success: bool
                - block_name: str
                - total_handles: int
                - entities_added: int
                - failed_handles: List[str]
                - insertion_point: Tuple[float, float, float]
        """
        pass

    @abstractmethod
    def create_block_from_selection(
        self,
        block_name: str,
        insertion_point: Coordinate = (0.0, 0.0, 0.0),
        description: str = "",
    ) -> Dict[str, Any]:
        """
        Create a block from currently selected entities.

        Args:
            block_name: Name for the new block
            insertion_point: Base point for block definition (default: 0,0,0)
            description: Optional block description

        Returns:
            Dict[str, Any]: Dictionary with operation status and details
                - success: bool
                - block_name: str
                - entities_added: int
                - insertion_point: Tuple[float, float, float]
        """
        pass

    # ========== Entity Manipulation ==========

    @abstractmethod
    def move_entities(
        self, handles: List[str], offset_x: float, offset_y: float
    ) -> Dict[str, Any]:
        """
        Move entities by an offset.

        Args:
            handles: List of entity handles
            offset_x: X offset
            offset_y: Y offset

        Returns:
            Dict with ``changed`` (handles) and ``skipped`` (reason to handles)
        """
        pass

    @abstractmethod
    def rotate_entities(
        self, handles: List[str], center_x: float, center_y: float, angle: float
    ) -> Dict[str, Any]:
        """
        Rotate entities around a point.

        Args:
            handles: List of entity handles
            center_x: Rotation center X
            center_y: Rotation center Y
            angle: Rotation angle in degrees

        Returns:
            Dict with ``changed`` (handles) and ``skipped`` (reason to handles)
        """
        pass

    @abstractmethod
    def scale_entities(
        self, handles: List[str], center_x: float, center_y: float, scale_factor: float
    ) -> Dict[str, Any]:
        """
        Scale entities around a point.

        Args:
            handles: List of entity handles
            center_x: Scale center X
            center_y: Scale center Y
            scale_factor: Scale factor

        Returns:
            Dict with ``changed`` (handles) and ``skipped`` (reason to handles)
        """
        pass

    @abstractmethod
    def copy_entities(self, handles: List[str]) -> Dict[str, Any]:
        """
        Copy entities to clipboard.

        Args:
            handles: List of entity handles

        Returns:
            Dict with ``changed`` (handles) and ``skipped`` (reason to handles)
        """
        pass

    @abstractmethod
    def paste_entities(self, base_point_x: float, base_point_y: float) -> List[str]:
        """
        Paste entities from clipboard.

        Args:
            base_point_x: Base point X for pasting
            base_point_y: Base point Y for pasting

        Returns:
            List[str]: Handles of pasted entities
        """
        pass

    @abstractmethod
    def change_entity_color(
        self, handles: List[str], color: str | int
    ) -> Dict[str, Any]:
        """
        Change color of entities.

        Args:
            handles: List of entity handles
            color: Color name or index

        Returns:
            Dict with ``changed`` (handles) and ``skipped`` (reason to handles)
        """
        pass

    @abstractmethod
    def change_entity_layer(
        self, handles: List[str], layer_name: str
    ) -> Dict[str, Any]:
        """
        Move entities to a different layer.

        Args:
            handles: List of entity handles
            layer_name: Target layer name

        Returns:
            Dict with ``changed`` (handles) and ``skipped`` (reason to handles)
        """
        pass

    # ========== Undo/Redo ==========

    @abstractmethod
    def undo(self, count: int = 1) -> bool:
        """
        Undo last action(s).

        Args:
            count: Number of operations to undo (default: 1)

        Returns:
            bool: True if successful
        """
        pass

    @abstractmethod
    def redo(self, count: int = 1) -> bool:
        """
        Redo last undone action(s).

        Args:
            count: Number of operations to redo (default: 1)

        Returns:
            bool: True if successful
        """
        pass

    # ========== Layouts ==========

    @abstractmethod
    def list_layouts(self) -> List[Dict[str, Any]]:
        """Return the layouts, with ``name``, ``active`` and ``model``."""
        pass

    @abstractmethod
    def activate_layout(self, name: str) -> None:
        """Go to a layout, or to the model with "Model"."""
        pass

    @abstractmethod
    def delete_layout(self, name: str) -> None:
        """Delete a layout with everything on it."""
        pass

    @abstractmethod
    def create_layout(
        self,
        name: str,
        paper: str = "A3",
        orientation: str = "landscape",
        scale: str = "1:50",
        title: Optional[Dict[str, str]] = None,
        center: Optional[Tuple[float, float]] = None,
        unit: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a sheet with a frame, a title block and the drawing at a scale."""
        pass

    @abstractmethod
    def add_viewport(
        self,
        name: str,
        rect: Any,
        scale: str = "1:50",
        center: Optional[Tuple[float, float]] = None,
        unit: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Show the model in a rectangle of a layout, at a scale."""
        pass

    @abstractmethod
    def add_titleblock(self, name: str, fields: Dict[str, str]) -> None:
        """Draw the title block of a layout."""
        pass

    # ========== Utility Methods ==========

    @staticmethod
    def normalize_coordinate(coord: Coordinate) -> Point:
        """
        Normalize a coordinate to 3D point (x, y, z).

        Args:
            coord: 2D or 3D coordinate

        Returns:
            Point: 3D point with z=0 if not provided
        """
        if len(coord) == 2:
            return (float(coord[0]), float(coord[1]), 0.0)
        elif len(coord) == 3:
            return (float(coord[0]), float(coord[1]), float(coord[2]))
        else:
            raise ValueError(f"Invalid coordinate: {coord}")

    def validate_lineweight(self, weight: int) -> int:
        """
        Validate and return a proper lineweight value.

        Args:
            weight: Proposed lineweight

        Returns:
            int: Valid lineweight (or default if invalid)
        """
        if LineWeight.is_valid(weight):
            return weight
        # Return default thin line if invalid
        return LineWeight.THIN.value
