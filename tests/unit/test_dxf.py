"""The tools work on DXF files without a CAD application (server --cad dxf)."""

import asyncio
import hashlib
import io
import json
import math
import struct
import zipfile
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import pytest
from fastmcp import Client, FastMCP
from openpyxl import load_workbook
from PIL import Image

from multicad_mcp import server
from multicad_mcp.adapters import adapter_manager
from multicad_mcp.adapters.dxf import dwg
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import get_config
from multicad_mcp.mcp_tools.tools import (
    register_block_tools,
    register_drawing_tools,
    register_entity_tools,
    register_export_tools,
    register_file_tools,
    register_interaction_tools,
    register_layer_tools,
    register_session_tools,
)

mcp = FastMCP("test")
for register in (
    register_block_tools,
    register_drawing_tools,
    register_entity_tools,
    register_export_tools,
    register_file_tools,
    register_interaction_tools,
    register_layer_tools,
    register_session_tools,
):
    register(mcp)


def call(tool, **arguments):
    async def send():
        async with Client(mcp) as client:
            response = await client.call_tool(tool, arguments)
            return response.content[0].text

    return asyncio.run(send())


def run(tool, operations):
    """Return the results of the operations, which must all succeed."""
    results = json.loads(call(tool, operations=operations))["results"]
    failed = [item for item in results if not item.get("success", True)]
    assert not failed, failed
    return results


def fail(tool, operation):
    """Return the reason why an operation fails."""
    (result,) = json.loads(call(tool, operations=operation))["results"]
    assert not result["success"]
    return result.get("error") or result["detail"]


def draw(operations):
    entities = json.loads(call("draw_entities", entities=operations))["results"]
    assert all(item["success"] for item in entities), entities
    return [item["handle"] for item in entities]


@pytest.fixture(autouse=True)
def adapter(tmp_path, monkeypatch):
    """Use a new DXF adapter, which writes to a temporary folder."""
    registry = adapter_manager.AdapterRegistry()
    monkeypatch.setattr(adapter_manager, "_registry", registry)
    monkeypatch.setattr(get_config().output, "directory", str(tmp_path))
    adapter = EzdxfAdapter()
    registry.use_adapter(adapter)
    return adapter


def test_the_server_option_chooses_the_adapter(monkeypatch):
    chosen = []
    monkeypatch.setattr(server, "use_adapter", chosen.append)
    monkeypatch.setattr(server.mcp, "run", lambda transport: None)
    arguments = ["--transport", "stdio", "--no-dashboard"]
    server.main(arguments)
    assert not chosen
    server.main([*arguments, "--cad", "dxf"])
    assert isinstance(chosen[0], EzdxfAdapter)


def test_drawings_survive_a_disconnection():
    (handle,) = draw("line|0,0|3,4")
    run("manage_session", "disconnect")
    assert run("manage_session", "connect")[0]["detail"] == "Connected to dxf"
    assert run("manage_entities", "select|type|line")[0]["handles"] == [handle]


# Files


def test_save_close_and_open(tmp_path):
    draw("circle|5,5|2|red|walls")
    saved = Path(run("manage_files", "save|plan")[0]["path"])
    assert saved == tmp_path / "drawings" / "plan.dxf"
    assert [item.name for item in saved.parent.iterdir()] == ["plan.dxf"]
    draw("circle|5,5|1")
    run("manage_files", "close|false")  # Without the second circle
    assert run("manage_session", "summary")[0]["entities"] == 0

    run("manage_files", f"open|{saved}")
    summary = run("manage_session", "summary")[0]
    assert (summary["name"], summary["units"]) == ("plan.dxf", "mm")
    assert summary["types"] == {"CIRCLE": 1}
    assert summary["layers"] == {"walls": 1}
    assert summary["size"][:2] == [4, 4]

    draw("line|0,0|1,1")
    run("manage_files", f"open|{saved}")  # Already open: keeps the changes
    run("manage_files", "close|true")
    assert len(ezdxf.readfile(saved).modelspace()) == 2


def test_several_drawings():
    draw("line|0,0|1,1")
    run("manage_files", "new")
    assert run("manage_files", "list")[0]["drawings"] == [
        "Drawing1.dxf",
        "Drawing2.dxf",
    ]
    assert run("manage_session", "summary")[0]["entities"] == 0
    run("manage_files", "switch|Drawing1.dxf")
    assert run("manage_session", "summary")[0]["entities"] == 1


