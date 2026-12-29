"""Layers of the DXF adapter."""

import logging
from collections import Counter
from typing import Any, Dict, List, Optional, Set

from ezdxf.entities import Layer

from adapters.dxf.base import DxfBase, is_valid_name
from core import ColorError, LayerError, LineWeight
from mcp_tools.constants import COLOR_MAP

logger = logging.getLogger(__name__)

_NEVER_DELETED = ("0", "defpoints")
_COLOR_NAMES = {number: name for name, number in COLOR_MAP.items()}


def color_name(color: int) -> str:
    """Return the name of a color, or its number if it has none."""
    return _COLOR_NAMES.get(color, str(color))


class DxfLayerMixin(DxfBase):
    """Mixin for layers. They return False if the layer does not exist."""

    def _layer(self, name: str) -> Optional[Layer]:
        layers = self._dxf.layers
        return layers.get(name) if layers.has_entry(name) else None

    def _used_layers(self) -> Set[str]:
        """Return the layers with entities, also inside blocks, in lower case."""
        used = {
            entity.dxf.layer.lower()
            for entity in self._dxf.entitydb.values()
            if entity.is_alive and entity.dxf.hasattr("layer")
        }
        return used | {self.get_current_layer().lower()}

    def create_layer(
        self, name: str, color: str | int = "white", lineweight: int = 0
    ) -> bool:
        """Create a layer, or change the color and weight of an existing one."""
        if not is_valid_name(name):
            return False
        layer = self._layer(name) or self._dxf.layers.add(name)
        layer.color = self._color(color)
        if LineWeight.is_valid(lineweight):
            layer.dxf.lineweight = lineweight
        return True

    def delete_layer(self, name: str) -> bool:
        """Delete a layer, unless it is in use."""
        layer = self._layer(name)
        key = name.lower()
        if layer is None or key in _NEVER_DELETED or key in self._used_layers():
            return False
        self._dxf.layers.remove(name)
        return True

    def purge_layers(self) -> Dict[str, Any]:
        """Delete the layers that are not used.

        Returns:
            Dictionary with ``purged`` (names) and ``kept`` (reason -> names).
        """
        used = self._used_layers()
        purged, kept = [], []
        for name in self.list_layers():
            if name.lower() in _NEVER_DELETED or "|" in name:
                continue
            if name.lower() in used:
                kept.append(name)
            else:
                self._dxf.layers.remove(name)
                purged.append(name)
        return {"purged": purged, "kept": {"It is in use": kept} if kept else {}}

    def rename_layer(self, old_name: str, new_name: str) -> bool:
        """Rename a layer, and update the entities on it."""
        layer = self._layer(old_name)
        if layer is None or old_name == "0" or not is_valid_name(new_name):
            return False
        if self._layer(new_name) not in (None, layer):  # It can change its case
            return False
        was_current = self.get_current_layer().lower() == old_name.lower()
        layer.rename(new_name)
        if was_current:
            self._dxf.header["$CLAYER"] = new_name
        return True

    def turn_layer_on(self, name: str) -> bool:
        """Show a layer."""
        layer = self._layer(name)
        if layer is None:
            return False
        layer.on()
        layer.thaw()
        return True

    def turn_layer_off(self, name: str) -> bool:
        """Hide a layer."""
        layer = self._layer(name)
        if layer is None:
            return False
        layer.off()
        return True

    def is_layer_on(self, name: str) -> bool:
        """Return whether a layer can be seen."""
        layer = self._layer(name)
        return layer is not None and layer.is_on() and not layer.is_frozen()

    def set_layer_color(self, layer_name: str, color: str | int) -> bool:
        """Change the color of a layer.

        Raises:
            LayerError: If the layer does not exist.
            ColorError: If the color is not valid for a layer.
        """
        layer = self._layer(layer_name)
        if layer is None:
            raise LayerError(layer_name, "Layer does not exist")
        index = self._color(color)
        if not 1 <= index <= 255:
            raise ColorError(str(color), "Use a specific ACI color (1-255)")
        layer.color = index
        return True

    def list_layers(self) -> List[str]:
        """Return the names of the layers."""
        return [str(layer.dxf.name) for layer in self._dxf.layers]

    def get_current_layer(self) -> str:
        """Return the name of the current layer."""
        return str(self._dxf.header.get("$CLAYER", "0"))

    def set_current_layer(self, name: str) -> bool:
        """Make an existing layer the current one."""
        layer = self._layer(name)
        if layer is None:
            return False
        self._dxf.header["$CLAYER"] = layer.dxf.name
        return True

    def get_layers_info(
        self, entity_data: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """Return the properties of each layer and its number of entities."""
        counts = (
            Counter(row["Layer"].lower() for row in entity_data)
            if entity_data is not None
            else Counter(entity.dxf.layer.lower() for entity in self._all_entities())
        )
        return [
            {
                "Name": layer.dxf.name,
                "ObjectCount": counts[layer.dxf.name.lower()],
                "Color": color_name(abs(layer.color)),
                "Linetype": layer.dxf.linetype,
                "Lineweight": str(layer.dxf.lineweight),
                "IsLocked": layer.is_locked(),
                "IsVisible": layer.is_on() and not layer.is_frozen(),
            }
            for layer in self._dxf.layers
        ]
