"""
pytest configuration for multiCAD-MCP tests.

Adds src directory to sys.path to enable proper imports for testing.
This allows tests to use absolute imports like "from core import ..."
which work when the server is running.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import pywintypes

# Add src directory to path
src_path = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(src_path))


@pytest.fixture(autouse=True)
def no_real_cad():
    """Hide any CAD open on this computer, so that no test can use or launch it."""
    not_running = pywintypes.com_error(-2147221021, "Operation unavailable", None, None)
    with (
        patch("win32com.client.GetActiveObject", side_effect=not_running),
        patch("win32com.client.Dispatch", side_effect=not_running),
    ):
        yield
