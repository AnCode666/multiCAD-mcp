"""External references and images in manage_blocks."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import pythoncom
from fastmcp import Client, FastMCP

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.mcp_tools.tools.blocks import register_block_tools


class FakeBlock:
    def __init__(self, name, path=None, database=None, count=1):
        self.Name, self.Path, self.Count = name, path, count
        self.IsXRef = path is not None
        self.database = database
        self.Reload, self.Detach = MagicMock(), MagicMock()

    @property
    def XRefDatabase(self):
        if self.database is None:
            raise RuntimeError("not loaded")
        return self.database


@pytest.fixture
def cad(tmp_path):
    adapter = AutoCADAdapter("autocad")
    adapter.refresh_view = MagicMock()
    mcp = FastMCP("test")
    register_block_tools(mcp)
    for name in ("host.dwg", "site.dwg", "unreadable.dwg", "photo.jpg"):
        (tmp_path / name).touch()

    def build(*blocks, saved=True):
        document = MagicMock(
            Blocks=blocks,
            Path=str(tmp_path),
            FullName=str(tmp_path / "host.dwg") if saved else "",
        )
        space = document.ModelSpace

        def attach(path, name, *_placement):
            database = None if "unreadable" in path else object()
            if name not in [block.Name for block in document.Blocks]:
                document.Blocks += (FakeBlock(name, path, database),)
            return SimpleNamespace(Handle="A1")

        space.AttachExternalReference.side_effect = attach
        space.AddRaster.return_value = SimpleNamespace(
            Handle="B2", ImageWidth=500.0, ImageHeight=250.0
        )
        adapter._get_document = MagicMock(return_value=document)

        async def call(operation):
            with patch(
                "multicad_mcp.adapters.adapter_manager.get_adapter",
                return_value=adapter,
            ):
                async with Client(mcp) as client:
                    result = await client.call_tool(
                        "manage_blocks", {"operations": operation}
                    )
            return json.loads(result.content[0].text)["results"][0]

        return document, call

    return build


@pytest.mark.asyncio
async def test_attach_uses_the_full_path_and_the_name_of_the_file(cad, tmp_path):
    document, call = cad()
    result = await call("attach|site.dwg|10,20|2|180")
    path = str((tmp_path / "site.dwg").resolve())
    assert (result["name"], result["path"], result["handle"]) == ("site", path, "A1")
    args = document.ModelSpace.AttachExternalReference.call_args.args
    assert args[:2] == (path, "site")
    assert list(args[2].value) == [10.0, 20.0, 0.0]
    assert args[3:] == (2.0, 2.0, 2.0, pytest.approx(3.14159, abs=1e-4), False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation, reason",
    [
        ("attach|nothing.dwg", "there is no file"),
        ("attach|photo.jpg", "not a DWG"),
        ("attach|HOST.dwg", "cannot reference itself"),
        ("attach|site.dwg|0,0|1|0|Door", "already a block 'Door'"),
        ("attach|site.dwg|0,0|1|0|OTHER", "already a block 'OTHER'"),
        ("attach_image|nothing.jpg|0,0|10", "there is no file"),
        ("attach_image|photo.jpg|0,0|0", "must be positive"),
        ("attach_image|photo.jpg|0,0", "requires fields: width"),
        ("reload|other", "file is missing"),
        ("reload|door", "no external reference 'door'. There are: other"),
        ("detach|door", "no external reference"),
    ],
)
async def test_errors_change_nothing(cad, operation, reason):
    door, other = FakeBlock("door"), FakeBlock("other", ".\\gone.dwg")
    document, call = cad(door, other)
    result = await call(operation)
    assert result["success"] is False
    assert reason in result["error"]
    document.ModelSpace.AttachExternalReference.assert_not_called()
    document.ModelSpace.AddRaster.assert_not_called()
    for block in (door, other):
        block.Reload.assert_not_called()
        block.Detach.assert_not_called()


@pytest.mark.asyncio
async def test_the_same_file_can_be_attached_again(cad):
    document, call = cad(FakeBlock("site", ".\\site.dwg", database=object()))
    assert (await call("attach|site.dwg|50,0"))["success"]
    document.ModelSpace.AttachExternalReference.assert_called_once()


@pytest.mark.asyncio
async def test_a_file_that_the_cad_cannot_read_is_not_left_attached(cad):
    document, call = cad()
    assert "could not load" in (await call("attach|unreadable.dwg"))["error"]
    document.Blocks[0].Detach.assert_called_once()


@pytest.mark.asyncio
async def test_cad_errors_are_readable_and_close_the_undo_step(cad):
    document, call = cad()
    info = (0, "AutoCAD.Application", "Invalid name", None, 0, -2145386459)
    document.ModelSpace.AttachExternalReference.side_effect = pythoncom.com_error(
        -2147352567, "Exception", info, None
    )
    result = await call("attach|site.dwg|0,0|1|0|a*b")
    assert result["error"].endswith("failed: Invalid name")
    document.EndUndoMark.assert_called_once()


@pytest.mark.asyncio
async def test_relative_path_needs_a_saved_drawing(cad, tmp_path):
    _document, call = cad(saved=False)
    assert "save the drawing" in (await call("attach|site.dwg"))["error"]
    assert (await call(f"attach|{tmp_path / 'site.dwg'}"))["success"]


@pytest.mark.asyncio
async def test_image_width_is_in_drawing_units(cad, tmp_path):
    document, call = cad()
    result = await call("attach_image|photo.jpg|0,0|500")
    assert (result["width"], result["height"]) == (500.0, 250.0)
    args = document.ModelSpace.AddRaster.call_args.args
    assert args[0] == str((tmp_path / "photo.jpg").resolve())
    assert args[2:] == (500.0, 0.0)


@pytest.mark.asyncio
async def test_xrefs_tells_which_ones_work(cad):
    _document, call = cad(
        FakeBlock("door"),
        FakeBlock("ok", "X:\\moved\\site.dwg", database=object()),
        FakeBlock("unloaded", ".\\site.dwg", count=0),
        FakeBlock("missing in AutoCAD", "gone.dwg", database=object(), count=0),
        FakeBlock("missing in BricsCAD", "gone.dwg"),
    )
    result = await call("xrefs")
    assert [(x["name"], x["file_found"], x["loaded"]) for x in result["xrefs"]] == [
        ("ok", True, True),
        ("unloaded", True, False),
        ("missing in AutoCAD", False, False),
        ("missing in BricsCAD", False, False),
    ]


@pytest.mark.asyncio
async def test_reload_and_detach_ignore_case(cad):
    block = FakeBlock("Site", ".\\site.dwg", database=object())
    _document, call = cad(block)
    assert (await call("reload|site"))["loaded"] is True
    block.Reload.assert_called_once()
    assert (await call("detach|SITE"))["name"] == "Site"
    block.Detach.assert_called_once()


@pytest.mark.asyncio
async def test_reload_that_does_not_load_is_an_error(cad):
    _document, call = cad(FakeBlock("site", ".\\site.dwg", count=0))
    assert "could not load" in (await call("reload|site"))["error"]
