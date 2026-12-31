"""The dashboard shows whether a CAD is connected, without connecting by itself."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from multicad_mcp.adapters import adapter_manager
from multicad_mcp.core import CADBusyError, CADConnectionError, CADOperationError
from multicad_mcp.mcp_tools.tools.session import _disconnect
from multicad_mcp.web.api import _cache, api_app


@pytest.fixture
def cad(monkeypatch):
    """A CAD that is open, connected and shown in the dashboard."""
    adapter = MagicMock(
        cad_type="autocad", document=SimpleNamespace(Name="plan.dwg", FullName="")
    )
    adapter.connect.return_value = True
    adapter.reading_copy.return_value = adapter
    adapter.get_open_drawings.return_value = ["plan.dwg"]
    adapter.get_entity_counts.return_value = {"Line": 2}
    adapter.get_layers_info.return_value = adapter.list_blocks.return_value = []
    adapter.get_block_counts.return_value = {}
    registry = adapter_manager.AdapterRegistry.get_instance()
    monkeypatch.setattr(registry, "_adapter", adapter)
    monkeypatch.setattr(registry, "_cad_type", "autocad")
    monkeypatch.setattr(registry, "_chosen", None)
    assert refresh() == {"connected": True, "drawing": "plan.dwg", "entities": 2}
    yield adapter
    _cache.update(connected=False)


def refresh(**parameters):
    client = TestClient(api_app, base_url="http://127.0.0.1")
    client.post("/api/cad/refresh", params=parameters)
    return shown()


def shown():
    client = TestClient(api_app, base_url="http://127.0.0.1")
    status = client.get("/api/cad/status").json()["status"]
    return {
        "connected": status["connected"],
        "drawing": status["current_drawing"],
        "entities": status["total_entities"],
    }


NOTHING = {"connected": False, "drawing": "None", "entities": 0}


def test_disconnect_does_not_connect_again(cad):
    assert _disconnect({})["success"]
    cad.disconnect.assert_called_once()
    assert shown() == NOTHING
    assert refresh(reconnect=False) == NOTHING
    assert adapter_manager.get_active_cad_type() == "None"


def test_a_closed_cad_is_not_shown_as_connected(cad):
    cad.is_connected.return_value = False
    cad.connect.side_effect = CADConnectionError("autocad", "closed")
    assert refresh(reconnect=False) == NOTHING


def test_a_busy_cad_keeps_the_last_data(cad):
    cad.is_connected.return_value = False
    cad.connect.side_effect = CADBusyError("connect to autocad")
    assert refresh()["drawing"] == "plan.dwg"


def choose(name):
    client = TestClient(api_app, base_url="http://127.0.0.1")
    return client.post("/api/cad/choose", json={"cad": name}).json()


def test_the_page_lists_the_cads_of_the_computer(monkeypatch):
    options = [{"cad": "autocad", "state": "open"}]
    monkeypatch.setattr(adapter_manager, "cad_options", lambda: options)
    client = TestClient(api_app, base_url="http://127.0.0.1")
    assert client.get("/api/cad/options").json()["options"] == options


def test_the_page_changes_the_cad_of_the_assistant(cad):
    assert choose("dxf") == {"success": True}
    assert shown()["connected"]
    assert adapter_manager.get_active_cad_type() == "dxf"


def test_a_cad_that_cannot_be_used_keeps_the_previous_one(cad):
    result = choose("paint")
    assert not result["success"] and "unknown CAD" in result["error"]
    assert adapter_manager.get_active_cad_type() == "autocad"
    assert shown()["drawing"] == "plan.dwg"


def test_the_page_reads_one_copy_until_a_tool_is_used(cad):
    copy = MagicMock()
    copy.get_entity_counts.return_value = {"Line": 5}
    copy.get_layers_info.return_value = copy.list_blocks.return_value = []
    copy.get_plan.return_value = {"name": "plan.dwg"}
    cad.reading_copy = MagicMock(return_value=copy)
    client = TestClient(api_app, base_url="http://127.0.0.1")
    assert refresh()["entities"] == 5
    for _ in range(2):
        assert client.get("/api/cad/plan").json()["plan"] == {"name": "plan.dwg"}
    refresh(reconnect=False)  # What the page does alone
    cad.reading_copy.assert_called_once()
    copy.get_plan.assert_called_once()
    with adapter_manager.cad_call():
        pass
    client.get("/api/cad/plan")
    assert cad.reading_copy.call_count == copy.get_plan.call_count == 2
    refresh()  # The user may have changed the drawing by hand
    client.get("/api/cad/plan")
    assert cad.reading_copy.call_count == copy.get_plan.call_count == 3


def test_without_a_copy_the_cad_is_asked(cad):
    cad.reading_copy.side_effect = CADOperationError("read", "no copy")
    assert refresh() == {"connected": True, "drawing": "plan.dwg", "entities": 2}
