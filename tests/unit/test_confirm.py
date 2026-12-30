"""The user confirms what has no undo, if the client can ask."""

import asyncio
import json
from unittest.mock import MagicMock

import pytest
from fastmcp import Client
from fastmcp.client.elicitation import ElicitResult

from multicad_mcp.adapters import adapter_manager
from multicad_mcp.server import mcp

CLOSE = "close|false"
MODES = pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])


@pytest.fixture
def cad(monkeypatch):
    adapter = MagicMock()
    adapter.delete_layer.return_value = True
    adapter.save_drawing.return_value = ""
    adapter.get_open_drawings.return_value = []
    registry = adapter_manager.AdapterRegistry.get_instance()
    monkeypatch.setattr(registry, "_adapter", adapter)
    monkeypatch.setattr(registry, "_chosen", adapter)
    return adapter


def call(tool, operations, mode="legacy", reply=None):
    """Return the answer of a tool, and what it asked to a user who replies that."""
    asked = []

    async def user(message, response_type, params, context):
        asked.append(message)
        # The rest can use the CAD while the user thinks
        assert adapter_manager.cad_lock.acquire(blocking=False)
        adapter_manager.cad_lock.release()
        return reply if isinstance(reply, ElicitResult) else response_type(value=reply)

    async def send():
        handler = None if reply is None else user
        async with Client(mcp, mode=mode, elicitation_handler=handler) as client:
            answer = await client.call_tool(tool, {"operations": operations})
            return json.loads(answer.content[0].text)

    return asyncio.run(send()), asked


@MODES
def test_a_yes_goes_ahead(cad, mode):
    answer, asked = call("manage_files", CLOSE, mode, reply=True)
    assert answer["succeeded"] == 1
    assert len(asked) == 1 and "lose its unsaved changes" in asked[0]
    cad.close_drawing.assert_called_once_with(save_changes=False)


@MODES
@pytest.mark.parametrize(
    "reply", [False, ElicitResult(action="decline"), ElicitResult(action="cancel")]
)
def test_anything_else_does_nothing_of_the_call(cad, mode, reply):
    answer, asked = call("manage_files", f"new\n{CLOSE}", mode, reply)
    assert not answer["success"] and "did not confirm" in answer["error"]
    assert len(asked) == 1
    cad.close_drawing.assert_not_called()
    cad.new_drawing.assert_not_called()


@MODES
def test_a_client_that_cannot_ask_works_as_before(cad, mode):
    answer, _ = call("manage_files", CLOSE, mode)
    assert answer["succeeded"] == 1


@pytest.mark.parametrize(
    "operations, words",
    [
        ("save|a.dwg|||true", ["replacing the file 'a.dwg'"]),
        ("save|C:/x/a.dwg|||true\nclose|false", ["'C:/x/a.dwg'", "unsaved changes"]),
        ('[{"action": "CLOSE", "save_changes": false}]', ["unsaved changes"]),
    ],
)
def test_what_has_to_be_confirmed(cad, operations, words):
    _, asked = call("manage_files", operations, reply=False)
    assert len(asked) == 1
    assert all(word in asked[0] for word in words)


@pytest.mark.parametrize(
    "tool, operations",
    [
        ("manage_entities", "delete|A1"),
        ("manage_layers", "delete|walls"),
        ("manage_files", "save|a.dwg\nclose|true\nclose"),
        ("manage_files", "["),
    ],
)
def test_the_rest_is_not_asked(cad, tool, operations):
    assert call(tool, operations, reply=False)[1] == []


def test_each_tool_says_what_it_can_do():
    async def hints():
        async with Client(mcp) as client:
            return {tool.name: tool.annotations for tool in await client.list_tools()}

    tools = asyncio.run(hints())
    assert {n for n, hint in tools.items() if hint.read_only_hint} == {"prompt_user"}
    assert {n for n, hint in tools.items() if hint.destructive_hint} == {
        "manage_entities",
        "manage_layers",
        "manage_blocks",
        "manage_layouts",
        "manage_files",
        "run_lisp",
    }
