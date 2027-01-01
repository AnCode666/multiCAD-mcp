"""The page says which linked files it does not draw."""

import pytest

from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter


@pytest.fixture
def adapter():
    dxf = EzdxfAdapter()
    dxf._model.add_line((0, 0), (10, 0))
    return dxf


def link_drawing(adapter, path=r"..\bases\Topografia.dwg", name="topo"):
    adapter._dxf.add_xref_def(path, name)
    return name


def link_image(adapter, space, path="C:/fotos/orto.png", **attributes):
    image = adapter._dxf.add_image_def(path, (100, 100))
    return space.add_image(image, (0, 0), (5, 5), dxfattribs=attributes)


def link_pdf(adapter, space, path="C:/fotos/plano.pdf"):
    pdf = adapter._dxf.add_underlay_def(path, fmt="pdf", name="1")
    return space.add_underlay(pdf, (0, 0))


def missing(adapter, layout=None):
    return adapter.get_plan(layout)["missing"]


def test_a_drawing_without_links_misses_nothing(adapter):
    assert missing(adapter) == []


def test_drawings_images_and_pdfs_by_name_and_once(adapter):
    for x in (0, 50):
        adapter._model.add_blockref(link_drawing(adapter, name=f"topo{x}"), (x, 0))
    link_image(adapter, adapter._model)
    link_pdf(adapter, adapter._model)
    assert missing(adapter) == ["orto.png", "plano.pdf", "Topografia.dwg"]


def test_a_reference_without_path_gives_its_name(adapter):
    adapter._model.add_blockref(link_drawing(adapter, path=""), (0, 0))
    assert missing(adapter) == ["topo"]


def test_a_drawing_with_nothing_else(adapter):
    adapter._model.delete_all_entities()
    adapter._model.add_blockref(link_drawing(adapter), (0, 0))
    plan = adapter.get_plan()
    assert (plan["shapes"], plan["missing"]) == ([], ["Topografia.dwg"])


def test_a_reference_with_its_content_is_drawn(adapter):
    name = link_drawing(adapter)
    adapter._dxf.blocks.get(name).add_line((0, 0), (5, 5))
    adapter._model.add_blockref(name, (0, 0))
    assert missing(adapter) == []


def test_what_is_inside_a_block(adapter):
    block = adapter._dxf.blocks.new("marco")
    block.add_blockref(link_drawing(adapter), (0, 0))
    link_image(adapter, block)
    adapter._model.add_blockref("marco", (0, 0))
    assert missing(adapter) == ["orto.png", "Topografia.dwg"]


def test_what_the_user_does_not_see_is_not_missing(adapter):
    # A reference in a layer that is only off is still seen in the CAD
    adapter._dxf.layers.add("oculta").freeze()
    attributes = {"layer": "oculta"}
    adapter._model.add_blockref(link_drawing(adapter), (0, 0), attributes)
    link_image(adapter, adapter._model, **attributes)
    link_image(adapter, adapter._model, path="apagada.png").dxf.flags = 0
    link_pdf(adapter, adapter._model).dxf.flags = 0
    link_drawing(adapter, name="sin insertar")
    assert missing(adapter) == []


def test_each_layout_says_its_own(adapter):
    """A window shows what the model links; the model does not have what the sheet does."""
    sheet = adapter._dxf.layout("Layout1")
    link_image(adapter, sheet, path="logo.png")
    link_image(adapter, adapter._model)
    assert missing(adapter, "Layout1") == ["logo.png"]
    sheet.page_setup(size=(400, 200), margins=(0, 0, 0, 0), units="mm")
    sheet.add_viewport((200, 100), (200, 100), (5, 0), 10, status=2)
    link_image(adapter, sheet, path="logo.png")
    assert missing(adapter, "Layout1") == ["logo.png", "orto.png"]
    assert missing(adapter) == ["orto.png"]


@pytest.mark.parametrize("state, is_seen", [("off", True), ("freeze", False)])
def test_a_block_is_hidden_when_its_layer_is_frozen_not_off(adapter, state, is_seen):
    getattr(adapter._dxf.layers.add("bases"), state)()
    block = adapter._dxf.blocks.new("marco")
    block.add_line((0, 0), (5, 5), {"color": 1, "layer": "otra"})
    block.add_blockref(link_drawing(adapter), (0, 0))
    adapter._model.add_blockref("marco", (0, 0), {"layer": "bases"})
    plan = adapter.get_plan()
    assert ("#ff0000" in {shape["color"] for shape in plan["shapes"]}) is is_seen
    assert plan["missing"] == (["Topografia.dwg"] if is_seen else [])


def test_a_reference_that_is_frozen_in_the_window_of_a_layout(adapter):
    adapter._dxf.layers.add("bases")
    adapter._model.add_blockref(link_drawing(adapter), (0, 0), {"layer": "bases"})
    sheet = adapter._dxf.layout("Layout1")
    sheet.page_setup(size=(400, 200), margins=(0, 0, 0, 0), units="mm")
    window = sheet.add_viewport((200, 100), (200, 100), (5, 0), 10, status=2)
    assert missing(adapter, "Layout1") == ["Topografia.dwg"]
    window.frozen_layers = ["bases"]
    assert missing(adapter, "Layout1") == []
    assert missing(adapter) == ["Topografia.dwg"]
