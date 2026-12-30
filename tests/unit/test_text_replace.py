"""Find and replace: MTEXT formatting, block attributes, errors and shorthand."""

import json
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastmcp import Client, FastMCP

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.core import CADOperationError
from multicad_mcp.core.text_replace import change_text, visible_text
from multicad_mcp.mcp_tools.shorthand import parse_entity_ops_input
from multicad_mcp.mcp_tools.tools.entities import register_entity_tools


class FakeText:
    """A text entity. ``locked`` makes writes fail, like a locked layer."""

    HasAttributes = False
    MTextAttribute = False

    def __init__(
        self, handle, text, name="AcDbText", layer="0", locked=False, field=False
    ):
        self.Handle, self.ObjectName, self.Layer = handle, name, layer
        self.HasExtensionDictionary = field
        self.TagString = "NAME"
        self._text, self._locked = text, locked

    @property
    def TextString(self):
        return self._text

    @TextString.setter
    def TextString(self, value):
        if self._locked:
            raise RuntimeError("On locked layer")
        self._text = value

    def GetExtensionDictionary(self):
        return MagicMock()


class FakeBlock:
    ObjectName = "AcDbBlockReference"
    HasAttributes = True

    def __init__(self, handle, *attributes, layer="0"):
        self.Handle, self.Layer, self._attributes = handle, layer, attributes

    def GetAttributes(self):
        return self._attributes


@pytest.fixture
def cad():
    """Return a function that builds an adapter over the given entities."""

    def build(*entities, locked_layer=None):
        adapter = AutoCADAdapter("autocad")
        document = MagicMock()
        document.SelectionSets.Add.return_value.__iter__.side_effect = lambda: iter(
            entities
        )
        document.Layers = [SimpleNamespace(Name="0", Lock=False, Freeze=False)]
        if locked_layer:
            document.Layers.append(
                SimpleNamespace(Name=locked_layer, Lock=True, Freeze=False)
            )
        document.Layouts = [SimpleNamespace(Block=entities)]
        adapter._get_document = MagicMock(return_value=document)
        adapter.refresh_view = MagicMock()
        return adapter, document

    with patch("win32com.client.dynamic.Dispatch", side_effect=lambda entity: entity):
        yield build


def change(raw, find, new, is_mtext=True, regex=False):
    pattern = re.compile(find if regex else re.escape(find), re.IGNORECASE)
    return change_text(raw, pattern, new, is_mtext, regex)


@pytest.mark.parametrize(
    "raw, visible",
    [
        (r"{\fArial|b1|i0;Hall} main\PFloor", "Hall main\nFloor"),
        (r"\H2.5x;big\H1x; \C1;red\~10", "big red 10"),
        (r"\{x\} C:\\tmp", r"{x} C:\tmp"),
        (r"\U+00F1 \Lunder\l", "ñ under"),
        (r"\S1/2; cm", "\ufffc cm"),
    ],
)
def test_visible_text_of_mtext(raw, visible):
    assert visible_text(raw, True) == visible


@pytest.mark.parametrize(
    "raw, find, new, expected",
    [
        (r"{\fArial|b1;Hall} P", "hall", "Lobby", r"{\fArial|b1;Lobby} P"),
        (r"a\PP1", "P", "X", r"a\PX1"),
        (r"C:\\tmp", "tmp", r"a\b{c}", r"C:\\a\\b\{c\}"),
        ("Hall", "Hall", "two\nlines", r"two\Plines"),
    ],
)
def test_mtext_formatting_is_kept(raw, find, new, expected):
    assert change(raw, find, new).raw == expected


def test_formatting_codes_are_not_matches():
    assert change(r"{\fArial|b1;Hall}", "Arial", "X").matches == 0


def test_match_across_formatting_is_left_as_it_was():
    raw = r"H{\C1;all} and Hall"
    result = change(raw, "Hall", "Lobby")
    assert result.raw == r"H{\C1;all} and Lobby"
    assert (result.matches, result.split_matches) == (2, 1)


def test_stacked_fraction_is_not_replaced():
    result = change(r"a \S1/2; b", "a.*b", "x", regex=True)
    assert (result.raw, result.split_matches) == (r"a \S1/2; b", 1)


def test_literal_replacement_with_backslashes():
    assert change("path", "path", r"C:\1\new", is_mtext=False).raw == r"C:\1\new"


def test_regex_groups_and_empty_matches():
    assert change("P-01", r"P-(\d+)", r"T\1", False, True).raw == "T01"
    assert change("abc", "x*", "-", False, True).matches == 0


def test_replaces_every_kind_of_text_and_groups_the_undo(cad):
    text, mtext = FakeText("A", "Hall 1"), FakeText("B", r"{\C1;Hall}", "AcDbMText")
    attribute = FakeText("C1", "hall", "AcDbAttribute")
    adapter, document = cad(text, mtext, FakeBlock("C", attribute), FakeText("D", "x"))

    result = adapter.replace_text_entities("Hall", "Lobby")

    assert (text.TextString, mtext.TextString) == ("Lobby 1", r"{\C1;Lobby}")
    assert attribute.TextString == "Lobby"
    assert [m["handle"] for m in result["matches"]] == ["A", "B", "C"]
    assert result["matches"][2]["tag"] == "NAME"
    assert result["skipped"] == []
    document.StartUndoMark.assert_called_once()
    document.EndUndoMark.assert_called_once()
    adapter.refresh_view.assert_called_once()


