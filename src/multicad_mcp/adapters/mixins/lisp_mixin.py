"""
AutoLISP mixin for AutoCAD adapter.

Runs code in the CAD. The caller has to ask the user first.
"""

import logging
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict

import pythoncom

from multicad_mcp.adapters.lisp import command_lines, one_expression, read_answer
from multicad_mcp.adapters.mixins.interaction_mixin import escape_when_late
from multicad_mcp.core import CADBusyError, CADOperationError

logger = logging.getLogger(__name__)

_POLL_INTERVAL = 0.05
_CANCEL_TIME = 10.0  # For the CAD to stop after Esc


class LispMixin:
    """Mixin for running AutoLISP."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _get_application(self, operation: str = "operation") -> Any: ...

    def run_lisp(self, code: str, timeout: float = 60) -> Dict[str, Any]:
        """Run AutoLISP code in the active drawing, as one step to undo.

        Args:
            code: One or more expressions.
            timeout: Seconds to wait before cancelling it.

        Returns:
            Dictionary with ``success`` and ``value``, that of the last expression as
            AutoLISP writes it. Otherwise ``error``, and ``timed_out`` if it was cancelled.

        Raises:
            CADBusyError: If the CAD is running another command.
            CADOperationError: If the CAD rejects the code.
        """
        operation = "run_lisp"
        try:
            expression = one_expression(code)
        except ValueError as e:
            return {"success": False, "error": f"Nothing was run: {e}"}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            answer = Path(folder) / "answer.txt"
            lines = command_lines(expression, answer.as_posix())
            try:
                document = self._get_document(operation)
                if document.GetVariable("CMDACTIVE"):
                    raise CADBusyError(operation)
                hwnd = int(self._get_application(operation).HWND)
                document.StartUndoMark()
                try:
                    with escape_when_late(hwnd, timeout, operation) as timed_out:
                        limit = time.monotonic() + timeout + _CANCEL_TIME
                        document.SendCommand(lines)  # BricsCAD does not wait for it
                        while not answer.exists() and time.monotonic() < limit:
                            if timed_out.is_set() and self._is_idle(document):
                                break
                            time.sleep(_POLL_INTERVAL)
                finally:
                    document.EndUndoMark()
            except (pythoncom.com_error, AttributeError) as e:
                raise CADOperationError(operation, str(e)) from e
            text = answer.read_text("ascii") if answer.exists() else ""

        worked, value = read_answer(text) if text else (False, "")
        if worked:
            return {"success": True, "value": value}
        if timed_out.is_set():
            error = f"it was cancelled after {timeout:g} seconds"
            return {"success": False, "timed_out": True, "error": error}
        return {"success": False, "error": value or "the CAD did not answer"}

    @staticmethod
    def _is_idle(document: Any) -> bool:
        """Return whether the CAD is waiting for commands. Not while it does not answer."""
        try:
            return not document.GetVariable("CMDACTIVE")
        except (pythoncom.com_error, AttributeError):
            return False
