"""All colours and signs (docs/design). Everywhere else uses their names."""

from __future__ import annotations

import os
from collections.abc import Mapping

from textual.theme import Theme

DARK = {
    "foreground": "#e6e9ee",
    "dim": "#98a2b3",
    "you": "#e3b341",
    "run": "#82aaff",
    "ok": "#7fd19b",
    "bad": "#ff8f8f",
    "line": "#2b323c",
    "background": "#0f1216",
    "surface": "#171b21",
    "panel": "#1f252d",
    "cite": "#2a2613",
}
LIGHT = {
    "foreground": "#1d2127",
    "dim": "#565f6d",
    "you": "#7a5200",
    "run": "#1d55b0",
    "ok": "#1b6b36",
    "bad": "#a8231c",
    "line": "#d8d4c8",
    "background": "#fcfbf8",
    "surface": "#f3f1eb",
    "panel": "#e9e6dd",
    "cite": "#f6e9c4",
}
#: text, and what it is written on
TEXT = ("foreground", "dim", "you", "run", "ok", "bad")
BEHIND = ("background", "surface", "panel", "cite")

#: state -> sign and colour; the word is the state itself
STATES = {
    "running": ("●", "run"),
    "in progress": ("●", "run"),
    "accepted": ("✓", "ok"),
    "needs a human": ("◆", "you"),
    "waiting for approval": ("◆", "you"),
    "waiting": ("○", "dim"),
    "missing": ("○", "dim"),
    "rejected": ("✗", "bad"),
    "stale": ("✗", "bad"),
}
#: for a font that lacks a sign
PLAIN = str.maketrans({"●": "*", "✓": "+", "◆": "!", "○": "o", "✗": "x", "›": ">"})


def theme(name: str, colours: Mapping[str, str]) -> Theme:
    return Theme(
        name=name,
        dark=colours is DARK,
        primary=colours["you"],
        background=colours["background"],
        surface=colours["surface"],
        panel=colours["panel"],
        foreground=colours["foreground"],
        variables={k: v for k, v in colours.items() if k not in ("foreground",)},
    )


THEMES = {"dark": theme("dark", DARK), "light": theme("light", LIGHT)}


def terminal_theme() -> str:
    """Light when the terminal says that its background is (COLORFGBG)."""
    behind = os.environ.get("COLORFGBG", "").rpartition(";")[2]
    return "light" if behind in ("7", "15") else "dark"
