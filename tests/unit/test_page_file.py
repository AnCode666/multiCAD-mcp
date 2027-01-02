"""The page of the dashboard shows any file, apart from the CAD and the assistant."""

import io
import threading

import ezdxf
import pytest
from fastapi.testclient import TestClient

from multicad_mcp.adapters import adapter_manager
from multicad_mcp.adapters.dxf import dwg
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.web import api, page_file


def dxf(*layers):
    """Return the bytes of a drawing with a line in each layer."""
    drawing = ezdxf.new()
    for layer in layers:
        drawing.layers.add(layer)
        drawing.modelspace().add_line((0, 0), (10, 5), dxfattribs={"layer": layer})
    text = io.StringIO()
    drawing.write(text)
    return text.getvalue().encode()


@pytest.fixture
def page(monkeypatch):
    """The page without a CAD, and an error if something looks for one."""

    def no_cad():
        raise AssertionError("the file does not need the CAD")

    monkeypatch.setattr(api, "page_file", page_file.PageFile())
    monkeypatch.setattr(adapter_manager, "get_adapter", no_cad)
    api._cache.update(**api._NO_CAD)
    return TestClient(api.api_app, base_url="http://127.0.0.1")


def send(page, name, content):
    return page.post("/api/file", params={"name": name}, content=content).json()


def read(page, what, **params):
    return page.get(f"/api/cad/{what}", params={"source": "file", **params}).json()


def shown_file(page):
    return page.get("/api/cad/status").json()["status"]["file"]


def test_a_file_is_shown_without_a_cad(page):
    assert shown_file(page) is None
    assert send(page, "Planta baja.dxf", dxf("Muros", "Ejes")) == {"success": True}
    file = shown_file(page)
    assert (file["name"], file["total_entities"]) == ("Planta baja.dxf", 2)
    assert not page.get("/api/cad/status").json()["status"]["connected"]

    plan = read(page, "plan")["plan"]
    assert (plan["name"], plan["layers"]) == ("Planta baja.dxf", ["Ejes", "Muros"])
    assert read(page, "plan", layout="Layout1")["plan"]["layout"] == "Layout1"
    assert {"Muros", "Ejes"} <= {x["Name"] for x in read(page, "layers")["layers"]}
    assert read(page, "blocks")["success"]
    entities = read(page, "entities", type="Line")
    assert len(entities["entities"]) == entities["pagination"]["total"] == 2


def test_another_file_replaces_it(page):
    send(page, "a.dxf", dxf("A"))
    read(page, "plan")
    send(page, "b.dxf", dxf("B"))
    assert read(page, "plan")["plan"]["layers"] == ["B"]


@pytest.mark.parametrize(
    "name, content", [("b.dxf", b"no drawing"), ("b.dxf", b""), ("b.exe", b"MZ")]
)
def test_what_cannot_be_read_keeps_the_previous_one(page, name, content):
    send(page, "a.dxf", dxf("A"))
    result = send(page, name, content)
    assert not result["success"] and result["error"]
    assert shown_file(page)["name"] == "a.dxf"


def test_a_file_that_is_too_large_is_refused(page, monkeypatch):
    monkeypatch.setattr(page_file, "MAX_SIZE", 10)
    assert "MB" in send(page, "a.dxf", dxf("A"))["error"]
    assert shown_file(page) is None


def test_the_name_is_not_a_path(page):
    send(page, "..\\..\\a.dxf", dxf("A"))
    assert shown_file(page)["name"] == "a.dxf"


def test_without_a_file_there_is_nothing_to_read(page):
    for what in ("plan", "layers", "blocks", "entities"):
        assert not read(page, what)["success"]


def test_a_dwg_says_that_it_needs_the_converter(page, monkeypatch, tmp_path):
    monkeypatch.setattr(dwg, "CONVERTER", tmp_path / "none.exe")
    assert send(page, "a.dwg", b"AC1032")["needs_converter"]
    monkeypatch.setattr(dwg, "install", lambda: "1.0")
    assert page.post("/api/file/converter").json() == {"success": True}


def test_the_file_does_not_wait_for_the_cad(page):
    """A tool can use the CAD for minutes."""
    free, taken = threading.Event(), threading.Event()

    def use_the_cad():
        with adapter_manager.cad_lock:
            taken.set()
            free.wait(20)

    tool = threading.Thread(target=use_the_cad)
    tool.start()
    taken.wait(5)
    done = threading.Event()

    def use_the_page():
        send(page, "a.dxf", dxf("A"))
        read(page, "plan")
        done.set()

    threading.Thread(target=use_the_page, daemon=True).start()
    try:
        assert done.wait(10)
    finally:
        free.set()
        tool.join()


