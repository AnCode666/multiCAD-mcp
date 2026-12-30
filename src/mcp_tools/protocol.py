"""
Answer to Claude Desktop, which mixes two versions of the MCP protocol.

It opens the connection with the handshake of the old one, and then marks its requests
with the version of the new one (2026-07-28). The MCP SDK refuses that mix. See
https://github.com/AnCode666/multiCAD-mcp/issues/33

Remove this module when Claude Desktop or the SDK change.
"""

from typing import Any, Optional

from fastmcp import FastMCP
from mcp.shared.message import SessionMessage
from mcp.types import PROTOCOL_VERSION_META_KEY, JSONRPCRequest


class _MixedProtocolStream:
    """Messages of a client, without the new mark if it opened with the handshake."""

    def __init__(self, stream: Any):
        self._stream = stream
        self._has_handshake: Optional[bool] = None  # The first request decides it

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)

    def __aiter__(self) -> "_MixedProtocolStream":
        return self

    async def __anext__(self) -> Any:
        item = await self._stream.__anext__()
        if isinstance(item, SessionMessage) and isinstance(
            item.message, JSONRPCRequest
        ):
            request = item.message
            if self._has_handshake is None:
                self._has_handshake = request.method == "initialize"
            meta = (request.params or {}).get("_meta")
            if self._has_handshake and isinstance(meta, dict):
                meta.pop(PROTOCOL_VERSION_META_KEY, None)
        return item


def accept_mixed_protocol(mcp: FastMCP) -> None:
    """Let a server answer to Claude Desktop in stdio mode."""
    server: Any = mcp._mcp_server
    run = server.run

    async def run_mixed(read_stream: Any, *args: Any, **kwargs: Any) -> None:
        await run(_MixedProtocolStream(read_stream), *args, **kwargs)

    server.run = run_mixed
