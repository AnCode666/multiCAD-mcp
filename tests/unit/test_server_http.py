"""The HTTP app must serve MCP at /mcp and the dashboard at /."""

from starlette.testclient import TestClient

from multicad_mcp.server import build_http_app

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}


def test_mcp_and_dashboard_routes():
    with TestClient(build_http_app(), base_url="http://127.0.0.1:8888") as client:
        response = client.post(
            "/mcp",
            json=INITIALIZE,
            headers={"accept": "application/json, text/event-stream"},
        )
        assert response.status_code == 200
        assert client.get("/").status_code == 200
