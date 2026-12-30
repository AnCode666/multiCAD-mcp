"""Command line options of the server."""

import socket
from unittest.mock import patch

import pytest

from multicad_mcp import server
from multicad_mcp.core import get_config


@pytest.fixture(autouse=True)
def runners(monkeypatch):
    dashboard = get_config().dashboard
    monkeypatch.setattr(dashboard, "host", "127.0.0.1")
    monkeypatch.setattr(dashboard, "port", 8888)
    with (
        patch.object(server.mcp, "run") as stdio,
        patch.object(server.uvicorn, "run") as http,
        patch.object(server.threading, "Thread") as thread,
    ):
        yield stdio, http, thread


def test_stdio_starts_the_dashboard_in_background(runners):
    stdio, http, thread = runners
    server.main(["--transport", "stdio"])

    stdio.assert_called_once_with(transport="stdio")
    (listener,) = thread.call_args.kwargs["args"]
    with listener:
        assert listener.getsockname() == ("127.0.0.1", get_config().dashboard.port)
    http.assert_not_called()


def test_a_second_server_has_its_own_dashboard(runners):
    with socket.create_server(("127.0.0.1", 0)) as first:
        taken = first.getsockname()[1]
        server.main(["--transport", "stdio", "--port", str(taken)])
        with runners[2].call_args.kwargs["args"][0]:
            assert get_config().dashboard.port > taken


def test_the_tools_work_without_a_free_port(runners, monkeypatch):
    stdio, _, thread = runners
    monkeypatch.setattr(server, "_PORTS_TO_TRY", 1)
    with socket.create_server(("127.0.0.1", 0)) as first:
        server.main(["--transport", "stdio", "--port", str(first.getsockname()[1])])
    stdio.assert_called_once()
    thread.assert_not_called()


def test_no_dashboard(runners):
    stdio, _, thread = runners
    server.main(["--transport", "stdio", "--no-dashboard"])

    stdio.assert_called_once()
    thread.assert_not_called()


def test_http_address_is_shared_with_open_dashboard(runners):
    stdio, http, _ = runners
    server.main(["--transport", "http", "--host", "localhost", "--port", "9002"])

    stdio.assert_not_called()
    assert http.call_args.kwargs == {"host": "localhost", "port": 9002}
    assert get_config().dashboard.port == 9002


@pytest.mark.parametrize("interactive", [True, False])
def test_auto_transport_depends_on_the_terminal(runners, interactive):
    stdio, http, _ = runners
    with patch.object(server.sys, "stdin") as stdin:
        stdin.isatty.return_value = interactive
        server.main([])

    assert http.called is interactive
    assert stdio.called is not interactive


@pytest.mark.parametrize("host, warns", [("0.0.0.0", True), ("127.0.0.1", False)])
def test_warns_when_reachable_from_the_network(runners, host, warns):
    with patch.object(server.logger, "warning") as warning:
        server.main(["--transport", "http", "--host", host])
    assert warning.called is warns
