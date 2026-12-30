"""
Tool to run AutoLISP in the CAD, always with the permission of the user.
"""

import logging
import re
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from multicad_mcp.core.config import ConfigManager
from multicad_mcp.mcp_tools.confirm import ask_user
from multicad_mcp.mcp_tools.decorators import cad_tool, get_current_adapter
from multicad_mcp.mcp_tools.operations import to_json

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 60
_NAME = re.compile(r"\w[\w \-]{0,63}")


def _folder() -> Path:
    output = Path(ConfigManager().ensure_output_directory()).expanduser()
    return output.resolve() / "lisp"


def _routine(name: str) -> Path:
    """Return the file of a saved routine.

    Raises:
        ValueError: If the name could be a path.
    """
    if not _NAME.fullmatch(name):
        raise ValueError("a name has only letters, numbers, spaces, - and _")
    return _folder() / f"{name}.lsp"


def _read(name: str) -> str:
    try:
        return _routine(name).read_text("utf-8-sig")
    except UnicodeDecodeError:
        return _routine(name).read_text("mbcs")  # Written by an old CAD


def _before(code: str = "", name: str = "", timeout: int = DEFAULT_TIMEOUT) -> Any:
    """List the routines, or ask the user. Return None to go ahead."""
    code, name = code.strip(), name.strip()
    try:
        if not code and not name:
            saved = sorted(item.stem for item in _folder().glob("*.lsp"))
            return to_json({"success": True, "saved": saved})
        what = "run this AutoLISP code in the CAD"
        if not code:
            code = _read(name)
        elif name and _routine(name).exists():
            what += f", and replace the saved routine '{name}' with it"
        elif name:
            what += f", and save it as '{name}'"
    except (OSError, ValueError) as e:
        return to_json({"success": False, "error": f"Nothing was run: {e}"})
    warning = "It can also change files and programs of this computer"
    return ask_user(f"The assistant is going to {what}. {warning}:\n\n{code}")


def register_lisp_tools(mcp):
    """Register the tool to run AutoLISP with FastMCP."""

    @cad_tool(mcp, "run_lisp", before=_before, destructive=True)
    def run_lisp(
        code: str = "",
        name: str = "",
        timeout: Annotated[int, Field(ge=5, le=600)] = DEFAULT_TIMEOUT,
    ) -> str:
        """
        Run AutoLISP code in the active drawing, for what the other tools cannot do.

        The user sees the code and has to accept it each time, so tell them first what it
        is going to do. All its changes to the drawing are one step for undo.

        Args:
            code: One or more AutoLISP expressions. The value of the last one is the
                answer: return what you need to know, such as a count or a list. What
                princ writes stays in the CAD.
                - Use basic functions (entget, entmake, entmod, ssget, command). The
                  vla- ones change between CADs, and need (vl-load-com) first
                - In command, write "_.LINE" and "_non" before each point, so that it
                  works in every language and without object snaps
                - Do not use alert, getpoint and others that wait for the user, unless
                  somebody is at the CAD
            name: With code, save it with this name if it works. Without code, run the
                routine saved with it. Without both, nothing runs: it lists the saved ones
            timeout: Seconds before cancelling it (5 to 600)

        Returns:
            JSON with "success" and "value", or "error". "timed_out" if it was cancelled:
            it may have done a part, so check the drawing
        """
        code, name = code.strip(), name.strip()
        result = get_current_adapter().run_lisp(code or _read(name), timeout)
        if code and name and result["success"]:
            path = _routine(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(code + "\n", "utf-8")
            result = {**result, "saved": str(path)}
        return to_json(result)
