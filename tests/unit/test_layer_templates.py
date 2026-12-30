"""Sets of layers created with a single operation."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter
from multicad_mcp.core import LineWeight
from multicad_mcp.mcp_tools.constants import COLOR_MAP
from multicad_mcp.mcp_tools.layer_templates import (
    LAYER_TEMPLATE_ALIASES,
    LAYER_TEMPLATES,
)
from multicad_mcp.mcp_tools.tools.layers import register_layer_tools


def run(adapter, operation):
    mcp = MagicMock()
    register_layer_tools(mcp)
    tool = mcp.tool.return_value.call_args.args[0]
    with patch(
        "multicad_mcp.adapters.adapter_manager.get_adapter", return_value=adapter
    ):
        return json.loads(tool(operation))["results"][0]


@pytest.mark.parametrize("name", LAYER_TEMPLATES)
def test_templates_only_have_values_that_a_cad_accepts(name):
    layers = LAYER_TEMPLATES[name]
    assert len({layer.name for layer in layers}) == len(layers)
    for layer in layers:
        assert layer.color in COLOR_MAP and LineWeight.is_valid(layer.lineweight)


def test_aliases_exist():
    assert set(LAYER_TEMPLATE_ALIASES.values()) <= set(LAYER_TEMPLATES)


def test_existing_layers_do_not_change():
    adapter = EzdxfAdapter()
    adapter.create_layer("a-door", "magenta", 70)
    result = run(adapter, "template|AIA")
    assert result["success"] and result["existing"] == ["A-DOOR"]
    assert len(result["created"]) == 6 and "A-GLAZ" in result["layers"]
    layers = adapter._dxf.layers
    assert (layers.get("A-DOOR").color, layers.get("A-DOOR").dxf.lineweight) == (6, 70)
    wall = layers.get("A-WALL-FULL")
    assert (wall.color, wall.dxf.lineweight) == (1, 50)
    assert run(adapter, "plantilla|us")["created"] == []


def test_unknown_template():
    result = run(EzdxfAdapter(), "template|xyz")
    assert not result["success"] and "aeco, aia, mep" in result["error"]
    assert "requires fields: name" in run(EzdxfAdapter(), "template")["error"]


def test_cad_reports_the_layers_that_fail_and_closes_the_undo_step():
    document = MagicMock()
    document.Layers.__iter__.side_effect = lambda: iter([SimpleNamespace(Name="0")])
    document.Layers.Add.side_effect = [
        MagicMock(),
        RuntimeError("no"),
        *[MagicMock()] * 2,
    ]
    adapter = AutoCADAdapter("autocad")
    adapter._get_document = MagicMock(return_value=document)
    result = run(adapter, "template|mep")
    assert not result["success"] and result["failed"] == ["P-PLUM-PIPE"]
    assert len(result["created"]) == 3
    document.EndUndoMark.assert_called_once()
