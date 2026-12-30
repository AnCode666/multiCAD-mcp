"""Trims, extends, joins and outlines around a point of the DXF adapter."""

import math
from typing import Any, Dict, List, Optional, Tuple

import ezdxf

from multicad_mcp.adapters.corners import arc_of
from multicad_mcp.adapters.crossings import Piece, mirrored
from multicad_mcp.adapters.dxf.annotation import DxfAnnotationMixin
from multicad_mcp.adapters.dxf.edits import DxfEditMixin, constant_width, style_of
from multicad_mcp.adapters.dxf.geometry import CURVES, is_mirrored, read_pieces
from multicad_mcp.adapters.dxf.outlines import is_closed, is_flat_polyline
from multicad_mcp.adapters.offsetting import Path, signed_area
from multicad_mcp.adapters.tracing import Outline, trace_outline
from multicad_mcp.adapters.trimming import (
    as_one_arc,
    extend_path,
    join_paths,
    trim_path,
)
from multicad_mcp.core import CADOperationError


def _read(entity: Any) -> Tuple[Path, bool]:
    """Return the path of an entity that can be cut, and whether it is closed."""
    kind = entity.dxftype()
    if kind not in ("LINE", "ARC", "CIRCLE") and not is_flat_polyline(entity):
        raise ValueError("it is not a line, an arc, a circle or a polyline")
    path = read_pieces(entity)
    if kind == "ARC":
        return as_one_arc(path), False
    if is_flat_polyline(entity):
        constant_width(entity)
    if not path:
        raise ValueError("it has no length")
    return path, kind == "CIRCLE" or (kind != "LINE" and is_closed(entity))


def _corners(path: Path, closed: bool) -> List[Tuple[float, float, float]]:
    points = [(*piece.start[:2], piece.bulge) for piece in path]
    return points if closed else [*points, (*path[-1].end[:2], 0.0)]


def _add_polyline(space: Any, path: Path, closed: bool, style: Dict[str, Any]) -> Any:
    attributes = {**style, "elevation": path[0].start[2]}
    points = _corners(path, closed)
    return space.add_lwpolyline(points, "xyb", close=closed, dxfattribs=attributes)


def _write(entity: Any, path: Path, closed: bool) -> None:
    """Give a line, an arc or a polyline another path."""
    kind = entity.dxftype()
    if kind == "LINE":
        entity.dxf.start, entity.dxf.end = path[0].start, path[0].end
        return
    if is_mirrored(entity):
        path = [mirrored(piece) for piece in path]
    if kind == "ARC":
        _, _, start, end = arc_of(as_one_arc(path)[0])
        entity.dxf.start_angle, entity.dxf.end_angle = map(math.degrees, (start, end))
        return
    entity.set_points(_corners(path, closed), "xyb")
    entity.closed = closed


def _replace(entity: Any, paths: List[Path], closed: bool) -> List[Any]:
    """Give an entity another path, and draw the rest of them as copies of it.

    It is a new entity if the old one cannot have that path.
    """
    space, kind = entity.get_layout(), entity.dxftype()
    if space is None:
        raise ValueError("it is part of another entity")
    if kind == "CIRCLE":
        center, radius, *angles = arc_of(as_one_arc(paths[0])[0])
        start, end = map(math.degrees, angles)
        created = [
            space.add_arc(center, radius, start, end, dxfattribs=style_of(entity))
        ]
    elif kind == "POLYLINE":
        style = {**style_of(entity), "const_width": constant_width(entity)}
        created = [_add_polyline(space, path, closed, style) for path in paths]
    else:
        created = [entity]
        for path in paths[1:]:
            item = entity.doc.entitydb.duplicate_entity(entity)
            space.add_entity(item)
            _write(item, path, closed)
            created.append(item)
        _write(entity, paths[0], closed)
        return created
    space.delete_entity(entity)
    return created


