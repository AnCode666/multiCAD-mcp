"""Ask the user before an operation that has no undo."""

import ctypes
import logging
import tempfile
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import anyio.from_thread
from fastmcp import Context
from fastmcp.server.dependencies import get_context
from fastmcp.server.elicitation import parse_elicit_response_type
from mcp.types import (
    ClientCapabilities,
    ElicitationCapability,
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitResult,
    InputRequiredResult,
)
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from multicad_mcp.mcp_tools.operations import to_json

logger = logging.getLogger(__name__)

# action -> says what it is going to do, or None if this time it is not delicate
Risks = Dict[str, Callable[[Dict[str, Any]], Optional[str]]]
# How to read the operations of a tool, and which ones are delicate
Confirm = Tuple[Callable[[str], List[Dict[str, Any]]], Risks]

_KEY = "confirm"
_TITLE = "Go ahead"

_YES = 6
_SPANISH = 0x0A
_SCREEN_MS = 120_000  # Less than what MCP clients wait
_SCREEN_LINES, _SCREEN_CHARS = 35, 2500  # More would not fit in the window
# Yes and No, warning, No by default, in front of everything
_SCREEN_STYLE = 0x4 | 0x30 | 0x100 | 0x10000 | 0x40000


def _describe(spec: Any, risks: Risks) -> Optional[str]:
    action = str(spec.get("action") or "").lower() if isinstance(spec, dict) else ""
    if action not in risks:
        return None
    return risks[action](spec)


def delicate_operations(operations: str, confirm: Confirm) -> List[str]:
    """Say what the operations are going to do that has no undo."""
    parse, risks = confirm
    try:
        specs = parse(operations)
    except Exception:
        return []  # Nothing will run, and the tool says why
    return [text for spec in specs if (text := _describe(spec, risks))]


def _question(deeds: List[str]) -> str:
    return "\n".join(["The assistant is going to:", *(f"- {deed}" for deed in deeds)])


def _ask(ctx: Context, question: str) -> Union[bool, InputRequiredResult]:
    request = ctx.request_context
    if request is None or request.protocol_version not in MODERN_PROTOCOL_VERSIONS:
        reply: Any = anyio.from_thread.run(
            partial(ctx.elicit, question, bool, response_title=_TITLE)
        )
        return reply.action == "accept" and reply.data is True

    # The new protocol has no questions in the middle of a call: this one ends asking,
    # and the client calls again with the answer
    answer = (ctx.input_responses or {}).get(_KEY)
    if isinstance(answer, ElicitResult):
        return answer.action == "accept" and (answer.content or {}).get("value") is True
    schema = parse_elicit_response_type(bool, response_title=_TITLE).schema
    params = ElicitRequestFormParams(message=question, requested_schema=schema)
    return InputRequiredResult(input_requests={_KEY: ElicitRequest(params=params)})


def ask_first(
    operations: str, confirm: Confirm
) -> Union[None, str, InputRequiredResult]:
    """Ask the user, once for all the operations of a call, if some are delicate.

    Clients that cannot ask, and calls without a client, go ahead as if it was a yes.

    Args:
        operations: Text that the tool received.
        confirm: How to read it, and which operations are delicate.

    Returns:
        None to go ahead. Otherwise, what the tool has to answer without doing anything.
    """
    deeds = delicate_operations(operations, confirm)
    ctx = _client_that_asks() if deeds else None
    if ctx is None:
        return None
    return _result(_ask(ctx, _question(deeds)), "; ".join(deeds))


def ask_user(question: str) -> Union[None, str, InputRequiredResult]:
    """Ask the user always, in a window of this computer if the client cannot ask.

    Returns:
        As ``ask_first``. Without an answer, it is a no.
    """
    ctx = _client_that_asks()
    answer = _ask(ctx, question) if ctx else _ask_on_screen(question)
    return _result(answer, question)


def in_spanish() -> bool:
    """Return whether Windows is in Spanish. The other languages are asked in English."""
    language = ctypes.WinDLL("kernel32").GetUserDefaultUILanguage()
    return bool(language & 0x3FF == _SPANISH)


def _client_that_asks() -> Optional[Context]:
    try:
        ctx = get_context()
        can_ask = ctx.session.check_client_capability(
            ClientCapabilities(elicitation=ElicitationCapability())
        )
    except RuntimeError:  # Without a client
        return None
    return ctx if can_ask else None


def _show(text: str) -> bool:
    # As MessageBox, but it closes itself: a late yes would surprise the user
    show = ctypes.WinDLL("user32").MessageBoxTimeoutW
    return bool(show(None, text, "multiCAD-MCP", _SCREEN_STYLE, 0, _SCREEN_MS) == _YES)


def _ask_on_screen(question: str) -> bool:
    lines = question.splitlines()
    if len(lines) <= _SCREEN_LINES and len(question) <= _SCREEN_CHARS:
        return _show(question)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = Path(folder) / "question.txt"
        path.write_text(question, "utf-8")
        start = "\n".join(lines[:_SCREEN_LINES])[:_SCREEN_CHARS]
        rest = (
            "NO CABE ENTERO. Puedes leerlo todo en:"
            if in_spanish()
            else "IT DOES NOT FIT. Read all of it in:"
        )
        return _show(f"{start}\n[…]\n\n{rest}\n{path}")


def _result(
    answer: Union[bool, InputRequiredResult], deed: str
) -> Union[None, str, InputRequiredResult]:
    if isinstance(answer, InputRequiredResult):
        return answer
    if answer:
        return None
    logger.info("The user did not confirm: %s", deed)
    error = (
        "The user did not confirm it, so no operation of this call was done. "
        "Do not try it in another way: ask the user what to do"
    )
    return to_json(
        {"success": False, "error": error, "total": 0, "succeeded": 0, "results": []}
    )
