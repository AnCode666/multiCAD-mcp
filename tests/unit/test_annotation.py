"""label and dimension_outline in manage_entities."""

import json
import math
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.outline_geometry import (
    flatten,
    in_outline,
    label_point,
    outer_sides,
)
from multicad_mcp.mcp_tools.tools.entities import register_entity_tools

SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]
L_SHAPE = [(0, 0), (10, 0), (10, 2), (2, 2), (2, 10), (0, 10)]
U_SHAPE = [(0, 0), (10, 0), (10, 8), (8, 8), (8, 2), (2, 2), (2, 8), (0, 8)]
THIN = [(0, 0), (100, 0), (100, 100), (99.5, 100), (99.5, 0.5), (0, 0.5)]


@pytest.mark.parametrize("vertices", [L_SHAPE, U_SHAPE, THIN, L_SHAPE[::-1]])
def test_label_is_inside_rooms_whose_centroid_is_not(vertices):
    (x, y), clearance = label_point(vertices)
    assert in_outline(x, y, vertices, [0] * len(vertices))
    assert clearance > 0.2


def test_label_is_centered_in_simple_rooms_also_far_from_the_origin():
    far = [(x + 440000, y + 4470000) for x, y in SQUARE]
    assert label_point(far)[0] == pytest.approx((440005, 4470005), abs=1e-6)
    corridor = [(0, 0), (60, 0), (60, 2), (0, 2)]
    assert label_point(corridor)[0] == pytest.approx((30, 1))
    assert label_point([(0, 0), (5, 0), (9, 0)]) is None


@pytest.mark.parametrize("bulge, area", [(1, 100 + 12.5 * math.pi), (-0.4, 85.6)])
def test_flatten_follows_the_arcs(bulge, area):
    points = flatten(SQUARE, [bulge, 0, 0, 0])
    ends = [*points[1:], points[0]]
    measured = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, ends)) / 2
    assert measured == pytest.approx(area, rel=0.01)


@pytest.mark.parametrize("vertices", [SQUARE, SQUARE[::-1], [*SQUARE, SQUARE[0]]])
def test_sides_have_the_outside_at_their_right(vertices):
    sides, arcs = outer_sides(vertices, [0] * len(vertices))
    assert (len(sides), arcs) == (4, 0)
    for (x1, y1), (x2, y2) in sides:
        x, y = (x1 + x2) / 2 + (y2 - y1) / 10, (y1 + y2) / 2 - (x2 - x1) / 10
        assert not in_outline(x, y, vertices, [0] * len(vertices))


def outline(handle, vertices, bulges=None, metadata=None, **extra):
    text = json.dumps(metadata) if metadata else None
    values = dict(
        ObjectName="AcDbPolyline",
        Closed=True,
        Normal=(0.0, 0.0, 1.0),
        Elevation=0.0,
        OwnerID=1,
        ObjectID=77,
        Coordinates=tuple(value for vertex in vertices for value in vertex),
        GetBulge=lambda index: (bulges or [0] * len(vertices))[index],
        GetXData=lambda _app: (None, ("MULTICAD_BIM", text) if text else None),
    )
    return SimpleNamespace(Handle=handle, **{**values, **extra})


@pytest.fixture
def cad():
    document = MagicMock()
    document.ModelSpace.ObjectID = 1
    document.ActiveLayer = SimpleNamespace(Name="0", Lock=False)
    document.Layers.Add.side_effect = lambda name: SimpleNamespace(
        Name=name, Lock=name == "LOCKED"
    )
    variables = {"INSUNITS": 4, "DIMTXT": 2.5, "DIMSCALE": 1.0}
    document.GetVariable.side_effect = variables.__getitem__
    created = []

    def add(*args):
        item = MagicMock(args=args, Handle=f"N{len(created)}")
        created.append(item)
        return item

    document.ModelSpace.AddMText.side_effect = add
    document.ModelSpace.AddDimAligned.side_effect = add
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock(return_value=document)
    mcp = MagicMock()
    register_entity_tools(mcp)
    tool = mcp.tool.return_value.call_args.args[0]

    def run(operation, *entities):
        document.HandleToObject.side_effect = {
            e.Handle: e for e in entities
        }.__getitem__
        with (
            patch(
                "multicad_mcp.adapters.adapter_manager.get_adapter",
                return_value=adapter,
            ),
            patch("win32com.client.VARIANT", lambda _kind, values: tuple(values)),
        ):
            return json.loads(tool(operation))["results"][0]

    return SimpleNamespace(
        run=run, created=created, document=document, variables=variables
    )


