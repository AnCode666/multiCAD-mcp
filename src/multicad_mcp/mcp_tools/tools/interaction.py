"""
Tool to ask the person at the CAD.

SHORTHAND FORMAT (one request per call):
    point|message|base_point     → point|Where does the door go?|0,0
    entity|message               → entity|Click the wall to edit
    distance|message|base_point  → distance|Room width
    string|message               → string|Room name
"""

import json
import logging
from typing import Annotated, Any, Dict

from pydantic import Field, ValidationError

from multicad_mcp.core.models import PromptUserRequest
from multicad_mcp.mcp_tools.decorators import cad_tool, get_current_adapter
from multicad_mcp.mcp_tools.helpers import parse_coordinate
from multicad_mcp.mcp_tools.inputs import OperationsInput
from multicad_mcp.mcp_tools.operations import to_json

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 60
# Longer than the retries of a busy CAD, so that Esc never cancels a user's command.
MIN_TIMEOUT = 15
MAX_TIMEOUT = 600

_ALIASES = {
    "pick_point": "point",
    "pick_entity": "entity",
    "pick_distance": "distance",
    "prompt_string": "string",
}


def _parse_request(text: str) -> PromptUserRequest:
    """Read one request in shorthand or JSON.

    Raises:
        ValueError: If there is not exactly one valid request.
    """
    text = text.strip()
    spec: Dict[str, Any]
    if text.startswith(("{", "[")):
        data = json.loads(text)
        if isinstance(data, list):
            if len(data) != 1:
                raise ValueError("Send one request per call")
            data = data[0]
        spec = dict(data)
    else:
        if "\n" in text:
            raise ValueError("Send one request per call")
        spec = dict(zip(("action", "prompt", "base_point"), text.split("|")))

    action = str(spec.get("action", "")).strip().lower()
    base_point = spec.get("base_point") or None
    if isinstance(base_point, str):
        base_point = parse_coordinate(base_point) if base_point.strip() else None
    return PromptUserRequest(
        action=_ALIASES.get(action, action),  # type: ignore[arg-type]
        prompt=spec.get("prompt") or "",
        base_point=base_point,
    )


def register_interaction_tools(mcp):
    """Register the tool to ask the user with FastMCP."""

    @cad_tool(mcp, "prompt_user", read_only=True)
    def prompt_user(
        input: OperationsInput,
        timeout: Annotated[
            int, Field(ge=MIN_TIMEOUT, le=MAX_TIMEOUT)
        ] = DEFAULT_TIMEOUT,
    ) -> str:
        """
        Ask the person at the CAD to pick a point or entity, or to type a value.

        The request appears in the CAD window, so tell the user what to do there
        before calling this tool. It waits until they answer, press Esc or the time
        is up. Do not use it if nobody is at the CAD.

        Args:
            input: One request in SHORTHAND format:

                point|message|base_point     → point|Where does the door go?|0,0
                entity|message               → entity|Click the wall to edit
                distance|message|base_point  → distance|Room width
                string|message               → string|Room name

                base_point is optional: a line is drawn from it to the cursor.
                JSON: {"action": "point", "prompt": "Door", "base_point": [0, 0]}
            timeout: Seconds to wait for the answer (15 to 600)

        Returns:
            JSON with "success" and the answer: "point", "handle", "distance" or
            "string". Without an answer, "cancelled", "empty",
            "missed" (no entity there) or "timed_out"
        """
        try:
            request = _parse_request(input)
        except ValidationError as e:
            message = e.errors()[0]["msg"]
            return to_json({"success": False, "error": f"Validation error: {message}"})
        except Exception as e:
            return to_json({"success": False, "error": f"Invalid input: {e}"})

        adapter = get_current_adapter()
        if request.action == "point":
            result = adapter.prompt_point(request.prompt, request.base_point, timeout)
        elif request.action == "distance":
            result = adapter.prompt_distance(
                request.prompt, request.base_point, timeout
            )
        elif request.action == "entity":
            result = adapter.prompt_entity(request.prompt, timeout)
        else:
            result = adapter.prompt_string(request.prompt, timeout)
        return to_json({"action": request.action, **result})