def test_files_that_cannot_be_used(tmp_path):
    assert "install_cadcraft" in fail("manage_files", "save|plan.dwg")
    assert not list((tmp_path / "drawings").iterdir())
    assert "no file" in fail("manage_files", f"open|{tmp_path / 'missing.dxf'}")
    for name, content, reason in (
        ("a.dwg", "AC1032", "install_cadcraft"),
        ("b.dwg", "something else", "not a valid"),
        ("a.dxf", "something else", "not a valid"),
        ("b.dxf", "  0\nSECTION\nbroken", "cannot be read"),
        ("a.txt", "", "Only DWG and DXF"),
    ):
        (tmp_path / name).write_text(content)
        assert reason in fail("manage_files", f"open|{tmp_path / name}")
    assert "no file" in fail("manage_files", "close|true")
    assert run("manage_files", "list")[0]["count"] == 1


@pytest.fixture
def converter(tmp_path, monkeypatch):
    """Convert by copying. Return what it says, which a test can change."""
    program = tmp_path / "converter.exe"
    program.touch()
    monkeypatch.setattr(dwg, "CONVERTER", program)
    says = {"note": "", "error": ""}

    def answer(_command, **options):
        if says["error"]:
            return SimpleNamespace(stdout=b"\1" + says["error"].encode())
        data = options["input"]
        request, version = data[1], data[19 : 19 + data[18]]
        content = data[19 + len(version) + (request == 2) :]
        content = version + content.removeprefix(b"AC1032")
        note = says["note"].encode()
        notes = struct.pack("<I", len(note)) + note if note else b""
        head = b"\0" + struct.pack("<I", bool(note)) + notes
        return SimpleNamespace(stdout=head + struct.pack("<Q", len(content)) + content)

    monkeypatch.setattr(dwg.subprocess, "run", answer)
    return says


def test_a_dwg_is_opened_and_saved_as_another_file(tmp_path, converter):
    draw("circle|5,5|2")
    original = Path(run("manage_files", "save|plan.dwg")[0]["path"])
    before = original.read_bytes()
    assert before.startswith(b"AC1032")
    assert [item.name for item in original.parent.iterdir()] == ["plan.dwg"]
    run("manage_files", "close|false")

    converter["note"] = "3 objects were left out"
    opened = run("manage_files", f"open|{original}")[0]
    assert opened["warning"] == "3 objects were left out"
    draw("line|0,0|1,1")
    run("manage_files", f"open|{original}")  # Already open: keeps the changes
    assert run("manage_session", "summary")[0]["entities"] == 2
    for operation in ("save", "save|plan.dwg|||true", "save|PLAN|dwg||true"):
        fail("manage_files", operation)
    assert original.read_bytes() == before

    converter["note"] = ""
    copy = run("manage_files", "save|copy.dwg")[0]
    assert "warning" not in copy and Path(copy["path"]).name == "copy.dwg"
    draw("line|0,0|2,2")
    assert run("manage_files", "save")[0]["path"] == copy["path"]
    run("manage_files", f"open|{original}")  # Not the copy
    assert run("manage_session", "summary")[0]["entities"] == 1
    assert original.read_bytes() == before


@pytest.mark.parametrize("answer", [b"", b"\0", b"\0" + bytes(12), b"\0\1\0\0\0\xff"])
def test_an_unknown_answer_of_the_converter_is_an_error(
    tmp_path, converter, monkeypatch, answer
):
    (tmp_path / "plan.dwg").write_bytes(b"AC1032")
    reply = SimpleNamespace(stdout=answer)
    monkeypatch.setattr(dwg.subprocess, "run", lambda *_, **_options: reply)
    assert "install_cadcraft" in fail("manage_files", f"open|{tmp_path / 'plan.dwg'}")


def test_another_version_of_the_converter_is_an_error(converter):
    converter["error"] = "a request it can't read (a different bridge version?)"
    assert "install_cadcraft" in fail("manage_files", "save|plan.dwg")


