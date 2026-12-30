"""Offsets, corners, explode and match properties."""

import json
import math
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.corners import arc_of, cut_corner
from multicad_mcp.adapters.crossings import (
    Piece,
    arc_pieces,
    polyline_pieces,
    split_piece,
)
from multicad_mcp.adapters.dxf.geometry import read_pieces
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.adapters.offsetting import choose_side, offset_path, signed_area
from multicad_mcp.mcp_tools.shorthand import parse_entity_op_shorthand
from multicad_mcp.mcp_tools.tools.entities import register_entity_tools

SQUARE = [(0, 0), (10, 0), (10, 8), (0, 8)]
DUMBBELL = [(0, 0), (10, 0), (10, 4.5), (20, 4.5), (20, 0), (30, 0)]
DUMBBELL += [(30, 10), (20, 10), (20, 5.5), (10, 5.5), (10, 10), (0, 10)]
MOUTH = [(0, 0), (10, 0), (10, 4), (2, 4), (2, 5), (10, 5), (10, 10), (0, 10)]
CAVITY = [(0, 0), (20, 0), (20, 20), (9.5, 20), (9.5, 14), (15, 14), (15, 5)]
CAVITY += [(5, 5), (5, 14), (8.5, 14), (8.5, 20), (0, 20)]


def sides(vertices, bulges=None, closed=True):
    points = [(float(x), float(y), 0.0) for x, y in vertices]
    return polyline_pieces(points, bulges or [0.0] * len(points), closed)


def line(x1, y1, x2, y2, z=0.0):
    return Piece((x1, y1, z), (x2, y2, z))


@pytest.mark.parametrize(
    "vertices, wanted, distance, areas",
    [
        (SQUARE, "in", 1, [48]),
        (SQUARE, "out", 1, [120]),
        (SQUARE[::-1], "in", 1, [48]),
        (SQUARE[::-1], "out", 1, [120]),
        (DUMBBELL, "in", 1, [64, 64]),  # The neck has no width left
        (MOUTH, "in", 1, [16, 24]),
        (MOUTH, "out", 1, [144]),  # The mouth closes
        (CAVITY, "out", 1, [56, 484]),  # And leaves a hole
    ],
)
@pytest.mark.parametrize("origin", [(0, 0), (440000, 4470000)])
def test_offset_of_closed_polylines(vertices, wanted, distance, areas, origin):
    pieces = sides([(x + origin[0], y + origin[1]) for x, y in vertices])
    side = choose_side(pieces, wanted, True)
    paths = offset_path(pieces, side * distance, True)
    found = sorted(abs(signed_area(path)) for path in paths)
    assert found == pytest.approx(areas, abs=1e-3)
    for path in paths:
        assert all(a.end == pytest.approx(b.start) for a, b in zip(path, path[1:]))


@pytest.mark.parametrize("distance", [1, -1])
def test_offset_of_a_curve_made_of_many_short_sides(distance):
    angles = [math.tau * index / 300 for index in range(300)]
    pieces = sides([(100 * math.cos(a), 100 * math.sin(a)) for a in angles])
    (path,) = offset_path(pieces, distance, True)
    assert len(path) == 300
    assert signed_area(path) == pytest.approx(math.pi * (100 - distance) ** 2, rel=1e-3)


def test_offset_keeps_the_arcs():
    pieces = sides(SQUARE, [0, 1, 0, 0])  # Half a circle of radius 4
    ((_, arc, _, _),) = offset_path(pieces, 1, True)
    assert (arc.start[:2], arc.end[:2]) == ((10, 1), (10, 7))
    assert arc.bulge == pytest.approx(1)


@pytest.mark.parametrize("distance", [4, 5, 50])
def test_offset_without_room_is_an_error(distance):
    with pytest.raises(ValueError, match="no room"):
        offset_path(sides(SQUARE), distance, True)


@pytest.mark.parametrize(
    "point, side",
    [
        ((5, 3), 1),
        ((5, -3), -1),
        ((12, -1), -1),  # Outside of the corner
        ((-5, 0.1), 1),  # Beyond the start
        ((13, 9), -1),
    ],
)
def test_side_of_a_point(point, side):
    assert choose_side(sides(SQUARE[:3], closed=False), point, False) == side


def test_side_of_a_sharp_corner_and_an_arc():
    sharp = sides([(0, 0), (10, 0), (0, 1)], closed=False)
    assert choose_side(sharp, (12, 0.5), False) == -1
    circle = arc_pieces((0.0, 0.0, 0.0), 5.0, 0.0, math.tau)
    assert choose_side(circle, (1, 1), True) == choose_side(circle, "in", True) == 1


