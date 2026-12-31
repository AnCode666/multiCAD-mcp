"""run_lisp: permission, what is sent to the CAD, answers and saved routines."""

import asyncio
import json
import re
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastmcp import Client

from multicad_mcp.adapters import AutoCADAdapter, adapter_manager
from multicad_mcp.adapters.lisp import command_lines, one_expression, read_answer
from multicad_mcp.adapters.mixins import interaction_mixin, lisp_mixin
from multicad_mcp.core import CADBusyError
from multicad_mcp.mcp_tools import confirm
from multicad_mcp.mcp_tools.tools import lisp
from multicad_mcp.server import mcp


@pytest.mark.parametrize(
    "code, expected",
    [
        ("(+ 1 2)", "(progn (+ 1 2))"),
        ("(a) ; no )\n(b)", "(progn (a)   (b))"),
        ("(a ;| ( \n |; b)", "(progn (a   b))"),
        ('(command "_.LINE" "0,0")', '(progn (command (mcp:name "_.LINE") "0,0"))'),
        ('(VL-CMDF\n"-x")', '(progn (VL-CMDF (mcp:name "-x")))'),
        ('(command "0,0") (command "")', '(progn (command "0,0") (command ""))'),
        (
            '(my-command "A") (command p "A")',
            '(progn (my-command "A") (command p "A"))',
        ),
        ('(princ "(command " "A")', '(progn (princ "(command " "A"))'),
        ('(princ "; ( \\" \n")', '(progn (princ "; ( \\" \n"))'),
    ],
)
def test_the_code_becomes_one_expression(code, expected):
    assert one_expression(code) == expected


@pytest.mark.parametrize(
    "code, reason",
    [
        ("(a", "1 closing"),
        ("(a)\n)(b", "line 2"),
        ('(a "b)', "closing quote"),
        ("(a) ;| b", "closing |;"),
        ("; only this", "no code"),
        ("(a \x1b)", "control"),
        ("a" * 20_001, "more than"),
    ],
)
def test_wrong_code_is_not_sent(code, reason):
    with pytest.raises(ValueError, match=re.escape(reason)):
        one_expression(code)


def test_the_code_arrives_whole():
    code = '(strcat "C:\\\\dir" "\\"ñ\\"\n")' * 30
    lines = command_lines(code, "C:/a/answer.txt")
    chunks = re.findall(r'^\(setq mcp:code \(strcat mcp:code "(.*)"\)\)$', lines, re.M)
    text = "".join(chunks)
    plain = {"n": "\n", "t": "\t"}
    sent = re.sub(r"\\(.)", lambda m: plain.get(m[1], m[1]), text)
    assert len(chunks) > 1 and sent == code


def test_answers_of_every_cad():
    assert read_answer("value") == (True, "")
    assert read_answer("error 97 98") == (False, "ab")
    assert read_answer("value 241") == (True, "ñ")
    assert read_answer("value 241 8364") == (True, "ñ€")


@pytest.fixture
def cad(monkeypatch):
    """An adapter whose CAD answers what the test says."""
    adapter = AutoCADAdapter("autocad")
    document = MagicMock()
    variables = {"CMDACTIVE": 0, "UNDOCTL": 5, "USERI5": 7}
    document.variables, document.steps = variables, 1
    document.GetVariable.side_effect = variables.get
    document.SetVariable.side_effect = variables.__setitem__
    document.answer = "value 51"

    def send(lines):
        if lines == "_undo 1\n":
            document.steps -= 1
            if document.steps == 0:
                variables["USERI5"] = 7
        path = re.findall(r'"([^"]*answer\.txt)"', lines)
        if path and document.answer:
            Path(path[-1]).write_text(document.answer)

    document.SendCommand.side_effect = send
    adapter._get_document = MagicMock(return_value=document)
    adapter._get_application = MagicMock(
        return_value=MagicMock(HWND=1, ActiveDocument=document)
    )
    adapter.check_document_change = MagicMock()
    adapter.is_connected = MagicMock(return_value=True)
    registry = adapter_manager.AdapterRegistry.get_instance()
    monkeypatch.setattr(registry, "_adapter", adapter)
    monkeypatch.setattr(registry, "_chosen", adapter)
    monkeypatch.setattr(interaction_mixin, "press_escape", MagicMock())
    monkeypatch.setattr(lisp_mixin, "press_escape", MagicMock())
    yield adapter, document


def test_run_is_one_undo_step(cad):
    adapter, document = cad
    assert adapter.run_lisp("(+ 1 2)") == {"success": True, "value": "3"}
    names = [call[0] for call in document.method_calls if "Variable" not in call[0]]
    assert names[-3:] == ["StartUndoMark", "SendCommand", "EndUndoMark"]


@pytest.mark.parametrize(
    "steps, undoctl, moved, undone",
    [
        (1, 5, False, True),
        (3, 5, False, True),
        (1, 0, False, False),
        (1, 5, True, False),
    ],
)
def test_a_failed_run_is_undone(cad, steps, undoctl, moved, undone):
    adapter, document = cad
    document.answer = "error 98 97 100"
    document.variables["UNDOCTL"], document.steps = undoctl, steps
    if moved:
        adapter._get_application.return_value.ActiveDocument = MagicMock()
    result = adapter.run_lisp("(x)")
    assert result == {"success": False, "undone": undone, "error": "bad"}
    sent = [call.args[0] for call in document.SendCommand.call_args_list]
    assert sent.count("_undo 1\n") == (steps if undone else 0)
    assert document.variables["USERI5"] == 7


