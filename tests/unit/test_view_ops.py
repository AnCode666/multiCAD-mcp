"""View operations: shorthand, manage_session dispatch and the COM calls."""

import json
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import CADOperationError, InvalidParameterError
from multicad_mcp.mcp_tools.shorthand import (
    SESSION_OP_FIELDS,
    parse_session_input,
    parse_session_op_shorthand,
)
from multicad_mcp.mcp_tools.tools.session import (
    SESSION_DISPATCH,
    register_session_tools,
)


@pytest.mark.parametrize(
    "line, expected",
    [
        ("ze", {"action": "zoom_extents"}),
        (
            "zw|0,0|150,200",
            {"action": "zoom_window", "corner1": "0,0", "corner2": "150,200"},
        ),
        ("zc|25,30", {"action": "zoom_center", "center": "25,30"}),
        ("zc|25,30|2.5", {"action": "zoom_center", "center": "25,30", "height": 2.5}),
        ("preset|iso_se", {"action": "set_view_preset", "preset": "iso_se"}),
        ("view|top", {"action": "set_view_preset", "preset": "top"}),
        ("style|realistic", {"action": "set_visual_style", "style": "realistic"}),
        ("undo", {"action": "undo", "count": 1}),
        ("redo|2", {"action": "redo", "count": 2}),
    ],
)
def test_shorthand(line, expected):
    assert parse_session_op_shorthand(line) == expected


def test_multiline_and_json_input():
    assert [op["action"] for op in parse_session_input("ze\nzw|0,0|9,5\nview|top")] == [
        "zoom_extents",
        "zoom_window",
        "set_view_preset",
    ]
    assert parse_session_input('{"action": "undo"}') == [{"action": "undo"}]


def test_shorthand_covers_every_session_action():
    assert SESSION_OP_FIELDS.keys() == SESSION_DISPATCH.keys()


class FakeDocument:
    """Document whose viewport and system variables behave like the CAD's."""

    def __init__(self, **variables):
        self.variables = {"TILEMODE": 1, "CMDACTIVE": 0, "VIEWSIZE": 80.0, **variables}
        self.ActiveViewport = MagicMock(Direction=(0.0, 0.0, 1.0))
        self.SendCommand = MagicMock()

    def GetVariable(self, name):
        return self.variables[name]


@pytest.fixture
def document():
    return FakeDocument()


@pytest.fixture
def application(document):
    application = MagicMock()

    def zoom_center(_center, height):
        document.variables["VIEWSIZE"] = height

    application.ZoomCenter.side_effect = zoom_center
    return application


@pytest.fixture
def adapter(document, application):
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock(return_value=document)
    adapter._get_application = MagicMock(return_value=application)
    # Plain tuples instead of COM arrays, as the CAD returns them
    adapter._to_variant_array = tuple
    return adapter


def test_zoom_window(adapter, application):
    adapter.zoom_window((10, 20), (50, 80))
    application.ZoomWindow.assert_called_once_with((10, 20, 0), (50, 80, 0))


def test_zoom_window_rejects_an_empty_rectangle(adapter, application):
    with pytest.raises(InvalidParameterError):
        adapter.zoom_window((0, 0), (0, 10))
    application.ZoomWindow.assert_not_called()


@pytest.mark.parametrize("height, expected", [(30.0, 30.0), (None, 80.0)])
def test_zoom_center(adapter, application, height, expected):
    adapter.zoom_center((1, 2), height)
    application.ZoomCenter.assert_called_once_with((1, 2, 0), expected)


@pytest.mark.parametrize("height", [0, -1, float("nan")])
def test_zoom_center_rejects_invalid_heights(adapter, height):
    with pytest.raises(InvalidParameterError):
        adapter.zoom_center((1, 2), height)


def test_zoom_center_reports_a_height_the_cad_ignored(adapter, application):
    application.ZoomCenter.side_effect = None
    with pytest.raises(CADOperationError, match="minimized"):
        adapter.zoom_center((1, 2), 30.0)


@pytest.mark.parametrize(
    "preset, direction",
    [("top", (0, 0, 1)), ("Front", (0, -1, 0)), ("iso-sw", (-1, -1, 1))],
)
def test_view_preset_turns_the_viewport(
    adapter, application, document, preset, direction
):
    adapter.set_view_preset(preset)
    assert document.ActiveViewport.Direction == direction
    application.ZoomExtents.assert_called_once()
    document.SendCommand.assert_not_called()


def test_view_preset_errors(adapter, application, document):
    with pytest.raises(InvalidParameterError):
        adapter.set_view_preset("sideways")

    def turn_back():
        document.ActiveViewport.Direction = (0.0, 0.0, 1.0)

    application.ZoomExtents.side_effect = turn_back
    with pytest.raises(CADOperationError, match="did not turn"):
        adapter.set_view_preset("front")

    document.variables["TILEMODE"] = 0
    with pytest.raises(CADOperationError, match="layout"):
        adapter.set_view_preset("top")


def test_visual_style_sends_the_plain_command(adapter, document):
    adapter.set_visual_style("X-Ray")
    document.SendCommand.assert_called_once_with("_.VSCURRENT\n_X-ray\n")


def test_visual_style_reports_a_command_left_waiting(adapter, document):
    def keep_waiting(_command):
        document.variables["CMDACTIVE"] = 1

    document.SendCommand.side_effect = keep_waiting
    with pytest.raises(CADOperationError, match="press Esc"):
        adapter.set_visual_style("xray")


def test_visual_style_errors(adapter, document):
    with pytest.raises(InvalidParameterError):
        adapter.set_visual_style("watercolor")
    document.variables["CMDACTIVE"] = 1
    with pytest.raises(CADOperationError, match="another command"):
        adapter.set_visual_style("2d")
    document.SendCommand.assert_not_called()


def test_manage_session_runs_shorthand_and_reports_errors(adapter):
    mcp = MagicMock()
    register_session_tools(mcp)
    manage_session = mcp.tool.return_value.call_args.args[0]

    with patch(
        "multicad_mcp.mcp_tools.tools.session.get_adapter", return_value=adapter
    ):
        result = json.loads(manage_session("zw|0,0|10,5\nview|sideways\nzc\nnope"))

    assert [r["success"] for r in result["results"]] == [True, False, False, False]
    assert "sw_iso" in result["results"][1]["error"]
    assert "center" in result["results"][2]["error"]
    assert json.loads(manage_session("[{bad"))["success"] is False


@pytest.mark.parametrize("minimised", [False, True])
def test_a_screenshot_only_shows_the_cad(tmp_path, minimised):
    adapter = AutoCADAdapter("autocad")
    adapter._validate_connection = MagicMock()
    adapter._get_application = MagicMock(return_value=MagicMock(HWND=42))
    path = str(tmp_path / "cad.png")
    adapter.resolve_export_path = MagicMock(return_value=path)
    with (
        patch(
            "multicad_mcp.adapters.mixins.view_mixin.win32gui.IsIconic",
            return_value=minimised,
        ),
        patch("multicad_mcp.adapters.mixins.view_mixin.win32gui.ShowWindow") as show,
        patch("multicad_mcp.adapters.mixins.view_mixin.time.sleep"),
        patch("multicad_mcp.adapters.mixins.view_mixin.ImageGrab.grab") as grab,
    ):
        assert adapter.get_screenshot() == {"path": path}
    grab.assert_called_once_with(window=42)
    assert show.call_count == (2 if minimised else 0)
