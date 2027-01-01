"""The layouts of a drawing in the page of the dashboard."""

import re

import pytest
from ezdxf.addons.drawing import recorder
from fastapi.testclient import TestClient

from multicad_mcp.adapters.dxf.plot import record
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import CADOperationError
from multicad_mcp.web import api

OFF = 0x20000


@pytest.fixture
def adapter():
    """A drawing with a red line in the model, seen through a window of a sheet."""
    dxf = EzdxfAdapter()
    dxf._model.add_line((0, 0), (10, 0), dxfattribs={"color": 1})
    sheet = dxf._dxf.layout("Layout1")
    sheet.page_setup(size=(400, 200), margins=(0, 0, 0, 0), units="mm")
    sheet.add_viewport((200, 100), (200, 100), (5, 0), 10, status=2)
    return dxf


def red_paths(plan):
    shapes = [shape for shape in plan["shapes"] if shape["color"] == "#ff0000"]
    return [path for shape in shapes for path in shape["paths"]]


def test_the_plan_says_the_layouts(adapter):
    adapter._dxf.layouts.new("Detalles")
    plan = adapter.get_plan()
    assert (plan["layout"], plan["layouts"]) == (None, ["Layout1", "Detalles"])


def test_a_layout_is_its_paper_with_the_model_in_its_windows(adapter):
    plan = adapter.get_plan("Layout1")
    assert plan["layout"] == "Layout1"
    assert plan["size"] == [1_000_000, 500_000]
    paper = plan["shapes"][0]
    assert (paper["color"], paper["weight"]) == ("#ffffff", 0)
    assert paper["paths"] == ["M0 500000L1000000 500000L1000000 0L0 0Z"]
    (path,) = red_paths(plan)  # 10 units at a scale of 10:1 in the centre
    x, y, width, height = map(int, re.findall(r"-?\d+", path))
    assert (x, y, width, height) == (375_000, 250_000, 250_000, 0)


def test_the_color_7_is_black_on_the_paper(adapter):
    adapter._dxf.layout("Layout1").add_line((10, 10), (20, 10))
    shapes = adapter.get_plan("Layout1")["shapes"]
    assert "#000000" in {shape["color"] for shape in shapes}


def test_a_paper_in_inches(adapter):
    sheet = adapter._dxf.layout("Layout1")
    sheet.page_setup(size=(20, 10), margins=(0, 0, 0, 0), units="inch")
    assert adapter.get_plan("Layout1")["size"] == [1_000_000, 500_000]


def test_a_layout_without_page_setup_shows_what_it_has(adapter):
    sheet = adapter._dxf.layout("Layout1")
    sheet.dxf.paper_width = sheet.dxf.paper_height = 0
    plan = adapter.get_plan("Layout1")
    assert (plan["size"], plan["background"]) == ([1_000_000, 0], "#ffffff")


def test_an_empty_layout_does_not_show_the_model(adapter):
    adapter._dxf.layouts.new("Detalles")
    assert red_paths(adapter.get_plan("Detalles")) == []


def test_a_layout_that_is_not_there(adapter):
    with pytest.raises(CADOperationError, match="there is no layout 'Otra'"):
        adapter.get_plan("Otra")


@pytest.mark.parametrize(
    "numbers, statuses, flags, is_seen",
    [
        ([1, 2], [1, 2], 0, True),
        ([0, 0], [0, 0], 0, True),  # The sheet was never open
        ([1, 2], [1, -1], 0, True),  # Out of the screen of the CAD
        ([1, 2], [1, 2], OFF, False),
    ],
)
def test_the_windows_that_are_drawn(adapter, numbers, statuses, flags, is_seen):
    sheet = adapter._dxf.layout("Layout1")
    sheet.delete_all_entities()
    main = sheet.add_viewport((0, 0), (9, 9), (5, 0), 10)
    window = sheet.add_viewport((200, 100), (200, 100), (5, 0), 10)
    for item, number, status in zip((main, window), numbers, statuses):
        item.dxf.id, item.dxf.status = number, status
    window.dxf.flags |= flags
    recording = recorder.Recorder()
    record(adapter._dxf, recording, space=sheet)
    assert recording.player().bbox().has_data is is_seen
    assert [main.dxf.status, window.dxf.status] == statuses


def test_the_page_asks_for_each_layout_once(adapter, monkeypatch):
    client = TestClient(api.api_app, base_url="http://127.0.0.1")
    monkeypatch.setattr(
        "multicad_mcp.adapters.adapter_manager.get_adapter", lambda **_: adapter
    )
    api._copy.update(of=None)
    calls = []
    real = adapter.get_plan
    adapter.get_plan = lambda layout=None: calls.append(layout) or real(layout)
    for name in ("", "Layout1", "Layout1", ""):
        url = "/api/cad/plan" + (f"?layout={name}" if name else "")
        assert client.get(url).json()["plan"]["layout"] == (name or None)
    assert calls == [None, "Layout1"]


def test_the_model_is_never_a_layout(adapter):
    """Other programs can give the same place to the model and to a layout."""
    adapter._dxf.layout("Layout1").dxf.taborder = -1
    assert adapter.get_plan()["layouts"] == ["Layout1"]
