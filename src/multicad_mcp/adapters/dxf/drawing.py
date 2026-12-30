"""Drawing operations of the DXF adapter."""

import math
from typing import List, Optional

from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Vec2, Vec3
from ezdxf.render.mleader import ConnectionSide
from ezdxf.tools import pattern as hatch_patterns

from multicad_mcp.adapters.dxf.base import DxfBase
from multicad_mcp.adapters.dxf.outlines import curve_points, read_outline
from multicad_mcp.adapters.mixins.drawing_mixin import HATCH_EQUIVALENTS
from multicad_mcp.core import (
    CADInterface,
    CADOperationError,
    Coordinate,
    InvalidParameterError,
)

_BY_BLOCK = 0
_CELL_MARGIN = 0.2  # Of the height of the row


class DxfDrawingMixin(DxfBase):
    """Mixin that draws in model space. All of them return the handle."""

    def draw_line(
        self,
        start: Coordinate,
        end: Coordinate,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """Draw a line."""
        line = self._model.add_line(
            CADInterface.normalize_coordinate(start),
            CADInterface.normalize_coordinate(end),
            dxfattribs=self._attributes(layer, color, lineweight),
        )
        return str(line.dxf.handle)

    def draw_circle(
        self,
        center: Coordinate,
        radius: float,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """Draw a circle."""
        if radius <= 0:
            raise InvalidParameterError("radius", radius, "positive number")
        circle = self._model.add_circle(
            CADInterface.normalize_coordinate(center),
            radius,
            dxfattribs=self._attributes(layer, color, lineweight),
        )
        return str(circle.dxf.handle)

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
        """Draw an arc, counterclockwise and with the angles in degrees."""
        if radius <= 0:
            raise InvalidParameterError("radius", radius, "positive number")
        arc = self._model.add_arc(
            CADInterface.normalize_coordinate(center),
            radius,
            start_angle,
            end_angle,
            dxfattribs=self._attributes(layer, color, lineweight),
        )
        return str(arc.dxf.handle)

    def draw_rectangle(
        self,
        corner1: Coordinate,
        corner2: Coordinate,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """Draw a rectangle as a closed polyline."""
        x1, y1, z = CADInterface.normalize_coordinate(corner1)
        x2, y2, _ = CADInterface.normalize_coordinate(corner2)
        points: List[Coordinate] = [(x1, y1, z), (x2, y1, z), (x2, y2, z), (x1, y2, z)]
        return self.draw_polyline(points, True, layer, color, lineweight)

    def draw_polyline(
        self,
        points: List[Coordinate],
        closed: bool = False,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """Draw a flat polyline, at the height of its first point."""
        if len(points) < 2:
            raise InvalidParameterError("points", points, "at least 2 points")
        vertices = [CADInterface.normalize_coordinate(p) for p in points]
        attributes = self._attributes(layer, color, lineweight)
        polyline = self._model.add_lwpolyline(
            [(x, y) for x, y, _ in vertices],
            close=closed,
            dxfattribs={**attributes, "elevation": vertices[0][2]},
        )
        return str(polyline.dxf.handle)

    def draw_ellipse(
        self,
        center: Coordinate,
        major_axis_end: Coordinate,
        minor_axis_ratio: float,
        layer: str = "0",
        color: str | int = "white",
        lineweight: int = 0,
        _skip_refresh: bool = False,
    ) -> str:
        """Draw an ellipse. The end of the major axis is relative to the center."""
        ellipse = self._model.add_ellipse(
            CADInterface.normalize_coordinate(center),
            CADInterface.normalize_coordinate(major_axis_end),
            minor_axis_ratio,
            dxfattribs=self._attributes(layer, color, lineweight),
        )
        return str(ellipse.dxf.handle)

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
        """Write a line of text."""
        item = self._model.add_text(
            text,
            height=height,
            rotation=rotation,
            dxfattribs=self._attributes(layer, color),
        )
        item.set_placement(CADInterface.normalize_coordinate(position))
        return str(item.dxf.handle)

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
        """Fill a polygon, or the closed entity with a handle.

        Raises:
            InvalidParameterError: If the scale or the boundary are not valid.
            CADOperationError: If there is no such pattern, or nothing to fill.
        """
        if scale <= 0:
            raise InvalidParameterError("scale", scale, "positive number")
        if isinstance(boundary, str):
            try:
                points = self._boundary(boundary)
            except ValueError as e:
                raise CADOperationError("draw_hatch", f"'{boundary}': {e}") from e
        elif len(boundary) < 3:
            raise InvalidParameterError("boundary", boundary, "at least 3 points")
        else:
            vertices = [CADInterface.normalize_coordinate(p) for p in boundary]
            points = [(x, y, 0.0) for x, y, _ in vertices]
        name = pattern.strip().upper()
        known = {"SOLID": None, **hatch_patterns.load()}
        names = (name, *HATCH_EQUIVALENTS.get(name, ()))
        found = next((item for item in names if item in known), None)
        if found is None:
            raise CADOperationError("draw_hatch", f"there is no pattern '{name}'")
        attributes = self._attributes(layer, color)
        hatch = self._model.add_hatch(dxfattribs=attributes)
        if found == "SOLID":
            hatch.set_solid_fill(color=attributes["color"])
        else:
            hatch.set_pattern_fill(found, attributes["color"], angle, scale)
        hatch.paths.add_polyline_path(points, is_closed=True)
        return str(hatch.dxf.handle)

    def _boundary(self, handle: str) -> List[tuple]:
        """Return the points of a closed entity, with the bulge of each one."""
        entity = self._entity(handle)
        if entity.dxftype() in ("ELLIPSE", "SPLINE"):
            return [(x, y, 0.0) for x, y in curve_points(entity)]
        vertices, bulges, _ = read_outline(entity)
        return [(x, y, bulge) for (x, y), bulge in zip(vertices, bulges)]

    def add_dimension(
        self,
        start: Coordinate,
        end: Coordinate,
        text: Optional[str] = None,
        layer: str = "0",
        color: str | int = "white",
        offset: float = 10.0,
        _skip_refresh: bool = False,
    ) -> str:
        """Dimension the distance between two points. A positive offset is at the left."""
        first, second = (CADInterface.normalize_coordinate(p) for p in (start, end))
        if first[:2] == second[:2]:
            raise InvalidParameterError("end", end, "a point other than the start")
        return self._add_dimension(
            first, second, offset, text or "<>", self._attributes(layer, color)
        )

    def _add_dimension(
        self,
        start: Coordinate,
        end: Coordinate,
        offset: float,
        text: str,
        attributes: dict,
        scale: Optional[float] = None,
    ) -> str:
        if (round(end[0] - start[0], 6), end[1] - start[1]) < (0, 0):
            start, end, offset = end, start, -offset  # Else, the text is upside down
        dimension = self._model.add_aligned_dim(
            p1=start,
            p2=end,
            distance=offset,
            text=text,
            dimstyle=self._dimension_style(),
            override={"dimscale": scale} if scale else None,
            dxfattribs=attributes,
        )
        dimension.render()  # Without it, only some CADs would show it
        item = dimension.dimension
        item.dxf.actual_measurement = math.dist(start, end)
        return str(item.dxf.handle)

    def _dimension_style(self) -> str:
        name = str(self._dxf.header.get("$DIMSTYLE", "Standard"))
        return name if self._dxf.dimstyles.has_entry(name) else "Standard"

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
        """Draw a cubic spline through some points."""
        if len(points) < 2:
            raise InvalidParameterError("points", points, "at least 2 points")
        if degree != 3:
            raise InvalidParameterError("degree", degree, "3 (cubic)")
        fit = [Vec3(CADInterface.normalize_coordinate(p)) for p in points]
        tangents = None
        if closed:
            fit = fit[:-1] if fit[0].isclose(fit[-1]) else fit
            if len(fit) < 3:
                needed = "at least 3 distinct points to close a spline"
                raise InvalidParameterError("points", points, needed)
            tangents = [fit[1] - fit[-1]] * 2  # Without a corner at the start
            fit = [*fit, fit[0]]
        spline = self._model.add_cad_spline_control_frame(
            fit, tangents, dxfattribs=self._attributes(layer, color, lineweight)
        )
        return str(spline.dxf.handle)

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
        """Draw a leader from its arrow to its text."""
        arrow = "_NONE" if leader_type.lower().endswith("no_arrow") else "_ARROW"
        return self.draw_mleader(
            points[0], [points], text, text_height, layer, color, arrow
        )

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
        """Draw a multileader. Each group goes from an arrow to the shared text."""
        if not leader_groups or any(len(group) < 2 for group in leader_groups):
            raise InvalidParameterError(
                "leader_groups", leader_groups, "at least 2 points per group"
            )
        groups = [
            [Vec2(CADInterface.normalize_coordinate(p)) for p in group]
            for group in leader_groups
        ]
        attributes = self._attributes(layer, color)
        landing = groups[0][-1]
        builder = self._model.add_multileader_mtext("Standard", dxfattribs=attributes)
        builder.set_content(
            (text or "").replace("\n", "\\P"),
            color=attributes["color"],
            char_height=text_height,
        )
        builder.set_overall_scaling(1)
        arrow = "NONE" if arrow_style.strip("_").upper() == "NONE" else ""
        builder.set_arrow_properties(arrow, text_height)
        builder.set_leader_properties(color=attributes["color"])
        for group in groups:
            at_right = group[0].x <= landing.x
            side = ConnectionSide.left if at_right else ConnectionSide.right
            builder.add_leader_line(side, group[:-1])
        builder.build(insert=landing)
        return str(builder.multileader.dxf.handle)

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
        """Draw a table as a block of lines and texts, so that it stays together.

        As in a CAD, the first row is the title and the second one the headers.
        """
        width, height = num_cols * col_width, num_rows * row_height
        block = self._dxf.blocks.new_anonymous_block("T")
        attributes = {"layer": "0", "color": _BY_BLOCK}
        for row in range(num_rows + 1):
            y = -row * row_height
            block.add_line((0, y), (width, y), dxfattribs=attributes)
        for column in range(num_cols + 1):
            inner = 0 < column < num_cols
            top = -row_height if inner else 0  # The title takes the whole row
            start, end = (column * col_width, top), (column * col_width, -height)
            block.add_line(start, end, dxfattribs=attributes)

        def write(x: float, row: int, text: str, align: TextEntityAlignment) -> None:
            item = block.add_text(
                str(text), height=row_height * 0.5, dxfattribs=attributes
            )
            item.set_placement((x, -(row + 0.5) * row_height), align=align)

        if title:
            write(width / 2, 0, title, TextEntityAlignment.MIDDLE_CENTER)
        for row, cells in enumerate([headers or [], *(data or [])], start=1):
            if row < num_rows:
                for column, text in enumerate(cells[:num_cols]):
                    x = column * col_width + _CELL_MARGIN * row_height
                    write(x, row, text, TextEntityAlignment.MIDDLE_LEFT)
        table = self._model.add_blockref(
            block.name,
            CADInterface.normalize_coordinate(insertion_point),
            dxfattribs=self._attributes(layer, color),
        )
        return str(table.dxf.handle)
