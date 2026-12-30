"""Changes, selection and texts of the entities of the DXF adapter."""

import logging
import math
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from ezdxf import bbox, transform
from ezdxf.math import Matrix44, Vec3

from adapters.dxf.base import DxfBase, object_name
from adapters.mixins.entity_mixin import EntityMixin
from core import CADInterface, CADOperationError, Coordinate, LineWeight

logger = logging.getLogger(__name__)

_BY_LAYER = 256


class _Text:
    """The text of an entity, with the names that the shared code uses."""

    def __init__(self, entity: Any):
        self._entity = entity
        self._kind = entity.dxftype()

    @property
    def TextString(self) -> str:
        if self._kind == "MTEXT":
            return str(self._entity.text)
        if self._kind == "ATTRIB" and self._entity.has_embedded_mtext_entity:
            return str(self._entity.plain_mtext())
        return str(self._entity.dxf.text)

    @TextString.setter
    def TextString(self, value: str) -> None:
        if self._kind == "MTEXT":
            self._entity.text = value
        elif self._kind == "ATTRIB" and self._entity.has_embedded_mtext_entity:
            raise ValueError("multiline attributes need a CAD application")
        else:
            self._entity.dxf.text = value

    @property
    def has_field(self) -> bool:
        if not self._entity.has_extension_dict:
            return False
        return "ACAD_FIELD" in self._entity.get_extension_dict().dictionary


def _transform(entity: Any, matrix: Matrix44) -> None:
    errors = transform.inplace([entity], matrix).messages()
    if errors:
        raise ValueError("; ".join(errors))


def _around(x: float, y: float, matrix: Matrix44) -> Matrix44:
    return Matrix44.translate(-x, -y, 0) @ matrix @ Matrix44.translate(x, y, 0)


def _along(points: List[Vec3], distance: float) -> Tuple[Vec3, float]:
    """Return the point at a distance from the start of a path, and its direction."""
    for start, end in zip(points, points[1:]):
        side = end - start
        if distance <= side.magnitude + 1e-9 or end is points[-1]:
            return start + side.normalize(distance), side.angle
        distance -= side.magnitude
    raise ValueError("the path needs two points")