@pytest.mark.parametrize(
    "wanted, message",
    [("in", "needs a point"), ((5, 0), "on it"), ((-4, 0), "in line")],
)
def test_unclear_sides_are_errors(wanted, message):
    with pytest.raises(ValueError, match=message):
        choose_side(sides(SQUARE[:3], closed=False), wanted, False)


def test_split_piece_cuts_an_arc_and_ignores_its_ends():
    arc = Piece((1.0, 0.0, 0.0), (-1.0, 0.0, 0.0), 1.0)
    parts = split_piece(arc, [(0.0, 1.0, 0.0), arc.start, arc.end])
    assert [part.bulge for part in parts] == pytest.approx([math.tan(math.pi / 8)] * 2)


@pytest.mark.parametrize("flip_first", [False, True])
@pytest.mark.parametrize("flip_second", [False, True])
@pytest.mark.parametrize("angle", [20, 90, 160, 200, 300])
def test_fillet_is_tangent_to_both_lines(angle, flip_first, flip_second):
    ux, uy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    first, second = line(3, 0, 90, 0), line(5 * ux, 5 * uy, 90 * ux, 90 * uy)
    if flip_first:
        first = Piece(first.end, first.start)
    if flip_second:
        second = Piece(second.end, second.start)
    corner = cut_corner(first, second, 2, None)
    (x, y, _), radius, start, end = arc_of(corner.connector)
    assert radius == pytest.approx(2)
    assert abs(y) == pytest.approx(2)
    assert abs(x * uy - y * ux) == pytest.approx(2)  # Distance to the second line
    assert (end - start) % math.tau < math.pi
    assert (first.start == corner.first.start) == flip_first  # The far end stays


def test_chamfer_uses_a_distance_for_each_line():
    corner = cut_corner(line(0, 0, 10, 0), line(0, 0, 0, 10), 0, (1, 3))
    assert corner.connector == Piece((1, 0, 0), (0, 3, 0))
    assert (corner.first.start, corner.second.start) == ((1, 0, 0), (0, 3, 0))


@pytest.mark.parametrize(
    "second, message",
    [
        (line(0, 1, 10, 1), "parallel"),
        (line(0, 0, 0, 1), "too short"),
        (line(0, 0, 0, 10, z=5), "same height"),
    ],
)
def test_impossible_corners_are_errors(second, message):
    with pytest.raises(ValueError, match=message):
        cut_corner(line(0, 0, 10, 0), second, 2, None)


# ========== The tool, on a DXF drawing ==========


@pytest.fixture
def tool():
    mcp = MagicMock()
    register_entity_tools(mcp)
    return mcp.tool.return_value.call_args.args[0]


@pytest.fixture
def dxf(tool):
    adapter = EzdxfAdapter()
    model = adapter._model
    adapter._dxf.layers.add("LOCKED").lock()

    def run(operation, *entities):
        handles = [entity.dxf.handle for entity in entities]
        with patch(
            "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
        ):
            result = json.loads(tool(operation.format(*handles)))["results"][0]
        found = [result["handle"]] if result.get("handle") else []
        found += result.get("handles", [])
        found += [h for parts in result.get("exploded", {}).values() for h in parts]
        return result, [adapter._entity(handle) for handle in found]

    return SimpleNamespace(run=run, model=model, drawing=adapter._dxf)


STYLE = {"layer": "WALLS", "color": 1, "lineweight": 35, "ltscale": 2.0}


def test_offset_of_lines_and_arcs(dxf):
    wall = dxf.model.add_line((0, 0, 1), (10, 0, 1), STYLE)
    _, (copy,) = dxf.run("offset|{}|2|5,9", wall)
    assert (copy.dxf.start, copy.dxf.end) == ((0, 2, 1), (10, 2, 1))
    assert {name: copy.dxf.get(name) for name in STYLE} == STYLE
    arc = dxf.model.add_arc((0, 0), 5, 0, 90, dxfattribs={"extrusion": (0, 0, -1)})
    for side, radius in (("in", 4), ("out", 6), ("-1,1", 4)):  # Drawn from below
        assert dxf.run(f"offset|{{}}|1|{side}", arc)[1][0].dxf.radius == radius
    assert "no room" in dxf.run("offset|{}|5|in", arc)[0]["error"]


def test_offset_of_a_mirrored_polyline(dxf):
    attributes = {"extrusion": (0, 0, -1), "elevation": -3}
    outline = dxf.model.add_lwpolyline(SQUARE, close=True, dxfattribs=attributes)
    _, (copy,) = dxf.run("offset|{}|1|in", outline)
    pieces = read_pieces(copy)
    assert abs(signed_area(pieces)) == pytest.approx(48)
    assert {piece.start[2] for piece in pieces} == {3}
    assert max(piece.start[0] for piece in pieces) == pytest.approx(-1)


