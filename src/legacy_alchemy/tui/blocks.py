"""What the conversation is made of. Everything shown here may come from
source files or agents, so it is cleaned and never read as markup."""

from __future__ import annotations

import re

from markdown_it import MarkdownIt
from rich.console import RenderableType
from rich.table import Table as Grid
from rich.text import Text as Line
from textual.widget import Widget
from textual.widgets import Markdown

from legacy_alchemy.session.events import Table
from legacy_alchemy.tui.theme import PLAIN, STATES

#: control characters, and those that change the direction of writing
_UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
#: columns that hold a place in the source
_PLACES = ("Where", "Rule")


def clean(text: str) -> str:
    """Without what could steer the terminal."""
    return _UNSAFE.sub("", text.replace("\t", "    "))


def shorten(text: str, width: int) -> str:
    """Cut in the middle: the end of a path says the most."""
    if len(text) <= width:
        return text
    head = (width - 1) // 3
    return f"{text[:head]}…{text[len(text) - (width - 1 - head) :]}"


def _parser() -> MarkdownIt:
    # not Textual's own: it takes a file such as `build.sh` for a web address
    return MarkdownIt("commonmark", {"html": False}).enable("table")


def answer(markdown: str) -> Markdown:
    return Markdown(clean(markdown), parser_factory=_parser, open_links=False)


class TableBlock(Widget):
    """Draws itself again when the width or the theme changes."""

    def __init__(self, table: Table, plain: bool) -> None:
        super().__init__()
        self.table = table
        self.plain = plain

    def render(self) -> RenderableType:
        colours = self.app.theme_variables
        columns = self.table.columns
        grid = Grid(
            title=Line(clean(self.table.title), style="bold"),
            title_justify="left",
            box=None,
            padding=(0, 2, 0, 0),
            header_style=colours["dim"],
        )
        # a name may use two fifths of the line and is cut in the middle;
        # sentences use more lines
        widest = max(20, self.size.width * 2 // 5)
        for i, name in enumerate(columns):
            grid.add_column(
                name,
                justify="right" if name == "Rules" else "left",
                no_wrap=not any(" " in row[i] for row in self.table.rows),
            )
        for row in self.table.rows:
            cells = []
            for name, text in zip(columns, row, strict=True):
                text, style = clean(text), ""
                if name == "Spec" and text in STATES:
                    sign, colour = STATES[text]
                    text, style = f"{sign} {text}", colours[colour]
                elif " " not in text:
                    text = shorten(text, widest)
                if name in _PLACES:
                    style = colours["run"]
                if self.plain:
                    text = text.translate(PLAIN)
                cells.append(Line(text, style=style))
            grid.add_row(*cells)
        return grid
