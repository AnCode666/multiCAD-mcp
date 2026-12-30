"""Selecting entities by type, layer or color, with the filters of the CAD."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.mixins.inspection_mixin import dxf_types

ENTITIES = [
    SimpleNamespace(Handle="1", ObjectName="AcDbLine", Layer="Walls", Color=1),
    SimpleNamespace(Handle="2", ObjectName="AcDbPolyline", Layer="walls", Color=256),
    SimpleNamespace(Handle="3", ObjectName="AcDbXline", Layer="0", Color=1),
]


@pytest.fixture
def cad():
    """An adapter, its selection set, and whether the filters see every entity."""
    selection = MagicMock()
    document = MagicMock(ModelSpace=MagicMock(Count=len(ENTITIES)))
    document.SelectionSets.Add.return_value = selection
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock(return_value=document)
    state = SimpleNamespace(adapter=adapter, selection=selection, complete=True)
    selection.Select.side_effect = lambda *_: setattr(
        selection, "Count", len(ENTITIES) if state.complete else 1
    )

    def iterate(source, _ids, batch_size=100):
        assert (source is selection) == state.complete
        # AutoCAD loses entities of a selection with larger batches
        assert batch_size == 1 or source is document.ModelSpace
        return iter(ENTITIES)

    with patch("multicad_mcp.adapters.mixins.inspection_mixin.iter_entities", iterate):
        yield state


@pytest.mark.parametrize(
    "method, value, code, pattern",
    [
        ("select_by_type", "line", 0, "LINE"),
        ("select_by_layer", " a#1 ", 8, "a`#1"),
        ("select_by_color", "red", 62, 1),
    ],
)
def test_the_cad_filters_the_entities(cad, method, value, code, pattern):
    assert getattr(cad.adapter, method)(value) == ["1", "2", "3"]
    _mode, _low, _high, codes, values = cad.selection.Select.call_args.args
    assert (codes.value[0], values.value[0]) == (code, pattern)


@pytest.mark.parametrize(
    "method, value, handles",
    [
        ("select_by_type", "line", ["1"]),
        ("select_by_type", "polyline", ["2"]),
        ("select_by_type", "xline", ["3"]),
        ("select_by_layer", "WALLS", ["1", "2"]),
        ("select_by_color", 1, ["1", "3"]),
    ],
)
def test_locked_layers_are_searched_one_by_one(cad, method, value, handles):
    cad.complete = False
    assert getattr(cad.adapter, method)(value) == handles


def test_a_failed_search_is_an_error_and_not_an_empty_result(cad):
    cad.selection.Select.side_effect = OSError("the CAD failed")
    with pytest.raises(OSError):
        cad.adapter.select_by_type("line")
    with pytest.raises(ValueError):
        cad.adapter.select_by_color("no such color")


@pytest.mark.parametrize(
    "name, types",
    [
        ("line", ["LINE"]),
        ("Polyline", ["LWPOLYLINE", "POLYLINE"]),
        ("text", ["TEXT", "MTEXT"]),
        ("AcDbText", ["TEXT"]),
        ("block", ["INSERT"]),
        ("circle, arc", ["CIRCLE", "ARC"]),
        ("AcDbXline", ["XLINE"]),
    ],
)
def test_names_of_the_types(name, types):
    assert dxf_types(name) == types
