"""
Manipulation mixin for AutoCAD adapter.

Handles entity manipulation operations (move, rotate, scale, copy, paste, arrays).
"""

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Tuple

import win32com.client

from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.constants import color_index

logger = logging.getLogger(__name__)


class ManipulationMixin:
    """Mixin for entity manipulation operations."""

    if TYPE_CHECKING:
        # Tell type checker this mixin is used with CADAdapterProtocol
        from multicad_mcp.core import Coordinate, Point

        _clipboard: Tuple[Tuple[str, str], List[str]]  # Drawing and handles

        def _validate_connection(self) -> None: ...
        def _get_document(self, operation: str = "operation") -> Any: ...
        def _get_application(self, operation: str = "operation") -> Any: ...
        def _to_variant_array(self, point: Point) -> Any: ...
        def _to_radians(self, degrees: float) -> float: ...
        def _objects_to_variant_array(self, objects: List[Any]) -> Any: ...
        def _for_each(
            self, document: Any, handles: List[str], operation: str, action: Any
        ) -> Dict[str, Any]: ...
        def refresh_view(self) -> bool: ...

    def _edit(self, handles: List[str], operation: str, action: Any) -> Dict[str, Any]:
        """Change some entities. Return which ones changed, and why the others did not."""
        document = self._get_document(operation)
        found = self._for_each(document, handles, operation, action)
        self.refresh_view()
        return {"changed": list(found["metadata"]), "skipped": found["skipped"]}

    def move_entities(
        self, handles: List[str], offset_x: float, offset_y: float
    ) -> Dict[str, Any]:
        """Move some entities by an offset, in drawing units."""
        start = self._to_variant_array((0.0, 0.0, 0.0))
        end = self._to_variant_array((offset_x, offset_y, 0.0))
        return self._edit(handles, "move", lambda entity: entity.Move(start, end))

    def rotate_entities(
        self, handles: List[str], center_x: float, center_y: float, angle: float
    ) -> Dict[str, Any]:
        """Rotate some entities around a point, with the angle in degrees."""
        center = self._to_variant_array((center_x, center_y, 0.0))
        radians = self._to_radians(angle)
        return self._edit(
            handles, "rotate", lambda entity: entity.Rotate(center, radians)
        )

    def scale_entities(
        self, handles: List[str], center_x: float, center_y: float, scale_factor: float
    ) -> Dict[str, Any]:
        """Scale some entities from a point."""
        center = self._to_variant_array((center_x, center_y, 0.0))
        return self._edit(
            handles, "scale", lambda entity: entity.ScaleEntity(center, scale_factor)
        )

    def copy_entities(self, handles: List[str]) -> Dict[str, Any]:
        """Remember some entities, to paste them in this or in another open drawing."""
        document = self._get_document("copy")
        found = self._for_each(document, handles, "copy", lambda entity: None)
        copied = list(found["metadata"])
        self._clipboard = ((document.FullName, document.Name), copied)
        return {"changed": copied, "skipped": found["skipped"]}

    def paste_entities(self, base_point_x: float, base_point_y: float) -> List[str]:
        """Paste the copied entities with their lower left corner at a point.

        Returns:
            Handles of the new entities.

        Raises:
            CADOperationError: If there is nothing to paste.
        """
        source_id, handles = self._clipboard
        if not handles:
            raise CADOperationError("paste", "nothing has been copied")
        document = self._get_document("paste")
        drawings = self._get_application("paste").Documents
        source = next((d for d in drawings if (d.FullName, d.Name) == source_id), None)
        if source is None:
            raise CADOperationError("paste", f"{source_id[1]} is not open anymore")
        found = self._for_each(source, handles, "paste", lambda entity: entity)
        if found["skipped"]:
            raise CADOperationError(
                "paste", "some copied entities do not exist anymore"
            )

        copies: List[Any] = []
        document.StartUndoMark()
        try:
            pasted = source.CopyObjects(
                self._objects_to_variant_array(list(found["metadata"].values())),
                document.ModelSpace,
            )
            # The new entities, and then which original each one comes from
            copies = [win32com.client.Dispatch(entity) for entity in pasted[0]]
            start = self._to_variant_array(self._lower_left(copies))
            end = self._to_variant_array((base_point_x, base_point_y, 0.0))
            for entity in copies:
                entity.Move(start, end)
        except Exception as e:
            for entity in copies:
                entity.Delete()
            raise CADOperationError("paste", str(e)) from e
        finally:
            document.EndUndoMark()
        self.refresh_view()
        return [str(entity.Handle) for entity in copies]

    @staticmethod
    def _lower_left(entities: List[Any]) -> Tuple[float, float, float]:
        """Return the lower left corner of some entities, without the infinite lines."""
        corners = []
        for entity in entities:
            try:
                low, high = entity.GetBoundingBox()
            except Exception:
                continue  # AutoCAD has no box for them, and BricsCAD an inverted one
            if low[0] <= high[0]:
                corners.append(low)
        if not corners:
            raise ValueError("infinite lines have no corner to place them")
        return min(c[0] for c in corners), min(c[1] for c in corners), 0.0

    def change_entity_color(
        self, handles: List[str], color: str | int
    ) -> Dict[str, Any]:
        """Change the color of some entities, by its name or its ACI number."""
        index = color_index(color)

        def paint(entity: Any) -> None:
            entity.Color = index

        return self._edit(handles, "set_color", paint)

    def change_entity_layer(
        self, handles: List[str], layer_name: str
    ) -> Dict[str, Any]:
        """Move some entities to a layer, created if needed."""
        layers = self._get_document("set_layer").Layers
        try:
            layers.Item(layer_name)
        except Exception:
            layers.Add(layer_name)

        def change(entity: Any) -> None:
            entity.Layer = layer_name

        return self._edit(handles, "set_layer", change)

    def create_rectangular_array(
        self,
        handles: List[str],
        rows: int,
        columns: int,
        row_spacing: float,
        column_spacing: float,
    ) -> List[str]:
        """Create a rectangular grid of copies of the specified entities.

        The original entities remain at row 0, column 0. Copies are created for
        all other grid positions.

        Args:
            handles: List of entity handle strings to array.
            rows: Number of rows in the grid.
            columns: Number of columns in the grid.
            row_spacing: Distance between rows (drawing units, Y direction).
            column_spacing: Distance between columns (drawing units, X direction).

        Returns:
            List of handle strings for the newly created copy entities.
        """
        try:
            self._validate_connection()
            document = self._get_document("create_rectangular_array")

            new_handles = []
            for handle in handles:
                try:
                    entity = document.HandleToObject(handle)

                    # Create copies in a grid pattern
                    for row in range(rows):
                        for col in range(columns):
                            # Skip the original position (0, 0)
                            if row == 0 and col == 0:
                                continue

                            # Calculate offset for this position
                            offset_x = col * column_spacing
                            offset_y = row * row_spacing

                            # Copy the entity
                            copied_entity = entity.Copy()

                            # Move to the correct position
                            from_point = self._to_variant_array((0.0, 0.0, 0.0))
                            to_point = self._to_variant_array((offset_x, offset_y, 0.0))
                            copied_entity.Move(from_point, to_point)

                            # Get handle of copied entity
                            new_handles.append(copied_entity.Handle)

                            logger.debug(
                                f"Created array copy at row {row}, col {col} for entity {handle}"
                            )

                except Exception as e:
                    logger.warning(
                        f"Failed to create array copies for entity {handle}: {e}"
                    )

            logger.info(
                f"Created rectangular array: {len(new_handles)} copies "
                f"({rows}x{columns} grid)"
            )
            self.refresh_view()
            return new_handles
        except Exception as e:
            logger.error(f"Failed to create rectangular array: {e}")
            return []

    def create_polar_array(
        self,
        handles: List[str],
        center_x: float,
        center_y: float,
        count: int,
        angle_to_fill: float = 360.0,
        rotate_items: bool = True,
    ) -> List[str]:
        """Create a circular array of copies of the specified entities around a centre.

        The original entities remain at their position (angle 0). Copies are placed
        at evenly-spaced angular intervals within ``angle_to_fill``.

        Args:
            handles: List of entity handle strings to array.
            center_x: X coordinate of the array centre (drawing units).
            center_y: Y coordinate of the array centre (drawing units).
            count: Total number of items in the array (including the original).
            angle_to_fill: Total arc angle to distribute copies over (default: 360.0°).
            rotate_items: When True, each copy is also rotated to face outward.

        Returns:
            List of handle strings for the newly created copy entities.
        """
        try:
            self._validate_connection()
            document = self._get_document("create_polar_array")

            new_handles = []
            center_point = self._to_variant_array((center_x, center_y, 0.0))

            # Calculate angle increment
            angle_increment = angle_to_fill / count

            for handle in handles:
                try:
                    entity = document.HandleToObject(handle)

                    # Create copies at each angle
                    for i in range(1, count):  # Skip first (original position)
                        angle = i * angle_increment

                        # Copy the entity
                        copied_entity = entity.Copy()

                        # Rotate around center point
                        radians = self._to_radians(angle)
                        copied_entity.Rotate(center_point, radians)

                        # Optionally rotate the items themselves
                        if not rotate_items:
                            # Rotate back to original orientation
                            copied_entity.Rotate(center_point, -radians)

                        # Get handle of copied entity
                        new_handles.append(copied_entity.Handle)

                        logger.debug(
                            f"Created polar array copy at {angle}° for entity {handle}"
                        )

                except Exception as e:
                    logger.warning(
                        f"Failed to create polar array copies for entity {handle}: {e}"
                    )

            logger.info(
                f"Created polar array: {len(new_handles)} copies "
                f"({count} items, {angle_to_fill}°)"
            )
            self.refresh_view()
            return new_handles
        except Exception as e:
            logger.error(f"Failed to create polar array: {e}")
            return []

    def create_path_array(
        self,
        handles: List[str],
        path_points: List,
        count: int,
        align_items: bool = True,
    ) -> List[str]:
        """Create copies of entities distributed evenly along a polyline path.

        The original entities remain at their position. Copies are interpolated
        along the path defined by ``path_points``.

        Args:
            handles: List of entity handle strings to array.
            path_points: Ordered list of 2-D or 3-D points defining the path.
            count: Total number of items in the array (including the original).
            align_items: When True, each copy is rotated to align with the local
                path direction.

        Returns:
            List of handle strings for the newly created copy entities.
        """
        try:
            self._validate_connection()
            document = self._get_document("create_path_array")

            new_handles = []

            # Calculate total path length and segment lengths
            import math

            def distance(p1, p2):
                """Calculate distance between two points."""
                dx = p2[0] - p1[0]
                dy = p2[1] - p1[1]
                return math.sqrt(dx * dx + dy * dy)

            def angle_between(p1, p2):
                """Calculate angle in radians from p1 to p2."""
                dx = p2[0] - p1[0]
                dy = p2[1] - p1[1]
                return math.atan2(dy, dx)

            # Calculate cumulative distances along path
            cumulative_distances = [0.0]
            for i in range(len(path_points) - 1):
                p1 = path_points[i]
                p2 = path_points[i + 1]
                cumulative_distances.append(cumulative_distances[-1] + distance(p1, p2))

            total_length = cumulative_distances[-1]
            spacing = total_length / (count - 1) if count > 1 else 0

            for handle in handles:
                try:
                    entity = document.HandleToObject(handle)

                    # Create copies along the path
                    for i in range(1, count):  # Skip first (original position)
                        target_distance = i * spacing

                        # Find which segment this point is on
                        segment_idx = 0
                        for j in range(len(cumulative_distances) - 1):
                            if cumulative_distances[j + 1] >= target_distance:
                                segment_idx = j
                                break

                        # Interpolate position within segment
                        p1 = path_points[segment_idx]
                        p2 = path_points[segment_idx + 1]

                        segment_start = cumulative_distances[segment_idx]
                        segment_length = (
                            cumulative_distances[segment_idx + 1] - segment_start
                        )
                        t = (
                            (target_distance - segment_start) / segment_length
                            if segment_length > 0
                            else 0
                        )

                        # Calculate interpolated position
                        x = p1[0] + t * (p2[0] - p1[0])
                        y = p1[1] + t * (p2[1] - p1[1])

                        # Copy the entity
                        copied_entity = entity.Copy()

                        # Get original position (approximate as 0,0 for offset calculation)
                        from_point = self._to_variant_array((0.0, 0.0, 0.0))
                        to_point = self._to_variant_array((x, y, 0.0))
                        copied_entity.Move(from_point, to_point)

                        # Optionally align to path direction
                        if align_items:
                            angle = angle_between(p1, p2)
                            center = self._to_variant_array((x, y, 0.0))
                            copied_entity.Rotate(center, angle)

                        # Get handle of copied entity
                        new_handles.append(copied_entity.Handle)

                        logger.debug(
                            f"Created path array copy at ({x:.2f}, {y:.2f}) for entity {handle}"
                        )

                except Exception as e:
                    logger.warning(
                        f"Failed to create path array copies for entity {handle}: {e}"
                    )

            logger.info(f"Created path array: {len(new_handles)} copies along path")
            self.refresh_view()
            return new_handles
        except Exception as e:
            logger.error(f"Failed to create path array: {e}")
            return []
