"""Crossing points, snap points and the plan of the dashboard."""

import json
import math
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from multicad_mcp.adapters import AutoCADAdapter, crossings
from multicad_mcp.adapters.crossings import Piece, arc_pieces, middle
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.decorators import set_current_adapter
from multicad_mcp.mcp_tools.tools.entities import ENTITY_DISPATCH
from multicad_mcp.web import api

FAR = (440000.0, 4470000.0)  # Coordinates of a real survey


@pytest.fixture
def adapter():
    adapter = EzdxfAdapter()
    set_current_adapter(adapter)
    yield adapter
    set_current_adapter(None)


def line(x1, y1, x2, y2, z1=0.0, z2=0.0):
    return [Piece((x1, y1, z1), (x2, y2, z2))]


def circle(x, y, radius):
    return arc_pieces((x, y, 0.0), radius, 0.0, math.tau)


def flat(points):
    return sorted((round(x, 6) + 0.0, round(y, 6) + 0.0) for x, y, _ in points)


@pytest.mark.parametrize(
    "first, second, expected",
    [
        (line(0, 5, 10, 5), line(5, 0, 5, 10), [(5, 5)]),
        (line(0, 0, 5, 0), line(5, 0, 5, 5), [(5, 0)]),  # They touch
        (line(0, 0, 2, 0), line(5, -2, 5, 2), []),
        (line(0, 0, 10, 0), line(5, 0, 15, 0), []),  # Along the same line
        (line(0, 0, 10, 0), line(5, -5, 5, 5, 3, 3), []),  # Another height
        (line(0, 0, 10, 0, 0, 10), line(5, -5, 5, 5, 5, 5), [(5, 0)]),
        (circle(0, 0, 5), line(-10, 3, 10, 3), [(-4, 3), (4, 3)]),
        (circle(0, 0, 5), line(-10, 5, 10, 5), [(0, 5)]),  # Tangent
        (circle(0, 0, 5), circle(8, 0, 5), [(4, -3), (4, 3)]),
        (circle(0, 0, 5), circle(10, 0, 5), [(5, 0)]),
        (circle(0, 0, 5), circle(0, 0, 5), []),
        (arc_pieces((0, 0, 0), 5, 0, math.pi), line(3, -9, 3, 9), [(3, 4)]),
    ],
)
def test_crossings(first, second, expected):
    x, y = FAR

    def moved(pieces):
        return [
            Piece((a[0] + x, a[1] + y, a[2]), (b[0] + x, b[1] + y, b[2]), bulge)
            for a, b, bulge in pieces
        ]

    for pair in ((first, second), (second, first)):
        assert flat(crossings._different(crossings.crossings(*pair))) == expected
    far = crossings._different(crossings.crossings(moved(first), moved(second)))
    found = sorted((px - x, py - y) for px, py, _ in far)
    assert len(found) == len(expected)
    for point, other in zip(found, expected):
        assert math.dist(point, other) < 1e-5


def test_middle_of_an_arc():
    assert middle(Piece((0, 0, 0), (2, 0, 0), 1.0)) == (1, -1, 0)


def _run(action, **spec):
    return ENTITY_DISPATCH[action][0](spec)


def test_intersections_include_the_closing_side_and_blocks(adapter):
    room = adapter.draw_polyline([(0, 0), (10, 0), (10, 10), (0, 10)], closed=True)
    wall = adapter.draw_line((-5, 5), (30, 5))
    block = adapter._dxf.blocks.new("DOOR")
    block.add_line((0, -1), (0, 1))
    block.add_circle((3, 0), 1)
    door = adapter._model.add_blockref("DOOR", (20, 5)).dxf.handle
    text = adapter._model.add_text("Hall").dxf.handle
    result = _run("intersections", handles=[room, wall, door, text])
    found = {
        (tuple(item["point"][:2]), frozenset(item["handles"]))
        for item in result["points"]
    }
    assert found == {
        ((0, 5), frozenset((room, wall))),
        ((10, 5), frozenset((room, wall))),
        ((20, 5), frozenset((door, wall))),
        ((22, 5), frozenset((door, wall))),
        ((24, 5), frozenset((door, wall))),
    }
    assert list(result["skipped"].values()) == [{"count": 1, "handles": [text]}]


def test_intersections_of_a_corner_are_not_repeated(adapter):
    room = adapter.draw_polyline([(0, 0), (10, 0), (10, 10)], closed=True)
    wall = adapter.draw_line((5, -5), (15, 5))
    assert _run("intersections", handles=f"{room},{wall}")["count"] == 1