def test_code_that_undoes_by_itself_is_not_undone_again(cad):
    adapter, document = cad
    document.answer = "error 97"
    write = document.SendCommand.side_effect

    def send(lines):
        write(lines)
        document.variables["USERI5"] = 7

    document.SendCommand.side_effect = send
    assert not adapter.run_lisp('(command "_.U")(x)')["undone"]
    document.SendCommand.assert_called_once()


def test_a_command_left_half_done_is_cancelled(cad, monkeypatch):
    adapter, document = cad
    active = document.variables
    write = document.SendCommand.side_effect

    def send(lines):
        write(lines)
        active["CMDACTIVE"] = int("undo" not in lines)

    document.SendCommand.side_effect = send
    lisp_mixin.press_escape.side_effect = lambda _hwnd: active.update(CMDACTIVE=0)
    monkeypatch.setattr(lisp_mixin, "_IDLE_TIME", 0.05)
    document.answer = "error 97"
    assert adapter.run_lisp('(command "_.LINE")(x)')["undone"]
    lisp_mixin.press_escape.assert_called_once()


def test_a_cad_that_does_not_stop_is_not_waited_for(cad, monkeypatch):
    adapter, document = cad
    free = threading.Event()
    document.SendCommand.side_effect = lambda _lines: free.wait(10)
    monkeypatch.setattr(lisp_mixin, "_CANCEL_TIME", 0.1)
    result = adapter.run_lisp("(a)", timeout=0.1)
    assert result["timed_out"] and not result["undone"]
    worker = next(t for t in threading.enumerate() if "work" in str(t._target))
    free.set()
    worker.join(10)
    document.EndUndoMark.assert_called_once()
    document.SendCommand.assert_called_once()  # No undo: others may have drawn since


def test_a_late_run_is_cancelled(cad, monkeypatch):
    adapter, document = cad
    document.answer = ""
    result = adapter.run_lisp("(getpoint)", timeout=0.05)
    assert result["timed_out"] and result["undone"] and not result["success"]
    document.EndUndoMark.assert_called_once()


def test_a_command_of_the_user_is_not_interrupted(cad):
    adapter, document = cad
    document.GetVariable.side_effect = lambda _name: 1
    with pytest.raises(CADBusyError):
        adapter.run_lisp("(a)")
    document.SendCommand.assert_not_called()


@pytest.fixture
def screen(monkeypatch, tmp_path):
    """The window with the question. It says yes unless the test changes it."""
    window = MagicMock(return_value=True)
    monkeypatch.setattr(confirm, "_show", window)
    monkeypatch.setattr(confirm, "in_spanish", lambda: False)
    monkeypatch.setattr(lisp, "in_spanish", lambda: False)
    monkeypatch.setattr(lisp, "_folder", lambda: tmp_path / "lisp")
    return window


def call(**arguments):
    async def send():
        async with Client(mcp) as client:
            answer = await client.call_tool("run_lisp", arguments)
            return json.loads(answer.content[0].text)

    return asyncio.run(send())


def test_the_user_sees_the_code_and_decides(cad, screen):
    assert call(code="(+ 1 2)") == {"success": True, "value": "3"}
    assert "(+ 1 2)" in screen.call_args.args[0]
    cad[1].SendCommand.reset_mock()
    screen.return_value = False
    assert "did not confirm" in call(code="(+ 1 2)")["error"]
    cad[1].SendCommand.assert_not_called()


def test_the_question_names_what_leaves_the_drawing(screen, monkeypatch):
    screen.return_value = False
    call(code='(VL-FILE-DELETE "a") (command "_.-SHELL" "x") (vl-file-delete "b")')
    assert "drawing: vl-file-delete, shell.\n" in screen.call_args.args[0]
    call(code="(entget (car (ssget)))")
    assert "WARNING" not in screen.call_args.args[0]
    monkeypatch.setattr(lisp, "in_spanish", lambda: True)
    call(code='(startapp "x")')
    assert "ATENCIÓN" in screen.call_args.args[0]


def test_long_code_can_be_read_whole(screen):
    seen = []

    def show(text):
        seen.append(Path(text.splitlines()[-1]).read_text("utf-8"))
        return False

    screen.side_effect = show
    code = "(a)\n" * 100 + "(last)"
    call(code=code)
    assert seen[0].endswith(code)


def test_routines_are_saved_listed_and_run(cad, screen, tmp_path):
    assert call() == {"success": True, "saved": []}
    cad[1].answer = "error 97"
    assert not call(code="(bad)", name="stairs")["success"]
    assert call()["saved"] == []

    cad[1].answer = "value 51"
    saved = call(code='(princ "ñ")', name="stairs")["saved"]
    assert Path(saved) == tmp_path / "lisp" / "stairs.lsp"
    assert call()["saved"] == ["stairs"]
    assert call(name="stairs")["value"] == "3"
    assert '(princ "ñ")' in screen.call_args.args[0]
    call(code="(new)", name="stairs")
    assert "replace the saved routine" in screen.call_args.args[0]


@pytest.mark.parametrize("name", ["../x", "C:\\x", "a.b", "missing"])
def test_wrong_names_run_nothing(cad, screen, name):
    assert "Nothing was run" in call(name=name)["error"]
    screen.assert_not_called()
    cad[1].SendCommand.assert_not_called()


def test_the_loop_has_a_limit(cad, monkeypatch):
    adapter, document = cad
    document.answer = ""
    monkeypatch.setattr(lisp_mixin, "_GIVE_UP_TIME", 0)
    monkeypatch.setattr(adapter, "_is_idle", lambda _document: False)
    assert not adapter.run_lisp("(a)", timeout=0.1)["success"]
