"""
AutoLISP mixin for AutoCAD adapter.

Runs code in the CAD. The caller has to ask the user first.
"""

import logging
import tempfile
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator

import pythoncom

from multicad_mcp.adapters.lisp import command_lines, one_expression, read_answer
from multicad_mcp.adapters.mixins.interaction_mixin import (
    escape_when_late,
    press_escape,
)
from multicad_mcp.adapters.mixins.utility_mixin import com_session
from multicad_mcp.core import CADBusyError, CADOperationError

logger = logging.getLogger(__name__)

_OPERATION = "run_lisp"
_POLL_INTERVAL = 0.05
_CANCEL_TIME = 10.0  # For the CAD to stop after Esc, and undo
_GIVE_UP_TIME = 600.0  # To go on pressing Esc when nobody waits for the answer
_UNDO_TIME = 5.0
# Variable of the drawing without use. It changes just before the code, so undo gives it
# back its value when all the code is undone, and not before
_MARK = "USERI5"
_IDLE_TIME = 1.0  # Without work, to know that no answer will come


@contextmanager
def _cancel_leftovers(hwnd: int, answer: Path) -> Iterator[None]:
    """Press Esc if the code has answered but it left a command half done.

    AutoCAD would not return from SendCommand, and the next call would find it busy.
    """
    finished = threading.Event()

    def watch() -> None:
        ended = False
        while not finished.wait(_IDLE_TIME):
            if ended:
                try:
                    press_escape(hwnd)
                except Exception as e:
                    logger.warning(f"{_OPERATION}: could not cancel the command: {e}")
            ended = answer.exists()

    threading.Thread(target=watch, daemon=True, name=_OPERATION).start()
    try:
        yield
    finally:
        finished.set()


class LispMixin:
    """Mixin for running AutoLISP."""

    if TYPE_CHECKING:
        application: Any
        document: Any

        def _get_document(self, operation: str = "operation") -> Any: ...
        def _get_application(self, operation: str = "operation") -> Any: ...

    def run_lisp(self, code: str, timeout: float = 60) -> Dict[str, Any]:
        """Run AutoLISP code in the active drawing, as one step to undo.

        If it fails or is cancelled, what it changed in the drawing is undone.

        Args:
            code: One or more expressions.
            timeout: Seconds to wait before cancelling it.

        Returns:
            Dictionary with ``success`` and ``value``, that of the last expression as
            AutoLISP writes it. Otherwise ``error``, ``undone``, and ``timed_out`` if it
            was cancelled.

        Raises:
            CADBusyError: If the CAD is running another command.
            CADOperationError: If the CAD rejects the code.
        """
        try:
            expression = one_expression(code)
        except ValueError as e:
            return {"success": False, "error": f"Nothing was run: {e}"}
        answer: "Future[Dict[str, Any]]" = Future()
        given_up = threading.Event()

        def work() -> None:
            try:
                with com_session():
                    try:
                        result = self._run_lisp(expression, timeout, given_up)
                    finally:
                        self.application = self.document = None
                answer.set_result(result)
            except Exception as e:
                # Its frames keep COM objects, that only this thread can release
                e.__cause__ = e.__context__ = None
                answer.set_exception(e.with_traceback(None))

        # AutoCAD does not return from SendCommand while a long operation ignores Esc
        threading.Thread(target=work, daemon=True, name=_OPERATION).start()
        try:
            return answer.result(timeout + _CANCEL_TIME)
        except FutureTimeout:
            given_up.set()
        error = (
            f"it was cancelled after {timeout:g} seconds, but the CAD is still working. "
            "It will stop when it can. Its changes will not be undone: check the drawing"
        )
        return {"success": False, "timed_out": True, "undone": False, "error": error}

    def _run_lisp(
        self, expression: str, timeout: float, given_up: threading.Event
    ) -> Dict[str, Any]:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            answer = Path(folder) / "answer.txt"
            lines = command_lines(expression, answer.as_posix())
            try:
                document = self._get_document(_OPERATION)
                if document.GetVariable("CMDACTIVE"):
                    raise CADBusyError(_OPERATION)
                app = self._get_application(_OPERATION)
                name = document.FullName or document.Name
                before = document.GetVariable(_MARK)
                mark = before % 1000 + 1
                document.StartUndoMark()
                try:
                    document.SetVariable(_MARK, mark)
                    with (
                        escape_when_late(app.HWND, timeout, _OPERATION) as timed_out,
                        _cancel_leftovers(app.HWND, answer),
                    ):
                        limit = time.monotonic() + timeout + _GIVE_UP_TIME
                        document.SendCommand(lines)  # BricsCAD may not wait for it
                        self._wait_for_answer(answer, document, limit)
                    text = answer.read_text("ascii") if answer.exists() else ""
                    worked, value = read_answer(text) if text else (False, "")
                    if worked and document.GetVariable(_MARK) == mark:
                        document.SetVariable(_MARK, before)
                finally:
                    document.EndUndoMark()
                if worked:
                    return {"success": True, "value": value}
                active = app.ActiveDocument
                undone = (
                    not given_up.is_set()  # Something else may have run since
                    and (active.FullName or active.Name) == name
                    and self._undo_until(document, mark, before)
                )
                if not undone and document.GetVariable(_MARK) == mark:
                    document.SetVariable(_MARK, before)
            except (pythoncom.com_error, AttributeError) as e:
                raise CADOperationError(_OPERATION, str(e)) from e

        result = {"success": False, "undone": undone}
        if timed_out.is_set():
            error = f"it was cancelled after {timeout:g} seconds"
            return {**result, "timed_out": True, "error": error}
        return {**result, "error": value or "it failed, and the CAD did not say why"}

    def _wait_for_answer(self, answer: Path, document: Any, limit: float) -> None:
        """Wait until the CAD has nothing to do, with an answer or without it.

        Code with its own ``*error*`` does not answer when it fails.
        """
        idle_since = None
        while time.monotonic() < limit:
            if not self._is_idle(document):
                idle_since = None
            elif answer.exists():
                return
            elif idle_since is None:
                idle_since = time.monotonic()
            elif time.monotonic() - idle_since > _IDLE_TIME:
                return
            time.sleep(_POLL_INTERVAL)

    def _undo_until(self, document: Any, mark: int, before: int) -> bool:
        """Undo the code. Return whether all of it was undone, and nothing else.

        After Esc, AutoCAD leaves the changes in more than one step.
        """
        limit = time.monotonic() + _UNDO_TIME
        try:
            if not document.GetVariable("UNDOCTL") & 1:
                return False
            if document.GetVariable(_MARK) != mark:
                return False  # The code changed it, or used undo
            while document.GetVariable(_MARK) == mark:
                if time.monotonic() > limit or not self._is_idle(document):
                    return False
                document.SendCommand("_undo 1\n")
                time.sleep(_POLL_INTERVAL)  # BricsCAD starts it later
                while not self._is_idle(document) and time.monotonic() < limit:
                    time.sleep(_POLL_INTERVAL)
            return bool(document.GetVariable(_MARK) == before)
        except (pythoncom.com_error, AttributeError) as e:
            logger.warning(f"{_OPERATION}: could not undo: {e}")
            return False

    @staticmethod
    def _is_idle(document: Any) -> bool:
        """Return whether the CAD is waiting for commands. Not while it does not answer."""
        try:
            return not document.GetVariable("CMDACTIVE")
        except (pythoncom.com_error, AttributeError):
            return False
