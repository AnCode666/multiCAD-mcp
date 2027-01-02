"""Annotative texts of old files: a copy for each scale, and only one is seen."""

import pytest

from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter

MARK = [(1000, "AnnotativeData"), (1002, "{"), (1070, 1), (1070, 1), (1002, "}")]


@pytest.fixture
def adapter():
    """A text for 1:1 (twice), 1:2 and 1:10, in red, green and blue."""
    adapter = EzdxfAdapter()
    drawing = adapter._dxf
    drawing.appids.add("AcadAnnotativeDecomposition")
    drawing.layers.add("COTAS", color=1)
    block = drawing.blocks.new_anonymous_block()
    copies = (("1 (1)", 1), ("1 (2)", 6), ("2", 3), ("10", 5))
    for number, (scale, color) in enumerate(copies):
        name = f"COTAS @ {scale}"
        drawing.layers.add(name, color=color)
        look = {"layer": name, "color": color, "height": number + 1}
        block.add_text("728.40", dxfattribs=look)
    insert = adapter._model.add_blockref(block.name, (0, 0), {"layer": "COTAS"})
    insert.set_xdata("AcadAnnotativeDecomposition", MARK)
    return adapter


def looks(plan):
    return {(s["layer"], s["color"]) for s in plan["shapes"] if s["layer"]}


def test_the_model_has_the_text_for_its_scale(adapter):
    plan = adapter.get_plan()
    assert looks(plan) == {("COTAS", "#ff0000")}
    assert plan["layers"] == ["COTAS"]


@pytest.mark.parametrize(
    "scale, color",
    [(1, "#ff0000"), (2, "#00ff00"), (3, "#00ff00"), (10, "#0000ff"), (50, "#0000ff")],
)
def test_a_window_has_the_text_for_its_scale(adapter, scale, color):
    """If there is none for it, the nearest one."""
    sheet = adapter._dxf.layout("Layout1")
    sheet.page_setup(size=(400, 200), margins=(0, 0, 0, 0), units="mm")
    sheet.add_viewport((200, 100), (100, 100), (0, 0), 100 * scale, status=2)
    assert looks(adapter.get_plan("Layout1")) == {("COTAS", color)}


def test_other_blocks_with_such_layers_are_whole(adapter):
    for insert in adapter._model.query("INSERT"):
        insert.discard_xdata("AcadAnnotativeDecomposition")
    assert len(looks(adapter.get_plan())) == 4


def test_a_text_without_scale_is_seen():
    adapter = EzdxfAdapter()
    adapter._dxf.appids.add("AcadAnnotativeDecomposition")
    block = adapter._dxf.blocks.new_anonymous_block()
    block.add_line((0, 0), (5, 5), {"layer": "0"})
    insert = adapter._model.add_blockref(block.name, (0, 0), {"layer": "0"})
    insert.set_xdata("AcadAnnotativeDecomposition", MARK)
    assert adapter.get_plan()["shapes"]