def test_find_changes_nothing(cad):
    text = FakeText("A", "Hall")
    adapter, document = cad(text)
    assert adapter.find_text_entities("hall")["matches"][0]["text"] == "Hall"
    assert adapter.find_text_entities("hall", case_sensitive=True)["matches"] == []
    assert text.TextString == "Hall"
    document.StartUndoMark.assert_not_called()


def test_layer_filter_ignores_case(cad):
    kept = FakeText("B", "Hall", layer="NOTES")
    adapter, _ = cad(FakeText("A", "Hall", layer="A-Text"), kept)
    result = adapter.replace_text_entities("Hall", "Lobby", layer="a-text")
    assert [m["handle"] for m in result["matches"]] == ["A"]
    assert kept.TextString == "Hall"


def test_a_failing_text_does_not_stop_the_rest(cad):
    last = FakeText("C", "Hall")
    field = FakeText("B", "Hall", field=True)
    adapter, _ = cad(FakeText("A", "Hall", locked=True), field, last)
    result = adapter.replace_text_entities("Hall", "Lobby")
    assert last.TextString == "Lobby"
    assert field.TextString == "Hall"
    assert [(s["handle"], s["reason"]) for s in result["skipped"]] == [
        ("A", "On locked layer"),
        ("B", "it contains a field"),
    ]


def test_locked_layer_is_searched_but_not_changed(cad):
    """The selection leaves these texts out, and BricsCAD lets COM change them."""
    text = FakeText("A", "Hall", layer="Walls")
    adapter, document = cad(text, locked_layer="WALLS")
    assert len(adapter.find_text_entities("Hall")["matches"]) == 1

    result = adapter.replace_text_entities("Hall", "Lobby")
    assert text.TextString == "Hall"
    assert result["skipped"][0]["reason"] == "its layer is locked"
    document.SelectionSets.Add.assert_not_called()


def test_unreadable_text_is_reported(cad):
    """ZWCAD can return entities without TextString (#22)."""
    entity = MagicMock(spec=["Handle", "Layer", "ObjectName"], Handle="A", Layer="0")
    entity.ObjectName = "AcDbText"
    adapter, _ = cad(entity)
    result = adapter.find_text_entities("Hall")
    assert result["matches"] == []
    assert "TextString" in result["skipped"][0]["reason"]


@pytest.mark.parametrize("find, new", [("(", "x"), ("a", r"\2")])
def test_invalid_regex_changes_nothing(cad, find, new):
    text = FakeText("A", "a")
    adapter, _ = cad(text)
    with pytest.raises(CADOperationError, match="invalid regular expression"):
        adapter.replace_text_entities(find, new, use_regex=True)
    assert text.TextString == "a"


def test_handles_limit_the_search(cad):
    adapter, document = cad()
    document.HandleToObject.return_value = FakeText("A", "Hall")
    assert len(adapter.find_text_entities("Hall", handles=["A"])["matches"]) == 1
    document.SelectionSets.Add.assert_not_called()

    document.HandleToObject.side_effect = RuntimeError("Unknown handle")
    with pytest.raises(CADOperationError, match="no entity with handle 'FF'"):
        adapter.find_text_entities("Hall", handles=["FF"])


def test_shorthand():
    (spec,) = parse_entity_ops_input("replace_text|Old|New|A-TEXT|false|yes")
    assert spec == {
        "action": "replace_text",
        "find": "Old",
        "replace": "New",
        "layer": "A-TEXT",
        "case_sensitive": False,
        "regex": True,
    }
    (spec,) = parse_entity_ops_input("replace_text|Old|")
    assert spec["replace"] == ""
    (spec,) = parse_entity_ops_input("replace_text|Old")
    assert "replace" not in spec


async def call_tool(adapter, operations):
    mcp = FastMCP("test")
    register_entity_tools(mcp)
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        async with Client(mcp) as client:
            response = await client.call_tool(
                "manage_entities", {"operations": operations}
            )
    return json.loads(response.content[0].text)["results"]


@pytest.mark.asyncio
async def test_tool(cad):
    adapter, document = cad(
        FakeText("A", " Hall |"), FakeText("B", "Room", locked=True)
    )
    document.HandleToObject.return_value = FakeText("A", "Hall")
    results = await call_tool(
        adapter,
        [
            {"action": "find_text", "find": "Hall", "case_sensitive": "false"},
            {"action": "replace_text", "find": "Hall |", "replace": "x"},
            {"action": "replace_text", "find": "Room", "replace": "x"},
            {"action": "replace_text", "find": "Hall"},
            {"action": "find_text", "find": ""},
            {"action": "find_text", "find": "none"},
            {"action": "find_text", "find": "Hall", "handles": "A"},
        ],
    )
    assert [r["success"] for r in results] == [
        True,
        True,
        False,
        False,
        False,
        True,
        True,
    ]
    assert results[1]["replacements"][0]["new_text"] == " x"
    assert results[2]["skipped"][0]["reason"] == "On locked layer"
    assert "requires fields: replace" in results[3]["error"]
    assert results[5]["count"] == 0
