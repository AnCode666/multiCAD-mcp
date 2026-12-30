"""prompt_user: COM arguments, answers, cancellation, time limit and shorthand."""

import json
import threading
from unittest.mock import MagicMock, call, patch

import pytest
import pythoncom
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.mixins.interaction_mixin import _drawing_view
from multicad_mcp.core import CADBusyError, CADOperationError
from multicad_mcp.mcp_tools.tools.interaction import (
    _parse_request,
    register_interaction_tools,
)

MIXIN = "multicad_mcp.adapters.mixins.interaction_mixin"


def com_error(code, description=None):
    return pythoncom.com_error(
        -2147352567, "Exception", (0, None, description, None, 0, code), None
    )


@pytest.fixture
def cad():
    """An adapter and the CAD's Utility object. Esc is recorded, not sent."""
    adapter = AutoCADAdapter("autocad")
    utility = MagicMock(name="utility")
    document = MagicMock(Utility=utility)
    document.GetVariable.return_value = 0
    adapter._get_document = MagicMock(return_value=document)
    adapter._get_application = MagicMock(return_value=MagicMock(HWND=1))
    with (
        patch("win32com.client.dynamic.Dispatch", side_effect=lambda item: item),
        patch(f"{MIXIN}.win32gui.FlashWindow"),
        patch(f"{MIXIN}._press_escape") as escape,
    ):
        utility.escape = escape
        yield adapter, utility


def test_point_message_is_the_second_argument(cad):
    """The first one is the base point. A message there makes the CAD fail."""
    adapter, utility = cad
    utility.GetPoint.return_value = (1, 2, 0)
    assert adapter.prompt_point("Door: ") == {"success": True, "point": [1.0, 2.0, 0.0]}
    utility.GetPoint.assert_called_once_with(pythoncom.Missing, "Door: ")


@pytest.mark.parametrize("method", ["GetPoint", "GetDistance"])
def test_base_point_is_sent_in_3d(cad, method):
    adapter, utility = cad
    utility.GetPoint.return_value, utility.GetDistance.return_value = (0, 0, 0), 7.5
    ask = adapter.prompt_point if method == "GetPoint" else adapter.prompt_distance
    assert ask("x: ", (1, 2))["success"]
    base, _prompt = getattr(utility, method).call_args.args
    assert list(base.value) == [1.0, 2.0, 0.0]


def test_string_and_distance(cad):
    adapter, utility = cad
    utility.GetString.return_value = "Main hall"
    utility.GetDistance.return_value = 7.5
    assert adapter.prompt_string("Name: ")["string"] == "Main hall"
    assert adapter.prompt_distance("Width: ")["distance"] == 7.5
    utility.GetString.assert_called_once_with(1, "Name: ")


def test_entity_comes_from_the_output_parameters(cad):
    adapter, utility = cad
    entity = MagicMock(Handle="A6", ObjectName="AcDbCircle", Layer="0")
    utility._oleobj_.InvokeTypes.return_value = (entity, (5, 0, 0))
    assert adapter.prompt_entity("Pick: ") == {
        "success": True,
        "handle": "A6",
        "type": "AcDbCircle",
        "layer": "0",
        "picked_point": [5.0, 0.0, 0.0],
    }


@pytest.mark.parametrize(
    "code, reason",
    [
        (-2147467259, "cancelled"),  # BricsCAD, Esc
        (-2147352567, "cancelled"),  # AutoCAD, Esc
        (-2145320927, "empty"),  # BricsCAD, Enter
        (-2145320928, "empty"),  # AutoCAD, Enter
    ],
)
def test_no_answer(cad, code, reason):
    adapter, utility = cad
    utility.GetPoint.side_effect = com_error(code)
    result = adapter.prompt_point("Door: ")
    assert result["success"] is False
    assert result[reason] is True
    utility.escape.assert_not_called()


@pytest.mark.parametrize("errno, reason", [(7, "missed"), (52, "cancelled")])
def test_click_on_an_empty_area(cad, errno, reason):
    """AutoCAD gives the same code for Esc and for a missed click."""
    adapter, utility = cad
    values = {"CMDACTIVE": 0, "ERRNO": errno}
    adapter._get_document().GetVariable.side_effect = values.get
    utility._oleobj_.InvokeTypes.side_effect = com_error(-2147352567)
    result = adapter.prompt_entity("Pick: ")
    assert result["success"] is False
    assert [key for key in ("missed", "cancelled") if key in result] == [reason]


def test_errno_of_an_earlier_request_is_ignored(cad):
    adapter, utility = cad
    values = {"CMDACTIVE": 0, "ERRNO": 7}
    adapter._get_document().GetVariable.side_effect = values.get
    utility.GetPoint.side_effect = com_error(-2147352567)
    assert adapter.prompt_point("Door: ")["cancelled"] is True