def test_offset_that_cannot_be_done_draws_nothing(dxf):
    wide = dxf.model.add_lwpolyline([(0, 0, 1, 1), (9, 0, 1, 1)], "xyse")
    ellipse = dxf.model.add_ellipse((0, 0), (5, 0), 0.5)
    locked = dxf.model.add_line((0, 0), (9, 0), {"layer": "LOCKED"})
    for operation, entity, error in (
        ("offset|{}|1|5,5", wide, "own width"),
        ("offset|{}|1|out", ellipse, "not a line"),
        ("offset|{}|1|5,5", locked, "locked"),
        ("offset|{}|-1|5,5", ellipse, "greater than 0"),
        ("offset|{}|1|left", ellipse, "must be 'in'"),
    ):
        result, _ = dxf.run(operation, entity)
        assert not result["success"] and error in result["error"]
    assert len(dxf.model) == 3


def test_fillet_and_chamfer(dxf):
    first = dxf.model.add_line((-1, 0), (10, 0), STYLE)
    second = dxf.model.add_line((0, 10), (0, 3))
    _, (arc,) = dxf.run("fillet|{},{}|2", first, second)
    assert arc.dxf.center.isclose((2, 2)) and arc.dxf.layer == "WALLS"
    assert (arc.dxf.start_angle % 360, arc.dxf.end_angle % 360) == pytest.approx(
        (180, 270)
    )
    assert first.dxf.start.isclose((2, 0)) and second.dxf.end.isclose((0, 2))
    result, created = dxf.run("fillet|{},{}", first, second)  # Back to a sharp corner
    assert result["success"] and not created
    assert first.dxf.start.isclose((0, 0)) and second.dxf.end.isclose((0, 0))
    _, (cut,) = dxf.run("chamfer|{},{}|1|3", first, second)
    assert cut.dxf.start.isclose((1, 0)) and cut.dxf.end.isclose((0, 3))


def test_corners_that_cannot_be_made_change_nothing(dxf):
    first = dxf.model.add_line((0, 0), (10, 0))
    short = dxf.model.add_line((0, 0), (0, 1))
    locked = dxf.model.add_line((0, 0), (0, 9), {"layer": "LOCKED"})
    circle = dxf.model.add_circle((0, 0), 1)
    paper = dxf.drawing.paperspace().add_line((0, 0), (0, 9))
    for other, error in (
        (short, "too short"),
        (locked, "locked"),
        (circle, "must be lines"),
        (paper, "same space"),
        (first, "two different"),
    ):
        result, _ = dxf.run("fillet|{},{}|5", first, other)
        assert not result["success"] and error in result["error"]
    assert not dxf.run("fillet|{}|5", first)[0]["success"]
    assert not dxf.run("fillet|{},{}|-5", first, locked)[0]["success"]
    assert (first.dxf.start, first.dxf.end) == ((0, 0, 0), (10, 0, 0))
    assert len(dxf.model) == 4


def test_explode_keeps_the_arcs_and_the_values_of_a_block(dxf):
    outline = dxf.model.add_lwpolyline(SQUARE, close=True, dxfattribs=STYLE)
    outline[1] = (10, 0, 0, 0, 1)
    _, parts = dxf.run("explode|{}", outline)
    kinds = sorted(part.dxftype() for part in parts)
    assert kinds == ["ARC", "LINE", "LINE", "LINE"]
    assert {part.dxf.layer for part in parts} == {"WALLS"} and not outline.is_alive

    block = dxf.drawing.blocks.new("ROOM")
    block.add_circle((0, 0), 1)
    block.add_attdef("NAME", (0, 0))
    block.add_attdef("SECRET", (0, 0), dxfattribs={"flags": 1})
    room = dxf.model.add_blockref("ROOM", (50, 0), {"rotation": 90})
    room.add_auto_attribs({"NAME": "Hall", "SECRET": "x"})
    _, parts = dxf.run("explode|{}", room)
    assert [part.dxftype() for part in parts] == ["CIRCLE", "TEXT"]
    assert parts[0].dxf.center.isclose((50, 0)) and parts[1].dxf.text == "Hall"


