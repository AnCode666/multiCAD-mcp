"""Reading the entities of a CAD, and writing them as JSON or Excel."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from openpyxl import load_workbook

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.tools.export import register_export_tools


class Entity(SimpleNamespace):
    Layer, Color = "0", 256


ENTITIES = [
    Entity(Handle="1", ObjectName="AcDbLine", Length=5.00049, Color=1),
    Entity(Handle="2", ObjectName="AcDbCircle", Radius=10.0, Layer="walls", Color=33),
    # AutoCAD has no Length for the arcs
    Entity(Handle="3", ObjectName="AcDbArc", Radius=2.0, ArcLength=3.0),
    Entity(Handle="4", ObjectName="AcDbPolyline", Length=40.0, Area=100.0),
    Entity(Handle="5", ObjectName="AcDbBlockReference", Name="=door"),
    Entity(Handle="6", ObjectName="AcDb3dPolyline", Length=7.0),
]
NOTHING = {"Length": 0, "Area": 0, "Radius": 0, "Circumference": 0, "Name": ""}


@pytest.fixture
def adapter(tmp_path):
    adapter = AutoCADAdapter("autocad")
    layer = dict(Linetype="Continuous", Lineweight=-3, Lock=False, LayerOn=True)
    document = MagicMock(
        ModelSpace=ENTITIES,
        PickfirstSelectionSet=ENTITIES[1:3],
        Layers=[
            SimpleNamespace(Name="0", color=7, Freeze=False, **layer),
            SimpleNamespace(Name="walls", color=33, Freeze=True, **layer),
        ],
    )
    document.Name = "plan.dwg"
    adapter._get_document = MagicMock(return_value=document)
    adapter.resolve_export_path = lambda name, folder: str(tmp_path / folder / name)
    adapter.list_blocks = lambda: ["=door"]
    adapter.get_block_counts = lambda _names: {"=door": 1}
    adapter.get_block_info = lambda _name: {"ObjectCount": 3}

    def iterate(source, _ids, batch_size=100):
        # AutoCAD loses entities of a selection with larger batches
        assert batch_size == 1 or source is ENTITIES
        return iter(source)

    with patch("multicad_mcp.adapters.mixins.export_mixin.iter_entities", iterate):
        yield adapter


def export(adapter, **arguments):
    mcp = MagicMock()
    register_export_tools(mcp)
    tool = mcp.tool.return_value.call_args.args[0]
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        return json.loads(tool(**arguments))


def test_measures_of_each_type(adapter):
    rows = adapter.extract_drawing_data()
    line = {"Handle": "1", "ObjectType": "AcDbLine", "Layer": "0", "Color": "red"}
    assert rows[0] == {**NOTHING, **line, "Length": 5.0}
    assert (rows[1]["Area"], rows[1]["Circumference"]) == (314.159, 62.832)
    assert (rows[1]["Color"], rows[2]["Color"]) == ("33", "ByLayer")
    assert (rows[2]["Radius"], rows[2]["Length"]) == (2.0, 3.0)
    assert (rows[3]["Length"], rows[3]["Area"]) == (40.0, 100.0)
    assert (rows[4]["Name"], rows[5]["Length"]) == ("=door", 7.0)


def test_part_of_the_entities(adapter):
    def handles(**arguments):
        return [row["Handle"] for row in adapter.extract_drawing_data(**arguments)]

    assert handles(limit=2, offset=1) == ["2", "3"]
    assert handles(limit=0) == ["1", "2", "3", "4", "5", "6"]
    assert handles(only_selected=True) == ["2", "3"]
    assert handles(only_selected=True, entity_type="arc") == ["3"]


def test_an_entity_that_cannot_be_read_does_not_stop_the_export(adapter):
    broken = SimpleNamespace(ObjectName="AcDbLine")
    adapter._get_document.return_value.PickfirstSelectionSet = [broken, ENTITIES[0]]
    rows = adapter.extract_drawing_data(only_selected=True)
    assert [row["Handle"] for row in rows] == ["1"]


def test_json_has_a_limit_and_says_where_to_continue(adapter):
    first = export(adapter, limit=4)
    assert (first["count"], first["next_offset"]) == (4, 4)
    assert first["entities"][0] == {
        "Handle": "1",
        "ObjectType": "AcDbLine",
        "Layer": "0",
        "Color": "red",
        "Length": 5.0,
    }
    last = export(adapter, limit=4, offset=first["next_offset"])
    assert [row["Handle"] for row in last["entities"]] == ["5", "6"]
    assert "next_offset" not in last


def test_excel(adapter, tmp_path):
    result = export(adapter, format="excel")
    assert result["path"] == str(tmp_path / "sheets" / "plan_data.xlsx")
    book = load_workbook(result["path"])
    assert book.sheetnames == ["Drawing Data", "Layers", "Blocks"]
    data = list(book["Drawing Data"].values)
    assert data[0][:5] == ("Handle", "ObjectType", "Layer", "Color", "Length")
    assert (len(data), data[1][4], data[5][8]) == (7, 5.0, "=door")
    assert book["Drawing Data"]["I6"].data_type == "s"
    layers = list(book["Layers"].values)
    assert layers[1] == ("0", 5, "white", "Continuous", "-3", False, True)
    assert layers[2] == ("walls", 1, "33", "Continuous", "-3", False, False)
    assert list(book["Blocks"].values)[1][:3] == ("=door", 1, 3)

    selected = export(adapter, scope="selected", format="excel", filename="a.xlsx")
    book = load_workbook(selected["path"])
    assert (book.sheetnames, book.active.max_row) == (["Selected Data"], 3)


def test_errors_are_not_empty_results(adapter):
    assert "scope" in export(adapter, scope="some")["error"]
    assert "limit" in export(adapter, limit=0)["error"]
    adapter._get_document.return_value.PickfirstSelectionSet = []
    nothing = export(adapter, scope="selected")
    assert (nothing["success"], nothing["message"]) == (True, "No entities selected")
    with pytest.raises(CADOperationError, match="no entities"):
        adapter.export_to_excel(only_selected=True)
    adapter._get_document.side_effect = OSError("the CAD failed")
    assert export(adapter)["error"] == "the CAD failed"
