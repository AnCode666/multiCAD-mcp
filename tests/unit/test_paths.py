"""Trim, extend, join and the outline around a point."""

import json
import math
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.crossings import Piece, arc_pieces, nearest_on, part_of
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.adapters.offsetting import signed_area
from multicad_mcp.adapters.outline_geometry import in_outline
from multicad_mcp.adapters.tracing import trace_outline
from multicad_mcp.adapters.trimming import extend_path, join_paths, trim_path
from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.shorthand import parse_entity_op_shorthand
from multicad_mcp.mcp_tools.tools.entities import register_entity_tools

FAR = (440000.0, 4470000.0)


def line(x1, y1, x2, y2, z=0.0):
    return Piece((float(x1), float(y1), z), (float(x2), float(y2), z))


def ends(path):
    return [tuple(round(v, 6) + 0.0 for v in end[:2]) for p in path for end in p[:2]]


HALF = Piece((10.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0)  # Over the X axis, radius 5


def test_part_of_an_arc():
    quarter = part_of(HALF, 0.0, 0.5)
    assert quarter.end[:2] == pytest.approx((5, 5))
    assert quarter.bulge == pytest.approx(math.tan(math.pi / 8))
    back = part_of(HALF, 0.5, 0.0)
    assert back.end == HALF.start and back.bulge == pytest.approx(-quarter.bulge)
    assert nearest_on(HALF, 5, 7) == pytest.approx((2, 0.5))


def test_trim_between_two_limits_leaves_two_parts():
    limits = [line(3, -1, 3, 1), line(7, -1, 7, 1)]
    parts = trim_path([line(0, 0, 10, 0)], False, limits, 5, 0)
    assert [ends(part) for part in parts] == [[(0, 0), (3, 0)], [(7, 0), (10, 0)]]
    (part,) = trim_path([line(0, 0, 10, 0)], False, limits, 1, 0)
    assert ends(part) == [(3, 0), (10, 0)]


def test_trim_of_a_closed_path_goes_over_its_start():
    square = [line(0, 0, 9, 0), line(9, 0, 9, 9), line(9, 9, 0, 9), line(0, 9, 0, 0)]
    limits = [line(3, -1, 3, 10)]
    (part,) = trim_path(square, True, limits, 9, 5)
    assert ends(part) == [(3, 9), (0, 9), (0, 9), (0, 0), (0, 0), (3, 0)]
    (part,) = trim_path(square, True, limits, 0, 5)
    assert ends(part) == [(3, 0), (9, 0), (9, 0), (9, 9), (9, 9), (3, 9)]


@pytest.mark.parametrize(
    "closed, limit",
    [
        (False, line(20, -1, 20, 1)),
        (False, line(10, -1, 10, 1)),  # It only touches the end
        (True, line(5, 4, 5, 6)),  # A closed one needs two points
    ],
)
def test_trim_without_enough_cuts_is_an_error(closed, limit):
    path = arc_pieces((5.0, 0.0, 0.0), 5.0, 0.0, math.tau)
    with pytest.raises(ValueError, match="cut it"):
        trim_path(path if closed else [line(0, 0, 10, 0)], closed, [limit], 1, 0)


def test_extend_goes_to_the_first_limit():
    limits = [line(20, -1, 20, 1), line(15, -1, 15, 1), line(-9, -1, -9, 1)]
    path = [line(0, 0, 10, 0)]
    assert ends(extend_path(path, limits)) == [(0, 0), (15, 0)]
    assert ends(extend_path(path, limits, near=(1, 1))) == [(-9, 0), (10, 0)]
    with pytest.raises(ValueError, match="reach"):  # It passes at one side of it
        extend_path(path, [line(20, 1, 20, 5)])


def test_extend_keeps_the_radius_of_an_arc():
    (arc,) = extend_path([HALF], [line(5, -9, 5, 0)], near=(0, 0))
    assert arc.end[:2] == pytest.approx((5, -5))
    assert 4 * math.atan(arc.bulge) == pytest.approx(math.pi * 1.5)


def test_join_in_any_order_and_direction():
    paths = {
        "A": [line(0, 0, 10, 0)],
        "C": [line(0, 8, 0, 0)],
        "B": [Piece((10.0, 8.0, 0.0), (10.0, 0.0, 0.0), -1.0)],
        "D": [line(0, 8, 10, 8)],
    }
    path, closed = join_paths(paths, 1e-6)
    assert closed and [piece.bulge for piece in path] == [0, 1, 0, 0]
    del paths["C"]
    path, closed = join_paths(paths, 1e-6)
    assert not closed and ends(path)[0] == (0, 0) and ends(path)[-1] == (0, 8)


def test_join_closes_only_the_allowed_gaps():
    paths = {"A": [line(0, 0, 10, 0)], "B": [line(10.02, 0, 10, 9)]}
    with pytest.raises(ValueError, match="B is not joined: there is a gap of 0.02"):
        join_paths(paths, 1e-6)
    assert ends(join_paths(paths, 0.05)[0]) == [(0, 0), (10, 0), (10, 0), (10, 9)]
    with pytest.raises(ValueError, match="more than one"):
        join_paths({**paths, "C": [line(10, 0, 20, 0)]}, 0.05)
    with pytest.raises(ValueError, match="same height"):
        join_paths({**paths, "C": [line(10, 9, 20, 0, z=3)]}, 0.05)


WALLS = [
    line(-2, 0, 12, 0),
    line(10, -2, 10, 12),
    line(-2, 8, 12, 8),
    line(0, 9, 0, -2),
]


def traced(pieces, x, y, origin=(0, 0)):
    moved = [
        Piece(
            (a[0] + origin[0], a[1] + origin[1], a[2]),
            (b[0] + origin[0], b[1] + origin[1], b[2]),
            bulge,
        )
        for a, b, bulge in pieces
    ]
    outline = trace_outline(moved, x + origin[0], y + origin[1])
    return round(signed_area(outline.path), 4), len(outline.loose_ends)


@pytest.mark.parametrize("origin", [(0, 0), FAR])
@pytest.mark.parametrize(
    "inside, area, loose",
    [
        ([], 80, 0),
        ([line(5, 0, 5, 4)], 80, 1),  # A wall that ends inside
        ([line(5, -1, 5, 9)], 40, 0),
        ([line(0, 0, 10, 0), line(0, 0, 0, 8)], 80, 0),  # Drawn twice
        (arc_pieces((3.0, 3.0, 0.0), 1.0, 0.0, math.tau), 80, 0),  # A column
        ([line(0, 2, 2, 2), line(2, 2, 2, 0)], 76, 0),
        ([line(0, 2, 1, 3), line(1, 3, 1, 1), line(1, 1, 0, 2)], 80, 0),  # Touches
        ([Piece((10.0, 0.0, 5.0), (10.0, 8.0, 5.0), 1.0)], 80, 0),  # A bay window
    ],
)
def test_outline_around_a_point(inside, area, loose, origin):
    assert traced(WALLS + inside, 7, 6.5, origin) == (area, loose)


def test_outline_with_arcs():
    room = [line(0, 0, 10, 0), Piece((10.0, 0.0, 0.0), (10.0, 8.0, 0.0), 1.0)]
    room += [line(10, 8, 0, 8), line(0, 8, 0, 0)]
    assert traced(room, 5, 5) == (pytest.approx(80 + 8 * math.pi, abs=1e-3), 0)
    circle = arc_pieces((0.0, 0.0, 0.0), 2.0, 0.0, math.tau)
    assert traced(circle, 0, 0) == (pytest.approx(4 * math.pi, abs=1e-3), 0)


def test_outline_with_an_arc_almost_along_a_wall():
    """They cross twice in 0.26 mm, and the walk went around in between for ever."""
    chord, bulge = 37.0, 0.02
    radius = chord * (1 + bulge**2) / (4 * bulge)
    tilt = math.asin(chord / 2 / radius) - math.asin(2.6e-4 / 2 / radius)
    start = (-chord * math.cos(tilt), chord * math.sin(tilt), 0.0)
    room = [line(-60, 0, 60, 0), line(0, 0, 0, -30), line(-60, -30, 60, -30)]
    room += [line(-50, -40, -50, 40), Piece(start, (0.0, 0.0, 0.0), bulge)]
    assert traced(room, -5, -5) == (pytest.approx(1500, abs=1e-3), 0)


def test_ends_that_almost_match_are_the_same():
    room = [line(0, 0, 10, 0), line(10.000006, 0, 10, 8), line(10, 8, 0, 8)]
    room += [line(0, 7.999994, 0, 0.000006)]
    assert traced(room, 5, 5, FAR) == (pytest.approx(80, abs=1e-3), 0)


def test_a_gap_is_an_error_that_says_where():
    room = [
        line(0, 0, 10, 0),
        line(10, 0, 10, 8),
        line(10, 8, 0.1, 8),
        line(0, 8, 0, 0),
    ]
    with pytest.raises(ValueError, match="loose ends at 0,8 and 0.1,8|0.1,8 and 0,8"):
        trace_outline(room, 5, 5)
    far = [line(10, 0, 10, 4470000.25)]
    with pytest.raises(ValueError, match="10,4470000.25"):
        trace_outline(far, 5, 5)
    with pytest.raises(ValueError, match="on a line"):
        trace_outline(WALLS, 5, 0)
    with pytest.raises(ValueError, match="no lines"):
        trace_outline([], 5, 0)


@pytest.mark.parametrize("angle", [0, 90, 180, 37])
def test_the_center_of_a_circle_is_inside(angle):
    x, y = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    x, y = round(x, 1), round(y, 1)
    assert in_outline(0, 0, [(x, y), (-x, -y)], [1.0, 1.0])
    assert in_outline(0, 0, [(x, y), (-x, -y)], [-1.0, -1.0])


# ========== The tool, on a DXF drawing ==========


@pytest.fixture
def tool():
    mcp = MagicMock()
    register_entity_tools(mcp)
    return mcp.tool.return_value.call_args.args[0]


@pytest.fixture
def dxf(tool):
    adapter = EzdxfAdapter()
    adapter._dxf.layers.add("LOCKED").lock()

    def run(operation, *entities):
        handles = [entity.dxf.handle for entity in entities]
        with patch(
            "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
        ):
            result = json.loads(tool(operation.format(*handles)))["results"][0]
        found = result.get("handles") or [result[k] for k in ["handle"] if k in result]
        return result, [adapter._entity(handle) for handle in found]

    return SimpleNamespace(run=run, model=adapter._model, drawing=adapter._dxf)


def test_trim_keeps_the_entity_and_its_style(dxf):
    wall = dxf.model.add_line((0, 0), (10, 0), {"layer": "WALLS", "color": 1})
    limits = [dxf.model.add_line((x, -1), (x, 1)) for x in (3, 7)]
    _, (first, second) = dxf.run("trim|{}|{},{}|5,0", wall, *limits)
    assert first is wall and wall.dxf.end == (3, 0) and second.dxf.start == (7, 0)
    assert (second.dxf.layer, second.dxf.color) == ("WALLS", 1)


def test_trim_of_a_circle_makes_an_arc(dxf):
    circle = dxf.model.add_circle((0, 0), 5, {"layer": "WALLS"})
    limit = dxf.model.add_line((0, -9), (0, 9))
    _, (arc,) = dxf.run("trim|{}|{}|5,0", circle, limit)
    assert not circle.is_alive and arc.dxf.layer == "WALLS"
    angles = (arc.dxf.start_angle % 360, arc.dxf.end_angle % 360)
    assert angles == pytest.approx((90, 270))


@pytest.mark.parametrize("add", ["add_lwpolyline", "add_polyline2d"])
def test_trim_of_mirrored_and_old_polylines(dxf, add):
    below = {"extrusion": (0, 0, -1)}
    points = [(0, 0, 0), (10, 0, 1), (10, 8, 0)]
    path = getattr(dxf.model, add)(points, format="xyb", dxfattribs=below)
    limit = dxf.model.add_line((-5, -1), (-5, 1))
    _, (left,) = dxf.run("trim|{}|{}|-1,0", path, limit)
    outline = dxf.run("extend|{}|{}", left, dxf.model.add_line((0, -1), (0, 1)))[1]
    first, *_, last = outline[0].vertices_in_wcs()
    assert first.isclose((0, 0)) and last.isclose((-10, 8))


def test_extend_up_to_a_block(dxf):
    dxf.drawing.blocks.new("DOOR").add_line((0, -5), (0, 5))
    door = dxf.model.add_blockref("DOOR", (20, 0))
    wall = dxf.model.add_line((0, 0), (10, 0))
    assert dxf.run("extend|{}|{}", wall, door)[1] == [wall]
    assert wall.dxf.end == (20, 0)


def test_join_uses_the_first_entity(dxf):
    first = dxf.model.add_line((0, 0), (10, 0), {"layer": "WALLS"})
    arc = dxf.model.add_arc((10, 4), 4, 270, 90)
    result, (path,) = dxf.run("join|{},{}", first, arc)
    assert not result["closed"] and path.dxf.layer == "WALLS"
    top = dxf.model.add_lwpolyline([(0, 0), (0, 8), (10, 8)])
    result, joined = dxf.run("join|{},{}", path, top)
    assert result["closed"] and joined == [path] and path.closed
    assert len(dxf.model) == 1 and len(path) == 4


def test_what_cannot_be_done_changes_nothing(dxf):
    wall = dxf.model.add_line((0, 0), (10, 0))
    locked = dxf.model.add_line((5, -5), (5, 5), {"layer": "LOCKED"})
    room = dxf.model.add_lwpolyline([(0, 0), (9, 0), (9, 9)], close=True)
    wide = dxf.model.add_lwpolyline([(0, 1, 1, 1), (9, 1, 1, 1)], "xyse")
    text = dxf.model.add_text("a")
    paper = dxf.drawing.paperspace().add_line((5, -5), (5, 5))
    for operation, entities, error in (
        ("trim|{}|{}|5,0", (locked, wall), "locked"),
        ("trim|{}|{}|5,1", (wide, locked), "own width"),
        ("trim|{}|{}|5,0", (wall, paper), "same space"),
        ("trim|{}|{}|5,0", (wall, text), "not a line"),
        ("trim|{}|FFFF|5,0", (wall,), "no such entity"),
        ("extend|{}|{}", (room, wall), "closed"),
        ("join|{},{}", (wall, locked), "locked"),
        ("join|{},{}", (wall, room), "is closed"),
        ("join|{},{}", (wall, wall), "two entities"),
        ("boundary|50,50", (), "no closed outline"),
    ):
        result, _ = dxf.run(operation, *entities)
        assert not result["success"] and error in result["error"], operation
    assert len(dxf.model) == 5 and wall.dxf.end == (10, 0)


def test_boundary_only_sees_visible_lines(dxf):
    for wall in WALLS:
        dxf.model.add_line(wall.start, wall.end)
    dxf.drawing.layers.add("HIDDEN").off()
    dxf.model.add_line((0, 4), (10, 4), {"layer": "HIDDEN"})
    result, (outline,) = dxf.run("boundary|5,5|ROOMS")
    assert result["area"] == 80 and outline.closed and outline.dxf.layer == "ROOMS"
    assert "loose_ends" not in result
    dxf.model.add_line((5, 0), (5, 3))
    assert dxf.run("boundary|2,5")[0]["loose_ends"] == [[5, 3]]


# ========== The tool, on a CAD ==========

STYLE = dict(TrueColor="red", Linetype="BYLAYER", LinetypeScale=1.0, Lineweight=-1)
STYLE |= dict(EntityTransparency="0", Layer="WALLS", OwnerID=1, Normal=(0.0, 0.0, 1.0))


def cad_line(handle, *points, **extra):
    x1, y1, x2, y2 = map(float, points)
    values = dict(STYLE, Handle=handle, ObjectName="AcDbLine", Delete=MagicMock())
    values |= dict(StartPoint=(x1, y1, 0.0), EndPoint=(x2, y2, 0.0))
    return SimpleNamespace(**{**values, **extra})


@pytest.fixture
def cad(tool):
    document = MagicMock()
    document.ModelSpace.ObjectID = 1
    document.ActiveLayer = SimpleNamespace(Name="0", Lock=False)
    document.Layers = [SimpleNamespace(Name="LOCKED", Lock=True)]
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
            result = json.loads(tool(operation))["results"][0]
        document.SendCommand.assert_not_called()
        return result

    return SimpleNamespace(run=run, adapter=adapter, model=document.ModelSpace)


def test_cad_trim_copies_the_line_for_the_second_part(cad):
    copy = cad_line("N1", 0, 0, 10, 0)
    wall = cad_line("A1", 0, 0, 10, 0, Copy=lambda: copy)
    limits = cad_line("B2", 3, -1, 3, 1), cad_line("C3", 7, -1, 7, 1)
    result = cad.run("trim|A1|B2,C3|5,0", wall, *limits)
    assert result["handles"] == ["A1", "N1"]
    assert wall.EndPoint == (3, 0, 0) and copy.StartPoint == (7, 0, 0)


def test_cad_join_deletes_the_lines_only_when_it_is_done(cad):
    first, second = cad_line("A1", 0, 0, 10, 0), cad_line("B2", 10, 0, 10, 8)
    cad.model.AddLightWeightPolyline.return_value.Handle = "N1"
    assert cad.run("join|A1,B2", first, second)["handle"] == "N1"
    cad.model.AddLightWeightPolyline.assert_called_once_with((0, 0, 10, 0, 10, 8))
    first.Delete.assert_called_once()
    second.Delete.assert_called_once()

    first, second = cad_line("A1", 0, 0, 10, 0), cad_line("B2", 10, 1, 10, 8)
    assert "gap of 1" in cad.run("join|A1,B2", first, second)["error"]
    first.Delete.assert_not_called()


def test_cad_polyline_that_fails_halfway_stays_as_it_was(cad):
    class Polyline(SimpleNamespace):
        def SetBulge(self, _index, bulge):
            if len(self.Coordinates) != 6:
                raise RuntimeError("refused")

    values = dict(STYLE, Handle="A1", ObjectName="AcDbPolyline", Elevation=0.0)
    values |= dict(Closed=False, ConstantWidth=0.0, GetBulge=lambda _index: 0.0)
    path = Polyline(Coordinates=(0, 0, 10, 0, 10, 8), **values)
    result = cad.run("trim|A1|B2|10,8", path, cad_line("B2", 5, -1, 5, 1))
    assert "refused" in result["error"]
    assert path.Coordinates == (0, 0, 10, 0, 10, 8)


def test_cad_boundary_is_found_on_a_copy(cad):
    copy = MagicMock()
    copy.outline_at.return_value = trace_outline(WALLS, 5, 5)
    cad.adapter._dxf_copy = MagicMock(return_value=copy)
    cad.model.AddLightWeightPolyline.return_value.Handle = "N1"
    result = cad.run("boundary|5,5")
    assert (result["handle"], result["area"]) == ("N1", 80)
    copy.outline_at.side_effect = CADOperationError("boundary", "there is none")
    assert not cad.run("boundary|5,5")["success"]
    assert cad.model.AddLightWeightPolyline.call_count == 1


def test_shorthand():
    assert parse_entity_op_shorthand("trim|A1|B2,C3|5,0") == {
        "action": "trim",
        "handle": "A1",
        "limits": "B2,C3",
        "point": "5,0",
    }
    assert "point" not in parse_entity_op_shorthand("extend|A1|B2")