def test_what_cannot_be_exploded_stays(dxf):
    block = dxf.drawing.blocks.new("FIXED")
    block.add_line((0, 0), (1, 0))
    block.block_record.dxf.explode = 0
    fixed = dxf.model.add_blockref("FIXED", (0, 0))
    wall = dxf.model.add_line((0, 0), (1, 0))
    result, _ = dxf.run("explode|{},{},FFFF", fixed, wall)
    assert not result["success"] and len(result["skipped"]) == 3
    assert len(dxf.model) == 2


def test_matchprop(dxf):
    wall = dxf.model.add_line((0, 0), (1, 0), {**STYLE, "true_color": 255})
    plain = dxf.model.add_circle((0, 0), 1, {"color": 5})
    locked = dxf.model.add_circle((0, 0), 1, {"layer": "LOCKED"})
    result, _ = dxf.run("matchprop|{}|{},{}", wall, plain, locked)
    assert result["count"] == 1 and "its layer is locked" in result["skipped"]
    assert {name: plain.dxf.get(name) for name in STYLE} == STYLE
    assert plain.dxf.true_color == 255 and locked.dxf.color == 256
    dxf.run("matchprop|{}|{}", dxf.model.add_point((0, 0)), wall)
    assert not wall.dxf.hasattr("true_color") and wall.dxf.layer == "0"
    result, _ = dxf.run("matchprop|FFFF|{}", wall)
    assert not result["success"] and "FFFF" in result["error"]


# ========== The tool, on a CAD ==========

COMMON = dict(
    TrueColor="red",
    Linetype="BYLAYER",
    LinetypeScale=1.0,
    Lineweight=-1,
    EntityTransparency="0",
    Layer="WALLS",
    OwnerID=1,
    Normal=(0.0, 0.0, 1.0),
)


class CadEntity(SimpleNamespace):
    """An entity that can refuse the changes of one of its properties."""

    refused = None

    def __setattr__(self, name, value):
        if name == self.refused and value != getattr(self, name, value):
            raise RuntimeError(f"{name} refused")
        super().__setattr__(name, value)


def entity(handle, kind, **extra):
    values = {**COMMON, "Handle": handle, "ObjectName": kind, "Delete": MagicMock()}
    return CadEntity(**{**values, **extra})


def cad_line(handle, start, end, **extra):
    ends = {"StartPoint": (*start, 0.0), "EndPoint": (*end, 0.0)}
    return entity(handle, "AcDbLine", **{**ends, **extra})


@pytest.fixture
def cad(tool):
    document = MagicMock()
    document.ModelSpace.ObjectID = 1
    document.Layers = [
        SimpleNamespace(Name="WALLS", Lock=False),
        SimpleNamespace(Name="Locked", Lock=True),
    ]
    document.ModelSpace.AddArc.side_effect = lambda *args: entity(
        "N1", "AcDbArc", args=args
    )
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock(return_value=document)

    def run(operation, *entities):
        by_handle = {item.Handle: item for item in entities}
        document.HandleToObject.side_effect = by_handle.__getitem__
        with (
            patch(
                "multicad_mcp.adapters.adapter_manager.get_adapter",
                return_value=adapter,
            ),
            patch("win32com.client.VARIANT", lambda _kind, values: tuple(values)),
        ):
            return json.loads(tool(operation))["results"][0]

    return SimpleNamespace(run=run, document=document, model=document.ModelSpace)


@pytest.mark.parametrize(
    "side, normal, distance",
    [("out", 1.0, 2), ("in", 1.0, -2), ("out", -1.0, 2), ("-5,4", 1.0, -2)],
)
def test_cad_offset_of_a_polyline_uses_its_direction(cad, side, normal, distance):
    points = (0, 0, -10, 0, -10, 8, 0, 8)  # Clockwise, and so inside at the right
    if normal < 0:
        points = tuple(-v if i % 2 == 0 else v for i, v in enumerate(points))
    offset = MagicMock(return_value=(SimpleNamespace(Handle="N1"),))
    outline = entity(
        "A1",
        "AcDbPolyline",
        Coordinates=points,
        Closed=True,
        Elevation=0.0,
        GetBulge=lambda _index: 0.0,
        Offset=offset,
    )
    outline.Normal = (0.0, 0.0, normal)
    result = cad.run(f"offset|A1|2|{side}", outline)
    assert result["handles"] == ["N1"]
    # A positive distance is at the right of the direction that the CAD stores
    expected = -distance if normal > 0 else distance
    offset.assert_called_once_with(expected)


def test_cad_offset_of_a_line_is_the_other_way_round(cad):
    offset = MagicMock(return_value=(SimpleNamespace(Handle="N1"),))
    wall = cad_line("A1", (0.0, 0.0), (10.0, 0.0), Offset=offset)
    assert cad.run("offset|A1|2|5,5", wall)["success"]
    offset.assert_called_once_with(2)
    offset.side_effect = RuntimeError("-2147352567")
    assert "no room" in cad.run("offset|A1|2|5,5", wall)["error"]


