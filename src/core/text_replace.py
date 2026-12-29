"""Find and replace in drawing text without touching its formatting codes."""

import re
from typing import List, NamedTuple, Optional

# MTEXT formatting: escaped characters, codes with a value, toggles and braces.
_MTEXT_TOKEN = re.compile(
    r"\\U\+(?P<unicode>[0-9A-Fa-f]{4})"
    r"|\\(?P<escaped>[\\{}])"
    r"|(?P<space>\\~)"
    r"|(?P<newline>\\P)"
    r"|(?P<stack>\\S(?:\\.|[^;])*;)"
    r"|(?P<code>\\[fFHWQTACcp][^;]*;|\\[LlOoKkNX]|[{}])"
    r"|(?P<char>.)",
    re.DOTALL,
)
# Stands for a stacked fraction, which is visible but cannot be edited as text.
_STACK = "\ufffc"


class _Char(NamedTuple):
    """A visible character and the part of the raw text it comes from."""

    value: str
    start: int
    end: int


class TextChange(NamedTuple):
    """Result of searching, and maybe replacing, in one text."""

    visible: str
    matches: int
    raw: str
    split_matches: int


def _visible_chars(raw: str, is_mtext: bool) -> List[_Char]:
    if not is_mtext:
        return [_Char(char, i, i + 1) for i, char in enumerate(raw)]

    chars = []
    for token in _MTEXT_TOKEN.finditer(raw):
        kind, value = token.lastgroup, token.group(token.lastgroup or 0)
        if kind == "code":
            continue
        if kind == "unicode":
            value = chr(int(value, 16))
        elif kind == "space":
            value = " "
        elif kind == "newline":
            value = "\n"
        elif kind == "stack":
            value = _STACK
        chars.append(_Char(value, token.start(), token.end()))
    return chars


def visible_text(raw: str, is_mtext: bool) -> str:
    """Return the text as a person reads it in the drawing."""
    return "".join(char.value for char in _visible_chars(raw, is_mtext))


def _escape_mtext(text: str) -> str:
    return re.sub(r"([\\{}])", r"\\\1", text).replace("\n", r"\P")


def change_text(
    raw: str,
    pattern: "re.Pattern[str]",
    replacement: Optional[str],
    is_mtext: bool,
    use_regex: bool,
) -> TextChange:
    """Search a text and build its new raw content.

    Args:
        raw: Text as the CAD stores it.
        pattern: Compiled pattern, matched against the visible text.
        replacement: New text, or None to only search.
        is_mtext: Whether ``raw`` can contain MTEXT formatting codes.
        use_regex: Whether ``replacement`` can refer to groups, as in ``\\1``.

    Returns:
        The change. ``split_matches`` counts the matches left as they were because
        a formatting code or a stacked fraction falls inside them.
    """
    chars = _visible_chars(raw, is_mtext)
    visible = "".join(char.value for char in chars)
    matches = [m for m in pattern.finditer(visible) if m.group()]
    if replacement is None or not matches:
        return TextChange(visible, len(matches), raw, 0)

    pieces, position, split = [], 0, 0
    for match in matches:
        found = chars[match.start() : match.end()]
        contiguous = all(a.end == b.start for a, b in zip(found, found[1:]))
        if not contiguous or _STACK in match.group():
            split += 1
            continue
        new = match.expand(replacement) if use_regex else replacement
        pieces += [
            raw[position : found[0].start],
            _escape_mtext(new) if is_mtext else new,
        ]
        position = found[-1].end
    pieces.append(raw[position:])
    return TextChange(visible, len(matches), "".join(pieces), split)