@pytest.mark.parametrize("before", [None, b"old"])
def test_cadcraft_is_installed_and_updated(tmp_path, monkeypatch, before):
    program = tmp_path / "new" / "cadcraft-cli.exe"
    monkeypatch.setattr(dwg, "CONVERTER", program)
    if before:
        program.parent.mkdir()
        program.write_bytes(before)
    else:
        assert "install_cadcraft" in fail("manage_files", "save|plan.dwg")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as files:
        files.writestr(f"{dwg._PACKAGE}/cadcraft-cli.exe", b"new")
    monkeypatch.setattr(dwg, "urlopen", lambda *_, **_k: io.BytesIO(archive.getvalue()))

    assert "not the official" in fail("manage_session", "install_cadcraft")
    assert (program.read_bytes() if program.exists() else None) == before

    digest = hashlib.sha256(archive.getvalue()).hexdigest()
    monkeypatch.setattr(dwg, "_SHA256", digest)
    assert run("manage_session", "install_cadcraft")[0]["success"]
    assert [item.name for item in program.parent.iterdir()] == [program.name]
    assert program.read_bytes() == b"new"


def test_a_failed_conversion_changes_nothing(tmp_path, converter):
    saved = Path(run("manage_files", "save|plan.dwg")[0]["path"])
    before = saved.read_bytes()
    converter["error"] = "disk full"
    assert "disk full" in fail("manage_files", "save")
    assert saved.read_bytes() == before
    assert list(saved.parent.iterdir()) == [saved]
    run("manage_files", "new")
    (tmp_path / "bad.dwg").write_bytes(b"AC1032")
    assert "disk full" in fail("manage_files", f"open|{tmp_path / 'bad.dwg'}")
    assert run("manage_files", "list")[0]["count"] == 2


def test_a_failed_save_keeps_the_previous_file(adapter, monkeypatch):
    saved = Path(run("manage_files", "save|plan")[0]["path"])
    before = saved.read_bytes()

    def write_half(path):
        Path(path).write_text("half")
        raise OSError("disk full")

    monkeypatch.setattr(adapter.document.drawing, "saveas", write_half)
    fail("manage_files", "save|plan")
    assert saved.read_bytes() == before
    assert list(saved.parent.iterdir()) == [saved]


def test_pdf_and_svg():
    assert "empty" in fail("manage_files", "save|plan.pdf")
    draw(
        "rectangle|0,0|100,50\narc|50,25|10|0|180\ntext|10,10|Salón\n"
        "hatch|0,0;10,0;10,10\nspline|0,0;50,40;100,0\ndimension|0,0|100,0"
    )
    pdf = Path(run("manage_files", "save|plan.pdf|pdf|A4")[0]["path"]).read_bytes()
    assert pdf.startswith(b"%PDF-1.4") and pdf.endswith(b"%%EOF\n")
    assert b"/MediaBox [0 0 841.89 595.28]" in pdf
    assert "A4" in fail("manage_files", "save|plan.pdf|pdf|A9")
    svg = Path(run("manage_session", "export_view")[0]["path"])
    assert svg.read_text(encoding="utf-8").count("<svg") == 1


@pytest.mark.parametrize(
    "tool, operation",
    [
        ("manage_session", "undo"),
        ("manage_session", "redo"),
        ("manage_session", "screenshot"),
        ("manage_session", "set_view_preset|top"),
        ("manage_session", "set_visual_style|wireframe"),
        ("manage_blocks", "reload|plan"),
    ],
)
def test_what_needs_a_cad_says_so(tool, operation):
    assert "without a CAD application" in fail(tool, operation)


# Drawing


def test_every_kind_of_entity_is_valid(adapter):
    handles = draw(
        "line|0,0|10,10|red|walls\ncircle|0,0|5\narc|0,0|5|0|90\n"
        "polyline|0,0;10,0;10,10|closed\ntext|0,0|Hola|2.5\n"
        "spline|0,0;5,5;10,0;5,-5|closed\ndimension|0,0|10,0\n"
        "leader|0,0;5,5|Nota\nmleader|0,0|0,0;5,5~~10,0;5,5|Dos\n"
        "table|0,0|3|2|5|20|Title|A,B|1,2\nhatch|0,0;10,0;10,10|ANSI31\n"
        "rectangle|0,0|10,10"
    )
    auditor = adapter.document.drawing.audit()
    assert not auditor.errors and not auditor.fixes
    assert len(set(handles)) == 12
    line = adapter.get_entity_properties(handles[0])
    assert (line["layer"], line["color"]) == ("walls", 1)
    counts = adapter.get_entity_counts()
    assert counts["Dimension"] == counts["Spline"] == counts["Hatch"] == 1
    assert sum(counts.values()) == len(adapter.document.drawing.modelspace())
    assert run("manage_entities", "select|type|leader")[0]["count"] == 2


