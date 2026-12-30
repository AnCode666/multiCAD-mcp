"""
multiCAD-MCP Server

Fast, extensible MCP server for controlling multiple CAD applications.

Uses FastMCP framework for clean, decorator-based tool definition.
Supports AutoCAD, ZWCAD, GstarCAD, and other COM-compatible CAD software.
"""

import argparse
import logging
import socket
import sys
import threading
from collections.abc import Sequence

import uvicorn
from fastmcp import FastMCP

from multicad_mcp.__version__ import __title__, __version__
from multicad_mcp.adapters.adapter_manager import use_adapter
from multicad_mcp.core import get_config, get_supported_cads
from multicad_mcp.core.config import DashboardConfig
from multicad_mcp.mcp_tools.helpers import setup_logging, setup_utf8_encoding
from multicad_mcp.mcp_tools.protocol import accept_mixed_protocol
from multicad_mcp.mcp_tools.tools import (
    register_block_tools,
    register_drawing_tools,
    register_entity_tools,
    register_export_tools,
    register_file_tools,
    register_interaction_tools,
    register_layer_tools,
    register_layout_tools,
    register_lisp_tools,
    register_session_tools,
)
from multicad_mcp.web.api import api_app, log_handler

# Setup at module load
setup_utf8_encoding()
logger = setup_logging()
logging.getLogger().addHandler(log_handler)

# Initialize FastMCP server with caching
mcp = FastMCP(
    name=__title__,
    cache_ttl=60,
    cache_scope="public",
)


def register_all_tools():
    """Register all MCP tools with FastMCP.

    Organizes tools by category:
    - Session management (connection, view, history)
    - Drawing operations
    - Layer management
    - File operations
    - Entity selection and manipulation
    - Block management
    - Export and data extraction
    - Questions to the person at the CAD
    - Layouts
    - AutoLISP
    """
    logger.info("Registering MCP tools...")

    register_session_tools(mcp)
    logger.debug("  ✓ Session tools registered")

    register_drawing_tools(mcp)
    logger.debug("  ✓ Drawing tools registered")

    register_layer_tools(mcp)
    logger.debug("  ✓ Layer tools registered")

    register_file_tools(mcp)
    logger.debug("  ✓ File tools registered")

    register_entity_tools(mcp)
    logger.debug("  ✓ Entity tools registered")

    register_block_tools(mcp)
    logger.debug("  ✓ Block tools registered")

    register_export_tools(mcp)
    logger.debug("  ✓ Export tools registered")

    register_interaction_tools(mcp)
    logger.debug("  ✓ Interaction tools registered")

    register_layout_tools(mcp)
    logger.debug("  ✓ Layout tools registered")

    register_lisp_tools(mcp)
    logger.debug("  ✓ AutoLISP tools registered")

    logger.info("All MCP tools registered successfully")


# Register tools at module load
register_all_tools()


def build_http_app():
    """Build the ASGI app serving MCP at /mcp and the dashboard at /."""
    app = mcp.http_app(path="/mcp", host_origin_protection=True)
    app.mount("/", api_app)
    return app


# CAD connection is lazy-loaded on first tool use
logger.info(f"Starting multiCAD-MCP server v{__version__}...")
logger.info(f"Supported CAD types: {', '.join(get_supported_cads())}")
logger.info("CAD applications will be connected on first tool use (lazy loading)")


_PORTS_TO_TRY = 20


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line options."""
    parser = argparse.ArgumentParser(prog="multicad-mcp", description=__title__)
    parser.add_argument(
        "--transport",
        choices=["auto", "stdio", "http"],
        default="auto",
        help="auto uses http in an interactive terminal and stdio otherwise",
    )
    parser.add_argument("--host", help="dashboard and HTTP host (default: config.json)")
    parser.add_argument(
        "--port", type=int, help="dashboard and HTTP port (default: config.json)"
    )
    parser.add_argument(
        "--no-dashboard",
        action="store_true",
        help="do not start the web dashboard in stdio mode",
    )
    parser.add_argument(
        "--cad",
        choices=["auto", "dxf"],
        default="auto",
        help="where to start: auto uses the CAD that is open, and dxf none. The tools can change it",
    )
    return parser.parse_args(argv)


def _listen(host: str, port: int) -> socket.socket:
    """Take the port, or the next free one: each server has its own drawings.

    Raises:
        OSError: If none can be used.
    """
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    last = port + _PORTS_TO_TRY - 1
    for candidate in range(port, last):
        try:
            return socket.create_server((host, candidate), family=family)
        except OSError as e:
            logger.info(f"Port {candidate} cannot be used: {e}")
    return socket.create_server((host, last), family=family)


def _run_dashboard(listener: socket.socket) -> None:
    """Serve the dashboard alone (stdio mode, background thread)."""
    try:
        config = uvicorn.Config(api_app, log_level="warning")
        uvicorn.Server(config).run(sockets=[listener])
    except Exception as e:
        logger.warning(f"Dashboard error: {e}")


def _start_dashboard(dashboard: DashboardConfig) -> None:
    """Start the dashboard, and store the port that it got for open_dashboard."""
    try:
        listener = _listen(dashboard.host, dashboard.port)
    except (OSError, OverflowError) as e:
        logger.warning(f"Could not start the dashboard on {dashboard.host}: {e}")
        return
    dashboard.port = listener.getsockname()[1]
    logger.info(f"Starting dashboard on http://{dashboard.host}:{dashboard.port}")
    threading.Thread(target=_run_dashboard, args=(listener,), daemon=True).start()


def main(argv: Sequence[str] | None = None) -> None:
    """Run the server from the command line."""
    args = _parse_args(argv)

    # Stored in the shared config so open_dashboard uses the same address
    dashboard = get_config().dashboard
    if args.host is not None:
        dashboard.host = args.host
    if args.port is not None:
        dashboard.port = args.port
    host, port = dashboard.host, dashboard.port

    if args.cad == "dxf":
        from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter  # Slow to load

        use_adapter(EzdxfAdapter())
        logger.info("Working on DXF files, without any CAD application")

    if args.transport == "auto":
        use_stdio = not sys.stdin.isatty()
    else:
        use_stdio = args.transport == "stdio"

    serves_http = not (use_stdio and args.no_dashboard)
    if serves_http and host not in ("127.0.0.1", "localhost", "::1"):
        logger.warning(
            f"Listening on {host} without authentication: other devices on the "
            "network may be able to control the CAD application"
        )

    try:
        if use_stdio:
            logger.info("Starting multiCAD-MCP server in stdio mode...")

            if not args.no_dashboard:
                _start_dashboard(dashboard)

            accept_mixed_protocol(mcp)
            mcp.run(transport="stdio")
        else:
            logger.info("Starting multiCAD-MCP server in HTTP mode...")
            logger.info(f"Access dashboard at http://{host}:{port}/")
            logger.info(f"MCP endpoint at http://{host}:{port}/mcp")

            uvicorn.run(build_http_app(), host=host, port=port)

    except KeyboardInterrupt:
        logger.info("Server stopped by user")
    except Exception as e:
        logger.error(f"Server error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
