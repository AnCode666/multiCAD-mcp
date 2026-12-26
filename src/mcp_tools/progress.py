"""Progress reporting for tools that run in a worker thread."""

import logging
from functools import partial
from typing import Callable, Optional

import anyio.from_thread
from fastmcp import Context

logger = logging.getLogger(__name__)


def progress_reporter(
    ctx: Optional[Context], action: str
) -> Callable[[int, int], None]:
    """Build a ``callback(current, total)`` that notifies the MCP client.

    FastMCP runs synchronous tools in a worker thread, so the notification is
    handed to the event loop. A failed notification never stops the CAD work.

    Args:
        ctx: Request context, or None when the caller has none.
        action: Verb shown to the user (e.g. "Exported").
    """

    def report(current: int, total: int) -> None:
        if ctx is None:
            return
        try:
            anyio.from_thread.run(
                partial(
                    ctx.report_progress,
                    progress=float(current),
                    total=float(total),
                    message=f"{action} {current}/{total} entities",
                )
            )
        except Exception as e:
            logger.debug(f"Could not report progress: {e}")

    return report
