"""summary in manage_session and at in manage_entities."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.mixins.inspection_mixin import count_blocks
from multicad_mcp.adapters.outline_geometry import in_outline
from multicad_mcp.core import CADBusyError
from multicad_mcp.mcp_tools.tools.entities import register_entity_tools
from multicad_mcp.mcp_tools.tools.session import register_session_tools

SQUARE = ((0, 0), (10, 0), (10, 10), (0, 10))
L_SHAPE = ((0, 0), (10, 0), (10, 5), (5, 5), (5, 10), (0, 10))
READER = "multicad_mcp.adapters.mixins.entity_data_mixin.EntityReader"
ITERATE = "multicad_mcp.adapters.mixins.inspection_mixin.iter_entities"


@pytest.mark.parametrize(
    "vertices, bulges, inside, outside",
    [
        (L_SHAPE, (0,) * 6, [(2, 2), (2, 8), (8, 2)], [(8, 8), (-1, 2), (11, 2)]),
        # The bottom side is a semicircle outwards, or inwards if it is negative
        (SQUARE, (1, 0, 0, 0), [(5, 5), (5, -4.9)], [(5, -5.1), (0.5, -4)]),
        (SQUARE, (-1, 0, 0, 0), [(5, 5.1), (0.5, 4)], [(5, 4.9), (5, -1)]),
        # A circle with two vertices
        (((0, 0), (10, 0)), (1, 1), [(5, 4.9), (5, -4.9), (5, 1)], [(0.5, 4)]),
        # An arc of 270 degrees, longer than a semicircle
        (((0, 0), (10, 0)), (2.41421, 0), [(5, -12), (-2, -5)], [(5, 1), (5, -12.2)]),
    ],
)
def test_points_and_arcs(vertices, bulges, inside, outside):
    assert all(in_outline(*point, vertices, bulges) for point in inside)
    assert not any(in_outline(*point, vertices, bulges) for point in outside)


class FakeEntity(SimpleNamespace):
    Layer = "ROOMS"
    _oleobj_ = com_object = property(lambda self: self)

    def GetBulge(self, index):
        return 0.0

    def GetXData(self, _app):
        return getattr(self, "xdata", (None, None))


def square(handle, size, **extra):
    points = [value * size / 10 for vertex in SQUARE for value in vertex]
    values = dict(Closed=True, Area=float(size**2), Length=4.0 * size)
    return FakeEntity(
        Handle=handle,
        ObjectName="AcDbPolyline",
        Coordinates=tuple(points),
        **{**values, **extra},
    )


def run(register, operations, document):
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock(return_value=document)
    mcp = MagicMock()
    register(mcp)
    tool = mcp.tool.return_value.call_args.args[0]
    with (
        patch(
            "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
        ),
        patch("multicad_mcp.mcp_tools.tools.session.get_adapter", return_value=adapter),
        patch("win32com.client.dynamic.Dispatch", lambda entity: entity),
        patch(READER, lambda entity, _ids: entity),
    ):
        return json.loads(tool(operations))["results"][0]


def at(point, *entities, complete=True):
    document = MagicMock(ModelSpace=MagicMock(Count=len(entities)))
    selection = document.SelectionSets.Add.return_value
    selection.Count = len(entities) if complete else 0
    document.HandleToObject.side_effect = {e.Handle: e for e in entities}.__getitem__
    document.GetVariable.return_value = 6

    def iterate(source, _ids, batch_size=100):
        assert source is (selection if complete else document.ModelSpace)
        # AutoCAD loses entities of a selection with larger batches
        assert batch_size == 1 or not complete
        return iter(entities)

    with patch(ITERATE, iterate):
        return run(register_entity_tools, f"at|{point}", document)


@pytest.mark.parametrize("complete", [True, False])
def test_at_gives_the_smallest_outline_first_with_its_metadata(complete):
    data = ((1001, 1000), ("MULTICAD_BIM", '{"name": "Hall"}'))
    result = at(
        "4,4",
        square("house", 100),
        square("room", 10, xdata=data),
        square("open", 20, Closed=False),
        square("closet", 3),
        FakeEntity(Handle="3d", ObjectName="AcDb3dPolyline", Coordinates=(0, 0, 0)),
        FakeEntity(
            Handle="column",
            ObjectName="AcDbCircle",
            Center=(4, 5, 0),
            Radius=1.5,
            Area=7.07,
            Circumference=9.42,
        ),
        FakeEntity(Handle="broken", ObjectName="AcDbCircle"),
        complete=complete,
    )
    assert "total_area" not in result
    assert [i["handle"] for i in result["items"]] == ["column", "room", "house"]
    assert [i["metadata"] for i in result["items"]] == [{}, {"name": "Hall"}, {}]
    assert result["items"][1]["area_m2"] == 100.0


def test_at_without_outlines_or_point():
    result = at("50,50", square("room", 10))
    assert (result["success"], result["count"]) == (True, 0)
    assert at("here", square("room", 10))["success"] is False


def test_at_with_a_busy_cad_is_an_error():
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock()
    broken = FakeEntity(Handle="A", ObjectName="AcDbCircle")
    with (
        patch(ITERATE, lambda *_args, **_kwargs: iter([broken])),
        patch(
            "multicad_mcp.adapters.mixins.inspection_mixin.busy_timeouts",
            side_effect=[0, 1],
        ),
        pytest.raises(CADBusyError),
    ):
        adapter.find_outlines_at(0, 0)


def summary(low, high, units=4, layers=("walls", "0", "a#1")):
    numbers = {"*": 8, "LINE": 5, "INSERT": 2, "walls": 6, "a`#1": 2}
    selection = MagicMock()
    selection.Select.side_effect = lambda _mode, _low, _high, _codes, values: setattr(
        selection, "Count", numbers.get(values.value[0], 0)
    )
    document = MagicMock(Layers=[SimpleNamespace(Name=name) for name in layers])
    document.Name = "plan.dwg"
    document.ActiveLayout.Name = "Model"
    document.ModelSpace.Count = 8
    document.SelectionSets.Add.return_value = selection
    values = {"INSUNITS": units, "EXTMIN": low, "EXTMAX": high}
    document.GetVariable.side_effect = values.__getitem__
    return run(register_session_tools, "summary", document)


def test_summary():
    result = summary((1000.0, 0.0, 0.0), (5000.0, 3000.0, 0.0))
    assert (result["name"], result["units"], result["space"]) == (
        "plan.dwg",
        "mm",
        "Model",
    )
    assert (result["size"], result["size_m"]) == (
        [4000.0, 3000.0, 0.0],
        [4.0, 3.0, 0.0],
    )
    assert result["entities"] == 8
    assert result["types"] == {"LINE": 5, "INSERT": 2, "OTHER": 1}
    assert list(result["layers"].items()) == [("walls", 6), ("a#1", 2)]
    assert result["empty_layers"] == 1


def test_summary_counts_the_layers_that_the_filter_skips():
    adapter = AutoCADAdapter("autocad")
    document = MagicMock(Layers=[SimpleNamespace(Name="base")])
    document.ModelSpace.Count = 3
    document.SelectionSets.Add.return_value.Count = 1  # "base" is locked
    document.GetVariable.return_value = (0.0, 0.0, 0.0)
    adapter._get_document = MagicMock(return_value=document)
    names = ("AcDbLine", "AcDb3dPolyline", "AcDbViewport")
    entities = [SimpleNamespace(Layer="base", ObjectName=name) for name in names]
    with (
        patch(ITERATE, lambda *_args: iter(entities)),
        patch(
            "multicad_mcp.adapters.mixins.inspection_mixin.drawing_units",
            lambda _: ("m", 1.0),
        ),
    ):
        found = adapter.get_drawing_summary()
    assert found["layers"] == {"base": 3}
    assert found["types"] == {"LINE": 1, "POLYLINE": 1, "OTHER": 1}


def test_summary_of_an_empty_drawing_without_units():
    result = summary((1e20,) * 3, (-1e20,) * 3, units=0)
    assert result["units"] == "not set in the drawing"
    assert not {"min", "max", "size", "size_m"} & set(result)


@pytest.mark.parametrize("complete", [True, False])
def test_blocks_are_counted_in_every_layout(complete):
    door = FakeEntity(ObjectName="AcDbBlockReference", Name="Door#1")
    layouts = [
        SimpleNamespace(Block=[door, square("A", 1)]),
        SimpleNamespace(Block=[door]),
    ]
    document = MagicMock(Layouts=layouts, ModelSpace=MagicMock(Count=9))
    selection = document.SelectionSets.Add.return_value
    numbers = {"*": 9 if complete else 1, "Door`#1": 2}
    selection.Select.side_effect = lambda *arguments: setattr(
        selection,
        "Count",
        next((numbers[v] for v in arguments[4].value if v in numbers), 0),
    )
    with patch(ITERATE, lambda block, _ids: iter(block)):
        assert count_blocks(document, ["Door#1", "x"]) == {"Door#1": 2, "x": 0}