def test_a_hatch_takes_the_arcs_of_its_boundary():
    (circle,) = draw("circle|0,0|10")
    (hatch,) = draw(f"hatch|{circle}|ANSI31")
    area = run("manage_entities", f"area|{hatch}")[0]["items"][0]["area"]
    assert area == pytest.approx(math.pi * 100, abs=1e-3)


@pytest.mark.parametrize("entity", ["hatch|0,0;9,0;9,9|NOPE", "hatch|ABC123|SOLID"])
def test_invalid_hatches_leave_nothing(entity):
    result = json.loads(call("draw_entities", entities=entity))["results"][0]
    assert not result["success"]
    assert run("manage_session", "summary")[0]["entities"] == 0


# Layers


def test_layers(adapter):
    run("manage_layers", "create|walls|red\ncreate|empty|blue\ncreate|old|green")
    draw("line|0,0|1,1|bylayer|walls")
    run("manage_layers", "rename|old|new\nturn_off|walls")
    assert not adapter.is_layer_on("walls")
    run("manage_layers", "turn_on|walls\nset_color|walls|yellow")
    assert adapter.is_layer_on("walls")
    walls = next(x for x in adapter.get_layers_info() if x["Name"] == "walls")
    assert (walls["Color"], walls["ObjectCount"]) == ("yellow", 1)
    assert not adapter.delete_layer("walls")  # In use
    assert not adapter.delete_layer("0")
    assert not adapter.create_layer("a<b")
    assert adapter.purge_layers() == {
        "purged": ["empty", "new"],
        "kept": {"It is in use": ["walls"]},
    }


def test_entities_on_locked_layers_do_not_change(adapter):
    (handle,) = draw("line|0,0|1,1|white|walls")
    adapter.document.drawing.layers.get("walls").lock()
    for change in ("move|{}|1|1", "delete|{}", "set_color|{}|red"):
        fail("manage_entities", change.format(handle))
    assert "locked" in fail("manage_entities", f"set_metadata|{handle}|a|b")
    assert "locked" in fail("manage_entities", f"label|{handle}||walls")


# Entities


def ends(adapter, handle):
    line = adapter.document.drawing.entitydb[handle].dxf
    return [round(n, 6) for n in (*line.start.vec2, *line.end.vec2)]


def test_move_rotate_scale_copy_and_delete(adapter):
    (line,) = draw("line|0,0|10,0")
    run("manage_entities", f"move|{line}|5|5")
    assert ends(adapter, line) == [5, 5, 15, 5]
    run("manage_entities", f"rotate|{line}|90|5|5")
    assert ends(adapter, line) == [5, 5, 5, 15]
    run("manage_entities", f"scale|{line}|2|5|5")
    assert ends(adapter, line) == [5, 5, 5, 25]
    run("manage_entities", f"copy|{line}\npaste|100,100")
    copy = run("manage_entities", "select|type|line")[0]["handles"][1]
    assert ends(adapter, copy) == [100, 100, 100, 120]
    run("manage_entities", f"delete|{line}")
    assert run("manage_entities", "select|type|line")[0]["handles"] == [copy]
    fail("manage_entities", f"delete|{line}")


def test_a_scaled_dimension_shows_the_new_size(adapter):
    (handle,) = draw("dimension|0,0|100,0")
    run("manage_entities", f"scale|{handle}|2")
    dimension = adapter.document.drawing.entitydb[handle]
    assert dimension.get_geometry_block().query("MTEXT").first.text == "200"


