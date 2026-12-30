"""The tools never change the wrong drawing, lose work or report a false success."""

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import win32con
import win32gui
from fastmcp import Client, FastMCP
from starlette.testclient import TestClient

from multicad_mcp.adapters import AutoCADAdapter, adapter_manager
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import CADOperationError, get_config
from multicad_mcp.mcp_tools.tools import (
    register_entity_tools,
    register_file_tools,
    register_session_tools,
)
from multicad_mcp.web.api import api_app

mcp = FastMCP("test")
register_entity_tools(mcp)
register_file_tools(mcp)
register_session_tools(mcp)


class FakeEntity:
    def __init__(self, document, handle, corner=(0.0, 0.0, 0.0)):
        self.document, self.Handle, self.corner = document, handle, corner
        self.moves = []
        self._layer, self.Color = "0", 256

    @property
    def Layer(self):
        return self._layer

    @Layer.setter
    def Layer(self, name):
        if name not in self.document.Layers.names:
            raise RuntimeError("Key not found")
        self._layer = name

    def Move(self, start, end):
        self.moves.append((start, end))

    def Delete(self):
        del self.document.entities[self.Handle]

    def GetBoundingBox(self):
        return self.corner, self.corner


class FakeLayers:
    def __init__(self):
        self.names = ["0"]

    def Add(self, name):
        if "*" in name:
            raise RuntimeError("Invalid name")
        self.names.append(name)

    def Item(self, name):
        if name not in self.names:
            raise RuntimeError("Key not found")


class FakeDocument:
    def __init__(self, app, name, path=""):
        self.app, self.Name, self.FullName = app, name, path
        self.Saved, self.closed, self.saves = True, None, []
        self.Layers, self.entities = FakeLayers(), {}
        self.ModelSpace = SimpleNamespace(AddLine=lambda *_: self.add())

    def add(self, corner=(0.0, 0.0, 0.0)):
        handle = f"{len(self.entities) + 1:X}"
        self.entities[handle] = FakeEntity(self, handle, corner)
        return self.entities[handle]

    def HandleToObject(self, handle):
        return self.entities[handle]

    def CopyObjects(self, items, _owner):
        target = self.app.ActiveDocument
        # As the real ones: the copies, and which original each one comes from
        return tuple(target.add(item.corner) for item in items), None

    def Activate(self):
        if not self.app.ignores_activate:
            self.app.ActiveDocument = self

    def Close(self, save):
        self.closed = save
        self.app.Documents.remove(self)
        self.app.ActiveDocument = self.app.Documents[-1]

    def Save(self):
        self.saves.append(self.FullName)

    def SaveAs(self, path, *_type):
        Path(path).write_bytes(b"new")
        self.saves.append(path)

    def StartUndoMark(self):
        pass

    def EndUndoMark(self):
        pass


class FakeDocuments(list):
    @property
    def Count(self):
        return len(self)


class FakeCad(AutoCADAdapter):
    application = document = None  # Without the storage for each thread

    def __init__(self, folder):
        super().__init__("autocad")
        app = SimpleNamespace(Visible=True, HWND=1, ignores_activate=False)
        app.Documents = FakeDocuments(FakeDocument(app, f"{n}.dwg") for n in "AB")
        app.ActiveDocument = app.Documents[0]
        self.application, self.folder = app, folder

    def refresh_view(self):
        return True

    def _to_variant_array(self, point):
        return tuple(point)

    def _objects_to_variant_array(self, objects):
        return objects

    def resolve_export_path(self, filename, folder_type="drawings"):
        return str(self.folder / filename)

    def is_connected(self):
        return True


@pytest.fixture
def cad(tmp_path, monkeypatch):
    adapter = FakeCad(tmp_path)
    registry = adapter_manager.AdapterRegistry.get_instance()
    monkeypatch.setattr(registry, "_adapter", adapter)
    monkeypatch.setattr(registry, "_cad_type", "autocad")
    monkeypatch.setattr(registry, "_chosen", None)
    return adapter


