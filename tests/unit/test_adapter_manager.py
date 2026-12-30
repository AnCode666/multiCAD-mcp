"""Which CAD is chosen when several are installed, running or busy."""

from unittest.mock import MagicMock, patch

import pytest

from multicad_mcp.adapters import AutoCADAdapter, adapter_manager
from multicad_mcp.adapters.adapter_manager import AdapterRegistry
from multicad_mcp.core import CADBusyError, CADConnectionError

CONNECTION = "multicad_mcp.adapters.mixins.connection_mixin"


@pytest.fixture
def computer():
    """Return a registry for a computer, and the programs that it opens.

    A CAD that is not in ``states`` is installed but not open.
    """
    with patch("multicad_mcp.adapters.AutoCADAdapter") as build:

        def start(**states):
            opened = []

            def adapter(name):
                def is_running():
                    state = states.get(name, "installed")
                    if isinstance(state, Exception):
                        raise state
                    return state == "open"

                def connect(only_if_running=False):
                    if not is_running():
                        if only_if_running or name == "zwcad":  # Without a license
                            return False
                        opened.append(name)
                        states[name] = "open"
                    return True

                return MagicMock(
                    cad_type=name,
                    is_running=is_running,
                    connect=connect,
                    is_connected=lambda: states.get(name) == "open",
                )

            build.side_effect = adapter
            return AdapterRegistry(), opened, states

        yield start


def test_the_cad_that_is_open_is_used(computer):
    registry, opened, _ = computer(bricscad="open")
    assert registry.get_adapter().cad_type == registry.get_cad_type() == "bricscad"
    assert not opened


@pytest.mark.parametrize(
    "states, reason",
    [({}, "no CAD is open"), ({"autocad": "open", "gcad": "open"}, "autocad, gcad")],
)
def test_in_doubt_it_proposes_the_options_and_opens_nothing(computer, states, reason):
    registry, opened, _ = computer(**states)
    with pytest.raises(CADConnectionError, match=reason) as error:
        registry.get_adapter()
    assert "connect|bricscad (installed)" in str(error.value)
    assert "connect|dxf (always available" in str(error.value)
    assert not opened


def test_a_busy_cad_is_not_replaced_by_another(computer):
    registry, *_ = computer(autocad=CADBusyError("connect"), bricscad="open")
    with pytest.raises(CADBusyError):
        registry.get_adapter()


def test_the_chosen_cad_is_opened_once_and_not_replaced(computer):
    registry, opened, states = computer(autocad="open")
    registry.choose("BricsCAD")
    assert registry.get_adapter().cad_type == "bricscad"
    states["bricscad"] = "installed"  # The user closes it
    with pytest.raises(CADConnectionError, match="bricscad is not open"):
        registry.get_adapter()
    assert opened == ["bricscad"]


def test_a_choice_that_fails_keeps_the_previous_one(computer):
    registry, *_ = computer(autocad="open")
    registry.get_adapter()
    for name in ("zwcad", "paint"):
        with pytest.raises(CADConnectionError):
            registry.choose(name)
    assert registry.get_adapter().cad_type == "autocad"


def test_drawings_without_a_cad_stay_open_while_a_cad_is_used(computer):
    registry, *_ = computer(autocad="open")
    registry.choose("dxf")
    files = registry.get_adapter()
    files.new_drawing()
    registry.choose("autocad")
    assert registry.get_adapter().cad_type == "autocad"
    registry.choose("dxf")
    assert registry.get_adapter() is files
    assert len(files.get_open_drawings()) == 2


def test_without_any_cad_installed_it_works_on_files(computer):
    registry, *_ = computer()
    with patch.object(adapter_manager, "is_installed", return_value=False):
        assert registry.get_adapter().cad_type == "dxf"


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
