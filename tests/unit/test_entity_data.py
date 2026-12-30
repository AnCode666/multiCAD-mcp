"""area, set_metadata and get_metadata in manage_entities."""

import json
import math
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastmcp import Client, FastMCP

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import CADBusyError
from multicad_mcp.mcp_tools.tools.entities import register_entity_tools

OPEN_SQUARE = (0, 0, 1000, 0, 1000, 1000, 0, 1000)


class FakeEntity(SimpleNamespace):
    Layer = "ROOMS"
    _oleobj_ = property(lambda self: self)

    def GetXData(self, name):
        return getattr(self, "xdata", {}).get(name, (None, None))

    def SetXData(self, types, values):
        app, *texts = values.value
        self.xdata = {
            **getattr(self, "xdata", {}),
            app: (types.value, (app, *texts)) if texts else (None, None),
        }


def polyline(handle, area=1e6, closed=True, points=OPEN_SQUARE, **extra):
    return FakeEntity(
        Handle=handle,
        ObjectName="AcDbPolyline",
        Area=area,
        Length=4000.0,
        Closed=closed,
        Coordinates=points,
        **extra,
    )


@pytest.fixture
def call():
    adapter = AutoCADAdapter("autocad")
    mcp = FastMCP("test")
    register_entity_tools(mcp)

    def iterate(block, _ids, batch_size=100):
        # AutoCAD leaves out the last batch of a selection set if it is not full
        assert batch_size == 1 or isinstance(block, tuple)
        return iter(block)

    async def run(operations, *entities, units=4, locked=False):
        by_handle = {entity.Handle: entity for entity in entities}
        document = MagicMock(
            ModelSpace=entities,
            Layers=[SimpleNamespace(Name="Rooms", Lock=locked, Freeze=False)],
        )
        on_layer = [entity for entity in entities if entity.Layer == "ROOMS"]
        document.SelectionSets.Add.return_value.__iter__.return_value = on_layer
        document.HandleToObject.side_effect = by_handle.__getitem__
        document.GetVariable.return_value = units
        adapter._get_document = MagicMock(return_value=document)
        with (
            patch(
                "multicad_mcp.adapters.adapter_manager.get_adapter",
                return_value=adapter,
            ),
            patch(
                "multicad_mcp.adapters.mixins.entity_data_mixin.iter_entities",
                iterate,
            ),
            patch(
                "multicad_mcp.adapters.mixins.entity_data_mixin.EntityReader",
                lambda com_object, _ids: com_object,
            ),
        ):
            async with Client(mcp) as client:
                result = await client.call_tool(
                    "manage_entities", {"operations": operations}
                )
        return json.loads(result.content[0].text)["results"][0]

    return run


@pytest.mark.asyncio
async def test_area_uses_the_units_of_the_drawing(call):
    result = await call("area|A,B,A", polyline("A"), polyline("B", 3e6))
    assert (result["count"], result["units"]) == (2, "mm")
    assert (result["total_area"], result["total_area_m2"]) == (4e6, 4.0)
    assert result["total_perimeter"] == 8000.0
    assert result["items"][0]["area_m2"] == 1.0


