"""What is kept of the files that a drawing links, and how a plan is written."""

import os
import re

import ezdxf
import numpy as np
import pytest

from multicad_mcp.adapters.dxf import svg, traces
from multicad_mcp.adapters.dxf.trace import Trace
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import CADOperationError


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    """The other processes find it too."""
    monkeypatch.setenv("MULTICAD_DIR", str(tmp_path / "user"))
    monkeypatch.setattr(traces, "FOLDER", tmp_path / "user" / "cache")
    traces.forget()
    yield traces.FOLDER
    traces.forget()


@pytest.fixture
def path(tmp_path):
    return save(tmp_path / "topo.dxf", 100)


def save(path, length):
    drawing = ezdxf.new("R2018")
    drawing.modelspace().add_line((0, 0), (length, 0))
    drawing.saveas(path)
    return path


def width(path):
    trace = traces.read_traces([path])[path]
    assert isinstance(trace, Trace), trace
    return np.ptp(trace.vertices[:, 0])


def count_readings(monkeypatch):
    readings = []
    make = traces.make_trace
    monkeypatch.setattr(
        traces, "make_trace", lambda path: readings.append(path) or make(path)
    )
    return readings


def test_a_file_is_read_once(path, monkeypatch):
    readings = count_readings(monkeypatch)
    assert width(path) == width(path) == 100
    traces.forget()  # As when the server starts again
    assert width(path) == 100
    assert readings == [path]


def test_a_file_that_changes_is_read_again(path, monkeypatch):
    readings = count_readings(monkeypatch)
    assert width(path) == 100
    save(path, 3000)
    assert width(path) == 3000
    assert len(readings) == 2


@pytest.mark.parametrize("content", [b"", b"PK\x03\x04 cut", b"other thing"])
def test_what_is_damaged_is_read_again(path, folder, content):
    assert width(path) == 100
    traces.forget()
    (kept,) = folder.iterdir()
    kept.write_bytes(content)
    assert width(path) == 100


def test_the_oldest_ones_are_deleted(path, folder, tmp_path, monkeypatch):
    width(path)
    (first,) = folder.iterdir()
    os.utime(first, (1, 1))
    monkeypatch.setattr(traces, "_MAX_KEPT", first.stat().st_size * 1.5)
    width(save(tmp_path / "other.dxf", 5))
    assert len(list(folder.iterdir())) == 1 and not first.exists()


def test_a_full_disk_only_makes_it_slower(path, folder):
    folder.parent.mkdir()
    folder.write_text("It is not a folder")
    assert width(path) == 100


def test_other_processes_read_them(path, tmp_path, monkeypatch):
    monkeypatch.setattr(traces, "_SMALL", 1)
    readings = count_readings(monkeypatch)
    bad = tmp_path / "bad.dxf"
    bad.write_text("nothing")
    found = traces.read_traces([path, bad])
    assert isinstance(found[path], Trace)
    assert isinstance(found[bad], CADOperationError) and "bad.dxf" in str(found[bad])
    assert readings == []


def test_small_files_share_a_process(tmp_path, monkeypatch):
    monkeypatch.setattr(traces, "_SMALL", 100)
    paths = []
    for number, size in enumerate((30, 500, 60, 50, 20)):
        paths.append(tmp_path / f"{number}.dwg")
        paths[-1].write_bytes(b"x" * size)
    groups = [[int(p.stem) for p in group] for group in traces._group(paths)]
    assert groups == [[1], [2, 3], [0, 4]]


def test_the_processes_fit_in_the_memory(monkeypatch):
    assert (traces._free_memory() or 1) > 0
    for free, expected in ((None, 2), (0, 1), (4 << 30, 3), (1 << 40, 8)):
        monkeypatch.setattr(traces, "_MAX_PROCESSES", 8)
        monkeypatch.setattr(traces, "_free_memory", lambda free=free: free)
        assert traces._count_processes() == expected


# ----- How it is written -----


def written(points, commands):
    return svg.write_parts(
        np.array(points, float),
        np.array([0, len(points)]),
        np.array(commands, np.int8),
        np.array([0, len(commands)]),
    )[0]


