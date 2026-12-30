"""Layouts: sheets with a frame, a title block and the drawing at a scale."""

import json
import re
import zlib
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.adapters.sheets import (
    Rect,
    Sheet,
    fitting_scale,
    paper_name,
    paper_per_unit,
    placed_sheet,
    title_block,
    viewport_room,
)
from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.shorthand import parse_layout_ops_input
from multicad_mcp.mcp_tools.tools.layouts import register_layout_tools

METRES, UNITLESS = 6, 0


@pytest.mark.parametrize(
    "rotation, expected",
    [
        (0, Sheet(420, 297, -5, -17)),
        (
            1,
            Sheet(297, 420, -17, -6),
        ),  # The left of the sheet is the bottom of the paper
        (2, Sheet(420, 297, -6, -18)),
        (3, Sheet(297, 420, -18, -5)),
    ],
)
def test_corner_of_the_sheet(rotation, expected):
    assert placed_sheet((420, 297), (5, 17, 6, 18), rotation) == expected
    moved = placed_sheet((420, 297), (5, 17, 6, 18), rotation, (7, 3))
    assert moved.left == expected.left - 7 and moved.bottom == expected.bottom - 3


def test_paper_name():
    assert paper_name(Sheet(297.0, 420.1)) == "A3"
    assert paper_name(Sheet(215.9, 279.4)) is None


@pytest.mark.parametrize(
    "scale, metres, unit, expected",
    [("1:50", 1.0, None, 20), ("1:50", 0.001, "m", 20), ("2:1", 0.001, None, 2)],
)
def test_scale(scale, metres, unit, expected):
    assert paper_per_unit(scale, metres, unit) == pytest.approx(expected)


@pytest.mark.parametrize("scale", ["50", "1:0", "1:-5", "1:x", "", "1:nan", "1:inf"])
def test_wrong_scale(scale):
    with pytest.raises(ValueError, match="is not a scale"):
        paper_per_unit(scale, 1.0, None)


def test_scale_that_fits():
    room = Rect(0, 0, 390, 225)
    assert fitting_scale(room, (0, 0, 20, 10), 1.0) == "1:75"
    assert fitting_scale(room, (0, 0, 39, 5), 1.0) == "1:100"
    assert fitting_scale(room, (0, 0, 9e6, 5), 1.0) == "1:23076924"


@pytest.mark.parametrize("size", [(420, 297), (210, 297), (1189, 841)])
def test_the_drawing_is_above_the_title_block(size):
    sheet = Sheet(*size)
    room = viewport_room(sheet, True)
    corners = [y for line in title_block(sheet, {}).lines for _, y in line]
    assert room.y - room.height / 2 > max(corners)
    assert min(x for line in title_block(sheet, {}).lines for x, _ in line) >= 10


def test_long_texts_fit_in_the_title_block():
    block = title_block(Sheet(420, 297), {"title": "x" * 300, "author": "a\nb"})
    assert block.texts[0].height * 300 <= 152
    assert block.texts[1].text == "AUTOR: a b"


# ========== The tool, on a DXF drawing ==========


@pytest.fixture
def tool():
    mcp = MagicMock()
    register_layout_tools(mcp)
    return mcp.tool.return_value.call_args.args[0]


def run_on(tool, adapter, operations):
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        return json.loads(tool(operations))["results"]


@pytest.fixture
def dxf(tool):
    adapter = EzdxfAdapter()
    adapter._dxf.header["$INSUNITS"] = METRES
    adapter._model.add_lwpolyline([(100, 50), (110, 50), (110, 56), (100, 56)], close=1)

    def run(operation):
        return run_on(tool, adapter, operation)[0]

    return SimpleNamespace(run=run, adapter=adapter, layouts=adapter._dxf.layouts)


def test_create_draws_a_whole_sheet(dxf):
    result = dxf.run(
        "create|Plan_01|a3|landscape|1:50|Ground floor|J. M.|2026-12-29|01"
    )
    assert result["success"] and "warning" not in result
    assert (result["width"], result["height"]) == (420, 297)
    layout = dxf.layouts.get("Plan_01")
    viewport = dxf.adapter._entity(result["viewport"])
    assert viewport.dxf.view_center_point.vec2.isclose((105, 53))
    assert viewport.dxf.height / viewport.dxf.view_height == pytest.approx(20)
    texts = [text.dxf.text for text in layout.query("TEXT")]
    assert texts == [
        "GROUND FLOOR",
        "AUTOR: J. M.",
        "FECHA: 2026-12-29",
        "ESCALA: 1:50",
        "PLANO: 01",
    ]
    assert dxf.adapter._dxf.layers.get("VIEWPORTS").dxf.plot == 0
    active = [item["name"] for item in dxf.run("list")["layouts"] if item["active"]]
    assert active == ["Plan_01"]