def test_label_writes_the_name_and_a_field_with_the_area(cad):
    room = outline("A1", SQUARE, metadata={"Nombre": "Sala {A}\\1 %<x"})
    result = cad.run("label|a1||NOTES", room, outline("B2", SQUARE))
    assert result["labels"] == {"A1": "N0"}
    label = cad.created[0]
    position, _width, text = label.args
    assert position == (5, 5, 0)
    assert text.startswith("Sala \\{A\\}\\\\1 %{}<x\\P%<\\AcObjProp")
    assert "ObjId 77>" in text and "%ct8[1e-06]" in text and text.endswith(" m²")
    assert (label.Height, label.AttachmentPoint, label.Layer) == (0.625, 5, "NOTES")


def test_label_without_units_or_name_has_only_the_area(cad):
    cad.variables["INSUNITS"] = 0
    circle = outline(
        "A1", [], ObjectName="AcDbCircle", Center=(4.0, 5.0, 2.0), Radius=3.0
    )
    assert cad.run("label|A1|0.5", circle)["height"] == 0.5
    position, _width, text = cad.created[0].args
    assert position == pytest.approx((4, 5, 2))
    assert text.startswith("%<") and text.endswith(">%")


def test_what_cannot_be_annotated_is_skipped_with_its_reason(cad):
    entities = [
        outline("A1", SQUARE, Closed=False),
        outline("A2", SQUARE, OwnerID=9),
        outline("A3", SQUARE, Normal=(0.0, 0.0, -1.0)),
        outline("A4", SQUARE, ObjectName="AcDbLine"),
        outline("A5", [(0, 0), (5, 0)]),
    ]
    for operation in ("label", "dimension_outline"):
        result = cad.run(f"{operation}|A1,A2,A3,A4,A5,FF", *entities)
        assert (result["success"], len(result["skipped"])) == (False, 6)
    assert not cad.created


def test_overall_dimensions_are_below_and_at_the_left(cad):
    result = cad.run("dimension_outline|A1", outline("A1", SQUARE[::-1]))
    assert result["dimensions"] == {"A1": ["N0", "N1"]}
    assert [d.args[2] for d in cad.created] == [(5, -7.5, 0), (-7.5, 5, 0)]
    # A Regen after the end of the undo group would be one more step in AutoCAD
    calls = [name for name, *_ in cad.document.method_calls]
    assert calls.index("Regen") < calls.index("EndUndoMark")


def test_dimensions_by_side_leave_out_the_arcs(cad):
    room = outline("A1", SQUARE, bulges=[1, 0, 0, 0])
    result = cad.run("dimension_outline|A1|sides|2|0.5|DIMS", room)
    assert result["arcs_not_dimensioned"] == {"A1": 1}
    assert [d.args[2] for d in cad.created] == [(12, 5, 0), (5, 12, 0), (-2, 5, 0)]
    assert {(d.ScaleFactor, d.Layer) for d in cad.created} == {(0.2, "DIMS")}


def test_an_error_leaves_no_half_dimensioned_outline(cad):
    first = MagicMock()
    cad.document.ModelSpace.AddDimAligned.side_effect = [first, RuntimeError("boom")]
    result = cad.run("dimension_outline|A1", outline("A1", SQUARE))
    assert "boom" in result["error"]
    first.Delete.assert_called_once()
    cad.document.EndUndoMark.assert_called_once()


@pytest.mark.parametrize(
    "operation, message",
    [
        ("label|A1|-2", "greater than 0"),
        ("label|A1|big", "greater than 0"),
        ("label|A1||LOCKED", "locked"),
        ("dimension_outline|A1|corners", "Unknown mode"),
        ("dimension_outline|A1|sides|nan", "greater than 0"),
    ],
)
def test_wrong_options_are_errors(cad, operation, message):
    result = cad.run(operation, outline("A1", SQUARE))
    assert message in result["error"]
    assert not cad.created
