"""Prepare AutoLISP code to send it to a CAD, and read what it answers."""

from typing import List, Tuple

MAX_CODE = 20_000
_MAX_ANSWER = 20_000
_CHUNK = 200  # Old CADs do not accept longer texts in their command line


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
            parts.append(code[start:position])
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
    run = (
        "(progn (setq mcp:answer (vl-catch-all-apply"
        " '(lambda () (eval (read mcp:code)))))\n"
        "((lambda (/ failed file) (setq failed (vl-catch-all-error-p mcp:answer))\n"
        "(setq mcp:answer (if failed (vl-catch-all-error-message mcp:answer)"
        " (vl-prin1-to-string mcp:answer)))\n"
        f'(setq file (open {partial} "w"))\n'
        '(princ (if failed "error" "value") file)\n'
        # As numbers: each CAD and version writes the accents in its own way
        f"(foreach code (vl-string->list (substr mcp:answer 1 {_MAX_ANSWER}))"
        ' (princ " " file) (princ code file))\n'
        "(close file) (setq mcp:code nil mcp:answer nil)\n"
        f"(vl-file-rename {partial} {quoted(answer_file)}) (princ))))"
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
