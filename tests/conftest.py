"""Shared set-up: the tests use neither a real CAD nor the settings of the user."""

import json
import os
import tempfile
from unittest.mock import patch

import pytest
import pywintypes

# Before anything reads the settings. The servers that a test starts get it too
_folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["MULTICAD_DIR"] = _folder.name
_settings = {"output": {"directory": os.path.join(_folder.name, "output")}}
with open(os.path.join(_folder.name, "config.json"), "w", encoding="utf-8") as _file:
    json.dump(_settings, _file)


@pytest.fixture(autouse=True)
def no_real_cad():
    """Hide any CAD open on this computer, so that no test can use or launch it."""
    not_running = pywintypes.com_error(-2147221021, "Operation unavailable", None, None)
    with (
        patch("win32com.client.GetActiveObject", side_effect=not_running),
        patch("win32com.client.Dispatch", side_effect=not_running),
        patch("multicad_mcp.adapters.adapter_manager.is_installed", return_value=True),
    ):
        yield