class DxfPathMixin(DxfEditMixin, DxfAnnotationMixin):
    """Mixin to cut and join paths. The other adapters use it to find outlines too."""

    def pieces_of(self, handle: str) -> List[Piece]:
        """Return the lines and arcs of an entity. The other curves are approximate."""
        return read_pieces(self._entity(handle))

    def _limits(self, target: Any, handles: List[str]) -> List[Piece]:
        pieces: List[Piece] = []
        for handle in handles:
            entity = self._entity(handle)
            if entity.get_layout() is not target.get_layout():
                raise ValueError("the limits are not in the same space")
            pieces += read_pieces(entity)
        if not pieces:
            raise ValueError("the limits have no lines or curves")
        return pieces

    def trim_entity(
        self, handle: str, limits: List[str], x: float, y: float
    ) -> List[str]:
        """Remove the part of an entity at a point, up to the limits at both sides.

        Returns:
            Handles of what is left: one or two entities.

        Raises:
            CADOperationError: If it is not possible. The entity does not change.
        """

        def trim(entity: Any) -> List[str]:
            path, closed = _read(entity)
            left = trim_path(path, closed, self._limits(entity, limits), x, y)
            return [str(item.dxf.handle) for item in _replace(entity, left, False)]

        return self._edit_one("trim", handle, trim)

    def extend_entity(
        self,
        handle: str,
        limits: List[str],
        near: Optional[Tuple[float, float]] = None,
    ) -> str:
        """Extend an end of an entity up to the first limit that it finds.

        Returns:
            Handle of the entity.

        Raises:
            CADOperationError: If it is not possible. The entity does not change.
        """

        def extend(entity: Any) -> str:
            path, closed = _read(entity)
            if closed:
                raise ValueError("it is closed")
            longer = extend_path(path, self._limits(entity, limits), near)
            return str(_replace(entity, [longer], False)[0].dxf.handle)

        return self._edit_one("extend", handle, extend)

    def join_entities(self, handles: List[str], tolerance: float) -> Dict[str, Any]:
        """Join lines, arcs and open polylines into a single polyline.

        Returns:
            Dictionary with ``handle`` and ``closed``.

        Raises:
            CADOperationError: If they do not make a single path. Nothing changes.
        """
        entities = [self._edit_one("join", handle, lambda e: e) for handle in handles]

        def join(first: Any) -> Dict[str, Any]:
            paths: Dict[str, Path] = {}
            space = first.get_layout()
            for entity in entities:
                path, closed = _read(entity)
                if closed:
                    raise ValueError(f"{entity.dxf.handle} is closed")
                if space is None or entity.get_layout() is not space:
                    raise ValueError("they are not in the same space")
                paths[entity.dxf.handle] = path
            joined, closed = join_paths(paths, tolerance)
            if first.dxftype() == "LWPOLYLINE":
                result = first
                _write(first, joined, closed)
            else:
                result = _add_polyline(space, joined, closed, style_of(first))
            for entity in entities:
                if entity is not result and entity.is_alive:
                    space.delete_entity(entity)
            return {"handle": str(result.dxf.handle), "closed": closed}

        return self._edit_one("join", handles[0], join)

    def outline_at(self, x: float, y: float) -> Outline:
        """Return the closed outline that the visible lines make around a point.

        Raises:
            CADOperationError: If there is none.
        """
        hidden = {
            layer.dxf.name.lower()
            for layer in self._dxf.layers
            if layer.is_off() or layer.is_frozen()
        }
        pieces: List[Piece] = []
        for entity in self._model:
            if entity.dxftype() in (*CURVES, "INSERT"):
                if entity.dxf.layer.lower() not in hidden:
                    try:
                        pieces += read_pieces(entity)
                    except (ValueError, ezdxf.DXFError):  # Meshes and tilted planes
                        continue
        try:
            return trace_outline(pieces, x, y)
        except ValueError as e:
            raise CADOperationError("boundary", str(e)) from e

    def draw_boundary(
        self, x: float, y: float, layer: Optional[str] = None
    ) -> Dict[str, Any]:
        """Draw a closed polyline along the lines around a point of model space.

        Returns:
            Dictionary with ``handle``, ``area`` and ``loose_ends``.

        Raises:
            CADOperationError: If there is no closed outline around the point.
        """
        outline = self.outline_at(x, y)
        style = {"layer": self._annotation_layer("boundary", layer)}
        polyline = _add_polyline(self._model, outline.path, True, style)
        return {
            "handle": str(polyline.dxf.handle),
            "area": signed_area(outline.path),
            "loose_ends": outline.loose_ends,
        }
