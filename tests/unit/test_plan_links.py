"""The references and images of a drawing that is open in a CAD, in the page."""

import base64
import io
import re

import ezdxf
import pytest
from ezdxf.entities import factory
from ezdxf.entities.acad_proxy_entity import ACADProxyEntity
from ezdxf.lldxf.extendedtags import ExtendedTags
from fastapi.testclient import TestClient
from PIL import Image

from multicad_mcp.adapters.dxf import trace, traces
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import CADOperationError
from multicad_mcp.web import api

LOADED, OVERLAY = 32, 8
MUROS = {"layer": "MUROS"}


@pytest.fixture(autouse=True)
def no_cache(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(traces, "FOLDER", tmp_path_factory.mktemp("cache"))
    traces.forget()


@pytest.fixture
def host(tmp_path):
    """What is read from a CAD: a copy, and the folder of the real drawing."""
    adapter = EzdxfAdapter()
    adapter._model.add_line((0, 0), (200, 0))
    adapter.document.links_from = tmp_path
    adapter.document.is_cad_copy = True
    return adapter


def reference(folder, name, color=1, layer="MUROS"):
    """Return a new drawing with a line, and what saves it."""
    drawing = ezdxf.new("R2018")
    drawing.layers.add(layer, color=color)
    drawing.modelspace().add_line((0, 0), (100, 50), {"layer": layer})
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return drawing, lambda: drawing.saveas(path)


def attach(adapter, path, name, flags=LOADED, at=(0, 0)):
    adapter._dxf.add_xref_def(path, name)
    block = adapter._dxf.blocks.get(name)
    block.block.dxf.flags |= flags
    return adapter._model.add_blockref(name, at)


def colors(plan):
    return {shape["color"] for shape in plan["shapes"]}


def test_a_reference_is_drawn_in_its_layer(host, tmp_path):
    reference(tmp_path, "bases/topo.dxf")[1]()
    attach(host, r".\bases\topo.dxf", "topo")
    plan = host.get_plan()
    assert plan["missing"] == []
    assert "#ff0000" in colors(plan)
    assert plan["layers"] == ["0", "topo|MUROS"]


def test_it_is_looked_for_next_to_the_drawing_too(host, tmp_path):
    reference(tmp_path, "topo.dxf")[1]()
    attach(host, r"Z:\otro equipo\topo.dxf", "topo")
    assert host.get_plan()["missing"] == []


def test_the_layers_are_as_in_the_main_drawing(host, tmp_path):
    drawing, save = reference(tmp_path, "topo.dxf")
    drawing.layers.add("COTAS", color=3)
    drawing.modelspace().add_line((0, 0), (5, 5), {"layer": "COTAS"})
    save()
    attach(host, "topo.dxf", "topo")
    for name, color in (("topo|MUROS", 5), ("topo|COTAS", 3)):
        host._dxf.layers.add("x").dxf.color = color
        host._dxf.layers.duplicate_entry("x", name)
        host._dxf.layers.remove("x")
    host._dxf.layers.get("topo|COTAS").freeze()
    plan = host.get_plan()
    assert "#0000ff" in colors(plan)
    assert not {"#ff0000", "#00ff00"} & colors(plan)


def test_all_that_a_reference_has_is_in_its_own_layers(host, tmp_path):
    """What is in layer 0 takes the layer where the reference is, but is still its own."""
    topo, save = reference(tmp_path, "topo.dxf")
    topo.blocks.new("marco").add_line((0, 0), (5, 5))  # In layer 0
    topo.modelspace().add_line((0, 0), (5, 9))
    topo.modelspace().add_blockref("marco", (0, 0))
    topo.add_xref_def("sub.dxf", "sub")
    topo.modelspace().add_blockref("sub", (0, 0), {"layer": "MUROS"})
    save()
    inner, save = reference(tmp_path, "sub.dxf")
    inner.modelspace()[0].dxf.layer = "0"
    save()
    host._dxf.layers.add("REFS", color=4)
    attach(host, "topo.dxf", "topo").dxf.layer = "REFS"
    host._dxf.add_xref_def("sub.dxf", "sub")
    host._dxf.blocks.get("sub").block.dxf.flags |= LOADED
    plan = host.get_plan()
    assert plan["layers"] == ["0", "topo|0", "topo|MUROS", "topo|sub|0"]
    color = {shape["layer"]: shape["color"] for shape in plan["shapes"]}
    assert (color["topo|0"], color["topo|sub|0"]) == ("#00ffff", "#ff0000")


def test_a_reference_is_in_each_place_where_it_is(host, tmp_path):
    topo, save = reference(tmp_path, "topo.dxf")
    topo.add_xref_def("sub.dxf", "sub")
    topo.modelspace().add_blockref("sub", (0, 0))
    save()
    inner, save = reference(tmp_path, "sub.dxf")
    inner.modelspace()[0].dxf.layer = "muros"  # The layer is MUROS
    save()
    attach(host, "topo.dxf", "topo")
    attach(host, "sub.dxf", "sub")
    layers = host.get_plan()["layers"]
    assert layers == ["0", "sub|MUROS", "topo|MUROS", "topo|sub|MUROS"]


def test_its_blocks_are_not_the_ones_of_the_main_drawing(host, tmp_path):
    drawing, save = reference(tmp_path, "topo.dxf")
    drawing.blocks.new("marco").add_line((0, 0), (5, 5), {"color": 3})
    drawing.modelspace().add_blockref("marco", (0, 0))
    save()
    host._dxf.blocks.new("marco").add_line((0, 0), (5, 5), {"color": 6})
    attach(host, "topo.dxf", "topo")
    assert "#00ff00" in colors(host.get_plan())
    assert "#ff00ff" not in colors(host.get_plan())


def test_the_base_point_of_a_reference(host, tmp_path):
    drawing, save = reference(tmp_path, "topo.dxf")
    drawing.header["$INSBASE"] = (100, 50, 0)
    save()
    attach(host, "topo.dxf", "topo", at=(200, 100))
    assert host.get_plan()["size"] == [1_000_000, 500_000]


def test_a_reference_inside_another(host, tmp_path):
    """The CAD also gives the inner ones to the main drawing, except the overlays."""
    topo, save = reference(tmp_path, "topo.dxf")
    for name in ("sub", "sobre"):
        topo.add_xref_def(f"{name}.dxf", name)
        topo.modelspace().add_blockref(name, (0, 0))
    save()
    reference(tmp_path, "sub.dxf", color=3)[1]()
    reference(tmp_path, "sobre.dxf", color=6)[1]()
    attach(host, "topo.dxf", "topo")
    host._dxf.add_xref_def("sub.dxf", "sub")
    host._dxf.blocks.get("sub").block.dxf.flags |= LOADED
    plan = host.get_plan()
    assert {"#ff0000", "#00ff00"} <= colors(plan) and "#ff00ff" not in colors(plan)
    assert plan["missing"] == [] and "topo|sub|MUROS" in plan["layers"]


def test_two_references_that_contain_each_other(host, tmp_path):
    for name, other in (("a", "b"), ("b", "a")):
        drawing, save = reference(tmp_path, f"{name}.dxf")
        drawing.add_xref_def(f"{other}.dxf", other)
        drawing.modelspace().add_blockref(other, (0, 0))
        save()
        attach(host, f"{name}.dxf", name)
    assert "#ff0000" in colors(host.get_plan())


def test_what_the_cad_does_not_show_is_not_drawn(host, tmp_path):
    reference(tmp_path, "topo.dxf")[1]()
    attach(host, "topo.dxf", "topo", flags=0)  # Unloaded by the user
    attach(host, "perdido.dwg", "perdido", flags=0)
    plan = host.get_plan()
    assert "#ff0000" not in colors(plan)
    assert (plan["missing"], plan["needs_converter"]) == (["perdido.dwg"], False)


def test_a_damaged_reference_does_not_stop_the_others(host, tmp_path):
    (tmp_path / "malo.dxf").write_text("nada")
    (tmp_path / "malo.txt").write_text("nada")
    reference(tmp_path, "topo.dxf")[1]()
    for name in ("malo.dxf", "malo.txt", "topo.dxf"):
        attach(host, name, name[:-4] + name[-1])
    plan = host.get_plan()
    assert plan["missing"] == ["malo.dxf", "malo.txt"]
    assert "#ff0000" in colors(plan)


def test_a_dwg_without_the_converter(host, tmp_path, monkeypatch):
    def fail(*_):
        raise CADOperationError("open", "use manage_session: install_cadcraft")

    monkeypatch.setattr("multicad_mcp.adapters.dxf.files.convert", fail)
    (tmp_path / "topo.dwg").write_bytes(b"x")
    attach(host, "topo.dwg", "topo")
    plan = host.get_plan()
    assert (plan["missing"], plan["needs_converter"]) == (["topo.dwg"], True)


def test_objects_that_only_have_a_picture_are_kept(host, tmp_path, monkeypatch):
    """Such as the ones of Civil 3D. They cannot be copied to another drawing."""
    from ezdxf.entities import Line

    line = Line.new(dxfattribs={"start": (0, 0), "end": (9, 9), "color": 3})
    monkeypatch.setattr(
        ACADProxyEntity, "__virtual_entities__", lambda self: iter([line.copy()])
    )
    drawing, _ = reference(tmp_path, "topo.dxf")
    proxy = ACADProxyEntity.new(doc=drawing)
    drawing.entitydb.add(proxy)
    drawing.modelspace().add_entity(proxy)
    made = trace.trace_layout(drawing, drawing.modelspace(), is_reference=True)
    assert made.kind.tolist() == [trace.LINE, trace.LINE]


def test_a_file_is_read_again_only_if_it_changes(host, tmp_path, monkeypatch):
    drawing, save = reference(tmp_path, "topo.dxf")
    save()
    reads = []
    real = EzdxfAdapter.open_drawing
    monkeypatch.setattr(
        EzdxfAdapter, "open_drawing", lambda *a: reads.append(a[1]) or real(*a)
    )

    def plan():
        copy = EzdxfAdapter()
        copy.document.links_from = tmp_path
        attach(copy, "topo.dxf", "topo")
        return copy.get_plan()

    assert plan() == plan()
    assert len(reads) == 1
    drawing.modelspace().add_line((0, 0), (1, 1), {"color": 3})
    save()
    assert "#00ff00" in colors(plan())


def test_the_file_of_the_page_and_the_mode_without_cad_do_not_look_for_files(
    host, tmp_path
):
    reference(tmp_path, "topo.dxf")[1]()
    Image.new("RGB", (4, 4)).save(tmp_path / "foto.png")
    attach(host, str(tmp_path / "topo.dxf"), "topo")
    add_image(host, str(tmp_path / "foto.png"), (4, 4))
    host.document.links_from = None
    plan = host.get_plan()
    assert plan["missing"] == ["foto.png", "topo.dxf"]
    assert plan["images"] == {}


def test_the_lists_of_the_page_do_not_have_what_is_in_the_references(
    host, tmp_path, monkeypatch
):
    reference(tmp_path, "topo.dxf")[1]()
    attach(host, "topo.dxf", "topo")
    monkeypatch.setattr(
        "multicad_mcp.adapters.adapter_manager.get_adapter", lambda **_: host
    )
    monkeypatch.setattr(
        "multicad_mcp.adapters.adapter_manager.get_active_cad_type", lambda: "dxf"
    )
    api._copy.update(of=None)
    client = TestClient(api.api_app, base_url="http://127.0.0.1")
    client.post("/api/cad/refresh?reconnect=true")
    before = client.get("/api/cad/layers").json()
    assert client.get("/api/cad/plan").json()["plan"]["missing"] == []
    client.post("/api/cad/refresh?reconnect=false")
    assert client.get("/api/cad/layers").json() == before


# ----- Images -----


def add_image(adapter, path, pixels, at=(0, 0), size=(40, 20), **more):
    definition = adapter._dxf.add_image_def(path, pixels)
    return adapter._model.add_image(definition, at, size, **more)


def pictures(plan):
    return [shape for shape in plan["shapes"] if "image" in shape]


def test_an_image_has_its_place(host, tmp_path):
    Image.new("RGB", (80, 40), "red").save(tmp_path / "foto.png")
    add_image(host, "foto.png", (80, 40), at=(0, 0), size=(200, 100))
    plan = host.get_plan()
    (shape,) = pictures(plan)
    assert plan["missing"] == [] and plan["size"] == [1_000_000, 500_000]
    assert plan["images"][shape["image"]].startswith("data:image/")
    assert str(tmp_path) not in str(plan)
    assert shape["size"] == [80, 40]
    # From the corner at the top left: 12500 units of the page for each pixel
    assert shape["matrix"] == pytest.approx([12500, 0, 0, 12500, 0, 0], abs=1e-3)


def test_a_large_image_is_reduced_and_sent_once(host, tmp_path):
    Image.new("L", (5000, 100)).save(tmp_path / "foto.png")
    for x in (0, 50):
        add_image(host, "foto.png", (5000, 100), at=(x, 0))
    plan = host.get_plan()
    assert len(pictures(plan)) == 2 and len(plan["images"]) == 1
    (data,) = plan["images"].values()
    assert opened(data).size == (2048, 41)


def opened(data):
    return Image.open(io.BytesIO(base64.b64decode(data.split(",")[1])))


@pytest.mark.parametrize("mode", ["1", "L", "P", "RGB", "RGBA", "CMYK", "LA"])
def test_the_kinds_of_images(host, tmp_path, mode):
    Image.new(mode, (6, 6)).save(tmp_path / "foto.tif")
    add_image(host, "foto.tif", (6, 6))
    (data,) = host.get_plan()["images"].values()
    assert opened(data).size == (6, 6)


def test_an_image_that_cannot_be_read_is_missing(host, tmp_path):
    (tmp_path / "foto.ecw").write_bytes(b"nada")
    add_image(host, "foto.ecw", (6, 6))
    plan = host.get_plan()
    assert (plan["missing"], plan["images"]) == (["foto.ecw"], {})


def test_an_image_of_a_reference_is_next_to_it(host, tmp_path):
    drawing, save = reference(tmp_path, "bases/topo.dxf")
    drawing.modelspace().add_image(
        drawing.add_image_def("foto.png", (6, 6)), (0, 0), (10, 10)
    )
    save()
    Image.new("RGB", (6, 6)).save(tmp_path / "bases/foto.png")
    attach(host, "bases/topo.dxf", "topo")
    plan = host.get_plan()
    assert plan["missing"] == [] and len(pictures(plan)) == 1


def test_a_window_cuts_the_image(host, tmp_path):
    Image.new("RGB", (100, 100)).save(tmp_path / "foto.png")
    add_image(host, "foto.png", (100, 100), size=(100, 100))
    sheet = host._dxf.layout("Layout1")
    sheet.page_setup(size=(400, 200), margins=(0, 0, 0, 0), units="mm")
    sheet.add_viewport((200, 100), (100, 100), (100, 100), 100, status=2)
    (shape,) = pictures(host.get_plan("Layout1"))
    # At 1:1, with 2500 units of the page for each mm
    assert shape["matrix"] == pytest.approx([2500, 0, 0, 2500, 250e3, 250e3], abs=1)
    x = y = 0
    corners = set()
    for step_x, step_y in re.findall(r"(-?\d+)(?: |(?=-))(-?\d+)", shape["paths"][0]):
        x, y = x + int(step_x), y + int(step_y)
        corners.add((x, y))
    # The window starts at 375_000 and ends down at 375_000: it cuts two sides
    assert corners == {(a, b) for a in (375_000, 500_000) for b in (250_000, 375_000)}


# ----- All the linked files have their place in the tree of the page -----


def test_an_image_is_where_the_reference_that_has_it(host, tmp_path):
    drawing, save = reference(tmp_path, "topo.dxf")
    for name in ("foto.png", "perdida.png"):
        definition = drawing.add_image_def(name, (6, 6))
        drawing.modelspace().add_image(definition, (0, 0), (9, 9), dxfattribs=MUROS)
    drawing.modelspace().add_underlay(drawing.add_underlay_def("a/plano.pdf"))
    save()
    Image.new("RGB", (6, 6)).save(tmp_path / "foto.png")
    attach(host, "topo.dxf", "topo")
    plan = host.get_plan()
    assert plan["layers"] == ["0", "topo|file:foto.png", "topo|MUROS"]
    assert plan["not_drawn"] == ["topo|perdida.png", "topo|plano.pdf"]
    assert plan["missing"] == ["perdida.png", "plano.pdf"]


def add_linked_table(drawing, source):
    """Add a table whose data come from a file, as AutoCAD writes it."""
    cells = drawing.blocks.new("*T1")
    cells.add_line((0, 0), (30, 0), {"layer": "0", "color": 3})
    table = factory.load(
        ExtendedTags.from_text(
            f"0\nACAD_TABLE\n5\nFEFE\n330\n{drawing.modelspace().layout_key}\n"
            "100\nAcDbEntity\n8\n0\n100\nAcDbBlockReference\n2\n*T1\n"
            "10\n0\n20\n0\n30\n0\n100\nAcDbTable\n"
        ),
        drawing,
    )
    drawing.entitydb.add(table)
    drawing.modelspace().add_entity(table)
    link = factory.load(
        ExtendedTags.from_text(
            "0\nDATALINK\n5\nFEFF\n330\n0\n100\nAcDbDataLink\n1\nAcExcel\n"
            f"302\n{source}\n94\n2\n330\nFEFE\n330\n0\n"
        ),
        drawing,
    )
    drawing.entitydb.add(link)
    drawing.objects.add_object(link)


def test_a_table_that_comes_from_excel(host, tmp_path):
    drawing, save = reference(tmp_path, "topo.dxf")
    source = r"C:\obra\medición.xlsx!Hoja1!A1:C4"
    add_linked_table(drawing, source)
    save()
    attach(host, "topo.dxf", "topo")
    add_linked_table(host._dxf, source)
    plan = host.get_plan()
    files = ["file:medición.xlsx", "topo|file:medición.xlsx"]
    assert plan["layers"] == ["0", *files, "topo|MUROS"]
    color = {shape["layer"]: shape["color"] for shape in plan["shapes"]}
    assert [color[name] for name in files] == ["#00ff00"] * 2
    assert plan["missing"] == [] and "obra" not in str(plan)


@pytest.mark.parametrize("kind, not_drawn", [(1, ["Hoja de Excel"]), (2, [])])
def test_an_object_of_another_program_is_a_link_or_is_inside(host, kind, not_drawn):
    tags = f"0\nOLE2FRAME\n5\nFEFD\n100\nAcDbEntity\n8\n0\n100\nAcDbOle2Frame\n70\n2\n3\nHoja de Excel\n71\n{kind}\n"
    item = factory.load(ExtendedTags.from_text(tags), host._dxf)
    host._dxf.entitydb.add(item)
    host._model.add_entity(item)
    assert host.get_plan()["not_drawn"] == not_drawn