def test_a0_is_a_turned_portrait_as_in_the_cads(dxf):
    result = dxf.run("create|Big|A0")
    assert (result["width"], result["height"]) == (1189, 841)
    page = dxf.layouts.get("Big").dxf
    assert (page.paper_width, page.paper_height, page.plot_rotation) == (841, 1189, 1)


def test_warning_with_the_scale_that_fits(dxf):
    result = dxf.run("create|Detail|A4|portrait|1:20")
    assert result["success"] and result["warning"].endswith("It would fit at 1:75")
    assert "TEXT" not in {e.dxftype() for e in dxf.layouts.get("Detail")}


def test_without_units_it_asks_for_them(dxf):
    dxf.adapter._dxf.header["$INSUNITS"] = UNITLESS
    assert "no units" in dxf.run("create|P")["error"]
    spec = {"action": "create", "name": "P", "unit": "m", "center": [1, 2]}
    assert dxf.run(json.dumps(spec))["center"] == [1, 2]


def test_viewport_and_titleblock_on_an_existing_layout(dxf):
    dxf.run("create|P")
    result = dxf.run("viewport|p|60,250,60,50|1:100|105,53")
    viewport = dxf.adapter._entity(result["viewport"])
    assert viewport.dxf.center.isclose((60, 250))
    assert viewport.dxf.view_height == pytest.approx(5)
    assert dxf.run("titleblock|P|Title")["success"]
    assert "already has" in dxf.run("titleblock|P|Title")["error"]


@pytest.mark.parametrize(
    "operation, error",
    [
        ("create|p", "already exists"),
        ("create|Model", "already exists"),
        ("create|a/b", "not a valid name"),
        ("create|X|A9", "unknown paper"),
        ("create|X|A4|wide", "unknown orientation"),
        ("create|X|A4||1:0", "not a scale"),
        ("create|X|A4||1:5||||||league", "unknown unit"),
        ("create", "requires fields: name"),
        ("viewport|P|0,0,60,50", "not inside"),
        ("viewport|P|100,100,0,50", "must be positive"),
        ("viewport|P|1,2,3", "x,y,width,height"),
        ("viewport|Nope|100,100,50,50", "no layout"),
        ("activate|Nope", "no layout"),
        ("delete|Model", "it is the model"),
        ("fly|P", "Unknown action"),
    ],
)
def test_errors_change_nothing(dxf, operation, error):
    dxf.run("create|P")
    before = [(layout.name, len(layout)) for layout in dxf.layouts]
    result = dxf.run(operation)
    assert not result["success"] and error in result["error"]
    assert [(layout.name, len(layout)) for layout in dxf.layouts] == before


def test_a_sheet_that_fails_halfway_is_deleted(dxf):
    dxf.run("create|P")
    with patch.object(EzdxfAdapter, "_add_window", side_effect=ValueError("no")):
        assert not dxf.run("create|Q")["success"]
    names = [(item["name"], item["active"]) for item in dxf.run("list")["layouts"]]
    assert names == [("Model", False), ("Layout1", False), ("P", True)]


def test_activate_and_delete(dxf):
    dxf.run("create|P")
    assert dxf.run("activate|Model")["success"]
    assert dxf.run("list")["layouts"][0]["active"]
    dxf.run("activate|p")
    assert dxf.run("delete|p")["success"] and "P" not in dxf.layouts


def read_pdf(path):
    data = path.read_bytes()
    box = re.search(rb"MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", data)
    content = zlib.decompress(data.split(b"stream\n")[1].split(b"\nendstream")[0])
    size = tuple(round(float(value) * 25.4 / 72) for value in box.groups())
    return size, content.decode("ascii")