def test_intersections_of_mirrored_entities(adapter):
    points = [(0, 0), (4, 0, 0, 0, 1), (4, 6), (0, 6)]
    room = adapter._model.add_lwpolyline(
        points, close=True, dxfattribs={"extrusion": (0, 0, -1)}
    )
    wall = adapter.draw_line((-20, 3), (20, 3))
    result = _run("intersections", handles=[room.dxf.handle, wall])
    assert flat(item["point"] for item in result["points"]) == [(-7, 3), (0, 3)]


def test_other_curves(adapter):
    model = adapter._model
    ellipse = model.add_ellipse((0, 0), (6, 0), 0.5, 0, math.pi).dxf.handle
    spline = model.add_spline([(20, 0), (25, 5), (30, 0)]).dxf.handle
    path = model.add_polyline3d([(40, 0, 0), (50, 0, 10), (50, 9, 10)]).dxf.handle
    model.add_mesh()
    axis = adapter.draw_line((0, -9), (0, 9))
    result = _run("intersections", handles=[ellipse, axis])
    assert flat(item["point"] for item in result["points"]) == [(0, 3)]
    for handle, x, y, kind, z in (
        (ellipse, 6, 0, "endpoint", 0),
        (ellipse, -6, 0, "endpoint", 0),
        (ellipse, 0, 0, "center", 0),
        (spline, 30, 0, "endpoint", 0),
        (path, 45, 0, "midpoint", 5),
    ):
        snaps = _run("snap", point=f"{x},{y}", tolerance=0.01, kinds=kind)["snaps"]
        assert [snap["handles"] for snap in snaps] == [[handle]]
        assert snaps[0]["point"] == pytest.approx([x, y, z])


def test_intersections_by_layer(adapter):
    adapter.draw_line((0, 0), (10, 10), layer="WALLS")
    adapter.draw_line((0, 10), (10, 0), layer="WALLS")
    adapter.draw_line((0, 5), (10, 5))
    result = _run("intersections", layer="walls")
    assert [item["point"] for item in result["points"]] == [[5, 5, 0]]
    with pytest.raises(CADOperationError, match="no layer"):
        _run("intersections", layer="nope")
    assert not _run("intersections", layer="0")["success"]


def test_intersections_have_a_limit(adapter, monkeypatch):
    monkeypatch.setattr(crossings, "_MAX_PAIRS", 2)
    handles = [adapter.draw_line((0, i), (10, 10 - i)) for i in range(4)]
    with pytest.raises(CADOperationError, match="fewer"):
        _run("intersections", handles=handles)


def test_snap(adapter):
    wall = adapter.draw_line((0, 5), (10, 5))
    other = adapter.draw_line((0, 5), (0, 9))
    column = adapter.draw_circle((20, 20), 5)
    result = _run("snap", point="0.1,5.05", tolerance="1")
    assert result["snaps"] == [
        {
            "kind": "endpoint",
            "point": [0, 5, 0],
            "distance": 0.111803,
            "handles": [wall, other],
        }
    ]
    (snap,) = _run("snap", point="5,5.5", tolerance=1, kinds="midpoint")["snaps"]
    assert (snap["point"], snap["handles"]) == ([5, 5, 0], [wall])
    (snap,) = _run("snap", point="20,19", tolerance=2)["snaps"]
    assert (snap["kind"], snap["handles"]) == ("center", [column])
    assert _run("snap", point="100,100", tolerance=1)["count"] == 0


def test_snap_to_arcs_and_the_closing_side(adapter):
    adapter.draw_arc((0, 0), 5, 0, 90)
    adapter.draw_polyline([(20, 0), (30, 0), (30, 10), (20, 10)], closed=True)
    half = 5 * math.sqrt(0.5)
    (snap,) = _run("snap", point=f"{half},{half}", tolerance=0.1)["snaps"]
    assert snap["kind"] == "midpoint"
    (snap,) = _run("snap", point="20,5", tolerance=0.1)["snaps"]
    assert snap["kind"] == "midpoint"


@pytest.mark.parametrize(
    "spec, message",
    [
        ({"tolerance": 0}, "greater than 0"),
        ({"tolerance": ""}, "empty"),
        ({"tolerance": 1, "kinds": "corner"}, "Unknown kinds: corner"),
    ],
)
def test_snap_errors(adapter, spec, message):
    with pytest.raises(ValueError, match=message):
        _run("snap", point="0,0", **spec)


