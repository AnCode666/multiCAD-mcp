"""Hatches: COM calls, pattern names that change between CADs, and shorthand."""

import json
import math
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import CADOperationError, InvalidParameterError
from multicad_mcp.mcp_tools.shorthand import parse_drawing_input
from multicad_mcp.mcp_tools.tools.drawing import register_drawing_tools

SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]


class FakeModelSpace:
    """Model space that only knows some pattern names, like a real CAD."""

    def __init__(self, patterns):
        self.patterns = patterns
        self.polyline = MagicMock(name="polyline")
        self.hatch = MagicMock(name="hatch", Handle="A1", Area=100.0)
        self.tried = []

    def AddPolyline(self, _points):
        return self.polyline

    def AddHatch(self, pattern_type, pattern, associative):
        self.tried.append(pattern)
        if pattern_type != 1 or pattern not in self.patterns:
            raise RuntimeError("Bad name for Hatch pattern")
        self.associative = associative
        return self.hatch


def make_adapter(*patterns):
    adapter = AutoCADAdapter("autocad")
    document = MagicMock(ModelSpace=FakeModelSpace(patterns))
    adapter._get_document = MagicMock(return_value=document)
    adapter.refresh_view = MagicMock()
    return adapter, document.ModelSpace, document


def test_hatch_from_points_leaves_only_the_hatch():
    adapter, space, _ = make_adapter("ANSI31")
    assert adapter.draw_hatch(SQUARE, "ansi31", scale=2.5, angle=45) == "A1"

    assert space.hatch.PatternScale == 2.5
    assert space.hatch.PatternAngle == pytest.approx(math.radians(45))
    (loop,), _kwargs = space.hatch.AppendOuterLoop.call_args
    assert list(loop.value) == [space.polyline]
    assert space.associative is False
    space.polyline.Delete.assert_called_once()


def test_hatch_of_an_entity_follows_it_and_keeps_it():
    adapter, space, document = make_adapter("SOLID")
    adapter.draw_hatch("2F1")

    document.HandleToObject.assert_called_once_with("2F1")
    assert space.associative is True
    document.HandleToObject.return_value.Delete.assert_not_called()


@pytest.mark.parametrize(
    "known, asked, used",
    [
        ("AR-CONC", "hormigón", "AR-CONC"),
        ("CONCRETE1", "hormigón", "CONCRETE1"),
        ("CONCRETE1", "AR-CONC", "CONCRETE1"),
        ("BRICK", "brick", "BRICK"),
        ("ANSI31", "brick", "ANSI31"),
    ],
)
def test_pattern_uses_the_exact_name_or_its_equivalent(known, asked, used):
    adapter, space, _ = make_adapter(known)
    adapter.draw_hatch(SQUARE, asked)
    assert space.tried[-1] == used


def test_unknown_handle():
    adapter, space, document = make_adapter("SOLID")
    document.HandleToObject.side_effect = RuntimeError("Unknown handle")
    with pytest.raises(CADOperationError, match="no entity with handle '2F1'"):
        adapter.draw_hatch("2F1")
    assert space.tried == []


def test_unknown_pattern_leaves_nothing_behind():
    adapter, space, _ = make_adapter("ANSI31")
    with pytest.raises(CADOperationError, match="NOPE"):
        adapter.draw_hatch(SQUARE, "nope")
    space.polyline.Delete.assert_called_once()


@pytest.mark.parametrize("failure", ["rejected", "no area"])
def test_boundary_that_encloses_nothing(failure):
    adapter, space, document = make_adapter("SOLID")
    if failure == "rejected":
        space.hatch.AppendOuterLoop.side_effect = RuntimeError("Invalid input")
    else:
        space.hatch.Area = 0.0
    with pytest.raises(CADOperationError, match="closed"):
        adapter.draw_hatch("2F1")
    space.hatch.Delete.assert_called_once()
    document.HandleToObject.return_value.Delete.assert_not_called()


@pytest.mark.parametrize("kwargs", [{"scale": 0}, {"boundary": SQUARE[:2]}])
def test_invalid_parameters(kwargs):
    adapter, space, _ = make_adapter("SOLID")
    with pytest.raises(InvalidParameterError):
        adapter.draw_hatch(**{"boundary": SQUARE, **kwargs})
    assert space.tried == []


def test_shorthand():
    spec = parse_drawing_input("hatch|0,0;10,0;10,10|AR-SAND|0.5|30|yellow|A-AISL")[0]
    assert spec == {
        "type": "hatch",
        "points": "0,0|10,0|10,10",
        "pattern": "AR-SAND",
        "scale": 0.5,
        "angle": 30,
        "color": "yellow",
        "layer": "A-AISL",
    }
    assert parse_drawing_input("sombreado|2F1")[0]["points"] == "2F1"


@pytest.mark.parametrize(
    "entity, boundary",
    [
        ("hatch|0,0;10,0;10,10", [(0, 0, 0), (10, 0, 0), (10, 10, 0)]),
        ("hatch|2F1", "2F1"),
        ({"type": "hatch", "points": "0,0;10,0;10,10"}, None),
        ({"type": "hatch", "points": [[0, 0], [10, 0], [10, 10]]}, None),
    ],
)
def test_draw_entities_accepts_points_or_a_handle(entity, boundary):
    adapter = MagicMock()
    adapter.draw_hatch.return_value = "A1"
    mcp = MagicMock()
    register_drawing_tools(mcp)
    tool = mcp.tool.return_value.call_args.args[0]
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        result = json.loads(
            tool(entity if isinstance(entity, str) else json.dumps(entity))
        )
    assert result["created"] == 1, result
    drawn = adapter.draw_hatch.call_args.args[0]
    if isinstance(boundary, str):
        assert drawn == boundary
    else:
        assert [tuple(p[:2]) for p in drawn] == [(0, 0), (10, 0), (10, 10)]
