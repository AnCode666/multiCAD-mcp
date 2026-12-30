"""
Selection mixin for AutoCAD adapter.

Handles entity selection operations.
"""

import logging
from typing import TYPE_CHECKING, Any, Callable, List

from multicad_mcp.adapters.mixins.entity_data_mixin import layer_pattern
from multicad_mcp.adapters.mixins.inspection_mixin import (
    DXF_TYPE,
    dxf_type,
    dxf_types,
    matching_entities,
)
from multicad_mcp.mcp_tools.constants import color_index

logger = logging.getLogger(__name__)

_DXF_LAYER, _DXF_COLOR = 8, 62


class SelectionMixin:
    """Mixin for selection operations."""

    if TYPE_CHECKING:
        # Tell type checker this mixin is used with CADAdapterProtocol
        def _validate_connection(self) -> None: ...
        def _get_document(self, operation: str = "operation") -> Any: ...

    def _find_in_model(
        self, code: int, pattern: str | int, matches: Callable[[Any], bool]
    ) -> List[str]:
        """Return the handles of the entities that match, see ``matching_entities``."""
        document = self._get_document("select")
        found = matching_entities(document, code, pattern, matches)
        return [str(entity.Handle) for entity in found]

    def select_by_color(self, color: str | int) -> List[str]:
        """Return the handles of the entities of model space with a color.

        Args:
            color: Color name (e.g. ``"red"``) or ACI index (0-256).
        """
        index = color_index(color)
        return self._find_in_model(_DXF_COLOR, index, lambda e: e.Color == index)

    def select_by_layer(self, layer_name: str) -> List[str]:
        """Return the handles of the entities of model space on a layer.

        Args:
            layer_name: Layer name, in upper or lower case.
        """
        name = layer_name.strip()
        return self._find_in_model(
            _DXF_LAYER, layer_pattern(name), lambda e: e.Layer.lower() == name.lower()
        )

    def select_by_type(self, entity_type: str) -> List[str]:
        """Return the handles of the entities of model space of some types.

        Args:
            entity_type: Types separated by commas, see ``dxf_types``.
        """
        kinds = dxf_types(entity_type)
        return self._find_in_model(
            DXF_TYPE, ",".join(kinds), lambda e: dxf_type(e.ObjectName) in kinds
        )

    def get_selected_entity_handles(self) -> list[str]:
        """Get list of currently selected entity handles.

        Returns:
            List of entity handles (strings). Empty list if no selection.
        """
        try:
            self._validate_connection()
            doc = self._get_document("get_selected_entity_handles")

            handles = []

            # Use PickFirst selection set (most reliable)
            pickfirst = doc.PickfirstSelectionSet

            if pickfirst.Count > 0:
                for entity in pickfirst:
                    try:
                        handles.append(str(entity.Handle))
                    except Exception as e:
                        logger.debug(f"Failed to get handle for entity: {e}")
                        continue

                logger.info(f"Retrieved {len(handles)} selected entity handles")
                return handles

            logger.debug("No selected entities found")
            return []

        except Exception as e:
            logger.error(f"Failed to get selected entity handles: {e}")
            return []
