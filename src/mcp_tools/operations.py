"""Run the operations of a tool, one after another, and build its answer."""

import json
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import ValidationError

logger = logging.getLogger(__name__)

# action -> its function, and the fields that it needs
Dispatch = Dict[str, Tuple[Callable[[Dict[str, Any]], Any], List[str]]]
Results = List[Dict[str, Any]]


def to_json(answer: Dict[str, Any]) -> str:
    """Return the answer of a tool as text, without spaces that only cost tokens."""
    return json.dumps(answer, ensure_ascii=False, separators=(",", ":"))


def _error_text(error: Exception) -> str:
    if isinstance(error, ValidationError):
        return f"Validation error: {error.errors()[0]['msg']}"
    return str(error)


def _run_one(spec: Any, dispatch: Dispatch, key: str) -> Dict[str, Any]:
    name = str(spec.get(key) or "").lower() if isinstance(spec, dict) else ""
    if name not in dispatch:
        problem = f"Unknown {key} '{name}'" if name else f"Missing '{key}' field"
        error = f"{problem}. Supported: {', '.join(dispatch)}"
        return {key: name, "success": False, "error": error}

    handler, required = dispatch[name]
    missing = [field for field in required if spec.get(field) is None]
    if missing:
        error = f"'{name}' requires fields: {', '.join(missing)}"
        return {key: name, "success": False, "error": error}
    try:
        result = handler(spec)
    except Exception as e:
        logger.error(f"Error in {name}: {e}")
        return {key: name, "success": False, "error": _error_text(e)}
    if not isinstance(result, dict):  # What was drawn
        result = {"handle": result, "success": True}
    return {key: name, **result}


def run_operations(
    operations: str,
    parse: Callable[[str], List[Dict[str, Any]]],
    dispatch: Dispatch,
    key: str = "action",
    counter: str = "succeeded",
    on_progress: Optional[Callable[[int, int], None]] = None,
    on_end: Optional[Callable[[Results], None]] = None,
) -> str:
    """Run some operations. One that fails does not stop the others.

    Args:
        operations: Text in shorthand or JSON.
        parse: Turns the text into operations.
        dispatch: What to do for each name.
        key: Field with the name of the operation.
        counter: Name in the answer for how many worked.
        on_progress: Called after each operation, with its number and the total.
        on_end: Called with the results, if some operation worked.

    Returns:
        JSON with ``total``, the counter and ``results``, one for each operation.
    """
    try:
        specs = parse(operations)
    except Exception as e:
        error = {"success": False, "error": f"Invalid input: {e}"}
        return to_json({**error, "total": 0, counter: 0, "results": []})

    results: Results = []
    for index, spec in enumerate(specs):
        results.append({"index": index, **_run_one(spec, dispatch, key)})
        if on_progress and len(specs) > 1:
            on_progress(index + 1, len(specs))

    succeeded = sum(1 for result in results if result.get("success"))
    if on_end and succeeded:
        on_end(results)
    return to_json({"total": len(specs), counter: succeeded, "results": results})
