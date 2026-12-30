"""Tools must not block the server, and must report progress and real save paths."""

import asyncio
import json
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastmcp import Client

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import get_config
from multicad_mcp.server import mcp

GET_ADAPTER = "multicad_mcp.adapters.adapter_manager.get_adapter"


@pytest.fixture
def output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_config().output, "directory", str(tmp_path / "exports"))
    monkeypatch.setattr(get_config().output, "allow_arbitrary_paths", False)
    return tmp_path / "exports"


def _call(tool, adapter, arguments, on_progress=None):
    async def run():
        async with Client(mcp, progress_handler=on_progress) as client:
            return await client.call_tool(tool, arguments)

    with patch(GET_ADAPTER, return_value=adapter):
        return json.loads(asyncio.run(run()).content[0].text)


def test_export_reports_progress_without_blocking_the_server():
    first_progress = threading.Event()
    seen = []

    async def on_progress(progress, total, message):
        seen.append((progress, total))
        first_progress.set()

    def extract(only_selected, limit, offset, progress_callback):
        progress_callback(1, 2)
        # Only set if the event loop keeps running during the extraction
        assert first_progress.wait(5), "progress did not arrive during the export"
        progress_callback(2, 2)
        return [{"Handle": "1"}]

    adapter = MagicMock()
    adapter.extract_drawing_data.side_effect = extract

    result = _call("export_data", adapter, {"format": "json"}, on_progress)

    assert result["success"], result
    assert seen == [(1.0, 2.0), (2.0, 2.0)]


def test_draw_reports_progress_without_blocking_the_server():
    first_progress = threading.Event()
    seen = []

    async def on_progress(progress, total, message):
        seen.append((progress, total))
        first_progress.set()

    adapter = MagicMock()
    adapter.draw_line.return_value = "A1"

    def draw_circle(*args, **kwargs):
        assert first_progress.wait(5), "progress did not arrive during the drawing"
        return "A2"

    adapter.draw_circle.side_effect = draw_circle

    result = _call(
        "draw_entities",
        adapter,
        {"entities": "line|0,0|1,1\ncircle|0,0|2"},
        on_progress,
    )

    assert result["created"] == 2, result
    assert seen == [(1.0, 2.0), (2.0, 2.0)]


def _saving_adapter():
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock()
    adapter._get_document.return_value.Name = "Dibujo1.dwg"
    save_as = adapter._get_document.return_value.SaveAs
    save_as.side_effect = lambda path, *_: Path(path).write_bytes(b"AC1032")
    return adapter, save_as


@pytest.mark.parametrize("operation", ["save|plan.dwg", "save|plan"])
def test_save_reports_the_path_written(output_dir, operation):
    adapter, save_as = _saving_adapter()

    result = _call("manage_files", adapter, {"operations": operation})["results"][0]

    expected = str((output_dir / "drawings" / "plan.dwg").resolve())
    save_as.assert_called_once_with(expected)
    assert result["success"] and result["path"] == expected


def test_save_outside_output_directory_says_it_was_redirected(output_dir, tmp_path):
    adapter, save_as = _saving_adapter()
    requested = tmp_path / "elsewhere" / "plan.dwg"

    result = _call("manage_files", adapter, {"operations": f"save|{requested}"})
    result = result["results"][0]

    expected = str((output_dir / "drawings" / "plan.dwg").resolve())
    save_as.assert_called_once_with(expected)
    assert result["path"] == expected
    assert "allow_arbitrary_paths" in result["detail"]


def test_save_to_arbitrary_path_when_allowed(output_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(get_config().output, "allow_arbitrary_paths", True)
    adapter, save_as = _saving_adapter()
    requested = tmp_path / "plan.dwg"

    result = _call("manage_files", adapter, {"operations": f"save|{requested}"})
    result = result["results"][0]

    save_as.assert_called_once_with(str(requested))
    assert Path(result["path"]) == requested
    assert result["detail"].startswith("Drawing saved")


def test_failed_save_has_no_path(output_dir):
    adapter, save_as = _saving_adapter()
    save_as.side_effect = RuntimeError("COM error")

    result = _call("manage_files", adapter, {"operations": "save|plan.dwg"})
    result = result["results"][0]

    assert result["success"] is False
    assert "path" not in result


@pytest.mark.parametrize(
    "entities",
    [
        "circle|0,0|2",
        ["circle|0,0|2"],
        {"type": "circle", "center": "0,0", "radius": 2},
        [{"type": "circle", "center": "0,0", "radius": 2}],
    ],
)
def test_tools_accept_text_lists_and_objects(entities):
    adapter = MagicMock()
    adapter.draw_circle.return_value = "A1"

    result = _call("draw_entities", adapter, {"entities": entities})

    assert result["created"] == 1, result
