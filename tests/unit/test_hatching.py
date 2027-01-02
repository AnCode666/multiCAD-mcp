"""The lines of the hatches of a plan, against the ones of ezdxf."""

import math

import ezdxf
import pytest
from ezdxf.render import hatching

from multicad_mcp.adapters.dxf import trace
from multicad_mcp.adapters.dxf.hatching import hatch_lines

SQUARE = [(0, 0), (100, 0), (100, 50), (0, 50)]
HOLE = [(20, 10), (40, 10), (40, 30), (20, 30)]
L_SHAPE = [(0, 0), (90, 0), (90, 20), (30, 20), (30, 80), (0, 80)]


@pytest.fixture
def model():
    return ezdxf.new("R2018").modelspace()


def add_hatch(model, *loops, pattern="ANSI31", scale=1.0, **options):
    hatch = model.add_hatch()
    hatch.set_pattern_fill(pattern, scale=scale, **options)
    for loop in loops:
        hatch.paths.add_polyline_path(loop)
    return hatch


def traced(model):
    """Return the length of the lines of the hatches, and how many there are."""
    result = trace.trace_layout(model.doc, model, False)
    ends = result.vertices[result.vertex[result.part[:-1][result.kind == trace.LINES]]]
    points = result.vertices.reshape(-1, 4)
    assert len(ends) == 1
    sizes = [math.dist(row[:2], row[2:]) for row in points.tolist()]
    return math.fsum(sizes), len(sizes)


@pytest.mark.parametrize("pattern", ["ANSI31", "ANSI33", "GRAVEL", "AR-CONC", "DOTS"])
@pytest.mark.parametrize("loops", [[SQUARE], [SQUARE, HOLE], [L_SHAPE]])
def test_the_lines_are_the_ones_of_ezdxf(model, pattern, loops):
    scale = {"AR-CONC": 0.3, "GRAVEL": 0.1}.get(pattern, 3)
    hatch = add_hatch(model, *loops, pattern=pattern, scale=scale)
    expected = list(hatching.hatch_entity(hatch))
    length, count = traced(model)
    # ezdxf moves its lines at random a little, so as not to touch the corners
    assert length == pytest.approx(
        sum((b - a).magnitude for a, b in expected), rel=0.02
    )
    assert count == pytest.approx(len(expected), rel=0.05, abs=3)


def test_a_round_hatch_that_is_seen_from_below(model):
    hatch = model.add_hatch(dxfattribs={"extrusion": (0, 0, -1)})
    hatch.set_pattern_fill("ANSI31", scale=1)
    hatch.paths.add_edge_path().add_arc((100, 0), 50)
    length, _ = traced(model)
    assert length == pytest.approx(math.pi * 50**2 / 3.175, rel=0.01)
    points = trace.trace_layout(model.doc, model, False).vertices
    assert points[:, 0].min() == pytest.approx(-150, abs=1)
    assert points[:, 0].max() == pytest.approx(-50, abs=1)


def test_lines_over_the_sides_are_only_inside(model):
    """Each side of the square is over a line of the pattern."""
    hatch = add_hatch(model, SQUARE, pattern="ANSI31")
    hatch.pattern.lines = hatch.pattern.lines[:1]
    (line,) = hatch.pattern.lines
    line.angle, line.base_point = 0, ezdxf.math.Vec2(0, 0)
    line.offset, line.dash_length_items = ezdxf.math.Vec2(0, 10), []
    length, count = traced(model)
    assert (length, count) == (500, 5)


def test_too_many_lines_are_a_filled_area(model, monkeypatch):
    monkeypatch.setattr("multicad_mcp.adapters.dxf.hatching._MAX_LINES", 10)
    add_hatch(model, SQUARE)
    result = trace.trace_layout(model.doc, model, False)
    assert result.kind.tolist() == [trace.FILL]


def test_a_boundary_that_is_not_closed_fills_nothing(model):
    hatch = add_hatch(model, SQUARE)
    far = hatch.paths.add_edge_path(flags=trace._NOT_CLOSED + 1)
    far.add_line((0, 0), (1000, 0))
    far.add_line((1000, 0), (1000, 1000))
    almost = hatch.paths.add_edge_path(flags=trace._NOT_CLOSED + 1)
    for start, end in zip(HOLE, [*HOLE[1:], (20, 10.5)]):
        almost.add_line(start, end)
    length, _ = traced(model)
    assert length == pytest.approx((100 * 50 - 20 * 20) / 3.175, rel=0.02)
    assert len(hatch.paths) == 3  # The drawing is as it was


def test_an_empty_pattern_has_no_lines(model):
    hatch = add_hatch(model, SQUARE)
    hatch.pattern.lines = []
    assert hatch_lines(hatch, []) is None


def test_an_arc_without_length_is_not_in_the_origin(model):
    """ezdxf puts it there, so the hatch and the plan would reach it."""
    corners = [(x + 5000, y + 5000) for x, y in SQUARE]
    hatch = model.add_hatch()
    hatch.set_pattern_fill("ANSI31", scale=1)
    path = hatch.paths.add_edge_path()
    path.add_arc(corners[0], 1, 20, 20.00000001)
    for start, end in zip(corners, [*corners[1:], corners[0]]):
        path.add_line(start, end)
    hatch.paths.add_edge_path().add_arc(corners[0], 1, 20, 20.00000001)
    length, _ = traced(model)
    assert length == pytest.approx(100 * 50 / 3.175, rel=0.02)
    assert trace.trace_layout(model.doc, model, False).vertices.min() > 4999
    hatch.set_solid_fill()
    assert trace.trace_layout(model.doc, model, False).vertices.min() > 4999
    assert len(path.edges) == 5
