"""All the tools run their operations, and answer, in the same way."""

import asyncio
import base64
import io
import json
from unittest.mock import MagicMock, patch

import pytest
from fastmcp import Client, FastMCP
from PIL import Image

from multicad_mcp.core.models import DrawCircleRequest
from multicad_mcp.mcp_tools.operations import run_operations
from multicad_mcp.mcp_tools.tools import register_session_tools


def _fail(_spec):
    raise OSError("the CAD failed")


DISPATCH = {
    "hello": (lambda spec: {"success": True, "detail": spec["name"]}, ["name"]),
    "line": (lambda _spec: "A1", []),
    "circle": (lambda _spec: DrawCircleRequest(center="0,0", radius=-1), []),
    "fail": (_fail, []),
}


def run(*specs, **options):
    return json.loads(
        run_operations(json.dumps(specs), json.loads, DISPATCH, **options)
    )


@pytest.mark.parametrize(
    "spec, error",
    [
        ({"action": "bye"}, "Unknown action 'bye'. Supported: hello, line"),
        ({}, "Missing 'action' field"),
        ("hello", "Missing 'action' field"),
        ({"action": "hello"}, "'hello' requires fields: name"),
        ({"action": "hello", "name": None}, "'hello' requires fields: name"),
        ({"action": "circle"}, "Validation error: "),
        ({"action": "fail"}, "the CAD failed"),
    ],
)
def test_an_error_does_not_stop_the_others(spec, error):
    answer = run(spec, {"action": "HELLO", "name": "Peña"})
    assert (answer["total"], answer["succeeded"]) == (2, 1)
    failed, worked = answer["results"]
    assert (failed["index"], failed["success"]) == (0, False)
    assert error in failed["error"]
    assert worked == {"index": 1, "action": "hello", "success": True, "detail": "Peña"}


def test_what_is_called_during_and_after(tmp_path):
    progress, end = MagicMock(), MagicMock()
    options = dict(on_progress=progress, on_end=end, key="type", counter="created")
    answer = run({"type": "line"}, {"type": "fail"}, **options)
    assert answer["created"] == 1
    assert answer["results"][0]["handle"] == "A1"
    assert [call.args for call in progress.call_args_list] == [(1, 2), (2, 2)]
    end.assert_called_once()
    end.reset_mock()
    run({"type": "fail"}, **options)
    end.assert_not_called()


def test_text_that_cannot_be_read():
    answer = json.loads(run_operations("[", json.loads, DISPATCH))
    assert "Invalid input" in answer["error"]
    assert answer["results"] == []


@pytest.mark.parametrize("operation", ["screenshot", "export_view"])
def test_a_picture_is_an_image_and_not_text(tmp_path, operation):
    path = tmp_path / "view.png"
    Image.new("RGB", (4000, 2000)).save(path)
    adapter = MagicMock()
    adapter.get_screenshot.return_value = {"path": str(path)}
    adapter.export_view.return_value = {"path": str(path)}
    mcp = FastMCP("test")
    register_session_tools(mcp)

    async def call(operations):
        async with Client(mcp) as client:
            result = await client.call_tool(
                "manage_session", {"operations": operations}
            )
            return result.content

    with patch(
        "multicad_mcp.mcp_tools.tools.session.get_adapter", return_value=adapter
    ):
        text, image = asyncio.run(call(operation))
        only_text = asyncio.run(call("list_supported"))
    assert json.loads(text.text)["results"][0]["path"] == str(path)
    assert "data" not in json.loads(text.text)["results"][0]
    with Image.open(io.BytesIO(base64.b64decode(image.data))) as picture:
        assert picture.size == (1568, 784)
    assert len(only_text) == 1