def test_the_excel_is_of_the_file(page, monkeypatch, tmp_path):
    send(page, "a.dxf", dxf("A"))
    monkeypatch.setattr(
        EzdxfAdapter,
        "resolve_export_path",
        lambda self, name, folder: str(tmp_path / name),
    )
    result = page.post("/api/cad/export", params={"source": "file"}).json()
    assert result["success"], result
    assert "a_data.xlsx" in result["detail"]


def test_another_page_cannot_send_a_file(page):
    headers = {"origin": "http://example.com"}
    answer = page.post("/api/file?name=a.dxf", content=dxf("A"), headers=headers)
    assert answer.status_code == 403


# ----- Chosen in a window of this computer, so its folder is known -----


@pytest.fixture
def here(page):
    """The page in the same computer as the server."""
    return TestClient(
        api.api_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    )


def choose(here, monkeypatch, path, **params):
    monkeypatch.setattr(api, "choose_file", lambda title: path)
    return here.post("/api/file/choose", params=params).json()


@pytest.fixture
def project(tmp_path):
    """Return what writes a drawing with a reference that has a red line."""

    def write(reference_path, flags=0):
        title_block = ezdxf.new("R2018")
        title_block.modelspace().add_line((0, 0), (9, 9), {"color": 1})
        for folder in ("bases", "planos"):
            (tmp_path / folder).mkdir(exist_ok=True)
        title_block.saveas(tmp_path / "bases" / "Cajetín.dxf")
        host = ezdxf.new("R2018")
        host.add_xref_def(str(reference_path), "Cajetín")
        host.blocks.get("Cajetín").block.dxf.flags |= flags
        host.modelspace().add_blockref("Cajetín", (0, 0))
        host.saveas(tmp_path / "planos" / "plano.dxf")
        return tmp_path / "planos" / "plano.dxf"

    return write


@pytest.mark.parametrize("kind", ["relative", "absolute", "same folder"])
def test_a_chosen_file_finds_its_references(here, monkeypatch, project, tmp_path, kind):
    paths = {
        "relative": r"..\bases\Cajetín.dxf",
        "absolute": tmp_path / "bases" / "Cajetín.dxf",
        "same folder": r"X:\de otro\Cajetín.dxf",
    }
    path = project(paths[kind])
    if kind == "same folder":
        (tmp_path / "bases" / "Cajetín.dxf").rename(path.parent / "Cajetín.dxf")
    before = path.read_bytes()
    assert choose(here, monkeypatch, path) == {"success": True, "name": "plano.dxf"}
    plan = read(here, "plan")["plan"]
    assert plan["missing"] == []
    assert "#ff0000" in {shape["color"] for shape in plan["shapes"]}
    assert str(tmp_path) not in str(plan)
    assert path.read_bytes() == before


def test_a_reference_that_is_nowhere(here, monkeypatch, project):
    choose(here, monkeypatch, project(r"..\otra\Nada.dxf"))
    assert read(here, "plan")["plan"]["missing"] == ["Nada.dxf"]


def test_nothing_is_chosen(here, monkeypatch):
    send(here, "a.dxf", dxf("A"))
    assert choose(here, monkeypatch, None)["cancelled"]
    assert shown_file(here)["name"] == "a.dxf"


def test_the_same_file_again_after_the_converter(here, monkeypatch, project):
    path = project(r"..\bases\Cajetín.dxf")
    choose(here, monkeypatch, path)
    path.write_bytes(dxf("NUEVA"))

    def no_window(title):
        raise AssertionError("it is already chosen")

    monkeypatch.setattr(api, "choose_file", no_window)
    assert here.post("/api/file/choose?again=true").json()["success"]
    assert read(here, "plan")["plan"]["layers"] == ["NUEVA"]


def test_a_chosen_file_that_cannot_be_read(here, monkeypatch, tmp_path):
    for name in ("no.dxf", "b.exe"):
        result = choose(here, monkeypatch, tmp_path / name)
        assert (result["success"], result["name"]) == (False, name)


def test_the_window_is_only_for_this_computer(page, here):
    assert page.post("/api/file/choose").status_code == 403
    status = [x.get("/api/cad/status").json()["status"] for x in (page, here)]
    assert [x["can_choose"] for x in status] == [False, True]
