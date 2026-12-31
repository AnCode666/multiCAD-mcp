"""
Tool to run AutoLISP in the CAD, always with the permission of the user.
"""

import logging
import re
from pathlib import Path
from typing import Annotated, Any, List

from pydantic import Field

from multicad_mcp.core.config import ConfigManager
from multicad_mcp.mcp_tools.confirm import ask_user, in_spanish
from multicad_mcp.mcp_tools.decorators import cad_tool, get_current_adapter
from multicad_mcp.mcp_tools.operations import to_json

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 60
_NAME = re.compile(r"\w[\w \-]{0,63}")
_WORD = re.compile(r"[^\s()'\"`]+")
# Functions and commands that reach out of the drawing, or hide what they run.
# shortcut: a help to read the code, not a barrier: code can be written to avoid it
_NOTABLE = frozenset(
    """
    vl-file-delete vl-file-rename vl-file-copy vl-mkdir open save saveas qsave wblock
    export dxfout vla-save vla-saveas vla-export vla-wblock publish plot
    startapp shell sh start browser script load autoload vl-load-all arxload netload
    appload vbarun vbaload vl-vbarun vl-vbaload vlax-create-object
    vlax-get-or-create-object vlax-get-object vlax-import-type-library
    vl-registry-write vl-registry-delete setenv setcfg vla-sendcommand
    eval read vlax-invoke vlax-invoke-method
    """.split()
)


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


def _notable(code: str) -> List[str]:
    """Return what the user should look at, in the order of the code."""
    words = (word.lower().lstrip("_.-") for word in _WORD.findall(code))
    return list(dict.fromkeys(word for word in words if word in _NOTABLE))


def _question(code: str, name: str, exists: bool) -> str:
    spanish = in_spanish()
    if spanish:
        text = "El asistente va a ejecutar este código AutoLISP en el CAD"
        saving = ", y a guardarlo como '{}'"
        replacing = ", y a sustituir con él la rutina guardada '{}'"
        warning = "También puede cambiar archivos y programas de este ordenador"
        look = "ATENCIÓN, mira bien estas partes, que pueden salir del dibujo"
    else:
        text = "The assistant is going to run this AutoLISP code in the CAD"
        saving = ", and save it as '{}'"
        replacing = ", and replace the saved routine '{}' with it"
        warning = "It can also change files and programs of this computer"
        look = "WARNING, look well at these parts, that can reach out of the drawing"
    if name:
        text += (replacing if exists else saving).format(name)
    notable = _notable(code)
    marks = f"{look}: {', '.join(notable)}.\n\n" if notable else ""
    return f"{text}. {warning}.\n\n{marks}{code}"


def _before(code: str = "", name: str = "", timeout: int = DEFAULT_TIMEOUT) -> Any:
    """List the routines, or ask the user. Return None to go ahead."""
    code, name = code.strip(), name.strip()
    try:
        if not code and not name:
            saved = sorted(item.stem for item in _folder().glob("*.lsp"))
            return to_json({"success": True, "saved": saved})
        if code:
            question = _question(code, name, bool(name) and _routine(name).exists())
        else:
            question = _question(_read(name), "", False)
    except (OSError, ValueError) as e:
        return to_json({"success": False, "error": f"Nothing was run: {e}"})
    return ask_user(question)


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
                - command only runs commands of the CAD. Call your own functions directly,
                  with their data as arguments: (draw-stairs point 18 28), also if you
                  define a c: command for the user
                - In command, write full names, not "L": "_.LINE", and "_non" before each
                  point, so that it works in every language and without object snaps
                - Do not use alert, getpoint and others that wait for the user, unless
                  somebody is at the CAD
            name: With code, save it with this name if it works. Without code, run the
                routine saved with it. Without both, nothing runs: it lists the saved ones
            timeout: Seconds before cancelling it (5 to 600)

        Returns:
            JSON with "success" and "value", or "error", and "timed_out" if it was
            cancelled. After an error, "undone" says whether the drawing is as before: if
            not, a part may be done, so check it. Changes in files are never undone
        """
        code, name = code.strip(), name.strip()
        result = get_current_adapter().run_lisp(code or _read(name), timeout)
        if code and name and result["success"]:
            path = _routine(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(code + "\n", "utf-8")
            result = {**result, "saved": str(path)}
        return to_json(result)
