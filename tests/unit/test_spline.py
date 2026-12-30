"""draw_spline must call COM AddSpline(points, start_tangent, end_tangent)."""

from unittest.mock import MagicMock

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import InvalidParameterError

POINTS = [(0, 0), (10, 10), (20, 0)]


@pytest.fixture
def adapter():
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock()
    adapter._finalize_entity = MagicMock(return_value="A1")
    return adapter


def _add_spline_args(adapter):
    add_spline = adapter._get_document.return_value.ModelSpace.AddSpline
    add_spline.assert_called_once()
    return [list(variant.value) for variant in add_spline.call_args.args]


def test_open_spline_uses_natural_ends(adapter):
    assert adapter.draw_spline(POINTS) == "A1"

    assert _add_spline_args(adapter) == [
        [0, 0, 0, 10, 10, 0, 20, 0, 0],
        [0, 0, 0],
        [0, 0, 0],
    ]


@pytest.mark.parametrize("points", [POINTS, [*POINTS, POINTS[0]]])
def test_closed_spline_ends_at_start_with_matching_tangents(adapter, points):
    adapter.draw_spline(points, closed=True)

    # Tangent at the seam: from the last distinct point to the second one
    assert _add_spline_args(adapter) == [
        [0, 0, 0, 10, 10, 0, 20, 0, 0, 0, 0, 0],
        [-10, 10, 0],
        [-10, 10, 0],
    ]


def test_closed_spline_needs_three_distinct_points(adapter):
    with pytest.raises(InvalidParameterError):
        adapter.draw_spline([(0, 0), (10, 10), (0, 0)], closed=True)


def test_only_cubic_splines_are_supported(adapter):
    with pytest.raises(InvalidParameterError):
        adapter.draw_spline(POINTS, degree=2)
