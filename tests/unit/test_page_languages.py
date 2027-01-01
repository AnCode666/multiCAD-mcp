"""Every text of the page of the dashboard has a translation."""

import re
from html.parser import HTMLParser

import pytest

from multicad_mcp.web.api import STATIC_DIR


def read(name):
    return (STATIC_DIR / name).read_text(encoding="utf-8")


ENGLISH = dict(re.findall(r"^    '(.+?)': '(.+?)',?$", read("i18n.js"), re.M))
SCRIPTS = ["script.js", "drawings.js", "plan.js"]


class Texts(HTMLParser):
    """Collects what a person reads in the page."""

    def __init__(self):
        super().__init__()
        self.found, self.tag = set(), ""

    def handle_starttag(self, tag, attrs):
        self.tag = tag
        self.found |= {v for k, v in attrs if k in ("placeholder", "aria-label")}

    def handle_data(self, data):
        if self.tag not in ("title", "script") and re.search("[a-z]{2}", data):
            self.found.add(data.strip())


def test_the_texts_of_the_html_are_translated():
    page = Texts()
    page.feed(read("index.html"))
    assert page.found - {"multiCAD-mcp"} <= set(ENGLISH)


@pytest.mark.parametrize("script", SCRIPTS)
def test_the_texts_of_the_scripts_are_translated(script):
    calls = re.findall(r"\bt\((?:[^'()]+ \? )?'(.+?)'(?: : '(.+?)')?[,)]", read(script))
    used = {text for call in calls for text in call if text}
    assert used and used <= set(ENGLISH)


def test_the_names_that_are_translated_later_are_there():
    script, drawings = read("script.js"), read("drawings.js")
    names = re.findall(
        r"return '(.+?)'",
        script.split("function classifyEntityType")[1].split("\n}\n")[0],
    )
    for start, text in (("PANEL_TITLES = {", script), ("CAD_STATES = {", drawings)):
        names += re.findall(r": '(.+?)'", text.split(start)[1].split("}")[0])
    names += re.findall(
        r"'(.+?)'", script.split("const headers = ['Capa'")[1].split("]")[0]
    )
    assert len(names) > 20 and set(names) <= set(ENGLISH) | {"Spline", "Color", ", "}


@pytest.mark.parametrize("text, english", ENGLISH.items())
def test_a_translation_keeps_the_values(text, english):
    values = re.compile(r"\{\w+\}")
    assert sorted(values.findall(text)) == sorted(values.findall(english))


@pytest.mark.parametrize("script", SCRIPTS)
def test_nothing_is_left_without_translating(script):
    """Words with accents, or known ones, outside of the function that translates."""
    code = re.sub(r"/\*.*?\*/|(?m:^\s*//.*$)|//[^'\n]*$", "", read(script), flags=re.S)
    literals = re.findall(
        r"(?:showToast|message|textContent = |confirm)\(?[`'](.+?)[`']", code
    )
    assert [x for x in literals if re.search("[áéíóúñ¿]|[a-z]{4} [a-z]", x)] == []