def test_pdf_of_a_layout_at_its_real_scale(dxf, tmp_path):
    dxf.run("create|P|A3|landscape|1:50")
    dxf.adapter._plot_pdf(dxf.adapter.document, tmp_path / "own.pdf", "")
    size, content = read_pdf(tmp_path / "own.pdf")
    assert size == (420, 297)
    lines = re.findall(r"RG [\d.]+ w (.*) S", content)
    paths = [[float(n) for n in re.findall(r"-?[\d.]+", line)] for line in lines]
    widths = {round((max(p[::2]) - min(p[::2])) * 25.4 / 72) for p in paths}
    assert {400, 200} <= widths  # The frame, and a room of 10 m
    dxf.adapter._plot_pdf(dxf.adapter.document, tmp_path / "fit.pdf", "A4")
    assert read_pdf(tmp_path / "fit.pdf")[0] == (297, 210)
    dxf.run("activate|Model")
    dxf.adapter._plot_pdf(dxf.adapter.document, tmp_path / "model.pdf", "")
    assert read_pdf(tmp_path / "model.pdf")[0] == (420, 297)


def test_pdf_of_a_layout_in_inches_asks_for_the_paper(dxf, tmp_path):
    dxf.layouts.get("Layout1").page_setup(size=(11, 8.5), units="inch")
    dxf.run("activate|Layout1")
    with pytest.raises(CADOperationError, match="not in millimetres. Say the paper"):
        dxf.adapter._plot_pdf(dxf.adapter.document, tmp_path / "own.pdf", "")


# ========== With a CAD ==========


class FakeLayout(SimpleNamespace):
    """The page setup of a layout, whose plotters have different margins."""

    margins = {"printer": 5.0, "DWG To PDF.pc3": 0.0}

    def GetPlotDeviceNames(self):
        return tuple(self.margins)

    def GetCanonicalMediaNames(self):
        return ("ISO_full_bleed_A3_(420.00_x_297.00_MM)",)

    def GetPaperSize(self):
        return 420.0, 297.0

    def GetPaperMargins(self):
        margin = self.margins[self.ConfigName]
        return (margin, margin), (margin, margin)

    def RefreshPlotDeviceInfo(self):
        pass


def fake_layout(name="P", **extra):
    values = dict(Name=name, ModelType=False, TabOrder=1, ConfigName="printer")
    values |= dict(PaperUnits=1, PlotRotation=0, PlotOrigin=(0.0, 0.0), PlotType=5)
    return FakeLayout(**{**values, "Delete": MagicMock(), **extra})


@pytest.fixture
def variants():
    with patch("win32com.client.VARIANT", lambda _kind, values: tuple(values)):
        yield


def test_cad_plots_the_sheet_of_a_printer_in_the_same_place(variants):
    adapter, layout = AutoCADAdapter("autocad"), fake_layout()
    adapter._use_pdf_plotter(layout)
    assert layout.ConfigName == "DWG To PDF.pc3"
    # The corner was 5 mm to the left of the origin, and it still is
    assert layout.PlotOrigin == (5, 5) and layout.PlotType == 5


def test_cad_sheet_that_fails_halfway_is_deleted(variants, tool):
    model = fake_layout("Model", ModelType=True, TabOrder=0)
    document, layouts = MagicMock(), [model]

    def add(name):
        layouts.append(fake_layout(name))
        return layouts[-1]

    document.Layouts.__iter__.side_effect = lambda: iter(layouts)
    document.Layouts.Add.side_effect = add
    document.ActiveLayout = model
    document.PaperSpace.Count = 1
    variables = {"EXTMIN": (0, 0, 0), "EXTMAX": (9, 9, 0), "INSUNITS": METRES}
    document.GetVariable.side_effect = variables.__getitem__
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock(return_value=document)
    adapter._draw_on_sheet = MagicMock(side_effect=RuntimeError("refused"))
    (result,) = run_on(tool, adapter, "create|Q")
    assert "refused" in result["error"]
    layouts[-1].Delete.assert_called_once()
    assert document.ActiveLayout is model
    document.EndUndoMark.assert_called()


def test_shorthand():
    assert parse_layout_ops_input("create|P|A1||1:20\nlist") == [
        {
            "action": "create",
            "name": "P",
            "paper": "A1",
            "orientation": "landscape",
            "scale": "1:20",
        },
        {"action": "list"},
    ]