@pytest.fixture
def dxf(tmp_path, monkeypatch):
    adapter = EzdxfAdapter()
    adapter.connect()
    registry = adapter_manager.AdapterRegistry.get_instance()
    monkeypatch.setattr(registry, "_adapter", adapter)
    monkeypatch.setattr(registry, "_chosen", adapter)
    monkeypatch.setattr(get_config().output, "directory", str(tmp_path))
    return adapter


def call(tool, operation):
    async def send():
        async with Client(mcp) as client:
            answer = await client.call_tool(tool, {"operations": operation})
            return json.loads(answer.content[0].text)["results"][0]

    return asyncio.run(send())


def color_of(adapter, handle):
    if isinstance(adapter, EzdxfAdapter):
        return adapter.document.drawing.entitydb[handle].dxf.color
    return adapter.document.entities[handle].Color


# ---------- The right drawing ----------


def test_the_tools_follow_the_tab_that_the_user_opens(cad):
    first, second = cad.application.Documents
    line = first.add().Handle
    second.add()
    call("manage_entities", f"move|{line}|1|0")
    cad.application.ActiveDocument = second  # By hand, in the CAD
    call("manage_entities", f"move|{line}|1|0")
    assert [len(d.entities[line].moves) for d in (first, second)] == [1, 1]


def test_switch_fails_if_the_cad_stays_in_the_other_drawing(cad, monkeypatch):
    monkeypatch.setattr(win32gui, "IsIconic", lambda _window: False)
    cad.application.ignores_activate = True
    result = call("manage_files", "switch|B.dwg")
    assert not result["success"] and "B.dwg" in result["error"]
    assert call("manage_files", "switch|A.dwg")["success"]


def test_switch_works_with_the_window_minimised(cad, monkeypatch):
    """BricsCAD ignores Activate while its window is minimised."""
    app, shown = cad.application, []
    app.ignores_activate = True

    def show(_window, how):
        shown.append(how)
        app.ignores_activate = how != win32con.SW_SHOWNOACTIVATE

    monkeypatch.setattr(win32gui, "IsIconic", lambda _window: True)
    monkeypatch.setattr(win32gui, "ShowWindow", show)
    assert call("manage_files", "switch|B.dwg")["success"]
    assert app.ActiveDocument.Name == "B.dwg"
    assert shown[-1] == win32con.SW_SHOWMINNOACTIVE


def test_only_one_call_uses_the_cad_at_a_time(cad, monkeypatch):
    running, most = [], []

    def slow(*_arguments):
        running.append(threading.get_ident())
        most.append(len(running))
        time.sleep(0.05)
        running.pop()
        return []

    monkeypatch.setattr(cad, "select_by_layer", slow)

    async def send():
        async with Client(mcp) as client:
            operation = {"operations": "select|layer|0"}
            calls = [client.call_tool("manage_entities", operation) for _ in range(4)]
            await asyncio.gather(*calls)

    asyncio.run(send())
    assert most == [1, 1, 1, 1]


# ---------- Files ----------


def test_save_without_a_name_writes_the_same_file(cad):
    document = cad.application.ActiveDocument
    document.FullName = "C:/work/A.dwg"
    result = call("manage_files", "save")
    assert result["success"] and result["path"] == str(Path("C:/work/A.dwg"))
    assert document.saves == ["C:/work/A.dwg"]


def test_save_does_not_replace_another_file(cad, tmp_path):
    other = tmp_path / "plan.dwg"
    other.write_bytes(b"other project")
    result = call("manage_files", "save|plan.dwg")
    assert not result["success"] and "exists" in result["error"]
    assert other.read_bytes() == b"other project"
    assert call("manage_files", "save|plan.dwg|||true")["success"]
    assert other.read_bytes() == b"new"


def test_save_as_says_that_the_original_was_not_saved(cad):
    cad.application.ActiveDocument.FullName = "C:/work/A.dwg"
    detail = call("manage_files", "save|copy.dwg")["detail"]
    assert "A.dwg" in detail and "copy.dwg" in detail


