"""Walls and windows of a floor, for the energy certificate."""

import json
import math

import pytest

from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.decorators import set_current_adapter
from multicad_mcp.mcp_tools.shorthand import parse_entity_ops_input
from multicad_mcp.mcp_tools.tools.entities import ENTITY_DISPATCH

ROOM = [(0, 0), (10, 0), (10, 8), (0, 8)]  # South, east, north and west


@pytest.fixture
def adapter():
    adapter = EzdxfAdapter()
    adapter._dxf.header["$INSUNITS"] = 6
    adapter._dxf.layers.add("WIN")
    set_current_adapter(adapter)
    yield adapter
    set_current_adapter(None)


def _run(text):
    (spec,) = parse_entity_ops_input(text)
    return ENTITY_DISPATCH["envelope"][0](spec)


def _outline(adapter, points=ROOM, **attributes):
    line = adapter._model.add_lwpolyline(points, close=True, dxfattribs=attributes)
    return line.dxf.handle


def _facing(result):
    return [wall["orientacion"] for wall in result["opacos"]]


@pytest.mark.parametrize(
    "points, expected",
    [(ROOM, ["S", "E", "N", "O"]), (ROOM[::-1], ["N", "E", "S", "O"])],
)
def test_the_walls_look_outside_in_any_direction(adapter, points, expected):
    result = _run(f"envelope|{_outline(adapter, points)}|2.5")
    assert _facing(result) == expected
    assert sorted(wall["superficie"] for wall in result["opacos"]) == [20, 20, 25, 25]
    assert result["floor_area_m2"] == 80


def test_a_mirrored_outline(adapter):
    points = [(-x, y) for x, y in ROOM]
    handle = _outline(adapter, points, extrusion=(0, 0, -1))
    result = _run(f"envelope|{handle}|2.5")
    assert _facing(result) == ["S", "E", "N", "O"]
    assert result["opacos"][1]["start"] == [10, 0]


@pytest.mark.parametrize(
    "north, expected",
    [(0, ["E", "N", "O", "S"]), (135, ["SO", "SE", "NE", "NO"]), (80, list("SENO"))],
)
def test_north(adapter, north, expected):
    assert _facing(_run(f"envelope|{_outline(adapter)}|3||||{north}")) == expected


def test_windows(adapter):
    handle = _outline(adapter)
    block = adapter._dxf.blocks.new("W")
    block.add_lwpolyline([(0, 0), (1.2, 0), (1.2, 0.3), (0, 0.3)], close=True)
    block.add_text("V1")
    model, style = adapter._model, {"layer": "WIN"}
    south = model.add_blockref("W", (2, -0.3), style)
    east = model.add_blockref("W", (10.3, 3), {**style, "rotation": 90})
    loose = [  # A window drawn with lines, and its sides
        model.add_line(start, end, style)
        for start, end in [
            ((4, 8), (6, 8)),
            ((4, 8.3), (6, 8.3)),
            ((4, 8), (4, 8.3)),
            ((6, 8), (6, 8.3)),
        ]
    ]
    inside = model.add_line((4, 4), (6, 4), style)
    note = model.add_text("V1", dxfattribs=style)

    result = _run(f"envelope|{handle}|2.5|win|1.5")
    found = [
        (w["cerramiento"], w["orientacion"], w["superficie"]) for w in result["huecos"]
    ]
    assert found == [
        ("Fachada 1", "S", 1.8),
        ("Fachada 2", "E", 1.8),
        ("Fachada 3", "N", 3),
    ]
    assert result["huecos"][0]["handles"] == [south.dxf.handle]
    assert result["huecos"][1]["handles"] == [east.dxf.handle]
    assert set(result["huecos"][2]["handles"]) == {line.dxf.handle for line in loose}
    assert result["opacos"][0]["superficie"] == 25  # CE3X subtracts the windows
    assert result["by_orientation"]["N"] == {"opacos": 25, "huecos": 3}
    skipped = [
        handle for item in result["skipped"].values() for handle in item["handles"]
    ]
    assert sorted(skipped) == sorted([inside.dxf.handle, note.dxf.handle])


def test_a_door_that_opens_inside_is_as_wide_as_its_leaf(adapter):
    handle, style = _outline(adapter), {"layer": "WIN"}
    adapter._model.add_line((3, 0), (3, 0.9), style)
    adapter._model.add_arc((3, 0), 0.9, 0, 90, dxfattribs=style)
    (door,) = _run(f"envelope|{handle}|2.5|WIN|2.1")["huecos"]
    assert door["longitud"] == 0.9


def test_a_loose_line_across_the_wall_is_not_a_window(adapter):
    across = adapter._model.add_line((3, 0), (3, -0.3), {"layer": "WIN"})
    result = _run(f"envelope|{_outline(adapter)}|2.5|WIN|1")
    assert result["huecos"] == []
    reason = "it has no width along the wall"
    assert result["skipped"][reason]["handles"] == [across.dxf.handle]


def test_party_walls_are_not_facades(adapter):
    adapter._model.add_line((10, 2), (10, 3), {"layer": "WIN"})
    result = _run(f"envelope|{_outline(adapter)}|2.5|WIN|1.2|2,4")
    assert [wall["tipo"] for wall in result["opacos"]] == [
        "FachadaAire",
        "Medianera",
    ] * 2
    assert set(result["by_orientation"]) == {"S", "N"}
    assert "Medianera 2 is a party wall with windows" in result["warnings"]


def test_curved_walls(adapter):
    half = [(0, 0, 0), (4, 0, 1)]  # A straight side and a half circle above it
    line = adapter._model.add_lwpolyline(half, format="xyb", close=True)
    result = _run(f"envelope|{line.dxf.handle}|1")
    assert len(result["opacos"]) == 5
    curved = sum(wall["longitud"] for wall in result["opacos"][1:])
    assert curved == pytest.approx(2 * math.pi, abs=0.01)
    assert _facing(result)[0] == "S"
    assert "S" not in _facing(result)[1:]


def test_units(adapter):
    handle = _outline(adapter, [(x * 100, y * 100) for x, y in ROOM])
    assert _run(f"envelope|{handle}|2.5|||||cm")["floor_area_m2"] == 80
    adapter._dxf.header["$INSUNITS"] = 0
    with pytest.raises(CADOperationError, match="no units"):
        _run(f"envelope|{handle}|2.5")


def test_the_file(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(
        adapter, "resolve_export_path", lambda name, folder: str(tmp_path / name)
    )
    result = _run(f"envelope|{_outline(adapter)}|2.5||||||plan")
    data = json.loads((tmp_path / "plan.json").read_text("utf-8"))
    assert data["opacos"] == result["opacos"]
    assert not any("transmitancia" in key for key in data["opacos"][0])


@pytest.mark.parametrize(
    "rest, message",
    [
        ("0", "'height'"),
        ("2.5|WIN", "window_height"),
        ("2.5|WIN|3", "higher"),
        ("2.5|||5", "from 1 to 4"),
        ("2.5|||x", "from 1 to 4"),
        ("2.5||||up", "'north'"),
        ("2.5|||||km", "'units'"),
        ("2.5|NOPE|1", "no layer"),
    ],
)
def test_wrong_values(adapter, rest, message):
    with pytest.raises((ValueError, CADOperationError), match=message):
        _run(f"envelope|{_outline(adapter)}|{rest}")


def test_an_open_outline(adapter):
    line = adapter.draw_line((0, 0), (5, 0))
    with pytest.raises(ValueError, match="not a polyline"):
        _run(f"envelope|{line}|2.5")