def test_plan(adapter):
    adapter._dxf.layers.add("ROOMS", color=1)
    adapter._dxf.layers.add("HIDDEN").off()
    room = adapter._model.add_lwpolyline(
        [(0, 0), (10, 0), (10, 5), (0, 5)], close=True, dxfattribs={"layer": "rooms"}
    ).dxf.handle
    inner = adapter.draw_circle((5, 2.5), 1)
    adapter._model.add_circle((0, 0), 90, dxfattribs={"layer": "HIDDEN"})
    adapter.set_entity_metadata([room], {"name": "Hall"})
    plan = adapter.get_plan()
    assert plan["layers"] == ["0", "ROOMS"]
    assert plan["size"] == [1_000_000, 500_000]
    assert (plan["units"], plan["metres"]) == ("mm", 0.001)
    square = next(shape for shape in plan["shapes"] if shape["layer"] == "ROOMS")
    assert (square["color"], square["weight"]) == ("#ff0000", 0.25)
    assert square["paths"][0].startswith("M0 500000l1000000 0l0 -500000")
    small, large = plan["outlines"]
    assert small["handle"] == inner and small["area"] == pytest.approx(math.pi)
    assert (large["name"], large["area"], large["perimeter"]) == ("Hall", 50, 30)
    assert large["path"] == "M0 500000L1000000 500000L1000000 0L0 0Z"
    json.dumps(plan, allow_nan=False)


def test_filled_areas_are_not_joined(adapter):
    for x in (0, 1):
        hatch = adapter._model.add_hatch(color=1)
        hatch.paths.add_polyline_path([(x, 0), (x + 2, 0), (x + 2, 2), (x, 2)])
    (shape,) = adapter.get_plan()["shapes"]
    assert shape["weight"] == 0 and len(shape["paths"]) == 2


def test_plan_of_an_empty_drawing(adapter):
    plan = adapter.get_plan()
    assert plan["shapes"] == plan["outlines"] == plan["layers"] == []


def test_plan_endpoint(adapter, monkeypatch):
    client = TestClient(api.api_app, base_url="http://127.0.0.1")
    monkeypatch.setattr(
        "multicad_mcp.adapters.adapter_manager.get_adapter", lambda **_: adapter
    )
    adapter.draw_line((0, 0), (10, 0))
    assert client.get("/api/cad/plan").json()["plan"]["name"] == "Drawing1.dxf"
    adapter.get_plan = MagicMock(side_effect=CADOperationError("plan", "no copy"))
    api._copy.update(of=None)  # As after using a tool
    answer = client.get("/api/cad/plan").json()
    assert not answer["success"] and "no copy" in answer["error"]


class FakeCad:
    """A CAD that writes a DXF copy of a drawing."""

    def __init__(self, source, monkeypatch, count=1, writes=True):
        self.folder = None
        self.selection = MagicMock(Count=count)
        document = MagicMock(Name="Plan.dwg")
        document.SelectionSets.Add.return_value = self.selection

        def export(path, extension, _selection):
            self.folder = path
            if writes:
                shutil.copy(source, f"{path}.{extension.lower()}")

        document.Export.side_effect = export
        self.document = document
        self.adapter = AutoCADAdapter("autocad")
        monkeypatch.setattr(self.adapter, "_get_document", lambda *_: document)


def test_a_cad_uses_a_copy(adapter, tmp_path, monkeypatch):
    first = adapter.draw_line((0, 0), (10, 0))
    second = adapter.draw_line((5, -5), (5, 5))
    source = tmp_path / "source.dxf"
    adapter._dxf.saveas(source)
    cad = FakeCad(source, monkeypatch)
    (found,) = cad.adapter.find_intersections([first, second])["points"]
    assert found["point"] == (5, 0, 0) and set(found["handles"]) == {first, second}
    assert cad.adapter.find_snap_points(9, 0, 2)[0]["point"] == (10, 0, 0)
    assert cad.adapter.get_plan()["name"] == "Plan.dwg"
    assert cad.adapter.reading_copy().get_entity_counts() == {"Line": 2}
    cad.selection.Delete.assert_called()
    assert not Path(cad.folder).parent.exists()


def test_a_cad_that_writes_no_copy(tmp_path, monkeypatch):
    cad = FakeCad(None, monkeypatch, writes=False)
    with pytest.raises(CADOperationError, match="did not write"):
        cad.adapter.get_plan()


def test_an_empty_drawing_in_a_cad(monkeypatch):
    cad = FakeCad(None, monkeypatch, count=0)
    assert cad.adapter.get_plan()["shapes"] == []
    assert cad.adapter.reading_copy() is cad.adapter
    cad.document.Export.assert_not_called()
