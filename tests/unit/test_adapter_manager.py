"""Which CAD is chosen when several are installed, running or busy."""

from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter
from multicad_mcp.adapters.adapter_manager import AdapterRegistry
from multicad_mcp.core import CADBusyError, CADConnectionError

CONNECTION = "multicad_mcp.adapters.mixins.connection_mixin"


@pytest.fixture
def detect():
    """Return a function that detects a CAD, given the state of each one.

    A CAD that is not in ``states`` is installed but not running.
    """

    def run(**states):
        launched = []

        def build(cad_type):
            def connect(only_if_running=False):
                state = states.get(cad_type, "installed")
                if isinstance(state, Exception):
                    raise state
                if state == "installed" and not only_if_running:
                    launched.append(cad_type)
                    return True
                return state == "running"

            return MagicMock(connect=connect)

        registry = AdapterRegistry()
        with patch("multicad_mcp.adapters.AutoCADAdapter", side_effect=build):
            registry.get_adapter()
        return registry.get_cad_type(), launched

    return run


def test_a_running_cad_is_preferred_to_launching_another(detect):
    assert detect(bricscad="running") == ("bricscad", [])


def test_a_cad_is_launched_if_none_is_running(detect):
    assert detect() == ("zwcad", ["zwcad"])


def test_a_busy_cad_is_not_replaced_by_another(detect):
    with pytest.raises(CADBusyError):
        detect(autocad=CADBusyError("connect to autocad"), bricscad="running")


def test_a_cad_that_fails_is_skipped(detect):
    broken = CADConnectionError("zwcad", "no license")
    assert detect(zwcad=broken, autocad="running") == ("autocad", [])


def test_connect_reports_a_busy_cad():
    """pywin32 can report a rejected call as a missing attribute."""
    application = MagicMock()
    type(application.Documents).Count = property(
        lambda _self: (_ for _ in ()).throw(AttributeError("Count"))
    )
    with (
        patch("win32com.client.GetActiveObject", return_value=application),
        patch(f"{CONNECTION}.busy_timeouts", side_effect=[0, 1]),
        pytest.raises(CADBusyError),
    ):
        AutoCADAdapter("autocad").connect()


def test_a_cad_too_busy_to_be_found_is_not_launched_again():
    with (
        patch("win32com.client.GetActiveObject", side_effect=AttributeError("x")),
        patch("win32com.client.Dispatch") as launch,
        patch(f"{CONNECTION}.busy_timeouts", side_effect=[0, 1, 1]),
        pytest.raises(CADBusyError),
    ):
        AutoCADAdapter("autocad").connect()
    launch.assert_not_called()


def test_a_cad_that_is_not_running_is_known_at_once():
    find = MagicMock(side_effect=OSError("not running"))
    with patch("win32com.client.GetActiveObject", find):
        assert AutoCADAdapter("autocad").connect(only_if_running=True) is False
    find.assert_called_once()


def test_unit_tests_do_not_reach_a_real_cad():
    assert AutoCADAdapter("autocad").connect(only_if_running=True) is False