@pytest.mark.parametrize(
    "error", [com_error(-2147024809), com_error(-2147352567, "Invalid argument")]
)
def test_other_errors_are_not_a_cancellation(cad, error):
    adapter, utility = cad
    utility.GetPoint.side_effect = error
    with pytest.raises(CADOperationError):
        adapter.prompt_point("Door: ")


def test_busy_cad(cad):
    adapter, utility = cad
    utility.GetPoint.side_effect = AttributeError("GetPoint")
    with patch(f"{MIXIN}.busy_timeouts", side_effect=[0, 1]):
        with pytest.raises(CADBusyError):
            adapter.prompt_point("Door: ")


def test_does_not_interrupt_a_running_command(cad):
    adapter, utility = cad
    adapter._get_document().GetVariable.return_value = 1
    with pytest.raises(CADBusyError):
        adapter.prompt_point("Door: ")
    utility.GetPoint.assert_not_called()


def test_time_limit_presses_escape(cad):
    adapter, utility = cad
    escaped = threading.Event()
    utility.escape.side_effect = lambda _hwnd: escaped.set()

    def wait_for_escape(*_args):
        assert escaped.wait(5)
        raise com_error(-2147467259)

    utility.GetPoint.side_effect = wait_for_escape
    result = adapter.prompt_point("Door: ", timeout=0.05)
    assert result["timed_out"] is True
    assert "cancelled" not in result


def test_drawing_view_is_the_visible_child_of_the_active_drawing():
    """AutoCAD in the background has no focus, and its main window ignores Esc."""
    frame, client, drawing, hidden, view = 1, 2, 3, 4, 5
    with patch(f"{MIXIN}.win32gui") as gui:
        gui.FindWindowEx.return_value = client
        gui.SendMessageTimeout.return_value = (1, drawing)
        gui.EnumChildWindows.side_effect = lambda parent, add, found: [
            add(child, found) for child in (hidden, view) if parent == drawing
        ]
        gui.IsWindowVisible.side_effect = lambda window: window != hidden
        assert _drawing_view(frame) == view


def test_without_drawing_windows_the_main_window_is_used():
    with patch(f"{MIXIN}.win32gui") as gui:
        gui.FindWindowEx.return_value = 0
        assert _drawing_view(1) == 1


@pytest.mark.parametrize(
    "text, action, prompt, base_point",
    [
        ("point|Where?|1,2", "point", "Where?: ", (1.0, 2.0)),
        ("pick_entity|Wall:", "entity", "Wall: ", None),
        ("string", "string", ": ", None),
        ('{"action": "distance", "base_point": [0, 0]}', "distance", ": ", (0.0, 0.0)),
        ('[{"action": "point", "prompt": "a\\nb"}]', "point", "a b: ", None),
    ],
)
def test_parse_request(text, action, prompt, base_point):
    request = _parse_request(text)
    assert (request.action, request.prompt, request.base_point) == (
        action,
        prompt,
        base_point,
    )


@pytest.mark.parametrize(
    "request_text",
    [
        "circle|x",
        "point|x|abc",
        "entity|x|0,0",
        "point|a\npoint|b",
        '[{"a":1},{"a":2}]',
    ],
)
@pytest.mark.asyncio
async def test_invalid_requests_do_not_reach_the_cad(request_text):
    adapter = MagicMock()
    result = await call_tool(adapter, {"input": request_text})
    assert result["success"] is False
    assert result["error"]
    # Only the decorator uses it, to find the active drawing
    assert adapter.mock_calls == [call.check_document_change()]


async def call_tool(adapter, arguments):
    mcp = FastMCP("test")
    register_interaction_tools(mcp)
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        async with Client(mcp) as client:
            response = await client.call_tool("prompt_user", arguments)
    return json.loads(response.content[0].text)


@pytest.mark.asyncio
async def test_tool():
    adapter = MagicMock()
    adapter.prompt_point.return_value = {"success": True, "point": [1.0, 2.0, 0.0]}
    result = await call_tool(adapter, {"input": "point|Door", "timeout": 30})
    assert result == {"action": "point", "success": True, "point": [1.0, 2.0, 0.0]}
    adapter.prompt_point.assert_called_once_with("Door: ", None, 30)

    with pytest.raises(ToolError):
        await call_tool(adapter, {"input": "point|Door", "timeout": 5})


@pytest.mark.asyncio
async def test_server_offers_the_tool():
    from multicad_mcp.server import mcp

    assert "prompt_user" in [tool.name for tool in await mcp.list_tools()]
