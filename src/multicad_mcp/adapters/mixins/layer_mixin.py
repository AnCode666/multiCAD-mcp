"""
Layer mixin for AutoCAD adapter.

Handles all layer management operations.
"""

import logging
from collections import Counter
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.adapters.mixins.inspection_mixin import count_entities
from multicad_mcp.core import CADBusyError, ColorError, LayerError
from multicad_mcp.mcp_tools.constants import color_name

logger = logging.getLogger(__name__)

_NEVER_PURGED = ("0", "defpoints")


class LayerMixin:
    """Mixin for layer management operations."""

    if TYPE_CHECKING:
        _drawing_state: dict

        def _validate_connection(self) -> None: ...

        def _get_document(self, operation: str = "operation") -> Any: ...

        def _get_application(self, operation: str = "operation") -> Any: ...

        def _get_color_index(self, color_name: str) -> int: ...

        def validate_lineweight(self, weight: int) -> int: ...

    def create_layer(
        self,
        name: str,
        color: str | int = "white",
        lineweight: int = 0,
    ) -> bool:
        """Create a new layer in the active drawing via COM.

        Args:
            name: Name for the new layer.
            color: Layer color as a name (e.g. ``"red"``) or ACI index. Default: ``"white"``.
            lineweight: Line weight in hundredths of a millimetre (e.g. 25 = 0.25 mm).
                Use 0 for the default line weight.

        Returns:
            True if the layer was created successfully, False otherwise.
        """
        try:
            document = self._get_document("create_layer")

            layer_obj = document.Layers.Add(name)

            if isinstance(color, str):
                color = self._get_color_index(color)
            layer_obj.Color = color

            if self.validate_lineweight(lineweight) == lineweight:
                layer_obj.LineWeight = lineweight

            logger.info(f"Created layer '{name}'")
            return True

        except Exception as e:
            logger.error(f"Failed to create layer '{name}': {e}")
            return False

    def set_current_layer(self, name: str) -> bool:
        """Set the active (current) drawing layer via COM.

        New entities will be created on this layer by default.

        Args:
            name: Name of an existing layer to make current.

        Returns:
            True if successful, False otherwise.
        """
        try:
            document = self._get_document("set_current_layer")

            document.ActiveLayer = document.Layers.Item(name)
            self._drawing_state["current_layer"] = name
            logger.debug(f"Set current layer to '{name}'")
            return True
        except Exception as e:
            logger.error(f"Failed to set current layer: {e}")
            return False

    def get_current_layer(self) -> str:
        """Return the name of the currently active layer.

        Falls back to the cached drawing state if the COM call fails.

        Returns:
            Active layer name string, or ``"0"`` if undetermined.
        """
        try:
            document = self._get_document("get_current_layer")
            return str(document.ActiveLayer.Name)
        except Exception:
            current_layer = self._drawing_state["current_layer"]
            return str(current_layer) if current_layer else "0"

    def list_layers(self) -> List[str]:
        """Return the names of all layers in the active drawing via COM.

        Returns:
            List of layer name strings. Empty list on error.
        """
        try:
            document = self._get_document("list_layers")
            layers: List[str] = []
            for layer in document.Layers:
                layers.append(layer.Name)
            return layers
        except Exception as e:
            logger.error(f"Failed to list layers: {e}")
            return []

    def get_layers_info(
        self, entity_data: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """Get detailed information about all layers.

        Args:
            entity_data: Optional pre-extracted entity data. If provided, layer counts
                        will be computed from this data instead of iterating ModelSpace.

        Returns:
            List of dictionaries with layer information:
            - Name: Layer name
            - ObjectCount: Number of objects on the layer
            - Color: Layer color
            - Linetype: Layer linetype
            - Lineweight: Layer lineweight
            - IsLocked: Whether layer is locked
            - IsVisible: Whether layer is visible
        """
        document = self._get_document("get_layers_info")
        if entity_data is not None:
            counts: Dict[str, int] = Counter(row["Layer"] for row in entity_data)
        else:
            counts = count_entities(document)[1]
        return [
            {
                "Name": layer.Name,
                "ObjectCount": counts.get(layer.Name, 0),
                "Color": color_name(layer.color),
                "Linetype": layer.Linetype,
                "Lineweight": str(layer.Lineweight),
                "IsLocked": bool(layer.Lock),
                "IsVisible": bool(layer.LayerOn) and not layer.Freeze,
            }
            for layer in document.Layers
        ]

    def rename_layer(self, old_name: str, new_name: str) -> bool:
        """Rename an existing layer via COM.

        Layer ``"0"`` cannot be renamed.

        Args:
            old_name: Current name of the layer to rename.
            new_name: New name for the layer.

        Returns:
            True if renamed successfully, False otherwise.
        """
        try:
            self._validate_connection()
            document = self._get_document("rename_layer")

            if old_name == "0":
                logger.error("Cannot rename layer '0' (standard layer)")
                return False

            layer = document.Layers.Item(old_name)
            layer.Name = new_name
            logger.info(f"Renamed layer '{old_name}' to '{new_name}'")
            return True
        except Exception as e:
            logger.error(f"Failed to rename layer '{old_name}' to '{new_name}': {e}")
            return False

    def delete_layer(self, name: str) -> bool:
        """Delete a layer from the active drawing via COM.

        Layer ``"0"`` cannot be deleted.

        Args:
            name: Name of the layer to delete.

        Returns:
            True if deleted successfully, False otherwise.
        """
        try:
            self._validate_connection()
            document = self._get_document("delete_layer")

            if name == "0":
                logger.error("Cannot delete layer '0' (standard layer)")
                return False

            layer = document.Layers.Item(name)
            layer.Delete()
            logger.info(f"Deleted layer '{name}'")
            return True
        except Exception as e:
            logger.error(f"Failed to delete layer '{name}': {e}")
            return False

    def purge_layers(self) -> Dict[str, Any]:
        """Delete every layer that the CAD allows to delete, in a single undo step.

        The CAD refuses to delete the current layer and those used in model space,
        layouts or block definitions. ``0``, ``Defpoints`` and the layers of external
        references are never deleted.

        Returns:
            Dictionary with ``purged`` (names) and ``kept`` (names for each reason).

        Raises:
            CADBusyError: If the CAD stays busy.
        """
        document = self._get_document("purge_layers")
        busy_before = busy_timeouts()
        purged: List[str] = []
        kept: Dict[str, List[str]] = {}
        document.StartUndoMark()
        try:
            for layer in list(document.Layers):
                name = str(layer.Name)
                if name.lower() in _NEVER_PURGED or "|" in name:  # "xref|layer"
                    continue
                try:
                    layer.Delete()
                    purged.append(name)
                except Exception as e:
                    if busy_timeouts() > busy_before:
                        raise CADBusyError("purge_layers") from e
                    details = getattr(e, "excepinfo", None)
                    reason = (details and details[2]) or str(e)
                    kept.setdefault(reason, []).append(name)
        finally:
            document.EndUndoMark()
        logger.info(f"Purged {len(purged)} layers")
        return {"purged": purged, "kept": kept}

    def turn_layer_on(self, name: str) -> bool:
        """Make a frozen layer visible by unfreezing it via COM.

        Args:
            name: Name of the layer to turn on.

        Returns:
            True if successful, False otherwise.
        """
        try:
            self._validate_connection()
            document = self._get_document("turn_layer_on")

            layer = document.Layers.Item(name)
            layer.Freeze = False
            logger.info(f"Turned on layer '{name}'")
            return True
        except Exception as e:
            logger.error(f"Failed to turn on layer '{name}': {e}")
            return False

    def turn_layer_off(self, name: str) -> bool:
        """Hide a layer by freezing it via COM.

        Args:
            name: Name of the layer to turn off.

        Returns:
            True if successful, False otherwise.
        """
        try:
            self._validate_connection()
            document = self._get_document("turn_layer_off")

            layer = document.Layers.Item(name)
            layer.Freeze = True
            logger.info(f"Turned off layer '{name}'")
            return True
        except Exception as e:
            logger.error(f"Failed to turn off layer '{name}': {e}")
            return False

    def is_layer_on(self, name: str) -> bool:
        """Check whether a layer is currently visible (not frozen) via COM.

        Args:
            name: Name of the layer to check.

        Returns:
            True if the layer is visible, False if frozen or on error.
        """
        try:
            self._validate_connection()
            document = self._get_document("is_layer_on")

            layer = document.Layers.Item(name)
            return not layer.Freeze
        except Exception as e:
            logger.error(f"Failed to check layer '{name}' visibility: {e}")
            return False

    def set_layer_color(self, layer_name: str, color: str | int) -> bool:
        """Set the color of a layer.

        Args:
            layer_name: Name of the layer to modify
            color: Color name (from COLOR_MAP) or ACI index (1-255)

        Returns:
            bool: True if successful, False otherwise

        Note:
            - Uses the modern TrueColor property (recommended by Autodesk)
            - Accepts color names: "red", "blue", "green", etc.
            - Accepts ACI index: 1-255
            - Color value 256 (bylayer) is not valid for layers
        """
        try:
            self._validate_connection()
            document = self._get_document("set_layer_color")
            app = self._get_application("set_layer_color")

            # Get the layer
            try:
                layer = document.Layers.Item(layer_name)
            except Exception:
                raise LayerError(layer_name, "Layer does not exist")

            # Convert color name to ACI index
            if isinstance(color, str):
                color_index = self._get_color_index(color)
            else:
                color_index = color

            # Validate color index (1-255 for layers, 256 is not valid)
            if color_index == 256:
                raise ColorError(
                    str(color_index),
                    "Color 'bylayer' (256) is not valid for layers. Use a specific ACI color (1-255).",
                )
            if not (0 <= color_index <= 255):
                raise ColorError(
                    str(color_index), "Invalid color index. Must be 0-255."
                )

            # Create AcCmColor object (modern method)
            color_obj = app.GetInterfaceObject("AutoCAD.AcCmColor.20")
            color_obj.ColorIndex = color_index

            # Apply to layer using TrueColor property
            layer.TrueColor = color_obj

            logger.info(f"Set layer '{layer_name}' color to ACI {color_index}")
            return True

        except (LayerError, ColorError, ValueError):
            raise
        except Exception as e:
            logger.error(f"Failed to set layer '{layer_name}' color: {e}")
            return False

    def set_entities_color_bylayer(self, handles: List[str]) -> Dict[str, Any]:
        """Set entities to use their layer's color (ByLayer).

        Args:
            handles: List of entity handles to modify

        Returns:
            dict: Result summary with counts and details:
                - total: Total entities processed
                - changed: Number successfully changed to ByLayer
                - failed: Number that failed
                - results: List of per-entity results

        Note:
            - Assigns color value 256 (acByLayer) to entities
            - Entities will inherit their layer's color
            - Uses TrueColor property (modern method)
        """
        try:
            self._validate_connection()
            document = self._get_document("set_entities_color_bylayer")
            app = self._get_application("set_entities_color_bylayer")
            results = []
            changed_count = 0
            failed_count = 0

            # Create AcCmColor object for ByLayer (256)
            color_obj = app.GetInterfaceObject("AutoCAD.AcCmColor.20")
            color_obj.ColorIndex = 256  # acByLayer

            for handle in handles:
                try:
                    # Get entity by handle using HandleToObject (O(1) vs O(n) iteration)
                    try:
                        entity = document.HandleToObject(handle)
                    except Exception as e:
                        results.append(
                            {
                                "handle": handle,
                                "success": False,
                                "error": f"Entity not found: {e}",
                            }
                        )
                        failed_count += 1
                        continue

                    # Set color to ByLayer using TrueColor
                    entity.TrueColor = color_obj

                    results.append({"handle": handle, "success": True})
                    changed_count += 1

                except Exception as e:
                    results.append(
                        {"handle": handle, "success": False, "error": str(e)}
                    )
                    failed_count += 1

            logger.info(f"Set {changed_count}/{len(handles)} entities to ByLayer color")

            return {
                "total": len(handles),
                "changed": changed_count,
                "failed": failed_count,
                "results": results,
            }

        except Exception as e:
            logger.error(f"Failed to set entities to ByLayer: {e}")
            return {
                "total": len(handles),
                "changed": 0,
                "failed": len(handles),
                "error": str(e),
                "results": [],
            }