class DxfEntityMixin(DxfBase, EntityMixin):
    """Mixin for entities. The texts are searched and replaced as with a CAD."""

    _clipboard: Tuple[Any, List[Any]]  # Drawing and copies

    def delete_entity(self, handle: str) -> bool:
        """Delete an entity."""

        def delete(entity: Any) -> None:
            layout = entity.get_layout()
            if layout is None:
                raise ValueError("it is part of another entity")
            layout.delete_entity(entity)

        self._selected = [item for item in self._selected if item != handle.upper()]
        return bool(self._edit([handle], delete)["changed"])

    def get_entity_properties(self, handle: str) -> Dict[str, Any]:
        """Return the common properties of an entity, or nothing if it does not exist."""

        def read(entity: Any) -> Dict[str, Any]:
            return {
                "handle": entity.dxf.handle,
                "object_name": object_name(entity),
                "layer": entity.dxf.layer,
                "color": entity.dxf.color,
                "lineweight": entity.dxf.lineweight,
            }

        return next(iter(self._for_each([handle], read, {}).values()), {})

    def set_entity_properties(self, handle: str, properties: Dict[str, Any]) -> bool:
        """Change the layer, the color or the lineweight of an entity."""

        def change(entity: Any) -> None:
            if "layer" in properties:
                entity.dxf.layer = self._use_layer(properties["layer"])
            if "color" in properties:
                self._paint(entity, self._color(properties["color"]))
            if LineWeight.is_valid(properties.get("lineweight", -4)):
                entity.dxf.lineweight = properties["lineweight"]

        return bool(self._edit([handle], change)["changed"])

    @staticmethod
    def _paint(entity: Any, color: int) -> None:
        entity.dxf.discard("true_color")  # It would hide the other
        entity.dxf.color = color

    def change_entity_color(
        self, handles: List[str], color: str | int
    ) -> Dict[str, Any]:
        """Change the color of some entities."""
        index = self._color(color)
        return self._edit(handles, lambda entity: self._paint(entity, index))

    def change_entity_layer(
        self, handles: List[str], layer_name: str
    ) -> Dict[str, Any]:
        """Move some entities to a layer, created if needed."""
        name = self._use_layer(layer_name)
        return self._edit(handles, lambda entity: entity.dxf.set("layer", name))

    def set_entities_color_bylayer(self, handles: List[str]) -> Dict[str, Any]:
        """Give some entities the color of their layer.

        Returns:
            Dictionary with ``total``, ``changed``, ``failed`` and ``results`` (one for
            each entity).
        """
        skipped: Dict[str, List[str]] = {}
        done = self._for_each(
            handles, lambda entity: self._paint(entity, _BY_LAYER), skipped, True
        )
        failed = [
            {"handle": handle, "success": False, "error": reason}
            for reason, items in skipped.items()
            for handle in items
        ]
        return {
            "total": len(done) + len(failed),
            "changed": len(done),
            "failed": len(failed),
            "results": [{"handle": h, "success": True} for h in done] + failed,
        }

    def move_entities(
        self, handles: List[str], offset_x: float, offset_y: float
    ) -> Dict[str, Any]:
        """Move some entities."""
        matrix = Matrix44.translate(offset_x, offset_y, 0)
        return self._edit(handles, lambda entity: _transform(entity, matrix))

    def rotate_entities(
        self, handles: List[str], center_x: float, center_y: float, angle: float
    ) -> Dict[str, Any]:
        """Rotate some entities, with the angle in degrees."""
        turn = Matrix44.z_rotate(math.radians(angle))
        matrix = _around(center_x, center_y, turn)
        return self._edit(handles, lambda entity: _transform(entity, matrix))

    def scale_entities(
        self, handles: List[str], center_x: float, center_y: float, scale_factor: float
    ) -> Dict[str, Any]:
        """Scale some entities."""
        if scale_factor <= 0:
            raise CADOperationError("scale", "the factor must be greater than 0")
        resize = Matrix44.scale(scale_factor, scale_factor, scale_factor)
        matrix = _around(center_x, center_y, resize)

        def scale(entity: Any) -> None:
            _transform(entity, matrix)
            if entity.dxftype() == "DIMENSION":  # Its text is the new size
                entity.dxf.actual_measurement = entity.get_measurement()
                entity.override().render()

        return self._edit(handles, scale)

    def copy_entities(self, handles: List[str]) -> Dict[str, Any]:
        """Keep a copy of some entities, to paste it in the same drawing."""
        skipped: Dict[str, List[str]] = {}
        copies = self._for_each(handles, lambda entity: entity.copy(), skipped)
        self._clipboard = (self.document, list(copies.values()))
        return {"changed": list(copies), "skipped": skipped}

    def paste_entities(self, base_point_x: float, base_point_y: float) -> List[str]:
        """Paste the copied entities with their lower left corner at a point.

        Raises:
            CADOperationError: If there is nothing to paste in this drawing.
        """
        document, copies = self._clipboard
        if not copies:
            raise CADOperationError("paste", "nothing has been copied")
        if document is not self.document:
            raise CADOperationError(
                "paste", "between drawings it is not available without a CAD"
            )
        corner = (
            bbox.extents(copies).extmin if bbox.extents(copies).has_data else Vec3()
        )
        matrix = Matrix44.translate(base_point_x - corner.x, base_point_y - corner.y, 0)
        handles = []
        for item in copies:
            entity = item.copy()
            self._model.add_entity(entity)
            _transform(entity, matrix)
            handles.append(str(entity.dxf.handle))
        return handles

    def _add_copies(self, handles: List[str], matrices: Any) -> List[str]:
        """Copy each entity once for each matrix that a function gives for it."""
        created: List[str] = []

        def copy(entity: Any) -> None:
            layout = entity.get_layout()
            for matrix in matrices(entity):
                item = self._dxf.entitydb.duplicate_entity(entity)
                layout.add_entity(item)
                _transform(item, matrix)
                created.append(str(item.dxf.handle))

        self._for_each(handles, copy, {})
        return created

    def create_rectangular_array(
        self,
        handles: List[str],
        rows: int,
        columns: int,
        row_spacing: float,
        column_spacing: float,
    ) -> List[str]:
        """Repeat some entities in rows and columns. Return the new handles."""
        matrices = [
            Matrix44.translate(column * column_spacing, row * row_spacing, 0)
            for row in range(rows)
            for column in range(columns)
            if row or column
        ]
        return self._add_copies(handles, lambda entity: matrices)

    def create_polar_array(
        self,
        handles: List[str],
        center_x: float,
        center_y: float,
        count: int,
        angle_to_fill: float = 360.0,
        rotate_items: bool = True,
    ) -> List[str]:
        """Repeat some entities around a point. Return the new handles."""

        def matrices(entity: Any) -> Iterator[Matrix44]:
            box = bbox.extents([entity])
            middle = box.center if box.has_data else Vec3()
            for index in range(1, count):
                angle = math.radians(angle_to_fill / count * index)
                matrix = _around(center_x, center_y, Matrix44.z_rotate(angle))
                if not rotate_items:
                    matrix = Matrix44.translate(*(matrix.transform(middle) - middle))
                yield matrix

        return self._add_copies(handles, matrices)

    def create_path_array(
        self,
        handles: List[str],
        path_points: List[Coordinate],
        count: int,
        align_items: bool = True,
    ) -> List[str]:
        """Repeat along a path some entities that are at its start."""
        points = [Vec3(CADInterface.normalize_coordinate(p)) for p in path_points]
        length = sum(a.distance(b) for a, b in zip(points, points[1:]))
        if count < 2 or not length:
            return []
        origin, first_angle = _along(points, 0)

        def matrices(_entity: Any) -> Iterator[Matrix44]:
            for index in range(1, count):
                target, angle = _along(points, length * index / (count - 1))
                turn = Matrix44.z_rotate(angle - first_angle if align_items else 0)
                yield _around(origin.x, origin.y, turn) @ Matrix44.translate(
                    *(target - origin)
                )

        return self._add_copies(handles, matrices)

    # Without a window, the selection is what the last search found

    def _select(self, found: Iterable[Any]) -> List[str]:
        self._selected = [str(entity.dxf.handle) for entity in found]
        return list(self._selected)

    def select_by_color(self, color: str | int) -> List[str]:
        """Select the entities of model space with a color."""
        index = self._color(color)
        return self._select(e for e in self._model if e.dxf.color == index)

    def select_by_layer(self, layer_name: str) -> List[str]:
        """Select the entities of model space on a layer."""
        name = layer_name.strip().lower()
        return self._select(e for e in self._model if e.dxf.layer.lower() == name)

    def select_by_type(self, entity_type: str) -> List[str]:
        """Select the entities of model space whose type contains a text."""
        name = entity_type.strip().lower()
        return self._select(
            e
            for e in self._model
            if name == e.dxftype().lower() or name in object_name(e).lower()
        )

    def get_selected_entities(self) -> List[str]:
        """Return the handles of the selection."""
        return [h for h in self._selected if h in self._dxf.entitydb]

    def get_selected_entity_handles(self) -> List[str]:
        """Return the handles of the selection."""
        return self.get_selected_entities()

    def has_selection(self) -> bool:
        """Return whether something is selected."""
        return bool(self.get_selected_entities())

    def clear_selection(self) -> bool:
        """Forget the selection."""
        self._selected = []
        return True

    def get_selection_info(self) -> Dict[str, Any]:
        """Return the ``count``, ``handles``, ``types`` and ``layers`` of the selection."""
        entities = [self._entity(handle) for handle in self.get_selected_entities()]
        return {
            "count": len(entities),
            "handles": [entity.dxf.handle for entity in entities],
            "types": [object_name(entity) for entity in entities],
            "layers": sorted({entity.dxf.layer for entity in entities}),
        }

    # What the search of texts of EntityMixin needs

    def _iter_texts(
        self,
        document: Any,
        layer: Optional[str],
        handles: Optional[List[str]],
        can_select: bool,
        operation: str,
    ) -> Iterator[Tuple[Dict[str, Any], Any]]:
        try:
            entities = (
                [self._entity(handle) for handle in handles]
                if handles
                else self._all_entities()
            )
        except ValueError as e:
            raise CADOperationError(operation, f"{e}: {', '.join(handles or [])}")
        for entity in entities:
            if layer and entity.dxf.layer.lower() != layer.lower():
                continue
            info = {
                "handle": entity.dxf.handle,
                "type": object_name(entity),
                "layer": entity.dxf.layer,
            }
            if entity.dxftype() in ("TEXT", "MTEXT"):
                yield info, _Text(entity)
            elif entity.dxftype() == "INSERT":
                for item in getattr(entity, "attribs"):
                    attribute = {"type": "AcDbAttribute", "tag": item.dxf.tag}
                    yield {**info, **attribute}, _Text(item)

    def _has_mtext_codes(self, text: Any, text_type: str) -> bool:
        return text_type == "AcDbMText"

    def _has_field(self, text: Any) -> bool:
        return bool(text.has_field)