def test_save_without_a_name_on_dxf_files(dxf):
    saved = call("manage_files", "save|plan")["path"]
    dxf.draw_line((0, 0), (1, 1))
    assert call("manage_files", "save")["path"] == saved
    assert "AcDbLine" in Path(saved).read_text(encoding="utf-8")


def test_close_does_not_lose_changes(cad):
    document = cad.application.ActiveDocument
    document.Saved = False
    result = call("manage_files", "close")
    assert not result["success"] and "close|false" in result["error"]
    assert document.closed is None
    assert "no file" in call("manage_files", "close|true")["error"]
    assert call("manage_files", "close|false")["success"]
    assert document.closed is False


def test_close_without_changes_needs_no_answer(cad):
    document = cad.application.ActiveDocument
    assert call("manage_files", "close")["success"]
    assert document.closed is False


def test_close_does_not_lose_changes_on_dxf_files(dxf):
    assert call("manage_files", "close")["success"]  # Blank
    dxf.draw_line((0, 0), (1, 1))
    assert "close|false" in call("manage_files", "close")["error"]
    assert call("manage_files", "close|false")["success"]


# ---------- Layers and colors ----------


def test_a_missing_layer_is_created(cad):
    handle = cad.draw_line((0, 0), (1, 1), "WALLS", "red")
    entity = cad.document.entities[handle]
    assert (entity.Layer, entity.Color) == ("WALLS", 1)


def test_nothing_is_drawn_if_the_layer_or_the_color_are_wrong(cad):
    for layer, color in (("*", "red"), ("0", "naranja"), ("0", 300)):
        with pytest.raises(CADOperationError):
            cad.draw_line((0, 0), (1, 1), layer, color)
    assert not cad.document.entities


@pytest.mark.parametrize("engine", ["cad", "dxf"])
def test_colors_by_name_and_number(engine, request):
    adapter = request.getfixturevalue(engine)
    handle = adapter.draw_line((0, 0), (1, 1))
    for color, index in (("30", 30), ("Light gray", 252)):
        assert call("manage_entities", f"set_color|{handle}|{color}")["success"]
        assert color_of(adapter, handle) == index
    result = call("manage_entities", f"set_color|{handle}|naranja")
    assert not result["success"] and "naranja" in result["error"]
    assert color_of(adapter, handle) == 252


# ---------- Changes to several entities ----------

CHANGES = [
    "move|{}|1|0",
    "rotate|{}|90",
    "scale|{}|2",
    "set_color|{}|red",
    "set_layer|{}|0",
    "set_color_bylayer|{}",
    "copy|{}",
    "delete|{}",
]


@pytest.mark.parametrize("operation", CHANGES)
def test_the_entities_that_fail_are_reported(dxf, operation):
    handle = dxf.draw_line((0, 0), (1, 1))
    result = call("manage_entities", operation.format(f"{handle},FFF1,FFF2"))
    assert result["success"] and result["count"] == 1
    assert sum(item["count"] for item in result["skipped"].values()) == 2
    result = call("manage_entities", operation.format("FFF1"))
    assert not result["success"] and result["error"]


def test_the_entities_that_fail_are_reported_with_a_cad(cad):
    handle = cad.application.ActiveDocument.add().Handle
    result = call("manage_entities", f"move|{handle},FFF1|1|0")
    assert result["count"] == 1
    assert result["skipped"]["there is no such entity"]["handles"] == ["FFF1"]


@pytest.fixture(autouse=True)
def plain_dispatch(monkeypatch):
    monkeypatch.setattr("win32com.client.Dispatch", lambda entity: entity)


def test_a_failed_paste_leaves_nothing(cad, monkeypatch):
    document = cad.application.ActiveDocument
    entity = document.add()
    call("manage_entities", f"copy|{entity.Handle}")

    def move(*_):
        raise RuntimeError("no license")

    monkeypatch.setattr(FakeEntity, "Move", move)
    result = call("manage_entities", "paste|1,1")
    assert "no license" in result["error"]
    assert list(document.entities) == [entity.Handle]