def test_arrays(adapter):
    (line,) = draw("line|10,0|11,0")
    grid = adapter.create_rectangular_array([line], 2, 2, 5, 3)
    assert sorted(ends(adapter, h)[:2] for h in grid) == [[10, 5], [13, 0], [13, 5]]
    turned = adapter.create_polar_array([line], 0, 0, 4)
    assert ends(adapter, turned[0]) == [0, 10, 0, 11]
    still = adapter.create_polar_array([line], 0, 0, 4, rotate_items=False)
    assert ends(adapter, still[0]) == [-0.5, 10.5, 0.5, 10.5]
    path = [(10, 0), (20, 0), (20, 10)]
    along = adapter.create_path_array([line], path, 3)
    assert ends(adapter, along[0])[:2] == [20, 0]
    assert ends(adapter, along[1]) == [20, 10, 20, 11]


def test_texts_are_replaced_everywhere(adapter):
    text, mtext = draw("text|0,0|Planta 1\ntext|0,9|Otra")
    model = adapter.document.drawing.modelspace()
    model.add_mtext("{\\fArial;Planta} 1\\PPlanta 2")
    layout = adapter.document.drawing.layouts.get("Layout1")
    layout.add_text("planta 1")
    found = run("manage_entities", "replace_text|planta|Piso")[0]
    assert found["count"] == 3
    assert run("manage_entities", "find_text|Piso")[0]["count"] == 3
    assert "\\fArial;Piso" in model.query("MTEXT").first.text


def test_metadata_is_saved_in_the_file():
    (room,) = draw("rectangle|0,0|5000,4000")
    long_text = "ñ" * 1000  # Several pieces of XDATA
    run("manage_entities", f"set_metadata|{room}|name|Salón")
    run("manage_entities", f"set_metadata|{room}|notes|{long_text}")
    saved = run("manage_files", "save|rooms\nclose|true")[0]["path"]
    run("manage_files", f"open|{saved}")
    data = run("manage_entities", f"get_metadata|{room}")[0]["metadata"][room]
    assert data == {"name": "Salón", "notes": long_text}
    run("manage_entities", f"set_metadata|{room}|name|\nset_metadata|{room}|notes|")
    assert run("manage_entities", f"get_metadata|{room}")[0]["metadata"][room] == {}


def test_areas_are_exact_with_arcs(adapter):
    room, circle, line = draw("rectangle|0,0|4000,3000\ncircle|0,0|10\nline|0,0|1,1")
    model = adapter.document.drawing.modelspace()
    slot = model.add_lwpolyline([(0, 0, 0), (10, 0, 1), (10, 4, 0), (0, 4, 1)], "xyb")
    slot.closed = True
    ellipse = model.add_ellipse((0, 0), (10, 0), 0.5)
    handles = ",".join([room, circle, slot.dxf.handle, ellipse.dxf.handle, line])
    found = run("manage_entities", f"area|{handles}")[0]
    areas = [item["area"] for item in found["items"]]
    expected = [12e6, math.pi * 100, 40 + math.pi * 4, math.pi * 50]
    assert areas == pytest.approx(expected, abs=1e-4)
    assert found["items"][0]["area_m2"] == 12
    assert found["items"][2]["perimeter"] == pytest.approx(20 + math.pi * 4, abs=1e-4)
    assert found["skipped"] == {"it has no area": {"count": 1, "handles": [line]}}


def test_holes_and_open_curves(adapter):
    model = adapter.document.drawing.modelspace()
    hatch = model.add_hatch()
    hatch.paths.add_polyline_path([(0, 0), (10, 0), (10, 10), (0, 10)])
    hatch.paths.add_edge_path().add_arc((5, 5), 2)
    (spline,) = draw("spline|10,0;0,10;-10,0;0,-10|closed")
    open_line = model.add_lwpolyline([(0, 0), (1, 0), (1, 1)])
    items = [entity.dxf.handle for entity in (hatch, open_line)]
    found = adapter.measure_areas([*items, spline])
    assert found["items"][0]["area"] == pytest.approx(100 - math.pi * 4, rel=1e-4)
    assert found["items"][1]["area"] == pytest.approx(math.pi * 100, rel=0.05)
    assert found["skipped"] == {"it is open": [open_line.dxf.handle]}


def test_the_outlines_at_a_point():
    outer, inner = draw("rectangle|0,0|100,100\ncircle|50,50|10")
    found = run("manage_entities", "at|50,55")[0]
    assert [item["handle"] for item in found["items"]] == [inner, outer]
    assert run("manage_entities", "at|500,500")[0]["count"] == 0


