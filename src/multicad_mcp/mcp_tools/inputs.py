"""Input type shared by the tools that take shorthand or JSON."""

import json
from typing import Annotated, Any

from pydantic import BeforeValidator


def _to_text(value: Any) -> Any:
    """Turn a native list or dict into the text the shorthand parsers read.

    MCP clients often send a real JSON array instead of a string.
    """
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return "\n".join(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    return value


OperationsInput = Annotated[str, BeforeValidator(_to_text)]
