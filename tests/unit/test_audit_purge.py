"""audit in manage_entities and purge in manage_layers."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import pythoncom
from fastmcp import Client, FastMCP

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.com_reader import EntityReader, iter_entities
from multicad_mcp.core import CADBusyError
from multicad_mcp.mcp_tools.tools.entities import register_entity_tools
from multicad_mcp.mcp_tools.tools.layers import register_layer_tools


def line(handle, start, end, layer="walls"):
    length = sum((a - b) ** 2 for a, b in zip(start, end)) ** 0.5
    return SimpleNamespace(
        Handle=handle,
        ObjectName="AcDbLine",
        Layer=layer,
        StartPoint=start,
        EndPoint=end,
        Length=length,
    )


def polyline(handle, coordinates, bulge=0.0):
    return SimpleNamespace(
        Handle=handle,
        ObjectName="AcDbPolyline",
        Layer="walls",
        Coordinates=coordinates,
        Closed=False,
        Elevation=0.0,
        Length=1.0,
        GetBulge=lambda index: bulge if index == 0 else 0.0,
    )


def block(handle, *attributes):
    return SimpleNamespace(
        Handle=handle,
        ObjectName="AcDbBlockReference",
        Layer="doors",
        Name="DOOR",
        InsertionPoint=(0, 0, 0),
        XScaleFactor=1,
        YScaleFactor=1,
        ZScaleFactor=1,
        Rotation=0,
        HasAttributes=bool(attributes),
        GetAttributes=lambda: [SimpleNamespace(TextString=t) for t in attributes],
    )


class Unreadable:
    Handle = "BAD"

    @property
    def ObjectName(self):
        raise AttributeError("ObjectName")


def audit(*spaces):
    adapter = AutoCADAdapter("autocad")
    document = MagicMock(Layouts=[SimpleNamespace(Block=space) for space in spaces])
    adapter._get_document = MagicMock(return_value=document)
    for entity in (entity for space in spaces for entity in space):
        entity.com_object = entity
    with (
        patch("win32com.client.dynamic.Dispatch", side_effect=lambda item: item),
        patch(
            "multicad_mcp.adapters.mixins.audit_mixin.iter_entities",
            side_effect=lambda block, _ids: iter(block),
        ),
    ):
        return adapter.audit_drawing()


class FakeCom:
    """A raw COM entity that records the property names it is asked to look up."""

    NAMES = ("ObjectName", "Layer", "Length")

    def __init__(self, *values):
        self.values, self.lookups = values, []

    def GetIDsOfNames(self, name):
        self.lookups.append(name)
        return self.NAMES.index(name)

    def Invoke(self, dispid, *_args):
        return self.values[dispid]

    def QueryInterface(self, _iid):
        return self


def test_reader_looks_up_each_property_once_for_each_type():
    ids = {}
    first, second = FakeCom("AcDbLine", "a", 1.0), FakeCom("AcDbLine", "b", 2.0)
    other = FakeCom("AcDbArc", "c", 3.0)
    layers = [EntityReader(item, ids).Layer for item in (first, second, other)]
    assert layers == ["a", "b", "c"]
    assert first.lookups == other.lookups == ["ObjectName", "Layer"]
    assert second.lookups == ["ObjectName"]


def test_iter_entities_reads_every_batch():
    items = [FakeCom("AcDbLine", str(number), 1.0) for number in range(3)]
    enumerator = MagicMock()
    enumerator.QueryInterface.return_value.Next.side_effect = [items[:2], items[2:], ()]
    block = MagicMock()
    block._oleobj_.InvokeTypes.return_value = enumerator
    assert [entity.Layer for entity in iter_entities(block, {})] == ["0", "1", "2"]


def test_layout_viewports_are_not_reported():
    viewport = SimpleNamespace(Handle="V", ObjectName="AcDbViewport", Layer="0")
    assert audit([viewport])["layer_0"] == []


def test_clean_drawing():
    result = audit([line("A", (0, 0, 0), (1, 0, 0))], [])
    assert result == {
        "entities": 1,
        "zero_length": [],
        "duplicates": [],
        "layer_0": [],
        "unreadable": [],
    }


def test_zero_length_and_layer_0():
    result = audit(
        [line("A", (1, 1, 0), (1, 1, 0)), line("B", (0, 0, 0), (9, 0, 0), layer="0")]
    )
    assert result["zero_length"] == ["A"]
    assert result["layer_0"] == ["B"]


def test_duplicate_lines_in_either_direction():
    result = audit(
        [
            line("A", (0, 0, 0), (1, 0, 0)),
            line("B", (1, 0, 0), (0, 0, 0)),
            line("C", (0, 0, 0), (1, 0, 0), layer="other"),
            line("D", (0, 0, 0), (2, 0, 0)),
        ],
        [line("E", (0, 0, 0), (1, 0, 0))],
    )
    assert result["duplicates"] == [["A", "B"]]


def test_polylines_with_different_arcs_are_not_duplicates():
    points = (0, 0, 1, 0, 1, 1)
    result = audit([polyline("A", points), polyline("B", points, 0.5)])
    assert result["duplicates"] == []
    result = audit([polyline("A", points, 0.5), polyline("B", points, 0.5)])
    assert result["duplicates"] == [["A", "B"]]


def test_blocks_with_different_attributes_are_not_duplicates():
    result = audit([block("A", "P1"), block("B", "P2"), block("C", "P1")])
    assert result["duplicates"] == [["A", "C"]]


def test_unreadable_entity_does_not_stop_the_audit():
    result = audit([Unreadable(), line("A", (0, 0, 0), (0, 0, 0))])
    assert result["unreadable"] == ["BAD"]
    assert result["zero_length"] == ["A"]


def test_busy_cad_stops_the_audit():
    with patch(
        "multicad_mcp.adapters.mixins.audit_mixin.busy_timeouts", side_effect=[0, 1]
    ):
        with pytest.raises(CADBusyError):
            audit([Unreadable(), Unreadable()])


class FakeLayer:
    def __init__(self, name, deleted, error=None):
        self.Name, self._deleted, self._error = name, deleted, error

    def Delete(self):
        if self._error:
            raise self._error
        self._deleted.append(self.Name)


IN_USE = pythoncom.com_error(
    -2147352567, "Exception", (0, "CAD", "Object is referenced", None, 0, -1), None
)


def purge(*layers):
    """Purge layers given as (name, error) and return the result and the deleted ones."""
    deleted = []
    adapter = AutoCADAdapter("autocad")
    document = MagicMock()
    document.Layers = [FakeLayer(name, deleted, error) for name, error in layers]
    adapter._get_document = MagicMock(return_value=document)
    return lambda: adapter.purge_layers(), deleted, document


def test_purge_leaves_the_layers_that_the_cad_protects():
    run, deleted, document = purge(
        ("0", None), ("DEFPOINTS", None), ("empty", None), ("walls", IN_USE)
    )
    assert run() == {"purged": ["empty"], "kept": {"Object is referenced": ["walls"]}}
    assert deleted == ["empty"]
    document.StartUndoMark.assert_called_once()
    document.EndUndoMark.assert_called_once()


def test_purge_ignores_external_reference_layers():
    """The CAD allows it if the reference is not loaded, but their settings are lost."""
    run, deleted, _document = purge(("Base|walls", None), ("empty", None))
    assert run() == {"purged": ["empty"], "kept": {}}
    assert deleted == ["empty"]


def test_purge_stops_if_the_cad_is_busy():
    run, deleted, document = purge(("walls", IN_USE), ("empty", None))
    with patch(
        "multicad_mcp.adapters.mixins.layer_mixin.busy_timeouts", side_effect=[0, 1]
    ):
        with pytest.raises(CADBusyError):
            run()
    assert deleted == []
    document.EndUndoMark.assert_called_once()


async def call_tool(register, name, operations, adapter):
    mcp = FastMCP("test")
    register(mcp)
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        async with Client(mcp) as client:
            response = await client.call_tool(name, {"operations": operations})
    return json.loads(response.content[0].text)["results"][0]


@pytest.mark.asyncio
async def test_audit_tool_limits_the_handles():
    adapter = MagicMock()
    adapter.audit_drawing.return_value = {
        "entities": 200,
        "zero_length": [],
        "duplicates": [["A", "B"]],
        "layer_0": [str(number) for number in range(120)],
        "unreadable": [],
    }
    result = await call_tool(register_entity_tools, "manage_entities", "audit", adapter)
    assert result["success"] is True
    assert result["duplicates"] == {"count": 1, "handles": [["A", "B"]]}
    assert result["layer_0"]["count"] == 120
    assert len(result["layer_0"]["handles"]) == 50
    assert "zero_length" not in result


@pytest.mark.asyncio
async def test_purge_tool():
    adapter = MagicMock()
    adapter.purge_layers.return_value = {"purged": ["a"], "kept": {"used": ["b", "c"]}}
    result = await call_tool(register_layer_tools, "manage_layers", "purge", adapter)
    assert result["success"] is True
    assert result["purged"] == ["a"]
    assert result["kept"] == {"used": ["b", "c"]}
    assert result["detail"] == "Purged 1 layer(s), kept 2"
