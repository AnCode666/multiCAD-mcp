"""Ask the user before an operation that has no undo."""

import logging
from functools import partial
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
    if not deeds:
        return None
    try:
        ctx = get_context()
        can_ask = ctx.session.check_client_capability(
            ClientCapabilities(elicitation=ElicitationCapability())
        )
    except RuntimeError:  # Without a client
        return None
    if not can_ask:
        return None

    answer = _ask(ctx, _question(deeds))
    if isinstance(answer, InputRequiredResult):
        return answer
    if answer:
        return None
    logger.info("The user did not confirm: %s", "; ".join(deeds))
    error = (
        "The user did not confirm it, so no operation of this call was done. "
        "Do not try it in another way: ask the user what to do"
    )
    return to_json(
        {"success": False, "error": error, "total": 0, "succeeded": 0, "results": []}
    )
