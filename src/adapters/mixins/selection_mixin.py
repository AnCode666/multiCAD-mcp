"""
Selection mixin for AutoCAD adapter.

Handles entity selection operations.
"""

import logging
from typing import List, Callable, Any, TYPE_CHECKING

from adapters.com_reader import iter_entities
from adapters.mixins.entity_data_mixin import layer_pattern, select_in_model
from adapters.mixins.inspection_mixin import can_select_all, dxf_type, dxf_types
from adapters.mixins.utility_mixin import SelectionSetManager
from mcp_tools.constants import SS_SELECT, color_index

logger = logging.getLogger(__name__)

_DXF_TYPE, _DXF_LAYER, _DXF_COLOR = 0, 8, 62


class SelectionMixin:
    """Mixin for selection operations."""

    if TYPE_CHECKING:
        # Tell type checker this mixin is used with CADAdapterProtocol
        def _validate_connection(self) -> None: ...
        def _get_document(self, operation: str = "operation") -> Any: ...

    def _find_in_model(
        self, code: int, pattern: str | int, matches: Callable[[Any], bool]
    ) -> List[str]:
        """Return the handles of the entities of model space that match a DXF code.

        Args:
            code: DXF code of the filter.
            pattern: Value of the filter.
            matches: The same condition, for the drawings that filters see in part.
        """
        document = self._get_document("select")
        with SelectionSetManager(document, SS_SELECT) as selection:
            if can_select_all(document, selection):
                select_in_model(selection, code, pattern)
                found = iter_entities(selection, {}, batch_size=1)
            else:  # Slower
                found = filter(matches, iter_entities(document.ModelSpace, {}))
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
            _DXF_TYPE, ",".join(kinds), lambda e: dxf_type(e.ObjectName) in kinds
        )

    def has_selection(self) -> bool:
        """Check if any entities are currently selected.

        Returns:
            True if at least one entity is selected, False otherwise
        """
        try:
            self._validate_connection()
            doc = self._get_document("has_selection")

            # Use PickFirst selection set for reliable detection
            return doc.PickfirstSelectionSet.Count > 0

        except Exception as e:
            logger.debug(f"has_selection check failed: {e}")
            return False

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

    def get_selection_info(self) -> dict[str, Any]:
        """Get comprehensive information about current selection.

        Returns:
            Dictionary with:
            - count: Number of selected entities
            - handles: List of entity handles
            - types: List of entity ObjectNames
            - layers: Set of layers containing selected entities
        """
        try:
            self._validate_connection()
            doc = self._get_document("get_selection_info")

            info: dict[str, Any] = {
                "count": 0,
                "handles": [],
                "types": [],
                "layers": [],
            }

            pickfirst = doc.PickfirstSelectionSet
            info["count"] = pickfirst.Count

            if info["count"] > 0:
                layers_set: set[str] = set()

                for entity in pickfirst:
                    try:
                        info["handles"].append(str(entity.Handle))
                        info["types"].append(str(entity.ObjectName))
                        layers_set.add(str(entity.Layer))
                    except Exception as e:
                        logger.debug(f"Error extracting entity info: {e}")
                        continue

                info["layers"] = sorted(list(layers_set))

            return info

        except Exception as e:
            logger.error(f"Failed to get selection info: {e}")
            return {"count": 0, "handles": [], "types": [], "layers": []}
