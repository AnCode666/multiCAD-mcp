"""Blocks, external references and images of the DXF adapter."""

import logging
from collections import Counter
from typing import Any, Dict, List, Optional

from PIL import Image

from multicad_mcp.adapters.dxf.base import DxfBase, is_valid_name, unavailable
from multicad_mcp.adapters.mixins.xref_mixin import XrefMixin
from multicad_mcp.core import (
    CADInterface,
    CADOperationError,
    Coordinate,
    InvalidParameterError,
)

logger = logging.getLogger(__name__)


class DxfBlockMixin(DxfBase, XrefMixin):
    """Mixin for blocks and references. A file can refer to a DWG without reading it."""

    def _block(self, name: str) -> Any:
        block = self._dxf.blocks.get(name)
        return block if block is not None and block.block is not None else None

    def create_block_from_entities(
        self,
        block_name: str,
        entity_handles: List[str],
        insertion_point: Coordinate = (0.0, 0.0, 0.0),
        description: str = "",
    ) -> Dict[str, Any]:
        """Create a block with a copy of some entities.

        Raises:
            InvalidParameterError: If the name is not valid.
            CADOperationError: If the block exists or there are no entities.
        """
        if not isinstance(block_name, str) or not is_valid_name(block_name):
            raise InvalidParameterError("block_name", block_name, "a valid name")
        if self._block(block_name) is not None:
            raise CADOperationError("create_block", f"'{block_name}' already exists")
        skipped: Dict[str, List[str]] = {}
        copies = self._for_each(entity_handles, lambda entity: entity.copy(), skipped)
        if not copies:
            reasons = "; ".join(skipped) or "no entities were given"
            raise CADOperationError("create_block", reasons)
        point = CADInterface.normalize_coordinate(insertion_point)
        block = self._dxf.blocks.new(block_name, base_point=point)
        if description and block.block is not None:
            block.block.dxf.description = description
        for entity in copies.values():
            block.add_entity(entity)
        return {
            "success": True,
            "block_name": block_name,
            "total_handles": len(entity_handles),
            "entities_added": len(copies),
            "failed_handles": [h for items in skipped.values() for h in items],
            "insertion_point": point,
        }

    def create_block_from_selection(
        self,
        block_name: str,
        insertion_point: Coordinate = (0.0, 0.0, 0.0),
        description: str = "",
    ) -> Dict[str, Any]:
        """Create a block with a copy of what the last search selected."""
        if not self._selected:
            raise CADOperationError("create_block", "nothing is selected")
        return self.create_block_from_entities(
            block_name, self._selected, insertion_point, description
        )

    def insert_block(
        self,
        block_name: str,
        insertion_point: Coordinate,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        scale_z: float = 1.0,
        rotation: float = 0.0,
        layer: str = "0",
        color: str = "white",
        attributes: Optional[Dict[str, str]] = None,
        _skip_refresh: bool = False,
    ) -> str:
        """Insert a block with its attributes. Return the handle."""
        block = self._block(block_name)
        if block is None:
            known = ", ".join(self.list_blocks())
            raise CADOperationError(
                "insert_block", f"'{block_name}' not found. Available blocks: {known}"
            )
        insertion = self._model.add_blockref(
            block.name,
            CADInterface.normalize_coordinate(insertion_point),
            dxfattribs={
                **self._attributes(layer, color),
                "xscale": scale_x,
                "yscale": scale_y,
                "zscale": scale_z,
                "rotation": rotation,
            },
        )
        given = {tag.upper(): str(text) for tag, text in (attributes or {}).items()}
        tags = [attdef.dxf.get("tag", "") for attdef in block.attdefs()]
        insertion.add_auto_attribs(
            {tag: given[tag.upper()] for tag in tags if tag.upper() in given}
        )
        return str(insertion.dxf.handle)

    def list_blocks(self) -> List[str]:
        """Return the names of the blocks, without the anonymous ones."""
        names = [block.Name for block in self.document.Blocks]
        return [name for name in names if not name.startswith("*")]

    def get_block_counts(
        self, block_names: Optional[List[str]] = None
    ) -> Dict[str, int]:
        """Return how many times each block is inserted, if it is."""
        counts = Counter(
            entity.dxf.name.lower()
            for entity in self._all_entities()
            if entity.dxftype() == "INSERT"
        )
        names = self.list_blocks() if block_names is None else block_names
        return {name: counts[name.lower()] for name in names if counts[name.lower()]}

    def get_block_info(self, block_name: str) -> Dict[str, Any]:
        """Return the properties of a block, or nothing if it does not exist."""
        block = self._block(block_name)
        if block is None:
            return {}
        return {
            "Name": block.name,
            "Origin": tuple(block.block.dxf.base_point),
            "ObjectCount": len(block),
            "IsXRef": block.block.is_xref,
            "Comments": block.block.dxf.get("description", ""),
        }

    def get_block_references(self, block_name: str) -> List[Dict[str, Any]]:
        """Return the insertions of a block in model space."""
        return [
            {
                "Handle": entity.dxf.handle,
                "InsertionPoint": tuple(entity.dxf.insert),
                "ScaleFactors": (
                    entity.dxf.xscale,
                    entity.dxf.yscale,
                    entity.dxf.zscale,
                ),
                "Rotation": round(entity.dxf.rotation, 2),
                "Layer": entity.dxf.layer,
            }
            for entity in self._model.query("INSERT")
            if entity.dxf.name.lower() == block_name.lower()
        ]

    def get_block_attributes(self, handle: str) -> Dict[str, str]:
        """Return the attributes of an insertion."""

        def read(entity: Any) -> Dict[str, str]:
            return {item.dxf.tag: item.dxf.text for item in entity.attribs}

        return next(iter(self._for_each([handle], read, {}).values()), {})

    def set_block_attributes(self, handle: str, attributes: Dict[str, str]) -> bool:
        """Change some attributes of an insertion."""
        given = {tag.upper(): str(text) for tag, text in attributes.items()}

        def change(entity: Any) -> None:
            found = [a for a in entity.attribs if a.dxf.tag.upper() in given]
            if not found:
                raise ValueError("it does not have these attributes")
            if any(attribute.has_embedded_mtext_entity for attribute in found):
                raise ValueError("multiline attributes need a CAD application")
            for attribute in found:
                attribute.dxf.text = given[attribute.dxf.tag.upper()]

        return bool(self._edit([handle], change)["changed"])

    def attach_xref(
        self,
        filepath: str,
        insertion_point: Coordinate,
        scale: float = 1.0,
        rotation: float = 0.0,
        name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Refer to a DWG file. A CAD loads it when it opens the drawing.

        Raises:
            CADOperationError: If there is no such file or the name is already used.
        """
        document = self.document
        path = self._existing_file(document, filepath, "attach")
        if path.suffix.lower() != ".dwg":
            raise CADOperationError("attach", f"'{path.name}' is not a DWG file")
        name = name or path.stem
        if not is_valid_name(name):
            raise CADOperationError("attach", f"'{name}' is not a valid name")
        used = self._find_block(document, name)
        if used is None:
            self._dxf.add_xref_def(str(path), name)
        elif not used.IsXRef or path not in self._candidates(document, used.Path):
            raise CADOperationError(
                "attach", f"there is already a block '{name}'. Give another name"
            )
        scales = {"xscale": scale, "yscale": scale, "zscale": scale}
        insertion = self._model.add_blockref(
            name,
            CADInterface.normalize_coordinate(insertion_point),
            dxfattribs={**scales, "rotation": rotation, "layer": self._current_layer()},
        )
        return {"name": name, "path": str(path), "handle": insertion.dxf.handle}

    def _current_layer(self) -> str:
        return str(self._dxf.header.get("$CLAYER", "0"))

    def attach_image(
        self,
        filepath: str,
        insertion_point: Coordinate,
        width: float,
        rotation: float = 0.0,
    ) -> Dict[str, Any]:
        """Attach an image, with its width in drawing units.

        Raises:
            CADOperationError: If it is not an image or the width is not positive.
        """
        if width <= 0:
            raise CADOperationError("attach_image", "the width must be positive")
        path = self._existing_file(self.document, filepath, "attach_image")
        try:
            with Image.open(path) as image:
                pixels = image.size
        except (OSError, Image.DecompressionBombError) as e:
            raise CADOperationError("attach_image", f"{path} cannot be read") from e
        height = width * pixels[1] / pixels[0]
        entity = self._model.add_image(
            self._dxf.add_image_def(str(path), pixels),
            CADInterface.normalize_coordinate(insertion_point),
            (width, height),
            rotation,
            dxfattribs={"layer": self._current_layer()},
        )
        return {
            "path": str(path),
            "handle": entity.dxf.handle,
            "width": width,
            "height": height,
        }

    def reload_xref(self, name: str) -> Dict[str, Any]:
        """Fail: only a CAD reads the files of the references."""
        raise unavailable("reload")

    def detach_xref(self, name: str) -> str:
        """Remove an external reference and all its insertions. Return its name.

        Raises:
            CADOperationError: If there is no such reference.
        """
        real_name = str(self._find_xref(self.document, name, "detach").Name)
        for block in list(self._dxf.blocks):  # The layouts are blocks too
            for entity in list(block):
                is_insertion = entity.dxftype() == "INSERT"
                if is_insertion and entity.dxf.name.lower() == real_name.lower():
                    block.delete_entity(entity)
        self._dxf.blocks.delete_block(real_name, safe=False)
        return real_name
