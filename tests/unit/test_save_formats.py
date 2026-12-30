"""save writes a real DWG, DXF or PDF, or fails with a reason."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastmcp import Client, FastMCP

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.tools.files import register_file_tools

AUTOCAD = "DWG To PDF.pc3"
AUTOCAD_MEDIA = (
    "ISO_expand_A3_(420.00_x_297.00_MM)",
    "ISO_full_bleed_A3_(297.00_x_420.00_MM)",
    "ISO_full_bleed_A3_(420.00_x_297.00_MM)",
    "ISO_full_bleed_A4_(210.00_x_297.00_MM)",
)


class FakeLayout:
    ModelType = True
    ConfigName = "original"
    CanonicalMediaName = ""
    PlotRotation = 0

    def __init__(self, devices=(AUTOCAD,), media=AUTOCAD_MEDIA, size=(420.0, 297.0)):
        self._devices, self._media, self._size = devices, media, size
        self.restored = False

    def GetPlotDeviceNames(self):
        return self._devices

    def GetCanonicalMediaNames(self):
        return self._media

    def GetPaperSize(self):
        return self._size

    def RefreshPlotDeviceInfo(self):
        pass

    def CopyFrom(self, _backup):
        self.restored = True


@pytest.fixture
def cad(tmp_path):
    """Return a function that builds an adapter over a layout, saving in tmp_path."""

    def build(layout=None, extents=((0, 0, 0), (200, 100, 0)), content=b"%PDF %%EOF"):
        adapter = AutoCADAdapter("autocad")
        document = MagicMock(ActiveLayout=layout or FakeLayout())
        document.Name = "Dibujo1.dwg"
        variables = {"EXTMIN": extents[0], "EXTMAX": extents[1], "BACKGROUNDPLOT": 2}
        document.GetVariable.side_effect = variables.get
        document.SaveAs.side_effect = lambda path, *_type: Path(path).write_bytes(b"x")

        def plot(path):
            if content is not None:
                Path(path).write_bytes(content)
            return True

        document.Plot.PlotToFile.side_effect = plot
        adapter._get_document = MagicMock(return_value=document)
        adapter.resolve_export_path = lambda name, _folder: str(tmp_path / name)
        return adapter, document

    with patch("multicad_mcp.adapters.mixins.plot_mixin.PLOT_TIMEOUT", 0.3):
        yield build


def test_pdf_is_plotted_and_the_drawing_is_left_as_it_was(cad, tmp_path):
    adapter, document = cad()
    path = adapter.save_drawing(filename="plan", format="pdf")
    assert path == str(tmp_path / "plan.pdf")
    assert Path(path).read_bytes().startswith(b"%PDF")
    assert [item.name for item in tmp_path.iterdir()] == ["plan.pdf"]
    document.SaveAs.assert_not_called()
    layout = document.ActiveLayout
    assert layout.CanonicalMediaName == "ISO_full_bleed_A3_(420.00_x_297.00_MM)"
    assert layout.restored
    document.PlotConfigurations.Add.return_value.Delete.assert_called_once()
    document.SetVariable.assert_called_with("BACKGROUNDPLOT", 2)


def test_pdf_uses_portrait_paper_for_a_tall_drawing(cad):
    adapter, document = cad(
        FakeLayout(size=(297.0, 420.0)), extents=((0, 0, 0), (100, 200, 0))
    )
    adapter.save_drawing(filename="plan", format="pdf")
    layout = document.ActiveLayout
    assert layout.CanonicalMediaName == "ISO_full_bleed_A3_(297.00_x_420.00_MM)"
    assert layout.PlotRotation == 0


def test_the_plotter_of_the_cad_goes_before_the_windows_printer(cad):
    layout = FakeLayout(("Microsoft Print to PDF", "Print As PDF.pc3"))
    used = []
    layout.RefreshPlotDeviceInfo = lambda: used.append(layout.ConfigName)
    adapter, _document = cad(layout)
    adapter.save_drawing(filename="plan", format="pdf")
    assert used == ["Print As PDF.pc3"]


def test_pdf_is_rotated_if_the_printer_only_has_portrait_paper(cad):
    layout = FakeLayout(("Microsoft Print to PDF",), ("Letter", "A3"), (297.0, 420.0))
    adapter, _document = cad(layout)
    adapter.save_drawing(filename="plan", format="pdf")
    assert (layout.CanonicalMediaName, layout.PlotRotation) == ("A3", 1)


@pytest.mark.parametrize(
    "layout, extents, paper, reason",
    [
        (FakeLayout(devices=("Printer",)), None, "A3", "PDF plotter"),
        (FakeLayout(), None, "A0", "A0"),
        (FakeLayout(), None, "B5", "A4, A3"),
        (FakeLayout(), ((1e20,) * 3, (-1e20,) * 3), "A3", "empty"),
    ],
)
def test_pdf_errors_have_a_reason(cad, tmp_path, layout, extents, paper, reason):
    adapter, _document = cad(layout, extents or ((0, 0, 0), (2, 1, 0)))
    with pytest.raises(CADOperationError, match=reason):
        adapter.save_drawing(filename="plan", format="pdf", paper=paper)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("content", [None, b"%PDF unfinished"])
def test_a_failed_plot_keeps_the_previous_pdf(cad, tmp_path, content):
    (tmp_path / "plan.pdf").write_bytes(b"previous")
    adapter, document = cad(content=content)
    with pytest.raises(CADOperationError, match="did not write"):
        adapter.save_drawing(filename="plan.pdf", format="pdf")
    assert [item.name for item in tmp_path.iterdir()] == ["plan.pdf"]
    assert (tmp_path / "plan.pdf").read_bytes() == b"previous"
    assert document.ActiveLayout.restored


def test_dxf_is_saved_with_its_own_type(cad, tmp_path):
    adapter, document = cad()
    adapter.save_drawing(filename="plan.dwg", format="dxf")
    document.SaveAs.assert_called_once_with(str(tmp_path / "plan.dxf"), 65)


def test_an_open_dxf_is_saved_as_dwg_with_its_type(cad, tmp_path):
    """BricsCAD writes 'plan.dwg.dxf' if the type is left out."""
    adapter, document = cad()
    document.Name = "plan.dxf"

    adapter.save_drawing(filename="plan.dwg")

    document.SaveAs.assert_called_once_with(str(tmp_path / "plan.dwg"), 64)


def test_a_missing_file_is_not_a_success(cad):
    """The CAD can add its own extension without any error."""
    adapter, document = cad()
    document.SaveAs.side_effect = None
    with pytest.raises(CADOperationError, match="did not write"):
        adapter.save_drawing(filename="plan", format="dwg")


def test_unknown_format(cad):
    adapter, _document = cad()
    with pytest.raises(CADOperationError, match="dwg, dxf, pdf"):
        adapter.save_drawing(filename="plan", format="svg")


@pytest.mark.parametrize(
    "operation, expected",
    [
        ("save|plan.pdf", ("pdf", "")),
        ("save|plan|PDF|a1", ("PDF", "a1")),
        ("save|plan.dxf", ("dxf", "")),
        ("save|plan", ("dwg", "")),
        ("save", ("", "")),  # In its own file
    ],
)
@pytest.mark.asyncio
async def test_tool_takes_the_format_from_the_name(operation, expected):
    adapter = MagicMock(default_format="dwg", warning="")
    adapter.save_drawing.return_value = "C:/out/plan"
    mcp = FastMCP("test")
    register_file_tools(mcp)
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        async with Client(mcp) as client:
            response = await client.call_tool("manage_files", {"operations": operation})
    assert json.loads(response.content[0].text)["succeeded"] == 1
    arguments = adapter.save_drawing.call_args.kwargs
    assert (arguments["format"], arguments["paper"]) == expected


def test_open_goes_to_the_drawing_if_it_is_already_open(tmp_path):
    adapter = AutoCADAdapter("autocad")
    path = tmp_path / "plan.dwg"
    other, plan = MagicMock(FullName=""), MagicMock(FullName=str(path))
    application = MagicMock()
    application.Documents.__iter__.return_value = [other, plan]
    application.ActiveDocument = plan
    adapter._get_application = MagicMock(return_value=application)

    assert adapter.open_drawing(str(path))

    plan.Activate.assert_called_once()
    application.Documents.Open.assert_not_called()
    assert adapter.document is plan


def test_open_fails_if_the_cad_returns_nothing(tmp_path):
    """As BricsCAD does with a file that it cannot read."""
    adapter = AutoCADAdapter("bricscad")
    adapter.document = current = MagicMock()
    application = MagicMock()
    application.Documents.__iter__.return_value = []
    application.Documents.Open.return_value = None
    adapter._get_application = MagicMock(return_value=application)

    assert not adapter.open_drawing(str(tmp_path / "plan.dwg"))
    assert adapter.document is current
