"""
Entity mixin for AutoCAD adapter.

Handles entity property operations.
"""

import logging
import re
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Tuple

import pythoncom
import win32com.client
import win32com.client.dynamic

from multicad_mcp.adapters.mixins.utility_mixin import SelectionSetManager
from multicad_mcp.core import CADOperationError
from multicad_mcp.core.text_replace import change_text, visible_text
from multicad_mcp.mcp_tools.constants import SELECTION_SET_ALL, SS_TEXT_SEARCH

logger = logging.getLogger(__name__)


class EntityMixin:
    """Mixin for entity property operations."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _get_color_index(self, color_name: str) -> int: ...
        def validate_lineweight(self, weight: int) -> int: ...
        def _to_variant_array(self, point: Any) -> Any: ...
        def refresh_view(self) -> bool: ...

    def delete_entity(self, handle: str) -> bool:
        """Delete a drawing entity identified by its COM handle.

        Args:
            handle: The entity handle string as returned by AutoCAD COM.

        Returns:
            True if deleted successfully, False otherwise.
        """
        try:
            document = self._get_document("delete_entity")

            entity = document.HandleToObject(handle)
            entity.Delete()
            logger.debug(f"Deleted entity {handle}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete entity: {e}")
            return False

    def get_entity_properties(self, handle: str) -> Dict[str, Any]:
        """Retrieve common properties of a drawing entity via COM.

        Args:
            handle: The entity handle string as returned by AutoCAD COM.

        Returns:
            Dictionary with keys: handle, object_name, layer, color, lineweight.
            Returns an empty dict if the entity cannot be accessed.
        """
        try:
            document = self._get_document("get_entity_properties")

            entity = document.HandleToObject(handle)
            return {
                "handle": entity.Handle,
                "object_name": entity.ObjectName,
                "layer": entity.Layer,
                "color": entity.Color,
                "lineweight": entity.LineWeight,
            }
        except Exception as e:
            logger.error(f"Failed to get entity properties: {e}")
            return {}

    def set_entity_properties(self, handle: str, properties: Dict[str, Any]) -> bool:
        """Modify one or more properties of a drawing entity via COM.

        Supported keys in ``properties``: ``layer`` (str), ``color`` (str or int ACI
        index), ``lineweight`` (int).

        Args:
            handle: The entity handle string as returned by AutoCAD COM.
            properties: Dictionary of property names to new values.

        Returns:
            True if the update succeeded, False otherwise.
        """
        try:
            document = self._get_document("set_entity_properties")

            entity = document.HandleToObject(handle)

            if "layer" in properties:
                entity.Layer = properties["layer"]
            if "color" in properties:
                color = properties["color"]
                if isinstance(color, str):
                    color = self._get_color_index(color)
                entity.Color = color
            if "lineweight" in properties:
                entity.LineWeight = self.validate_lineweight(properties["lineweight"])

            logger.debug(f"Updated properties for entity {handle}")
            return True
        except Exception as e:
            logger.error(f"Failed to set entity properties: {e}")
            return False

    def find_text_entities(
        self,
        search_pattern: str,
        layer: Optional[str] = None,
        case_sensitive: bool = False,
        use_regex: bool = False,
        handles: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Find TEXT, MTEXT and block attributes, in model space and all layouts.

        Args:
            search_pattern: Text or regular expression to look for.
            layer: Only entities on this layer. Attributes use their block's layer.
            case_sensitive: Whether upper and lower case must match.
            use_regex: Whether ``search_pattern`` is a regular expression.
            handles: Only these entities.

        Returns:
            Dictionary with ``matches`` and ``skipped`` (texts that could not be read).

        Raises:
            CADOperationError: If the pattern is not valid or the CAD cannot be read.
        """
        return self._process_texts(
            "find_text", search_pattern, None, layer, case_sensitive, use_regex, handles
        )

    def replace_text_entities(
        self,
        search_pattern: str,
        replacement: str,
        layer: Optional[str] = None,
        case_sensitive: bool = False,
        use_regex: bool = False,
        handles: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Replace text in TEXT, MTEXT and block attributes, keeping MTEXT formatting.

        A text that cannot be changed safely is reported and does not stop the rest.

        Args:
            search_pattern: Text or regular expression to look for.
            replacement: New text. With ``use_regex`` it can refer to groups (``\\1``).
            layer: Only entities on this layer. Attributes use their block's layer.
            case_sensitive: Whether upper and lower case must match.
            use_regex: Whether ``search_pattern`` is a regular expression.
            handles: Only these entities.

        Returns:
            Dictionary with ``matches`` (changed texts) and ``skipped``, with reasons.

        Raises:
            CADOperationError: If the pattern is not valid or the CAD cannot be read.
        """
        return self._process_texts(
            "replace_text",
            search_pattern,
            replacement,
            layer,
            case_sensitive,
            use_regex,
            handles,
        )

    def _process_texts(
        self,
        operation: str,
        search: str,
        replacement: Optional[str],
        layer: Optional[str],
        case_sensitive: bool,
        use_regex: bool,
        handles: Optional[List[str]],
    ) -> Dict[str, Any]:
        """Search every text and, if ``replacement`` is given, change it."""
        try:
            pattern = re.compile(
                search if use_regex else re.escape(search),
                0 if case_sensitive else re.IGNORECASE,
            )
            if use_regex and replacement is not None:
                pattern.sub(replacement, "")  # rejects unknown groups
        except (re.error, IndexError) as e:
            raise CADOperationError(operation, f"invalid regular expression: {e}")

        document = self._get_document(operation)
        layers = [
            (item.Name.lower(), item.Lock, item.Freeze) for item in document.Layers
        ]
        locked = {name for name, is_locked, _ in layers if is_locked}
        # The selection can leave out texts on locked or frozen layers.
        complete = not any(is_locked or frozen for _, is_locked, frozen in layers)
        matches: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        if replacement is not None:
            document.StartUndoMark()
        try:
            for info, text in self._iter_texts(
                document, layer, handles, complete, operation
            ):
                try:
                    is_mtext = self._has_mtext_codes(text, info["type"])
                    raw = text.TextString
                    change = change_text(raw, pattern, replacement, is_mtext, use_regex)
                    if not change.matches:
                        continue
                    if replacement is None:
                        matches.append({**info, "text": change.visible})
                        continue
                    found = {**info, "text": change.visible}
                    if change.raw != raw:
                        if info["layer"].lower() in locked:
                            skipped.append({**found, "reason": "its layer is locked"})
                            continue
                        if self._has_field(text):
                            skipped.append({**found, "reason": "it contains a field"})
                            continue
                        text.TextString = change.raw
                        new_text = visible_text(change.raw, is_mtext)
                        matches.append(
                            {**info, "old_text": change.visible, "new_text": new_text}
                        )
                    if change.split_matches:
                        reason = (
                            f"{change.split_matches} match(es) with mixed formatting"
                        )
                        skipped.append({**found, "reason": reason})
                except Exception as e:
                    logger.warning(f"{operation}: text {info['handle']} skipped: {e}")
                    skipped.append({**info, "reason": str(e)})
            if replacement is not None and matches:
                self.refresh_view()
        finally:
            if replacement is not None:
                document.EndUndoMark()

        return {"matches": matches, "skipped": skipped}

    def _iter_texts(
        self,
        document: Any,
        layer: Optional[str],
        handles: Optional[List[str]],
        can_select: bool,
        operation: str,
    ) -> Iterator[Tuple[Dict[str, Any], Any]]:
        """Yield a description and the COM object of each text and block attribute."""
        for entity in self._text_containers(document, handles, can_select, operation):
            entity_layer = entity.Layer
            if layer and entity_layer.lower() != layer.lower():
                continue
            info = {
                "handle": entity.Handle,
                "type": entity.ObjectName,
                "layer": entity_layer,
            }
            if info["type"] in ("AcDbText", "AcDbMText"):
                yield info, entity
            elif getattr(entity, "HasAttributes", False):
                for item in entity.GetAttributes():
                    attribute = win32com.client.dynamic.Dispatch(item)
                    yield (
                        {
                            **info,
                            "type": "AcDbAttribute",
                            "tag": attribute.TagString,
                        },
                        attribute,
                    )

    def _text_containers(
        self,
        document: Any,
        handles: Optional[List[str]],
        can_select: bool,
        operation: str,
    ) -> List[Any]:
        """Return the texts and blocks of the drawing, or the given entities.

        Each one is wrapped again because ZWCAD returns collection items as a base
        type without ``TextString`` (#22).
        """
        wrap = win32com.client.dynamic.Dispatch
        if handles:
            entities = []
            for handle in handles:
                try:
                    entities.append(wrap(document.HandleToObject(handle)))
                except Exception:
                    raise CADOperationError(
                        operation, f"there is no entity with handle '{handle}'"
                    )
            return entities

        if not can_select:  # Slower, but goes through every entity
            return [
                wrap(entity) for layout in document.Layouts for entity in layout.Block
            ]

        origin = self._to_variant_array((0.0, 0.0, 0.0))
        filter_type = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_I2, [0])
        filter_data = win32com.client.VARIANT(
            pythoncom.VT_ARRAY | pythoncom.VT_VARIANT, ["TEXT,MTEXT,INSERT"]
        )
        with SelectionSetManager(document, SS_TEXT_SEARCH) as selection:
            selection.Select(
                SELECTION_SET_ALL, origin, origin, filter_type, filter_data
            )
            return [wrap(entity) for entity in selection]

    def _has_mtext_codes(self, text: Any, text_type: str) -> bool:
        """Whether the text uses MTEXT codes, as multiline attributes also do."""
        if text_type == "AcDbAttribute":
            return bool(getattr(text, "MTextAttribute", False))
        return text_type == "AcDbMText"

    def _has_field(self, text: Any) -> bool:
        """Whether the text has a field, which writing to it would destroy."""
        if not text.HasExtensionDictionary:
            return False
        try:
            text.GetExtensionDictionary().GetObject("ACAD_FIELD")
            return True
        except Exception:
            return False