def test_a_path_has_nothing_superfluous():
    line = written([(1, 2), (11, 2), (11, -9000), (11, -9000), (5, 0)], [1, 1, 1, 1])
    assert line == "M1 2l10 0 0-9002-6 9000"
    curve = written([(0, 0), (9, 9), (20, 0), (30, 5), (40, 0), (50, 0)], [2, 2, 1])
    assert curve == "M0 0q9 9 20 0 10 5 20 0l10 0"
    assert written([(4, 4)], []) == "M4 4l1 0"


def shapes(draw):
    adapter = EzdxfAdapter()
    draw(adapter._model)
    return adapter.get_plan()["shapes"]


def test_only_what_has_the_same_color_changes_its_order():
    def draw(model):
        for layer, color in (("A", 1), ("B", 1), ("A", 1), ("C", 3), ("A", 1)):
            look = {"layer": layer, "color": color}
            model.add_line((0, 0), (1000, 1000), look)

    found = [(shape["layer"], shape["color"]) for shape in shapes(draw)]
    red, green = "#ff0000", "#00ff00"
    assert found == [("A", red), ("B", red), ("C", green), ("A", red)]


def test_what_is_far_is_drawn_apart():
    def draw(model):
        for x in (0, 1, 999):
            model.add_line((x, 0), (x + 1, 1))

    (shape,) = shapes(draw)
    assert shape["boxes"] == [[0, 0, 2000, 1000], [999000, 0, 1000000, 1000]]
    assert [path.count("M") for path in shape["paths"]] == [2, 1]


def test_a_dense_hatch_is_lighter(monkeypatch):
    def draw(model):
        hatch = model.add_hatch()
        hatch.set_pattern_fill("ANSI31", scale=1)
        hatch.paths.add_polyline_path([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])

    def count():
        (shape,) = shapes(draw)
        return "".join(shape["paths"]).count("M")

    whole = count()
    monkeypatch.setattr(svg, "_MAX_LINES", 3)
    assert 10 < count() < whole / 2


def read_points(shape):
    """Return the points of the paths of a shape, in units of the page."""
    found = []
    for path, (left, top, detail) in zip(shape["paths"], shape["places"], strict=True):
        x = y = 0
        for order, text in re.findall(r"([Ml])([^Mlqc]*)", path):
            values = [int(value) for value in re.findall(r"-?\d+", text)]
            for a, b in zip(values[::2], values[1::2], strict=True):
                x, y = (a, b) if order == "M" else (x + a, y + b)
                found.append((left + x / detail, top + y / detail))
    return found


@pytest.mark.parametrize("kind", ["line", "dashed", "fill"])
def test_what_is_small_keeps_its_form_in_a_very_large_drawing(kind):
    side, x, y = 160_000, 90_000.123, 70_000.456
    corners = [(x, y), (x + 1.237, y), (x + 1.237, y + 0.731), (x + 0.313, y + 1.419)]

    def draw(model):
        model.add_line((0, 0), (side, side), {"layer": "LARGE"})
        look = {"layer": "SMALL", "color": 1}
        if kind == "fill":
            model.add_hatch(dxfattribs=look).paths.add_polyline_path(corners)
            return
        if kind == "dashed":
            model.doc.linetypes.add("DASHES", [0.2, 0.1, -0.1])
            look["linetype"] = "DASHES"
        model.add_lwpolyline(corners, close=True, dxfattribs=look)

    found = shapes(draw)
    small = next(shape for shape in found if shape["layer"] == "SMALL")
    real = [(a * side / 1e6, side - b * side / 1e6) for a, b in read_points(small)]
    for corner in corners[:1] if kind == "dashed" else corners:
        assert min(np.hypot(*np.subtract(point, corner)) for point in real) < 0.003
    large = next(shape for shape in found if shape["layer"] == "LARGE")
    assert read_points(large) == [(0, 1e6), (1e6, 0)]
    # A browser only keeps whole numbers below this one
    numbers = re.findall(r"\d+", "".join(large["paths"] + small["paths"]))
    assert max(map(int, numbers)) < 2**24
