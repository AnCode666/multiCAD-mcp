"""The server answers in both versions of the MCP protocol, and to Claude Desktop."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).parents[2] / "src" / "server.py"
KEY = "io.modelcontextprotocol/"
NEW = {
    f"{KEY}protocolVersion": "2026-07-28",
    f"{KEY}clientInfo": {"name": "test", "version": "1"},
    f"{KEY}clientCapabilities": {},
}
HANDSHAKE = {
    "protocolVersion": "2025-11-25",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"},
}


@pytest.fixture
def ask():
    command = [sys.executable, str(SERVER), "--transport", "stdio", "--no-dashboard"]
    pipe = subprocess.PIPE
    with subprocess.Popen(
        command, stdin=pipe, stdout=pipe, stderr=subprocess.DEVNULL, encoding="utf-8"
    ) as server:

        def send(number, method, params):
            message = {"id": number, "method": method, "params": params}
            server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            server.stdin.flush()
            for line in server.stdout:
                answer = json.loads(line)
                if answer.get("id") == number:
                    return answer
            raise AssertionError("the server closed the connection")

        yield send
        server.stdin.close()
        server.wait(20)


def list_supported(meta):
    arguments = {"operations": "list_supported"}
    params = {"name": "manage_session", "arguments": arguments}
    return {**params, **({"_meta": meta} if meta else {})}


@pytest.mark.parametrize(
    "opens_with_handshake, metas",
    [
        (True, [None, {"progressToken": 1}]),  # The old version
        (False, [NEW, NEW]),  # The new one
        (True, [NEW, {**NEW, "progressToken": 1}]),  # Claude Desktop mixes them (#33)
    ],
)
def test_calls_in_every_version(ask, opens_with_handshake, metas):
    if opens_with_handshake:
        assert "result" in ask(1, "initialize", HANDSHAKE)
    for number, meta in enumerate(metas, start=2):
        answer = ask(number, "tools/call", list_supported(meta))
        assert "autocad" in json.dumps(answer.get("result")), answer