@pytest.mark.asyncio
async def test_area_without_units_has_no_square_metres(call):
    result = await call("area|A", polyline("A"), units=0)
    assert result["total_area"] == 1e6
    assert "m2" not in json.dumps(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("locked", [False, True])
async def test_only_closed_entities_are_added_up(call, locked):
    ellipse = dict(ObjectName="AcDbEllipse", Area=5.0, StartAngle=0.0)
    result = await call(
        "area|layer|rooms",
        polyline("closed"),
        polyline("open", closed=False),
        polyline("back", closed=False, points=OPEN_SQUARE + (0, 0)),
        FakeEntity(Handle="full", EndAngle=2 * math.pi, **ellipse),
        FakeEntity(Handle="half", EndAngle=math.pi, **ellipse),
        FakeEntity(Handle="hatch", ObjectName="AcDbHatch", Area=1e6),
        FakeEntity(Handle="text", ObjectName="AcDbText"),
        FakeEntity(Handle="broken", ObjectName="AcDbCircle"),
        polyline("other", Layer="WALLS"),
        locked=locked,
    )
    assert [i["handle"] for i in result["items"]] == ["closed", "back", "full"]
    skipped = {k: v["handles"] for k, v in result["skipped"].items()}
    assert skipped == {
        "it is open": ["open", "half"],
        "hatch, measured only by handle": ["hatch"],
        "it has no area": ["text"],
        "the CAD could not measure it": ["broken"],
    }
    assert "total_perimeter" not in result  # Unknown for the ellipse


@pytest.mark.asyncio
async def test_circle_and_hatch_by_handle(call):
    circle = FakeEntity(
        Handle="C", ObjectName="AcDbCircle", Area=78.54, Circumference=31.416
    )
    hatch = FakeEntity(Handle="H", ObjectName="AcDbHatch", Area=50.0)
    result = await call("area|C,H", circle, hatch)
    assert [i["perimeter"] for i in result["items"]] == [31.416, None]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation, error",
    [
        ("area|XX", "No closed entity"),
        ("area|layer|NOPE", "there is no layer 'NOPE'"),
        ("area", "'handles' is empty"),
        ("get_metadata|XX", "there is no such entity"),
        ("set_metadata|A|key", "requires 'key' and 'value'"),
        ('[{"action":"set_metadata","handles":"A","metadata":[1]}]', "an object"),
    ],
)
async def test_errors_have_a_reason(call, operation, error):
    result = await call(operation, polyline("A"))
    assert result["success"] is False
    assert error in result["error"]


@pytest.mark.asyncio
async def test_metadata_is_kept_changed_and_deleted(call):
    wall = polyline("A", xdata={"OTHER": ((1001,), ("OTHER",))})
    values = {"tipo": "Fachada ñ €", "u": 0.28, "long": "x" * 600}
    operation = {"action": "set_metadata", "handles": ["A"], "metadata": values}
    await call([operation], wall)

    texts = wall.xdata["MULTICAD_BIM"][1][1:]
    assert len(texts) == 3 and all(len(t) <= 250 and t.isascii() for t in texts)
    result = await call("get_metadata|A", wall)
    assert result["metadata"] == {"A": values}

    await call("set_metadata|A|fire|EI60", wall)
    result = await call("set_metadata|A|long|", wall)
    del values["long"]
    assert result["metadata"] == {"A": {**values, "fire": "EI60"}}

    empty = [{**operation, "metadata": {"tipo": "", "u": None, "fire": ""}}]
    assert (await call(empty, wall))["metadata"] == {"A": {}}
    assert (await call("get_metadata|A", wall))["success"]
    assert wall.xdata["OTHER"] == ((1001,), ("OTHER",))


@pytest.mark.asyncio
async def test_metadata_too_long_is_not_written(call):
    wall = polyline("A")
    big = [{"action": "set_metadata", "handles": "A", "metadata": {"k": "x" * 16000}}]
    result = await call(big, wall)
    assert "too much data" in result["error"]
    assert not hasattr(wall, "xdata")


@pytest.mark.asyncio
async def test_metadata_on_a_locked_layer_is_not_changed(call):
    wall = polyline("A")
    result = await call("set_metadata|A|fire|EI60", wall, locked=True)
    assert result["error"] == "its layer is locked"
    assert not hasattr(wall, "xdata")


@pytest.mark.parametrize("operation", ["measure_areas", "get_entity_metadata"])
def test_a_busy_cad_is_not_a_missing_entity(operation):
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock()
    adapter._get_document.return_value.HandleToObject.side_effect = RuntimeError
    counts = iter([0, 0, 1, 1])
    with patch(
        "multicad_mcp.adapters.mixins.entity_data_mixin.busy_timeouts",
        lambda: next(counts),
    ):
        with pytest.raises(CADBusyError):
            getattr(adapter, operation)(["A"])