def test_copy_and_paste_between_drawings_without_commands(cad):
    first, second = cad.application.Documents
    handle = first.add((5.0, 5.0, 0.0)).Handle
    assert not call("manage_entities", "paste|0,0")["success"]
    call("manage_entities", f"copy|{handle}")
    call("manage_files", "switch|B.dwg")
    result = call("manage_entities", "paste|100,200")
    assert result["success"] and result["count"] == 1
    pasted = second.entities[result["handles"][0]]
    assert pasted.moves == [((5.0, 5.0, 0.0), (100.0, 200.0, 0.0))]


# ---------- Dashboard ----------


@pytest.mark.parametrize(
    "host, origin, status",
    [
        ("127.0.0.1:8888", None, 200),
        ("localhost:8888", "http://localhost:8888", 200),
        ("[::1]:8888", None, 200),
        ("evil.example", None, 403),
        ("127.0.0.1:8888", "http://evil.example", 403),
        ("127.0.0.1:8888", "null", 403),
    ],
)
def test_the_dashboard_only_answers_to_itself(host, origin, status):
    headers = {"host": host, **({"origin": origin} if origin else {})}
    client = TestClient(api_app)
    assert client.get("/api/health", headers=headers).status_code == status


def test_the_dashboard_on_the_network_only_checks_the_origin(monkeypatch):
    monkeypatch.setattr(get_config().dashboard, "host", "0.0.0.0")
    client = TestClient(api_app, base_url="http://pc.local:8888")
    assert client.get("/api/health").status_code == 200
    headers = {"origin": "http://evil.example"}
    assert client.get("/api/health", headers=headers).status_code == 403


def test_the_dashboard_waits_for_its_turn(monkeypatch):
    refreshed = MagicMock()
    monkeypatch.setattr("multicad_mcp.web.api.refresh_dashboard_cache", refreshed)
    client = TestClient(api_app, base_url="http://127.0.0.1")
    with adapter_manager.cad_lock:
        call_ = threading.Thread(target=client.post, args=("/api/cad/refresh",))
        call_.start()
        time.sleep(0.2)
        refreshed.assert_not_called()
    call_.join(5)
    refreshed.assert_called_once()


@pytest.mark.parametrize("operation", ["undo", "zoom_extents"])
def test_the_session_waits_for_its_turn(cad, monkeypatch, operation):
    done = MagicMock(return_value=True)
    monkeypatch.setattr(FakeCad, operation, lambda *_, **__: done())
    with adapter_manager.cad_lock:
        call_ = threading.Thread(target=call, args=("manage_session", operation))
        call_.start()
        time.sleep(0.3)
        done.assert_not_called()
    call_.join(5)
    done.assert_called_once()


def test_the_session_uses_the_active_drawing(cad, monkeypatch):
    monkeypatch.setattr(FakeCad, "zoom_extents", lambda self: self.document.Name)
    cad.document = cad.application.Documents[0]
    cad.application.ActiveDocument = cad.application.Documents[1]
    assert call("manage_session", "zoom_extents")["success"] == "B.dwg"


@pytest.mark.parametrize(
    "tool, operation",
    [
        ("manage_files", "new"),
        ("manage_session", "zoom_extents"),
        ("manage_files", "?"),
    ],
)
def test_the_dashboard_knows_that_something_may_have_changed(dxf, tool, operation):
    client = TestClient(api_app, base_url="http://127.0.0.1")

    def calls():
        return client.get("/api/cad/status").json()["status"]["calls"]

    before = calls()
    assert calls() == before
    call(tool, operation)
    assert calls() == before + 1


def test_the_browser_asks_for_the_new_version_of_the_page():
    client = TestClient(api_app, base_url="http://127.0.0.1")
    first = client.get("/static/script.js")
    assert first.headers["cache-control"] == "no-cache"
    headers = {"if-none-match": first.headers["etag"]}
    assert client.get("/static/script.js", headers=headers).status_code == 304
