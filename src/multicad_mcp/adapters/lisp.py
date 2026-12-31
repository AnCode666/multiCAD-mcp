"""Prepare AutoLISP code to send it to a CAD, and read what it answers."""

import re
from typing import List, Tuple

MAX_CODE = 20_000
_MAX_ANSWER = 20_000
_CHUNK = 200  # Old CADs do not accept longer texts in their command line
_COMMAND_CALL = re.compile(r"\(\s*(command|command-s|vl-cmdf)\s*$", re.IGNORECASE)
_CALL_LENGTH = 40  # Characters to look back for it
_COMMAND_NAME = re.compile(r'"[_.]*-?\w[\w-]*"')
# AutoCAD does not find in command what AutoLISP defines as c:NAME, and hangs if a point
# comes after it. getcname is nil also for commands not loaded yet, so it is not enough.
# With a command active, the text is one of its options. exit calls *error*, but only the
# first answer is written.
_CHECK_NAME = """(defun mcp:name (text / name) (setq name (vl-string-left-trim "_." text))
(if (and (= 0 (logand 3 (getvar "CMDACTIVE"))) (eval (read (strcat "c:" name)))
(not (getcname name)) (not (getcname (strcat "_" name))))
(progn (mcp:write "error" (strcat name " is an AutoLISP routine, and command only runs"
" commands of the CAD. Put its work in a function with arguments, and call it: (draw-it"
" point size). If the routine asks nothing, (c:" name ") also works")) (exit)))
text)
"""


def _skip_text(code: str, start: int) -> int:
    """Return where the text that starts there ends."""
    position = start + 1
    while position < len(code) and code[position] != '"':
        position += 2 if code[position] == "\\" else 1
    if position >= len(code):
        raise ValueError("a text has no closing quote")
    return position + 1


def _skip_comment(code: str, start: int) -> int:
    """Return where the comment that starts there ends."""
    if not code.startswith(";|", start):
        end = code.find("\n", start)
        return len(code) if end < 0 else end
    end = code.find("|;", start + 2)
    if end < 0:
        raise ValueError("a comment ;| has no closing |;")
    return end + 2


def one_expression(code: str) -> str:
    """Join the code in one expression, without comments, which ``read`` does not accept.

    The names that ``command`` gets go through ``mcp:name``, of ``command_lines``.

    Raises:
        ValueError: If the code is empty or too long, or its parentheses do not match.
            The CAD would wait for the rest, or ignore what is left over.
    """
    code = code.replace("\r\n", "\n").replace("\r", "\n")
    if len(code) > MAX_CODE:
        raise ValueError(f"the code has more than {MAX_CODE} characters")
    if any(char < " " and char not in "\n\t" for char in code):
        raise ValueError("the code has control characters")
    parts: List[str] = []
    position = depth = 0
    while position < len(code):
        char = code[position]
        start = position
        if char == '"':
            position = _skip_text(code, position)
            text = code[start:position]
            if _COMMAND_NAME.fullmatch(text) and _COMMAND_CALL.search(
                "".join(parts[-_CALL_LENGTH:])
            ):
                text = f"(mcp:name {text})"
            parts.append(text)
            continue
        if char == ";":
            position = _skip_comment(code, position)
            parts.append(" ")
            continue
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth < 0:
            line = code.count("\n", 0, position) + 1
            raise ValueError(f"there is a closing parenthesis too many in line {line}")
        parts.append(" " if char in "\n\t" else char)
        position += 1
    if depth:
        raise ValueError(f"{depth} closing parentheses are missing")
    body = "".join(parts).strip()
    if not body:
        raise ValueError("there is no code")
    return f"(progn {body})"


def quoted(text: str) -> str:
    """Return a text as AutoLISP writes it."""
    for plain, escaped in (("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\t", "\\t")):
        text = text.replace(plain, escaped)
    return f'"{text}"'


def command_lines(expression: str, answer_file: str) -> str:
    """Return what to type in the CAD to run it and write its answer in a file.

    The code goes as text because the CAD asks before loading a file from a folder that
    it does not trust. The last line is only one expression: BricsCAD would give a second
    one to a routine that asks the user something.

    Args:
        expression: What ``one_expression`` returned.
        answer_file: File to create, only when it is complete.
    """
    partial = quoted(f"{answer_file}.part")
    chunks = [
        f"(setq mcp:code (strcat mcp:code {quoted(expression[i : i + _CHUNK])}))"
        for i in range(0, len(expression), _CHUNK)
    ]
    # With *error*: after a command, vl-catch-all-apply hides the errors in AutoCAD
    run = (
        "((lambda (/ *error* mcp:write mcp:name)\n"
        "(defun mcp:write (kind text / file) (if mcp:code (progn\n"
        f'(setq file (open {partial} "w")) (princ kind file)\n'
        # As numbers: each CAD and version writes the accents in its own way
        f"(foreach code (vl-string->list (substr text 1 {_MAX_ANSWER}))"
        ' (princ " " file) (princ code file))\n'
        "(close file) (setq mcp:code nil)\n"
        f"(vl-file-rename {partial} {quoted(answer_file)}))) (princ))\n"
        f"{_CHECK_NAME}"
        '(defun *error* (text) (mcp:write "error" (if text text "")))\n'
        '(mcp:write "value" (vl-prin1-to-string (eval (read mcp:code))))))'
    )
    return "\n".join(['(setq mcp:code "")', *chunks, run, ""])


def read_answer(text: str) -> Tuple[bool, str]:
    """Return whether the code worked, and its value or the error."""
    kind, *numbers = text.split()
    codes = [int(number) for number in numbers]
    if all(
        code < 256 for code in codes
    ):  # One byte for each, in the CADs without Unicode
        return kind == "value", bytes(codes).decode("mbcs", "replace")
    joined = "".join(map(chr, codes)).encode("utf-16", "surrogatepass")
    return kind == "value", joined.decode("utf-16", "replace")