def test_cad_fillet(cad):
    first = cad_line("A1", (0.0, 0.0), (10.0, 0.0))
    second = cad_line("B2", (0.0, 0.0), (0.0, 10.0))
    result = cad.run("fillet|A1,B2|2", first, second)
    assert result["success"] and result["handle"] == "N1"
    assert first.StartPoint == pytest.approx((2, 0, 0))
    assert second.StartPoint == pytest.approx((0, 2, 0))
    center, radius, start, end = cad.model.AddArc.call_args.args
    assert center == pytest.approx((2, 2, 0)) and radius == pytest.approx(2)
    assert start % math.tau == pytest.approx(math.pi)
    assert end % math.tau == pytest.approx(math.pi * 1.5)
    cad.document.SendCommand.assert_not_called()


def test_cad_fillet_that_fails_halfway_leaves_the_lines_as_they_were(cad):
    arc = entity("N1", "AcDbArc")
    cad.model.AddArc.side_effect = lambda *_args: arc
    first = cad_line("A1", (0.0, 0.0), (10.0, 0.0))
    second = cad_line("B2", (0.0, 0.0), (0.0, 10.0), refused="StartPoint")
    result = cad.run("fillet|A1,B2|2", first, second)
    assert not result["success"] and "refused" in result["error"]
    assert (first.StartPoint, first.EndPoint) == ((0, 0, 0), (10, 0, 0))
    arc.Delete.assert_called_once()
    cad.document.EndUndoMark.assert_called_once()


def cad_block(**extra):
    values = dict(Name="ROOM", GetAttributes=lambda: ())
    return entity("A1", "AcDbBlockReference", **{**values, **extra})


def test_cad_explode_writes_the_values_of_the_attributes(cad):
    attribute = dict(MTextAttribute=False, Alignment=0, InsertionPoint=(1, 2, 0))
    attribute |= dict(Height=1, StyleName="S", Rotation=0, ObliqueAngle=0)
    attribute |= dict(ScaleFactor=1, Invisible=False)
    name = entity("", "", TextString="Hall", **attribute)
    hidden = entity("", "", TextString="x", **{**attribute, "Invisible": True})
    circle = entity("N1", "AcDbCircle")
    definition = entity("N2", "AcDbAttributeDefinition", Constant=False)
    cad.model.AddText.side_effect = lambda *args: entity("N3", "AcDbText", args=args)
    room = cad_block(
        GetAttributes=lambda: (name, hidden), Explode=lambda: (circle, definition)
    )
    result = cad.run("explode|A1", room)
    assert result["exploded"] == {"A1": ["N1", "N3"]}
    cad.model.AddText.assert_called_once_with("Hall", (1, 2, 0), 1)
    definition.Delete.assert_called_once()
    room.Delete.assert_called_once()


def test_cad_explode_finds_the_parts_that_autocad_does_not_return(cad):
    drawn = [entity("A1", ""), entity("N1", "AcDbEllipse")]
    counts = iter([1, 2])
    type(cad.model).Count = property(lambda _self: next(counts))
    cad.model.Item.side_effect = drawn.__getitem__
    room = cad_block(Explode=lambda: ())
    assert cad.run("explode|A1", room)["exploded"] == {"A1": ["N1"]}


def test_cad_explode_never_deletes_what_has_no_parts(cad):
    cad.model.Count = 1
    room = cad_block(Explode=lambda: ())
    assert not cad.run("explode|A1", room)["success"]
    room.Delete.assert_not_called()


def test_cad_matchprop_is_complete_or_nothing(cad):
    wall = cad_line("A1", (0.0, 0.0), (1.0, 0.0), TrueColor="blue", Lineweight=35)
    good = entity("B2", "AcDbCircle")
    bad = entity("C3", "AcDbCircle", refused="Lineweight")
    locked = entity("D4", "AcDbCircle", Layer="LOCKED")
    result = cad.run("matchprop|A1|B2,C3,D4", wall, good, bad, locked)
    assert result["count"] == 1 and len(result["skipped"]) == 2
    assert (good.TrueColor, good.Lineweight) == ("blue", 35)
    assert bad.TrueColor == locked.TrueColor == "red"


def test_shorthand():
    assert parse_entity_op_shorthand("fillet|A1,B2")["radius"] == 0
    assert parse_entity_op_shorthand("matchprop|A1|B2,C3") == {
        "action": "matchprop",
        "source": "A1",
        "handles": "B2,C3",
    }