def test_audit(adapter):
    one, two, other, zero = draw(
        "line|0,0|5,5|white|walls\nline|5,5|0,0|white|walls\n"
        "line|0,0|5,5|white|0\nline|1,1|1,1|white|walls"
    )
    draw("arc|0,0|5|0|90|white|walls\npolyline|0,0;1,1|open|white|walls")
    found = adapter.audit_drawing()
    assert found["zero_length"] == [zero]
    assert found["duplicates"] == [[one, two]]
    assert found["layer_0"] == [other]


def test_labels_and_dimensions(adapter):
    (room,) = draw("polyline|0,0;6000,0;6000,2000;2000,2000;2000,5000;0,5000|closed")
    run("manage_entities", f"set_metadata|{room}|name|Salón")
    drawing = adapter.document.drawing
    label = run("manage_entities", f"label|{room}")[0]["labels"][room]
    text = drawing.entitydb[label]
    assert text.text == "Salón\\P18.00 m²"
    at = run("manage_entities", f"at|{text.dxf.insert.x},{text.dxf.insert.y}")[0]
    assert at["items"][0]["handle"] == room

    done = run("manage_entities", f"dimension_outline|{room}|sides|300|200")[0]
    sizes = [drawing.entitydb[h].get_measurement() for h in done["dimensions"][room]]
    assert sizes == pytest.approx([6000, 2000, 4000, 3000, 2000, 5000])
    for handle in done["dimensions"][room]:
        dimension = drawing.entitydb[handle]
        assert dimension.get_geometry_block().query("MTEXT").first.dxf.rotation in (
            0,
            90,
        )  # Never upside down
        point = dimension.dxf.text_midpoint
        assert not adapter.find_outlines_at(point.x, point.y)


# Blocks


def test_blocks_with_attributes(adapter):
    line, circle = draw("line|10,10|20,10\ncircle|10,10|2")
    created = f"create|door|{line},{circle}|10,10|A door"
    run("manage_blocks", created)
    block = adapter.document.drawing.blocks.get("door")
    block.add_attdef("CODE", (0, 0), "P0")
    run("manage_blocks", "insert|door|100,100|2|90")
    (reference,) = adapter.get_block_references("door")
    assert reference["ScaleFactors"] == (2, 2, 2) and reference["Rotation"] == 90
    handle = reference["Handle"]
    assert adapter.get_block_attributes(handle) == {"CODE": "P0"}
    assert adapter.set_block_attributes(handle, {"code": "P1"})
    assert adapter.get_block_attributes(handle) == {"CODE": "P1"}
    assert adapter.get_block_info("DOOR")["Comments"] == "A door"
    assert adapter.get_block_counts() == {"door": 1}
    assert "already exists" in fail("manage_blocks", created)
    assert "not found" in fail("manage_blocks", "insert|window|0,0")


def test_references_and_images(adapter, tmp_path):
    (tmp_path / "site.dwg").write_bytes(b"a drawing")
    Image.new("RGB", (200, 100)).save(tmp_path / "photo.png")
    run("manage_blocks", f"attach|{tmp_path / 'site.dwg'}|0,0")
    (xref,) = adapter.list_xrefs()
    assert (xref["name"], xref["file_found"], xref["loaded"]) == ("site", True, False)
    run("manage_blocks", "detach|site")
    assert adapter.list_xrefs() == []
    assert run("manage_session", "summary")[0]["entities"] == 0
    image = adapter.attach_image(str(tmp_path / "photo.png"), (0, 0), 50)
    assert image["height"] == 25
    (tmp_path / "bad.png").write_text("no")
    assert "read" in fail("manage_blocks", f"attach_image|{tmp_path / 'bad.png'}|0,0|5")


def test_export(adapter, tmp_path):
    draw("circle|0,0|10|red|walls\nline|0,0|3,4\narc|0,0|10|270|90")
    circle, line, arc = adapter.extract_drawing_data()
    assert (circle["ObjectType"], circle["Color"]) == ("AcDbCircle", "red")
    assert (circle["Area"], line["Length"]) == (314.159, 5)
    assert (arc["Length"], arc["Radius"]) == (31.416, 10)
    path = adapter.export_to_excel("data.xlsx")
    assert path == str(tmp_path / "sheets" / "data.xlsx")
    assert load_workbook(path).sheetnames == ["Drawing Data", "Layers", "Blocks"]
